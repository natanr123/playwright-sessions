# Changelog

All notable changes to this project are documented here. The project follows [Semantic Versioning](https://semver.org/).

## 0.4.0 - 2026-12-15

- New `signin <name> [url]` opens a session in an ordinary Chrome window without a DevTools port, for the person to sign in. No driver can attach to it and no program can read what they type, and sign-in pages that refuse a browser under automation, such as Google's ("This browser or app may not be secure"), see an ordinary browser. `open` then closes the window and reopens the session for driving. `status` and `list` show such a session as `signing-in`. `stop` closes the window only after checking that the recorded process still holds the profile and has it on its command line.
- Agents are told never to drive a sign-in page, and to let the person sign in through `signin`.
- Chrome starts with the same switches as a person's own launch script: `--disable-search-engine-choice-screen` is gone.

## 0.3.0 - 2026-12-15

- Sessions are kept in the project's own `tmp/` folder, in `tmp/playwright-sessions/`, where many projects keep local files, instead of `.playwright-sessions/`. The folder's own `.gitignore` keeps it out of git even where the project does not ignore `tmp/`. `doctor` lists sessions left in `.playwright-sessions/` and explains how to move them.
- The Docker warning recognizes `.dockerignore` entries such as `tmp/`.

## 0.2.1 - 2026-12-15

- Outside a git repository, the working folder is the project. Its sessions are kept in its `.playwright-sessions/` without a question. The agent asks only when it works in the home folder, its Desktop, Documents or Downloads folder, or a shared or system folder such as `/tmp`.
- A session folder made in the home folder (`init ~`) serves the home folder and those three folders, not every folder below the home folder.
- A git repository at the home folder, as some people keep for dotfiles, no longer makes the home folder the project of every folder below it.

## 0.2.0 - 2026-12-15

Sessions are now kept with each project. Version 0.1 kept them in one per-user folder; `doctor` lists any left there and explains how to keep them.

- Each project keeps its sessions in `.playwright-sessions/` at the root of its git repository, made on first use and ignored by git. A linked worktree uses the main checkout's folder. `--home` and `PLAYWRIGHT_SESSIONS_HOME` still choose one folder everywhere.
- Outside a git repository the place is not clear, so the agent asks the person and offers options. The new `init [folder]` command makes the chosen folder, and `~/.playwright-sessions` serves work outside projects.
- Only session folders the helper made for the user on this machine, in that place, are used. A folder that comes with a repository or an archive, or is copied or moved, is refused until the person reviews it with the new `trust` command, which lists its browser, switches and extensions.
- A session folder in which git tracks any file is refused, because `git pull` can write tracked files into it.
- Outside a repository, the search for a session folder never enters folders the user does not own, such as `/tmp`.
- On Windows, a new session folder is limited to the user, SYSTEM and Administrators.
- Warnings when a Docker build would copy the sessions, or when they are in a synced folder such as OneDrive or Dropbox.
- More refused Chrome switches (`--renderer-cmd-prefix`, `--gpu-launcher` and others that run another program), and a warning for `--load-extension`.
- playwright-cli is the default driver. When it is missing, the agent asks before installing it, and without permission for a global install it runs the CLI through `npx`.
- When playwright-cli cannot be used, the agent offers the Playwright MCP through an entry for the project only, never by changing the global entry. There are steps for Claude Code, Codex CLI and Antigravity CLI, and an explanation of why an MCP entry without `--cdp-endpoint` cannot reach a session.

## 0.1.0 - 2026-12-15

First release.

- `sessions.py`, a standard-library helper (Python 3.9+) to create, open, reuse, switch, stop, inspect and remove named Chrome sessions, with a `doctor` check.
- Real Chrome, Edge, Chromium or Brave started on a private profile with a loopback DevTools endpoint. Ports are automatic or pinned, `--replace` switches what sits on a fixed port, and liveness is verified by browser id.
- Playwright storage-state export and import with origin-scoped cookies, a git-ignore guard, owner-only files, and no network access from the blank origin pages.
- Agent instructions for playwright-cli, the Playwright MCP server and scripts, with security rules for sign-ins, identity checks and secrets.
- Install as a Claude Code plugin, with `npx skills add`, or by copying the skill folder.
