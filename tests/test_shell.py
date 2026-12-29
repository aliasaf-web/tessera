"""Tests for the shell's parts that don't need a screen.

    python3 -m unittest discover -s tests -t .
"""

import io
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shell"))

try:
    import gi  # noqa: E402

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("Pango", "1.0")
    from gi.repository import GLib  # noqa: E402
    from tessera_shell import clock, ipc, terminal, theme  # noqa: E402
    GTK = None
except (ImportError, ValueError) as missing:
    # The bindings are their own packages (python3-gi and the .typelib files), so
    # a plain container has this suite and not the desktop the suite looks at.
    # Skipping with a reason says "nothing was checked here"; a bare ImportError
    # says "this patch is broken". Neither is allowed to look like a pass, which
    # is what a red run that nobody can read is.
    GTK = missing


def needs_gtk(test):
    """Skips a test that reaches through the GTK bindings, naming why."""
    return unittest.skipUnless(GTK is None, f"no GTK bindings on this machine ({GTK})")(test)


def shell_module(name):
    """Imports a shell module a test needs, skipping (with the reason) when
    its bindings - the layer-shell ones especially - are not installed."""
    try:
        return __import__(f"tessera_shell.{name}", fromlist=[name])
    except (ImportError, ValueError) as missing:
        raise unittest.SkipTest(f"no bindings for tessera_shell.{name} ({missing})") from missing


class WhatsNewText(unittest.TestCase):
    """The newest changelog section, tidied for a label in Settings.

    The tidying lives in the package __init__ (no GTK), so it is checked
    here without a screen: newest section only, bullets joined up,
    markdown taken off, words kept."""

    SAMPLE = """# Changelog

Intro words that are not changes.

## Unreleased

### Added

- **Scroll speed is a setting now.** `scroll_speed` multiplies scrolling
  and continues on this line.
- A [link](https://example.invalid/page) keeps its words.

### Fixed

- **Buttons answer faster.**

## 1.8.0 (29 November 2026)

### Removed

- **Old section stays out.**
"""

    def test_the_newest_section_only_as_plain_text(self):
        from tessera_shell import whats_new_text

        text = whats_new_text(self.SAMPLE)
        self.assertTrue(text.startswith("Unreleased"), text)
        self.assertIn("• Scroll speed is a setting now. scroll_speed "
                      "multiplies scrolling and continues on this line.", text)
        self.assertIn("• A link keeps its words.", text)
        self.assertIn("• Buttons answer faster.", text)
        self.assertNotIn("**", text)
        self.assertNotIn("`", text)
        self.assertNotIn("Old section stays out", text)
        self.assertNotIn("example.invalid", text)

    def test_no_section_means_no_text(self):
        from tessera_shell import whats_new_text

        self.assertEqual(whats_new_text("# Changelog\n\nNothing here.\n"), "")
        self.assertEqual(whats_new_text(""), "")


@needs_gtk
class AShellWithoutItsDesktop(unittest.TestCase):
    """The bar has to leave when the desktop it belongs to ends.

    It used to retry the control socket every second, forever. A bar whose
    desktop had gone therefore stayed alive with no screen, holding the
    application name `org.tessera.Shell`; the next login started a bar, that bar
    found the name taken, passed its request to the screenless process and quit,
    and the desktop came up with a wallpaper and no bar - for good, because
    every later attempt met the same ghost.

    So what is checked is the giving up itself, with a limit small enough to
    watch: the stream reports the desktop gone instead of retrying for ever.
    """

    def test_it_gives_up_and_says_the_desktop_is_gone(self):
        runtime = tempfile.mkdtemp(prefix="tessera-ipc-")
        self.addCleanup(shutil.rmtree, runtime, True)
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime,
                                           "WAYLAND_DISPLAY": "wayland-0"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TESSERA_SOCK", None)

        lost = []
        loop = GLib.MainLoop()

        def gone():
            lost.append(True)
            loop.quit()
            return False

        ipc.EventStream(lambda event: None, on_lost=gone, give_up_after=2)
        GLib.timeout_add_seconds(30, loop.quit)
        loop.run()
        self.assertTrue(lost, "the shell kept retrying a desktop that was never there")


@needs_gtk
class SoundDeviceChanges(unittest.TestCase):
    """The sound page must not wait for PulseAudio.

    Picking an output device is a request with nothing to read back, and pactl
    can sit for seconds when the sound server is restarting - which is exactly
    when the settings window is being used. The freeze was in the waiting, so
    what is checked is that the change is handed to the non-blocking runner this
    app already has, and that a failure comes back as something to say.
    """

    class Runner:
        """The one call `apply_sound_device` makes, recorded instead of run."""

        def __init__(self):
            self.started = []

        def run_async(self, args, done=None):
            self.started.append((args, done))

    def setUp(self):
        from tessera_shell import settings

        self.settings = settings
        self.runner = self.Runner()
        self.patched = mock.patch.object(settings, "services", self.runner)
        self.patched.start()

    def tearDown(self):
        self.patched.stop()

    def test_pactl_is_handed_over_and_not_waited_for(self):
        said = []
        self.settings.apply_sound_device(
            "set-default-sink", "alsa_output.pci-0000", on_failure=said.append)
        self.assertEqual([args for args, _done in self.runner.started],
                         [["pactl", "set-default-sink", "alsa_output.pci-0000"]])
        _args, done = self.runner.started[0]
        self.assertIsNotNone(done, "nobody was told whether the device changed")
        done(True, "")
        self.assertEqual(said, [], "a request that went out was reported as a failure")

    def test_a_failure_comes_back_as_something_to_say(self):
        said = []
        self.settings.apply_sound_device("set-default-source", "gone", on_failure=said.append)
        _args, done = self.runner.started[0]
        done(False, "GDBus.Error: no such sink")
        self.assertEqual(said, ["GDBus.Error: no such sink"])
        # With nobody to tell, a failure is still not the caller's problem: the
        # row is free to be tried again, and the window must stay open.
        self.settings.apply_sound_device("set-default-source", "gone")
        _args, done = self.runner.started[-1]
        done(False, "no sink")


