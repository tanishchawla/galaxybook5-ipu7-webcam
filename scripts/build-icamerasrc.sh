#!/usr/bin/env bash
set -euo pipefail

if (( EUID == 0 )); then
    printf '%s\n' 'Run this build as your desktop user.' >&2
    exit 1
fi
prefix=${GALAXYBOOK_ICAMERA_PREFIX:-${XDG_DATA_HOME:-$HOME/.local/share}/galaxybook-camera/intel-hal-preview}
commit=fe01f98a09b7b864c36ef60a146cdc4e1bf125a6
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

pkg-config --exists libcamhal
curl -fLSs --retry 2 "https://codeload.github.com/intel/icamerasrc/tar.gz/$commit" -o "$stage/source.tar.gz"
cd "$stage"
sha256sum -c <<'CHECKSUMS'
11defe1f94e9783db5d3fd8c27045f378f5dc70e77f03390fe7919f99342a3fe  source.tar.gz
CHECKSUMS
tar -xzf source.tar.gz
cd "icamerasrc-$commit"
export CHROME_SLIM_CAMHAL=ON
autoreconf -vif
./configure --prefix="$prefix" --libdir="$prefix/lib" --enable-gstdrmformat=yes
make -j"$(nproc)"
make install

LD_LIBRARY_PATH="$prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
GST_PLUGIN_PATH_1_0="$prefix/lib/gstreamer-1.0" \
GST_REGISTRY="$stage/gst-registry.bin" \
    gst-inspect-1.0 "$prefix/lib/gstreamer-1.0/libgsticamerasrc.so" >/dev/null
printf 'Installed and loaded the rebuilt GStreamer plugin under %s\n' "$prefix"
