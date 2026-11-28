"""Connection to the Tessera compositor's control socket."""

import json
import os
import socket

from gi.repository import Gio, GLib

from .log import log


def runtime_dir():
    """The user's private folder for sockets: what XDG_RUNTIME_DIR says, or
    the folder logind makes for this account when the variable is not set (the
    window manager looks for the same one). None if there is no such folder,
    or it belongs to someone else: nowhere safe to look for a socket then.
    Everything in the desktop reaches the window manager through it."""
    runtime = os.environ.get("XDG_RUNTIME_DIR") or ""
    if not runtime.startswith("/"):
        runtime = f"/run/user/{os.getuid()}"
    try:
        if not os.path.isdir(runtime) or os.stat(runtime).st_uid != os.getuid():
            return None
    except OSError:
        return None
    return runtime


def socket_path():
    """The control socket, in the user's private runtime folder (None if there
    is no such folder: there is no safe place for it then).

    The folder decides, and `TESSERA_SOCK` is the fallback for a desktop that
    put its socket somewhere else - which is how the window manager tells the
    programs it starts where to find it, and how a test aims at a desktop of its
    own. Looking in the folder first is what stops any program of yours from
    pointing the bar at a desktop of *its* own, which could answer `state` with
    whatever it liked and look exactly like the real thing."""
    runtime = runtime_dir()
    if runtime is None:
        return os.environ.get("TESSERA_SOCK") or None
    display = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
    derived = os.path.join(runtime, f"tessera-{display}.sock")
    if os.path.exists(derived):
        return derived
    return os.environ.get("TESSERA_SOCK") or derived


def send(*words):
    """Send one command and return the reply (or None if it failed)."""
    line = " ".join(str(w) for w in words) + "\n"
    path = socket_path()
    if path is None:
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(2)
            s.connect(path)
            s.sendall(line.encode())
            reply = s.makefile().readline()
            return json.loads(reply) if reply else None
    except (OSError, ValueError):
        return None


class EventStream:
    """Subscribes to compositor events and calls `handler(event_dict)`.

    Reconnects automatically if the compositor restarts its socket."""

    def __init__(self, handler):
        self.handler = handler
        self.stream = None
        self.conn = None
        self.cancellable = None
        self._connect()

    def _connect(self):
        path = socket_path()
        if path is None:
            return
        client = Gio.SocketClient()
        address = Gio.UnixSocketAddress.new(path)
        try:
            self.conn = client.connect(address, None)
        except GLib.Error:
            GLib.timeout_add_seconds(1, self._retry)
            return
        out = self.conn.get_output_stream()
        out.write_all(b"subscribe\n", None)
        self.stream = Gio.DataInputStream.new(self.conn.get_input_stream())
        self.cancellable = Gio.Cancellable()
        self._read()

    def _retry(self):
        self._connect()
        return False

    def _read(self):
        self.stream.read_line_async(GLib.PRIORITY_DEFAULT, self.cancellable, self._on_line)

    def _on_line(self, stream, result):
        try:
            line, _length = stream.read_line_finish_utf8(result)
        except GLib.Error:
            line = None
        if line is None:
            self.conn = None
            GLib.timeout_add_seconds(1, self._retry)
            return
        line = line.strip()
        if line:
            try:
                event = json.loads(line)
            except ValueError:
                event = None
            if isinstance(event, dict):
                try:
                    self.handler(event)
                except Exception as exc:  # keep listening even if a handler fails
                    log.warning("event handler error: %s", exc)
        self._read()