@needs_gtk
class SettingsAboutText(unittest.TestCase):
    """The words on the About page and the small parsers behind them,
    with the system files they read replaced by words of our own."""

    def setUp(self):
        self.settings = shell_module("settings")

    def fake_files(self, files):
        """Patch open() so only the paths in `files` exist, with the
        contents given. Anything else is a missing file."""
        def _open(path, *args, **kwargs):
            if path in files:
                return io.StringIO(files[path])
            raise OSError(f"no such file in this test: {path}")

        return mock.patch("builtins.open", side_effect=_open)

    def test_build_text_tells_the_story(self):
        cases = [
            ({}, ""),
            ({"commit": "abc1234"}, "commit abc1234"),
            ({"commit": "abc1234", "branch": "main"}, "commit abc1234 on main"),
            ({"commit": "abc1234", "branch": "main", "changed": "yes"},
             "commit abc1234 on main, with changes of your own"),
            ({"commit": "abc1234", "built": "2026-11-26"},
             "commit abc1234, installed 2026-11-26"),
            ({"built": "2026-11-26"}, "installed 2026-11-26"),
        ]
        for note, expected in cases:
            with mock.patch.object(self.settings, "read_provenance", return_value=note):
                self.assertEqual(self.settings.build_text(), expected, note)

    def test_os_and_cpu_names(self):
        with self.fake_files({"/etc/os-release": 'PRETTY_NAME="Debian GNU/Linux 13"\n'}):
            self.assertEqual(self.settings.os_name(), "Debian GNU/Linux 13")
        with self.fake_files({}), \
                mock.patch.object(self.settings.platform, "system", return_value="Linux"):
            self.assertEqual(self.settings.os_name(), "Linux")
        with self.fake_files({"/proc/cpuinfo": "model name\t: Intel(R)   Core(TM) i7\n"}):
            self.assertEqual(self.settings.cpu_name(), "Intel(R) Core(TM) i7")
        with self.fake_files({}), \
                mock.patch.object(self.settings.platform, "machine", return_value="x86_64"):
            self.assertEqual(self.settings.cpu_name(), "x86_64")

    def test_memory_and_disk_text(self):
        with self.fake_files({"/proc/meminfo": "MemTotal:       16777216 kB\n"}):
            self.assertEqual(self.settings.memory_text(), "16.0 GB")
        with self.fake_files({"/proc/meminfo": "MemTotal: lots\n"}):
            self.assertEqual(self.settings.memory_text(), "Unknown")
        with self.fake_files({}):
            self.assertEqual(self.settings.memory_text(), "Unknown")
        usage = types.SimpleNamespace(free=5_000_000_000, total=250_000_000_000)
        with mock.patch.object(self.settings.shutil, "disk_usage", return_value=usage):
            self.assertEqual(self.settings.disk_text(), "5 GB free of 250 GB")
        with mock.patch.object(self.settings.shutil, "disk_usage", side_effect=OSError):
            self.assertEqual(self.settings.disk_text(), "Unknown")

    def test_keyboard_files(self):
        with self.fake_files({"/etc/default/keyboard": 'XKBLAYOUT="us,de"\n'}):
            self.assertEqual(self.settings.system_keyboard(), "us")
        with self.fake_files({}):
            self.assertEqual(self.settings.system_keyboard(), "gb")
        listing = ("! layout\nus  English (US)\ngb  English (UK)\n\n"
                   "! option\nfoo  Not A Layout\n")
        with self.fake_files({"/usr/share/X11/xkb/rules/evdev.lst": listing}):
            self.assertEqual(self.settings.keyboard_layouts(),
                             [("gb", "English (UK)"), ("us", "English (US)")])
        with self.fake_files({}):
            self.assertEqual(self.settings.keyboard_layouts(), [])

        listing = ("! variant\n"
                   "intl  us: English (US) - English (international)\n"
                   "dvorak  us: English (US) - Dvorak\n"
                   "basic  gb: English (UK)\n"
                   "proto  xx: Not Ours\n"
                   "! option\n"
                   "altgr:intl  Not A Variant\n")
        with self.fake_files({"/usr/share/X11/xkb/rules/evdev.lst": listing}):
            self.assertEqual(self.settings.keyboard_variants("us"),
                             [("", "Default"),
                              ("dvorak", "English (US) - Dvorak"),
                              ("intl", "English (US) - English (international)")])
            self.assertEqual(self.settings.keyboard_variants("gb"),
                             [("", "Default"), ("basic", "English (UK)")])
            self.assertEqual(self.settings.keyboard_variants("de"), [("", "Default")])
        with self.fake_files({}):
            self.assertEqual(self.settings.keyboard_variants("us"), [("", "Default")])

    def test_keyboard_page_variant_follows_the_layout(self):
        """A variant belongs to one layout: the page offers the current
        layout's own, and choosing another layout puts the variant back
        to Default instead of leaving a code the new layout may not have.
        The widgets are stand-ins because this suite runs without a
        screen; the page method itself is the real one."""
        module = self.settings
        layouts = [("us", "English (US)"), ("gb", "English (UK)")]
        variants = {"us": [("", "Default"), ("intl", "US International")],
                    "gb": [("", "Default"), ("colemak", "GB Colemak")]}

        class FakeRow:
            def __init__(self, title):
                self.title = title
                self.values = []
                self.labels = []
                self.selected = 0
                self.on_change = None

            def set_model(self, model):
                self.labels = list(model)

            def set_selected(self, index):
                self.selected = index

            def set_enable_search(self, _yes):
                pass

            def set_expression(self, _expr):
                pass

        class FakeGroup:
            def __init__(self, title=None):
                self.rows = []

            def add(self, row):
                self.rows.append(row)

        class FakeActionRow:
            def __init__(self, title=None, subtitle=None):
                self.title = title

            def add_suffix(self, _widget):
                pass

        class FakeButton:
            def __init__(self, label=None):
                pass

            def set_valign(self, _align):
                pass

            def connect(self, *_args):
                pass

        def fake_combo(title, _subtitle, choices, current, on_change):
            row = FakeRow(title)
            row.values = [value for value, _text in choices]
            row.labels = [text for _value, text in choices]
            row.selected = row.values.index(current) if current in row.values else 0
            row.on_change = on_change
            return row

        saved = []
        window = types.SimpleNamespace(
            cfg={"keyboard_layout": "us", "keyboard_variant": "intl"},
            loading=False,
            save=lambda key, value: saved.append((key, value)),
            combo=fake_combo,
            page_with=lambda group: group)
        fake_adw = types.SimpleNamespace(PreferencesGroup=FakeGroup, ActionRow=FakeActionRow)
        fake_gtk = types.SimpleNamespace(
            Button=FakeButton,
            Align=types.SimpleNamespace(CENTER=0),
            StringList=types.SimpleNamespace(new=lambda items: list(items)),
            StringObject=object,
            PropertyExpression=types.SimpleNamespace(new=lambda *a: None))
        with mock.patch.object(module, "Adw", fake_adw), \
                mock.patch.object(module, "Gtk", fake_gtk), \
                mock.patch.object(module, "keyboard_layouts", return_value=layouts), \
                mock.patch.object(module, "keyboard_variants",
                                  side_effect=lambda lay: variants.get(lay, [("", "Default")])):
            group = module.SettingsWindow.page_keyboard(window)
            layout_row, variant_row = group.rows[0], group.rows[1]
            self.assertEqual(variant_row.values, ["", "intl"])
            self.assertEqual(variant_row.selected, 1)
            layout_row.on_change("gb")
        self.assertEqual((layout_row.title, variant_row.title), ("Layout", "Variant"))
        self.assertIn(("keyboard_layout", "gb"), saved)
        self.assertIn(("keyboard_variant", ""), saved)
        self.assertEqual(variant_row.values, ["", "colemak"])
        self.assertEqual(variant_row.labels, ["Default", "GB Colemak"])
        self.assertEqual(variant_row.selected, 0)

    def test_data_dir_and_app_command(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": "/xdg"}):
            self.assertEqual(self.settings.data_dir(), "/xdg/tessera")
        with mock.patch.dict(os.environ, {"HOME": "/home/tester"}):
            os.environ.pop("XDG_DATA_HOME", None)
            self.assertEqual(self.settings.data_dir(),
                             "/home/tester/.local/share/tessera")

        class FakeApp:
            def __init__(self, command_line, executable=""):
                self.command_line, self.executable = command_line, executable

            def get_commandline(self):
                return self.command_line

            def get_executable(self):
                return self.executable

        self.assertEqual(self.settings.app_command(FakeApp("foot %u --flag %F")),
                         "foot --flag")
        self.assertEqual(self.settings.app_command(FakeApp("", "/usr/bin/foot %U")),
                         "/usr/bin/foot")


@needs_gtk
class ConfigFile(unittest.TestCase):
    """The shell must read tests/config-sample exactly as the window manager
    does (compositor/tests/config_test.c checks the same file)."""

    def setUp(self):
        self.values = theme.read_config_file(ROOT / "tests" / "config-sample", {})

    def test_values(self):
        v = self.values
        self.assertEqual(v["theme"], "light")
        self.assertEqual(v["accent"], "purple")
        self.assertEqual(v["terminal"], "foot --app-id test")
        self.assertEqual(v["wallpaper"], "/home/me/My Pictures/sea.png")
        self.assertEqual(v["gestures"], "false")
        self.assertEqual(v["scale"], "1.25")
        self.assertEqual(v["display.HDMI-A-1.mode"], "1920x1080@59.94")
        self.assertEqual(v["display.HDMI-A-1.position"], "left")
        self.assertEqual(v["display.eDP-1.enabled"], "false")
        self.assertNotIn("not a setting", v)

    def test_missing_file(self):
        self.assertEqual(theme.read_config_file("/nonexistent/tessera/config", {}), {})

    def test_an_overlong_line_is_skipped_whole(self):
        """The window manager's reader has a 1024-byte buffer and skips a
        line too long for it whole (config_test.c checks the same shape):
        its tail must not be read as a setting of its own here either."""
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "config"
            path.write_text("a" * 1023 + "gaps=3\ntheme=light\n", encoding="utf-8")
            values = theme.read_config_file(path, {})
        self.assertNotIn("gaps", values)
        self.assertEqual(values["theme"], "light")

    def test_quoting_and_limits(self):
        """The value goes in so that both readers give it back unchanged:
        spaces and a matching pair of quotes are taken off when reading."""
        self.assertEqual(theme.config_line("theme", "dark"), "theme=dark")
        self.assertEqual(theme.config_line("wallpaper", 'sea "winter"'),
                         'wallpaper=sea "winter"')
        # A value that starts and ends with the same quote is wrapped, because
        # a reader would otherwise take that pair off.
        for tricky in ('"x"', "'y'", '"', "'", '""'):
            self.assertEqual(theme.config_value(theme.config_line("k", tricky).split("=", 1)[1]),
                             tricky)
        self.assertEqual(theme.config_line("k", "a=b"), "k=a=b")
        for bad in ("line\nbreak", "carriage\rreturn", "x" * 1000):
            self.assertRaises(ValueError, theme.config_line, "k", bad)

    def test_write_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": home}):
                path = pathlib.Path(theme.config_path())
                path.parent.mkdir(parents=True)
                path.write_text("# my notes\ntheme=dark\naccent = blue\n", encoding="utf-8")
                theme.write_config_value("accent", "green")
                theme.write_config_value("display.HDMI-A-1.position", "mirror")
                text = path.read_text(encoding="utf-8")
                self.assertIn("# my notes\n", text)
                self.assertIn("theme=dark\n", text)
                values = theme.read_config_file(path, {})
                self.assertEqual(values["accent"], "green")
                self.assertEqual(values["display.HDMI-A-1.position"], "mirror")
                self.assertEqual(text.count("accent"), 1)
                # Written aside and moved over: nothing left behind, and the
                # mode is the one the file is expected to have.
                self.assertEqual([q.name for q in path.parent.iterdir()], ["config"])
                self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    def test_quote_that_needs_wrapping_survives(self):
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": home}):
                pathlib.Path(theme.config_path()).parent.mkdir(parents=True)
                theme.write_config_value("wallpaper", '"/home/me/My \"sea\".png"')
                values = theme.read_config_file(theme.config_path(), {})
                self.assertEqual(values["wallpaper"], '"/home/me/My \"sea\".png"')


@needs_gtk
class FileManagerKey(unittest.TestCase):
    def press(self, default):
        try:
            from tessera_shell import main
        except (ImportError, ValueError) as missing:
            self.skipTest(f"no layer-shell bindings on this machine ({missing})")

        shell = main.Shell.__new__(main.Shell)
        shell.launcher, shell.notifications = mock.Mock(), mock.Mock()
        with mock.patch.object(main.Gio.AppInfo, "get_default_for_type", return_value=default):
            shell.on_key("no-files")
        return shell

    def test_opens_the_default_file_manager_instead(self):
        app = object()
        shell = self.press(app)
        shell.launcher.launch.assert_called_once_with(app)
        shell.notifications.notify_internal.assert_not_called()

    def test_says_so_when_there_is_none(self):
        shell = self.press(None)
        shell.launcher.launch.assert_not_called()
        shell.notifications.notify_internal.assert_called_once()


@needs_gtk
class SoundAndMicrophone(unittest.TestCase):
    def test_the_hover_label_says_the_volume(self):
        from tessera_shell import services

        audio = services.Audio.__new__(services.Audio)
        audio.volume, audio.muted = 0.4, False
        self.assertEqual(audio.describe(), "Volume 40%")
        audio.muted = True
        self.assertEqual(audio.describe(), "Sound is muted")

    def test_the_microphone_key_reports_what_it_did(self):
        from tessera_shell import services

        def answer(args, done):
            done(True, "Volume: 1.00 [MUTED]" if args[1] == "get-volume" else "")

        heard = []
        with mock.patch.object(services, "run_async", answer):
            services.Audio.__new__(services.Audio).toggle_mic(heard.append)
        self.assertEqual(heard, [True])

    def test_hover_labels_are_not_see_through(self):
        rule = "window.tessera-layer > tooltip, tooltip.background {"
        self.assertIn(rule, theme.STYLESHEET)


@needs_gtk
class EnhancedOpenWifi(unittest.TestCase):
    """"Enhanced Open" (OWE) Wi-Fi is encrypted but has no password."""

    # NM80211ApFlags / NM80211ApSecurityFlags, from NetworkManager's D-Bus API.
    PRIVACY, PSK, SAE, OWE, OWE_TM = 0x1, 0x100, 0x400, 0x800, 0x1000

    def settings_for(self, flags, rsn, password=""):
        from tessera_shell import services

        values = {"Flags": flags, "WpaFlags": 0, "RsnFlags": rsn}
        ap = mock.Mock()
        ap.get_cached_property = lambda name: GLib.Variant("u", values[name])
        found = services.Network._security_for(ap, password)
        return (services.needs_password(flags, 0, rsn),
                {key: value.unpack() for group in found.values() for key, value in group.items()})

    def test_no_password_is_asked_for(self):
        for flags, rsn in ((self.PRIVACY, self.OWE), (0, self.OWE_TM)):
            self.assertEqual(self.settings_for(flags, rsn), (False, {"key-mgmt": "owe"}))

    def test_password_networks_are_unchanged(self):
        self.assertEqual(self.settings_for(self.PRIVACY, self.PSK, "secret12"),
                         (True, {"key-mgmt": "wpa-psk", "psk": "secret12"}))
        self.assertEqual(self.settings_for(self.PRIVACY, self.SAE, "secret12"),
                         (True, {"key-mgmt": "sae", "psk": "secret12"}))
        self.assertEqual(self.settings_for(0, 0), (False, {}))


@needs_gtk
class SocketPath(unittest.TestCase):
    """Where the shell looks for the window manager's control socket, which
    has to be where the window manager puts it (compositor/src/ipc.c)."""

    def test_the_same_name_in_both_programs(self):
        source = (ROOT / "compositor" / "src" / "ipc.c").read_text(encoding="utf-8")
        body = source[source.index("static bool socket_path"):]
        body = body[:body.index("\n}")]
        self.assertIn('"%s/tessera-%s.sock"', body)
        self.assertIn("/run/user/%lu", body)
        self.assertIn("XDG_RUNTIME_DIR", body)

    def test_folder_from_the_environment(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"XDG_RUNTIME_DIR": home, "WAYLAND_DISPLAY": "wayland-1", "TESSERA_SOCK": ""}
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertEqual(ipc.socket_path(), os.path.join(home, "tessera-wayland-1.sock"))

    def test_default_display(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"XDG_RUNTIME_DIR": home, "TESSERA_SOCK": ""}
            env["WAYLAND_DISPLAY"] = ""
            with mock.patch.dict(os.environ, env, clear=False):
                os.environ.pop("WAYLAND_DISPLAY", None)
                self.assertEqual(ipc.socket_path(), os.path.join(home, "tessera-wayland-0.sock"))

    def test_a_folder_of_someone_else_is_not_used(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"XDG_RUNTIME_DIR": os.path.join(home, "nope"), "TESSERA_SOCK": ""}
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertIsNone(ipc.socket_path())
                self.assertIsNone(ipc.runtime_dir())

    def test_the_folder_wins_when_the_desktop_is_there(self):
        """A program of yours that sets TESSERA_SOCK would otherwise point the
        bar at a desktop of its own, and its answers would look real."""
        with tempfile.TemporaryDirectory() as home:
            real = os.path.join(home, "tessera-wayland-0.sock")
            pathlib.Path(real).write_text("", encoding="utf-8")
            env = {"XDG_RUNTIME_DIR": home, "TESSERA_SOCK": "/tmp/elsewhere.sock"}
            with mock.patch.dict(os.environ, env, clear=False):
                env.pop("WAYLAND_DISPLAY", None)
                self.assertEqual(ipc.socket_path(), real)

    def test_the_variable_is_the_fallback(self):
        """A desktop that put its socket elsewhere still reaches its own bar:
        it exports the variable, and nothing is in the folder to disagree."""
        with tempfile.TemporaryDirectory() as home:
            env = {"XDG_RUNTIME_DIR": home, "TESSERA_SOCK": "/tmp/elsewhere.sock"}
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertEqual(ipc.socket_path(), "/tmp/elsewhere.sock")


@needs_gtk
class Accents(unittest.TestCase):
    """The accent colours are listed in the window manager and in the shell;
    they must be the same."""

    def test_same_in_both(self):
        source = (ROOT / "compositor" / "src" / "config.c").read_text(encoding="utf-8")
        table = source[source.index("} accents[] = {"):]
        table = table[:table.index("};")]
        in_c = {name: (dark, light) for name, dark, light in
                re.findall(r'\{\s*"(\w+)",\s*"(#[0-9a-fA-F]+)",\s*"(#[0-9a-fA-F]+)"\s*\}', table)}
        self.assertTrue(in_c, "could not find the accents table in config.c")
        self.assertEqual(in_c, theme.ACCENTS)

    def test_colour_codes(self):
        orange_dark, orange_light = theme.ACCENTS["orange"]
        self.assertEqual(theme.accent_hex("blue", True), theme.ACCENTS["blue"][0])
        self.assertEqual(theme.accent_hex("#12aBcD", True), "#12aBcD")
        self.assertEqual(theme.accent_hex("#12abcdef", False), "#12abcd")
        for wrong in ("#zzzzzz", "#12345z", "#1234", "12abcd", "#12abcd ", "", "#12abcde"):
            self.assertEqual(theme.accent_hex(wrong, True), orange_dark, wrong)
            self.assertEqual(theme.accent_hex(wrong, False), orange_light, wrong)
        # Text on the accent is worked out from any colour accepted here.
        self.assertIn(theme.on_accent(theme.accent_hex("#ffffff", True)), ("#111111", "#ffffff"))


@needs_gtk
class Terminal(unittest.TestCase):
    def which(self, *installed):
        return mock.patch("shutil.which", lambda name: name if name in installed else None)

    def test_flags(self):
        run = ["sh", "-c", "tessera-update"]
        with self.which("foot", "gnome-terminal", "xfce4-terminal", "konsole", "xterm"):
            self.assertEqual(terminal.terminal_command("foot", run), ["foot"] + run)
            self.assertEqual(terminal.terminal_command("gnome-terminal", run),
                             ["gnome-terminal", "--"] + run)
            self.assertEqual(terminal.terminal_command("xfce4-terminal", run),
                             ["xfce4-terminal", "-x"] + run)
            self.assertEqual(terminal.terminal_command("konsole", run), ["konsole", "-e"] + run)
            self.assertEqual(terminal.terminal_command("xterm -fa Mono", run),
                             ["xterm", "-fa", "Mono", "-e"] + run)

    def test_fallbacks(self):
        run = ["true"]
        with self.which("xdg-terminal-exec"):
            self.assertEqual(terminal.terminal_command("missing-terminal", run),
                             ["xdg-terminal-exec", "true"])
        with self.which():
            self.assertEqual(terminal.terminal_command("", run),
                             ["x-terminal-emulator", "-e", "true"])


@needs_gtk
class Notifications(unittest.TestCase):
    def setUp(self):
        try:
            gi.require_version("Gtk4LayerShell", "1.0")
            from tessera_shell import notifications
        except (ImportError, ValueError) as error:
            self.skipTest(f"needs the shell's libraries: {error}")
        self.notifications = notifications
        self.safe_markup = notifications.safe_markup

    def test_keeps_simple_formatting(self):
        self.assertEqual(self.safe_markup("<b>Hi</b> & bye"), "<b>Hi</b> &amp; bye")

    def test_removes_links_and_images(self):
        self.assertEqual(self.safe_markup('<a href="x">link</a><img src="y"/>'), "link")

    def test_escapes_everything_else(self):
        self.assertEqual(self.safe_markup("<script>x</script>"), "&lt;script&gt;x&lt;/script&gt;")

    def test_broken_markup(self):
        self.assertEqual(self.safe_markup("<b>open"), "open")

    def test_entities_are_decoded_once(self):
        """An app writes & as &amp; in the body; the pop-up must show &, the
        same as the history list does, and not the word &amp;."""
        self.assertEqual(self.safe_markup("Tom &amp; Jerry"), "Tom &amp; Jerry")
        self.assertEqual(self.safe_markup("5 &lt; 6"), "5 &lt; 6")
        self.assertEqual(self.safe_markup("<b>Hi</b> &amp; bye"), "<b>Hi</b> &amp; bye")

    def test_entities_in_broken_markup(self):
        self.assertEqual(self.safe_markup("Tom &amp; <b>open"), "Tom &amp; open")

    def centre(self, dnd=True):
        """The notification centre built without its window: only the
        bookkeeping is under test. With Do not disturb on, no pop-up is made
        either, so nothing needs a screen. Returns it and a log of how often
        the history listeners were called."""
        center = self.notifications.Notifications.__new__(self.notifications.Notifications)
        center.next_id = 1
        center.active = {}
        center.history = []
        center.dnd = dnd
        center._history_listeners = []
        calls = []
        center._history_listeners.append(lambda: calls.append(center.unseen_count))
        return center, calls

    def post(self, center, summary="Hello"):
        return center.show("app", 0, "", summary, "", [], {}, -1)

    def test_a_note_under_the_pointer_stays(self):
        center, _ = self.centre(dnd=False)
        card = object()
        center.active[1] = {"widget": card, "ms": 60000, "timer": None}
        center._release(1, card)
        self.assertTrue(center.active[1]["timer"])
        center._hold(1, card)
        self.assertIsNone(center.active[1]["timer"])
        center._release(1, object())  # the card it replaced
        self.assertIsNone(center.active[1]["timer"])
        center._release(1, card)
        GLib.source_remove(center.active[1]["timer"])

    def test_do_not_disturb_with_a_click_action(self):
        center, _ = self.centre()
        nid = center.notify_internal("Screenshot saved", on_action=lambda key: None)
        self.assertNotIn(nid, center.active)
        self.assertEqual([entry["id"] for entry in center.history], [nid])

    def test_new_notes_count_until_they_are_seen(self):
        center, _ = self.centre()
        self.assertEqual(center.unseen_count, 0)
        self.post(center, "one")
        self.post(center, "two")
        self.assertEqual(center.unseen_count, 2)
        center.mark_seen()
        self.assertEqual(center.unseen_count, 0)
        self.assertEqual(len(center.history), 2)
        self.post(center, "three")
        self.assertEqual(center.unseen_count, 1)

    def test_a_note_that_replaces_another_is_new_again(self):
        center, _ = self.centre()
        nid = self.post(center)
        center.mark_seen()
        center.show("app", nid, "", "Hello again", "", [], {}, -1)
        self.assertEqual(len(center.history), 1)
        self.assertEqual(center.unseen_count, 1)

    def test_clearing_the_history_clears_the_count(self):
        center, _ = self.centre()
        self.post(center)
        center.clear_history()
        self.assertEqual(center.unseen_count, 0)

    def test_marking_seen_says_so_only_when_something_changed(self):
        """The bar redraws every time it hears, so a quiet panel open must not
        make it redraw for nothing."""
        center, calls = self.centre()
        center.mark_seen()
        self.assertEqual(calls, [])
        self.post(center)
        calls.clear()
        center.mark_seen()
        self.assertEqual(calls, [0])
        center.mark_seen()
        self.assertEqual(calls, [0])

    def test_do_not_disturb_is_announced_when_it_changes(self):
        center, calls = self.centre(dnd=False)
        center.set_dnd(True)
        self.assertTrue(center.dnd)
        center.set_dnd(False)
        self.assertFalse(center.dnd)
        self.assertEqual(len(calls), 2)

    def test_icon_paths(self):
        local_path = self.notifications.local_path
        self.assertEqual(local_path("file:///usr/share/icons/a.png"), "/usr/share/icons/a.png")
        self.assertEqual(local_path("/usr/share/icons/a.png"), "/usr/share/icons/a.png")
        self.assertEqual(local_path("dialog-information"), "dialog-information")
        self.assertEqual(local_path(""), "")
        self.assertIsNone(local_path(None))

    def test_icon_address_that_cannot_be_read(self):
        local_path = self.notifications.local_path
        self.assertIsNone(local_path("file://"))
        self.assertIsNone(local_path("file:///%zz"))
        self.assertIsNone(local_path("file:///a%00b"))


@needs_gtk
class Dates(unittest.TestCase):
    """The time and date the bar and the panel show, said in one place.

    The bug this holds shut is the format string: the day of the month with no
    leading zero is written `%-d` by glibc and printed out as typed by other C
    libraries, so a widget that spelled it that way would show
    `Saturday %-d November` on anything but Debian.
    """

    def day(self, number):
        # The 7th or the 26th of November 2026, at noon, in this machine's zone:
        # only the day of the month is what these tests are about.
        return GLib.DateTime.new_local(2026, 11, number, 12, 0, 0)

    def test_the_day_of_the_month_has_no_leading_zero(self):
        for number, expected in ((7, "7"), (26, "26")):
            words = clock.date_text(at=self.day(number)).split()
            self.assertEqual(words[1], expected, words)

    def test_no_format_letters_leak_into_what_you_see(self):
        for with_year in (False, True):
            text = clock.date_text(with_year=with_year, at=self.day(7))
            self.assertNotIn("%", text, text)
            self.assertNotIn("-", text.split()[1], text)

    def test_the_year_only_shows_when_there_is_room_for_it(self):
        self.assertTrue(clock.date_text(with_year=True, at=self.day(7)).endswith("2026"))
        self.assertNotIn("2026", clock.date_text(at=self.day(7)))

    def test_the_bar_clock_is_two_digits_a_colon_and_two_more(self):
        self.assertRegex(clock.clock_text(at=self.day(7)), r"^\d\d:\d\d$")

    def test_asking_for_this_moment_works_too(self):
        """The widgets pass no time of their own, so the no-argument path is the
        one that matters: it is where a constructor named one letter off hides."""
        self.assertRegex(clock.clock_text(), r"^\d\d:\d\d$")
        for with_year in (False, True):
            text = clock.date_text(with_year=with_year)
            self.assertNotIn("%", text, text)
            self.assertGreaterEqual(len(text.split()), 3, text)


@needs_gtk
class GapsAndMetrics(unittest.TestCase):
    """The gaps table, and the bar sizes built on it.

    The window manager's half of this table is checked in
    compositor/tests/config_test.c. The two must agree: with gaps=-1 the
    window manager followed layout_size while the shell clamped the same
    value to 0, so the bar sat at a different margin from the gap between
    windows. Each side is checked against the table here and there."""

    def test_the_gaps_table(self):
        gaps_for_config = shell_module("main").gaps_for_config
        for cfg, compact in (({}, False), ({"gaps": ""}, False), ({"gaps": "auto"}, False),
                             ({"gaps": "-1"}, False), ({"gaps": "-5"}, False),
                             ({"gaps": "abc"}, False), ({"gaps": "12abc"}, False)):
            self.assertEqual(gaps_for_config(cfg, compact), 14, cfg)
            self.assertEqual(gaps_for_config(cfg, True), 8, cfg)
        self.assertEqual(gaps_for_config({"gaps": "0"}, False), 0)
        self.assertEqual(gaps_for_config({"gaps": "12"}, False), 12)
        self.assertEqual(gaps_for_config({"gaps": "200"}, False), 64)

    def metrics(self, cfg, height):
        shell = shell_module("main").Shell.__new__(shell_module("main").Shell)
        shell.cfg = cfg
        monitor = types.SimpleNamespace(
            get_geometry=lambda: types.SimpleNamespace(height=height))
        return shell.metrics(monitor)

    def test_metrics_follow_the_table(self):
        got = self.metrics({"gaps": "-1", "layout_size": "comfortable"}, 1080)
        self.assertEqual((got["gaps"], got["compact"], got["bar"], got["margin"]),
                         (14, False, 44, 12))
        got = self.metrics({"gaps": "0"}, 1080)
        self.assertEqual(got["gaps"], 0)
        got = self.metrics({}, 700)
        self.assertEqual((got["gaps"], got["compact"], got["bar"], got["margin"]),
                         (8, True, 36, 8))
        got = self.metrics({"layout_size": "compact"}, 1080)
        self.assertTrue(got["compact"])
        got = self.metrics({"layout_size": "comfortable"}, 700)
        self.assertFalse(got["compact"])


@needs_gtk
class BatteryWarnings(unittest.TestCase):
    """Two warnings on the way down: a gentle one at twenty percent,
    the urgent one at ten - each once per discharge, and only while
    actually running down."""

    def make_shell(self, percent, charging=False, present=True, time_to_empty=0):
        module = shell_module("main")
        shell = module.Shell.__new__(module.Shell)
        shell.battery = types.SimpleNamespace(present=present, charging=charging,
                                              percent=percent,
                                              time_to_empty=time_to_empty)
        shell.notifications = types.SimpleNamespace(show=mock.Mock())
        shell._low_battery_warned = False
        shell._battery_warned_at_20 = False
        return module, shell

    def shown(self, shell):
        """(title, urgency) of every note shown so far."""
        return [(call[0][3], call[0][6]["urgency"])
                for call in shell.notifications.show.call_args_list]

    def test_gentle_at_twenty_urgent_at_ten(self):
        _module, shell = self.make_shell(20)
        shell._check_battery()
        self.assertEqual(self.shown(shell), [("Battery is getting low", 1)])
        shell._check_battery()
        shell.battery.percent = 15
        shell._check_battery()
        self.assertEqual(len(self.shown(shell)), 1)
        shell.battery.percent = 10
        shell._check_battery()
        self.assertEqual(self.shown(shell),
                         [("Battery is getting low", 1), ("Battery is low", 2)])
        shell._check_battery()
        self.assertEqual(len(self.shown(shell)), 2)

    def test_starting_below_ten_shows_only_the_urgent_one(self):
        _module, shell = self.make_shell(8)
        shell._check_battery()
        self.assertEqual(self.shown(shell), [("Battery is low", 2)])
        shell.battery.percent = 18
        shell._check_battery()
        self.assertEqual(len(self.shown(shell)), 1)

    def test_each_warning_rearms_only_after_a_real_recovery(self):
        _module, shell = self.make_shell(20)
        shell._check_battery()
        self.assertEqual(len(self.shown(shell)), 1)
        # Hovering just above the line is not a recovery.
        shell.battery.percent = 24
        shell._check_battery()
        shell.battery.percent = 20
        shell._check_battery()
        self.assertEqual(len(self.shown(shell)), 1)
        # A proper charge re-arms both.
        shell.battery.percent = 26
        shell._check_battery()
        shell.battery.percent = 20
        shell._check_battery()
        self.assertEqual(len(self.shown(shell)), 2)
        shell.battery.charging = True
        shell._check_battery()
        shell.battery.charging = False
        shell.battery.percent = 10
        shell._check_battery()
        self.assertEqual(self.shown(shell)[-1], ("Battery is low", 2))

    def test_never_while_charging_or_absent(self):
        _module, shell = self.make_shell(5, charging=True)
        shell._check_battery()
        _module, shell = self.make_shell(5, present=False)
        shell._check_battery()
        self.assertEqual(shell.notifications.show.call_count, 0)

    def test_the_gentle_one_says_how_long_is_left(self):
        module, shell = self.make_shell(18, time_to_empty=5400)
        shell._check_battery()
        body = shell.notifications.show.call_args[0][4]
        self.assertIn("18%", body)
        self.assertIn(module.services.format_duration(5400), body)


@needs_gtk
class IpcSend(unittest.TestCase):
    """A command to the desktop and back, against a socket that only just
    behaves like one: send() waits on the interface thread, so a desktop
    that never answers must not be able to hold it hostage."""

    def serve_once(self, reply, pieces=False):
        runtime = tempfile.mkdtemp(prefix="tessera-ipc-send-")
        self.addCleanup(shutil.rmtree, runtime, True)
        path = os.path.join(runtime, "tessera-wayland-0.sock")
        heard = []

        listening = threading.Event()

        def serve():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(path)
                server.listen(1)
                # The socket file appears at bind(), before listen(): a
                # client who connects in between is refused, which is how
                # this flaked against a parallel CI run's timing.
                listening.set()
                conn, _addr = server.accept()
                with conn:
                    heard.append(conn.recv(4096))
                    try:
                        if reply is None:
                            time.sleep(3)
                        elif pieces:
                            conn.sendall(reply[:5])
                            time.sleep(0.1)
                            conn.sendall(reply[5:])
                        else:
                            conn.sendall(reply)
                    except OSError:
                        pass  # the client hung up first (the oversized test)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.assertTrue(listening.wait(timeout=5),
                        "the fake desktop never started listening")
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime,
                                           "WAYLAND_DISPLAY": "wayland-0"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TESSERA_SOCK", None)
        return heard, thread

    def test_a_reply_comes_back(self):
        heard, thread = self.serve_once(b'{"ok":true}\n')
        self.assertEqual(ipc.send("lock"), {"ok": True})
        thread.join(timeout=5)
        self.assertEqual(heard, [b"lock\n"])

    def test_no_answer_means_none_not_a_freeze(self):
        _heard, _thread = self.serve_once(None)
        started = time.monotonic()
        self.assertIsNone(ipc.send("lock"))
        self.assertLess(time.monotonic() - started, 2.5,
                        "send() waited on a desktop that never answered")

    def test_a_reply_in_pieces_comes_back_whole(self):
        """A reply can arrive in several packets; send() reads to the
        newline rather than treating the first chunk as the whole."""
        heard, thread = self.serve_once(b'{"ok":true}\n', pieces=True)
        self.assertEqual(ipc.send("lock"), {"ok": True})
        thread.join(timeout=5)
        self.assertEqual(heard, [b"lock\n"])

    def test_an_endless_reply_is_cut_off(self):
        """Two megabytes with no newline: send() stops at its bound and
        answers None, instead of reading until the desktop stops."""
        _heard, _thread = self.serve_once(b"x" * (2 * 1024 * 1024))
        started = time.monotonic()
        self.assertIsNone(ipc.send("lock"))
        self.assertLess(time.monotonic() - started, 2.5,
                        "send() kept reading an endless reply")

    def test_async_reply_arrives_on_the_main_loop(self):
        heard, thread = self.serve_once(b'{"ok":true}\n')
        replies = []
        loop = GLib.MainLoop()

        def done(reply):
            replies.append(reply)
            loop.quit()

        ipc.send_async("lock", done=done)
        GLib.timeout_add_seconds(10, loop.quit)
        loop.run()
        thread.join(timeout=5)
        self.assertEqual(replies, [{"ok": True}])
        self.assertEqual(heard, [b"lock\n"])

    def test_async_send_does_not_wait_for_a_silent_desktop(self):
        """The point of send_async: the caller comes back at once, and
        the failure arrives later as a done(None) on the main loop."""
        self.serve_once(None)
        replies = []
        loop = GLib.MainLoop()

        def done(reply):
            replies.append(reply)
            loop.quit()

        started = time.monotonic()
        ipc.send_async("lock", done=done)
        self.assertLess(time.monotonic() - started, 0.5,
                        "send_async waited like send does")
        GLib.timeout_add_seconds(10, loop.quit)
        loop.run()
        self.assertEqual(replies, [None])

    def test_async_without_a_callback_still_sends(self):
        heard, thread = self.serve_once(b'{"ok":true}\n')
        ipc.send_async("lock")
        thread.join(timeout=5)
        self.assertEqual(heard, [b"lock\n"])


