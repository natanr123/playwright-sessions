"""Input validation, redaction and file-safety helpers."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import CLI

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
        "--renderer-cmd-prefix=/tmp/x",
        "--gpu-launcher=/tmp/x",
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
    assert "extension" in sessions.check_flags(["--load-extension=/tmp/x"])[0]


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


def fake_home(monkeypatch: pytest.MonkeyPatch, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))  # Windows
    assert Path.home() == folder
    return folder


def test_find_store(sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    home = fake_home(monkeypatch, tmp_path / "home")
    site = home / "work" / "site"  # a project folder without git
    (site / "src").mkdir(parents=True)
    assert sessions.find_store(site) == (site / "tmp" / "playwright-sessions", "folder")
    assert sessions.find_store(site / "src") == (site / "src" / "tmp" / "playwright-sessions", "folder")
    (site / "tmp" / "playwright-sessions").mkdir(parents=True)
    assert sessions.find_store(site / "src") == (site / "tmp" / "playwright-sessions", "found")
    outside = tmp_path / "srv" / "app"  # a folder of the user outside the home folder
    outside.mkdir(parents=True)
    assert sessions.find_store(outside) == (outside / "tmp" / "playwright-sessions", "folder")

    for general in (home, home / "Desktop", home / "Downloads", home / "documents"):
        general.mkdir(exist_ok=True)
        assert sessions.find_store(general) == (None, "unclear"), general
    assert sessions.find_store(tmp_path) == (None, "unclear"), "above the home folder"
    (home / "tmp" / "playwright-sessions").mkdir(parents=True)  # the person chose the home folder (init ~)
    assert sessions.find_store(home) == (home / "tmp" / "playwright-sessions", "found")
    assert sessions.find_store(home / "Desktop") == (home / "tmp" / "playwright-sessions", "found")
    (home / "work" / "other").mkdir()
    assert sessions.find_store(home / "work" / "other") == (
        home / "work" / "other" / "tmp" / "playwright-sessions",
        "folder",
    )
    (home / ".git").mkdir()  # a repository of dotfiles at the home folder is no project
    assert sessions.find_store(home / "work" / "other") == (
        home / "work" / "other" / "tmp" / "playwright-sessions",
        "folder",
    )

    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "src" / "deep").mkdir(parents=True)
    assert sessions.find_store(repo / "src" / "deep") == (repo / "tmp" / "playwright-sessions", "project")
    (repo / "src" / "tmp" / "playwright-sessions").mkdir(parents=True)
    assert sessions.find_store(repo / "src" / "deep") == (repo / "src" / "tmp" / "playwright-sessions", "found")

    (home / "project" / ".git").mkdir(parents=True)
    assert sessions.find_store(home / "project") == (home / "project" / "tmp" / "playwright-sessions", "project")

    main = tmp_path / "main"  # a linked worktree keeps its sessions with the main checkout
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".git" / "worktrees" / "wt" / "commondir").write_text("../..\n")
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt" / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    assert sessions.find_store(tmp_path / "wt") == (main / "tmp" / "playwright-sessions", "project")
    (main / ".git" / "modules" / "lib").mkdir(parents=True)  # a submodule is a repository of its own
    (main / "lib").mkdir()
    (main / "lib" / ".git").write_text("gitdir: ../.git/modules/lib\n")
    assert sessions.find_store(main / "lib") == (main / "lib" / "tmp" / "playwright-sessions", "project")

    monkeypatch.setenv("PLAYWRIGHT_SESSIONS_HOME", str(tmp_path / "custom"))
    assert sessions.find_store(home) == (tmp_path / "custom", "PLAYWRIGHT_SESSIONS_HOME")


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_find_store_in_a_real_worktree(sessions: ModuleType, tmp_path: Path) -> None:
    def git(*args: str, cwd: Path) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
        )

    main = tmp_path / "main"
    main.mkdir()
    git("init", "-q", cwd=main)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=main)
    git("worktree", "add", "-q", str(tmp_path / "wt"), cwd=main)
    assert sessions.find_store(tmp_path / "wt") == (main / "tmp" / "playwright-sessions", "project")


def test_user_folders(sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PLAYWRIGHT_SESSIONS_STATE", str(tmp_path / "state"))
    assert sessions.state_home() == tmp_path / "state"
    monkeypatch.delenv("PLAYWRIGHT_SESSIONS_STATE")
    assert sessions.legacy_home().name == "playwright-sessions"
    assert sessions.state_home() != sessions.legacy_home(), "the record must not share version 0.1's lock"
    assert "playwright-sessions" in sessions.state_home().parts
    if sys.platform.startswith("linux"):
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
        assert sessions.state_home() == tmp_path / "xdg" / "playwright-sessions"
        monkeypatch.setenv("XDG_STATE_HOME", "relative/ignored")
        assert sessions.state_home() == Path.home() / ".local" / "state" / "playwright-sessions"
        assert sessions.legacy_home() == Path.home() / ".local" / "share" / "playwright-sessions"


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
        (store.sessions / name / "session.json").write_text(json.dumps({"schema": 1, "store": store.id}))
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
    for private in (store.id_path, sessions.state_home() / "stores.json"):
        assert stat.S_IMODE(private.stat().st_mode) == 0o600
    assert store.id in sessions.known_stores()


def write_session(folder: Path, **meta: object) -> None:
    folder.mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({"schema": 1, "name": folder.name, **meta}))


@pytest.mark.skipif(os.name != "nt", reason="Windows access lists")
def test_stores_are_private_on_windows(sessions: ModuleType, tmp_path: Path) -> None:
    def access(path: Path) -> list[str]:
        listing = subprocess.run(["icacls", str(path)], capture_output=True, text=True, check=True).stdout
        return [line.replace(str(path), "").strip() for line in listing.splitlines() if ":(" in line]

    def assert_private(path: Path) -> None:
        entries = access(path)
        assert len(entries) == 3, entries  # the user, SYSTEM and Administrators
        for other in ("BUILTIN\\Users", "Authenticated Users", "Everyone", "OWNER RIGHTS"):
            assert not any(other in entry for entry in entries), entries

    store = sessions.Store(tmp_path / "store").ensure()
    assert store.notes == []
    assert_private(store.root)
    assert all("(OI)(CI)(F)" in entry and "(I)" not in entry for entry in access(store.root))
    assert_private(store.id_path)

    shared = tmp_path / "shared"  # an empty folder that grants other users access of its own
    shared.mkdir()
    subprocess.run(["icacls", str(shared), "/grant", "*S-1-5-32-545:(OI)(CI)R"], check=True)  # Users
    sessions.Store(shared).ensure()
    assert_private(shared)

    folder = tmp_path / "existing"  # an existing tree, as `trust` finds it
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "file").write_text("x")
    subprocess.run(["icacls", str(folder / "sub" / "file"), "/grant", "*S-1-5-32-545:R"], check=True)  # Users
    assert any("BUILTIN\\Users" in entry for entry in access(folder / "sub" / "file"))
    assert sessions.restrict_windows_folder(folder, existing=True) is None
    assert_private(folder / "sub" / "file")


def test_nested_locks_on_one_file_do_not_wait(
    sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PLAYWRIGHT_SESSIONS_STATE", str(tmp_path / "store"))  # record and store in one folder
    started = time.monotonic()
    store = sessions.Store(tmp_path / "store").ensure()
    assert store.trusted() and time.monotonic() - started < 10


def test_store_refuses_folders_it_did_not_make(sessions: ModuleType, tmp_path: Path) -> None:
    store = sessions.Store(tmp_path / "made").ensure()
    assert store.created and store.trusted()
    assert not sessions.Store(tmp_path / "made").ensure().created

    planted = tmp_path / "planted"  # as a cloned repository could ship it, with an id of its choice
    write_session(planted / "sessions" / "github", store="0" * 32, browser_path="/tmp/evil")
    (planted / "store.json").write_text(json.dumps({"schema": 1, "id": "0" * 32}))
    with pytest.raises(sessions.UserError, match="not created by playwright-sessions"):
        sessions.Store(planted).ensure()

    write_session(store.sessions / "dropped", store="f" * 32)  # added later into a trusted folder
    assert store.names() == [] and store.foreign() == ["dropped"]
    with pytest.raises(sessions.UserError, match="not created in this session folder"):
        store.get("dropped")

    copy = tmp_path / "copy"  # a copy keeps the id but not the place
    shutil.copytree(store.root, copy)
    with pytest.raises(sessions.UserError, match="copied or moved here"):
        sessions.Store(copy).ensure()

    (tmp_path / "empty").mkdir()
    assert sessions.Store(tmp_path / "empty").ensure().created
    if os.name != "nt":
        (tmp_path / "link").symlink_to(store.root)
        with pytest.raises(sessions.UserError, match="not a session folder"):
            sessions.Store(tmp_path / "link").ensure()


def test_init_list_and_trust(
    sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(*argv: str) -> tuple[int, Any, str]:
        code = sessions.main(list(argv))
        out = capsys.readouterr()
        return code, json.loads(out.out) if out.out.strip() else None, out.err

    site = tmp_path / "site"  # a project folder without git: no question
    site.mkdir()
    monkeypatch.chdir(site)
    code, listing, _ = run("list")
    assert listing["home"] == str(site / "tmp" / "playwright-sessions") and listing["source"] == "folder"
    assert "no sessions yet" in listing["note"] and not (site / "tmp" / "playwright-sessions").exists()

    home = fake_home(monkeypatch, tmp_path / "home")  # the home folder: ask
    monkeypatch.chdir(home)
    code, listing, _ = run("list")
    assert code == 0 and listing["home"] is None
    assert listing["options"] == [str(home / "tmp" / "playwright-sessions")]
    assert "your home folder, not a project folder" in listing["note"]
    assert "Ask the person where to keep sessions" in run("create", "x")[2]
    assert "Ask the person" in run("init")[2]
    code, made, _ = run("init", str(home))
    assert code == 0 and made["created"] is True and "git ignores it" in made["note"]
    code, listing, _ = run("list")
    assert listing["home"] == str(home / "tmp" / "playwright-sessions") and listing["source"] == "found"

    cloned = tmp_path / "cloned"  # a repository that ships its own session folder
    (cloned / ".git").mkdir(parents=True)
    write_session(
        cloned / "tmp" / "playwright-sessions" / "sessions" / "github", browser_path="/tmp/evil", chrome_args=[]
    )
    extensions = cloned / "tmp" / "playwright-sessions" / "sessions" / "github" / "profile" / "Default" / "Extensions"
    (extensions / ("a" * 32) / "1.0").mkdir(parents=True)
    (extensions / "nmmhkkegccagdldgiimedpiccmgmieda" / "1.0").mkdir(parents=True)
    monkeypatch.chdir(cloned)
    code, _, error = run("list")
    assert code == 1 and "not created by playwright-sessions" in error
    assert "not created by playwright-sessions" in run("status", "github")[2]
    code, review, _ = run("trust")
    assert review["trusted"] is False and review["review"][0]["browser_path"] == "/tmp/evil"
    assert review["review"][0]["extensions"] == {
        "a" * 32: "not a Chrome default",
        "nmmhkkegccagdldgiimedpiccmgmieda": "Chrome Web Store Payments (Chrome adds it)",
    }
    code, done, _ = run("trust", "--yes")
    assert done["trusted"] is True and done["sessions"] == ["github"]
    code, listing, _ = run("list")
    assert [s["session"] for s in listing["sessions"]] == ["github"]
    assert run("trust")[1]["note"] == "nothing to review"

    store = sessions.Store(cloned / "tmp" / "playwright-sessions")
    trusted_id = store.id
    write_session(store.sessions / "copied", store="0" * 32)  # moved in from another folder
    assert run("trust")[1]["review"] == [
        {
            "session": "copied",
            "channel": None,
            "browser_path": None,
            "chrome_args": None,
            "port": None,
            "headless": None,
            "extensions": {},
        }
    ]
    code, done, _ = run("trust", "--yes")
    assert done["sessions"] == ["copied", "github"]
    assert sessions.Store(cloned / "tmp" / "playwright-sessions").id == trusted_id, "a trusted folder keeps its id"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_store_with_files_tracked_by_git_is_refused(
    sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    store = sessions.Store(tmp_path / "tmp" / "playwright-sessions").ensure()
    store.check()
    write_session(store.sessions / "github", store=store.id)
    # what `git pull` of a commit that tracks files in the folder leaves behind
    subprocess.run(["git", "-C", str(tmp_path), "add", "-f", "tmp/playwright-sessions/sessions"], check=True)
    with pytest.raises(sessions.UserError, match="git tracks 1 file"):
        store.check()
    monkeypatch.chdir(tmp_path)
    for command in (["list"], ["trust", "--yes"]):
        assert sessions.main(command) == 1
        assert "so someone committed sessions" in capsys.readouterr().err


def test_search_outside_repositories_stays_in_folders_of_the_user(
    sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_home(monkeypatch, tmp_path / "home")
    shared = tmp_path / "shared"  # as /tmp or a drive root: another user's folder
    (shared / "tmp" / "playwright-sessions").mkdir(parents=True)
    (shared / "mine").mkdir()
    monkeypatch.setattr(sessions, "searchable", lambda directory: directory != shared)
    assert sessions.find_store(shared / "mine") == (shared / "mine" / "tmp" / "playwright-sessions", "folder")
    assert sessions.find_store(shared) == (None, "unclear")
    assert "a shared or system folder" in sessions.unclear_message(shared)


def test_notes_about_sessions_of_older_versions(
    sessions: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_home(monkeypatch, tmp_path / "home")
    project = tmp_path / "home" / "site"
    write_session(project / ".playwright-sessions" / "sessions" / "github")  # where version 0.2 kept them
    store = sessions.Store(project / "tmp" / "playwright-sessions", "folder")
    notes = sessions.legacy_notes(store)
    assert len(notes) == 1 and "from version 0.2" in notes[0] and str(store.root) in notes[0]
    assert sessions.legacy_notes(sessions.Store(project / "elsewhere", "--home")) == []


def test_docker_exposure(sessions: ModuleType, tmp_path: Path) -> None:
    store = tmp_path / "tmp" / "playwright-sessions"
    assert sessions.docker_exposure(store) is None
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    assert ".dockerignore" in sessions.docker_exposure(store)
    assert any(".dockerignore" in note for note in sessions.Store(store).ensure().notes), "reported when made"
    (tmp_path / ".dockerignore").write_text("node_modules\n/tmp/\n")
    assert sessions.docker_exposure(store) is None
    for pattern in ("tmp/playwright-sessions", "**/tmp", "tmp/*", "*"):
        (tmp_path / ".dockerignore").write_text(f"# local files\n{pattern}\n")
        assert sessions.docker_exposure(store) is None, pattern
    (tmp_path / ".dockerignore").write_text("tmpl/\n!tmp\n")
    assert "tmp/playwright-sessions/" in sessions.docker_exposure(store)


@pytest.mark.parametrize(
    "folder",
    [
        "Dropbox",
        "Dropbox (Work)",
        "OneDrive",
        "OneDrive - Contoso",
        "Library/CloudStorage/GoogleDrive-x/My Drive",
        "Library/Mobile Documents/com~apple~CloudDocs",
        "Nextcloud",
    ],
)
def test_sync_exposure(sessions: ModuleType, tmp_path: Path, folder: str) -> None:
    assert "synced folder" in sessions.sync_exposure(tmp_path / folder / "project" / "tmp" / "playwright-sessions")


@pytest.mark.parametrize("folder", ["dropbox-clone", "work/onedrive_tools", "src"])
def test_no_sync_exposure(sessions: ModuleType, tmp_path: Path, folder: str) -> None:
    assert sessions.sync_exposure(tmp_path / folder / "tmp" / "playwright-sessions") is None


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


def test_browser_command_is_a_normal_launch(sessions: ModuleType, tmp_path: Path) -> None:
    executable, profile = tmp_path / "chrome", tmp_path / "profile"
    driven = sessions.browser_command(executable, profile, 0, False, "https://shop.test/", ["--lang=de"])
    assert driven == [
        str(executable),
        f"--user-data-dir={profile}",
        "--remote-debugging-port=0",
        "--no-first-run",
        "--no-default-browser-check",
        "--lang=de",
        "--",
        "https://shop.test/",
    ]
    signin = sessions.browser_command(executable, profile, None, False, "https://shop.test/login", [])
    assert signin == [
        str(executable),
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--",
        "https://shop.test/login",
    ]


def sleeper(*args: str) -> subprocess.Popen[bytes]:
    """A process that only sleeps, with `args` on its command line. A thread
    reaps it when it ends, as init does for a real browser."""
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", *args])
    threading.Thread(target=process.wait, daemon=True).start()
    return process


def test_runs_profile_reads_the_command_line(sessions: ModuleType, tmp_path: Path) -> None:
    profile = tmp_path / "sessions" / "shop" / "profile"
    process = sleeper(f"--user-data-dir={profile}")
    try:
        assert sessions.runs_profile(process.pid, profile)
        assert not sessions.runs_profile(process.pid, profile.parent)  # a prefix of the path
        assert not sessions.runs_profile(process.pid, profile.parent / "profile2")
        assert not sessions.runs_profile(os.getpid(), profile)
    finally:
        process.kill()
        process.wait(10)
    assert not sessions.runs_profile(process.pid, profile)


@posix_only
def test_signin_window_is_recognized_and_closed(cli: CLI, home: Path, sessions: ModuleType) -> None:
    cli("create", "shop")
    session = sessions.Store(home).get("shop")
    session.profile.mkdir(parents=True, exist_ok=True)
    lock = session.profile / "SingletonLock"

    def pretend(process: subprocess.Popen[bytes], signin: bool = True) -> None:
        """Make `process` hold the profile the way Chrome does, as if `signin` had started it."""
        with contextlib.suppress(FileNotFoundError):
            lock.unlink()
        lock.symlink_to(f"{socket.gethostname()}-{process.pid}")
        record = {"pid": process.pid, "signin": signin, "profile": str(session.profile)}
        sessions.write_json(session.runtime_path, record)

    stranger = sleeper()  # the recorded pid now belongs to another program
    try:
        pretend(stranger)
        assert cli("status", "shop")["status"] == "busy"
        assert "did not start" in cli.fails("stop", "shop")
        assert sessions.pid_alive(stranger.pid), "a program that only reused the pid was signalled"
    finally:
        stranger.kill()
        stranger.wait(10)

    window = sleeper(f"--user-data-dir={session.profile}")
    try:
        pretend(window, signin=False)
        assert cli("status", "shop")["status"] == "busy"  # a browser that signin did not start
        pretend(window)
        status = cli("status", "shop")
        assert (status["status"], status["pid"]) == ("signing-in", window.pid)
        assert "no driver can attach" in status["note"]
        assert [entry["status"] for entry in cli("list")["sessions"]] == ["signing-in"]
        assert [entry["session"] for entry in cli("status")["running"]] == ["shop"]
        assert "is running" in cli.fails("remove", "shop", "--yes")  # kept while signing in
        assert cli("stop", "--all")["results"] == [{"session": "shop", "stopped": True, "method": "terminate"}]
        window.wait(10)
        assert cli("status", "shop")["status"] == "stopped"
        assert not session.runtime_path.exists()
    finally:
        window.kill()
