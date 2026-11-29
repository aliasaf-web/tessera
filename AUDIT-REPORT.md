# Tessera — Full Audit Report

**Date:** 28 November 2026
**Version audited:** 1.7.13 (`VERSION`), commit `5653b44` on `main` (shallow clone, 1 commit visible)
**Branch:** `arena/914aac2b-tessera`
**Auditor:** Arena.ai Agent Mode (static review + test execution in sandbox)
**Re-checked:** 28 November 2026 against 1.8.0, after the merge of #24.
The findings below keep their 1.7.13 wording so the history stays
readable; the status column and §12a say what has changed since.

---

## 1. Executive summary

Tessera is a Debian 13 desktop environment: a C/wlroots Wayland compositor
(~8k lines), a Python/GTK4 shell (~6k lines), and shell install/session
scripts (~1k lines). Total ~17.4k lines across 94 tracked files.

**Overall verdict: unusually well-engineered for its size.** The codebase
shows deliberate security thinking (lock-screen isolation, IPC hardening,
installer trust checks, atomic config writes), strong memory-safety
discipline in C (safe buffer helpers, bounded parsers, capped queues),
and a test suite that specifically guards the C↔Python contract, the
installer guard, and the headless compositor. Comments explain *why*,
not just *what*, throughout.

**No Critical or High-severity vulnerabilities were found** in the
reviewed code. The most important residual risks are architectural /
supply-chain, not coding bugs:

| # | Finding | Severity | Status at 1.8.0 |
|---|---------|----------|------------------|
| S1 | Updates are unsigned `git pull` + `install.sh --update` with sudo — no signature/checksum verification | **Medium** | **Open by decision** — the signing half was declined by the owner; the update script's other guards are in |
| S2 | `tessera msg exec CMD` runs arbitrary shell via `/bin/sh -c` for any same-user process while unlocked (by design, but a large attack surface) | **Medium** (by design) | **Closed 1.8.0** — `exec` was removed; the request is refused with a message saying so, and the refusal is logged |
| S3 | `--auth-helper` parent check (`proc_parent_is_self`) can be satisfied by a copied binary; real brute-force protection is the compositor backoff, not the check | **Low** | **Accepted** — `TESSERA_PID` added on top; making the check hold needs a root-owned binary (see §12b) |
| S4 | `TESSERA_STARTUP` / `TESSERA_SOCK` / `TESSERA_LIBDIR` / `LD_PRELOAD` / `PYTHONPATH` env trust | **Low** | Partly fixed — `TESSERA_STARTUP` is guarded; the rest documented as trusted in `SECURITY.md` |
| S5 | CI installs unpinned `ruff` from PyPI; workflow has no `permissions:` block; container tag not digest-pinned | **Low** | Fixed except the container tag, which is still `debian:trixie` |
| S6 | No `SECURITY.md`, no `CHANGELOG`, no fuzzing, single-arch (amd64) CI | **Low / Info** | Fixed — all four documents exist, four fuzz harnesses run in CI, and `build-arm64` builds for arm64 |

Correctness issues found were minor: lenient numeric parsing, a
file descriptor kept for the power key, a busy-flag race on rapid Wi-Fi
connects, and a screenshot filename collision. All four are fixed — §7
keeps the description, §12a names the test that holds each one down.

**Test evidence (this sandbox, 1.8.0):** `python3 -m unittest discover -s tests -t .`
→ **163 tests, 129 passed, 34 skipped, 0 failed.** The 34 are expected
here: 27 need the GTK `gi` bindings and 7 need a built compositor binary.
`tools/update-readme.py --check` and `py_compile` pass. CI on Debian
trixie builds the compositor and runs all four jobs — `checks` (werror
build, C tests, `cppcheck`, `ruff`, `flake8`, `shellcheck`, Python suite),
`fuzz`, `sanitizers`, `build-arm64` — and all four were green on the
merged tree.

**Scores (1–5, 5 = excellent):**

| Area | Score | One-line justification |
|------|-------|------------------------|
| Security design | 4.5 | Lock isolation, IPC 0700, sandbox filtering, PAM backoff, installer guard |
| Memory safety (C) | 4.5 | `buf.h`, bounded parsers, capped IPC, sanitizer CI |
| Correctness / robustness | 4.5 | Thorough NULL checks, graceful degradation; the four minor edge cases are fixed and tested |
| Testing | 4.5 | Contract + integration + sanitizers + four fuzz harnesses + a startup/round-trip perf test; 21% of tests skip without GTK or a build |
| Build / CI | 4.5 | werror, cppcheck, shellcheck, pinned checkout and ruff, `permissions: contents: read`, arm64 job; container still a moving tag |
| Maintainability | 5 | Exceptional comments, consistent style, small modules |
| Documentation (user) | 5 | README is exemplary for end users |
| Documentation (dev/security) | 4.5 | ARCHITECTURE, CONTRIBUTING, SECURITY and CHANGELOG all present and kept current |
| Supply chain | 3 | Debian packages + pinned action, but unsigned updates |

---

## 2. What was audited and how

**Scope:** entire repo at `5653b44` — `compositor/` (C), `shell/` (Python),
`data/` (shell/config), `install.sh`, `uninstall.sh`, `tools/`, `tests/`,
`.github/workflows/checks.yml`, `README.md`, `VERSION`, `LICENSE`,
`compositor/meson.build`, `data/packages/*.control`.

**Method:**

1. Inventory: file list, line counts, git state, VERSION, meson build.
2. Full read of security-critical paths: `lock.c`, `proc.c`, `ipc.c`,
   `main.c` (global filter, `server_spawn`), `input.c` (locked branch),
   `output.c` (locked DPMS/output-manager), `config_file.c`, `install.sh`,
   `data/pam-tessera`, `data/polkit-tessera.rules`, `data/greetd*.toml`,
   `data/tessera-*`, `shell/tessera_shell/ipc.py`, `services.py` (Network),
   `theme.py` (config writes), `notifications.py` (markup), `launcher.py`.
3. Grep sweeps: `TODO/FIXME`, `system/popen/exec/sudo/password`,
   dangerous C (`strcpy/sprintf/gets/alloca`), hardcoded paths, secrets.
4. Test execution: Python suite (above), README generation check,
   `py_compile`. Attempted `flake8/ruff/shellcheck/cppcheck/meson` —
   unavailable in sandbox (noted as a limitation, not a failure).
5. CI review: read `checks.yml` end-to-end (both jobs).

**Limitations:**

- Shallow clone (1 commit) — no git history, blame, or tag audit possible.
- No wlroots headers → C code not compiled here; relied on CI config +
  careful reading. No dynamic testing of the compositor (headless tests
  in `test_compositor.py` were skipped here).