@needs_gtk
class EventStreamWhenTheDesktopDiesAtOnce(unittest.TestCase):
    """A desktop that accepts the connection and dies before reading the
    subscribe line must be a retry like any other miss - the failing write
    used to escape _connect, kill the retry timer, and leave the shell
    running screenless (see AShellWithoutItsDesktop). And it must count
    toward giving up: a write that lands in a closing socket "succeeds",
    so only a line actually read may reset the miss count, or a desktop
    that only ever hangs up would be retried forever."""

    def test_it_gives_up_when_every_answer_is_a_hangup(self):
        runtime = tempfile.mkdtemp(prefix="tessera-ipc-race-")
        self.addCleanup(shutil.rmtree, runtime, True)
        path = os.path.join(runtime, "tessera-wayland-0.sock")
        stop = threading.Event()
        self.addCleanup(stop.set)
        listening = threading.Event()

        def serve():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.settimeout(0.2)
                server.bind(path)
                server.listen(8)
                listening.set()
                while not stop.is_set():
                    try:
                        conn, _addr = server.accept()
                    except socket.timeout:
                        continue
                    conn.close()  # gone before anything is read

        threading.Thread(target=serve, daemon=True).start()
        self.assertTrue(listening.wait(timeout=5),
                        "the hanging-up server never started listening")
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime,
                                           "WAYLAND_DISPLAY": "wayland-0"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TESSERA_SOCK", None)

        lost = []
        loop = GLib.MainLoop()

        def gone():
            lost.append(True)
            loop.quit()
            return False

        ipc.EventStream(lambda event: None, on_lost=gone, give_up_after=2)
        GLib.timeout_add_seconds(30, loop.quit)
        loop.run()
        self.assertTrue(lost, "the shell kept retrying a desktop that only hangs up")


