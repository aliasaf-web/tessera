#!/bin/sh
# Installs the Tessera desktop on Debian 13 "trixie".
# Run it as your normal user, from inside the tessera folder:   sh install.sh
# "sh install.sh --update" brings an installed Tessera up to date without
# asking any questions (tessera-update runs it after downloading). An update
# never brings back apps you removed or turns back on what you turned off.

set -eu

MODE=install
case "${1:-}" in
"") ;;
--update) MODE=update ;;
*) printf 'Usage: sh install.sh [--update]\n'; exit 2 ;;
esac

cd "$(dirname "$0")"
SRC="$(pwd)"
PREFIX=/usr/local
ME="$(id -un)"
TESSERA_VERSION="$(cat "$SRC/VERSION")"

# Which build this is. The version says what was intended, and nothing about
# whether the folder had it yet - which is exactly the question an update
# leaves unanswered. So the commit, its branch, and the day it went in are
# written next to the version, where Settings > About can show them.
SRC_COMMIT="$(git -C "$SRC" rev-parse --short=7 HEAD 2>/dev/null || true)"
SRC_BRANCH="$(git -C "$SRC" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
SRC_CHANGED=""
if [ -n "$SRC_COMMIT" ] && [ -n "$(git -C "$SRC" status --porcelain 2>/dev/null | head -n1)" ]; then
	SRC_CHANGED="yes"
fi
BUILT_ON="$(date -u +%Y-%m-%d)"

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[33m%s\033[0m\n' "$*"; }
fail() { printf '\n\033[31m%s\033[0m\n\n' "$*"; exit 1; }

# ---------------------------------------------------------------- checks

if [ "$(id -u)" -eq 0 ]; then
	fail "Please run this as your normal user, not as root:  sh install.sh"
fi
if ! command -v sudo >/dev/null 2>&1 || ! sudo -v; then
	fail "This needs 'sudo'. Log in as root (type: su -), then run:
    apt install sudo && adduser $ME sudo
Then log out, log back in as $ME and run this installer again."
fi
# Read in a subshell: /etc/os-release sets variables such as VERSION.
# shellcheck source=/dev/null
CODENAME="$(. /etc/os-release && printf '%s' "${VERSION_CODENAME:-}")"
# shellcheck source=/dev/null
SYSTEM="$(. /etc/os-release && printf '%s' "${PRETTY_NAME:-an unknown system}")"
if [ "$CODENAME" != "trixie" ]; then
	warn "This was made for Debian 13 (trixie); you have $SYSTEM."
	printf 'Continue anyway? [y/N] '
	read -r answer </dev/tty || answer=""
	case "$answer" in y|Y|yes) ;; *) exit 1 ;; esac
fi

# Everything put in place with root rights is read out of this folder, so no
# one but you must be able to change what is in it: otherwise any program
# running as another user could decide what ends up installed on the machine.
# The whole tree, not only the top folder: one file inside it that someone else
# can write is the same hole, because the installer copies files out of it and
# the build reads them.
SRC_OWNER="$(stat -c %U "$SRC")"
if [ "$SRC_OWNER" != "$ME" ] && [ "$SRC_OWNER" != "root" ]; then
	fail "The Tessera folder ($SRC) belongs to $SRC_OWNER, not to $ME.
Take it back first, then run the installer again:
    sudo chown -R $ME $SRC"
