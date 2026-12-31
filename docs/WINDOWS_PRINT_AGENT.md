# Windows receipt printing

Use one Windows cashier PC, one assigned thermal receipt profile and one ESC/POS queue. Start with USB. The printer must accept RAW ESC/POS data through its installed Windows queue. The standalone agent prints receipts only. Install drivers and pair Bluetooth devices separately. Automatic cutting is disabled. Kitchen and kiosk profiles do not use this route.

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

## Optional cash drawer on a trusted Windows POS

Leave the drawer disabled until you confirm the printer and drawer manuals agree on the port, cable, voltage, pin and pulse timing. The agent sends ESC p for pin 2 or 5 with 100 ms on and 500 ms off. Disable any driver feature that opens the drawer automatically on print, including test prints and reprints.

1. Run `python manage.py migrate`. In **Settings → Printers**, edit the active thermal POS receipt profile assigned to the terminal. Choose the verified drawer pin and save.
2. On a trusted Windows PC already running the same Django project with database access and pywin32, stop the standalone agent. Run the following command with the actual printer profile ID in place of 7.

   ```powershell
   python manage.py run_drawer_agent --profile 7
   ```

3. Choose the Windows queue. The default origin is `http://127.0.0.1:8000`. Use `--origin` for the exact POS origin and optionally `--printer "POS-58"` for a named queue. Keep this window open. Never copy server secrets or database credentials to a cashier device just to enable this feature.
4. Reload the POS, reacquire the terminal and pair from the plug button with the new code. Repeat after restarting the agent or changing the pin or profile. Test printing should leave the drawer closed.

A new sale with a positive cash payment, including split tender, requests one pulse even with Auto-print off. Digital-only payments, reprints and duplicate checkout responses do not request a pulse. Tickets expire after 15 seconds and are specific to the agent session. The agent records jobs locally to prevent duplicate sends.

**Queued** means Windows accepted the job. A stalled queue may still send it later. If opening is unconfirmed, check the drawer and Windows queue before resuming work. Never repeat a sale to open the drawer. To disable, clear the pin, stop the drawer agent and return to the standalone receipt agent.
