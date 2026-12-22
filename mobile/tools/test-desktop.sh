#!/usr/bin/env bash
# A private GNOME desktop with RDP, to test the apps without touching a real computer.
#
# It has no screen, its own home folder and its own login (user "test"). Needs gnome-shell,
# gnome-remote-desktop, pipewire, wireplumber, bubblewrap, openssl and GTK 4 for Python.
#
#   ./test-desktop.sh <folder> [port] [keyboard layout]     runs until interrupted
#
# The folder receives the password, the certificate, the logs and everything the desktop writes.
set -euo pipefail

folder="$(realpath -m "${1:?usage: test-desktop.sh <folder> [port] [keyboard layout]}")"
port="${2:-3390}"
layout="${3:-br}"
tools="$(dirname "$(realpath "$0")")"
mkdir -p "$folder/home" "$folder/run"
rm -f "${folder:?}/app.json" "$folder/run/"farview-test*
chmod 700 "$folder" "$folder/run"
[ -s "$folder/password" ] || (umask 077 && openssl rand -hex 12 > "$folder/password")
[ -s "$folder/tls.key" ] || (umask 077 && openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -subj /CN=farview-test -keyout "$folder/tls.key" -out "$folder/tls.crt" 2>/dev/null)

# GNOME Shell does not start without a system bus, so it gets an empty one.
cat > "$folder/system-bus.conf" <<'BUS'
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
  "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <listen>unix:path=/run/dbus/system_bus_socket</listen>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
BUS

cat > "$folder/session.sh" <<'SESSION'
set -eu
gsettings set org.gnome.desktop.input-sources sources "[('xkb', '$LAYOUT')]"
dbus-daemon --config-file="$FOLDER/system-bus.conf" --fork
pipewire > "$FOLDER/pipewire.log" 2>&1 &
sleep 0.5
wireplumber > "$FOLDER/wireplumber.log" 2>&1 &
gnome-shell --headless --no-x11 --wayland-display farview-test \
  > "$FOLDER/shell.log" 2>&1 &
for _ in $(seq 60); do [ -S "$XDG_RUNTIME_DIR/farview-test" ] && break; sleep 0.5; done
grdctl --headless rdp set-tls-cert "$FOLDER/tls.crt"
grdctl --headless rdp set-tls-key "$FOLDER/tls.key"
printf 'test\n%s\n' "$(cat "$FOLDER/password")" |
  script -qec 'grdctl --headless rdp set-credentials' /dev/null > /dev/null
grdctl --headless rdp disable-view-only
grdctl --headless rdp enable
GDK_DEBUG=no-portals WAYLAND_DISPLAY=farview-test "$TOOLS/test-app.py" "$FOLDER/app.json" > "$FOLDER/app.log" 2>&1 &
exec /usr/libexec/gnome-remote-desktop-daemon --headless --rdp-port "$PORT" \
  > "$FOLDER/rdp.log" 2>&1
SESSION

# Hide the real home, devices and message buses, so nothing here can reach the user's own desktop
# or a phone on USB.
# Drawing on the processor is slow enough to change how typing behaves, so share the graphics.
graphics=()
for device in /dev/dri /dev/nvidia*; do
  [ -e "$device" ] && graphics+=(--dev-bind "$device" "$device")
done

# The clipboard of gnome-remote-desktop mounts a FUSE folder: "unshare" lets it, inside only.
exec bwrap --unshare-user --bind / / --dev /dev --dev-bind /dev/fuse /dev/fuse \
  "${graphics[@]}" --proc /proc \
  --tmpfs /run/dbus --bind "$folder/home" "$HOME" --bind "$folder/run" "/run/user/$(id -u)" \
  --ro-bind "$tools" "$tools" --bind "$folder" "$folder" --unshare-pid --die-with-parent \
  --unsetenv DISPLAY --unsetenv WAYLAND_DISPLAY --unsetenv DBUS_SESSION_BUS_ADDRESS \
  --unsetenv GNOME_KEYRING_CONTROL --unsetenv SSH_AUTH_SOCK --unsetenv XDG_CONFIG_HOME \
  --unsetenv XDG_DATA_HOME --unsetenv GDK_BACKEND --setenv XDG_RUNTIME_DIR "/run/user/$(id -u)" \
  --setenv XDG_SESSION_TYPE wayland --setenv XDG_CURRENT_DESKTOP GNOME \
  --setenv GSETTINGS_BACKEND keyfile \
  --setenv TOOLS "$tools" --setenv FOLDER "$folder" --setenv PORT "$port" --setenv LAYOUT "$layout" \
  unshare --user --map-current-user --mount --keep-caps dbus-run-session -- bash "$folder/session.sh"
