"""Clipboard history: what was copied, kept on this computer only.

The shell runs `wl-paste --watch` with this module as the command it
runs on every change; the copied text arrives on stdin and lands at
the front of a short list in ~/.local/share/tessera/clipboard.json.
The launcher shows the newest few under "Recent copies" so an earlier
copy can be taken again instead of being lost under the latest one.

Only text is kept, the list is capped in both directions, and the file
is private (0600): a clipboard history is a diary of everything
copied, including the odd password pasted from a manager, so it never
leaves the machine and is never world-readable. Things that are not
plausible text - binary data, embedded NULs, enormous blobs - are
turned away at the door.

This module is plain standard library on purpose: the watch command
runs as a fresh `python3 -m tessera_shell.clipboard` each time, and
the rules here (what is kept, in what order) are checkable without a
screen.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile

from .apps import matches

MAX_ENTRIES = 50        # copies kept
MAX_CHARS = 100_000     # longest single copy kept


def history_path():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "tessera", "clipboard.json")


def _acceptable(text):
    return (isinstance(text, str) and text.strip() != ""
            and "\x00" not in text and len(text) <= MAX_CHARS)


def load_history(path=None):
    """The kept copies, newest first. A missing or unreadable file is
    an empty history, never an error: the watcher runs unattended."""
    try:
        with open(path or history_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [text for text in data if isinstance(text, str)][:MAX_ENTRIES]


def save_history(entries, path=None):
    path = path or history_path()
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".clipboard-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def record(text, path=None):
    """Keep `text` at the front of the history. True when it was kept.

    Copying something already in the list moves it to the front rather
    than keeping it twice - the newest-guess rule the launcher shows."""
    if not _acceptable(text):
        return False
    entries = [entry for entry in load_history(path) if entry != text]
    entries.insert(0, text)
    try:
        save_history(entries[:MAX_ENTRIES], path)
    except OSError:
        return False
    return True


def record_bytes(data, path=None):
    """record() for bytes off a pipe. Anything that is not clean UTF-8
    text is not a copy anyone wants back."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return record(text, path)


def visible_entries(entries, query, limit=5):
    """Newest entries matching the launcher search, at most `limit`.
    An empty query matches everything, so opening the launcher shows
    the latest copies straight away."""
    return [text for text in entries if matches(text.lower(), query)][:limit]


def snippet(text, width=90):
    """One line that stands for a copy in the launcher: whitespace
    flattened, cut off with an ellipsis. The full text is one click
    (and one tooltip) away."""
    flat = " ".join(text.split())
    if len(flat) <= width:
        return flat
    return flat[:width - 1].rstrip() + "…"


def copy_to_clipboard(text):
    """Make `text` the clipboard selection, and keep it there after
    this process goes away: wl-copy forks to hold the selection.
    False when wl-clipboard is not installed (it is a Tessera
    dependency, so this means it was removed by hand)."""
    if shutil.which("wl-copy") is None:
        return False
    try:
        proc = subprocess.Popen(["wl-copy", "--type", "text/plain;charset=utf-8"],
                                stdin=subprocess.PIPE)
        proc.stdin.write(text.encode("utf-8"))
        proc.stdin.close()
    except (OSError, ValueError):
        return False
    return True


def _watcher_pid_path():
    return os.path.join(os.path.dirname(history_path()), "clipboard-watcher.pid")


def _stop_old_watcher():
    """A shell that starts again (relogin, crash) must not leave last
    session's watcher behind: two watchers would each record, and they
    would accumulate. The pid file says whose it is."""
    try:
        with open(_watcher_pid_path(), encoding="utf-8") as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return
    if pid != os.getpid():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def start_watcher():
    """Watch the clipboard for the life of the shell, recording each
    new text copy. None when wl-clipboard is missing: the section in
    the launcher then simply stays empty. The child gets the package
    folder back on PYTHONPATH explicitly, because the shell takes
    PYTHONPATH away from itself (see main.py) before spawning apps."""
    if shutil.which("wl-paste") is None:
        return None
    _stop_old_watcher()
    env = dict(os.environ)
    package_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = package_parent + (os.pathsep + existing if existing else "")
    try:
        proc = subprocess.Popen(
            ["wl-paste", "--watch", sys.executable, "-m", "tessera_shell.clipboard"],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    try:
        os.makedirs(os.path.dirname(history_path()), exist_ok=True)
        with open(_watcher_pid_path(), "w", encoding="utf-8") as f:
            f.write(f"{proc.pid}\n")
    except OSError:
        pass
    return proc


def main():
    """The watch command: stdin is the new selection, whole."""
    data = sys.stdin.buffer.read(MAX_CHARS * 4 + 1)
    if len(data) <= MAX_CHARS * 4:
        record_bytes(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