@needs_gtk
class EventStreamDelivers(unittest.TestCase):
    """The healthy path, which the give-up tests do not reach: events
    arrive over the socket, and after the desktop restarts they arrive
    again on a fresh connection. Same real-socket, real-loop setup and
    listen-before-connect care as the hangup test."""

    def fake_desktop(self, path, lines, hold, wait_free=False):
        """One fake desktop lifetime on `path`: accept, read the
        subscribe line into the returned list, send each of `lines`,
        then stay open (`hold`) or hang up and take the socket file
        with it. With `wait_free`, first wait for a previous lifetime
        to take the path away (the restart case)."""
        listening = threading.Event()
        heard = []

        def serve():
            if wait_free:
                for _ in range(200):
                    if not os.path.exists(path):
                        break
                    time.sleep(0.05)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(path)
                server.listen(1)
                listening.set()
                conn, _addr = server.accept()
                with conn:
                    heard.append(conn.recv(4096))
                    for line in lines:
                        conn.sendall(line)
                    if hold:
                        time.sleep(30)
            if not hold:
                try:
                    os.unlink(path)
                except OSError:
                    pass

        threading.Thread(target=serve, daemon=True).start()
        if not wait_free:
            self.assertTrue(listening.wait(timeout=5),
                            "the fake desktop never started listening")
        return heard

    def use_runtime(self, runtime):
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime,
                                           "WAYLAND_DISPLAY": "wayland-0"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TESSERA_SOCK", None)

    def run_stream(self, events, give_up_after=5, timeout=20):
        """Runs an EventStream until two events arrive (or the timeout
        safety net quits the loop, which the assertions then punish)."""
        loop = GLib.MainLoop()

        def on_event(event):
            events.append(event)
            if len(events) >= 2:
                loop.quit()

        ipc.EventStream(on_event, give_up_after=give_up_after)
        GLib.timeout_add_seconds(timeout, loop.quit)
        loop.run()

    def test_events_arrive_over_the_socket(self):
        runtime = tempfile.mkdtemp(prefix="tessera-ipc-live-")
        self.addCleanup(shutil.rmtree, runtime, True)
        path = os.path.join(runtime, "tessera-wayland-0.sock")
        heard = self.fake_desktop(path, [b'{"workspace": 1}\n', b'{"focus": "x"}\n'],
                                  hold=True)
        self.use_runtime(runtime)
        events = []
        self.run_stream(events)
        self.assertEqual(events, [{"workspace": 1}, {"focus": "x"}])
        self.assertEqual(heard, [b"subscribe\n"])

    def test_events_arrive_again_after_a_restart(self):
        runtime = tempfile.mkdtemp(prefix="tessera-ipc-restart-")
        self.addCleanup(shutil.rmtree, runtime, True)
        path = os.path.join(runtime, "tessera-wayland-0.sock")
        heard_first = self.fake_desktop(path, [b'{"workspace": 1}\n'], hold=False)
        heard_second = self.fake_desktop(path, [b'{"workspace": 2}\n'], hold=True,
                                         wait_free=True)
        self.use_runtime(runtime)
        events = []
        self.run_stream(events)
        self.assertEqual(events, [{"workspace": 1}, {"workspace": 2}])
        self.assertEqual(heard_first, [b"subscribe\n"])
        self.assertEqual(heard_second, [b"subscribe\n"])


