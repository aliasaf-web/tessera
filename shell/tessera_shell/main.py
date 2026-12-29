"""Entry point for the Tessera shell."""

import os
import shutil
import subprocess
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

# These were only needed to start the shell itself; keep them away from
# the apps it opens.
for _name in ("LD_PRELOAD", "PYTHONPATH"):
    os.environ.pop(_name, None)

from . import clipboard, ipc, services  # noqa: E402
from .bar import Bar  # noqa: E402
from .help import Help  # noqa: E402
from .launcher import Launcher  # noqa: E402
from .log import log, setup as setup_logging  # noqa: E402
from .notifications import Notifications  # noqa: E402
from .osd import Osd  # noqa: E402
from .quicksettings import QuickSettings  # noqa: E402
from .switcher import Switcher  # noqa: E402
from .theme import Theme, apply_app_theme, read_config  # noqa: E402


# When the app set for a shortcut is not installed: what to say, and the kind of
# thing whose default app can be opened in its place.
MISSING_APPS = {"no-browser": ("No web browser is installed", None),
                "no-files": ("No file manager is installed", "inode/directory")}


def gaps_for_config(cfg, compact):
    """The space between windows, from the config as written.

    This is the one table the window manager uses too (compositor/src/
    config_file.c, `parse_gaps`): unset, empty, not a whole number, or
    negative all mean "follow layout_size" (8 pixels compact, 14 otherwise);
    0 to 64 is used as written, and anything larger is 64. The two halves
    must agree or the bar's margins would not match the gaps the window
    manager leaves - which is what `gaps=-1` used to do, being "auto" on
    one side and clamped to 0 on this one."""
    auto = 8 if compact else 14
    try:
        gaps = int(str(cfg.get("gaps", "")).strip())
    except ValueError:
        return auto
    if gaps < 0:
        return auto
    return min(64, gaps)


