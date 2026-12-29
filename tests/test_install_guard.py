"""The installer's trust checks, run on folders of our own.

`install.sh` refuses to install anything with root rights out of a folder other
people can write to - which is right, but it is also the kind of rule that can
stop a person updating for no reason they can act on. So the folder is fixed
when it belongs to us - including a stray file inside it that belongs to
someone else, taken back with the sudo the installer already asked for - and
only refused when even that cannot make the folder ours alone. That, and the
notice shown when the folder holds the version that is already installed, are
checked here.

The block is lifted out of `install.sh` and run on its own, so the words that
are tested are the words that ship. It needs only /bin/sh.
"""

import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
INSTALL_SH = ROOT / "install.sh"

START = 'SRC_OWNER="$(stat -c %U "$SRC")"'
END = "# Automatic login"

# The variables the block reads and the three little functions it prints
# through, which install.sh defines above it, and then the mode it left the
# folder and everything in it, so a test can see a change rather than only
# hear about one.
HARNESS_BEFORE = """#!/bin/sh
set -eu
MODE="${MODE:-install}"
ME="$(id -un)"
SRC="$1"
PREFIX="$2"
TESSERA_VERSION="$(cat "$SRC/VERSION")"
SRC_COMMIT="${SRC_COMMIT-$(git -C "$SRC" rev-parse --short=7 HEAD 2>/dev/null || true)}"
say() { printf '\\n\\033[1m==> %s\\033[0m\\n' "$*"; }
warn() { printf '\\033[33m%s\\033[0m\\n' "$*"; }
fail() { printf '\\n\\033[31m%s\\033[0m\\n\\n' "$*"; exit 1; }
"""
HARNESS_AFTER = """
printf 'left with mode %s\\n' "$(stat -c %a "$SRC")"
find "$SRC" -mindepth 1 -exec stat -c 'inside %a %n' {} +
"""