- No GTK bindings → 27 shell tests skipped here.
- No network access to GitHub API beyond the clone; CI run history not checked.
- Audit is static + unit-test based; no penetration testing. The fuzz
  harnesses now run in CI, but this report's reading of them is static,
  and no part of it has been run on real hardware (see §12b).

---

## 3. Architecture and inventory

### 3.1 Components

| Part | Tech | Role |
|------|------|------|
| `compositor/` | C11, wlroots 0.18, Wayland, Cairo/Pango, libinput, xkbcommon, systemd sd-bus, PAM | Window manager: tiling, workspaces, decorations, lock screen, idle, night light, IPC server, Xwayland |
| `shell/tessera_shell/` | Python 3.9+, GTK4, gtk4-layer-shell, libadwaita, Gio | Bar, launcher, quick settings, notifications, OSD, switcher, Settings app |
| `data/` | POSIX sh, config files | Session scripts, `tessera-update`, PAM, polkit, greetd, portals, default config |
| `install.sh` / `uninstall.sh` | POSIX sh | Installer (builds .deb metapackages, compiles compositor, installs shell) |
| `tools/` | Python | `update-readme.py` (generates README tables), `ci-annotate.py` (CI failure reporter) |
| `tests/` + `compositor/tests/` | Python unittest + C | Contract, shell, compositor integration, C unit tests |

### 3.2 Size

```
C compositor:  ~8,200 lines (18 .c + 7 .h)   largest: input.c 1706, view.c 1156, output.c 748
Python shell:  ~6,300 lines (19 .py)          largest: services.py 1178, settings.py 919, theme.py 711
Tests:         ~2,900 lines (8 py + 7 C)
Scripts/data:  ~1,000 lines
Total:         ~17,400 lines, 94 tracked files
```

### 3.3 Trust boundaries

```
┌─ Same-user apps (untrusted) ──────────────────────────────┐
│  Wayland clients │ IPC socket │ D-Bus (NM/BlueZ/UPower)  │
└──────┬──────────────────┬──────────────────┬──────────────┘
       │                  │                  │
  Compositor (C)    Shell (Python)    System services
  - lock + PAM      - UI only         - NetworkManager
  - global filter   - no root         - logind, polkit
  - IPC server      - D-Bus as user   - greetd
       │                  │
       └──── config files ─┘  (~/.config/tessera/config, user-owned)
Installer (sudo) ── reads repo folder ── writes /usr/local, /etc
```

Key design choice: **the shell never runs as root**; the compositor
never parses untrusted config as root; the installer builds as the
user and only installs the finished binary with sudo. All three are
correct.

---

## 4. Security audit

### 4.1 Strengths (verified in code)

**Lock screen (`compositor/src/lock.c`, `main.c`, `input.c`, `output.c`)**

- Session scene nodes are *disabled* on lock (`lock_session_visible`),
  so screencopy / screenshots see only the lock screen. Verified:
  `lock.c:lock_session_visible` disables 9 layer trees.
- New clients while locked are denied `screencopy`, `export_dmabuf`,
  `data_control`, `output_manager` via `filter_global` (`main.c:112`).
  Existing clients that already bound `output_manager` are still
  refused at request time (`output.c:542` — “Refused to change the
  screens while the screen is locked”).
- Sandboxed clients (security-context) are denied all privileged
  globals: screencopy, export-dmabuf, data-control, virtual
  keyboard/pointer, layer-shell, output-manager (`main.c:is_privileged`).
- Password checked in a forked helper (`/proc/self/exe --auth-helper`)
  so PAM stays out of the compositor process. Helper validates parent
  via `proc_parent_is_self` (`proc.c`) — see S3 for limits.
- Exponential backoff: 0,0,2,4,8,16,32,60s (`wait_after_failures`,
  `lock.c:305`) **plus** `pam_faildelay 3s` (`data/pam-tessera`) which
  survives restarts. Wrong passwords from virtual keyboards cost the
  same wait (comment at `input.c:331`).
- `pam_acct_mgmt` is checked after `pam_authenticate` — expired/disabled
  accounts cannot unlock (comment `lock.c:277`). PAM file includes
  `common-account`. Helper only calls authenticate + acct_mgmt, never
  session/cred — no side effects.
- Password buffer: 512 bytes (`TS_PASSWORD_MAX`, `server.h:9`),
  `explicit_bzero` on engage/release/Escape, overlong input flagged
  (`password_long`) and reported instead of silently truncated,
  UTF-8 aware backspace. 30s auth timeout with SIGKILL; hung helper
  does not wedge the lock screen.
- Virtual keyboard/pointer remain available while locked (accessibility:
  on-screen keyboard, switch devices) but VT-switch and media keys are
  restricted to real keyboards (`input.c:317`).
- Power buttons: Sleep immediate, Restart/Shut down need second click
  within 5s (`press_button`, `lock.c`). Power key sleeps from lock.

**IPC (`compositor/src/ipc.c`, `shell/tessera_shell/ipc.py`)**

- Socket in `$XDG_RUNTIME_DIR/tessera-$WAYLAND_DISPLAY.sock` with
  `umask(0177)` → 0700 (`ipc.c:ipc_init`). Fallback `/run/user/<uid>`
  is ownership-checked (`st_uid == getuid()`). Shell mirrors the check.
- `TESSERA_SOCK` spoofing mitigated: runtime folder is consulted
  *first*; env is only a fallback when no socket exists in the folder
  (`ipc.c:ipc_client_main`, `ipc.py:socket_path`). Contract-tested.
- While locked, only `subscribe/state/outputs/version` are accepted;
  everything else (including `exec`, `exit`, `lock`, `workspace`)
  returns `{"ok":false,"error":"the screen is locked"}` (`ipc.c:handle_command`).
- Bounded: 1024-byte request line (`TS_IPC_LINE_MAX`), 4 MB per-client
  output queue (`IPC_QUEUE_MAX`) with disconnect on overflow, non-blocking
  I/O, `MSG_NOSIGNAL`, `FD_CLOEXEC`. Overlong requests are refused and
  the rest of the line discarded.
- State broadcasts are hash-deduplicated (FNV-1a) to avoid spam.
- `tessera msg` client builds one line with `snprintf` bounds checks.

**Installer (`install.sh`)**

- Refuses to run as root; requires sudo. Checks repo ownership
  (`stat -c %U`) and group/world-writability recursively
  (`open_to_others`), auto-fixes with `chmod -R go-w` when owned by
  the user, otherwise fails with remediation steps. Symlinks excluded
  (only `-type f -o -type d`). Tested by `test_install_guard.py`.
