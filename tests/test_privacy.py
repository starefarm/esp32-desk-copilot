"""Repository privacy and release-hygiene checks."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".venv", ".pytest_cache", "__pycache__", "build"}
TEXT_SUFFIXES = {".py", ".swift", ".html", ".md", ".json", ".yaml", ".yml", ".sh", ".toml", ".txt"}


def _text_files():
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name in {"AGENTS.md", "LICENSE", "Makefile"}:
            yield path


def test_no_private_network_or_personal_paths_are_committed():
    personal_mount = "/" + "Volumes" + "/" + "dcf"
    forbidden = re.compile(
        r"(?:\b192\.168\.\d{1,3}\.\d{1,3}\b|\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|"
        r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b|"
        r"/Users/[A-Za-z0-9._-]+|" + re.escape(personal_mount) + ")",
        re.IGNORECASE,
    )
    hits = []
    for path in _text_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in forbidden.finditer(text):
            hits.append(f"{path.relative_to(ROOT)}: {match.group(0)}")
    assert not hits, "\n".join(hits)


def test_no_runtime_database_logs_or_binaries_are_committed():
    bad = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in {".venv", ".pytest_cache", "__pycache__", "build"} for part in path.parts):
            continue
        if path.suffix in {".db", ".sqlite3", ".log", ".pid"} or path.name.startswith("env_data.sqlite3"):
            bad.append(str(path.relative_to(ROOT)))
        if path.name in {"env_menubar"}:
            bad.append(str(path.relative_to(ROOT)))
    assert not bad


def test_dashboard_example_has_no_real_location_or_credentials():
    config = json.loads((ROOT / "dashboard" / "config.example.json").read_text(encoding="utf-8"))
    assert config["lat"] is None and config["lon"] is None
    assert config["city"] in {None, "", "Your City", "City"}
    assert not (ROOT / "dashboard" / "config.json").exists()
