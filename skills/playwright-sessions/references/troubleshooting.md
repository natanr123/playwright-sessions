# Troubleshooting

Start with `sessions.py doctor` and `sessions.py status <name>`. A failed start includes the end of the session's `chrome.log`.

## Starting and stopping

- **"no display is available".** On Linux without `DISPLAY` or `WAYLAND_DISPLAY`, use `--headless`, or run the agent inside the desktop session.
- **"Chrome does not run as root with its sandbox".** Run as a regular user. In a throwaway container you may pass `--chrome-arg=--no-sandbox`, accepting the weaker isolation.
- **The browser exits at once from a Snap or Flatpak.** Their sandboxes block hidden folders such as `~/.local/share`. Install the `.deb`/`.rpm` Chrome, or set `PLAYWRIGHT_SESSIONS_HOME` to a visible folder in your home directory.
- **`busy`.** A browser without a DevTools endpoint holds the profile, such as a window the person opened by hand. Ask them to close it; on macOS, quit Chrome with Cmd+Q, because closing the window leaves the app running. A browser that is still shutting down shows `busy` for a few seconds.
- **"port … is used by another program".** Choose another `--port`, or `auto`.
- **"did not stop".** The browser ignored the close request and SIGTERM. Retry with `stop <name> --force` to kill it. Chrome may then offer to restore pages on the next start.
- **"The profile was created by a newer version".** A session opened once with a newer channel (Beta, Dev, Canary) cannot go back. Keep each session on one channel with `set <name> --channel …`.

## Signed out unexpectedly

- **The profile was opened by Playwright's own launcher** (`launchPersistentContext`, the MCP with `--user-data-dir`, `playwright-cli open --profile`). That launcher stores cookies with different encryption, and the real sign-ins become unreadable. The person signs in again. From then on, always attach (rule 9).
- **Linux without the desktop keyring.** When Chrome cannot reach GNOME Keyring or KWallet (over SSH, in a bare TTY, from a service), it cannot decrypt cookies saved with the keyring. Run the session from the desktop session, which has `DBUS_SESSION_BUS_ADDRESS` set.
- **The site ended the session**: expiry, a new device or IP, a password change, or a login copied to another browser. Sign in again in the session window.

## Attaching

- **The MCP tools show other tabs than `status`.** The MCP is not attached to this session. Check its `--cdp-endpoint` (`127.0.0.1` and the right port), and restart it after any change. Without `--cdp-endpoint` it silently launches a separate browser.
- **`localhost` refuses the connection.** Chrome listens on IPv4 only. Use `127.0.0.1`.
- **A proxy is set.** Set `NO_PROXY=127.0.0.1` so the Playwright client connects directly.
- **The endpoint changed.** Each start chooses a free port unless one is pinned. Attach again, or pin with `set <name> --port <port>`.

## Pages

- **A click times out on a visible, enabled element.** Focus it and press Enter, or click it from JavaScript (`el.click()`).
- **A page stays half loaded**, with `document.readyState` stuck at `loading`. Reload it.
- **A menu draws its frame before its entries.** Wait for the entry itself before counting or clicking.
- **A "Leave site?" (`beforeunload`) dialog blocks navigation.** Accept it (`page.once("dialog", lambda d: d.accept())` before `goto`, or the driver's dialog command).
- **"Open xdg-open?" or "Open app?" blocks every click.** A site is opening its desktop app (`tiktok://`, `zoommtg://`). Press Cancel. To allow it permanently for one site, stop the session and add the origin and scheme under `protocol_handler.allowed_origin_protocol_pairs` in `profile/Default/Preferences`. Chrome rewrites that file on exit, so edit it only while the session is stopped.
- **Sites that detect automation.** Headless Chrome reports `navigator.webdriver = true`, and some sites notice any attached DevTools client. Do sign-ins and challenges headed, by the person.

## Platform notes

- **Windows.** Use `py -3` if `python3` is missing. The store is `%LOCALAPPDATA%\playwright-sessions`, private through the folder's default access control list. Stopping falls back to `taskkill` for the verified process.
- **macOS.** The system `python3` from the Command Line Tools (3.9) is enough. Chrome is looked up in `/Applications` and `~/Applications`.
- **Linux.** Chrome, Edge, Chromium and Brave are looked up on `PATH`.
