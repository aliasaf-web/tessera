# Changelog

What changed in each version, newest first, in the shape
[Keep a Changelog](https://keepachangelog.com/) uses: **Added**, **Changed**,
**Fixed**, **Security**. The changes are the ones a person using Tessera would
notice, or would want to know about; the commit history has the rest.

Versions before this file existed are described by their release notes in the
git history (`git log --oneline`).

## Unreleased

### Added

- **A bell on the bar shows when you have notifications you have not looked
  at.** Hover over it to see how many. It goes away when you open quick
  settings, where the notes are listed. When Do not disturb is on, a crossed
  bell takes its place, so you can tell why nothing is popping up.
- **The installer warns about network files that can get in the way of Wi-Fi.**
  If `/etc/network/interfaces.d/` holds a file that defines a network
  interface, it says which one, because such a file may stop NetworkManager
  from managing that interface.
- **Scroll speed is a setting now.** `scroll_speed` multiplies mouse-wheel
  and touchpad scrolling (1 is normal, 0.4 is slower), in the config file
  and as a slider in Settings → Touchpad. Slowing the wheel used to mean
  editing `input.c` by hand — which then stopped Update from running.
- **Settings → About can show what is new.** A "What is new" button there
  opens the newest section of the changelog in plain words, from the
  `CHANGELOG.md` the installer now puts beside `VERSION`.
- **Quick settings has a Keep awake button.** While it is on, the screen
  does not turn off and the computer does not lock — for reading,
  watching or presenting. Turn it off when you are done; the usual
  waiting times then count from that moment.
- **Settings → Keyboard can choose a variant.** Under the layout there is
  now a Variant list (Default, International, Dvorak and the rest the
  system knows). Changing the layout puts the variant back to Default,
  since a variant belongs to one layout.
- **The launcher remembers what you copied.** Under the apps there is a
  Recent copies list: click one (or search for it and press Enter) to
  put it back on the clipboard. Only text is kept, at most fifty
  copies, in a private file on this computer — and the list is empty
  until you copy something.
- **The battery warns twice on the way down.** At 20% a gentle note
  says the battery is getting low (and about how long is left), and
  the urgent one at 10% is unchanged. Each is shown once per
  discharge, and only while running down.

### Changed

- Cairn, a separate agent app that Tessera did not use or install, is no
  longer part of this repository.
- The help screen is titled "Keyboard shortcuts" after the first time.
- Log out, Restart and Shut down ask "Really …?" in quick settings, as the
  app launcher does.
- **Tessera installs no apps.** A browser, file manager, text editor, picture
  and video viewers are no longer added; only what the computer needs, and one
  terminal. On an existing computer the apps stay, but `apt autoremove` will
  offer to remove them.
- **A download that fails during an install or an update is tried again**, up to
  three times, so a short break in the connection no longer stops it half way.
- **The installer builds the compositor the way the tests do.** It used
  `release` while CI ran the default `debugoptimized`, so the desktop in
  the field was a build no test had ever run, and without the debug
  information a crash report needs. An update moves an existing build
  folder across to match.
- **Buttons no longer wait for the desktop.** Commands from the bar,
  quick settings, the launcher, Settings and the switcher now go through
  `ipc.send_async`: the wait happens on a side thread and any answer
  arrives back on the interface thread, so a slow or stuck desktop
  cannot freeze the bar for a second. The one reply still waited for is
  the Displays page's list of screens, because the page is built from it.

### Fixed

- **Super+E opens your default file manager** when the one set for it is not
  installed.
- A locked screen no longer reports the focused window's title over the
  control socket.
- A screen position too large to be real in the settings file is ignored.
- **Hovering over sound, battery or Bluetooth on the bar shows that item**,
  not the date.
- **Hover labels have a solid background**, so window edges no longer show
  through them.
- **Super+B and Super+E say so when there is no browser or file manager**,
  instead of doing nothing.
- **The microphone key shows whether the microphone is now on or off.**
- **A notification no longer disappears while the pointer is on it.**
- The speaker button in quick settings reads Unmute while sound is muted.
- **"Enhanced Open" Wi-Fi can be joined.** These networks, common in newer
  public hotspots, have no password, but the desktop asked for one and then
  failed to connect.

- **A window that is hidden and shown again is no longer still full screen or
  maximized.**
- **A dialog opened by a window on another screen is drawn where it belongs.**

- **Sleep from the lock screen locks before the computer sleeps.** The desktop
  only heard about the sleep after waking up, and the sleeps after that one
  were not held back for the lock screen either.
- **Windows are no longer lost when the only screen changes**, for example
  when a laptop using just an external screen is unplugged from it.
- **Windows from an unplugged screen appear on the one that is left**, instead
  of staying hidden on a workspace number that was not being shown.

- **Taking a screenshot with Do not disturb on no longer ends in an error.**
  The "Screenshot saved" note tried to attach its Open button to a pop-up that
  Do not disturb had kept off the screen. The note is still kept in the
  notification history, as before.
- **A program that gives a broken icon address no longer loses its
  notification.** The note now shows without an icon.
- **The `gaps` setting means the same thing on both sides of the socket.**
  Unset, empty, not a number and negative all follow `layout_size` now,
  in the window manager and the shell alike; before, the bar's margins
  could disagree with the windows when `gaps` was negative.
- **A settings line too long to read is skipped whole, not read in two
  parts.** The tail of an over-long line could previously be taken for a
  setting of its own.
- **`tessera msg` says when the socket path is too long** instead of
  doing nothing and saying nothing.
- **The shell reconnects by itself if the desktop restarts while it is
  reconnecting.** It used to be able to stay disconnected, with the bar
  frozen, until the shell was restarted by hand.
- **An update fixes a stray file that belongs to someone else instead of
  stopping.** One build log written with root rights inside your own
  Tessera folder made the checker's plain repair fail, and the update
  ended by asking you to run `sudo chown` by hand. Those few files are
  now taken back with the sudo the installer already asked for, and the
  update carries on. A folder that itself belongs to someone else is
  still refused.

## 1.8.0 (29 November 2026)

### Removed

- **`tessera msg exec CMD` no longer exists.** It ran any command, as you, at
  the request of any program running as you — which includes a program you had
  deliberately confined with a sandbox, the one case where that is a real
  escape rather than a roundabout way of doing what you could already do.
  Nothing in Tessera used it: the terminal, files and browser keys run the
  commands named in `tessera.conf`, and the bar uses the socket for windows,
  workspaces, the lock and the settings. Asking for it now answers with the
  reason and what to do instead, and starts nothing.

### Changed

- The `tessera msg` help no longer offers `exec` as a command; it says it was
  removed and what replaced it.

## 1.7.17 (28 November 2026)

### Fixed

- A program opened while another one was fullscreen used to appear behind it:
  invisible, out of reach of the mouse, and with the keyboard - so the
  fullscreen program stopped hearing the key that leaves full screen. That is
  why leaving full screen only sometimes worked, and why it looked like the
  desktop was deciding at random. A new window now takes the screen out of full
  screen first. A dialog opened *by* a fullscreen program is a part of that
  program, and is drawn above it rather than hidden behind it.
- After logging out and logging in again the desktop could come up as a
  wallpaper with no bar and no launcher, staying that way until the next
  reboot. The bar reconnected to a window manager that had ended, forever, so a
  bar outlived its desktop and kept the application name `org.tessera.Shell`.
  The bar started by the next login found that name taken, handed its request to
  the process with no screen, and quit - and every attempt after it did the
  same. The bar now leaves with its desktop, and a control socket that stops
  answering is treated as the end of the desktop rather than a pause in it.

## 1.7.16 (28 November 2026)

### Changed

- Rebuilds are cached. The package that brings the build tools now includes
  `ccache`, so compiling the window manager a second time reuses the files the
  first build produced instead of compiling all of them again. That is the wait
  between clicking Update and using the new version: a fresh clone, a build
  folder that had to be thrown away, or coming back to a branch you built
  before all become mostly reading files back. The installer says which case it
  is in, so the speed-up is visible rather than assumed.
- A build folder made before `ccache` was installed is reconfigured to use it;
  before, Meson had already decided, so installing the cache made no difference
  to an existing install.

## 1.7.15 (28 November 2026)

### Fixed

- The Update button stopped with "Could not find the Tessera folder (looked in
  …)", which named a path and nothing else. That happens when the copy of the
  code the desktop was installed from has been moved or deleted - the desktop
  itself is fine, and nothing can be updated without a copy. The message now
  says that, names the folder it was installed from, and gives the two commands
  that put a copy back. `README.md` has the same instructions under "If
  something goes wrong".

