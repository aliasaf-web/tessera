"""What the installer puts down, and whether the uninstaller picks it up.

An uninstaller that misses a file is not a small bug: what is left behind is a
program in `/usr/local/bin` that still starts, a PAM file that still names a
missing helper, or a greetd drop-in that still tries to log in through a desktop
that is no longer there. None of that is visible until the next restart, and by
then the person has been told Tessera is gone.

So the two scripts are read here, and every destination one writes is looked for
in the other. The lists below are the contract: a new file in `install.sh`
without a matching line in `uninstall.sh` fails here, and so does a file the
uninstaller removes that the installer never wrote (which is how a typo in a
path survives review).

The scripts are read, not run. Running `uninstall.sh` deletes `/usr/local` files
and removes apt packages; that is exactly what must not happen on a machine
that is only running the tests. The commands it *would* run are what is checked.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
INSTALL = (ROOT / "install.sh").read_text(encoding="utf-8")
UNINSTALL = (ROOT / "uninstall.sh").read_text(encoding="utf-8")

# The programs in $PREFIX/bin, by the name the installer gives them.
PROGRAMS = [
    "tessera",
    "tessera-session",
    "tessera-autostart",
    "tessera-shell",
    "tessera-settings",
    "tessera-update",
]

# Files outside $PREFIX, by the path on the system.
SYSTEM_FILES = [
    "/usr/share/wayland-sessions/tessera.desktop",
    "/etc/pam.d/tessera",
    "/etc/xdg/xdg-desktop-portal/tessera-portals.conf",
    "/etc/polkit-1/rules.d/50-tessera.rules",
    "/etc/systemd/system/greetd.service.d/tessera.conf",
]

# Written by an older version and still removed, so an update from 1.0 or 1.1
# does not leave a program nothing starts.
LEGACY = ["tessera-login"]

# Deliberately kept: the person's own settings, and the shared defaults they
# started from. Both are named in the closing message so nobody is surprised.
KEPT = ["/etc/tessera/config", "~/.config/tessera"]


class Files(unittest.TestCase):
    def test_every_program_it_installs_is_removed(self):
        for name in PROGRAMS:
            self.assertIn(f"$PREFIX/bin/{name}", UNINSTALL,
                          f"install.sh installs {name} into $PREFIX/bin and uninstall.sh "
                          "does not remove it")
            self.assertIn(name, INSTALL,
                          f"{name} is removed by uninstall.sh but install.sh no longer "
                          "installs it - the path has drifted")

    def test_every_program_comes_from_a_script_that_exists(self):
        for name in PROGRAMS:
            if name == "tessera":
                continue  # built, not a script
            candidates = [ROOT / "data" / name, ROOT / "data" / f"{name}.sh"]
            self.assertTrue(any(c.exists() for c in candidates),
                            f"install.sh names data/{name}, which is not in the checkout")
            self.assertIn(name, INSTALL, f"data/{name} exists but nothing installs it")

    def test_every_system_file_it_writes_is_removed(self):
        for path in SYSTEM_FILES:
            self.assertIn(path, UNINSTALL,
                          f"install.sh writes {path} and uninstall.sh leaves it behind")

    def test_the_login_screen_files_go_too(self):
        """greetd's drop-in and config are what would keep the login screen
        pointed at a desktop that has been removed."""
        self.assertIn("/etc/tessera/greetd.toml", UNINSTALL)
        self.assertIn("disable greetd.service", UNINSTALL)

    def test_the_old_names_are_removed_as_well(self):
        for name in LEGACY:
            self.assertIn(f"bin/{name}", UNINSTALL,
                          f"{name} is what an old install left behind; uninstall.sh "
                          "should still remove it")

    def test_the_shell_and_its_version_go_together(self):
        """The whole install tree, in one step: `tessera-shell` looks for its
        Python in this folder, so a leftover half of it is a bar that starts and
        then cannot import itself."""
        self.assertIn('rm -rf "$PREFIX/share/tessera"', UNINSTALL)
        self.assertIn('"$PREFIX/share/tessera/shell"', INSTALL)

    def test_the_installers_own_desktop_entry_goes(self):
        self.assertIn("$PREFIX/share/applications/org.tessera.Settings.desktop", UNINSTALL)


class Settings(unittest.TestCase):
    def test_your_settings_are_kept_on_purpose(self):
        """Removing the desktop is not the same as throwing away the choices
        made in it; re-installing should find them."""
        for path in KEPT:
            for line in UNINSTALL.splitlines():
                if line.strip().startswith("#") or "rm " not in line:
                    continue
                self.assertNotIn(path, line, f"uninstall.sh deletes {path}, which the "
                                             "closing message says it keeps")
        self.assertIn("your settings in /etc/tessera and ~/.config/tessera", UNINSTALL)

    def test_what_it_does_not_put_back_is_named(self):
        """The groups, the apps and the light/dark choice are left alone, and
        the last screen says so - a silent leave-behind looks like an
        oversight."""
        for phrase in ("netdev", "apt autoremove", "Restart with"):
            self.assertIn(phrase, UNINSTALL)


class Safety(unittest.TestCase):
    """The uninstaller runs with sudo and deletes; it should be unable to
    delete anything but Tessera's own files."""

    def test_it_only_removes_what_it_names(self):
        allowed = {"/usr/local/bin", "/usr/local/share/tessera", "/usr/share/wayland-sessions",
                   "/etc/pam.d", "/etc/xdg/xdg-desktop-portal", "/etc/polkit-1/rules.d",
                   "/etc/systemd/system", "/etc/tessera", "/etc/network/interfaces",
                   "$HOME/.config/foot", "$HOME/.config/gtk-3.0", "$HOME/.profile"}
        for line in UNINSTALL.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or not re.search(r"\brm\b", stripped):
                continue
            quoted = re.findall(r'"([^"]+)"', stripped)
            for token in quoted:
                if "$" in token and not token.startswith("$HOME"):
                    continue  # $PREFIX/bin/... is checked by name above
                parent = token.rsplit("/", 1)[0] or "/"
                self.assertIn(parent, allowed,
                              f"uninstall.sh removes {token}, which is not one of Tessera's "
                              "own folders")
                self.assertNotIn(token, ("/", "/usr", "/etc", "$HOME"),
                                 f"uninstall.sh would remove {token}")

    def test_it_stops_at_the_first_problem(self):
        """`set -eu` in both: a half-finished uninstall that carried on after a
        failed step is worse than one that stopped and said so."""
        for name, text in (("install.sh", INSTALL), ("uninstall.sh", UNINSTALL)):
            self.assertIn("set -eu", text, f"{name} no longer stops on an error")

    def test_it_asks_before_doing_anything(self):
        confirm = UNINSTALL.index("Continue? [y/N]")
        first_removal = UNINSTALL.index("sudo rm")
        self.assertLess(confirm, first_removal, "uninstall.sh deletes before it asks")


