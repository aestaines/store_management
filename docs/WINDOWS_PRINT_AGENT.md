# Windows receipt printing

Use one Windows cashier PC, one assigned thermal receipt profile and one ESC/POS queue. Start with USB. The printer must accept RAW ESC/POS data through its installed Windows queue. The agent does not install drivers, discover Bluetooth devices, cut paper or open a cash drawer. Kitchen and kiosk profiles do not use this route.

## First setup

1. Install the printer in Windows using the manufacturer's driver. Confirm its self-test works and note the queue name.
2. In **Settings → Printers**, assign an active **POS receipt** printer to this branch and terminal. Choose **57 mm**, **58 mm** or **80 mm** roll. The first two use 32 characters per line and the last uses 48. Use one copy initially. A4 layouts use the browser.
3. Open the terminal and click the plug icon. Note the printer ID and the exact POS origin displayed. If the icon is missing, verify the active receipt assignment, reload and reacquire the terminal.
4. In PowerShell on the cashier PC, from the project root with the virtual environment active, install the Windows dependency once and list the queues.

```powershell
python -m pip install pywin32
python scripts/print_agent.py --list
```

5. Run the agent as the signed-in cashier. For a local POS at http://127.0.0.1:8000 use the following command.

```powershell
python scripts/print_agent.py
```

For another origin, pass the exact scheme, host and port without the POS path or a trailing slash. For example, for a POS opened at http://localhost:8000 use the following command.

```powershell
python scripts/print_agent.py --origin http://localhost:8000
```

Remote ERP sites require HTTPS. Only use a trusted ERP origin. To skip the prompts on later runs, supply the exact Windows queue and the numeric ERP printer ID, for example `--printer "POS-58" --profile 7`.

6. Select the queue number, then enter the **printer ID** shown under the plug icon. These can be different numbers. Keep the console open and the pairing code private.
7. In the plug dialog enter the pairing code and choose **Check queue**. Allow local access for the trusted ERP site if prompted. Verify the Windows queue name before using **Test print**. Check both paper edges and the total. The test consumes no stock and records no sale.
8. Choose **Enable silent printing**, close the dialog and turn **Auto-print on**. A green plug indicates pairing. The separate printer icon still tests the browser path. Pair again after page reload, profile change or agent restart. Use **Use browser** to disconnect. Stop the agent with Ctrl+C.

## Checkout and recovery

- A completed checkout supplies the server-rendered receipt. The agent sends printable text to Windows, using PHP for the peso symbol and simplifying accents. For unsupported characters, images, or a different font width use the browser copy.
- **Submitted** means Windows accepted the bytes. Check the paper and queue for delivery. A driver can retain a job while disconnected. Do not charge again.
- On timeout, partial write or an offline warning, inspect the Windows queue and the physical printer first. If another copy is needed, select **Print browser copy**. It is marked REPRINT. For a closed sale use the existing authorized transaction reprint.
- The agent binds only to 127.0.0.1 on port 17853 and accepts one exact origin, profile and temporary bearer code. Never expose this port to the LAN. Pair only on a trusted cashier computer. There is no need to change Django CORS settings.
- The local ledger in `%LOCALAPPDATA%\AESBizNiz\jobs.sqlite3` records the origin, job ID and state. It stores no receipt text. A claimed job is never automatically replayed on that Windows account, including after a crash. Changing PC, Windows account or origin changes the ledger scope. Browser prints are outside that ledger.
