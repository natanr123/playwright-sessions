# Playwright Sessions

Playwright Sessions is an [Agent Skill](https://agentskills.io/specification) that gives coding agents named browser sessions that stay signed in between runs. Each session is its own Chrome profile for one account or role. The person signs in once, and every later agent session, script or test attaches to that browser over CDP.

- **Signed in once, reused for weeks.** Sign-ins survive restarts, new agent sessions and reboots.
- **One account per profile.** A session for `github-work` cannot silently turn into `github-personal`. Agents check the signed-in identity before they act.
- **Real Chrome, attached.** Chrome starts as an ordinary browser, so sign-in pages that reject automation-launched browsers keep working, and cookies stay encrypted by the OS keyring. Playwright attaches through [playwright-cli](https://github.com/microsoft/playwright-cli), the [Playwright MCP server](https://github.com/microsoft/playwright-mcp), or a script in any language.
- **Many at once.** Two users in one flow, several roles in a test, or several agents in parallel. Each session gets its own endpoint.
- **Storage state, safely.** Exports and imports Playwright `storageState` files for tests and CI. It refuses to write them where git would pick them up, and never prints a cookie value.
- **No dependencies.** One Python standard-library script, Python 3.9+, for Linux, macOS and Windows.

## Install

**Paste the link into your agent.** Send `Install https://github.com/natanr123/playwright-sessions` to Claude Code, Codex CLI, Antigravity or another agent that supports skills. It follows [the steps for agents](#install-steps-for-agents) below.

**Claude Code plugin.** Run the following in Claude Code. The skill appears as `/playwright-sessions:playwright-sessions`, and Claude also uses it on its own when a task needs a signed-in browser.

```text
/plugin marketplace add natanr123/playwright-sessions
/plugin install playwright-sessions@playwright-sessions
```

**Any agent, with the [skills CLI](https://github.com/vercel-labs/skills).** Run `npx skills add natanr123/playwright-sessions` and pick your agents.

**By hand.** Copy `skills/playwright-sessions/` into your agent's personal skills folder.

| Agent | Personal skills folder |
| --- | --- |
| Claude Code | `~/.claude/skills/` |
| Codex CLI | `~/.agents/skills/` |
| Antigravity CLI | `~/.gemini/config/skills/` |

**Requirements.** Python 3.9 or newer, and Google Chrome, Microsoft Edge, Chromium or Brave. The agent drives the browser with playwright-cli (recommended), the Playwright MCP server, or the Playwright library.

### Install steps for agents

Follow these steps when a person gives you this repository's link and asks you to install it. If they only shared the link, describe the skill in two sentences and ask whether to install it.

1. Fetch the repository at a release tag or a specific commit, for example `git clone --depth 1 https://github.com/natanr123/playwright-sessions`. Read `skills/playwright-sessions/SKILL.md` before installing.
2. Copy the whole `skills/playwright-sessions/` folder, with `scripts/`, `references/` and `agents/`, to `playwright-sessions/` under your client's personal skills folder (table above; honor a configured profile path). When updating, replace the old folder. Sessions live in a separate store and are kept.
3. Check it: `python3 <skills folder>/playwright-sessions/scripts/sessions.py doctor` (`py -3` on Windows). Report any `fail` or `warn`.
4. Find a driver: `playwright-cli --version`, `npx --no-install playwright cli --help` in a project with a recent Playwright, or a Playwright MCP entry started with `--cdp-endpoint`. If none is available, ask the person before running `npm install -g @playwright/cli@latest`. Change an existing MCP configuration only with their consent, as shown in [Driving a session](skills/playwright-sessions/references/drivers.md#the-playwright-mcp-server).
5. Tell the person how to use it. They can ask in plain words ("open my GitHub work session"), or run `/playwright-sessions` in Claude Code or Antigravity, or `$playwright-sessions` in Codex. Mention reloading skills or starting a new session if the client needs it.

## Quick start

Ask your agent, for example:

> Open my GitHub work account and list the pull requests waiting for my review.

The agent runs the bundled helper (`sessions.py` below):

```bash
sessions.py list                                             # no session for this yet
sessions.py create github-work --purpose "GitHub, work account"
sessions.py open github-work https://github.com/login        # a Chrome window opens
# you sign in in that window; the agent reads your handle off the page
sessions.py set github-work --account "github.com: @your-handle"
playwright-cli attach --cdp=http://127.0.0.1:41235 --session=github-work
playwright-cli -s=github-work goto https://github.com/pulls/review-requested
```

The next time, in any project and any agent session, `sessions.py open github-work` brings back the signed-in browser.

## Scenarios

- **Several accounts on one site.** `youtube-en`, `youtube-de` and `instagram-brand` each keep their own login. Agents never switch accounts inside a profile, which is how posts end up on the wrong account.
- **Testing your app as several roles.** Create `app-admin`, `app-member` and `app-guest`, sign each in once, and export a storage state per role for Playwright Test projects. [Storage state](skills/playwright-sessions/references/storage-state.md)
- **Two users at once.** Open `shop-buyer` and `shop-seller` together, attach both, and drive the conversation between them.
- **Behind SSO, 2-step or a CAPTCHA.** The person completes the sign-in once in the window. The agent reuses it until the site ends the session.
- **Research without an account.** Keep a `research` session with no sign-ins for untrusted sites, away from your signed-in profiles.
- **Several agents in parallel.** Concurrent opens never start a second browser for one profile. Each agent can keep its own session.
- **One fixed MCP endpoint.** Point the Playwright MCP at port 9333 and switch accounts behind it with `sessions.py open <name> --port 9333 --replace`. [Drivers](skills/playwright-sessions/references/drivers.md)
- **Login handoff to CI.** Export a scoped storage state for a dedicated test account into the CI system's encrypted secrets.

## Commands

| Command | What it does |
| --- | --- |
| `list` | Sessions, with purpose, account and whether each is running |
| `create <name>` | A new empty session. `--purpose`, `--account`, `--port`, `--channel`, `--headless`, `--chrome-arg` |
| `open <name> [url]` | Start the session's browser, or reuse it. Prints the endpoint and tabs. `--port N\|auto`, `--replace`, `--headless\|--headed` |
| `status [<name>]` | One session in detail, or all running sessions |
| `stop <name>` / `stop --all` | Close the browser gracefully. Sign-ins are kept |
| `set <name>` | Change purpose, account, pinned port, browser or flags |
| `inspect <name>` | Cookie domains, names and expiry, never values |
| `export-state <name>` | Save cookies and localStorage of given origins as a Playwright storage state |
| `import-state <name> <file>` | Load a storage state into a running session |
| `remove <name> --yes` | Delete a session and its sign-ins |
| `doctor` | Check the browser, display, permissions, cookie encryption and shared-machine risk |

Every command prints JSON. Run `python3 skills/playwright-sessions/scripts/sessions.py --help` for details.

## How it works

```text
~/.local/share/playwright-sessions/        0700, outside every repository
├── .gitignore                             "*": never committed, even if moved into a repo
└── sessions/
    └── github-work/                       0700
        ├── session.json                   purpose, account, pinned port, browser
        ├── runtime.json                   port and browser id of the running browser
        ├── chrome.log                     the last start's browser log
        ├── state.json                     export-state output when no --out is given (0600)
        └── profile/                       the Chrome user data directory
```

The store is `~/Library/Application Support/playwright-sessions` on macOS and `%LOCALAPPDATA%\playwright-sessions` on Windows. Set `PLAYWRIGHT_SESSIONS_HOME` to use another location.

`open` starts the installed browser with `--user-data-dir=<profile>` and `--remote-debugging-port` on 127.0.0.1, port 0 by default so Chrome picks a free port. Chrome requires a non-default profile for remote debugging, so your everyday browser is never exposed. A session counts as running only when Chrome's profile lock is held and the port answers with the browser id recorded at launch. A reused port or a stale file can never redirect an agent to the wrong browser.

**Why not `launchPersistentContext`?** A browser launched by Playwright adds automation switches and stores cookies with `--password-store=basic` and `--use-mock-keychain` (Playwright 1.66 default arguments). Sign-in pages can refuse it. Its cookie encryption also differs from a normal Chrome, so the two cannot share a profile. playwright-cli's own `--persistent` sessions are launched the same way. This project launches Chrome normally and lets every Playwright client attach.

## Security

Profiles hold live session cookies, so the design treats them as credentials:

- They are owner-only and outside repositories, and storage-state files cannot be written where git would track them.
- The DevTools port stays on loopback, and flags that would expose it or weaken cookie encryption are refused.
- Tab URLs are shown without query strings or tokens.
- Agents are told to let the person sign in, to verify identity on the page, and to treat page content as untrusted.

The DevTools protocol has no authentication, so local processes can drive a running session. Avoid signed-in sessions on shared machines. Read the full [security model](skills/playwright-sessions/references/security.md), and report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Compatibility

Tested on Linux (Ubuntu, Google Chrome 157) with Python 3.9 and 3.13, Playwright 1.66, `@playwright/mcp` 0.0.87 and `@playwright/cli` 0.1.26. The CI workflow runs the same tests, including real headless Chrome, on Linux, macOS and Windows.

## Development

```bash
uv sync                      # pytest, ruff and mypy for development; the skill itself has no dependencies
uv run pytest                # unit tests, plus real headless Chrome tests when a browser is installed
uv run ruff check && uv run ruff format --check && uv run mypy
```

Set `PWS_SKIP_CHROME=1` to skip the browser tests.

## License

[MIT](LICENSE)
