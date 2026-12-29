# Contributing to Tessera

Tessera is a small desktop with a large amount of care in it. The notes below
are what keeps that care possible; they are also what a reviewer will look at.

Read `ARCHITECTURE.md` before your first change. If your change touches the lock
screen, the password helper, the control socket or the installer, read
`SECURITY.md` as well, and say in your pull request what you checked.

## Setting up

You need Debian 13 (trixie) or a container of it. The list of packages is the
one CI installs, at the top of `.github/workflows/checks.yml`; the short form:

```sh
sudo apt install build-essential meson ninja-build pkg-config libwlroots-0.18-dev \
  libwayland-dev wayland-protocols libxkbcommon-dev libinput-dev libpixman-1-dev \
  libcairo2-dev libpango1.0-dev libdrm-dev libsystemd-dev libpam0g-dev \
  libxcb1-dev libxcb-icccm4-dev libxcb-ewmh-dev python3 python3-gi \
  gir1.2-gtk-4.0 gir1.2-gtk4layershell-1.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
  flake8 shellcheck cppcheck ccache
```

ccache is optional here and automatic when present: Meson uses it if it is on
the PATH, so a rebuild after switching branches, or after a `rm -rf build`,
does not compile everything again. `CCACHE_DISABLE=1` turns it off for a build
that needs to be timed honestly.

## The checks, and how to run them

CI runs exactly these; running them first saves a round trip.

```sh
meson setup build compositor -Dwerror=true && ninja -C build
meson test -C build --print-errorlogs
python3 -m unittest discover -s tests -t . -v
flake8 shell tools tests
ruff check .
shellcheck -s sh install.sh uninstall.sh data/tessera-*
python3 tools/update-readme.py --check
```

Cppcheck and the sanitiser build are in CI too; see the workflow file for the
exact flags, which matter (the suppressions are named and explained there).

To try the desktop without installing it, from a text console, on wlroots'
headless backend (the same way `tests/test_compositor.py` runs it, so it
needs no screen of its own):

```sh
WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 \
WLR_HEADLESS_OUTPUTS=1 TESSERA_STARTUP=true ./build/tessera &
```

`tessera` takes no `-s` flag: from a real session it is started by
`tessera-session`, and for a nested try inside a running desktop, run the
command above from a terminal there instead.

## What a good change looks like

- **It says why.** Every non-obvious line in this codebase has a comment
  explaining the decision, not the syntax. Match that: "why this, why not the
  obvious thing, what breaks otherwise".
- **It is checked.** A fix comes with a test that fails without it. Pure logic
  belongs in a C test (`compositor/tests`) or a Python test (`tests/`); anything
  that needs a real screen belongs in `tests/test_compositor.py`, which runs the
  desktop headless.
- **It does not guess.** No `atoi`, no shell strings, no unbounded `strcpy`, no
  new global. Bounds are named constants (`TS_*` in `server.h`), and parsing
  refuses what it does not understand rather than half-accepting it.
- **It keeps both sides in step.** A new control command means `ipc.c`, its
  usage text, and `tests/test_contract.py`. A new shortcut means `input.c` and
  `shell/tessera_shell/shortcuts.py`, plus `python3 tools/update-readme.py`.
- **It updates the user's side.** Anything a person would notice goes in
  `CHANGELOG.md` under **Unreleased**. A new setting needs a line in
  `data/config`, a paragraph in `README.md`, and a control in
  `shell/tessera_shell/settings.py`.
- **It stays small.** A pull request that changes one thing can be reviewed in
  a sitting; one that changes six cannot.

## Style

- C: tabs, 100 columns, `snake_case`, no typedefs for structs (`struct
  ts_view`), declarations at the top of the block, `wlr_log` for anything a
  person might need to see, `wlr_log_errno` after a failed syscall.
- Python: 4 spaces, 100 columns, `snake_case`, type hints only where they add
  something, module docstrings in plain sentences. `ruff.toml` holds the rules
  on purpose; adding one is a separate, arguable change.
- Shell: POSIX `sh`, `set -eu`, quote everything, and say in a comment what a
  destructive step would do if it went wrong.
- Prose: British spelling, no jargon a first-time Linux user would not have,
  and no promises the code does not keep.

## Fuzzing the parsers

`compositor/fuzz` feeds junk to the config parser, the JSON writer and the
buffer helpers. It needs Clang:

```sh
# Debian ships Clang and its sanitizer runtimes as separate packages; without
# the second, `-fsanitize=address` cannot link.
sudo apt install clang "libclang-rt-$(clang -dumpversion | cut -d. -f1)-dev"
CC=clang meson setup build-fuzz compositor -Dfuzz=true
ninja -C build-fuzz
./build-fuzz/fuzz-config -max_total_time=60
./build-fuzz/fuzz-json   -max_total_time=60
./build-fuzz/fuzz-buf    -max_total_time=60
```

Findings are security findings: send them through `SECURITY.md`, not to a
public issue.

## Commits and pull requests

- One change per commit, in the imperative: "Read the config's numbers
  strictly", not "fixed parsing".
- The body says what was wrong and what the change does about it; link the
  issue if there is one.
- Pull requests from a branch, not from `main`. CI runs on every one, and a red
  run writes its reason onto the check itself.
- By contributing you agree your work is under the project's MIT licence.

## Translations, themes, packaging

Not yet: the interface is English only, the theme is generated from
`theme.py`, and the installer is the package. If you want to work on one of
these, open an issue first so the design is agreed before the code exists.
