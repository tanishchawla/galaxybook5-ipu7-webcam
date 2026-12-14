# KDE and browser camera configuration

Complete the [direct preview](../README.md#3-build-icamerasrc-and-verify-a-live-picture) first.

## On-demand Camera Relay

The tested desktop setup used the [Galaxy Book5 Camera Relay monitor](https://github.com/Andycodeman/samsung-galaxy-book-linux-fixes/tree/main/webcam-fix-book5) installed as `/usr/local/bin/camera-relay-monitor`, alongside its user `camera-relay.service` and a v4l2loopback device. Follow that project's relay installation instructions to provide those components. The local installer changes the existing service's capture command to Intel HAL. It installs a per-user Kamoso launcher and keeps the upstream relay executable for rollback.

```bash
sudo dnf install kamoso pipewire-gstreamer v4l-utils
test -x /usr/local/bin/camera-relay-monitor
systemctl --user cat camera-relay.service
v4l2-ctl --list-devices
```

Close Kamoso, browser camera tabs, and any standalone preview. Use the device that `v4l2-ctl --list-devices` identifies as **Camera Relay**. The tested relay used `/dev/video0`. Check the label again after driver or loopback changes because video numbers can move.

```bash
relay_device=/dev/video0  # Set this to your existing Camera Relay loopback.
v4l2-ctl -d "$relay_device" --info
python3 extras/galaxybook-hardware-camera-v10.py --install --device "$relay_device"
python3 extras/galaxybook-hardware-camera-v10.py --verify
```

With other camera clients closed, the verification checks three states.

1. The relay monitor is active and Intel capture is idle.
2. Opening the virtual camera starts the Intel pipeline.
3. Closing the reader stops the Intel pipeline.

Open **Kamoso** normally after verifying. The launcher selects the PipeWire node matching the loopback and updates Kamoso's saved numeric device ID each time.

In Brave or Chromium, select **Camera Relay** in both the browser's camera selector and the meeting website. The selected source name can be identical to the former software relay. Camera selection and image quality vary by browser build. The historical verification confirmed the on-demand pipeline and Kamoso, with Brave image quality still unresolved.

If only the direct preview is needed, use `bash scripts/preview.sh`. A separate manual test can use `bash scripts/preview.sh --device /dev/videoN` with a different reserved v4l2loopback. The preview validates that the destination is a loopback before writing. Keep a single producer for a given device.

## Existing hardware-device service

An earlier manual relay used a second v4l2loopback device at `/dev/video42`. Its `galaxybook-camera-devices.service` loaded `intel-ipu7-psys` and `v4l2loopback`, then ran `v4l2loopback-ctl add -n "Galaxy Book Hardware Camera" -x 1 /dev/video42` if the device was absent. The on-demand setup above uses the Camera Relay loopback from the upstream installer. Inspect existing devices before choosing a producer.

## Optional Fn+F11 integration

The experimental [privacy helper](../extras/galaxybook-camera-privacy-v1.py) watches the Samsung camera-cover switch and reconciles the OV02E10 sensor driver's binding. It controls the camera only. Closing privacy stops the relay before detaching the sensor. Reopening privacy attempts to bind the sensor and restore the prior relay state.

The helper was installed as `galaxybook-camera-privacy-v1.service`. Closing and reopening worked in a Kamoso test, but later testing found intermittent reopen and competing-relay issues. Establish stable capture first and close camera clients before changing the sensor's binding. This helper is optional and uses administrator privileges.

```bash
python3 extras/galaxybook-camera-privacy-v1.py --status
# Optional installation, from the logged-in Plasma account
python3 extras/galaxybook-camera-privacy-v1.py
```

Verify state with the status command and a newly opened preview. If stop or reopen hangs, close camera clients and reboot. The `--remove` command restores sensor binding owned by the helper and removes its service.

Where another app or relay competes for the loopback, inspect the device owner and the competing unit. In the tested session, the unrestricted NectarLink autostart was masked and its isolated user unit had `InaccessiblePaths=/dev/video0`. That configuration blocked that unit from the specific loopback path. A separate app instance and other device nodes are outside that one-path setting. Inspect the effective unit and processes on your own system before relying on it.

```bash
sudo fuser -v /dev/video0
systemctl --user show nectarlink-relay-isolated.service -p InaccessiblePaths
```

## Roll back the desktop wrapper

```bash
python3 extras/galaxybook-hardware-camera-v10.py --remove
```

The script restores backed-up user settings and service state. Its removal check preserves any affected files you edited after installation.

## When reopening leaves a black or corrupted preview

Follow the [NectarLink diagnosis, minimized autostart and rollback](nectarlink.md). The v11 monitor experiment accepted busy buffers but produced corrupted frames and was removed. Keep the v10 monitor configuration.

The older libcamera 0.7.2 software pipeline used OV02E10 colour matrices and an exposure target trial of 2.1, later returned to 1.7. Colour and brightness improved, but moving grain persisted at maximum observed analogue gain. CPU processing removed lines in a preview, median filtering lagged and the FFmpeg denoise comparison showed little difference. These trials are historical. The Intel HAL path uses its own processing. Applying those YAML edits is unnecessary for this guide.