fi
# Files and folders only: a symbolic link has no mode of its own worth testing,
# and it is what it points at that gets installed.
open_to_others() {
	find "$SRC" \( -type f -o -type d \) \
		\( -perm /g+w,o+w -o \( ! -user "$ME" ! -user root \) \) -print 2>/dev/null || true
}
MODE_BAD="$(open_to_others)"
if [ -n "$MODE_BAD" ]; then
	# Someone other than you can change what gets installed with root rights.
	# Taking the write bit off is the whole remedy, and this folder is ours to
	# take it off when you own it - so it is done rather than asked about: an
	# update that stops here leaves a person with the version they already had
	# and nothing saying why, which is worse than a quiet fix.
	if [ "$SRC_OWNER" = "$ME" ]; then
		chmod -R go-w "$SRC" 2>/dev/null || true
	else
		sudo chmod -R go-w "$SRC" 2>/dev/null || true
	fi
	MODE_BAD="$(open_to_others)"
	if [ -n "$MODE_BAD" ]; then
		# Taking the write bit off was not enough. The usual reason is one
		# stray file that belongs to someone else - a build log written with
		# root rights will do it - where even a private file still counts
		# against the folder until it is ours, and our own chmod cannot touch
		# it. Those files, and only those, are taken back with the sudo asked
		# for at the start, acting on the files that failed the check rather
		# than on the whole tree. The folder itself belonging to someone else
		# still stops the install above: that is not a stray file, and what is
		# under it is not ours to claim.
		find "$SRC" \( -type f -o -type d \) \
			\( -perm /g+w,o+w -o \( ! -user "$ME" ! -user root \) \) \
			-exec sudo chown "$ME" {} + 2>/dev/null || true
		find "$SRC" \( -type f -o -type d \) \
			\( -perm /g+w,o+w -o \( ! -user "$ME" ! -user root \) \) \
			-exec sudo chmod go-w {} + 2>/dev/null || true
		MODE_BAD="$(open_to_others)"
		if [ -z "$MODE_BAD" ]; then
			warn "  A few files in the Tessera folder belonged to someone else; they are yours now."
		fi
	fi
	if [ -n "$MODE_BAD" ]; then
		fail "Other people can change these files in the Tessera folder ($SRC):
$(printf '%s\n' "$MODE_BAD" | sed -n '1,5s/^/    /p')
Tessera installs from that folder with root rights, so they could decide what
ends up on your machine. This could not be closed off from here. Make the
folder yours alone and run this again:
    sudo chown -R $ME $SRC
    chmod -R go-w $SRC"
	fi
	warn "  The Tessera folder was open to other people's changes; it is yours alone now."
fi

if [ "$MODE" = "update" ]; then
	# The folder not having anything new in it is the one way an update can look
	# like it worked and change nothing, so it is said out loud. Reinstalling the
	# same version is still allowed: it is how a broken install gets repaired.
	# Which build this is gets decided by commit rather than by number, because
	# the number can match while the folder is forty commits along, and can
	# differ between two builds that are the same. The note the last install left
	# is what is compared; the version only stands in for installs from before
	# there was one.
	INSTALLED_VERSION="$(cat "$PREFIX/share/tessera/VERSION" 2>/dev/null || true)"
	INSTALLED_COMMIT="$(sed -n 's/^commit=//p' "$PREFIX/share/tessera/provenance" \
		2>/dev/null || true)"
	STALE=""
	if [ -n "$SRC_COMMIT" ] && [ -n "$INSTALLED_COMMIT" ]; then
		if [ "$SRC_COMMIT" = "$INSTALLED_COMMIT" ]; then
			STALE="yes"
		fi
	elif [ "$INSTALLED_VERSION" = "$TESSERA_VERSION" ]; then
		STALE="yes"
	fi
	if [ "$STALE" = "yes" ]; then
		WHAT="$TESSERA_VERSION"
		if [ -n "$SRC_COMMIT" ]; then
			WHAT="$TESSERA_VERSION at commit $SRC_COMMIT"
		fi
		warn "This folder holds $WHAT, which is what is already installed, so"
		warn "nothing here will change. If you meant to get a newer Tessera, this"
		warn "folder may not be on the branch that has it:"
		warn "    cd $SRC && git status -sb && git log --oneline -1"
		echo
	fi
fi

# Automatic login: asked on a first install; an update keeps the choice.
GREETD_CONFIG=/etc/tessera/greetd.toml
OLD_GETTY=/etc/systemd/system/getty@tty1.service.d/tessera-autologin.conf
if [ "$MODE" = "update" ]; then
	if [ -f "$GREETD_CONFIG" ]; then
		if grep -q '^\[initial_session\]' "$GREETD_CONFIG"; then AUTOLOGIN=yes; else AUTOLOGIN=no; fi
	elif [ -f "$OLD_GETTY" ]; then
		AUTOLOGIN=yes # set up by Tessera 1.0 or 1.1
	else
		AUTOLOGIN=no
	fi
elif [ "${TESSERA_AUTOLOGIN:-ask}" = "ask" ]; then
	AUTOLOGIN=yes
	echo
	echo "When the laptop turns on, Tessera can go straight to its own lock screen,"
	echo "where you type your password. (Otherwise you log in on a text screen first.)"
	printf 'Use the Tessera lock screen as your login screen? [Y/n] '
	read -r answer </dev/tty || answer=""
	case "$answer" in n|N|no) AUTOLOGIN=no ;; esac