def trust_checks():
    """The part of install.sh that decides whether the folder can be trusted."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    start = text.index(START)
    end = text.index(END, start)
    block = text[start:end]
    assert "chmod -R go-w" in block, "the trust checks no longer fix what they find"
    assert "-exec sudo chown" in block, "stray files are no longer taken back"
    assert "INSTALLED_VERSION" in block, "the trust checks lost the version notice"
    return block


class Trust(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.TemporaryDirectory(prefix="tessera-install-test-")
        self.addCleanup(self.base.cleanup)
        self.folder = pathlib.Path(self.base.name, "tessera")
        self.folder.mkdir()
        self.prefix = pathlib.Path(self.base.name, "prefix")
        (self.prefix / "share" / "tessera").mkdir(parents=True)
        self.script = pathlib.Path(self.base.name, "guard.sh")
        self.script.write_text(HARNESS_BEFORE + trust_checks() + HARNESS_AFTER, encoding="utf-8")
        self.script.chmod(0o755)

    def install(self, mode=0o755, version="1.7.1", installed=None, update=False,
                installed_commit=None, folder_commit=None, path_prefix=None,
                extra_env=None):
        """Runs the checks against a folder with the given permissions, and
        returns its exit status and everything it printed."""
        self.folder.chmod(mode)
        (self.folder / "VERSION").write_text(version + "\n", encoding="utf-8")
        recorded = self.prefix / "share" / "tessera" / "VERSION"
        if installed is None:
            recorded.unlink(missing_ok=True)
        else:
            recorded.write_text(installed + "\n", encoding="utf-8")
        note = self.prefix / "share" / "tessera" / "provenance"
        if installed_commit is None:
            note.unlink(missing_ok=True)
        else:
            note.write_text(f"commit={installed_commit}\n", encoding="utf-8")
        path = "/usr/bin:/bin:/usr/local/bin"
        if path_prefix is not None:
            path = f"{path_prefix}:{path}"
        env = {"MODE": "update" if update else "install", "PATH": path}
        if extra_env:
            env.update(extra_env)
        if folder_commit is not None:
            # What install.sh works out from git, said here instead: the folder
            # under test is not a checkout.
            env["SRC_COMMIT"] = folder_commit
        done = subprocess.run(
            ["/bin/sh", str(self.script), str(self.folder), str(self.prefix)],
            capture_output=True, text=True, env=env)
        return done.returncode, done.stdout + done.stderr

    def test_a_folder_the_group_can_write_is_closed_off(self):
        """Group or other write means another account could decide what gets
        installed as root. It is ours to take off, so it is taken off and the
        install carries on rather than stopping to ask about it."""
        code, out = self.install(mode=0o775)
        self.assertEqual(code, 0, out)
        self.assertIn("yours alone now", out, out)
        self.assertIn("left with mode 755", out, out)

    def test_a_world_writable_folder_is_closed_off_too(self):
        code, out = self.install(mode=0o777)
        self.assertEqual(code, 0, out)
        self.assertIn("yours alone now", out, out)
        self.assertIn("left with mode 755", out, out)

    def test_a_private_folder_is_not_touched_or_mentioned(self):
        """No lecture and no change when nothing is wrong: warnings people have
        learned to ignore are worth less than silence."""
        code, out = self.install(mode=0o755)
        self.assertEqual(code, 0, out)
        self.assertIn("left with mode 755", out, out)
        self.assertNotIn("yours alone", out, out)

    def test_one_open_file_inside_the_folder_is_closed_off(self):
        """The installer copies files out of the tree and installs them with
        root rights, so a single file another account can write is the same
        hole as a folder that is open - and the folder itself can look
        perfectly private while one file in it is not."""
        inside = self.folder / "data"
        inside.mkdir()
        script = inside / "tessera-session"
        script.write_text("#!/bin/sh\n", encoding="utf-8")
        script.chmod(0o666)
        code, out = self.install(mode=0o755)
        self.assertEqual(code, 0, out)
        self.assertIn("yours alone now", out, out)
        self.assertEqual(script.stat().st_mode & 0o777, 0o644, out)
        self.assertEqual(inside.stat().st_mode & 0o777, 0o755, out)

    def test_a_group_writable_file_inside_counts_too(self):
        inside = self.folder / "shell"
        inside.mkdir()
        module = inside / "main.py"
        module.write_text("", encoding="utf-8")
        module.chmod(0o664)
        code, out = self.install(mode=0o755)
        self.assertEqual(code, 0, out)
        self.assertIn("yours alone now", out, out)
        self.assertEqual(module.stat().st_mode & 0o777, 0o644, out)

    def test_a_symbolic_link_is_not_a_hole_of_its_own(self):
        """A link always reports itself as world-writable; what matters is what
        it points at, so a link in a private tree is left alone and says
        nothing."""
        inside = self.folder / "data"
        inside.mkdir()
        (inside / "link").symlink_to("/etc/hostname")
        code, out = self.install(mode=0o755)
        self.assertEqual(code, 0, out)
        self.assertNotIn("yours alone", out, out)
        self.assertTrue((inside / "link").is_symlink(), out)

    def fake_tools(self):
        """Stand-ins for sudo and chmod, put first on the PATH.

        A test cannot hand a file to another account, so what is checked is
        the asking: the plain repair is made to fail (`FAKE_CHMOD_FAIL`), and
        the stand-in sudo does the real work with the real commands while
        writing down what it was asked for. With `FAKE_SUDO_FAIL` it refuses,
        the way sudo does when the password will not do.
        """
        bin_dir = pathlib.Path(self.base.name, "bin")
        bin_dir.mkdir(exist_ok=True)
        sudo = bin_dir / "sudo"
        sudo.write_text(
            "#!/bin/sh\n"
            "printf 'sudo %s\\n' \"$*\" >>\"$SUDO_LOG\"\n"
            "if [ \"${FAKE_SUDO_FAIL:-}\" = \"1\" ]; then exit 1; fi\n"
            "command_name=\"$1\"; shift\n"
            "exec \"/usr/bin/$command_name\" \"$@\"\n", encoding="utf-8")
        chmod = bin_dir / "chmod"
        chmod.write_text(
            "#!/bin/sh\n"
            "if [ \"${FAKE_CHMOD_FAIL:-}\" = \"1\" ] && [ \"$1\" = \"-R\" ]; then exit 1; fi\n"
            "exec /usr/bin/chmod \"$@\"\n", encoding="utf-8")
        sudo.chmod(0o755)
        chmod.chmod(0o755)
        return bin_dir

    def stray_file(self):
        inside = self.folder / "compositor" / "build" / "meson-logs"
        inside.mkdir(parents=True)
        log = inside / "install-log.txt"
        log.write_text("a build log\n", encoding="utf-8")
        log.chmod(0o666)
        return log

    def test_a_stray_file_is_taken_back_with_sudo(self):
        """One file inside our own folder can belong to someone else - a
        build log written with root rights is the usual case - and then the
        plain repair cannot touch it, so the update used to stop and ask a
        person to run the fix by hand. The files that failed the check are
        taken back with the sudo already asked for, named one by one, and
        the install carries on."""
        log = self.stray_file()
        calls_log = pathlib.Path(self.base.name, "sudo.log")
        env = {"SUDO_LOG": str(calls_log), "FAKE_CHMOD_FAIL": "1"}
        code, out = self.install(path_prefix=str(self.fake_tools()), extra_env=env)
        self.assertEqual(code, 0, out)
        self.assertIn("belonged to someone else; they are yours now", out, out)
        self.assertIn("yours alone now", out, out)
        self.assertEqual(log.stat().st_mode & 0o777, 0o644, out)
        calls = calls_log.read_text(encoding="utf-8")
        self.assertIn("sudo chown ", calls, calls)
        self.assertIn(str(log), calls, calls)
        self.assertLess(calls.index("sudo chown"), calls.index("sudo chmod go-w"), calls)

    def test_a_stray_file_that_cannot_be_taken_back_still_stops_the_install(self):
        """When even sudo cannot make the folder ours alone, the refusal is
        the old one, with the files named and the remedy spelled out:
        carrying on would install with root rights out of a folder another
        account can change."""
        log = self.stray_file()
        calls_log = pathlib.Path(self.base.name, "sudo.log")
        env = {"SUDO_LOG": str(calls_log), "FAKE_CHMOD_FAIL": "1",
               "FAKE_SUDO_FAIL": "1"}
        code, out = self.install(path_prefix=str(self.fake_tools()), extra_env=env)
        self.assertNotEqual(code, 0, out)
        self.assertIn("Other people can change these files", out, out)
        self.assertIn(str(log), out, out)
        self.assertIn("sudo chown -R", out, out)
        self.assertEqual(log.stat().st_mode & 0o777, 0o666, out)

    def test_a_folder_belonging_to_someone_else_is_still_refused(self):
        """Taking stray files back stops at the folder itself: the tree
        under a folder that is not ours is not ours to claim, so that case
        is still the hard stop it always was. The owner is said by a
        stand-in stat, the way the stray file's owner was said by a
        stand-in sudo above."""
        bin_dir = pathlib.Path(self.base.name, "ownerbin")
        bin_dir.mkdir()
        stat = bin_dir / "stat"
        stat.write_text(
            "#!/bin/sh\n"
            "case \" $* \" in *\" %U \"*) printf 'someoneelse\\n';; "
            "*) exec /usr/bin/stat \"$@\";; esac\n", encoding="utf-8")
        stat.chmod(0o755)
        code, out = self.install(path_prefix=str(bin_dir))
        self.assertNotEqual(code, 0, out)
        self.assertIn("belongs to someoneelse, not to", out, out)
        self.assertIn("sudo chown -R", out, out)

    def test_the_notice_when_nothing_new_arrived(self):
        """The one way an update can look like it worked and change nothing."""
        code, out = self.install(installed="1.7.1", update=True)
        self.assertEqual(code, 0, out)
        self.assertIn("nothing here will change", out, out)
        self.assertIn("git status -sb", out, out)

    def test_the_same_build_under_a_different_number(self):
        """Two installs of one commit differ only in what the number says, and a
        folder can carry the same number while holding new work. The commit is
        what decides, which is the whole reason it is recorded."""
        code, out = self.install(installed="1.7.0", installed_commit="abc1234",
                                 folder_commit="abc1234", update=True)
        self.assertEqual(code, 0, out)
        self.assertIn("nothing here will change", out, out)
        self.assertIn("abc1234", out, out)

        code, out = self.install(installed="1.7.1", installed_commit="abc1234",
                                 folder_commit="def5678", update=True)
        self.assertEqual(code, 0, out)
        self.assertNotIn("nothing here will change", out, out)

    def test_no_notice_when_there_is_something_new(self):
        """A newer version in the folder, a first install, and an install with
        nothing recorded yet all mean: get on with it."""
        for installed, update in (("1.7.0", True), ("1.7.1", False), (None, True)):
            with self.subTest(installed=installed, update=update):
                code, out = self.install(installed=installed, update=update)
                self.assertEqual(code, 0, out)
                self.assertNotIn("nothing here will change", out, out)


# ---------------------------------------------------------------- ccache
#
# A rebuild that starts from nothing is the wait between clicking Update and
# getting the new version, and on a small laptop it is a long one. ccache is
# what makes the second rebuild cheap, and it is used by Meson without being
# asked - so the only things worth testing are whether the installer knows when
# it is there, whether it says so truthfully, and whether a build folder made
# before ccache was installed gets told to look again.

DETECT_START = "CCACHE=no\n"
DETECT_END = "fresh_build() {"
BUILD_END = 'sudo install -Dm 755'


def block(start, end):
    """The shipped text between two markers, so the test runs what ships."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


