# Security

Tessera is a desktop that runs inside your own login session. Nothing it does
is meant to give one account power over another: it does not run as root, it
does not have a setuid helper, and the programs it starts run as you. This page
says what it does to keep that true, what it deliberately does not protect
against, and how to report a problem.

## Reporting a problem

Please open a private report with GitHub's **Security › Report a vulnerability**
button on the repository rather than a public issue. Useful things to include:
the version (**Settings › About** shows the commit), what you did, and what
happened. If you would rather not use GitHub, say so in an issue without
details and a way to reach you will be arranged.

There is no bug bounty. Fixes go to `main` and reach people through
`tessera-update`.

## What it defends

The window manager is the part that could go wrong for someone else, so most
of this is about `compositor/`.

| Area | What is done |
|---|---|
| Screen locking | When locked, the desktop hides the session: the scene holding windows is not drawn, and clients are not allowed to see the screen or the session's data. Screen capture (`wlr-screencopy`), DMA-BUF export, `wlr-data-control` and output management are removed from the protocol registry for the whole locked period, so a program started before the lock cannot screenshot the lock screen or steal the clipboard. |
| The password | Checked by PAM, in a short-lived child process (`tessera --auth-helper`), never in the compositor itself. The password is read from the control socket, passed over a pipe, and wiped with `explicit_bzero` afterwards. PAM is configured (`data/pam-tessera`) with `pam_faildelay`, so a wrong password takes 3 seconds even if the guesser is very fast. |
| Guessing | The lock screen backs off: after each wrong password it refuses to try again for a while, doubling from 2 seconds up to 60, and a check that has not answered in 30 seconds is killed. Nothing about the account or the password is logged. |
| The password helper | It refuses to run unless its parent process is the same program (see `proc.c`), which stops another program in the session from asking it to check passwords quietly. This is defence in depth, not a wall: a program running as you can copy the binary. The backoff and PAM's delay are what make guessing slow. |
| The control socket | `$XDG_RUNTIME_DIR/tessera-$WAYLAND_DISPLAY.sock`, inside the folder logind makes for this account with mode 0700, and created with a umask that leaves it 0600. Only your account can reach it. Requests are one line of at most 1024 bytes; replies and events are one JSON object per line, escaped by `json_escape`. |
| Memory safety | C is built with stack protection, `_FORTIFY_SOURCE=2`, and a full RELRO/NOW link. Every string is bounded (`snprintf`, `fgets` with a size, `buf_append`), the config parser and the JSON reader are covered by tests, and CI runs the tests again under AddressSanitizer and UndefinedBehaviorSanitizer. |
| Memory safety | The shell never builds a shell command: every program it starts is an argument list, so a file name or a Wi-Fi name with `;` in it is a name, not a second command. |
| Updates | `tessera-update` only fast-forwards the branch that is already checked out, only when it follows a remote branch and has no local changes, and the download is HTTPS from the project's repository. See *Residual risks* for what that does not cover. |
| The installer | It refuses to run as root, refuses a checkout that other accounts can write to (or fixes the permissions first), and builds as you, using `sudo` only to copy the finished files into place. |

## Deliberate design choices

Some things look like holes until you know why they are there.

**`tessera msg exec` was removed in 1.8.0.** It ran any command with `/bin/sh`,
as the logged-in user. The argument for keeping it was that the socket is only
reachable by that user, so it granted nothing extra — but "that user" includes a
program the person had deliberately confined, such as a sandboxed package: such
a program can talk to a socket owned by its own account, so it could ask the
desktop to run what its sandbox refused it. Nothing in Tessera used the command:
the terminal, files and browser keys run the commands named in `tessera.conf`,
and the bar talks to the socket for windows, workspaces, the lock and the
settings. A message that starts an arbitrary program is a hole worth closing
even when nothing falls through it.

The socket still accepts a fixed list of commands, still refuses everything but
`state`, `outputs`, `version` and `subscribe` while the screen is locked, and is
still reachable only by the account that owns the session. What it can no longer
do is start a program.

**Environment variables are trusted.** `TESSERA_STARTUP` says what to start
after the desktop comes up; `TESSERA_SOCK` says where the control socket is;
the session script sets `LD_PRELOAD` and `PYTHONPATH` so the GTK 4 shell can
load `gtk4-layer-shell`. All of these are set by the session that starts
Tessera, which means the account itself. A program that can set them can
already run programs as you, so they cannot be used to gain anything. What they
can do is surprise a person, so: `TESSERA_STARTUP` with shell metacharacters in
it is ignored unless `TESSERA_ALLOW_STARTUP=1` is also set, the shell removes
`LD_PRELOAD`/`PYTHONPATH` from the environment of every app it opens, and the
socket path falls back to `TESSERA_SOCK` only when the runtime folder has no
socket of ours in it.

**The compositor is one binary with one header.** `compositor/src/server.h`
holds every module's shared types. Splitting it would change nothing a user can
see, and this way the whole data model is readable in one file. See
`ARCHITECTURE.md`.

## Residual risks

These are known and accepted, not forgotten.

- **Updates are not signed.** They come over HTTPS from GitHub, and
  `tessera-update` no longer pulls into a folder that is on an unexpected
  branch or has local changes, but the commits themselves carry no signature:
  someone who could take over the GitHub repository, or the DNS and certificate
  chain in front of it, could send code that runs as you. Checking by hand is
  `cd ~/tessera && git log -1 --show-signature`. Pinning releases to signed tags
  is the plan; it needs the project's releases to be signed first.
- **X11 apps can see each other.** Xwayland has no per-window isolation, so an
  X11 program can read another X11 program's windows and keys. Wayland-native
  programs are isolated. Use Wayland-native apps where it matters.
- **A program running as you can do what you can do.** It can call the control
  socket, read `~/.config/tessera`, and copy Tessera's binary. The lock screen
  keeps such a program from *seeing the session while it is locked*, which is
  the part that matters, but it cannot keep it out of your account.
- **Physical access.** Someone at the keyboard can try passwords, slowly,
  because of the backoff. Disk encryption is what protects the files.
- **The first version you install.** That download is only as trustworthy as
  the network it came over; nothing before that can vouch for it.

## What the shell does with your data

- Passwords go to NetworkManager and PAM over D-Bus and pipes. They are not
  written to disk by Tessera, not put on a command line, and not logged.
- Settings live in `~/.config/tessera/config` and `/etc/tessera/config`, both
  plain files you can read.
- The default list of what the desktop needs is in `data/packages`; removing a
  recommended app keeps it removed.

## Supported versions

The newest release and `main` get fixes. Older versions are not patched: run
`tessera-update`.