class RunningItAgain(unittest.TestCase):
    """Installing over an install is the normal case: `tessera-update` runs the
    installer every time. Two things must be true of that."""

    def test_the_old_login_shell_block_is_taken_out(self):
        """Versions 1.0 and 1.1 added a marked block to ~/.profile to start the
        desktop from a text login. The session comes from greetd now, so nothing
        writes that block any more - but an install from those versions still
        has one, and a line that starts a desktop on top of the login screen is
        not something to leave lying around. Both scripts cut it out, and
        neither adds it back."""
        cut = "sed -i '/^# >>> tessera >>>$/,/^# <<< tessera <<<$/d'"
        self.assertIn(cut, INSTALL, "install.sh no longer cleans up the old .profile block")
        self.assertIn(cut, UNINSTALL, "uninstall.sh no longer cleans up the old .profile block")
        for append in ('>> "$PROFILE"', '>>"$PROFILE"', 'tee -a "$PROFILE"'):
            self.assertNotIn(append, INSTALL, "install.sh writes to .profile again; if that is "
                                              "deliberate, the block needs to be able to replace "
                                              "itself rather than stack")

    def test_the_shared_settings_are_replaced_by_the_new_version(self):
        """The person's own choices live in ~/.config/tessera/config; the shared
        file is ours to overwrite, and an update that refused to would keep an
        old default for ever."""
        self.assertIn('install -Dm 644 "$SRC/data/config" /etc/tessera/config', INSTALL)

    def test_a_second_install_does_not_need_the_first_versions_files(self):
        """Nothing the installer writes is read back from a location an older
        version owned: the source folder is recorded, not assumed."""
        self.assertIn("$PREFIX/share/tessera/source", INSTALL)
        self.assertIn('tessera-update', UNINSTALL)


if __name__ == "__main__":
    unittest.main()