class CcacheIsSeen(unittest.TestCase):
    """What the installer says about the cache, in each of the three cases."""

    def setUp(self):
        self.base = tempfile.TemporaryDirectory(prefix="tessera-ccache-test-")
        self.dir = pathlib.Path(self.base.name)
        self.folder = self.dir / "tessera"
        self.folder.mkdir()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.harness = self.dir / "harness.sh"
        self.harness.write_text(
            "#!/bin/sh\nset -eu\nMODE=install\nSRC=\"$1\"\nPREFIX=/usr/local\n"
            + block(DETECT_START, DETECT_END)
            + "printf 'CCACHE=%s\\n' \"$CCACHE\"\n",
            encoding="utf-8")

    def tearDown(self):
        self.base.cleanup()

    def fake_ccache(self):
        """A stand-in that is only ever asked whether it is on the PATH."""
        path = self.bin / "ccache"
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path.chmod(0o755)

    def run_it(self, path, **env):
        done = subprocess.run(["/bin/sh", str(self.harness), str(self.folder)],
                              capture_output=True, text=True,
                              env=dict(os.environ, PATH=path, **env))
        return done.returncode, done.stdout + done.stderr

    def test_ccache_on_the_path_is_used_and_said_so(self):
        self.fake_ccache()
        code, out = self.run_it(f"{self.bin}:/usr/bin:/bin")
        self.assertEqual(code, 0, out)
        self.assertIn("CCACHE=yes", out)
        self.assertIn("a rebuild reuses what the last one compiled", out)

    def test_without_ccache_the_installer_says_how_to_get_it(self):
        """A first install on a machine where the package did not arrive: the
        build still works, and the person is told what would make it quicker
        rather than being left with a slow rebuild and no explanation."""
        code, out = self.run_it(str(self.bin))
        self.assertEqual(code, 0, out)
        self.assertIn("CCACHE=no", out)
        self.assertIn("starts from scratch", out)
        self.assertIn("apt", out)
        self.assertIn("ccache", out)

    def test_switched_off_is_not_the_same_as_not_installed(self):
        """CCACHE_DISABLE is ccache's own way of being turned off, and saying
        "not installed" then would send someone installing what they have."""
        self.fake_ccache()
        code, out = self.run_it(f"{self.bin}:/usr/bin:/bin", CCACHE_DISABLE="1")
        self.assertEqual(code, 0, out)
        self.assertIn("CCACHE=no", out)
        self.assertIn("CCACHE_DISABLE", out)
        self.assertNotIn("not installed", out)

    def test_the_build_tools_install_it_so_nobody_has_to_know(self):
        """The package the installer puts on the machine is where ccache should
        come from: expecting people to know about it is how a speed-up goes
        unnoticed for months."""
        control = ROOT / "data" / "packages" / "tessera-build-deps.control"
        depends = control.read_text(encoding="utf-8").split("Description:")[0]
        self.assertIn("ccache", depends)


