# Driving a session

`sessions.py open <name>` prints an `endpoint` such as `http://127.0.0.1:41235`. Every driver below attaches to that endpoint over the Chrome DevTools Protocol (CDP) and acts in the profile's own browser context, with its cookies and sign-ins. None of them may launch the profile itself (rule 9 in SKILL.md).

Always write the endpoint with `127.0.0.1`, never `localhost`. Chrome listens on IPv4 only, and `localhost` can resolve to `::1` first.

## playwright-cli

[playwright-cli](https://github.com/microsoft/playwright-cli) is Microsoft's command-line driver for coding agents. Each attached browser is a named session, which suits several accounts at once.

```bash
playwright-cli attach --cdp=http://127.0.0.1:41235 --session=shop-admin
playwright-cli -s=shop-admin tab-new https://staging.shop.test/orders
playwright-cli -s=shop-admin snapshot
playwright-cli -s=shop-admin click e21
playwright-cli -s=shop-admin detach        # the browser keeps running
```

- Use the same name in `--session` as the session, so `-s=<name>` always means the same identity.
- After `sessions.py stop` or a restart the endpoint changes. Attach again with the new endpoint.
- `close`, `close-all`, `kill-all`, `delete-data` and `open` act on browsers playwright-cli launched. Never use them on an attached session. Use `detach`, then `sessions.py stop`.
- Do not run `playwright-cli list --all`. It prints the names and email addresses of every profile in the person's everyday browsers.
- playwright-cli writes snapshots and logs to `.playwright-cli/` in the working directory. Make sure the project ignores it in git; snapshots contain page text.
- In a signed-in session, avoid `cookie-*`, `localstorage-*` and `sessionstorage-*` commands, which print values. Use `sessions.py inspect <name>` instead.
- If `playwright-cli` is missing, recent Playwright versions include it: try `npx --no-install playwright cli --help` in the project. Otherwise ask the person before installing it globally (`npm install -g @playwright/cli@latest`).

## The Playwright MCP server

The MCP server binds to one CDP endpoint when the agent starts it. Give it a fixed port, open sessions on that port, and switch sessions behind it.

1. Pick a free port for this setup, for example 9333, and keep it. Different projects that run at the same time need different ports.
2. Register the MCP with that endpoint. The `--` keeps the agent's CLI from reading the MCP's flags.

   | Agent | Command |
   | --- | --- |
   | Claude Code | `claude mcp add playwright -- npx @playwright/mcp@latest --cdp-endpoint http://127.0.0.1:9333` (default scope: this project) |
   | Codex CLI | `codex mcp add playwright -- npx @playwright/mcp@latest --cdp-endpoint http://127.0.0.1:9333` (shared by all projects) |
   | Antigravity CLI | `agy mcp add playwright -- npx @playwright/mcp@latest --cdp-endpoint http://127.0.0.1:9333` |

   Other clients take the same `command` and `args` in their MCP JSON. An existing `playwright` entry without `--cdp-endpoint` launches a separate, signed-out browser. Ask the person before replacing it. Restart or reconnect the MCP after the change.
3. Pin each session to the port, or pass it when opening.

   ```bash
   sessions.py set shop-admin --port 9333
   sessions.py open shop-admin                       # on 9333
   sessions.py open shop-buyer --port 9333 --replace # switch: stops shop-admin, opens shop-buyer there
   ```

   The MCP reconnects on its next tool call, verified with `@playwright/mcp` 0.0.87. Read the signed-in identity again after every switch.
4. **Check the binding before trusting the tools.** The tab list from the MCP's `browser_tabs` must match `sessions.py status <name>`. If it does not, the MCP is driving another browser: check its `--cdp-endpoint` and restart it.

Notes:

- The MCP works in the session's current tab. In a session the person is also using, create your own tab first (`browser_tabs` with action `new`).
- `--redact-url-params code,access_token,id_token` keeps those URL values out of tool results. `--secrets <dotenv file>` lets the MCP type secrets that the model never sees.
- It writes logs and snapshots to `.playwright-mcp/` in the working directory. Ignore that folder in git.
- Do not add `--isolated` or `--storage-state` next to `--cdp-endpoint`. They make the MCP work in a new, empty context inside the session's browser, without its sign-ins. `--user-data-dir` belongs to launching, not attaching.
- Only one session at a time sits behind one MCP. To drive two sessions at once, use playwright-cli or a script, or register a second MCP entry on a second port.

## Scripts

Python (`pip install playwright`, no browser download needed to attach):

```python
from playwright.sync_api import sync_playwright

ENDPOINT = "http://127.0.0.1:41235"  # from `sessions.py open <name>`

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp(ENDPOINT)
    context = browser.contexts[0]  # the profile's context: its cookies and sign-ins
    page = context.new_page()  # a tab of your own
    page.goto("https://staging.shop.test/orders")
    # ...
    page.close()
    browser.close()  # disconnects; the session keeps running
```

Node:

```js
import { chromium } from 'playwright';

const browser = await chromium.connectOverCDP(process.env.SESSION_ENDPOINT);
const context = browser.contexts()[0];
const page = await context.newPage();
await page.goto('https://staging.shop.test/orders');
// ...
await page.close();
await browser.close(); // disconnects only
```

- `browser.new_context()` / `browser.newContext()` is a blank, incognito-like context without the sign-ins. Use it only for a storage state, as in [storage-state.md](storage-state.md).
- Take the endpoint from `sessions.py status <name>` at run time rather than hard-coding it. Pin a port (`create --port` or `set --port`) when a script needs a stable one.
- For several identities at once, connect to each session's endpoint. Each connection is independent.
- Set `NO_PROXY=127.0.0.1` if the environment defines an HTTP proxy, so the client does not send the CDP connection to the proxy.

## Headed or headless

Sessions open in a window by default. The person can watch, step in and sign in. `--headless` suits your own apps, CI and machines without a display, with these trade-offs:

- Headless Chrome reports `navigator.webdriver = true`, and some sites block or challenge it. Sign in headed.
- On Linux, headless and headed runs of one profile share the same OS-keyring cookie encryption (checked with Chrome 157), so a session signed in headed keeps working headless.
- A running browser keeps its mode. Stop it before opening it in the other mode.
