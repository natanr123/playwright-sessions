"""End-to-end tests with a real, headless Chrome (or Edge/Chromium)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import CLI

pytestmark = pytest.mark.chrome


def fingerprint(state: dict[str, Any]) -> str:
    cookies = sorted((c["name"], c["value"], c["domain"], c["path"], c["sameSite"]) for c in state["cookies"])
    origins = sorted(
        (o["origin"], sorted((i["name"], i["value"]) for i in o["localStorage"])) for o in state["origins"]
    )
    return hashlib.sha256(json.dumps([cookies, origins]).encode()).hexdigest()


def assert_no_values(result: Any) -> None:
    """Command output may name cookies and keys, never their values."""
    text = json.dumps(result)
    for value in ("cookie-secret-value", "local-storage-secret"):
        assert value not in text


def visit(cli: CLI, name: str, url: str) -> None:
    """Open the page in the session and give its script a moment to store data."""
    cli("open", name, url)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if cli("inspect", name)["cookies"] >= 2:
            return
        time.sleep(0.2)
    raise AssertionError("the page did not set its cookies")


def test_lifecycle_and_storage_state(cli: CLI, home: Path, site: str, tmp_path: Path) -> None:
    listing = cli("list")
    assert listing["home"] == str(home) and listing["sessions"] == []
    assert not home.exists(), "listing must not create the store"

    created = cli("create", "app-admin", "--purpose", "local app, admin", "--headless")
    assert created["created"] == "app-admin"

    opened = cli("open", "app-admin", f"{site}/?token=SECRET#frag")
    assert opened["status"] == "running"
    assert opened["reused"] is False
    assert opened["endpoint"].startswith("http://127.0.0.1:")
    assert "SECRET" not in json.dumps(opened)
    version = json.loads(urllib.request.urlopen(opened["endpoint"] + "/json/version", timeout=5).read())
    assert "Chrome" in version["Browser"] or "Edg" in version["Browser"]

    if os.name != "nt":
        session = home / "sessions" / "app-admin"
        for path in (home, home / "sessions", session, session / "profile"):
            assert stat.S_IMODE(path.stat().st_mode) == 0o700, path
        for path in (session / "session.json", session / "runtime.json", session / "chrome.log"):
            assert stat.S_IMODE(path.stat().st_mode) == 0o600, path

    again = cli("open", "app-admin", f"{site}/")
    assert again["reused"] is True
    assert again["endpoint"] == opened["endpoint"]
    visit(cli, "app-admin", f"{site}/")

    overview = cli("inspect", "app-admin")
    assert_no_values(overview)
    assert {"sid", "pref"} <= set(overview["domains"][0]["names"])

    exported = cli("export-state", "app-admin", "--origin", site)
    assert exported["cookies"] == 2
    assert exported["origins"] == [{"origin": site, "localStorage_keys": 2}]
    assert_no_values(exported)
    state_file = Path(exported["path"])
    if os.name != "nt":
        assert stat.S_IMODE(state_file.stat().st_mode) == 0o600
    state = json.loads(state_file.read_text())
    assert {c["name"] for c in state["cookies"]} == {"sid", "pref"}
    assert {i["name"] for i in state["origins"][0]["localStorage"]} == {"auth_token", "theme"}

    cli("create", "app-copy", "--headless")
    cli("open", "app-copy")
    imported = cli("import-state", "app-copy", str(state_file))
    assert imported["cookies"] == 2
    assert_no_values(imported)
    copy_file = tmp_path / "copy.json"
    cli("export-state", "app-copy", "--origin", site, "--out", str(copy_file))
    assert fingerprint(json.loads(copy_file.read_text())) == fingerprint(state)

    tabs_before = cli("status", "app-admin")["tabs"]
    cli("export-state", "app-admin", "--origin", "https://example.com", "--out", str(tmp_path / "other.json"))
    assert cli("status", "app-admin")["tabs"] == tabs_before, "export must not leave tabs behind"

    stopped = cli("stop", "app-admin")
    assert stopped["results"][0]["stopped"] is True
    assert cli("status", "app-admin")["status"] == "stopped"
    assert cli("stop", "app-admin")["results"][0]["stopped"] is False

    reopened = cli("open", "app-admin", f"{site}/")
    assert reopened["reused"] is False
    assert cli("inspect", "app-admin")["cookies"] >= 2, "sign-ins must survive a restart"

    assert "Stop it first" in cli.fails("remove", "app-admin", "--yes")
    cli("stop", "--all")
    assert "--yes" in cli.fails("remove", "app-admin")
    cli("remove", "app-admin", "--yes")
    assert [s["session"] for s in cli("list")["sessions"]] == ["app-copy"]


def test_pinned_port_replace_and_conflicts(cli: CLI) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    cli("create", "alice", "--headless", "--port", port)
    cli("create", "bob", "--headless")
    assert cli("open", "alice")["endpoint"] == f"http://127.0.0.1:{port}"
    assert cli("status", "alice")["pinned_port"] == int(port)

    assert "used by session 'alice'" in cli.fails("open", "bob", "--port", port)
    replaced = cli("open", "bob", "--port", port, "--replace")
    assert replaced["endpoint"] == f"http://127.0.0.1:{port}"
    assert "stopped alice" in replaced["warnings"][0]
    assert cli("status", "alice")["status"] == "stopped"
    assert "Stop it first to move it" in cli.fails("open", "bob", "--port", "1999")

    with socket.socket() as squatter:
        squatter.bind(("127.0.0.1", 0))
        squatter.listen(1)
        taken = str(squatter.getsockname()[1])
        assert "another program" in cli.fails("open", "alice", "--port", taken)


def test_concurrent_opens_start_one_browser(cli: CLI, home: Path) -> None:
    cli("create", "shared", "--headless")
    env = {**os.environ, "PLAYWRIGHT_SESSIONS_HOME": str(home)}
    script = Path(__file__).resolve().parents[1] / "skills" / "playwright-sessions" / "scripts" / "sessions.py"
    runs = [
        subprocess.Popen([sys.executable, str(script), "open", "shared"], stdout=subprocess.PIPE, env=env, text=True)
        for _ in range(3)
    ]
    results = [json.loads(run.communicate(timeout=120)[0]) for run in runs]
    assert len({r["endpoint"] for r in results}) == 1
    assert sorted(r["reused"] for r in results) == [False, True, True]


def test_profile_held_by_another_browser(cli: CLI, home: Path, sessions: ModuleType) -> None:
    cli("create", "manual", "--headless")
    executable = sessions.find_browser(None, None)[1]
    profile = home / "sessions" / "manual" / "profile"
    other = subprocess.Popen(
        [str(executable), f"--user-data-dir={profile}", "--headless=new", "--no-first-run", "about:blank"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while cli("status", "manual")["status"] != "busy":
            assert time.monotonic() < deadline, "the hand-started browser never took the profile"
            time.sleep(0.2)
        assert "without a DevTools endpoint" in cli.fails("open", "manual")
        assert "did not start" in cli.fails("stop", "manual")
        assert "is running" in cli.fails("remove", "manual", "--yes")
    finally:
        other.terminate()
        other.wait(20)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_export_refuses_unignored_path_in_repo(cli: CLI, site: str, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "playwright" / ".auth").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    cli("create", "tester", "--headless")
    visit(cli, "tester", f"{site}/")
    target = repo / "playwright" / ".auth" / "tester.json"
    error = cli.fails("export-state", "tester", "--origin", site, "--out", str(target))
    assert "not ignored by git" in error
    assert not target.exists()
    (repo / ".gitignore").write_text("playwright/.auth/\n")
    assert cli("export-state", "tester", "--origin", site, "--out", str(target))["cookies"] == 2
    assert "exists" in cli.fails("export-state", "tester", "--origin", site, "--out", str(target))


def test_doctor(cli: CLI) -> None:
    cli("create", "checked", "--headless")
    report = cli("doctor")
    assert report["result"] in ("ok", "warn")
    assert {c["check"] for c in report["checks"]} >= {"python", "browser", "session folder"}
    assert report["sessions"][0]["session"] == "checked"


def test_playwright_attaches_and_loads_exported_state(cli: CLI, site: str, tmp_path: Path) -> None:
    sync_api = pytest.importorskip("playwright.sync_api")
    cli("create", "pw", "--headless")
    visit(cli, "pw", f"{site}/")
    endpoint = cli("status", "pw")["endpoint"]
    state_file = tmp_path / "pw.json"
    cli("export-state", "pw", "--origin", site, "--out", str(state_file))

    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(endpoint)
        assert len(browser.contexts) == 1, "attach must expose the profile's own context"
        context = browser.contexts[0]
        assert {c["name"] for c in context.cookies(site)} == {"sid", "pref"}
        page = context.new_page()
        page.goto(f"{site}/")
        assert page.evaluate("localStorage.getItem('auth_token')") == "local-storage-secret"
        page.close()

        fresh = browser.new_context(storage_state=str(state_file))
        assert {c["name"] for c in fresh.cookies(site)} == {"sid", "pref"}
        blank = fresh.new_page()
        blank.route("**/*", lambda route: route.fulfill(body="<html></html>", content_type="text/html"))
        blank.goto(f"{site}/")  # served blank, so only the loaded state can provide the values
        assert blank.evaluate("localStorage.getItem('auth_token')") == "local-storage-secret"
        fresh.close()
        browser.close()

    assert cli("status", "pw")["status"] == "running", "closing a CDP connection must not stop the session"
