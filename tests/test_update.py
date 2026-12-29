"""`tessera-update`, run against folders of our own.

The updater is the one part of Tessera that fetches code and then runs the
installer, which copies files into place with root rights. Two things are
therefore worth checking with the real script rather than by reading words: that
it only ever fast-forwards the branch that is already checked out, and that when
it refuses, it refuses *before* the installer runs.

So each test makes a real git repository with a real remote (a folder), runs the
shipped `data/tessera-update` with `@PREFIX@` pointed at a folder of its own,
and looks at what it did. The `install.sh` in that repository is a script that
leaves a note, so "did anything get installed" is a file that exists or does not.
Nothing here touches the network, and nothing runs the real installer.
"""

import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UPDATE = ROOT / "data" / "tessera-update"

# What the fake install.sh leaves behind, so a test can tell "the updater
# carried on" from "the updater stopped".
INSTALL_SH = """#!/bin/sh
# Not the real installer: it says it ran, and nothing else.
echo "the installer ran with: $*" >"$(dirname "$0")/installed.txt"
"""

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Tessera tests",
    "GIT_AUTHOR_EMAIL": "tests@example.invalid",
    "GIT_COMMITTER_NAME": "Tessera tests",
    "GIT_COMMITTER_EMAIL": "tests@example.invalid",
    # Keep a developer's own git configuration from changing what is tested.
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder)] + list(args),
                          capture_output=True, text=True,
                          env=dict(os.environ, **GIT_ENV))
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed in {folder}:\n"
                             f"{done.stdout}{done.stderr}")
    return done.stdout.strip()


