"""Run with python -m unittest scripts.test_print_agent on any OS."""
import hmac
import http.client
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

from scripts.print_agent import Agent, Handler, HOST, ThreadingHTTPServer, WindowsQueue, receipt_bytes


class PrintAgentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "jobs.db"
        self.api = Mock()
        self.api.GetPrinter.return_value = {"Status": 0, "Attributes": 0}
        self.api.WritePrinter.side_effect = lambda handle, data: len(data)
        self.queue = WindowsQueue(self.api, "Counter")
        self.origin = "http://127.0.0.1:8000"
        self.agent = Agent(self.queue, self.origin, 12, self.db)
        self.payload = dict(job="a"*32, profile=12, text="Café\nTOTAL ₱12.00", width=57, copies=1)

    def test_drawer_requires_fresh_ticket_and_only_pulses_once(self):
        key = b"test-key"
        for pin, mode in ((2, 0), (5, 1)):
            def start():
                return Agent(self.queue, self.origin, 12, self.db, drawer_key=key, drawer_pin=pin)

            agent = start()
            job = str(pin) * 32

            def signed(agent, age=0):
                issued = int(time.time()) - age
                message = f"drawer:12:{pin}:{agent.drawer_session}:{job}:{issued}".encode()
                ticket = dict(issued=issued, signature=hmac.digest(key, message, "sha256").hex())
                return dict(self.payload, job=job, ticket=ticket)

            self.api.WritePrinter.reset_mock()
            payload = signed(agent)
            self.assertEqual(self.agent.process("/drawer", payload)[0], 403)
            for bad in (self.payload, signed(agent, 20), dict(payload, job="b"*32),
                        dict(payload, ticket=dict(payload["ticket"], signature="0"*64))):
                self.assertEqual(agent.process("/drawer", bad)[0], 403)
            self.api.WritePrinter.assert_not_called()
            for path in ("/test", "/receipt"):
                self.assertEqual(agent.process(path, payload)[0], 200)
                self.assertNotIn(b"\x1bp", self.api.WritePrinter.call_args.args[1])
            self.assertEqual(agent.process("/drawer", payload), (200, "queued"))
            self.assertEqual(self.api.WritePrinter.call_args.args[1], bytes((27, 112, mode, 50, 250)))
            agent.process("/drawer", payload)
            restarted = start()
            self.assertEqual(restarted.process("/drawer", payload)[0], 403)
            restarted.process("/drawer", signed(restarted))
            self.assertEqual(self.api.WritePrinter.call_count, 3)

    def test_format_and_controls(self):
        for width, columns in ((57, 32), (58, 32), (80, 48)):
            data = receipt_bytes("Café × 2\n₱12.00\n" + "x"*90, width, 2)
            self.assertTrue(data.startswith(b"\x1b@Cafe x 2\nPHP 12.00"))
            self.assertIn(b"** COPY **", data)
            self.assertLessEqual(max(map(len, data.splitlines())), columns)
        for invalid in (dict(text="x\x1bp"), dict(text="\x00"), dict(width=72),
                        dict(copies=True), dict(copies=4), dict(text="茶")):
            with self.assertRaises(ValueError):
                self.agent.process("/receipt", dict(self.payload, **invalid))
        self.api.WritePrinter.assert_not_called()

    def test_align_amount_and_reject_paper_out(self):
        ticket = receipt_bytes("Amount due\t₱104.55", 57, 1)
        self.assertIn(b"Amount due            PHP 104.55", ticket)
        self.api.GetPrinter.return_value["Status"] = 0x10
        with self.assertRaises(OSError):
            self.agent.process("/status", self.payload)
        self.api.WritePrinter.assert_not_called()

    def test_concurrent_retry_and_restart(self):
        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(lambda _: self.agent.process("/receipt", self.payload), range(6)))
        again = Agent(self.queue, self.origin, 12, self.db)
        self.assertEqual(again.process("/receipt", self.payload), (200, "queued"))
        self.api.WritePrinter.assert_called_once()
        self.api.EndDocPrinter.assert_called_once()

    def test_offline_before_submission(self):
        self.api.GetPrinter.return_value["Status"] = 0x80
        with self.assertRaises(OSError):
            self.agent.process("/receipt", self.payload)
        self.api.WritePrinter.assert_not_called()
        self.api.GetPrinter.return_value["Status"] = 0
        self.assertEqual(self.agent.process("/receipt", self.payload), (200, "queued"))

    def test_partial_write_is_never_replayed(self):
        self.api.WritePrinter.side_effect = lambda handle, data: 3
        for _ in range(2):
            self.assertEqual(self.agent.process("/receipt", self.payload), (200, "uncertain"))
        self.api.AbortPrinter.assert_called_once()
        self.api.WritePrinter.assert_called_once()

    def test_http_pairing_and_scope(self):
        server = ThreadingHTTPServer((HOST, 0), Handler)
        server.agent = self.agent
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def send(path, method="POST", payload=None, **overrides):
            client = http.client.HTTPConnection(*server.server_address, timeout=3)
            headers = {"Origin": self.origin, "Authorization": "Bearer " + self.agent.token,
                       "Content-Type": "application/json", **overrides}
            try:
                client.request(method, path, json.dumps(payload or self.payload), headers)
                response = client.getresponse()
                return response.status, response.read()
            finally:
                client.close()

        self.assertEqual(send("/receipt", "OPTIONS", Authorization="")[0], 200)
        self.assertEqual(send("/receipt", Origin="https://other.example")[0], 403)
        self.assertEqual(send("/receipt", Host="other.example")[0], 403)
        self.assertEqual(send("/receipt", Authorization="")[0], 403)
        self.assertEqual(send("/receipt", payload=dict(self.payload, profile=13))[0], 403)
        self.assertEqual(send("/status")[0], 200)
        self.api.WritePrinter.assert_not_called()
        self.assertEqual(send("/test")[0], 200)
        self.assertIn(b"TEST ONLY", self.api.WritePrinter.call_args.args[1])
        self.assertEqual(send("/receipt")[0], 200)
        self.assertEqual(self.api.WritePrinter.call_count, 2)
