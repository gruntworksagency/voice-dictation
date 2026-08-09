"""Evidence for the no-network default.

TASK-315 requires demonstrating that no audio, transcript, vocabulary, snippet,
target-window text, or usage telemetry leaves the machine. These tests inspect
the application's own source: they prove the application code contains no
networking and no telemetry, by construction.

Scope, stated honestly: this covers first-party code. It does not instrument
third-party packages. The one deliberate network use in the whole product is
openai-whisper downloading a model file on first use, which happens inside the
whisper package and is disclosed to the user at first run.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

PACKAGE = pathlib.Path(__file__).resolve().parent.parent / "voicedictation"

#: Any of these appearing in first-party code would mean data could leave.
NETWORK_MODULES = {
    "socket",
    "ssl",
    "http",
    "http.client",
    "urllib",
    "urllib.request",
    "requests",
    "httpx",
    "aiohttp",
    "ftplib",
    "smtplib",
    "telnetlib",
    "xmlrpc",
    "websockets",
    "boto3",
    "openai",
    "anthropic",
}

SOURCE_FILES = sorted(PACKAGE.rglob("*.py"))


def imported_modules(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def test_the_package_has_source_files():
    assert SOURCE_FILES, "the scan found nothing, so it would pass vacuously"


@pytest.mark.parametrize("path", SOURCE_FILES, ids=lambda p: p.name)
def test_no_application_module_imports_networking(path):
    offenders = set()
    for name in imported_modules(path):
        root = name.split(".")[0]
        if name in NETWORK_MODULES or root in NETWORK_MODULES:
            offenders.add(name)
    assert not offenders, f"{path.name} imports networking: {sorted(offenders)}"


@pytest.mark.parametrize("path", SOURCE_FILES, ids=lambda p: p.name)
def test_no_urls_are_embedded_in_application_code(path):
    """No endpoint means nothing to send to."""
    source = path.read_text(encoding="utf-8")
    code_lines = [
        line
        for line in source.splitlines()
        # Documentation URLs in comments/docstrings are not endpoints.
        if not line.strip().startswith(("#", '"', "'", "*"))
    ]
    for line in code_lines:
        assert "http://" not in line and "https://" not in line, (
            f"{path.name} contains a URL in code: {line.strip()}"
        )


def test_user_data_is_written_only_under_the_local_profile(tmp_path, monkeypatch):
    from voicedictation.settings import Paths

    monkeypatch.setenv("APPDATA", str(tmp_path))
    paths = Paths.default()

    for target in (paths.settings, paths.vocabulary, paths.log_file):
        assert tmp_path in target.parents, f"{target} escapes the local profile"


def test_transcripts_are_not_written_to_disk_by_the_engine():
    """The engine keeps the last transcript in memory only; there is no
    transcript history file to leak."""
    source = (PACKAGE / "engine.py").read_text(encoding="utf-8")
    assert "open(" not in source
    assert "write_text" not in source