else
	AUTOLOGIN="$TESSERA_AUTOLOGIN"
fi

# -------------------------------------------------------------- packages

say "Installing the programs Tessera needs (this can take a while)"
sudo apt-get update

# What Tessera needs is described as two small packages (see data/packages),
# so apt keeps track of it. Only what they "Depend" on is installed: what the
# computer needs, and no apps beyond one terminal.
PKGDIR="$(mktemp -d)"
make_package() {
	mkdir -p "$PKGDIR/$1/DEBIAN"
	sed "s/@VERSION@/$TESSERA_VERSION/" "$SRC/data/packages/$1.control" >"$PKGDIR/$1/DEBIAN/control"
	chmod 755 "$PKGDIR/$1" "$PKGDIR/$1/DEBIAN"
	chmod 644 "$PKGDIR/$1/DEBIAN/control"
	dpkg-deb --root-owner-group --build "$PKGDIR/$1" "$PKGDIR/$1.deb" >/dev/null
	chmod 644 "$PKGDIR/$1.deb"
}
make_package tessera-build-deps
make_package tessera-desktop
chmod 755 "$PKGDIR" # apt reads the packages as its own user
PACKAGES="$PKGDIR/tessera-build-deps.deb $PKGDIR/tessera-desktop.deb"

# The login screen starts after the restart, not in the middle of installing.
# The mask is put back on every way out of the script, including Ctrl-C and a
# failed apt run: a mask left behind would leave the computer with no login
# screen the next time it starts.
GREETD_MASKED=no
unmask_greetd() {
	if [ "$GREETD_MASKED" = "yes" ]; then
		GREETD_MASKED=no
		sudo systemctl unmask --runtime greetd.service >/dev/null 2>&1 || true
	fi
}
trap unmask_greetd EXIT HUP INT TERM
GREETD_MASKED=yes
sudo systemctl mask --runtime greetd.service >/dev/null 2>&1 || true
# A download that fails is tried again, up to three more times, so a short
# break in the connection does not stop the install half way.
APT_OPTS="-o Acquire::Retries=3"
# shellcheck disable=SC2086
sudo apt-get $APT_OPTS install -y --no-install-recommends $PACKAGES
unmask_greetd
rm -rf "$PKGDIR"

# ---------------------------------------------------------- login screen

# Set up before the new version is built: if a later step fails, the
# computer still starts the installed version, locked as before.
say "Setting up the login screen"
AGREETY=""
for path in /usr/sbin/agreety /usr/bin/agreety; do
	if [ -x "$path" ]; then
		AGREETY="$path"
		break
	fi
done
if [ -z "$AGREETY" ] || ! getent passwd _greetd >/dev/null; then
	fail "The login screen (greetd) did not install correctly. Please run the installer again."
fi
FIRST_LOGIN_SETUP=no
[ -f "$GREETD_CONFIG" ] || FIRST_LOGIN_SETUP=yes
GREETD_TMP="$(mktemp)"
sed -e "s|@AGREETY@|$AGREETY|" -e "s|@PREFIX@|$PREFIX|g" "$SRC/data/greetd.toml" >"$GREETD_TMP"
if [ "$AUTOLOGIN" = "yes" ]; then
	sed -e "s|@PREFIX@|$PREFIX|g" -e "s|@USER@|$ME|" "$SRC/data/greetd-autologin.toml" >>"$GREETD_TMP"
fi
sudo install -Dm 644 "$GREETD_TMP" "$GREETD_CONFIG"
rm -f "$GREETD_TMP"
sudo install -Dm 644 "$SRC/data/greetd-tessera.conf" /etc/systemd/system/greetd.service.d/tessera.conf
sudo systemctl daemon-reload
if [ "$FIRST_LOGIN_SETUP" = "yes" ]; then
	# Later updates leave this alone, in case you choose another login screen.
	if ! sudo systemctl enable greetd.service >/dev/null 2>&1; then
		warn "  Another login screen is already set up on this computer."
		warn "  Choose \"Tessera\" in it to use this desktop."
	fi
	if [ "$(systemctl get-default)" != "graphical.target" ]; then
		sudo systemctl set-default graphical.target
	fi
fi

# Tessera 1.0 and 1.1 started from a text login on the first screen. That
# is replaced by the login screen above, which never leaves a command line
# open (a text login could be interrupted with Ctrl+C).
if [ -f "$OLD_GETTY" ]; then
	sudo rm -f "$OLD_GETTY"
	sudo rmdir --ignore-fail-on-non-empty "$(dirname "$OLD_GETTY")"
	sudo systemctl daemon-reload