@needs_gtk
class ServicesPure(unittest.TestCase):
    """The parts of services.py that are arithmetic and flags: battery time,
    whether a network needs a password, and which wireless icon a signal
    earns. None of them needs a machine on the other end."""

    def setUp(self):
        self.services = shell_module("services")

    def test_battery_time_is_said_simply(self):
        cases = {0: "0 min", 59: "0 min", 60: "1 min", 3599: "59 min",
                 3600: "1 h", 3660: "1 h 1 min", 7200: "2 h", 7320: "2 h 2 min"}
        for seconds, expected in cases.items():
            self.assertEqual(self.services.format_duration(seconds), expected, seconds)

    def test_open_and_enhanced_open_networks_need_no_password(self):
        s = self.services
        self.assertFalse(s.needs_password(0, 0, 0))
        self.assertTrue(s.needs_password(s.AP_FLAGS_PRIVACY, 0, 0))
        self.assertTrue(s.needs_password(s.AP_FLAGS_PRIVACY, s.KEY_MGMT_PSK, 0))
        self.assertTrue(s.needs_password(s.AP_FLAGS_PRIVACY, 0, s.KEY_MGMT_SAE))
        # Enhanced Open: encrypted, with nobody's password to type.
        self.assertFalse(s.needs_password(s.AP_FLAGS_PRIVACY, s.KEY_MGMT_OWE, 0))
        self.assertFalse(s.needs_password(s.AP_FLAGS_PRIVACY, s.KEY_MGMT_OWE_TM, 0))
        # ...unless a real key management is also offered.
        self.assertTrue(s.needs_password(s.AP_FLAGS_PRIVACY,
                                         s.KEY_MGMT_OWE | s.KEY_MGMT_PSK, 0))

    def test_a_network_name_that_is_not_utf8_still_reads(self):
        self.assertEqual(self.services._ssid_text(b"Home"), "Home")
        broken = self.services._ssid_text(b"\xff\xfe")
        self.assertEqual(broken, chr(0xFFFD) * 2)

    def test_the_wireless_icon_follows_the_signal(self):
        icon = self.services.signal_icon
        weak = "network-wireless-signal-weak-symbolic"
        ok = "network-wireless-signal-ok-symbolic"
        good = "network-wireless-signal-good-symbolic"
        excellent = "network-wireless-signal-excellent-symbolic"
        for signal, expected in ((0, weak), (24, weak), (25, ok), (49, ok),
                                 (50, good), (74, good), (75, excellent), (100, excellent)):
            self.assertEqual(icon(signal), expected, signal)