## 1.7.14 (28 November 2026)

A full audit of the desktop, and the fixes it asked for.

### Security

- `tessera-update` now refuses to update a checkout that is not on a branch,
  that is not following a remote branch, or that has local changes, and says
  why instead of half-updating.
- `TESSERA_STARTUP` is ignored when it contains shell metacharacters unless
  `TESSERA_ALLOW_STARTUP=1` is set as well.
- The password helper now also checks that it was started by the desktop's own
  process (`TESSERA_PID`), on top of the executable check. It is defence in
  depth; the real protection against guessing remains the backoff and PAM's
  failure delay.
- `tessera msg exec` says in its usage text that it runs a command as you, and
  logs each command it runs, so a surprising one can be found afterwards.
- The changes workflow now asks for read-only permission on the repository,
  and pins the version of `ruff` it installs.
- `SECURITY.md` documents what is defended, what is deliberate, and what is
  accepted risk.

### Added

- `ARCHITECTURE.md` (how the pieces fit together), `CONTRIBUTING.md` (how to
  change them safely), `CHANGELOG.md` (this file), and `SECURITY.md`.
- `compositor/fuzz`: libFuzzer harnesses for the config parser, the JSON writer
  and the text buffer builder, plus a sanitizer run over a fixed pile of junk in
  every test run.
