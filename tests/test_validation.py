"""Input validation, redaction and file-safety helpers."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")


@pytest.mark.parametrize("name", ["a", "github-work", "app.admin", "x_1", "a" * 64, "9to5"])
def test_valid_session_names(sessions: ModuleType, name: str) -> None:
    assert sessions.session_name(name) == name


@pytest.mark.parametrize(
    "name",
    ["", "A", "Work", "-x", "x-", ".x", "x.", "a..b", "a/b", "a\\b", "a b", "a" * 65, "con", "nul.txt", "lpt1", "ü"],
)
def test_invalid_session_names(sessions: ModuleType, name: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        sessions.session_name(name)


def test_ports(sessions: ModuleType) -> None:
    assert sessions.port_number("9333") == 9333
    assert sessions.port_or_auto("auto") == 0
    for bad in ("80", "0", "65536", "x", "-1"):
        with pytest.raises(argparse.ArgumentTypeError):
            sessions.port_number(bad)


@pytest.mark.parametrize("url", ["about:blank", "https://github.com/", "http://127.0.0.1:3000/login?next=/"])
def test_accepted_urls(sessions: ModuleType, url: str) -> None:
    assert sessions.http_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,x",
        "chrome://settings",
        "--remote-allow-origins=*",
        "http://",
        "https://a b",
        "https://example.com/\nx",
    ],
)
def test_rejected_urls(sessions: ModuleType, url: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        sessions.http_url(url)


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        ("https://App.Example.com/path?q=1", "https://app.example.com"),
        ("https://example.com:443", "https://example.com"),
        ("http://example.com:80/", "http://example.com"),
        ("http://127.0.0.1:3000/x", "http://127.0.0.1:3000"),
        ("http://[::1]:8080/", "http://[::1]:8080"),
    ],
)
def test_origins(sessions: ModuleType, value: str, origin: str) -> None:
    assert sessions.web_origin(value) == origin


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://github.com/settings", "https://github.com/settings"),
        ("https://app.example.com/cb?code=SECRET&state=x", "https://app.example.com/cb?…"),
        ("https://app.example.com/#access_token=SECRET", "https://app.example.com/?…"),
        ("https://user:pass@example.com/", "https://example.com/"),
        ("https://example.com/reset/" + "a" * 40, "https://example.com/reset/<redacted>"),
        (
            "https://youtube.com/channel/UCabcdefghijklmnopqrstuv",
            "https://youtube.com/channel/UCabcdefghijklmnopqrstuv",
        ),
        ("about:blank", "about:blank"),
        ("chrome://newtab/", "chrome://newtab/"),
        ("chrome-extension://abc/page.html?x=1", "chrome-extension:"),
    ],
)
def test_redact_url(sessions: ModuleType, url: str, shown: str) -> None:
    assert sessions.redact_url(url) == shown
    assert "SECRET" not in sessions.redact_url(url)


@pytest.mark.parametrize(
    "flag",
    [
        "--remote-allow-origins=*",
        "--remote-debugging-address=0.0.0.0",
        "--REMOTE-ALLOW-ORIGINS=*",
        "--user-data-dir=/tmp/x",
        "--remote-debugging-port=9222",
        "--password-store=basic",
        "--disable-web-security",
        "--profile-directory=Profile 1",
        "--headless",
    ],
)
def test_forbidden_flags(sessions: ModuleType, flag: str) -> None:
    with pytest.raises(sessions.UserError, match="not allowed"):
        sessions.check_flags([flag])


@pytest.mark.parametrize("flag", ["-remote-allow-origins=*", "/remote-allow-origins=*", "about:blank", "--", "--a\nb"])
def test_non_switch_arguments(sessions: ModuleType, flag: str) -> None:
    with pytest.raises(sessions.UserError, match="one Chrome switch"):
        sessions.check_flags([flag])


def test_flag_warnings(sessions: ModuleType) -> None:
    assert sessions.check_flags(["--lang=de", "--window-size=1280,800"]) == []
    warnings = sessions.check_flags(["--ignore-certificate-errors"])
    assert len(warnings) == 1
    assert "TLS" in warnings[0]


def test_cookie_matching(sessions: ModuleType) -> None:
    hosts = {"app.example.com"}
    assert sessions.cookie_matches(".example.com", hosts)
    assert sessions.cookie_matches("app.example.com", hosts)
    assert sessions.cookie_matches("api.app.example.com", hosts)
    assert not sessions.cookie_matches("example.org", hosts)
    assert not sessions.cookie_matches("badexample.com", hosts)
    assert not sessions.cookie_matches(".com", {"example.org"})


def test_cookie_conversion_round_trip(sessions: ModuleType) -> None:
    cdp = {
        "name": "sid",
        "value": "v",
        "domain": ".example.com",
        "path": "/",
        "expires": 1893456000.5,
        "size": 4,
        "httpOnly": True,
        "secure": True,
        "session": False,
        "sameSite": "None",
        "priority": "Medium",
        "sourceScheme": "Secure",
        "sourcePort": 443,
    }
    playwright = sessions.to_playwright_cookie(cdp)
    assert playwright == {
        "name": "sid",
        "value": "v",
        "domain": ".example.com",
        "path": "/",
        "expires": 1893456000.5,
        "httpOnly": True,
        "secure": True,
        "sameSite": "None",
    }
    back = sessions.to_cdp_cookie(playwright)
    assert back["expires"] == 1893456000.5
    assert back["sameSite"] == "None"


def test_session_cookies_and_default_same_site(sessions: ModuleType) -> None:
    cookie = {"name": "a", "value": "b", "domain": "x.test", "path": "/", "expires": -1, "session": True}
    converted = sessions.to_playwright_cookie(cookie)
    assert converted["expires"] == -1
    assert converted["sameSite"] == "Lax"
    assert "expires" not in sessions.to_cdp_cookie(converted)
    assert sessions.to_cdp_cookie({"name": "a"}) is None


def test_cookie_overview_never_shows_values(sessions: ModuleType) -> None:
    cookies = [
        {"name": "sid", "value": "TOP-SECRET", "domain": ".example.com", "expires": 1893456000},
        {"name": "csrf", "value": "ALSO-SECRET", "domain": ".example.com", "expires": -1, "session": True},
    ]
    overview = sessions.cookie_overview(cookies)
    assert "SECRET" not in repr(overview)
    assert overview == [
        {
            "domain": ".example.com",
            "cookies": 2,
            "names": ["sid", "csrf"],
            "expires_last": "2030-01-01",
            "session_cookies": 1,
        }
    ]


@posix_only
def test_write_private_is_owner_only_and_atomic(sessions: ModuleType, tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    old = os.umask(0)
    try:
        sessions.write_private(target, b"one")
        sessions.write_private(target, b"two")
    finally:
        os.umask(old)
    assert target.read_bytes() == b"two"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


@posix_only
def test_harden_dir(sessions: ModuleType, tmp_path: Path) -> None:
    folder = tmp_path / "open"
    folder.mkdir(mode=0o755)
    os.chmod(folder, 0o755)  # noqa: S103 - the test needs a folder others can read
    assert "readable by other users" in sessions.harden_dir(folder, fix=False)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o755
    assert "restricted" in sessions.harden_dir(folder)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert sessions.harden_dir(folder) is None


def test_default_home(sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PLAYWRIGHT_SESSIONS_HOME", str(tmp_path / "custom"))
    assert sessions.default_home() == tmp_path / "custom"
    monkeypatch.delenv("PLAYWRIGHT_SESSIONS_HOME")
    home = sessions.default_home()
    assert home.name == "playwright-sessions"
    if sys.platform.startswith("linux"):
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
        assert sessions.default_home() == tmp_path / "xdg" / "playwright-sessions"
        monkeypatch.setenv("XDG_DATA_HOME", "relative/ignored")
        assert sessions.default_home() == Path.home() / ".local" / "share" / "playwright-sessions"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_storage_state_never_lands_in_git(sessions: ModuleType, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "auth").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    target = repo / "auth" / "admin.json"
    with pytest.raises(sessions.UserError, match="not ignored by git"):
        sessions.ensure_not_committable(target)
    (repo / ".gitignore").write_text("auth/\n")
    sessions.ensure_not_committable(target)
    tracked = repo / "tracked.json"
    tracked.write_text("{}")
    subprocess.run(["git", "-C", str(repo), "add", "-f", "tracked.json"], check=True)
    (repo / ".gitignore").write_text("auth/\ntracked.json\n")
    with pytest.raises(sessions.UserError, match="tracked by git"):
        sessions.ensure_not_committable(tracked)
    sessions.ensure_not_committable(tmp_path / "outside.json")


def test_store_suggests_close_names(sessions: ModuleType, tmp_path: Path) -> None:
    store = sessions.Store(tmp_path / "store").ensure()
    for name in ("github-work", "github-personal"):
        (store.sessions / name).mkdir()
        (store.sessions / name / "session.json").write_text('{"schema": 1}')
    with pytest.raises(sessions.UserError, match="Did you mean: github-work"):
        store.get("github-wrok")
    assert store.names() == ["github-personal", "github-work"]


@posix_only
def test_store_layout_is_private_and_self_ignoring(sessions: ModuleType, tmp_path: Path) -> None:
    store = sessions.Store(tmp_path / "store").ensure()
    for folder in (store.root, store.sessions):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert (store.root / ".gitignore").read_text().splitlines()[-1] == "*"
    assert "live sign-ins" in (store.root / "README.txt").read_text()


def test_mask_matches_reference(sessions: ModuleType) -> None:
    key = b"\x01\x80\xfe\x37"
    for size in (0, 1, 3, 4, 5, 9, 1000):
        data = os.urandom(size)
        expected = bytes(byte ^ key[i % 4] for i, byte in enumerate(data))
        assert sessions._mask(data, key) == expected


def test_doctor_exit_status_reports_failure(
    sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_browser(*_: object) -> None:
        raise sessions.UserError("no browser found")

    monkeypatch.setenv("PLAYWRIGHT_SESSIONS_HOME", str(tmp_path / "store"))
    monkeypatch.setattr(sessions, "find_browser", no_browser)
    assert sessions.main(["doctor"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["result"] == "fail"
    assert {"check": "browser", "status": "fail", "detail": "no browser found"} in report["checks"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable bits")
def test_find_program_ignores_relative_path_entries(
    sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    planted = tmp_path / "repo" / "git"
    planted.parent.mkdir()
    planted.write_text("#!/bin/sh\necho planted\n")
    planted.chmod(0o700)
    real = tmp_path / "bin" / "git"
    real.parent.mkdir()
    real.write_text("#!/bin/sh\n")
    real.chmod(0o700)
    monkeypatch.chdir(planted.parent)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", "repo", str(real.parent)]))
    assert sessions.find_program("git") == str(real)
    monkeypatch.setenv("PATH", os.pathsep.join(["", "."]))
    assert sessions.find_program("git") is None