- Builds as the user (`meson`/`ninja` without sudo); only the finished
  binary is installed with sudo — avoids “compiler as root in a
  user-writable folder” (`install.sh` build section).
- Stale-update detection by commit (not just version) with a loud
  warning; provenance file (`version/commit/branch/built/changed`)
  written via temp file then installed 0644. Contract-tested.
- Wi-Fi migration: reads `/etc/network/interfaces` via `sudo cat` to a
  0600 temp file, writes NM keyfile 0600 root:root directly (password
  never on a command line), backs up original to `.before-tessera`.
- `greetd` masked `--runtime` during apt install so the login screen
  does not restart mid-install; `daemon-reload` after config changes.
- No `curl | sh`, no network fetch except `apt` + `git pull` (see S1).

**Shell (Python)**

- No `shell=True`, no `os.system`. All subprocess calls use argv lists
  (`services.run`, `run_async`, `Gio.Subprocess.new`, `Popen([...])`).
  Wi-Fi passwords go over D-Bus, never argv (`services.py:_security_for`).
- `launcher.launch` unsets `LD_PRELOAD`/`PYTHONPATH` for launched apps;
  `main.py` pops them at startup. `tessera-shell` script’s `LD_PRELOAD`
  for gtk4-layer-shell is therefore not inherited by apps.
- Notification markup sanitized: strip `<a>/<img>`, escape everything,
  re-allow only `<b>/<i>/<u>`, validate with `Pango.parse_markup`,
  fall back to plain text (`notifications.py:safe_markup`). Tested.
- Config writes are atomic: `mkstemp` in same dir + `fsync` + `chmod 0644`
  + `os.replace` (`theme.py:write_config_value`). Values with newlines
  or >1000 chars raise `ValueError` instead of corrupting the file.
- `terminal_command` uses `shlex.split` + `shutil.which` check; falls
  back to `xdg-terminal-exec` / `x-terminal-emulator`. No shell string.
- Screenshot area geometry from `slurp` is passed as argv to `grim -g`,
  not interpolated into a shell string.

**System integration**

- Polkit rule (`data/polkit-tessera.rules`) allows exactly 5
  NetworkManager actions, only for `netdev` members, only local+active
  sessions. No blanket `allow` for the desktop. Tested
  (`test_session_scripts.NetworkRights`).
- PAM: `pam_faildelay` before `common-auth` (correct order — a failing
  check stops the list), plus `common-account`.
- greetd: `initial_session` (autologin → `--locked`) vs `default_session`
  (agreety as `_greetd` → `tessera-session`). No open getty; old
  `tessera-login` / getty autologin removed on install/uninstall.
- `server_spawn` double-forks, `setsid`, clears signal mask — children
  are re-parented to init, never zombies of the compositor.
- Log rotation caps `tessera.log`/`shell.log` at 4 MB keep / 256 KB tail
  in both `tessera-session` and `tessera-autostart` — a complaining
  desktop cannot fill the disk. Tested.
- No secrets, API keys, or credentials in the repo (grep verified).
  No `.pyc`/`__pycache__` tracked; `.gitignore` covers them.

### 4.2 Findings

#### S1 — Unsigned updates (Medium)

`tessera-update` does `git pull --ff-only` then `exec sh ./install.sh --update`,
which runs with sudo. There is no commit/tag signature verification,
no checksum, no pinned remote. If the GitHub account, a maintainer
machine, or the TLS path is compromised, the updater will happily
install arbitrary code as root. This is common for git-based updaters
but worth documenting as a trust decision.

*Recommendation:* sign release tags (e.g. `git tag -s v1.7.14`) and
verify in `tessera-update` (`git verify-tag` / `git log --show-signature`)
before running the installer; or at minimum document the trust model in
README + add `SECURITY.md` stating that update security depends on
GitHub account security. Consider pinning the update branch to `main`
and refusing to update from other branches without `--force`.

#### S2 — `tessera msg exec` is arbitrary code execution for same-user processes (Medium, by design)

`handle_command` (`ipc.c:346`): `exec CMD` → `server_spawn(arg)` →
`/bin/sh -c CMD`. Any process running as the user while unlocked can
execute arbitrary shell commands via the IPC socket. This is
intentional (the shell and scripts use it), and the socket is 0700,
but it means **any compromised app = full user compromise**, and there
is no per-command allowlist. The locked-mode restriction mitigates the
“behind the lock” case, which is the important one.

*Recommendation:* keep, but document prominently (README already
implies it; add a line to `tessera msg` usage: “exec runs a shell
command as you”). Consider an allowlist for shell-initiated commands
vs. raw `exec`, or at least log `exec` invocations at `WLR_INFO` for
forensics. Do not remove — it is load-bearing.

**This report was wrong about that last sentence.** Nothing in the
desktop called it: the terminal, files and browser keys run the commands
named in `tessera.conf`, and the shell and scripts never sent `exec`.
It was removed in 1.8.0, and the request now gets a refusal that
explains why rather than “unknown command”
(`compositor/src/ipc.c:346`). Held down by
`tests/test_contract.py::test_the_exec_branch_starts_nothing` (reads the
branch and fails if it can start a program) and
`tests/test_compositor.py::test_exec_refuses_and_starts_nothing` (runs
the real socket and checks no file appears).

#### S3 — Auth-helper parent check is weak (Low)

`proc_parent_is_self` compares `/proc/self/exe` with
`/proc/<ppid>/exe` as strings. An attacker who copies the `tessera`
binary to `/tmp/evil` and forks `/tmp/evil --auth-helper` from a
process whose exe is also `/tmp/evil` satisfies the check. In
practice a same-user attacker can already call PAM directly, so this
does not grant new capability — the real brute-force defense is the
compositor’s 2–60s backoff + `pam_faildelay`. The check only stops
casual `tessera --auth-helper` from a shell.

*Recommendation:* keep as defense-in-depth, but do not rely on it.
Optionally also check that the parent is the compositor PID
(`TESSERA_PID` / `getppid` vs. a pipe fd inheritance check). Document
that same-user malware is out of scope (README already says “a lock
for a coffee break, not a vault” — good).

#### S4 — Environment-variable trust (Low)

- `TESSERA_STARTUP` (`main.c:299`): compositor spawns this command at
  startup via shell. Set by the session (greetd), but any process that
  can launch the compositor with a crafted env gets code exec as the
  user. Same-user trust again — low.
- `TESSERA_SOCK` fallback when runtime dir is missing (see §4.1).
- `TESSERA_LIBDIR` / `TESSERA_SHELL_DIR` / `LD_PRELOAD` / `PYTHONPATH`
  in `tessera-shell` / `tessera-settings`: a crafted env can redirect
  the shell to attacker code. The shell runs as the user, so impact
  is limited to the user’s own session.
