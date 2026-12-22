#!/usr/bin/env bash
# Turn on GNOME's built-in RDP server for the desktop session of the current user.
#
# Run it ON the Linux host, as the desktop user, while that user is logged in
# at the screen. The RDP password is read from the first line of stdin, so it
# never appears in the process list:
#
#   ./setup-gnome.sh <rdp-username> < password-file
#
# Undo with: grdctl rdp disable && systemctl --user disable --now gnome-remote-desktop
set -euo pipefail

username="${1:?usage: setup-gnome.sh <rdp-username> < password-file}"
# read fails without a final newline but still sets the value.
IFS= read -r password || true
[ -n "$password" ] || { echo "error: empty password on stdin" >&2; exit 1; }

for tool in grdctl openssl script; do
  command -v "$tool" >/dev/null || { echo "error: $tool is not installed" >&2; exit 1; }
done

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

cert_dir="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-remote-desktop"
if [ ! -s "$cert_dir/rdp-tls.key" ] || [ ! -s "$cert_dir/rdp-tls.crt" ]; then
  mkdir -p "$cert_dir"
  (umask 077 && openssl req -x509 -newkey rsa:4096 -nodes -days 3650 -subj "/CN=$(hostname)" \
    -keyout "$cert_dir/rdp-tls.key" -out "$cert_dir/rdp-tls.crt" 2>/dev/null)
fi

grdctl rdp set-tls-cert "$cert_dir/rdp-tls.crt" 2>/dev/null
grdctl rdp set-tls-key "$cert_dir/rdp-tls.key"
# grdctl crashes when stdin is a pipe, so give it a pseudo-terminal. The output is
# discarded because the terminal echoes the password.
printf '%s\n%s\n' "$username" "$password" | script -qec 'grdctl rdp set-credentials' /dev/null >/dev/null
grdctl rdp disable-view-only
grdctl rdp disable-port-negotiation
grdctl rdp enable
systemctl --user enable gnome-remote-desktop.service
systemctl --user restart gnome-remote-desktop.service

grdctl status
