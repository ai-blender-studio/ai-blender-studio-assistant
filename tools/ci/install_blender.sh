#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Download an official Blender Linux build, verify it against blender.org's SHA-256 file, unpack it,
# and print the path of the blender executable (the only line on stdout).
#
#   bash tools/ci/install_blender.sh 5.3.0
#
# The download folder (BLENDER_DOWNLOADS, default ~/blender-downloads) can be cached between CI runs.
set -euo pipefail
exec 3>&1 1>&2 # everything except the final path goes to stderr

version="$1"
series="${version%.*}" # 5.3.0 -> 5.3
name="blender-${version}-linux-x64"
base="https://download.blender.org/release/Blender${series}"
downloads="${BLENDER_DOWNLOADS:-$HOME/blender-downloads}"
install_root="${BLENDER_INSTALL_ROOT:-$HOME/blender}"

mkdir -p "$downloads" "$install_root"
cd "$downloads"
[ -f "$name.tar.xz" ] || curl -fsSL --retry 3 --retry-all-errors --retry-delay 20 -o "$name.tar.xz" "$base/$name.tar.xz"
curl -fsSL --retry 3 --retry-all-errors --retry-delay 20 -o "blender-${version}.sha256" "$base/blender-${version}.sha256"
grep " $name.tar.xz\$" "blender-${version}.sha256" | sha256sum -c -
tar -xf "$name.tar.xz" -C "$install_root"
"$install_root/$name/blender" --version | head -n 1
echo "$install_root/$name/blender" >&3
