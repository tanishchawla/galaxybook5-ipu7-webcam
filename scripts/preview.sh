#!/usr/bin/env bash
set -euo pipefail

fail() { printf '%s\n' "$1" >&2; exit 1; }

case "${1:-}" in
    '') device='' ;;
    --device)
        [[ $# == 2 && "$2" =~ ^/dev/video[0-9]+$ ]] || fail 'Use --device /dev/videoN for a v4l2loopback device.'
        device=$2
        ;;
    --help|-h)
        printf 'Usage: bash %s [--device /dev/videoN]\n' "${0##*/}"
        exit 0
        ;;
    *) fail 'Use --help for usage.' ;;
esac

command -v v4l2-ctl >/dev/null || fail 'Install the Fedora v4l-utils package.'
[[ -c /dev/ipu7-psys0 ]] || fail 'The IPU7 PSYS module is not active. Load it with sudo modprobe intel-ipu7-psys.'

camera_data="${XDG_DATA_HOME:-$HOME/.local/share}/galaxybook-camera"
prefix="${GALAXYBOOK_ICAMERA_PREFIX:-$camera_data/intel-hal-preview}"
plugin='lib/gstreamer-1.0/libgsticamerasrc.so'
[[ -r "$prefix/$plugin" ]] || fail 'Build the userspace plugin with scripts/build-icamerasrc.sh first.'
mkdir -p "$camera_data"

sink=( videoconvert '!' autovideosink sync=false )
if [[ -n "$device" ]]; then
    info=$(LC_ALL=C v4l2-ctl --device "$device" --info) || fail "Cannot open $device."
    [[ "$info" =~ Driver[[:space:]]+name[[:space:]]*:[[:space:]]+v4l2[[:space:]]+loopback ]] || \
        fail "$device is not a v4l2loopback device."
    sink=( videoconvert '!' 'video/x-raw,format=YUY2' '!' v4l2sink "device=$device" sync=false )
fi

export LD_LIBRARY_PATH="$prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export GST_PLUGIN_PATH_1_0="$prefix/lib/gstreamer-1.0"
export GST_REGISTRY="$camera_data/gstreamer-hardware-camera.bin"

sensor=''
for node in /sys/class/video4linux/v4l-subdev*; do
    [[ -r "$node/name" ]] || continue
    if [[ $(<"$node/name") == *ov02e10* ]]; then
        sensor="/dev/${node##*/}"
        break
    fi
done
[[ -n "$sensor" ]] || fail 'The OV02E10 sensor node was not found.'

controller=( v4l2-ctl )
if [[ ! -r "$sensor" || ! -w "$sensor" ]]; then
    controller=( sudo v4l2-ctl )
fi
"${controller[@]}" -d "$sensor" --set-ctrl=horizontal_flip=0,vertical_flip=0 || \
    fail 'Could not reset the sensor flips. Close any other app using the camera and retry.'

if [[ -n "$device" ]]; then
    printf 'Sending the rotated Intel camera feed to %s. Press Ctrl+C to stop.\n' "$device"
fi

# Rotate the processed NV12 image before either output converts it for its sink.
exec gst-launch-1.0 icamerasrc '!' \
    'video/x-raw(memory:DMABuf),format=DMA_DRM,drm-format=NV12,width=1920,height=1080' '!' \
    glupload '!' glcolorconvert '!' gldownload '!' 'video/x-raw,format=NV12' '!' \
    videoflip method=rotate-180 '!' "${sink[@]}"