- `tools/make-sbom.py` writes a machine-readable list of what the desktop
  depends on.
- An ARM64 build job in CI, so the desktop is known to compile on both
  architectures Debian ships.
- A skip summary at the end of a test run: the tests that could not run say so
  in one place, with reasons, instead of scrolling past.
- Tests for `uninstall.sh`'s list of installed files, for the shell's logging
  setup, and a timing check on the control socket.
- A short accessibility section in `README.md`.

### Changed

- The shell logs through Python's `logging` instead of `print()`, with
  timestamps and levels, to stderr (the session's journal). `TESSERA_DEBUG=1`
  or `TESSERA_LOG_LEVEL=debug` turns on the chatty level.
- The config parser reads numbers strictly: `scale = 1.5x` is now a warning
  and the default is kept, rather than silently becoming 1.5.
- The end of a test run lists everything that was skipped, and why.
- The installer puts the greetd mask back on every way out, including Ctrl-C.

### Fixed

- The power-key inhibitor's file descriptor is now kept in the server struct
  and closed on exit, instead of being duplicated and forgotten.
- The wallpaper surface is refused (and a plain colour used) for screens that
  would ask Cairo for an absurdly large surface.
- Two screenshots in the same second no longer overwrite each other.
- `~/.config/gtk-3.0/settings.ini` is written atomically, like every other
  file the shell touches.
- A second Wi-Fi connection attempt no longer replaces the first one's waiter:
  every attempt gets an answer, so the panel cannot sit at "Connecting…".
- A keyboard config line with leading spaces is read like the main config file.

## 1.7.13

The version this changelog starts at. See `git log` for what came before.
