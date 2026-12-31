"""Local Windows RAW receipt spooler. Run separately from Django."""
import argparse
import hmac
import json
import time
import os
import re
import secrets
import sqlite3
import textwrap
import unicodedata
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HOST = "127.0.0.1"
PORT = 17853
MAX_BODY = 128 * 1024


def receipt_bytes(text, width, copies):
    if (not isinstance(text, str) or not text.strip() or len(text) > 40000
            or type(width) is not int or width not in (57, 58, 80)
            or type(copies) is not int or copies not in (1, 2, 3)):
        raise ValueError
    columns = 32 if width < 80 else 48
    # Only printable ASCII and line feeds reach the queue. No caller-supplied ESC/POS.
    text = text.translate(str.maketrans({"₱": "PHP ", "×": "x", "·": "-", "—": "-", "–": "-",
                                        "’": "'", "“": '"', "”": '"'}))
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    lines = []
    for line in text.splitlines():
        # Browser innerText separates table cells with tabs. Keep totals aligned.
        cells = [" ".join(cell.split()) for cell in line.split("\t")]
        if any(not cell.isascii() or not cell.isprintable() for cell in cells):
            raise ValueError
        if len(cells) == 2 and len(cells[1]) <= columns:
            label, amount = cells
            wrapped = textwrap.wrap(label, columns, break_on_hyphens=False)
            if wrapped and len(wrapped[-1]) + len(amount) < columns:
                wrapped[-1] = wrapped[-1].ljust(columns - len(amount)) + amount
            else:
                wrapped.append(amount.rjust(columns))
            lines.extend(wrapped)
        else:
            lines.extend(textwrap.wrap(" ".join(cells), columns, break_on_hyphens=False))
    if not lines or len(lines) > 1000:
        raise ValueError
    body = "\n".join(lines).encode("ascii") + b"\n\n\n\n"
    return b"\x1b@" + body + (b"** COPY **\n" + body) * (copies - 1)


class WindowsQueue:
    def __init__(self, api, name):
        self.api = api
        self.name = name

    def submit(self, data=None):
        api = self.api
        handle = api.OpenPrinter(self.name)
        try:
            info = api.GetPrinter(handle, 2)
            # Paused, error, jam, paper out, offline, unavailable, intervention, open cover.
            if info["Status"] & 0x5010BB or info["Attributes"] & 0x400:
                raise OSError("Check printer")
            if data is None:
                return
            name = "AESBizNiz cash drawer" if data.startswith(b"\x1bp") else "AESBizNiz receipt"
            api.StartDocPrinter(handle, 1, (name, None, "RAW"))
            try:
                api.StartPagePrinter(handle)
                if api.WritePrinter(handle, data) != len(data):
                    raise OSError("Incomplete job")
                api.EndPagePrinter(handle)
                api.EndDocPrinter(handle)
            except Exception:
                api.AbortPrinter(handle)
                raise
        finally:
            api.ClosePrinter(handle)


