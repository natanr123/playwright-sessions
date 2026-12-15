"""Checks on the published files: versions, manifests, skill metadata and links."""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "playwright-sessions"
DOCS = [
    ROOT / "README.md",
    ROOT / "SECURITY.md",
    ROOT / "CHANGELOG.md",
    SKILL / "SKILL.md",
    *sorted((SKILL / "references").glob("*.md")),
]


def frontmatter(path: Path) -> tuple[dict[str, Any], list[str]]:
    """Parse the simple YAML subset SKILL.md uses: plain scalars and one nested map."""
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---", "SKILL.md must start with YAML frontmatter"
    end = lines.index("---", 1)
    data: dict[str, Any] = {}
    parent = ""
    for line in lines[1:end]:
        key, _, value = line.strip().partition(":")
        value = value.strip()
        # Plain scalars must not contain YAML syntax that would change their meaning.
        assert ": " not in value and " #" not in value, f"quote this YAML value: {line}"
        assert not value.startswith(("'", '"', "[", "{", "&", "*", "!", "|", ">", "%", "@", "`")), line
        if line.startswith("  "):
            data[parent][key] = value
        elif value:
            data[key] = value
        else:
            parent = key
            data[key] = {}
    return data, lines[end + 1 :]


def slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    return {slug(m.group(1)) for m in re.finditer(r"^#{1,6} (.+)$", text, flags=re.MULTILINE)}


def test_versions_match(sessions: ModuleType) -> None:
    version = sessions.VERSION
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(rf'^version = "{re.escape(version)}"$', pyproject, flags=re.MULTILINE)
    assert json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"] == version
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert [p["version"] for p in marketplace["plugins"]] == [version]
    assert frontmatter(SKILL / "SKILL.md")[0]["metadata"]["version"] == version
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## (\S+)", changelog, flags=re.MULTILINE).group(1) == version  # type: ignore[union-attr]


def test_skill_metadata() -> None:
    meta, body = frontmatter(SKILL / "SKILL.md")
    assert meta["name"] == SKILL.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", meta["name"]) and len(meta["name"]) <= 64
    assert 0 < len(meta["description"]) <= 1024
    assert "<" not in meta["description"] and ">" not in meta["description"]
    assert len(meta["compatibility"]) <= 500
    assert meta["license"] == "MIT"
    assert meta["metadata"]["repository"] == "https://github.com/natanr123/playwright-sessions"
    assert len(body) < 500, "keep SKILL.md under 500 lines; move details to references/"

    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert plugin["name"] == marketplace["name"] == meta["name"]
    assert marketplace["plugins"][0]["name"] == meta["name"]
    assert marketplace["plugins"][0]["source"] == "./"
    assert plugin["repository"] == meta["metadata"]["repository"]

    codex = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
    for key in ("display_name", "short_description", "default_prompt"):
        assert re.search(rf'^  {key}: ".+"$', codex, flags=re.MULTILINE), key
    assert "$playwright-sessions" in codex


def test_every_reference_is_linked_from_the_skill() -> None:
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    for path in (SKILL / "references").iterdir():
        assert f"(references/{path.name})" in skill, f"{path.name} is never linked from SKILL.md"


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(doc: Path) -> None:
    text = re.sub(r"```.*?```", "", doc.read_text(encoding="utf-8"), flags=re.DOTALL)
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if re.match(r"[a-z]+:", target):
            continue
        file, _, anchor = target.partition("#")
        path = (doc.parent / file).resolve() if file else doc
        assert path.exists(), f"{doc.name}: broken link {target}"
        if anchor:
            assert anchor in anchors(path), f"{doc.name}: no heading for #{anchor} in {path.name}"


def test_script_needs_only_the_standard_library(sessions: ModuleType) -> None:
    script = Path(sessions.__file__)
    source = script.read_text(encoding="utf-8")
    assert source.startswith("#!/usr/bin/env python3\n# SPDX-License-Identifier: MIT\n")
    if sys.version_info < (3, 10):
        pytest.skip("sys.stdlib_module_names needs Python 3.10")
    modules = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module.split(".")[0])
    assert modules - {"__future__"} <= set(sys.stdlib_module_names)


def test_skill_folder_holds_only_published_files() -> None:
    allowed = {".md", ".py", ".yaml"}
    for path in SKILL.rglob("*"):
        assert "__pycache__" not in path.parts, f"remove {path}"
        if path.is_file():
            assert path.suffix in allowed, f"unexpected file in the skill folder: {path}"
