"""The shell's own messages: where they go, and what they look like.

The shell is started by the session, so its stderr is the user's journal. That
is the only place a person can find out why the bar lost its socket or why a
Wi-Fi switch did nothing, and a bare sentence with no time on it is not much of
a clue. It also must not be stdout: `tessera msg` writes there, and a program
reading that output would find a log line in the middle of its answer.

These tests need no GTK: the logging module and the shell's own files are
enough.
"""

import ast
import contextlib
import io
import logging
import os
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "tessera_shell"
sys.path.insert(0, str(ROOT / "shell"))

from tessera_shell import log as shell_log  # noqa: E402


class Setup(unittest.TestCase):
    def setUp(self):
        # Every test starts from no handlers, however the last one left it.
        shell_log.log.handlers.clear()
        self.addCleanup(shell_log.log.handlers.clear)
        self.addCleanup(os.environ.pop, "TESSERA_LOG_LEVEL", None)
        os.environ.pop("TESSERA_DEBUG", None)

    def test_messages_go_to_stderr_with_a_time_and_a_level(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            shell_log.setup()
            shell_log.log.warning("the socket went away")
        written = error.getvalue()
        self.assertIn("the socket went away", written)
        self.assertIn("WARNING", written)
        # A date and a time, not just the message: `2026-11-28 16:36:30`.
        self.assertRegex(written, r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
        self.assertIn("tessera-shell", written)

    def test_nothing_is_written_to_stdout(self):
        """stdout belongs to `tessera msg`, whose answer another program reads."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            shell_log.setup()
            shell_log.log.error("something went wrong")
        self.assertEqual(out.getvalue(), "")

    def test_quiet_by_default_and_chatty_when_asked(self):
        shell_log.setup()
        self.assertEqual(shell_log.log.level, logging.INFO)
        os.environ["TESSERA_LOG_LEVEL"] = "debug"
        shell_log.setup()
        self.assertEqual(shell_log.log.level, logging.DEBUG)
        os.environ.pop("TESSERA_LOG_LEVEL")
        os.environ["TESSERA_DEBUG"] = "1"
        shell_log.setup()
        self.assertEqual(shell_log.log.level, logging.DEBUG)

    def test_a_nonsense_level_is_ignored_rather_than_fatal(self):
        os.environ["TESSERA_LOG_LEVEL"] = "loud"
        shell_log.setup()
        self.assertEqual(shell_log.log.level, logging.INFO)

    def test_setup_twice_does_not_double_every_line(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            shell_log.setup()
            shell_log.setup()
            shell_log.log.info("once")
        self.assertEqual(error.getvalue().count("once"), 1)

    def test_it_does_not_shout_from_other_peoples_libraries(self):
        """With propagate off, a library logging at DEBUG cannot fill the
        journal because we turned our own level down."""
        shell_log.setup()
        self.assertFalse(shell_log.log.propagate)


class NoBarePrints(unittest.TestCase):
    """A `print()` in a module that runs under the session has no time, no
    level and no file - it is a line in a journal nobody can date."""

    def test_the_shell_does_not_print(self):
        offenders = []
        for path in sorted(SHELL.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == "print"):
                    offenders.append(f"{path.name}:{node.lineno}")
        self.assertEqual(offenders, [],
                         f"print() used in the shell at {offenders}; use log instead")


if __name__ == "__main__":
    unittest.main()
