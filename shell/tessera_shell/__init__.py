"""Tessera shell: the bar, app launcher, quick settings and notifications."""

import re
from pathlib import Path


def _shared():
    """Where the installed shell keeps the files the installer writes beside
    it: share/tessera. In a checkout, the source folder's own top end - the
    same distance up from this file, so both work the same way."""
    return Path(__file__).resolve().parents[2]


def _read_version():
    # The one VERSION file: at the top of the source folder, and installed
    # next to the shell (share/tessera/VERSION).
    try:
        return (_shared() / "VERSION").read_text().strip()
    except OSError:
        return "unknown"


def read_provenance():
    """What the installer recorded about the build it installed, as
    {"commit": "1a2b3c4", "branch": "main", "built": "2026-11-26", "changed":
    "yes"}. Empty in a checkout, where there is no install to report on, and
    for anyone who installed before this was written."""
    found = {}
    try:
        lines = (_shared() / "provenance").read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        if "=" in line:
            key, _, value = line.partition("=")
            found[key.strip()] = value.strip()
    return found


def read_changelog():
    """CHANGELOG.md as installed beside VERSION, or '' when there is none
    (an older install than the one that started writing it)."""
    try:
        return (_shared() / "CHANGELOG.md").read_text(encoding="utf-8")
    except OSError:
        return ""


def _plain_text(text):
    """Markdown flavour removed, words kept: links keep their text, and
    bold and code markers go, because Settings shows this in a label."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return text.replace("**", "").replace("`", "")


def whats_new_text(markdown):
    """The newest section of CHANGELOG.md, as plain text: the first
    '## ' heading and everything under it until the next one, with
    bullets joined up and the markdown taken off. '' when there is no
    such section."""
    lines = []
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            if lines:
                break
            lines.append(_plain_text(line[3:]))
        elif not lines:
            continue
        elif line.startswith("### "):
            lines.append("")
            lines.append(_plain_text(line[4:]))
        elif line.startswith("- "):
            lines.append("• " + _plain_text(line[2:]))
        elif line:
            lines[-1] += " " + _plain_text(line)
    return "\n".join(lines).strip()


__version__ = _read_version()