fi
sudo rm -f "$PREFIX/bin/tessera-login"
PROFILE="$HOME/.profile"
if [ -f "$PROFILE" ] && grep -q '^# >>> tessera >>>$' "$PROFILE" &&
		grep -q '^# <<< tessera <<<$' "$PROFILE"; then
	sed -i '/^# >>> tessera >>>$/,/^# <<< tessera <<<$/d' "$PROFILE"
fi

# ---------------------------------------------------------------- build

say "Building the Tessera window manager"
BUILDDIR="$SRC/compositor/build"
# ccache hands back compiled files instead of compiling them again. Two things
# here throw the build folder away - a checkout that has none, and a build that
# failed and is retried from nothing - and each of those is a full compile,
# which is minutes on a small laptop and the whole wait between clicking Update
# and using the new version. Meson uses ccache by itself when it is on the PATH
# and CCACHE_DISABLE is not set, so all this has to do is know which case we
# are in and say it, rather than promise a speed that isn't happening.
CCACHE=no
if [ -z "${CCACHE_DISABLE:-}" ] && command -v ccache >/dev/null 2>&1; then
	CCACHE=yes
fi
if [ "$CCACHE" = yes ]; then
	echo "ccache is installed: a rebuild reuses what the last one compiled."
elif [ -n "${CCACHE_DISABLE:-}" ]; then
	echo "ccache is switched off (CCACHE_DISABLE): this build starts from scratch."
else
	echo "ccache is not installed: this build starts from scratch. 'sudo apt"
	echo "install ccache' makes every later build much quicker."
fi
fresh_build() {
	rm -rf "$BUILDDIR"
	# The same build type CI uses (meson.build's default): release differs
	# by optimisation level and sheds the debug information a crash report
	# needs, so the desktop in the field was one no test had ever run.
	meson setup "$BUILDDIR" "$SRC/compositor" --prefix="$PREFIX" --buildtype=debugoptimized
	ninja -C "$BUILDDIR"
}
# An update only rebuilds what changed; a full build is the fallback.
if [ "$MODE" = "update" ] && [ -f "$BUILDDIR/build.ninja" ]; then
	# Meson decides about ccache once, when the build folder is created, so a
	# folder made before ccache was installed keeps compiling every file. Ask
	# it to look again; if that fails the build still works, it just doesn't
	# get quicker, which is why this is allowed to fail.
	if [ "$CCACHE" = yes ] && ! grep -q ccache "$BUILDDIR/build.ninja"; then
		meson setup --reconfigure "$BUILDDIR" >/dev/null 2>&1 || true
	fi
	# A build folder made by an older installer is still "release": ask
	# meson for the build type above, so one update moves it across rather
	# than keeping the old setting until the folder happens to be rebuilt.
	meson setup --reconfigure "$BUILDDIR" --buildtype=debugoptimized >/dev/null 2>&1 || true
	ninja -C "$BUILDDIR" || fresh_build
else
	fresh_build
fi
# The build runs as you, and only the finished program is put where it goes
# with root rights. Running "sudo ninja install" instead would let a compiler
# (and anything it runs) act as root inside a folder you can write to, which
# is an easier way in than installing anything.
sudo install -Dm 755 "$BUILDDIR/tessera" "$PREFIX/bin/tessera"

say "Installing the Tessera shell and settings"
sudo install -d "$PREFIX/share/tessera/shell"
sudo rm -rf "$PREFIX/share/tessera/shell/tessera_shell"
sudo cp -r "$SRC/shell/tessera_shell" "$PREFIX/share/tessera/shell/"
sudo install -m 644 "$SRC/VERSION" "$PREFIX/share/tessera/VERSION"
sudo install -m 644 "$SRC/CHANGELOG.md" "$PREFIX/share/tessera/CHANGELOG.md"
# Left in a folder of ours first because every line of it is written by the
# person installing, not by a program with root rights.
PROVENANCE="$(mktemp)"
{
	printf 'version=%s\n' "$TESSERA_VERSION"
	printf 'built=%s\n' "$BUILT_ON"
	if [ -n "$SRC_COMMIT" ]; then
		printf 'commit=%s\n' "$SRC_COMMIT"
	fi
	if [ -n "$SRC_BRANCH" ]; then
		printf 'branch=%s\n' "$SRC_BRANCH"
	fi
	if [ -n "$SRC_CHANGED" ]; then
		printf 'changed=yes\n'
	fi
} >"$PROVENANCE"
sudo install -Dm 644 "$PROVENANCE" "$PREFIX/share/tessera/provenance"
rm -f "$PROVENANCE"
sudo find "$PREFIX/share/tessera/shell" -name '__pycache__' -prune -exec rm -rf {} +
for script in tessera-session tessera-autostart tessera-shell tessera-settings; do
	sudo install -m 755 "$SRC/data/$script" "$PREFIX/bin/$script"