class BuildFolder(unittest.TestCase):
    """The build step, run against stand-in meson and ninja that record what
    they were asked to do. No compiler, no wlroots, no build."""

    def setUp(self):
        self.base = tempfile.TemporaryDirectory(prefix="tessera-build-test-")
        self.dir = pathlib.Path(self.base.name)
        self.folder = self.dir / "tessera"
        (self.folder / "compositor").mkdir(parents=True)
        self.build = self.folder / "compositor" / "build"
        self.log = self.dir / "calls.log"
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        for name in ("meson", "ninja"):
            stub = self.bin / name
            stub.write_text(
                f'#!/bin/sh\nprintf "{name} %s\\n" "$*" >>"$CALLS"\nexit 0\n',
                encoding="utf-8")
            stub.chmod(0o755)
        self.harness = self.dir / "harness.sh"
        self.harness.write_text(
            "#!/bin/sh\nset -eu\nMODE=\"${MODE:-update}\"\nSRC=\"$1\"\n"
            "PREFIX=/usr/local\nBUILDDIR=\"$SRC/compositor/build\"\n"
            "CCACHE=\"${CCACHE:-no}\"\n"
            + block(DETECT_END, BUILD_END),
            encoding="utf-8")

    def tearDown(self):
        self.base.cleanup()

    def existing_build(self, ninja_text):
        self.build.mkdir(parents=True, exist_ok=True)
        (self.build / "build.ninja").write_text(ninja_text, encoding="utf-8")

    def run_it(self, ccache="no", mode="update"):
        self.log.write_text("", encoding="utf-8")
        done = subprocess.run(["/bin/sh", str(self.harness), str(self.folder)],
                              capture_output=True, text=True,
                              env=dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin",
                                       CALLS=str(self.log), CCACHE=ccache, MODE=mode))
        return done.returncode, self.log.read_text(encoding="utf-8"), done.stdout

    def test_a_folder_made_before_ccache_is_told_to_look_again(self):
        """Meson decides once, when the folder is made. Without this, someone
        who has been using Tessera for months would install ccache and see no
        difference at all. The build type is asked for in the same breath,
        because a folder made by an older installer is still "release"."""
        self.existing_build("rule cc\n  command = cc -o $out -c $in\n")
        code, calls, out = self.run_it(ccache="yes")
        self.assertEqual(code, 0, out)
        lines = calls.strip().splitlines()
        self.assertTrue(lines[0].startswith("meson setup --reconfigure "), calls)
        self.assertIn(str(self.build), lines[0], calls)
        self.assertTrue(lines[1].startswith("meson setup --reconfigure "), calls)
        self.assertIn("--buildtype=debugoptimized", lines[1], calls)
        self.assertTrue(lines[2].startswith("ninja -C "), calls)

    def test_a_folder_that_already_uses_ccache_is_not_reconfigured_for_it(self):
        """Looking for ccache again is only for folders made before it was
        installed. The build type is still asked for on every update, so a
        folder made by an older installer moves off "release" at once
        rather than keeping a build type no test has ever run."""
        self.existing_build("rule cc\n  command = /usr/bin/ccache cc -o $out -c $in\n")
        code, calls, out = self.run_it(ccache="yes")
        self.assertEqual(code, 0, out)
        lines = calls.strip().splitlines()
        self.assertEqual(len([line for line in lines if line.startswith("meson ")]), 1, calls)
        self.assertIn("--buildtype=debugoptimized", lines[0], calls)
        self.assertTrue(lines[1].startswith("ninja -C "), calls)

    def test_without_ccache_only_the_buildtype_is_asked_for(self):
        self.existing_build("rule cc\n  command = cc -o $out -c $in\n")
        code, calls, out = self.run_it(ccache="no")
        self.assertEqual(code, 0, out)
        lines = calls.strip().splitlines()
        self.assertEqual(len([line for line in lines if line.startswith("meson ")]), 1, calls)
        self.assertIn("--buildtype=debugoptimized", lines[0], calls)
        self.assertTrue(lines[1].startswith("ninja -C "), calls)

    def test_a_first_install_creates_the_folder_with_the_prefix(self):
        """The install path is unchanged by any of this: no folder yet means
        configure it for /usr/local, then build."""
        code, calls, out = self.run_it(ccache="yes", mode="install")
        self.assertEqual(code, 0, out)
        lines = calls.strip().splitlines()
        self.assertTrue(lines[0].startswith("meson setup "), calls)
        self.assertIn("--prefix=/usr/local", lines[0])
        # The build type CI runs, not release: what ships is what was tested.
        self.assertIn("--buildtype=debugoptimized", lines[0])
        self.assertTrue(lines[1].startswith("ninja -C "), calls)


