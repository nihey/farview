#!/usr/bin/env bash
# Build the library that lets agents use computers without a window. Run it on the Linux computer
# where the agents run; it installs nothing system-wide.
#
# On Debian and Ubuntu it needs:
#   sudo apt install build-essential cmake curl
#
# The result goes to ~/.local/share/farview/libfarview.so.
set -euo pipefail

project="$(cd "$(dirname "$0")/.." && pwd)"
work="$project/mobile/.build/core"
target="${XDG_DATA_HOME:-$HOME/.local/share}/farview/libfarview.so"

# Downloads FreeRDP and OpenSSL, checks them and builds them.
"$project/mobile/core/build-deps.sh" host

mkdir -p "$work" "$(dirname "$target")"
{
  cmake -S "$project/mobile/core" -B "$work" -DCMAKE_BUILD_TYPE=Release \
    -DFARVIEW_DEPS="$project/mobile/.build/host" &&
    cmake --build "$work"
} > "$work/build.log" 2>&1 ||
  { grep -m5 -A6 -E 'CMake Error|error:' "$work/build.log" >&2; exit 1; }

# In one step, because a program may be using the old one.
install -m 755 "$work/libfarview.so" "$target.new"
mv "$target.new" "$target"
echo "built $target"
