from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "playwright-sessions"
SCRIPT = SKILL / "scripts" / "sessions.py"


def load_sessions() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pws_sessions", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True  # keep __pycache__ out of the skill folder, which installers copy
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def sessions() -> ModuleType:
    return load_sessions()


@pytest.fixture(autouse=True)
def private_state(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test gets its own record of trusted session folders, and never
    the developer's own store or settings."""
    monkeypatch.setenv("PLAYWRIGHT_SESSIONS_STATE", str(tmp_path_factory.mktemp("state")))
    monkeypatch.delenv("PLAYWRIGHT_SESSIONS_HOME", raising=False)


def browser_available() -> bool:
    if os.environ.get("PWS_SKIP_CHROME"):
        return False
    module = load_sessions()
    try:
        module.find_browser(None, None)
    except module.UserError:
        return False
    return True


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if browser_available():
        return
    skip = pytest.mark.skip(reason="no Chrome, Edge or Chromium installed, or PWS_SKIP_CHROME is set")
    for item in items:
        if "chrome" in item.keywords:
            item.add_marker(skip)


class CLI:
    """Runs sessions.py as a subprocess against a private store."""

    def __init__(self, home: Path) -> None:
        self.home = home

    def run(self, *args: str, timeout: float = 120) -> tuple[int, Any, str]:
        env = {**os.environ, "PLAYWRIGHT_SESSIONS_HOME": str(self.home)}
        process = subprocess.run(
            [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=timeout
        )
        output = json.loads(process.stdout) if process.stdout.strip() else None
        return process.returncode, output, process.stderr

    def __call__(self, *args: str, timeout: float = 120) -> Any:
        code, output, stderr = self.run(*args, timeout=timeout)
        assert code == 0, f"sessions.py {' '.join(args)} failed ({code}): {stderr}"
        return output

    def fails(self, *args: str) -> str:
        code, _, stderr = self.run(*args)
        assert code != 0, f"sessions.py {' '.join(args)} unexpectedly succeeded"
        return stderr


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "store"


@pytest.fixture
def cli(home: Path) -> Iterator[CLI]:
    runner = CLI(home)
    yield runner
    if (home / "sessions").is_dir():
        runner.run("stop", "--all", "--force")


PAGE = b"""<!doctype html><html><body><script>
document.cookie = 'sid=cookie-secret-value; path=/; max-age=86400; samesite=strict';
document.cookie = 'pref=dark; path=/';
localStorage.setItem('auth_token', 'local-storage-secret');
localStorage.setItem('theme', 'dark');
</script>signed in</body></html>"""


class _Site(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def site() -> Iterator[str]:
    """A local site that sets a cookie and localStorage, like a sign-in would."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
