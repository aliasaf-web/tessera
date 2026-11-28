"""One place for the shell's own messages.

The shell is started by `tessera-autostart`, which sends its output to
`~/.local/state/tessera/shell.log`. Those lines want to say when they happened:
a bar that lost its socket at boot looks very different from one that lost it an
hour later. Printing a bare sentence loses that, and loses the level too, so a
passing problem cannot be told from a fatal one.

`TESSERA_DEBUG=1` turns on the chatty level, the same variable the window
manager reads. `TESSERA_LOG_LEVEL` names a level directly for anything else
(`debug`, `info`, `warning`, `error`).

Nothing here writes to stdout: stdout belongs to `tessera msg`, whose output
is meant to be read by another program.
"""

import logging
import os

NAME = "tessera-shell"

log = logging.getLogger(NAME)

# The shell's own messages, and nothing else's: a library that decides to log
# at DEBUG should not fill the journal because we did.
log.propagate = False


def _level():
    name = os.environ.get("TESSERA_LOG_LEVEL", "").strip().upper()
    if name in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        return getattr(logging, name)
    if os.environ.get("TESSERA_DEBUG"):
        return logging.DEBUG
    return logging.INFO


def setup():
    """Called once, when the shell starts. Safe to call more than once."""
    if log.handlers:
        for handler in list(log.handlers):
            log.removeHandler(handler)
    handler = logging.StreamHandler()  # stderr
    handler.setFormatter(logging.Formatter(
        "%(asctime)s tessera-shell[%(process)d] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"))
    log.addHandler(handler)
    log.setLevel(_level())
    return log