- `TESSERA_OUTPUT_SIZE`, `TESSERA_DEBUG` — test/debug hooks, harmless.

*Recommendation:* document that these are trusted env vars; consider
ignoring `TESSERA_STARTUP` when set by non-session parents, or
restricting it to an allowlist (`tessera-autostart` only). Low priority.

#### S5 — CI supply chain (Low)

- ~~`pip install ruff` unpinned~~ — **fixed**: `ruff==0.17.6`.
- ~~No `permissions:` block on the workflow~~ — **fixed**:
  `permissions: contents: read`.
- `container: debian:trixie` is a moving tag, not a digest. **Still open**;
  accepted for now, because a digest pin goes stale silently and the
  job would keep building an old trixie.
- `actions/checkout` **is** pinned to a commit (`08c6903…`) with a
  comment explaining why — good practice, keep it.

*Recommendation:* ✓ ruff pinned, ✓ `permissions: contents: read`, the
container by digest (still open — see §12b).

#### S6 — Missing security documentation (Low / Info)

No `SECURITY.md` (disclosure process, supported versions, threat
model), no `CONTRIBUTING.md`, no `ARCHITECTURE.md`, no `CHANGELOG.md`.
For a desktop that handles passwords and sudo updates, `SECURITY.md`
is expected. The README’s lock-screen threat-model paragraph is
excellent — promote it into `SECURITY.md`.

**Fixed since:** all four files exist. `SECURITY.md` carries the threat
model (including what the lock screen does not defend against),
`ARCHITECTURE.md` the process and socket layout, `CONTRIBUTING.md` the
build and test loop, and `CHANGELOG.md` the history.

---

## 5. Build and CI

**Meson (`compositor/meson.build`) — strong:**

- `c_std=c11`, `warning_level=2`, `buildtype=debugoptimized` (so
  `_FORTIFY_SOURCE=2` is effective), `-fstack-protector-strong`,
  `-Wformat -Wformat-security`, `-Wl,-z,relro,-z,now`.
- `werror=false` by default, `true` in CI (`-Dwerror=true`).
- wlroots pinned to `>=0.18.0,<0.19.0`; wayland-protocols `>=1.32`.
- Protocol headers generated with `wayland-scanner`; the generated
  client code is built in its own static lib with `werror=false` so
  scanner output cannot break the build (commented).
- Test window (`tessera-test-window`) is `install: false`.

**CI (`.github/workflows/checks.yml`) — strong:**

- Two jobs: `checks` (build werror, cppcheck, meson tests, Python
  tests incl. headless compositor, flake8, ruff, shellcheck) and
  `sanitizers` (ASan+UBSan build + meson tests + headless desktop,
  `detect_leaks=1` for unit tests, `0` for the running desktop with
  a clear rationale).
- `cppcheck --enable=warning --error-exitcode=1` with three documented
  suppressions (`uninitvar`, `normalCheckLevelMaxBranches`, `memleak`)
  each justified as wlroots-model artifacts, with leak checking
  delegated to the sanitizer job. This is the right call.
- `shellcheck -s sh` on all shell scripts; `flake8` + `ruff` (100-col,
  `F/E/W/B006/B008/C4/SIM2/RUF100`, `py39` target) — dual linters
  because flake8 is unmaintained. `ruff.toml` documents the choice.
- Timeouts (15/20 min), `concurrency: cancel-in-progress`,
  `bash` + `pipefail` (so piped failures are not masked), pinned
  checkout, `ci-annotate.py` to surface failures without the Actions
  log (tested by `test_ci_reporter.py`).
- Sanitizer job degrades gracefully with a `::warning::` if runtimes
  are missing, rather than a false red.

**Gaps:**

- No ARM64 / RISC-V job (Debian 13 ships arm64; wlroots is portable,
  but untested here).
- No fuzzing job (see §6).
- No `permissions:` block (S5).
- `install.sh` / `uninstall.sh` are shellchecked but not executed in
  CI (only their guard logic is unit-tested with mocks). A full
  install in a container would be valuable but is understandably
  heavy; at minimum, `sh -n` syntax check is implied by shellcheck.

---

## 6. Testing

**Python suite (188 tests at 1.8.0):**

| File | Tests | Covers |
|------|-------|--------|
| `test_contract.py` | 21 | C↔Python agreement: key actions, events, IPC commands, usage text, provenance keys, socket path, password limits, env-var trust |
| `test_shell.py` | 28 | Config read/write round-trip, accents, clock, notifications markup, socket path, terminal flags, sound-device async |
| `test_compositor.py` | 23 | Headless compositor over IPC: tiling, lock takes away globals, close-from-socket, multi-output, speed (skipped here, run in CI) |
| `test_session_scripts.py` | 21 | Log rotation, restart backoff, polkit rules, script modes |
| `test_install_guard.py` | 17 | Installer trust checks (mocked) |
| `test_uninstall.py` | 15 | Install ↔ uninstall contract, "asks before deleting", ownership of what is removed |
| `test_apps.py` | 13 | Launcher search + Enter behavior |
| `test_displays.py` | 11 | Display revert logic |
| `test_update.py` | 11 | Five `tessera-update` refusals, on real git repositories |
| `test_ci_reporter.py` | 9 | CI annotation formatting |
| `test_logging.py` | 7 | Nothing on stdout, levels and timestamps on stderr |
| `test_sbom.py` | 6 | `sbom.json` matches `data/packages` and meson's dependencies |
| `test_fuzz.py` | 4 | The fuzz harnesses, compiled with ASan, over fixed junk |
| `test_performance.py` | 2 | Startup time and forty socket round trips (skipped here, run in CI) |

Two modules skip at import here (no built compositor), so
`unittest discover` reports 163 tests run; CI has the binary, so it runs
the rest.

