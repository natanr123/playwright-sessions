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
from conftest import CLI, SCRIPT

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


SIGNIN = """\
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("pws_sessions", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
session = module.Store(Path(sys.argv[2])).get(sys.argv[3])
print(module.launch_signin(session, "about:blank", [], 60, headless=True))
"""


def test_signin_window_has_no_devtools_port(cli: CLI, home: Path, sessions: ModuleType) -> None:
    cli("create", "signer", "--headless")
    # `signin` needs a display, so start its browser headless through the helper's own function, in
    # a process that exits as the command does: the browser must not be a child of this test.
    command = [sys.executable, "-B", "-c", SIGNIN, str(SCRIPT), str(home), "signer"]
    started = subprocess.run(command, capture_output=True, text=True, timeout=120)
    assert started.returncode == 0, started.stderr
    pid = int(started.stdout)
    profile = home / "sessions" / "signer" / "profile"
    status = cli("status", "signer")
    assert (status["status"], status["pid"]) == ("signing-in", pid)
    assert "endpoint" not in status
    assert not (profile / "DevToolsActivePort").exists()
    assert sessions.runs_profile(pid, profile)
    if sys.platform.startswith("linux"):
        assert b"--remote-debugging" not in Path(f"/proc/{pid}/cmdline").read_bytes()
    assert "Wait until they are done" in cli.fails("export-state", "signer")
    if os.name == "nt":
        # Headless Chrome has no window to take a close request, so only a kill ends it here.
        assert cli("stop", "signer", "--force", "--timeout", "2")["results"][0]["method"] == "kill"
        return
    opened = cli("open", "signer")
    assert (opened["status"], opened["closed_signin_window"]) == ("running", True)
    assert not sessions.runs_profile(pid, profile)


STAND_IN = """#!{python}
import json, os, socket, sys, time
from pathlib import Path
profile = Path(next(arg.split("=", 1)[1] for arg in sys.argv if arg.startswith("--user-data-dir=")))
(profile / "SingletonLock").unlink(missing_ok=True)
(profile / "SingletonLock").symlink_to(f"{{socket.gethostname()}}-{{os.getpid()}}")
(profile / "argv.json").write_text(json.dumps(sys.argv[1:]))
time.sleep(60)
"""


@pytest.mark.skipif(os.name == "nt", reason="the stand-in takes Chrome's profile lock as on Linux and macOS")
def test_signin_restarts_a_running_session_without_a_port(
    cli: CLI, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli("create", "shop", "--headless")
    assert cli("open", "shop")["status"] == "running"
    # A visible window would open on the developer's desktop, so a stand-in plays the browser:
    # it holds the profile as Chrome does and records the switches it was given.
    stand_in = tmp_path / "browser"
    stand_in.write_text(STAND_IN.format(python=sys.executable))
    stand_in.chmod(0o755)
    cli("set", "shop", "--browser-path", str(stand_in))
    if sys.platform.startswith("linux"):
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        assert "no display" in cli.fails("signin", "shop")
        assert cli("status", "shop")["status"] == "running", "a refused signin stopped the session"
        monkeypatch.setenv("DISPLAY", ":99")
    out = cli("signin", "shop", "https://shop.test/login")
    assert (out["status"], out["reused"]) == ("signing-in", False)
    assert any("stopped the running browser" in warning for warning in out["warnings"])
    switches = json.loads((home / "sessions" / "shop" / "profile" / "argv.json").read_text())
    assert not any(switch.startswith("--remote-debugging") for switch in switches)
    assert switches[-2:] == ["--", "https://shop.test/login"]
    assert cli("signin", "shop")["reused"] is True
    assert cli("stop", "shop")["results"] == [{"session": "shop", "stopped": True, "method": "terminate"}]
    assert cli("status", "shop")["status"] == "stopped"