done
# tessera-update needs to know where this version was installed.
UPDATE_TMP="$(mktemp)"
sed "s|@PREFIX@|$PREFIX|g" "$SRC/data/tessera-update" >"$UPDATE_TMP"
sudo install -m 755 "$UPDATE_TMP" "$PREFIX/bin/tessera-update"
rm -f "$UPDATE_TMP"
# Lets tessera-update find this folder.
printf '%s\n' "$SRC" | sudo tee "$PREFIX/share/tessera/source" >/dev/null
sudo install -Dm 644 "$SRC/data/org.tessera.Settings.desktop" \
	"$PREFIX/share/applications/org.tessera.Settings.desktop"
sudo install -Dm 644 "$SRC/data/tessera.desktop" /usr/share/wayland-sessions/tessera.desktop
sudo install -Dm 644 "$SRC/data/pam-tessera" /etc/pam.d/tessera
sudo install -Dm 644 "$SRC/data/tessera-portals.conf" /etc/xdg/xdg-desktop-portal/tessera-portals.conf
sudo install -Dm 644 "$SRC/data/polkit-tessera.rules" /etc/polkit-1/rules.d/50-tessera.rules
# The shared settings file is replaced by the new version; personal choices
# live in ~/.config/tessera/config.
sudo install -Dm 644 "$SRC/data/config" /etc/tessera/config

# ------------------------------------------------- first install only

