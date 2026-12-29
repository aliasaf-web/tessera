# How Tessera is put together

This is the map for someone changing the code: what runs, what talks to what,
and where to look first. It does not repeat the user-facing description in
`README.md`; it explains the shape behind it.

## Two processes, one session

```
                 greetd (login screen)
                        │  starts data/tessera-session with your account
                        ▼
        ┌──────────── tessera-session ────────────┐
        │  sets the environment and starts:       │
        │    tessera             (window manager) │
        └────────────────┬────────────────────────┘
                         │ runs once, when it is up
                         ▼
                    tessera-autostart
                    ├── tessera-shell, re-run if it dies  (bar and apps)
                    ├── the polkit agent                  (password prompts)
                    └── dbus-update-activation-environment

   tessera  ── controls windows, input, screens, lock ──►  Wayland clients
      │
      │  control socket: $XDG_RUNTIME_DIR/tessera-$WAYLAND_DISPLAY.sock
      │  (line-based requests in, one JSON object per line out)
      ▲
      │
   tessera-shell (Python, GTK 4)  ──── apps it starts ──► the session
```

The window manager is C with wlroots 0.18. The shell is Python with GTK 4, and
is only a *client* of the window manager: everything it changes about windows
or workspaces goes through the socket, and everything it shows comes from
either the socket or an ordinary desktop service (NetworkManager, UPower,
PipeWire, BlueZ, logind). Nothing in the shell holds a privileged position; if
it crashes, the session keeps running and it is started again
(`data/tessera-autostart`, which waits longer each time a start dies quickly).

## The window manager (`compositor/src`)

| File | What lives there |
|---|---|
| `main.c` | Argument handling (`msg`, `--auth-helper`), start-up order, spawn helper, signal handling, the run loop and the shutdown order |
| `server.h` | The whole shared data model in one header: `ts_server`, `ts_view`, `ts_output`, `ts_layer`, `ts_client`, plus the functions each module offers |
| `input.c` | Keyboard (including the locked-screen path and VT switching), pointer, touch, tablets, gestures, keybindings, focus |
| `view.c` | Toplevels and popups: mapping, tiling, floating, fullscreen, focus and urgency, closing, window rules from the config |
| `layout.c`, `tile_math.h` | The tiling maths, kept pure so `tests/tile_test.c` can call it without a screen |
| `output.c` | Screens, layout and mirroring, DPMS, the output-management protocol, and the screen list the shell draws |
| `deco.c` | Title bars, borders, rounded corners, shadows, all drawn with Cairo |
| `layer.c` | Layer-shell surfaces: the bar, launcher, notifications, OSD, lock screen |
| `lock.c` | The lock screen: session hiding, protocol filtering, the password flow, backoff and timeouts, power buttons |
| `ipc.c` | The control socket: reading requests, writing JSON, the client side (`tessera msg`) |
| `config.c`, `config_file.c` | Reading `/etc/tessera/config` then `~/.config/tessera/config`; strict, bounded parsing of every value |
| `idle.c`, `idle_plan.h`, `idle_test` | Idle timers and the decision of what to do when idle, split out so it can be tested |
| `logind.c` | Sleep and power-key inhibitors over D-Bus |
| `nightlight.c` | Gamma ramps for the night light |
| `wallpaper.c` | The background: a plain colour, a mosaic drawn with Cairo, or a picture, per output |
| `xwayland.c` | Starting Xwayland and managing X11 windows |
| `switcher.c` | Alt+Tab: the choice and the keys stay here, and the shell is sent the list to draw |
| `buf.h`, `json.c` | Bounded string building and JSON escaping |
| `proc.c` | The parent-process check used by the password helper |

Rules that keep this simple to reason about:

- **One process, one thread.** Everything happens on the Wayland event loop.
  No locks, no worker threads; slow work (PAM, spawning) is handed to a child
  process and its answer arrives as a socket event.
- **`server.h` is the contract.** A module's exported functions are declared
  there, next to the struct they work on. Adding a field means adding it in one
  place, and the compiler finds every place that needs it.
- **No hidden allocation.** Objects are created with `calloc`, owned by the
  scene graph or the Wayland object they belong to, and freed in a `destroy`
  handler. CI runs the tests under the sanitisers to keep that true.
- **Pure helpers are in headers or their own file.** `tile_math.h`,
  `idle_plan.h`, `nightlight_math.h` and `json.c` have no wlroots dependency,
  which is why the C tests can check them in milliseconds.