class Shell:
    def __init__(self, app):
        self.app = app
        self.state = {}
        self.cfg = read_config()

        self.theme = Theme()
        apply_app_theme(self.theme.dark, self.theme.accent_name)
        self.audio = services.Audio()
        self.brightness = services.Brightness()
        self.battery = services.Battery()
        self.network = services.Network()
        self.bluetooth = services.Bluetooth()

        self.notifications = Notifications(self)
        self.launcher = Launcher(self)
        # Copies are remembered from now on, for the launcher's
        # Recent copies list. Absent wl-clipboard this does nothing.
        clipboard.start_watcher()
        self.quick_settings = QuickSettings(self)
        self.osd = Osd(self)
        self.help = Help(self)
        self.switcher = Switcher(self)

        self.bars = {}
        display = Gdk.Display.get_default()
        if display is not None:
            # The shell draws on one display and means nothing without it. A
            # shell that stayed after its desktop ended is what made the next
            # login come up with a wallpaper and no bar: it held the
            # application name, so the new one handed over and left.
            display.connect("closed", self._display_closed)
        monitors = Gdk.Display.get_default().get_monitors()
        monitors.connect("items-changed", lambda *_: self.sync_bars())
        self.sync_bars()

        self.events = ipc.EventStream(self.on_event, on_lost=self._desktop_gone)
        if ipc.socket_path() is None:
            # Without the control socket nothing works: the bar has no
            # workspaces to show and the keys reach nothing. Say so, rather
            # than leave an empty strip along the bottom of the screen.
            self.notifications.notify_internal(
                "The desktop cannot be reached",
                "There is no runtime folder for the window manager's control "
                "socket. Logging in the usual way (from the login screen) sets "
                "one up; so does XDG_RUNTIME_DIR.")
        self._low_battery_warned = False
        self._battery_warned_at_20 = False
        self.battery.connect(self._check_battery)

        # The welcome screen waits until the desktop is unlocked.
        self._welcome_pending = self.help.first_run()

    def _display_closed(self, _display):
        """The wayland connection ended: this desktop is over."""
        log.info("the display closed; leaving with it")
        self.app.quit()

    def _desktop_gone(self):
        """The control socket stopped answering: this desktop is over too."""
        log.info("the desktop stopped answering; leaving with it")
        self.app.quit()

    # ------------------------------------------------------------- monitors

    def sync_bars(self):
        monitors = Gdk.Display.get_default().get_monitors()
        present = [monitors.get_item(i) for i in range(monitors.get_n_items())]
        for mon in list(self.bars):
            if mon not in present:
                self.bars.pop(mon).destroy()
        for mon in present:
            if mon not in self.bars:
                self.bars[mon] = Bar(self, mon)
        return False

    def metrics(self, monitor):
        """Sizes of the bar and the space around windows. Small screens
        (up to 800 pixels tall) get a slimmer bar unless set otherwise;
        the window manager uses the same rule."""
        if monitor is None:
            monitors = Gdk.Display.get_default().get_monitors()
            monitor = monitors.get_item(0) if monitors.get_n_items() else None
        height = monitor.get_geometry().height if monitor is not None else 1080
        size = self.cfg.get("layout_size", "auto")
        compact = size == "compact" or (size not in ("compact", "comfortable") and height <= 800)
        gaps = gaps_for_config(self.cfg, compact)
        return {"compact": compact, "gaps": gaps, "bar": 36 if compact else 44,
                "margin": 8 if compact else 12}

    def reload(self):
        """Settings changed: pick up colours, sizes and so on."""
        self.cfg = read_config()
        self.theme.reload()
        apply_app_theme(self.theme.dark, self.theme.accent_name)
        for bar in list(self.bars.values()):
            bar.destroy()
        self.bars = {}
        self.sync_bars()
        self.quick_settings.place()
        self.quick_settings.update_theme()
        self.osd.place()
        self.notifications.place()

    def open_settings(self):
        self.quick_settings.hide()
        try:
            app = Gio.DesktopAppInfo.new("org.tessera.Settings.desktop")
        except TypeError:
            self.notifications.notify_internal("Could not open Settings",
                                               "Settings is not installed.")
            return
        # Started like any app, so an open Settings window comes to the front.
        self.launcher.launch(app)

    def current_monitor(self):
        # The compositor places a popup on the screen in use when no monitor
        # is given; return None so that behaviour applies.
        return None

    def set_status_open(self, is_open):
        for bar in self.bars.values():
            bar.set_open(is_open)

    # ---------------------------------------------------------------- toggles

    def toggle_launcher(self, monitor=None):
        """Opens the launcher on `monitor` (the screen of the bar button that was
        clicked), or on the screen in use."""
        if self.quick_settings.visible:
            self.quick_settings.hide()
        self.launcher.toggle(monitor if monitor is not None else self.current_monitor())

    def toggle_quick_settings(self, monitor=None, page=None):
        if self.launcher.visible:
            self.launcher.hide()
        self.quick_settings.toggle(monitor, page)

    # ----------------------------------------------------------------- events

    def on_event(self, event):
        kind = event.get("event")
        if kind == "state":
            previous, self.state = self.state, event
            for bar in self.bars.values():
                bar.update_workspaces(event)
            if event.get("locked"):
                self.launcher.hide()
                self.quick_settings.hide()
                self.help.window.set_visible(False)
            if self._welcome_pending and not event.get("locked"):
                self._welcome_pending = False
                GLib.timeout_add(800, lambda: (self.help.show(self.current_monitor()), False)[1])
            if event.get("night_light") != previous.get("night_light") or \
                    event.get("keep_awake") != previous.get("keep_awake"):
                self.quick_settings.update_theme()
        elif kind == "reload":
            self.reload()
        elif kind == "switcher":
            if event.get("visible"):
                # The chosen window gets the keyboard, so close what it would cover.
                self.launcher.hide()
                self.quick_settings.hide()
                self.help.window.set_visible(False)
            self.switcher.update(event)
        elif kind == "key":
            self.on_key(event.get("action", ""))

    def on_key(self, action):
        if action == "launcher":
            self.toggle_launcher()
        elif action == "launcher-show":
            if not self.launcher.visible:
                self.toggle_launcher()
        elif action == "launcher-hide":
            self.launcher.hide()
            self.quick_settings.hide()
        elif action == "power":
            self.toggle_quick_settings(None, "power")
        elif action == "help":
            self.help.show(self.current_monitor())
        elif action in ("volume-up", "volume-down", "volume-mute"):
            if not self.audio.available:
                return
            if action == "volume-mute":
                self.audio.toggle_mute()
            else:
                self.audio.step(0.05 if action == "volume-up" else -0.05)
            self.osd.show(self.audio.icon(), 0 if self.audio.muted else self.audio.volume)
        elif action == "mic-mute":
            self.audio.toggle_mic(self._show_mic)
        elif action in MISSING_APPS:
            self._app_missing(*MISSING_APPS[action])
        elif action in ("brightness-up", "brightness-down"):
            if not self.brightness.available:
                return
            self.brightness.step(0.05 if action == "brightness-up" else -0.05)
            self.osd.show("display-brightness-symbolic", self.brightness.level)
        elif action.startswith("media-") and shutil.which("playerctl"):
            command = {"media-play-pause": "play-pause", "media-next": "next",
                       "media-previous": "previous"}.get(action)
            if command:
                subprocess.Popen(["playerctl", command],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif action in ("screenshot", "screenshot-area"):
            self.screenshot(area=action == "screenshot-area")

    def _app_missing(self, message, mime_type):
        app = Gio.AppInfo.get_default_for_type(mime_type, False) if mime_type else None
        if app is not None:
            self.launcher.launch(app)
            return
        self.notifications.notify_internal(
            message, "Install one, then choose it in Settings › Default apps.",
            "dialog-information-symbolic")

    def _show_mic(self, muted):
        self.osd.show_message(
            "microphone-sensitivity-muted-symbolic" if muted
            else "microphone-sensitivity-high-symbolic",
            "Microphone off" if muted else "Microphone on")

    # ------------------------------------------------------------ screenshots

    def screenshot(self, area=False):
        if not shutil.which("grim"):
            # It can have been removed by hand: name the command that puts it
            # back instead of pointing at an installer already run.
            self.notifications.notify_internal("Screenshots need the “grim” program",
                                               "Install it with:  sudo apt install grim")
            return
        self.launcher.hide()
        self.quick_settings.hide()
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or \
            os.path.expanduser("~/Pictures")
        folder = os.path.join(folder, "Screenshots")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            self.notifications.notify_internal("Screenshots folder is not usable",
                                               f"Could not create {folder}")
            return
        # Two screenshots in the same second would otherwise land on one file:
        # grim replaces an existing file without saying anything. A numbered
        # name keeps each one; the check is a best effort, since the file is
        # written a moment later by grim.
        stamp = time.strftime("Screenshot %Y-%m-%d %H-%M-%S")
        path = os.path.join(folder, stamp + ".png")
        number = 2
        while os.path.exists(path):
            path = os.path.join(folder, f"{stamp} ({number}).png")
            number += 1

        # Everything runs in the background, so the bar and notifications
        # keep working while an area is being chosen.
        def saved(ok, _out):
            if not ok:
                return
            # wl-copy can be missing too, so say what happened rather than
            # promising a copy that did not take place.
            copied = shutil.which("wl-copy") is not None
            if copied:
                with open(path, "rb") as f:
                    subprocess.Popen(["wl-copy", "--type", "image/png"], stdin=f,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                body = "In Pictures › Screenshots, and copied so you can paste it."
            else:
                body = ("In Pictures › Screenshots. Install wl-clipboard to have each "
                        "one copied as it is taken.")
            self.notifications.notify_internal(
                "Screenshot saved", body, path, ["open", "Open"],
                lambda key: Gio.AppInfo.launch_default_for_uri(
                    GLib.filename_to_uri(path, None), None))

        def capture(geometry=None):
            services.run_async(["grim"] + (["-g", geometry] if geometry else []) + [path], saved)

        def area_chosen(proc, result):
            try:
                _ok, out, _err = proc.communicate_utf8_finish(result)
            except GLib.Error:
                return
            geometry = (out or "").strip()
            if proc.get_successful() and geometry:  # nothing if Escape was pressed
                capture(geometry)

        def start():
            if not area:
                capture()
                return False
            if not shutil.which("slurp"):
                self.notifications.notify_internal("Area screenshots need the “slurp” program",
                                                   "Install it with:  sudo apt install slurp")
                return False
            try:
                proc = Gio.Subprocess.new(["slurp"], Gio.SubprocessFlags.STDOUT_PIPE |
                                          Gio.SubprocessFlags.STDERR_SILENCE)
            except GLib.Error:
                return False
            proc.communicate_utf8_async(None, None, area_chosen)
            return False

        # Let the pop-ups disappear before capturing the screen.
        GLib.timeout_add(250, start)

    # ---------------------------------------------------------------- battery

    def _check_battery(self):
        bat = self.battery
        if not bat.present:
            return
        # Two warnings on the way down: a gentle one at twenty percent,
        # and the urgent one at ten. Each is said once per discharge,
        # and re-arms only after the battery has been some way back up
        # (or charging), so a charge hovering near a line cannot nag.
        if not bat.charging and bat.percent <= 10 and not self._low_battery_warned:
            self._low_battery_warned = True
            self._battery_warned_at_20 = True
            self.notifications.show("Battery", 0, "battery-caution-symbolic", "Battery is low",
                                    f"{bat.percent}% left. Plug in your charger soon.",
                                    [], {"urgency": 2}, 0)
        elif not bat.charging and bat.percent <= 20 and not self._battery_warned_at_20:
            self._battery_warned_at_20 = True
            body = f"{bat.percent}% left."
            if bat.time_to_empty:
                body += f" About {services.format_duration(bat.time_to_empty)} left."
            self.notifications.show("Battery", 0, "battery-low-symbolic",
                                    "Battery is getting low", body,
                                    [], {"urgency": 1}, 0)
        if bat.charging or bat.percent > 25:
            self._battery_warned_at_20 = False
        if bat.charging or bat.percent > 15:
            self._low_battery_warned = False


def main():
    setup_logging()
    log.info("starting")
    app = Gtk.Application(application_id="org.tessera.Shell",
                          flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
    holder = {}

    def activate(application):
        if "shell" in holder:
            return
        application.hold()
        holder["shell"] = Shell(application)

    app.connect("activate", activate)
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())
