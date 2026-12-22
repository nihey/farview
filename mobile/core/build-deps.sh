#!/usr/bin/env bash
# Download and build OpenSSL and FreeRDP as static libraries, once per target.
#
#   ./build-deps.sh host | android-arm64 | android-x86_64 | ios | ios-simulator
#
# The result goes to mobile/.build/<target>. Android needs ANDROID_NDK_HOME; iOS needs a Mac
# with Xcode. JOBS limits how many files are compiled at once.
set -euo pipefail

OPENSSL_VERSION=3.5.10
OPENSSL_SHA256=809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
FREERDP_VERSION=3.35.0
FREERDP_SHA256=573106e98d0a5cc74d7321ac0966bc0a73a5e02f2c0acca72a2de30fbe39acb8
ANDROID_API=26
IOS_MINIMUM=16.0

target="${1:?usage: build-deps.sh host|android-arm64|android-x86_64|ios|ios-simulator}"
jobs="${JOBS:-6}"
root="$(cd "$(dirname "$0")/.." && pwd)/.build"
sources="$root/sources"
work="$root/$target/work"
prefix="$root/$target"
stamp="$prefix/built"
# Any change to this script rebuilds.
version="$({ sha256sum "$0" 2>/dev/null || shasum -a 256 "$0"; } | cut -d ' ' -f 1)"

if [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$version" ]; then
  echo "$target is up to date"
  exit 0
fi

fetch() { # url sha256 folder
  local archive="$sources/${1##*/}"
  [ -d "$sources/$3" ] && return
  mkdir -p "$sources"
  curl -fL --retry 3 -sS -o "$archive" "$1"
  echo "$2  $archive" | { sha256sum -c - 2>/dev/null || shasum -a 256 -c -; } >/dev/null ||
    { rm -f "$archive"; echo "error: wrong checksum for $1" >&2; exit 1; }
  tar -xzf "$archive" -C "$sources"
  rm -f "$archive"
}

fetch "https://github.com/openssl/openssl/releases/download/openssl-$OPENSSL_VERSION/openssl-$OPENSSL_VERSION.tar.gz" \
  "$OPENSSL_SHA256" "openssl-$OPENSSL_VERSION"
fetch "https://github.com/FreeRDP/FreeRDP/releases/download/$FREERDP_VERSION/freerdp-$FREERDP_VERSION.tar.gz" \
  "$FREERDP_SHA256" "freerdp-$FREERDP_VERSION"

platform=()
case "$target" in
  host) openssl_target=() ;;
  android-*)
    ndk="${ANDROID_NDK_HOME:?set ANDROID_NDK_HOME to the folder of the Android NDK}"
    export ANDROID_NDK_ROOT="$ndk"
    PATH="$(echo "$ndk"/toolchains/llvm/prebuilt/*/bin):$PATH"
    openssl_target=("$target" "-D__ANDROID_API__=$ANDROID_API")
    abi=arm64-v8a
    [ "$target" = android-x86_64 ] && abi=x86_64
    platform=(-DCMAKE_TOOLCHAIN_FILE="$ndk/build/cmake/android.toolchain.cmake"
      -DANDROID_ABI="$abi" -DANDROID_PLATFORM="android-$ANDROID_API")
    ;;
  ios | ios-simulator)
    sdk=iphoneos
    openssl_target=(ios64-xcrun "-mios-version-min=$IOS_MINIMUM")
    if [ "$target" = ios-simulator ]; then
      sdk=iphonesimulator
      openssl_target=(iossimulator-arm64-xcrun "-mios-simulator-version-min=$IOS_MINIMUM")
    fi
    platform=(-DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT="$sdk" -DCMAKE_OSX_ARCHITECTURES=arm64
      -DCMAKE_OSX_DEPLOYMENT_TARGET="$IOS_MINIMUM")
    ;;
  *) echo "error: unknown target $target" >&2; exit 1 ;;
esac

if [ ! -f "$prefix/lib/libssl.a" ]; then
  mkdir -p "$work/openssl"
  (cd "$work/openssl" &&
    "$sources/openssl-$OPENSSL_VERSION/Configure" "${openssl_target[@]}" --prefix="$prefix" \
      --libdir=lib no-shared no-tests no-apps no-docs no-module no-legacy no-engine &&
    make -s -j"$jobs" build_libs && make -s install_dev) > "$prefix/openssl.log" 2>&1 ||
    { tail -20 "$prefix/openssl.log" >&2; exit 1; }
fi

# Everything a computer could ask of the phone, except the screen and the clipboard.
channels=()
for channel in AINPUT AUDIN DRIVE ECHO ENCOMSP GEOMETRY GFXREDIR LOCATION PARALLEL PRINTER RAIL \
  RDP2TCP RDPDR RDPEAR RDPECAM RDPEI RDPEMSC RDPEWA RDPSND REMDESK SERIAL SMARTCARD SSHAGENT \
  TELEMETRY TSMF URBDRC VIDEO; do
  channels+=("-DCHANNEL_$channel=OFF")
done

ninja=()
command -v ninja >/dev/null && ninja=(-G Ninja)
{
  cmake -S "$sources/freerdp-$FREERDP_VERSION" -B "$work/freerdp" ${ninja[@]+"${ninja[@]}"} \
    ${platform[@]+"${platform[@]}"} \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib \
    -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF -DBUILD_TESTING=OFF \
    -DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=BOTH -DOPENSSL_USE_STATIC_LIBS=ON \
    -DOPENSSL_ROOT_DIR="$prefix" -DOPENSSL_INCLUDE_DIR="$prefix/include" \
    -DOPENSSL_SSL_LIBRARY="$prefix/lib/libssl.a" \
    -DOPENSSL_CRYPTO_LIBRARY="$prefix/lib/libcrypto.a" \
    -DWITH_INTERNAL_MD4=ON -DWITH_INTERNAL_MD5=ON -DWITH_INTERNAL_RC4=ON \
    -DWITH_UNICODE_BUILTIN=ON -DWITH_CLIENT_COMMON=ON -DWITH_CLIENT=OFF -DWITH_SERVER=OFF \
    -DWITH_SAMPLE=OFF -DWITH_PROXY=OFF -DWITH_SHADOW=OFF -DWITH_WINPR_TOOLS=OFF \
    -DWITH_MANPAGES=OFF -DWITH_X11=OFF -DWITH_WAYLAND=OFF -DWITH_ALSA=OFF -DWITH_PULSE=OFF \
    -DWITH_OSS=OFF -DWITH_SNDIO=OFF -DWITH_FFMPEG=OFF -DWITH_SWSCALE=OFF -DWITH_OPENH264=OFF \
    -DWITH_OPUS=OFF -DWITH_CUPS=OFF -DWITH_FUSE=OFF -DWITH_KRB5=OFF -DWITH_PCSC=OFF \
    -DWITH_SMARTCARD_EMULATE=OFF -DWITH_AAD=OFF -DWITH_JSON_DISABLED=ON -DWITH_LIBSYSTEMD=OFF \
    -DWITH_VERBOSE_WINPR_ASSERT=OFF -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF "${channels[@]}" &&
    cmake --build "$work/freerdp" -j "$jobs" && cmake --install "$work/freerdp"
} > "$prefix/freerdp.log" 2>&1 || { grep -m5 -A6 -E 'CMake Error|error:' "$prefix/freerdp.log" >&2; exit 1; }

rm -rf "${work:?}"
echo "$version" > "$stamp"
echo "$target built"
