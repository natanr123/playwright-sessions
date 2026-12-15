# Troubleshooting

Start with `sessions.py doctor` and `sessions.py status <name>`. A failed start includes the end of the session's `chrome.log`.

## Starting and stopping

- **"no display is available".** On Linux without `DISPLAY` or `WAYLAND_DISPLAY`, use `--headless`, or run the agent inside the desktop session.
- **"Chrome does not run as root with its sandbox".** Run as a regular user. In a throwaway container you may pass `--chrome-arg=--no-sandbox`, accepting the weaker isolation.
- **The browser exits at once from a Snap or Flatpak.** Their sandboxes reach only some folders. Snap, for example, blocks most folders outside your home folder. Install the `.deb`/`.rpm` Chrome, or keep sessions in a project inside your home folder.
- **`busy`.** A browser without a DevTools endpoint holds the profile, such as a window the person opened by hand. Ask them to close it; on macOS, quit Chrome with Cmd+Q, because closing the window leaves the app running. A browser that is still shutting down shows `busy` for a few seconds.
- **"port … is used by another program".** Choose another `--port`, or `auto`.
- **"did not stop".** The browser ignored the close request and SIGTERM. Retry with `stop <name> --force` to kill it. Chrome may then offer to restore pages on the next start.
- **"The profile was created by a newer version".** A session opened once with a newer channel (Beta, Dev, Canary) cannot go back. Keep each session on one channel with `set <name> --channel …`.

## Session folder

- **"no session folder applies".** The working folder is the home folder, its Desktop, Documents or Downloads folder, or a folder the user does not own, such as the system's `/tmp`, so it is not a project. Ask the person where to keep sessions, then run `init <folder>` and work from that folder. Setting `PLAYWRIGHT_SESSIONS_HOME` uses one folder everywhere.
- **"was not created by playwright-sessions for this user on this machine, in this place".** The session folder came from somewhere else (a cloned repository, an archive, another computer), was copied or moved (a renamed project folder, too), or the per-user record was lost. Show the person the output of `trust`. Run `trust --yes` only if they made the folder and accept the browsers, switches and extensions it lists.
- **"git tracks … file(s) inside".** Someone committed files into the session folder: the person, with `git add -f`, or a commit that came with `git pull`. The helper will not use the folder until the files are removed from the repository (`git rm -r --cached tmp/playwright-sessions`). If the person committed their sessions and pushed them, those sign-ins are exposed: they should sign out of those accounts everywhere. If they did not commit them, treat the sessions as tampered with and remove them.
- **"was not created in this session folder"**, or a session listed under `ignored`. A session folder was copied in from another session folder. Review it the same way with `trust`.
- **All sessions are gone.** Cleaning the project's `tmp/` folder deletes them with it: `rm -rf tmp`, `git clean -X`, or a build tool that empties `tmp/`. Create the sessions again, and keep `tmp/playwright-sessions/` out of such cleanups.
- **Sessions are missing in a worktree or subfolder.** A linked worktree uses the main checkout's session folder. A subfolder uses the nearest `tmp/playwright-sessions/` above it: up to the repository's root in a git repository, and below the home folder outside one. Outside a repository, a subfolder with none above it gets its own, so run the helper from the project's folder. A submodule is a repository of its own, with its own sessions. `sessions.py list` shows which folder is used (`home`) and why (`source`).
- **Sessions from version 0.1.** Version 0.1 kept every session in one per-user folder: `~/.local/share/playwright-sessions` on Linux, `~/Library/Application Support/playwright-sessions` on macOS and `%LOCALAPPDATA%\playwright-sessions` on Windows. `doctor` lists them. To keep them, review them with `sessions.py --home <that folder> trust` and confirm with `trust --yes`. Then use the folder from every project by setting `PLAYWRIGHT_SESSIONS_HOME` to it. Or move a stopped session's folder into a project's `tmp/playwright-sessions/sessions/` and run `trust` there. On macOS and Windows the old folder's `state` subfolder holds the record of the session folders you made, so when cleaning up, delete only its `sessions` folder.
- **Sessions from version 0.2.** Version 0.2 kept a project's sessions in `.playwright-sessions/` at the project's root. `doctor` lists them. To keep them, stop their browsers (`sessions.py --home <project>/.playwright-sessions stop --all`). Then move that folder to `tmp/playwright-sessions`, or its session folders into `tmp/playwright-sessions/sessions/` if that folder exists, and run `trust`, because the folder moved.

## Signing in

- **Google: "Couldn't sign you in. This browser or app may not be secure."** Google, and other sign-in pages, refuse a browser that automation controls. This happens when the person signs in while a driver is attached, or when a driver clicks "Sign in with Google". Run `signin <name> <url>`, which opens the session with no DevTools port, let the person sign in there, then `open` the session again.
- **`signin` says no display is available.** Signing in needs a visible window. Run it in a desktop session.
- **`open` says the sign-in window did not close.** A dialog may be open in it. Ask the person to close the window, or run `stop <name> --force`.
- **`status` says `busy` instead of `signing-in`.** The window was not started by `signin`, or its process changed. Ask the person to close it.

## Signed out unexpectedly

- **The profile was opened by Playwright's own launcher** (`launchPersistentContext`, the MCP with `--user-data-dir`, `playwright-cli open --profile`). That launcher stores cookies with different encryption, and the real sign-ins become unreadable. The person signs in again. From then on, always attach (rule 9).
- **Linux without the desktop keyring.** When Chrome cannot reach GNOME Keyring or KWallet (over SSH, in a bare TTY, from a service), it cannot decrypt cookies saved with the keyring. Run the session from the desktop session, which has `DBUS_SESSION_BUS_ADDRESS` set.
- **The site ended the session**: expiry, a new device or IP, a password change, or a login copied to another browser. The person signs in again: `signin <name> <url>`.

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
- **Sites that detect automation.** Headless Chrome reports `navigator.webdriver = true`, and some sites notice any attached DevTools client. Sign-ins and challenges are for the person, in a `signin` window.

## Platform notes

- **Windows.** Use `py -3` if `python3` is missing. A new session folder is limited to you, SYSTEM and Administrators with `icacls`, and so is one confirmed with `trust --yes`. Stopping falls back to `taskkill` for the verified process.
- **macOS.** The system `python3` from the Command Line Tools (3.9) is enough. Chrome is looked up in `/Applications` and `~/Applications`.
- **Linux.** Chrome, Edge, Chromium and Brave are looked up on `PATH`.
