# Security model

A session is the account. Its profile holds live session cookies that work without a password or a second factor. The aim is to keep each account in exactly one place, under the person's control, and out of transcripts, repositories and networks.

## What the helper enforces

- **A private store outside repositories.** The default is the per-user data folder. Directories are owner-only (0700) and files owner-only (0600), tightened on every `open`. The helper refuses a store owned by another user. The store carries a `.gitignore` of `*`, so even a store inside a repository is never staged.
- **Loopback only.** Chrome binds the DevTools port to 127.0.0.1. The helper refuses `--remote-debugging-address` and `--remote-allow-origins`, and its own client connects only to `ws://127.0.0.1`. Chrome rejects WebSocket connections that carry a web page's `Origin` (verified with Chrome 157), so websites cannot reach the port.
- **Its own browsers only.** A browser counts as the session's only if Chrome's profile lock is held and the DevTools port answers with the browser id recorded at launch. `stop` closes it through DevTools and falls back to signals only for that verified process. Nothing is matched by process name.
- **Safer launch flags.** Flags that change cookie encryption, disable web security or add automation markers are refused. Risky flags such as `--ignore-certificate-errors` and `--no-sandbox` are accepted with a warning.
- **No secrets in output.** Tab URLs lose their query, fragment and credentials, and long token-like path segments are redacted. `inspect` shows cookie names, domains and expiry, never values. `export-state` reports counts only.
- **Storage state stays out of git.** Export refuses a path in a repository unless git ignores it and it is untracked. Files are written atomically and owner-only. Cookies are limited to the requested origins unless `--all-cookies` is given.
- **No network from export and import.** The blank origin pages are answered locally, and every other request from them is blocked.
- **No programs from the working directory.** The browser, `git` and `taskkill` come from install paths or absolute `PATH` entries. A program planted in a cloned repository is never run in their place, even on Windows, which would otherwise search the current folder first.
- **No dependencies.** The helper uses only the Python standard library, so it pulls in no third-party code.

## What it cannot protect against

- **Other local processes and users.** The DevTools protocol has no authentication. Any process that can connect to 127.0.0.1 can drive a running session, including processes of other users on a shared machine. Same-user processes can read the profile from disk anyway. On shared machines, stop sessions when not in use and avoid signed-in sessions. `doctor` warns when other accounts run processes.
- **Weak cookie encryption without an OS keyring.** Chrome encrypts cookies with the OS keyring: GNOME Keyring or KWallet on Linux, Keychain on macOS, DPAPI on Windows. On a Linux machine without one it falls back to a fixed key, and anyone who can read the profile can read the cookies. `doctor` reports `cookie_encryption: basic` in that case.
- **Malware or a compromised account on the machine.** It can read profiles and reach the port.
- **Backups and sync.** Full-disk or home-folder backups include the store. Exclude it if your backups are less protected than the machine.
- **The agent itself.** The rules in SKILL.md (sign-ins by the person, identity checks, confirmation before acting, no secrets in chat, page content treated as data) depend on the agent following them. Prompt injection from web pages is the main risk. Keep signed-in sessions on the sites the task needs.

## Reporting a vulnerability

See [SECURITY.md](https://github.com/natanr123/playwright-sessions/blob/main/SECURITY.md) in the repository.