@needs_gtk
class SwitcherAppLookup(unittest.TestCase):
    """Finding the app a window belongs to, for the switcher's icon.

    The direct lookup by desktop id, the fall back to scanning every app
    comparing startup class and id, and the cache that keeps the scan to
    once per app id - including for an app that turns out not to exist."""

    def setUp(self):
        self.switcher = shell_module("switcher")
        self.saved_cache = dict(self.switcher._app_cache)
        self.switcher._app_cache.clear()

    def tearDown(self):
        self.switcher._app_cache.clear()
        self.switcher._app_cache.update(self.saved_cache)

    def test_no_app_id_means_no_app(self):
        self.assertIsNone(self.switcher.app_for_window(""))
        self.assertIsNone(self.switcher.app_for_window(None))

    def test_the_direct_lookup_is_cached(self):
        found = object()
        new = mock.Mock(return_value=found)
        with mock.patch.object(self.switcher.Gio.DesktopAppInfo, "new", new):
            self.assertIs(self.switcher.app_for_window("org.example.App"), found)
            self.assertIs(self.switcher.app_for_window("org.example.App"), found)
        new.assert_called_once_with("org.example.App.desktop")

    def test_the_scan_matches_class_and_id_without_case(self):
        class FakeDesktop:
            """Stands in for Gio.DesktopAppInfo: app_for_window checks
            isinstance() against it, and looks a desktop file up by name."""

            def __init__(self, desktop_id, wm_class):
                self._id, self._wm = desktop_id, wm_class

            @staticmethod
            def new(_desktop_id):
                raise TypeError("no such desktop file")

            def get_id(self):
                return self._id

            def get_startup_wm_class(self):
                return self._wm

        apps = [FakeDesktop("other.desktop", "other"),
                FakeDesktop("org.example.Thing.desktop", "something"),
                FakeDesktop("unrelated.desktop", "example")]
        fake_gio = mock.Mock()
        fake_gio.DesktopAppInfo = FakeDesktop
        fake_gio.AppInfo.get_all.return_value = apps
        with mock.patch.object(self.switcher, "Gio", fake_gio):
            self.assertIs(self.switcher.app_for_window("EXAMPLE"), apps[2])
            self.assertIs(self.switcher.app_for_window("thing"), apps[1])
            self.assertIsNone(self.switcher.app_for_window("missing"))
            calls = fake_gio.AppInfo.get_all.call_count
            self.assertIsNone(self.switcher.app_for_window("missing"))
            self.assertEqual(fake_gio.AppInfo.get_all.call_count, calls,
                             "a miss is cached too, or every Alt+Tab rescans")