if [ "$MODE" = "install" ]; then
	say "Setting up your account"
	for group in netdev bluetooth video audio; do
		if getent group "$group" >/dev/null; then
			sudo usermod -aG "$group" "$ME"
		fi
	done
	xdg-user-dirs-update >/dev/null 2>&1 || true
	mkdir -p "$HOME/.config/foot"
	if [ ! -f "$HOME/.config/foot/foot.ini" ]; then
		cp "$SRC/data/foot.ini" "$HOME/.config/foot/foot.ini"
	fi

	# The Debian installer sets up the network in /etc/network/interfaces
	# when no desktop is chosen. Hand Wi-Fi over to NetworkManager, keeping
	# the network name and password, so it can be managed from quick settings.
	say "Letting the desktop manage Wi-Fi and network connections"
	IFACES=/etc/network/interfaces
	# The file can hold the Wi-Fi password, so only root may read it.
	IFACES_COPY="$(mktemp)"
	chmod 600 "$IFACES_COPY"
	# shellcheck disable=SC2024  # reading needs root, the copy belongs to us
	sudo cat "$IFACES" >"$IFACES_COPY" 2>/dev/null || true
	if grep -E '^[[:space:]]*iface[[:space:]]' "$IFACES_COPY" |
			grep -qvE '^[[:space:]]*iface[[:space:]]+lo[[:space:]]'; then
		[ -f "$IFACES.before-tessera" ] || sudo cp "$IFACES" "$IFACES.before-tessera"
		current=""
		ssid=""
		psk=""
		# A value written in double quotes means what is inside them.
		unquote() {
			case "$1" in
			\"*\") v="${1#\"}"; printf '%s' "${v%\"}" ;;
			*) printf '%s' "$1" ;;
			esac
		}
		# NetworkManager's file format: backslashes doubled, a leading space as \s.
		keyfile_value() {
			v="$(printf '%s' "$1" | sed 's/\\/\\\\/g')"
			case "$v" in " "*) v="\\s${v# }" ;; esac
			printf '%s' "$v"
		}
		migrate_wifi() {
			if [ -z "$current" ] || [ -z "$ssid" ]; then
				return
			fi
			if nmcli -t -f NAME connection show 2>/dev/null | grep -qxF "$ssid"; then
				return
			fi
			# Written straight to a root-only file, so the password is never
			# on a command line where other programs could see it.
			uuid="$(cat /proc/sys/kernel/random/uuid)"
			conn="$(mktemp)"
			chmod 600 "$conn"
			{
				printf '[connection]\nid=%s\nuuid=%s\ntype=wifi\ninterface-name=%s\n\n' \
					"$(keyfile_value "$ssid")" "$uuid" "$current"
				printf '[wifi]\nmode=infrastructure\nssid=%s\n\n' "$(keyfile_value "$ssid")"
				if [ -n "$psk" ]; then
					printf '[wifi-security]\nkey-mgmt=wpa-psk\npsk=%s\n\n' "$(keyfile_value "$psk")"
				fi
				printf '[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n'
			} >"$conn"
			target="/etc/NetworkManager/system-connections/$uuid.nmconnection"
			sudo install -D -m 600 -o root -g root "$conn" "$target"
			rm -f "$conn"
			sudo nmcli connection load "$target" >/dev/null 2>&1 || true
			echo "  Saved Wi-Fi network \"$ssid\""
		}
		while IFS= read -r line; do
			# The first word is the option; the rest of the line is its value,
			# kept exactly as written (inner spaces, * and so on).
			line="${line#"${line%%[![:space:]]*}"}"
			key="${line%%[[:space:]]*}"
			value="${line#"$key"}"
			value="${value#"${value%%[![:space:]]*}"}"
			value="${value%"${value##*[![:space:]]}"}"
			case "$key" in
			iface)
				migrate_wifi
				current="${value%%[[:space:]]*}"; ssid=""; psk="" ;;
			wpa-ssid|wireless-essid)
				ssid="$(unquote "$value")" ;;
			wpa-psk)
				psk="$(unquote "$value")" ;;
			esac
		done <"$IFACES_COPY"
		migrate_wifi
		# Keep only the loopback part; NetworkManager handles everything else.
		printf '# Networks are managed by NetworkManager (Tessera quick settings).\n# The previous version of this file is in %s.before-tessera\n\nsource /etc/network/interfaces.d/*\n\nauto lo\niface lo inet loopback\n' "$IFACES" |
			sudo tee "$IFACES" >/dev/null
		# Warn if drop-in files still define interfaces that can conflict with NetworkManager.
		if [ -d /etc/network/interfaces.d ]; then
			IFACES_D_CONFLICT="$(sudo grep -lE '^[[:space:]]*iface[[:space:]]+[^[:space:]]+' /etc/network/interfaces.d/* 2>/dev/null | \
				while IFS= read -r f; do
					if sudo grep -E '^[[:space:]]*iface[[:space:]]+' "$f" 2>/dev/null | grep -qvE '^[[:space:]]*iface[[:space:]]+lo[[:space:]]'; then
						printf '    %s\n' "$f"
					fi
				done || true)"
			if [ -n "$IFACES_D_CONFLICT" ]; then
				warn "  These files in /etc/network/interfaces.d/ also define network interfaces"
				warn "  and may prevent NetworkManager from managing them:"
				printf '%s\n' "$IFACES_D_CONFLICT"
			fi
		fi
	fi
	rm -f "$IFACES_COPY"
	sudo systemctl enable NetworkManager >/dev/null 2>&1 || true
	sudo systemctl enable bluetooth >/dev/null 2>&1 || true
fi

# --------------------------------------------------------------- finish

if [ "$MODE" = "update" ]; then
	if [ -n "$SRC_COMMIT" ]; then
		say "Tessera is up to date (version $TESSERA_VERSION, from commit $SRC_COMMIT on $SRC_BRANCH)"
	else
		say "Tessera is up to date (version $TESSERA_VERSION)"
	fi
	echo
	echo "  The new version starts after a restart."
	printf '  Restart now? Save your work first. [y/N] '
	read -r answer </dev/tty || answer=""
	case "$answer" in
	y|Y|yes) sudo systemctl reboot ;;
	*) echo "  OK. It will be used the next time the computer starts." ;;
	esac
	exit 0
fi

say "All done!"
echo
echo "  Restart the laptop to start Tessera:   sudo reboot"
echo
if [ "$AUTOLOGIN" = "yes" ]; then
	echo "  After the restart you will see the Tessera lock screen."
	echo "  Type your password and press Enter."
else
	echo "  After the restart, type your user name and password on the"
	echo "  login screen; the desktop then starts by itself."
fi
echo "  Tap the Super (Windows) key to open your apps."
echo