class Updating(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory(prefix="tessera-update-test-")
        self.addCleanup(base.cleanup)
        self.base = pathlib.Path(base.name)

        # A remote (a folder git can push to) and a checkout that follows it.
        self.remote = self.base / "remote.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(self.remote)],
                       capture_output=True, text=True, env=dict(os.environ, **GIT_ENV))
        self.repo = self.base / "tessera"
        self.repo.mkdir()
        git(self.repo, "init", "-b", "main")
        (self.repo / "VERSION").write_text("1.7.13\n", encoding="utf-8")
        (self.repo / "install.sh").write_text(INSTALL_SH, encoding="utf-8")
        (self.repo / "install.sh").chmod(0o755)
        git(self.repo, "add", "VERSION", "install.sh")
        git(self.repo, "commit", "-m", "first")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "push", "-u", "origin", "main")

        # The installed prefix only has to answer one question: where the folder
        # is. That is the file the real installer writes.
        self.prefix = self.base / "prefix"
        (self.prefix / "share" / "tessera").mkdir(parents=True)
        (self.prefix / "share" / "tessera" / "source").write_text(str(self.repo) + "\n",
                                                                  encoding="utf-8")

        # The script as shipped, with @PREFIX@ filled in the way the installer
        # fills it in.
        self.script = self.base / "tessera-update"
        text = UPDATE.read_text(encoding="utf-8").replace("@PREFIX@", str(self.prefix))
        self.script.write_text(text, encoding="utf-8")
        self.script.chmod(0o755)

    def run_update(self, home=None):
        """Runs the updater with HOME set to `home` (the temporary folder by
        default), so a test can decide whether the fallback folder exists."""
        done = subprocess.run(["/bin/sh", str(self.script)], capture_output=True, text=True,
                              env=dict(os.environ, HOME=str(home or self.base), **GIT_ENV))
        return done.returncode, done.stdout + done.stderr

    def empty_home(self):
        """A home folder with no $HOME/tessera in it, for the tests where the
        fallback must not quietly find the repository under test."""
        home = self.base / "empty-home"
        home.mkdir(exist_ok=True)
        return home

    def installed(self):
        return (self.repo / "installed.txt").exists()

    def head(self):
        return git(self.repo, "rev-parse", "HEAD")

    def test_a_clean_checkout_follows_its_branch_and_installs(self):
        remote = self.base / "another"
        subprocess.run(["git", "clone", str(self.remote), str(remote)], capture_output=True,
                       text=True, env=dict(os.environ, **GIT_ENV))
        (remote / "VERSION").write_text("1.7.14\n", encoding="utf-8")
        git(remote, "commit", "-am", "newer")
        git(remote, "push", "origin", "main")

        before = self.head()
        code, out = self.run_update()
        self.assertEqual(code, 0, out)
        self.assertIn("Downloading the newest version", out)
        self.assertNotEqual(self.head(), before, "the update did not move the checkout")
        self.assertEqual((self.repo / "VERSION").read_text(encoding="utf-8").strip(), "1.7.14")
        self.assertTrue(self.installed(), f"nothing was installed:\n{out}")
        self.assertIn("--update", (self.repo / "installed.txt").read_text(encoding="utf-8"),
                      "install.sh was run without --update, which would ask questions")

    def test_an_up_to_date_checkout_still_installs(self):
        """Nothing new is not a reason to stop: reinstalling is how a broken
        install gets repaired, and the version and commit are reported by the
        installer itself."""
        code, out = self.run_update()
        self.assertEqual(code, 0, out)
        self.assertTrue(self.installed(), f"nothing was installed:\n{out}")

    def test_local_changes_stop_it_before_anything_is_installed(self):
        (self.repo / "VERSION").write_text("1.7.99\n", encoding="utf-8")
        code, out = self.run_update()
        self.assertEqual(code, 1, out)
        self.assertIn("uncommitted changes", out)
        # The message names the changed file and the command that puts it
        # back, so a person can fix this without knowing git status.
        self.assertIn("VERSION", out)
        self.assertIn("git checkout -- .", out)
        self.assertFalse(self.installed(), "the installer ran over a folder with changes in it")
        self.assertEqual((self.repo / "VERSION").read_text(encoding="utf-8").strip(), "1.7.99")

    def test_staged_local_changes_are_named_with_their_fix(self):
        """A change saved with `git add` is uncommitted too, and putting it
        back takes one more step (unstage it first), which the message
        spells out rather than leaving the checkout command looking like
        it did nothing."""
        (self.repo / "VERSION").write_text("1.7.99\n", encoding="utf-8")
        git(self.repo, "add", "VERSION")
        code, out = self.run_update()
        self.assertEqual(code, 1, out)
        self.assertIn("uncommitted changes", out)
        self.assertIn("VERSION", out)
        self.assertIn("git restore --staged .", out)
        self.assertIn("git checkout -- .", out)
        self.assertFalse(self.installed(), "the installer ran over a folder with changes in it")

    def test_a_detached_checkout_stops_it(self):
        """Somebody is looking at a commit, or a bisect is running. Pulling
        there would mix two pieces of work together."""
        git(self.repo, "checkout", "--detach")
        code, out = self.run_update()
        self.assertEqual(code, 1, out)
        self.assertIn("not on a branch", out)
        self.assertFalse(self.installed())

    def test_a_branch_with_no_upstream_stops_it(self):
        """A local branch called `main` is not the same as the remote `main`:
        there is no answer to "what should this be" without being told."""
        git(self.repo, "checkout", "-b", "experiment")
        code, out = self.run_update()
        self.assertEqual(code, 1, out)
        self.assertIn("not following a remote branch", out)
        self.assertFalse(self.installed())

    def test_a_missing_folder_says_how_to_put_one_back(self):
        """This is the one way the Update button stops working with the desktop
        itself perfectly healthy: the copy of the code the installer was run
        from has been moved or deleted. The old message named the path it looked
        in and stopped, which is an answer to a question nobody asked; what a
        person needs is the two commands that get them moving again."""
        # The record points at a folder that is gone, and there is no
        # $HOME/tessera either - HOME is the temporary folder in this test.
        (self.prefix / "share" / "tessera" / "source").write_text(
            str(self.base / "deleted-folder") + "\n", encoding="utf-8")
        code, out = self.run_update(home=self.empty_home())
        self.assertEqual(code, 1, out)
        self.assertIn("is not there any more", out)
        self.assertIn("git clone https://github.com/aliasaf-web/tessera.git", out)
        self.assertIn("sh install.sh --update", out)
        self.assertIn(str(self.base / "deleted-folder"), out,
                      "the message does not say where it used to be")
        self.assertFalse(self.installed(), "the installer ran with no folder to run it from")

    def test_a_record_that_was_never_written_is_said_so(self):
        """An install from before the folder was recorded has no record at all,
        and saying so is different from naming a path that never existed."""
        (self.prefix / "share" / "tessera" / "source").unlink()
        code, out = self.run_update(home=self.empty_home())
        self.assertEqual(code, 1, out)
        self.assertIn("no folder was recorded", out)

    def test_a_diverged_history_stops_it(self):
        """`--ff-only` is the promise: no merge commit, no rebase, nothing that
        rewrites what the person already has."""
        other = self.base / "other"
        subprocess.run(["git", "clone", str(self.remote), str(other)], capture_output=True,
                       text=True, env=dict(os.environ, **GIT_ENV))
        (other / "VERSION").write_text("1.7.14\n", encoding="utf-8")
        git(other, "commit", "-am", "theirs")
        git(other, "push", "origin", "main")

        (self.repo / "VERSION").write_text("1.7.13-local\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "ours")

        code, out = self.run_update()
        self.assertEqual(code, 1, out)
        self.assertIn("could not be brought up to date", out)
        self.assertFalse(self.installed(), "the installer ran after a failed update")
        self.assertIn("ours", git(self.repo, "log", "-1", "--format=%s"),
                      "the local commit was rewritten")


class TheScriptItself(unittest.TestCase):
    """The parts of the file that a test above cannot reach."""

    def test_it_stops_on_the_first_problem(self):
        self.assertIn("set -eu", UPDATE.read_text(encoding="utf-8"))

    def test_it_does_not_guess_where_the_folder_is(self):
        """The installer records the folder; only when that record is missing
        does the updater fall back to ~/tessera."""
        text = UPDATE.read_text(encoding="utf-8")
        self.assertIn("share/tessera/source", text)
        self.assertIn("$HOME/tessera", text)

    def test_it_says_what_it_will_not_do_about_signing(self):
        """The commits are not signed, and a person checking the download needs
        to be told that rather than left to assume otherwise."""
        text = UPDATE.read_text(encoding="utf-8")
        self.assertIn("show-signature", text)


if __name__ == "__main__":
    unittest.main()