@needs_gtk
class HelpStateDir(unittest.TestCase):
    """Where the help screen remembers being shown once."""

    def test_state_home_wins(self):
        help_module = shell_module("help")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": "/some/state"}):
            self.assertEqual(help_module.state_dir(), "/some/state/tessera")

    def test_home_is_the_fallback(self):
        help_module = shell_module("help")
        with mock.patch.dict(os.environ, {"HOME": "/home/tester"}):
            os.environ.pop("XDG_STATE_HOME", None)
            self.assertEqual(help_module.state_dir(),
                             "/home/tester/.local/state/tessera")


@needs_gtk
class LauncherDisplayName(unittest.TestCase):
    """The name at the foot of the launcher, from the passwd entry."""

    def name_for(self, gecos, pw_name="jane", uid_error=False):
        launcher = shell_module("launcher")
        entry = types.SimpleNamespace(pw_gecos=gecos, pw_name=pw_name)
        getpwuid = mock.Mock(side_effect=KeyError) if uid_error \
            else mock.Mock(return_value=entry)
        with mock.patch.object(launcher.pwd, "getpwuid", getpwuid):
            return launcher.display_name()

    def test_the_gecos_name_up_to_the_first_comma(self):
        self.assertEqual(self.name_for("Jane Doe,Flat 2,555"), "Jane Doe")

    def test_no_gecos_means_the_login_name(self):
        self.assertEqual(self.name_for(""), "jane")
        self.assertEqual(self.name_for(",,,"), "jane")

    def test_no_passwd_entry_means_the_user_variable(self):
        with mock.patch.dict(os.environ, {"USER": "fallback"}):
            self.assertEqual(self.name_for("", uid_error=True), "fallback")


@needs_gtk
class LayerClear(unittest.TestCase):
    """Emptying a box: every child goes, in order, and nothing else."""

    def test_clear_removes_every_child(self):
        layer = shell_module("layer")

        class Child:
            def __init__(self, name):
                self.name, self.next = name, None

            def get_next_sibling(self):
                return self.next

        class Box:
            def __init__(self, children):
                self.children = list(children)
                for first, second in zip(self.children, self.children[1:]):
                    first.next = second

            def get_first_child(self):
                return self.children[0] if self.children else None

            def remove(self, child):
                self.children.remove(child)

        box = Box([Child("a"), Child("b"), Child("c")])
        layer.clear(box)
        self.assertEqual(box.children, [])
        layer.clear(box)  # and an empty box stays empty, without complaint


@needs_gtk
class BarLogic(unittest.TestCase):
    """The bar's scrolling, its clock's next minute, the bell, and which
    screen's workspaces a bar is showing - checked with the widgets mocked,
    so none of it needs a display."""

    def bar(self):
        return shell_module("bar").Bar.__new__(shell_module("bar").Bar)

    def test_the_clock_waits_for_the_next_minute(self):
        bar = shell_module("bar")
        for sec, expected in ((0, 60), (30, 30), (59, 1)):
            moment = types.SimpleNamespace(tm_sec=sec)
            with mock.patch.object(bar.time, "localtime", return_value=moment):
                self.assertEqual(bar.Bar._seconds_to_minute(), expected, sec)

    def test_scrolling_sends_one_workspace_change_per_flick(self):
        bar = self.bar()
        bar._scroll_ready, bar._scroll_total = True, 0.0
        bar._send_workspace = mock.Mock()
        with mock.patch.object(shell_module("bar").GLib, "timeout_add", return_value=1):
            self.assertTrue(bar._on_scroll(None, 0, 0.6))
            bar._send_workspace.assert_not_called()
            self.assertTrue(bar._on_scroll(None, 0, 0.6))
            bar._send_workspace.assert_called_once_with("next")
            # still cooling down: the rest of the flick goes nowhere
            bar._on_scroll(None, 0, 5.0)
            bar._send_workspace.assert_called_once_with("next")
            self.assertFalse(bar._scroll_cooldown())
            bar._on_scroll(None, -1.2, 0)
            bar._send_workspace.assert_called_with("prev")

    def notify_case(self, count, dnd):
        bar = self.bar()
        bar.notif_icon = mock.Mock()
        bar.shell = types.SimpleNamespace(
            notifications=types.SimpleNamespace(unseen_count=count, dnd=dnd))
        bar.update_notifications()
        return bar.notif_icon

    def test_the_bell_says_how_many_and_why(self):
        icon = self.notify_case(0, False)
        icon.set_visible.assert_called_once_with(False)
        icon.set_from_icon_name.assert_not_called()

        icon = self.notify_case(2, False)
        icon.set_from_icon_name.assert_called_once_with(
            "preferences-system-notifications-symbolic")
        icon.set_tooltip_text.assert_called_once_with("2 new notifications")
        icon.set_visible.assert_called_once_with(True)

        icon = self.notify_case(1, True)
        icon.set_from_icon_name.assert_called_once_with("notifications-disabled-symbolic")
        icon.set_tooltip_text.assert_called_once_with(
            "Do not disturb is on, 1 new notification")

        icon = self.notify_case(0, True)
        icon.set_tooltip_text.assert_called_once_with("Do not disturb is on")
        icon.set_visible.assert_called_once_with(True)

    def test_a_bar_shows_its_own_screens_state(self):
        bar = self.bar()
        bar.monitor = types.SimpleNamespace(get_connector=lambda: "HDMI-A-1")
        own = {"name": "HDMI-A-1", "workspace": 3}
        state = {"workspace": 1, "outputs": [{"name": "DP-1", "workspace": 2}, own]}
        self.assertIs(bar._own_screen(state), own)
        bar.monitor = types.SimpleNamespace(get_connector=lambda: "eDP-1")
        self.assertIs(bar._own_screen(state), state)


@needs_gtk
class OsdLogic(unittest.TestCase):
    """The pop-up's level is clamped, a message replaces the level, and it
    hides itself when its timer goes."""

    def osd(self):
        module = shell_module("osd")
        osd = module.Osd.__new__(module.Osd)
        osd.icon, osd.level, osd.text, osd.window = (mock.Mock() for _ in range(4))
        osd.timer = None
        return module, osd

    def test_show_clamps_the_level(self):
        module, osd = self.osd()
        with mock.patch.object(module.Osd, "_present") as present:
            osd.show("vol", 0.4)
            osd.show("vol", 1.7)
            osd.show("vol", -0.5)
        values = [call.args[0] for call in osd.level.set_value.call_args_list]
        self.assertEqual(values, [0.4, 1.0, 0.0])
        self.assertEqual(present.call_count, 3)

    def test_a_message_takes_the_levels_place(self):
        module, osd = self.osd()
        with mock.patch.object(module, "set_monitor"), \
                mock.patch.object(module.GLib, "timeout_add", return_value=42):
            osd._present("vol", "Muted", None)
        osd.text.set_label.assert_called_once_with("Muted")
        osd.text.set_visible.assert_called_once_with(True)
        osd.level.set_visible.assert_called_once_with(False)
        osd.window.present.assert_called_once_with()
        self.assertEqual(osd.timer, 42)

        with mock.patch.object(module, "set_monitor"), \
                mock.patch.object(module.GLib, "timeout_add", return_value=43), \
                mock.patch.object(module.GLib, "source_remove") as remove:
            osd._present("vol", "", None)
        remove.assert_called_once_with(42)
        osd.level.set_visible.assert_called_with(True)

    def test_hiding_clears_the_timer(self):
        _module, osd = self.osd()
        osd.timer = 42
        self.assertFalse(osd._hide())
        self.assertIsNone(osd.timer)
        osd.window.set_visible.assert_called_once_with(False)


