"""The tests, and one thing they do on the way out.

Several tests here need a screen, GTK, or a window manager that has been
built, and skip themselves when those are missing. Skipping is the right
answer - a test that cannot run should not be a failure - but a run that ends
"OK (skipped=31)" reads as if everything passed, and the 31 things nobody
looked at are the interesting part. So every skip is recorded, and the run
ends by naming each one and why.

Run the tests as `python3 -m unittest discover -s tests -t .` (from the top of
the tree) so this file is imported; `-s tests` alone imports the test modules
without their package, and the summary does not appear.
"""

import atexit
import sys
import unittest

_skips = []  # (test name, reason), in the order they happened


def _recording_add_skip(result, test, reason):
    _skips.append((str(test), reason))
    return _original_add_skip(result, test, reason)


def _summary():
    if not _skips:
        return
    print(f"\n{len(_skips)} test(s) were skipped, so these were not checked:",
          file=sys.stderr)
    # Grouped by reason: thirty-one lines saying the same thing is not a
    # summary, it is the noise this is meant to replace.
    by_reason = {}
    for name, reason in _skips:
        by_reason.setdefault(reason, []).append(name)
    for reason, names in sorted(by_reason.items(), key=lambda pair: -len(pair[1])):
        print(f"\n  {len(names)} x {reason}", file=sys.stderr)
        for name in names:
            print(f"      {name}", file=sys.stderr)
    print("\nNone of the above failed; they did not run. The notes at the top of "
          "tests/test_compositor.py and tests/test_shell.py say what each needs.",
          file=sys.stderr)


_original_add_skip = unittest.TestResult.addSkip
if not getattr(unittest.TestResult, "_tessera_records_skips", False):
    unittest.TestResult.addSkip = _recording_add_skip
    unittest.TestResult._tessera_records_skips = True
    atexit.register(_summary)