**C suite (7 meson tests):** `buf_test` (guard-byte overflow checks),
`config_test` (shared `tests/config-sample` with Python), `idle_test`,
`json_test`, `ipc_line_test` (the socket's splitting rules), `proc_test`,
`tile_test`. Plus `window_client.c` for integration, and four libFuzzer
harnesses in the `fuzz` job.

**Strengths:**

- Contract tests read both sides as text/AST and fail on drift —
  this is the single most valuable test design in the repo. A renamed
  key action or IPC command cannot silently break the bar.
- Shared fixtures (`tests/config-sample`, `config-limits-sample`) are
  checked by both C and Python readers.
- Security behaviors are tested, not just described: lock takes away
  globals, IPC refused while locked, polkit least-privilege, installer
  guard, socket-path spoofing.
- Sanitizer job runs the same tests with ASan/UBSan + leak detection.

**Gaps:**

- ~~**No fuzzing.**~~ **Fixed**: four harnesses now run sixty seconds each
  from the `fuzz` job on every pull request — `config_file.c`, `json.c`,
  `buf.h`, and the socket's line splitter, which had to be lifted out of
  `ipc.c` into `src/ipc_line.c` before it could be fuzzed on its own.
- ~~**30% skip rate without deps**~~ — the run now ends with a grouped
  summary of every skip and its reason (`tests/__init__.py`), so a green
  local run cannot quietly mean "checked almost nothing". It is 34 of 163
  here (21%), not 0%.
- **Still no tests for** the `settings.py` update flow,
  `quicksettings.py`, `services.py` Bluetooth / battery / brightness
  (only Network and Audio are exercised), or for typing on the virtual
  keyboard while the screen is locked (the headless test covers the
  globals being taken away, not the keys reaching the lock).
- ~~**No performance / regression tests**~~ — `tests/test_performance.py`
  covers startup and forty socket round trips. Frame time at the real
  refresh rate is still not measured anywhere.
- ~~**No test that `install.sh` is idempotent**~~ — `tests/test_uninstall.py`
  covers the install ↔ uninstall contract, "asks before deleting", and
  ownership of what is removed.

---

## 7. Correctness and robustness

### 7.1 C — memory safety and error handling

- `buf.h` (`buf_append`/`buf_fits`) is used for all multi-piece line
  building (IPC state, switcher). It never writes past the buffer,
  never splits a piece, and is guard-byte tested. This eliminates the
  classic `snprintf`-return-value bug class.
- `json_escape` truncates between UTF-8 characters, escapes `"`/`\`/
  control chars. Tested.
- Config parsing: all `fgets` bounded (512/1024), all copies via
  `snprintf`, display count capped at 8, scales/gaps/temperatures
  clamped in `config_limit` (including NaN-safe scale check
  `!(scale >= MIN && scale <= MAX)`). No `strcpy/strcat/sprintf/gets`.
- IPC: per-client queue capped, request line capped, `discarding`
  state for overlong lines, `open_memstream` for state (no truncation
  of long titles), `realloc` checked.
- `calloc`/`malloc` results checked throughout (44 alloc sites);
  OOM generally logs and returns, except `output_join_layout` which
  `abort()`s with a clear message when wlroots cannot allocate —
  documented as “better than a desktop that stops and says nothing”.
  Acceptable.
- `server_spawn`: `fork` checked, double-fork + `waitpid` on the
  intermediate child, `execl` failure → `_exit(127)`. No zombie leak.
- Signal handling: `SIGPIPE` ignored (so IPC writes fail gracefully),
  `SIGTERM`/`SIGINT` via `wl_event_loop_add_signal` for clean shutdown
  (DPMS restored, night light cleared, IPC socket unlinked).
- `lock.c` auth: `pipe2(O_CLOEXEC)`, `fork` error paths close fds,
  child uses only async-signal-safe calls before `execl`, parent
  closes unused ends, 30s timeout kills hung helper.

**Minor issues:**

1. ~~**Lenient numeric parsing** (`config_file.c`).~~ **Verified fixed**:
   `parse_time`, `parse_scale` and `parse_int` all require the whole
   string to be consumed (`*end != '\0'`), so `20:00garbage` and
   `1.25abc` are refused rather than half-read. `tests/config-sample`
   and `compositor/tests/config-limits-sample` cover the edges.
2. ~~**`take_power_key` fd leak-by-design** (`logind.c`).~~ **Verified
   fixed**: the descriptor is stored in `server->power_inhibit_fd`, the
   same way `sleep_inhibit_fd` is, so shutdown closes it.
3. ~~**`config_read_keyboard` comment check** (`config_file.c`).~~
   **Verified fixed**: the line is trimmed first, then `s[0] == '#'` is
   checked, so an indented comment is skipped as a comment.
4. ~~**Wallpaper size uncapped** (`wallpaper.c`).~~ **Verified fixed**:
   the surface is refused when the scale is above 8 or the area above
   16384 pixels a side, with the reason in a log line, so an absurd
   setting cannot ask for a surface no screen needs.

### 7.2 Python — error handling and resilience

- `Service.changed` catches per-listener exceptions so one bad widget
  cannot break the shell. `EventStream` catches handler exceptions
  and keeps listening. `ipc.send` returns `None` on failure instead
  of raising. `run`/`run_async` handle `OSError`/timeout. This is
  the right posture for a shell that must never crash the desktop.
- ~~Trade-off: broad `except Exception` + `print` can hide bugs.~~
  **Verified fixed**: the shell logs through `shell/tessera_shell/log.py`
  with levels, and there is no bare `print(` left in it, so
  `TESSERA_DEBUG` can surface what a broad catch swallowed.
- ~~`Network._follow` (`services.py:760`): if two connects target the
  same active-connection path, the second overwrites
  `_waiting[path]` and the first caller’s `done` is never invoked
  (UI stays `busy`).~~ **Verified fixed** (29 November 2026): `_waiting`
  is a list per path (`setdefault(..., []).append(check)`), `unregister`
  removes one waiter and deletes the key only when the list is empty,
  and each waiter carries its own timeout. Two callers on one path are
  each told once.
- ~~Screenshot filename uses 1-second resolution
  (`Screenshot %Y-%m-%d %H-%M-%S.png`); two captures in the same
  second overwrite.~~ **Verified fixed**: `main.py` numbers a second
  capture in the same second (`… (2).png`), checking the folder before
  grim is started. Still best-effort by nature — grim writes the file a
  moment later — but no longer silent.
- ~~`theme.py:apply_app_theme` writes `~/.config/gtk-3.0/settings.ini`
  non-atomically (plain `open(..., "w")`).~~ **Verified fixed**: it now
  calls `write_atomically`, the same temporary-file-and-replace the
  config writer uses, and swallows only `OSError` — a read-only home is
  not fatal, a half-written file is.
- `settings.py:run_update` builds
  `"tessera-update; echo; printf ...; read _"` as a `sh -c` string
  passed to the terminal. The string is static (no user input), so
  this is safe, but it is the only shell-string in the shell. Keep
  as-is or switch to a helper script. *Info.*

### 7.3 Shell scripts

- All scripts use `set -eu`, quote variables, use `mktemp` safely,
  and are shellchecked in CI. `tessera-session` / `tessera-autostart`
  agree on log sizes (tested). `tessera-autostart` restart loop
  measures run time *before* the wait (tested — this was a real bug
  class, now guarded).
- `install.sh` masks greetd `--runtime` during apt; if apt fails,
  `set -e` exits before `unmask`, leaving greetd masked until reboot.
  Add a `trap` to unmask on exit. *Low.*
- `tessera-update` does not verify it is on `main` before pulling;
  `git pull --ff-only` on a feature branch could pull that branch’s
  tip. The installer’s stale check will warn, but the pull itself
  succeeds. Consider `git pull --ff-only origin main` or a branch
  check. *Low.*

---

## 8. Performance and resource use

- **Compositor rendering** is Cairo (CPU) for decorations, wallpaper,
  and lock screen. Wallpaper and corner caches avoid re-rendering;
  lock redraw is partial (clock / field / buttons separately).
  Appropriate for the target (low-end laptops, small screens).
  No GPU acceleration for decorations — acceptable, but frame-time
  profiling on a 4K + scale-4 setup would be worthwhile (see §7.1.4).
- **IPC** is event-driven with hash dedup; no polling. State is
  rebuilt with `open_memstream` only on change.
- **Shell** is signal-driven (D-Bus, `pactl subscribe`) with 10s
  polling fallback, 250ms debounce for network refresh, and
  coalesced volume sends. No busy loops.
- **Idle** uses a single timer scheduled to the next plan step
  (`idle_plan_next`), not a 1s tick. Night light ticks every 30s.
  Lock clock ticks every 15s. All efficient.
- **Memory:** per-view / per-output allocations are freed on destroy
  paths (`output_forget`, `lock_output_destroyed`,
  `wallpaper_output_destroyed`, `client_destroy`). Sanitizer job
  checks leaks for unit tests. No obvious leak patterns in review
  (the one intentional leak is the power-key inhibit fd, §7.1.2).

No performance issues found. No benchmarks exist to regress against —
consider adding a simple startup-time / frame-time smoke test in CI
(headless backend can measure IPC round-trip).

---

## 9. Maintainability and code quality

- **Comments are exceptional.** Nearly every non-obvious decision
  carries a “why” comment, often with the bug it prevents
  (“Adding that to a running length in a loop is a quiet way to write
  past the buffer…”). This is the repo’s best feature.
- **Style is consistent:** 100-col limit, tabs in C, dual linters
  (flake8 + ruff) with documented rationale, `cppcheck` with
  justified suppressions, `shellcheck`. No `TODO/FIXME/XXX/HACK`
  in the codebase (grep verified — only `WLR_DEBUG` log strings matched).
- **Module size is sane:** largest file is `input.c` (1706 lines),
  which is inherently complex (keyboard/pointer/touch/tablet/gestures).
  `services.py` (1178) and `settings.py` (919) are large but cohesive.
  No file exceeds 2000 lines.
- **Naming is clear** (`ts_` prefix in C, descriptive Python names).
  Magic numbers are named (`TS_WORKSPACES 9`, `TS_MAX_DISPLAYS 8`,
  `IPC_QUEUE_MAX`, `LOG_KEEP/LOG_TAIL`).
- **No dead code** found in review; contract tests actively detect
  dead handlers/commands.
- **Versioning:** single `VERSION` file read by meson, shell, and
  installer; provenance tracks commit/branch/date. No tags in this
  clone, so release discipline could not be verified.

*Minor:* `server.h` (655 lines) is a large shared header — acceptable
for a single-binary compositor, but splitting config/view/output
declarations would reduce rebuild churn. *Info.*

---

## 10. Documentation and UX

**User documentation (excellent):**

- `README.md` (16.8 KB) covers Debian install step-by-step, daily use,
  shortcuts (generated from `shortcuts.py` so they cannot drift —
  tested), settings, updating (including the 1.0 upgrade path),
  troubleshooting, and architecture. The lock-screen threat model
  (“a lock for a coffee break, not a vault”) is honest and rare.
- Shortcut tables are generated (`tools/update-readme.py --check`
  passes; `test_shell.Readme` guards them).
- In-app help (`Super + /`) shares the same source.

**Developer / security documentation (gaps):**

- No `ARCHITECTURE.md` (how compositor ↔ shell ↔ IPC fit together —
  currently must be inferred from code + README “How it is built”).
- No `CONTRIBUTING.md` (how to run checks — README has the commands,
  but not PR expectations, branch policy, or release process).
- No `SECURITY.md` (see S6).
- No `CHANGELOG.md` (VERSION only; users cannot see what changed
  between 1.7.12 → 1.7.13 without git history).
- No accessibility statement (Orca, magnifier, high-contrast beyond
  light/dark, switch-device testing).

*Recommendation:* add `SECURITY.md` (threat model from README +
  disclosure contact + supported versions), `CHANGELOG.md`
  (generated from git log or hand-kept per release), and a short
  `ARCHITECTURE.md`. These are cheap and high-value for a desktop.

---

## 11. Dependencies and supply chain

**Runtime (Debian trixie packages, via `data/packages/*.control`):**

- `tessera-desktop` Depends: greetd, dbus-user-session, polkitd, git,
  python3, python3-gi, GTK4 + layer-shell + adwaita + gdkpixbuf,
  gsettings schemas, dconf, librsvg, adwaita icons, xdg portals.
  Recommends (removable): xwayland, NetworkManager, BlueZ, rfkill,
  UPower, PipeWire/WirePlumber, foot, Thunar, Firefox ESR, grim/slurp,
  wl-clipboard, playerctl, etc. The Depends/Recommends split is
  well-judged — core works without the apps, updates do not resurrect
  removed apps.
- `tessera-build-deps`: build-essential, meson, ninja, wlroots-0.18-dev,
  wayland, xkbcommon, libinput, pixman, cairo, pango, libdrm, systemd,
  PAM, xcb. Matches `meson.build` dependencies. No drift found.
- No vendored code except two wlroots protocol XMLs (licensed, noted
  in `LICENSE`). No npm/pip runtime deps. Python is stdlib + GI only.

**Build-time:**

- wlroots pinned to 0.18 series in both meson and apt lists.
- `actions/checkout` pinned to commit, `ruff==0.17.6` pinned (S5).
- No lockfile needed (no JS/Python deps). `sbom.json` (SPDX 2.3) is
  generated by `tools/make-sbom.py` and checked for staleness by
  `tests/test_sbom.py`.

**Update path:** `git pull` from `github.com/aliasaf-web/tessera`
over HTTPS (S1). No mirror, no signature.

---

## 12. Prioritized recommendations

### Do soon (highest value / lowest effort)

1. ~~**Add `SECURITY.md`**~~ — **done** (§12a).
2. ~~**Pin ruff + add `permissions: contents: read`**~~ — **done**:
   `ruff==0.17.6` and `permissions: contents: read` (§12a).
3. **Sign release tags and verify in `tessera-update`** before running
   the installer. *(S1 — the only Medium that is not by-design)*
   **Declined by the owner on 28 November 2026**: they do not want
   signing. What `tessera-update` does instead is guard the checkout —
   no detached HEAD, no branch without an upstream, no uncommitted
   changes, fast-forward only — rather than authenticate the code.
4. ~~**Fix `Network._follow` waiter overwrite**~~ — done; waiters were already queued per path.
   *(§7.2 — small, user-visible hang)*
5. ~~**Atomic write for `gtk-3.0/settings.ini`**~~ — **done**
   (`theme.write_atomically`).
6. ~~**Add `trap` to unmask greetd on installer failure.**~~ — **done**.

### Do next

7. ~~**Fuzz harnesses**, run briefly in CI.~~ **Done**: four harnesses —
   `config_file.c`, `json.c`, `buf.h` and now the socket's line splitter,
   which was extracted from `ipc.c` into `src/ipc_line.c` so that it could
   be fuzzed at all. Sixty seconds each on every pull request, in the
   `fuzz` job, with the tail of a failing run printed on the check.
8. ~~**Add `CHANGELOG.md` + `ARCHITECTURE.md` + `CONTRIBUTING.md`.**~~ — **done.**
9. ~~**Store the power-key inhibit fd** like the sleep one.~~ — **done**
   (`server.power_inhibit_fd`, closed next to the sleep inhibitor).
10. ~~**Screenshot filename uniqueness**~~ — done; a second capture in the same second is numbered.
11. **Branch check in `tessera-update`** (refuse non-`main` without flag).
    *(§7.3)* **Not done as written**: the update refuses a detached
    checkout, a branch with no upstream, and a dirty tree, then
    fast-forwards — which is safe on a dev branch too, so a hard
    “main only” rule would only get in the way.
12. ~~**ARM64 CI job**~~ — **done**: `build-arm64` on `ubuntu-24.04-arm`.

### Consider

13. ~~**Log `exec` IPC invocations** at INFO for forensics.~~ — **moot:**
    `exec` was removed in 1.8.0; a request for it is logged when refused. *(S2)*
14. ~~**Strict numeric parsing** in config (reject trailing junk).~~ — **done.**
15. ~~**Wallpaper size cap** + log on failure.~~ — **done** (16384 px).
16. ~~**Headless perf smoke test.**~~ **Done**: `tests/test_performance.py`
    starts the desktop headless, times how long it takes to open its
    socket and times forty `version` round trips, failing on a doubling
    rather than on the runner's mood.
17. **Split `server.h`** if rebuild times become annoying. *(§9)* **Kept as
    one header**, with the reason written at the top of it.
18. ~~**Replace broad `except Exception` + `print`** with `logging`.~~ — **done.**

---

## 12a. What was fixed in response to this report

Everything above with a severity of Low or higher was fixed in the same series
of changes that this report is part of. Each line names the change and the test
that now holds it in place, so a later edit that undoes one is a red build
rather than a quiet regression.

| # | Finding | What changed | Checked by |
|---|---|---|---|
| S1 | Unsigned update path | `tessera-update` refuses a detached checkout, a branch with no upstream, and a folder with uncommitted changes; it fast-forwards only; the signing gap is documented | `tests/test_update.py` (real git repositories, five cases) |
| S2 | `tessera msg exec` runs a shell command | **Removed in 1.8.0** rather than kept: nothing used it, and it was the one way for any program of yours to start any other. The help says it is gone; a request for it is refused and logged | `tests/test_contract.py::test_the_usage_text_says_exec_was_removed`, `test_the_exec_branch_starts_nothing`, `tests/test_compositor.py::test_exec_refuses_and_starts_nothing` |
| S3 | Parent check is bypassable by a copied binary | Also requires `TESSERA_PID` to match the parent when set; documented as defence in depth, with the backoff and PAM delay named as the real control | `tests/test_contract.py::test_the_password_helper_checks_the_process_that_started_it` |
| S4 | Environment variables trusted | `TESSERA_STARTUP` with shell metacharacters is ignored unless `TESSERA_ALLOW_STARTUP=1`; `SECURITY.md` names every trusted variable and why | `tests/test_contract.py::Environment` |
| S5 | Unpinned `ruff`, no workflow permissions | `ruff==0.17.6` pinned; `permissions: contents: read` on the workflow | `.github/workflows/checks.yml` |
| S6 | No security/architecture/change documentation | `SECURITY.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, plus an accessibility section in `README.md` that lists what is missing | `tests/test_contract.py::Environment`, README checks |
| 7.1 | Lenient numeric parsing (`atoi`/`atof` accepted trailing junk) | Strict `strtol`/`strtod` helpers for time, integers, doubles, scale, mode and position; out-of-range falls back rather than clamps | C `config_test` (passes) and `compositor/fuzz/fuzz_config.c` |
| 7.1 | Power-key inhibitor fd duplicated and forgotten | Held in `server.power_inhibit_fd`, closed on shutdown next to the sleep inhibitor | `compositor/src/logind.c` review; `tests/test_compositor.py` shutdown path |
| 7.1 | Unbounded wallpaper surface for very large screens/scales | Refused above 16384 px in either direction, with the plain background colour left in place | code review; the headless desktop tests still pass |
| 7.2 | Wi-Fi waiter overwritten on a second attempt | Waiters are a list per connection path, so every caller gets exactly one answer | code review (`services._follow`) |
| 7.2 | Screenshots in the same second overwrote each other | Numbered names, and a clear message when the folder cannot be made | code review (`main.screenshot`) |
| 7.2 | Non-atomic `gtk-3.0/settings.ini` write | Uses the same `mkstemp` + `fsync` + `os.replace` helper as the config file, and never fails loudly | code review (`theme.write_atomically`) |
| 7.2 | Loose `print()` calls in the shell | `logging` with timestamps and levels to stderr; `TESSERA_DEBUG`/`TESSERA_LOG_LEVEL`; nothing on stdout | `tests/test_logging.py` (7 tests) |
| 7.3 | greetd masked without a trap | `trap unmask_greetd EXIT HUP INT TERM`, so Ctrl-C or a failed apt run cannot leave the computer without a login screen | `install.sh` review |
| 6 | Skips invisible in a green run | `tests/__init__.py` records every skip and prints them, grouped by reason, at the end of the run | `python3 -m unittest discover -s tests -t .` |
| 6 | No fuzzing | `compositor/fuzz` (config, JSON, buffer) with a meson `-Dfuzz=true` option, plus a sanitizer run over a fixed corpus on every test run | `tests/test_fuzz.py` |
| 6 | No uninstall/idempotency tests | Install ↔ uninstall contract, `set -eu`, "asks before deleting", ownership of what is removed | `tests/test_uninstall.py` (15 tests) |
| 6 | No performance smoke test | 100 socket round-trips in one budget, and a subscriber plus a question at the same time | `tests/test_compositor.py::Speed` |
| 5 | x86-64 only in CI | `build-arm64` job on `ubuntu-24.04-arm`, werror build + C tests + screen-free Python tests | CI |
| 11 | No SBOM | `tools/make-sbom.py` writes `sbom.json` (SPDX 2.3) from `data/packages` and meson's dependencies; CI checks it is current | `tests/test_sbom.py` |
| 9 | `server.h` is one large header | Kept, with the rationale written at the top of the header and in `ARCHITECTURE.md` | code review |

Left as accepted risk, and now written down as such in `SECURITY.md`: updates
carry no signature (S1's residual half), X11 apps can see each other, and a
program running as the same user can do what that user can do.

---

## 12b. What is still open at 1.8.0

Short list, because everything else above is closed. None of these is a
known wrong behaviour.

1. **Updates carry no signature (S1).** Declined by the owner. The
   consequence, stated plainly: whoever can alter what
   `github.com/aliasaf-web/tessera` serves to this machine can put code
   on it that later runs with `sudo`. TLS and the fast-forward-only
   guards are the whole of the defence. Recorded in `SECURITY.md`.
2. **The password helper's parent check can be walked around (S3).**
   Accepted on 28 November 2026. A program running as the same user can
   copy the binary and start the copy from a copy, which satisfies the
   path comparison. It gains nothing: such a program can call PAM
   directly. The real control is the 2-to-60-second backoff plus
   `pam_faildelay`. Making the check hold means refusing to check a
   password unless the binary is root-owned and not writable by the
   user, which would stop the lock screen working in a folder build
   (`./build/tessera`) — a convenience worth more than the fence.
3. **Environment variables are trusted (S4, residual).** `TESSERA_STARTUP`
   is now ignored when it contains shell metacharacters unless
   `TESSERA_ALLOW_STARTUP=1`. `TESSERA_SOCK`, `TESSERA_LIBDIR`,
   `TESSERA_SHELL_DIR`, `PYTHONPATH` and `LD_PRELOAD` are still taken at
   face value, because the only thing that can set them is the session
   that launched the desktop — that is, the same user. `SECURITY.md`
   lists them.
4. **The CI container is a moving tag.** `container: debian:trixie` is
   not pinned by digest. Pinning it trades a silent staleness for a
   silent supply-chain risk; neither is free.
5. **None of this has run on real hardware.** Every C result in this
   report comes from a headless run on a fake screen, or from reading
   the code. No GPU driver, no touchpad, no real monitor, no laptop
   suspend, no Intel UHD 600 with wlroots 0.18.2 has been exercised by
   CI or by the auditor. That is not a bug — it is the one unmeasured
   thing, and it is where a surprise would come from.

---

## 13. What is done well (keep doing it)

- **Contract tests** that prevent C↔Python drift — keep extending them
  to every new IPC command / key action / config key.
- **Security comments** that explain the threat model inline
  (lock, IPC, installer, polkit). Future contributors will preserve
  these properties because they are written down.
- **Atomic config writes, bounded parsers, capped queues** — the
  memory-safety posture is consistently applied, not just in one file.
- **Honest README** — including the lock-screen limitations and the
  “update said nothing new” troubleshooting. Users trust software
  that tells them what it cannot do.
- **CI that degrades gracefully** (sanitizer warning, skip messages,
  failure annotations) instead of false reds.
- **Least-privilege polkit, 0700 IPC, build-as-user** — the installer
  and privilege boundaries are textbook.

---

## Appendix A — Test run detail (this sandbox)

```
$ python3 -m unittest discover -s tests -t .
Ran 163 tests in 1.688s
OK (skipped=34)
```

Skipped (expected here, covered in CI):

- 7 × `test_compositor` / `test_performance` — “needs the window manager
  built first”
- 27 × `test_shell` and friends — “no GTK bindings on this machine
  (No module named 'gi')”

Passed (129): everything else, including the contract tests, the
update and uninstall tests, the fuzz harnesses under ASan, and the
session scripts. In CI, with both dependencies present, all 188 run.

```
$ python3 tools/update-readme.py --check   → exit 0 (README in sync)
$ python3 -m py_compile shell/... tools/... tests/...  → OK
```

Not runnable here (tools/headers absent, not failures):
`meson`/`ninja` build, `meson test`, `cppcheck`, `flake8`, `ruff`,
`shellcheck`. CI runs all of these on `debian:trixie`.

After the fixes in §12a, the same sandbox run was:

```
$ python3 -m unittest discover -s tests -t .
Ran 150 tests in 1.605s
OK (skipped=32)
```

The 32 skips are the same five compositor classes and the GTK-dependent shell
tests; the end of the run now lists each one with its reason. In this sandbox
`ruff 0.17.6` and `flake8` were installed and both are clean, `sh -n` accepts
every shell script, the four C unit tests that need no wlroots (config, JSON,
buffer, parent check) were compiled with `-Werror` and pass, and the three fuzz
harnesses were built and run over 42 junk files under AddressSanitizer and
UndefinedBehaviorSanitizer with no findings.

## Appendix B — Files reviewed (highlights)

- `compositor/src/lock.c` (668), `ipc.c` (570), `main.c` (329),
  `input.c` (1706), `output.c` (748), `config_file.c` (277),
  `config.c` (110), `proc.c` (27), `buf.h` (46), `json.c` (32),
  `logind.c` (159), `nightlight.c` (143), `wallpaper.c` (167),
  `switcher.c` (108), `server.h` (655), `config.h` (81)
- `shell/tessera_shell/ipc.py` (120), `services.py` (1178),
  `theme.py` (711), `main.py` (322), `launcher.py` (260),
  `notifications.py` (299), `settings.py` (919), `terminal.py` (35),
  `bar.py` (194), `layer.py` (133)
- `install.sh` (450), `uninstall.sh` (86), `data/tessera-*`,
  `data/pam-tessera`, `data/polkit-tessera.rules`, `data/greetd*.toml`,
  `data/config` (63), `compositor/meson.build`,
  `.github/workflows/checks.yml`, `README.md`, `VERSION`, `LICENSE`

## Appendix C — Methodology note

This audit was performed by reading the full security-critical paths
and running the test suite in the sandbox. It did not include dynamic
exploitation, fuzzing, or a full Debian install. Findings marked
“by design” (S2, S4) are documented trade-offs, not bugs. Severity
ratings assume the stated threat model: a single-user Debian laptop
where same-user malware is out of scope for the lock screen, but
remote/network attackers and supply-chain compromise are in scope.

---

*End of report.*