class Agent:
    def __init__(self, queue, origin, profile, database, *, drawer_key=None, drawer_pin=None):
        self.queue, self.origin, self.profile = queue, origin, profile
        self.token = secrets.token_urlsafe(18)
        self.database = database
        self.drawer_key = drawer_key
        self.drawer_pin = drawer_pin
        self.drawer_session = secrets.token_hex(16) if drawer_key and drawer_pin in (2, 5) else None
        with closing(sqlite3.connect(database)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, state TEXT NOT NULL)")

    def authorized_pulse(self, job, ticket):
        if not self.drawer_session or not isinstance(ticket, dict):
            return None
        issued = ticket.get("issued")
        signature = ticket.get("signature")
        if (type(issued) is not int or not 0 <= time.time() - issued <= 15
                or not isinstance(signature, str) or not re.fullmatch("[0-9a-f]{64}", signature)):
            return None
        message = f"drawer:{self.profile}:{self.drawer_pin}:{self.drawer_session}:{job}:{issued}".encode()
        expected = hmac.digest(self.drawer_key, message, "sha256").hex()
        if not hmac.compare_digest(signature, expected):
            return None
        # ESC p: fixed 100 ms on, 500 ms off. Never accept raw commands from the browser.
        return bytes((27, 112, 0 if self.drawer_pin == 2 else 1, 50, 250))

    def process(self, path, payload):
        if type(payload) is not dict or type(payload.get("profile")) is not int or payload["profile"] != self.profile:
            return 403, "wrong-profile"
        if path == "/status":
            self.queue.submit()
            return 200, "ready"
        if path == "/test":
            self.queue.submit(receipt_bytes("AESBizNiz\nTEST ONLY - NOT A SALE\nCoffee x 2\nTOTAL ₱123.45",
                                            payload.get("width"), 1))
            return 200, "queued"
        job = payload.get("job")
        if path not in ("/receipt", "/drawer") or not isinstance(job, str) or not re.fullmatch("[a-f0-9]{32}", job):
            raise ValueError
        key = self.origin + "/" + job
        if path == "/drawer":
            data = self.authorized_pulse(job, payload.get("ticket"))
            if data is None:
                return 403, "drawer-denied"
            key += "/drawer"
        else:
            data = receipt_bytes(payload.get("text"), payload.get("width"), payload.get("copies"))
        with closing(sqlite3.connect(self.database)) as db:
            previous = db.execute("SELECT state FROM jobs WHERE id=?", (key,)).fetchone()
            if previous:
                return 200, previous[0]
            self.queue.submit()  # Preflight before claiming the job.
            with db:
                if not db.execute("INSERT OR IGNORE INTO jobs VALUES (?, 'uncertain')", (key,)).rowcount:
                    return 200, "uncertain"
            # Never automatically replay a job after a crash or ambiguous spooler error.
            try:
                if path == "/drawer" and not self.authorized_pulse(job, payload["ticket"]):
                    return 200, "uncertain"
                self.queue.submit(data)
            except Exception:
                return 200, "uncertain"
            with db:
                db.execute("UPDATE jobs SET state='queued' WHERE id=?", (key,))
        return 200, "queued"


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def log_message(self, *args):
        pass

    def allowed(self):
        return (self.headers.get("Host") == "%s:%s" % self.server.server_address
                and self.headers.get("Origin") == self.server.agent.origin
                and self.path in ("/status", "/test", "/receipt", "/drawer"))

    def reply(self, code, status):
        agent = self.server.agent
        result = {"status": status, "queue": agent.queue.name if code == 200 and status != "preflight" else ""}
        if status == "ready" and agent.drawer_session:
            result.update(drawer_session=agent.drawer_session, drawer_pin=agent.drawer_pin)
        data = json.dumps(result).encode()
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", self.server.agent.origin)
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        if not self.allowed():
            return self.send_error(403)
        self.reply(200, "preflight")

    def do_POST(self):
        if not self.allowed():
            return self.send_error(403)
        agent = self.server.agent
        if not secrets.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + agent.token).encode()):
            return self.reply(403, "denied")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY or self.headers.get_content_type() != "application/json":
                raise ValueError
            code, status = agent.process(self.path, json.loads(self.rfile.read(size)))
        except (ValueError, RecursionError):
            code, status = 400, "unsupported"
        except Exception:
            code, status = 503, "unavailable"
        self.reply(code, status)


def main(argv=None, *, drawer_key=None, drawer_pin=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:8000")
    parser.add_argument("--printer", help="Exact installed Windows queue name")
    parser.add_argument("--profile", type=int, help="Printer ID shown in the POS")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    url = urlsplit(args.origin)
    if (not url.hostname or url.username or url.password or args.origin != f"{url.scheme}://{url.netloc}"
            or not (url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", HOST)))):
        parser.error("Use an exact HTTPS origin or local HTTP origin without a trailing slash.")
    try:
        import win32print
    except ImportError:
        parser.error("Use a Windows PC with pywin32 installed (python -m pip install pywin32).")
    names = sorted(p[2] for p in win32print.EnumPrinters(
        win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS))
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")
    if args.list:
        return
    if not names:
        parser.error("Install the printer in Windows first.")
    if not args.printer:
        index = input("Windows ESC/POS queue number: ").strip()
        if index not in {str(i) for i in range(1, len(names)+1)}:
            parser.error("Invalid queue")
        args.printer = names[int(index)-1]
    if args.printer not in names:
        parser.error("Unknown queue")
    if args.profile is None:
        args.profile = int(input("POS printer profile ID: "))
    if args.profile < 1:
        parser.error("Invalid printer profile")
    folder = Path(os.environ["LOCALAPPDATA"]) / "AESBizNiz"
    folder.mkdir(exist_ok=True)
    with ThreadingHTTPServer((HOST, PORT), Handler) as server:
        server.agent = Agent(WindowsQueue(win32print, args.printer), args.origin, args.profile, folder / "jobs.sqlite3",
                             drawer_key=drawer_key, drawer_pin=drawer_pin)
        print(f"{args.origin} | Profile {args.profile} | {args.printer}")
        print("POS pairing code (keep private):", server.agent.token)
        print("Leave this window open. Press Ctrl+C to stop.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