class PackageStep(unittest.TestCase):
    """The step that installs the two Tessera packages, run with `sudo` and `apt-get`
    replaced by something that only says what it was asked to do.

    install.sh runs under `set -eu`, so a variable that is used and never set
    ends the whole install at this step, before anything is installed.
    """

    END = '\nunmask_greetd\nrm -rf "$PKGDIR"'

    def package_step(self):
        text = INSTALL_SH.read_text(encoding="utf-8")
        start = text.index("sudo systemctl mask --runtime greetd.service")
        return text[start:text.index(self.END, start)]

    def run_it(self, mode):
        script = (
            "set -eu\n"
            f'MODE="{mode}"\n'
            'PACKAGES="/tmp/a.deb /tmp/b.deb"\n'
            'sudo() { printf "%s\\n" "$*"; }\n'
            + self.package_step())
        done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin"})
        return done.returncode, done.stdout + done.stderr

    def test_installing_and_updating_add_no_recommended_packages(self):
        for mode in ("install", "update"):
            code, out = self.run_it(mode)
            self.assertEqual(code, 0, out)
            self.assertIn("apt-get -o Acquire::Retries=3 install -y --no-install-recommends "
                          "/tmp/a.deb /tmp/b.deb", out)

    def test_the_desktop_brings_what_a_computer_needs_and_one_app(self):
        control = (INSTALL_SH.parent / "data/packages/tessera-desktop.control").read_text(
            encoding="utf-8")
        self.assertNotIn("Recommends:", control)
        depends = control.split("Depends:")[1].split("Description:")[0]
        names = {name.strip() for name in depends.split(",")}
        for wanted in ("network-manager", "wpasupplicant", "wireless-regdb", "bluez",
                       "pipewire-audio", "upower", "lxpolkit", "foot"):
            self.assertIn(wanted, names)
        for app in ("thunar", "firefox-esr", "gnome-text-editor", "loupe", "celluloid"):
            self.assertNotIn(app, names)


if __name__ == "__main__":
    unittest.main()
