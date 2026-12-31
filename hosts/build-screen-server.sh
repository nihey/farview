#!/usr/bin/env bash
# Build the screen server that farview-share starts: FreeRDP's, with its support for GNOME, which
# distributions leave out. Run it on the computer to share; it installs nothing system-wide.
#
# On Debian and Ubuntu it needs:
#   sudo apt install build-essential cmake curl pkg-config libpipewire-0.3-dev libei-dev libsystemd-dev
#
# The result goes to ~/.local/share/farview/screen-server.
set -euo pipefail

project="$(cd "$(dirname "$0")/.." && pwd)"
jobs="${JOBS:-6}"
libraries="$project/mobile/.build/host"
work="$project/mobile/.build/screen-server"
target="${XDG_DATA_HOME:-$HOME/.local/share}/farview/screen-server"

for library in libpipewire-0.3 libei-1.0 libsystemd; do
  pkg-config --exists "$library" ||
    { echo "error: the headers of $library are missing; see the top of this script" >&2; exit 1; }
done

# Downloads FreeRDP and OpenSSL, checks them and builds OpenSSL.
"$project/mobile/core/build-deps.sh" host
source="$(find "$project/mobile/.build/sources" -maxdepth 1 -name 'freerdp-*' | sort -V | tail -1)"

# Its bugs, in the order of the patches. Not again if an earlier run did it.
#   pointer: on X11, visitors would have no mouse pointer.
#   last-picture: on a busy computer, the last change on the screen could stay invisible.
#   lost-keys: typing could lose the first letters after someone used the computer's own keyboard.
#   pause-suppressed: pause Mutter's PipeWire capture while every client suppresses output.
for bug in pointer last-picture lost-keys pause-suppressed; do
  fix="$project/hosts/screen-server-$bug.patch"
  patch --reverse --dry-run --force --silent -d "$source" -p1 < "$fix" > /dev/null ||
    patch --forward --silent -d "$source" -p1 < "$fix"
done

# Only the screen, its sound and the clipboard: no files, printers or other devices. The server needs
# the channel of the microphone (AUDIN) to accept anyone, but does nothing with it.
channels=()
for channel in AINPUT DRIVE ECHO GEOMETRY GFXREDIR LOCATION PARALLEL PRINTER RAIL RDP2TCP \
  RDPDR RDPEAR RDPECAM RDPEI RDPEMSC RDPEWA SERIAL SMARTCARD SSHAGENT TELEMETRY TSMF URBDRC VIDEO; do
  channels+=("-DCHANNEL_$channel=OFF")
done

mkdir -p "$work" "$(dirname "$target")"
{
  cmake -S "$source" -B "$work" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
    -DBUILD_TESTING=OFF -DOPENSSL_USE_STATIC_LIBS=ON -DOPENSSL_ROOT_DIR="$libraries" \
    -DOPENSSL_INCLUDE_DIR="$libraries/include" \
    -DOPENSSL_SSL_LIBRARY="$libraries/lib/libssl.a" \
    -DOPENSSL_CRYPTO_LIBRARY="$libraries/lib/libcrypto.a" \
    -DWITH_INTERNAL_MD4=ON -DWITH_INTERNAL_MD5=ON -DWITH_INTERNAL_RC4=ON \
    -DWITH_UNICODE_BUILTIN=ON -DWITH_CLIENT_COMMON=OFF -DWITH_CLIENT=OFF -DWITH_SERVER=ON \
    -DWITH_SHADOW=ON -DWITH_SHADOW_X11=OFF -DWITH_SHADOW_MUTTER=ON -DWITH_PLATFORM_SERVER=OFF \
    -DWITH_SAMPLE=OFF -DWITH_PROXY=OFF -DWITH_WINPR_TOOLS=OFF -DWITH_MANPAGES=OFF \
    -DWITH_X11=OFF -DWITH_WAYLAND=OFF -DWITH_ALSA=OFF -DWITH_PULSE=OFF -DWITH_OSS=OFF \
    -DWITH_SNDIO=OFF -DWITH_FFMPEG=OFF -DWITH_SWSCALE=OFF -DWITH_OPENH264=OFF -DWITH_OPUS=OFF \
    -DWITH_CUPS=OFF -DWITH_FUSE=OFF -DWITH_KRB5=OFF -DWITH_PCSC=OFF \
    -DWITH_SMARTCARD_EMULATE=OFF -DWITH_AAD=OFF -DWITH_JSON_DISABLED=ON -DWITH_LIBSYSTEMD=OFF \
    -DWITH_VERBOSE_WINPR_ASSERT=OFF -DCMAKE_DISABLE_FIND_PACKAGE_PAM=ON "${channels[@]}" &&
    cmake --build "$work" -j "$jobs" --target freerdp-shadow-cli
} > "$work/build.log" 2>&1 ||
  { grep -m5 -A6 -E 'CMake Error|error:' "$work/build.log" >&2; exit 1; }

install -m 755 "$work/server/shadow/cli/freerdp-shadow-cli" "$target.new"
mv "$target.new" "$target"
echo "built $target"