## The control socket

Requests are one line of plain words (`workspace 2`, `focus 17`, `lock`,
`subscribe`). Replies and events are one JSON object per line. The socket is
the only interface between the shell and the window manager, so the words are
a contract: `tests/test_contract.py` reads both the C and the Python and fails
if a command, key action or event name exists on one side only.

Adding a command means touching three places: the handler in `ipc.c`, the
usage text in `ipc_client_main`, and the contract test's list.

## The shell (`shell/tessera_shell`)

| Module | What it does |
|---|---|
| `main.py` | The Gtk.Application, wiring, screenshots, battery and the status area's behaviour |
| `bar.py`, `clock.py` | The bar: workspaces, window title, status icons, clock |
| `launcher.py`, `apps.py` | The app launcher and the list of installed apps |
| `quicksettings.py` | The panel behind the clock: sound, brightness, Wi-Fi, Bluetooth, power |
| `notifications.py` | The notification server (`org.freedesktop.Notifications`) and the pop-ups |
| `osd.py`, `switcher.py` | The volume/brightness pop-up and the window switcher |
| `settings.py` | The Settings app |
| `theme.py` | Colours, the GTK stylesheet, reading and writing the config file |
| `services.py` | Sound, brightness, battery, Wi-Fi, Bluetooth and power, each over D-Bus or a small tool |
| `ipc.py` | The socket client and the event stream |
| `layer.py`, `help.py`, `displays.py`, `terminal.py`, `shortcuts.py`, `log.py` | Layer-shell helpers, the welcome screen, display settings, opening a terminal, the shortcut list, logging |

The shell is not a framework with plugins: each module is a widget group that
`Shell` creates once, listens to the services, and shows or hides. State lives
in `Shell.state` (what the window manager last said) and in the service
objects; widgets read those and never keep their own copy.

## Startup and shutdown order

Start-up, in `main()`: parse arguments, load the config, create the display,
create the backend, set up screens and input, set up the scene, start the
control socket, start the shell, then (if configured) lock the screen before
the session is shown.

Shutdown, in reverse: stop drawing, restore the screens (unblank, undo the
night light), release the logind inhibitors, stop the socket, destroy clients,
destroy the backend, then the scene, cursor, renderer and display. The order
is not decorative: the scene outlives the screens and devices it holds, so
those go first.

## The session and the data files (`data/`)

`tessera-session` is the script greetd runs: it sets the `XDG_*` variables,
rotates the two log files, and starts the window manager, which runs
`tessera-autostart` once. That script starts the loop that runs and re-runs the
bar - whose own wrapper, `tessera-shell`, is what puts `gtk4-layer-shell` into
`LD_PRELOAD` and the Python package on `PYTHONPATH` before handing over - and
tells the session bus and systemd user services about the session.
`tessera-update` updates the checkout and re-runs the installer.
`data/packages/*.control` describe what the desktop needs as two apt packages
so the system, not the installer, tracks it afterwards.

## Testing

Three layers, each answering a different question:

1. **Pure C tests** (`compositor/tests`): tiling maths, config parsing and its
   limits, the JSON writer, the idle plan, the parent check. No screen, no
   wlroots; these run in CI in milliseconds.
2. **Headless desktop tests** (`tests/test_compositor.py`): the real window
   manager on wlroots' headless backend, driven over its socket, with
   `tessera-test-window` mapping an actual window when a test needs one.
3. **Python tests** (`tests/`): the shell's services with stubbed D-Bus, the
   contract between C and Python, the installer's guards, the session scripts,
   the CI reporter, and the README's generated parts.

There is also `compositor/fuzz` for feeding the parsers junk on purpose; see
`CONTRIBUTING.md`.

## Where to change what

| You want to… | Look at |
|---|---|
| Add a keyboard shortcut | `compositor/src/input.c`, `shell/tessera_shell/shortcuts.py`, then `python3 tools/update-readme.py` |
| Change a setting | `compositor/src/config.c` (reading), `config_file.c` (parsing), `data/config` (defaults), `shell/tessera_shell/settings.py` (the window) |
| Add a control command | `ipc.c`, the usage text, `tests/test_contract.py` |
| Change how a window looks | `deco.c` for the frame, `theme.py` for colours |
| Add a status icon | `services.py` for the data, `bar.py` for the button |
| Change the lock screen | `lock.c` and `data/pam-tessera` (read `SECURITY.md` first) |