@needs_gtk
class QuickSettingsActions(unittest.TestCase):
    """The panel's toggles do the one thing each, and nothing when the
    thing they would toggle is not there."""

    def panel(self):
        module = shell_module("quicksettings")
        panel = module.QuickSettings.__new__(module.QuickSettings)
        panel.shell = types.SimpleNamespace(
            network=types.SimpleNamespace(has_wifi=True, wifi_enabled=True,
                                          set_enabled=mock.Mock(), set_list_wanted=mock.Mock(),
                                          rescan=mock.Mock()),
            bluetooth=types.SimpleNamespace(available=True, powered=False,
                                            set_powered=mock.Mock(), discovering=False,
                                            set_discovering=mock.Mock()),
            notifications=types.SimpleNamespace(dnd=False, set_dnd=mock.Mock()),
            theme=types.SimpleNamespace(dark=True),
            state={}, screenshot=mock.Mock(), open_settings=mock.Mock())
        panel.hide = mock.Mock()
        panel.update_theme = mock.Mock()
        panel.update_bluetooth = mock.Mock()
        return module, panel

    def test_wifi_toggle_needs_wifi(self):
        _module, panel = self.panel()
        panel.toggle_wifi()
        panel.shell.network.set_enabled.assert_called_once_with(False)
        panel.shell.network.has_wifi = False
        panel.shell.network.set_enabled.reset_mock()
        panel.toggle_wifi()
        panel.shell.network.set_enabled.assert_not_called()

    def test_bluetooth_toggle_needs_bluetooth(self):
        _module, panel = self.panel()
        panel.toggle_bluetooth()
        panel.shell.bluetooth.set_powered.assert_called_once_with(True)
        panel.shell.bluetooth.available = False
        panel.shell.bluetooth.set_powered.reset_mock()
        panel.toggle_bluetooth()
        panel.shell.bluetooth.set_powered.assert_not_called()

    def test_dark_and_night_go_through_the_config_and_the_socket(self):
        module, panel = self.panel()
        with mock.patch.object(module, "write_config_value") as write, \
                mock.patch.object(module.ipc, "send_async") as send:
            panel.toggle_dark()
            write.assert_called_once_with("theme", "light")
            send.assert_called_once_with("reload")
            panel.shell.theme.dark = False
            panel.toggle_dark()
            write.assert_called_with("theme", "dark")
            panel.toggle_night()
            send.assert_called_with("night-light", "toggle")

    def test_keep_awake_toggles_at_the_desktop(self):
        module, panel = self.panel()
        with mock.patch.object(module.ipc, "send_async") as send:
            panel.toggle_awake()
            send.assert_called_once_with("keep-awake", "toggle")

    def test_keep_awake_tile_shows_the_desktops_word(self):
        _module, panel = self.panel()
        panel.__dict__.pop("update_theme")
        panel.dark_tile = mock.Mock()
        panel.night_tile = mock.Mock()
        panel.dnd_tile = mock.Mock()
        panel.awake_tile = mock.Mock()
        panel.shell.state = {"keep_awake": True}
        panel.update_theme()
        panel.awake_tile.set.assert_called_once_with(True, "On")
        panel.shell.state = {}
        panel.update_theme()
        panel.awake_tile.set.assert_called_with(False, "Off")

    def test_lock_sleep_and_screenshots_hide_first(self):
        module, panel = self.panel()
        with mock.patch.object(module.ipc, "send_async") as send, \
                mock.patch.object(module.services, "suspend") as suspend:
            panel.lock()
            send.assert_called_once_with("lock")
            panel.sleep()
            suspend.assert_called_once_with()
        panel.take_screenshot()
        panel.shell.screenshot.assert_called_once_with()
        panel.open_settings()
        panel.shell.open_settings.assert_called_once_with()
        self.assertEqual(panel.hide.call_count, 4)

    def test_opening_wifi_page_asks_for_a_scan(self):
        _module, panel = self.panel()
        panel.stack = mock.Mock()
        panel.open_page("wifi")
        panel.stack.set_visible_child_name.assert_called_once_with("wifi")
        panel.shell.network.set_list_wanted.assert_called_once_with(True)
        panel.shell.network.rescan.assert_called_once_with()
        panel.open_page("main")
        panel.shell.network.set_list_wanted.assert_called_with(False)


@needs_gtk
class NotificationHints(unittest.TestCase):
    """A malformed image hint is no icon, not an exception out of Notify."""

    def test_bad_hints_give_no_picture(self):
        module = shell_module("notifications")
        self.assertIsNone(module.pixbuf_from_hint(None))
        self.assertIsNone(module.pixbuf_from_hint((1, 2, 3)))
        self.assertIsNone(module.pixbuf_from_hint("not a hint"))


class ClipboardHistory(unittest.TestCase):
    """The copies list behind the launcher's Recent copies: newest
    first, no duplicates, nothing huge or binary, and the file itself
    private, since a clipboard history holds whatever was copied."""

    def setUp(self):
        self.clipboard = shell_module("clipboard")
        self.folder = tempfile.TemporaryDirectory(prefix="tessera-clip-test-")
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "clipboard.json")

    def test_newest_first_and_no_duplicates(self):
        cb = self.clipboard
        self.assertEqual(cb.load_history(self.path), [])
        self.assertTrue(cb.record("one", self.path))
        self.assertTrue(cb.record("two", self.path))
        self.assertEqual(cb.load_history(self.path), ["two", "one"])
        # Copying an older entry again lifts it back to the front.
        self.assertTrue(cb.record("one", self.path))
        self.assertEqual(cb.load_history(self.path), ["one", "two"])
        self.assertTrue(cb.record("one", self.path))
        self.assertEqual(cb.load_history(self.path), ["one", "two"])

    def test_what_is_turned_away(self):
        cb = self.clipboard
        for refused in ("", "   ", "a\x00b", "x" * (cb.MAX_CHARS + 1)):
            self.assertFalse(cb.record(refused, self.path), repr(refused[:20]))
        self.assertTrue(cb.record("x" * cb.MAX_CHARS, self.path))
        self.assertFalse(cb.record_bytes(b"\xff\xfe binary", self.path))
        self.assertEqual(cb.load_history(self.path), ["x" * cb.MAX_CHARS])

    def test_the_list_is_capped_and_the_file_is_private(self):
        cb = self.clipboard
        for i in range(cb.MAX_ENTRIES + 10):
            cb.record(f"copy {i}", self.path)
        kept = cb.load_history(self.path)
        self.assertEqual(len(kept), cb.MAX_ENTRIES)
        self.assertEqual(kept[0], f"copy {cb.MAX_ENTRIES + 9}")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_a_broken_file_is_an_empty_history(self):
        cb = self.clipboard
        pathlib.Path(self.path).write_text("{not json", encoding="utf-8")
        self.assertEqual(cb.load_history(self.path), [])
        pathlib.Path(self.path).write_text('{"not": "a list"}', encoding="utf-8")
        self.assertEqual(cb.load_history(self.path), [])

    def test_snippets_and_search(self):
        cb = self.clipboard
        self.assertEqual(cb.snippet("one\ntwo  three"), "one two three")
        long = cb.snippet("word " * 40)
        self.assertTrue(long.endswith("…"))
        self.assertLessEqual(len(long), 90)
        entries = ["a big red fox", "small blue hen", "RED barn"]
        self.assertEqual(cb.visible_entries(entries, ""), entries)
        self.assertEqual(cb.visible_entries(entries, "red"),
                         ["a big red fox", "RED barn"])
        self.assertEqual(cb.visible_entries(entries, "fox red"), ["a big red fox"])
        self.assertEqual(cb.visible_entries(entries, "green"), [])
        many = [f"c{i}" for i in range(9)]
        self.assertEqual(len(cb.visible_entries(many, "")), 5)

    def test_the_watch_command_records_stdin(self):
        env = dict(os.environ, XDG_DATA_HOME=self.folder.name,
                   PYTHONPATH=str(ROOT / "shell"))
        kept = os.path.join(self.folder.name, "tessera", "clipboard.json")
        done = subprocess.run([sys.executable, "-m", "tessera_shell.clipboard"],
                              input=b"copied text\nsecond line",
                              capture_output=True, env=env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.clipboard.load_history(kept),
                         ["copied text\nsecond line"])
        done = subprocess.run([sys.executable, "-m", "tessera_shell.clipboard"],
                              input=b"\xff\xfe", capture_output=True,
                              env=env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.clipboard.load_history(kept),
                         ["copied text\nsecond line"])

    def test_copying_feeds_wl_copy(self):
        cb = self.clipboard
        with mock.patch.object(cb.shutil, "which", return_value="/usr/bin/wl-copy"), \
                mock.patch.object(cb.subprocess, "Popen") as popen:
            self.assertTrue(cb.copy_to_clipboard("hello"))
            self.assertEqual(popen.call_args[0][0][0], "wl-copy")
            popen.return_value.stdin.write.assert_called_once_with(b"hello")
            popen.return_value.stdin.close.assert_called_once()
        with mock.patch.object(cb.shutil, "which", return_value=None):
            self.assertFalse(cb.copy_to_clipboard("hello"))


class Readme(unittest.TestCase):
    def test_shortcuts_up_to_date(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "update-readme.py"),
                                 "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()
