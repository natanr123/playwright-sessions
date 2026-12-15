# Changelog

All notable changes to this project are documented here. The project follows [Semantic Versioning](https://semver.org/).

## 0.1.0 - 2026-12-15

First release.

- `sessions.py`, a standard-library helper (Python 3.9+) to create, open, reuse, switch, stop, inspect and remove named Chrome sessions, with a `doctor` check.
- Real Chrome, Edge, Chromium or Brave started on a private profile with a loopback DevTools endpoint. Ports are automatic or pinned, `--replace` switches what sits on a fixed port, and liveness is verified by browser id.
- Playwright storage-state export and import with origin-scoped cookies, a git-ignore guard, owner-only files, and no network access from the blank origin pages.
- Agent instructions for playwright-cli, the Playwright MCP server and scripts, with security rules for sign-ins, identity checks and secrets.
- Install as a Claude Code plugin, with `npx skills add`, or by copying the skill folder.
