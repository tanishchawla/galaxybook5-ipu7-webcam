# Keep NectarLink phone integration running alongside Camera Relay

On the tested KDE session, Fn+F11 successfully rebound the sensor. The relay then repeatedly failed to set 1920×1080 YUYV because another process held the loopback. Disabling NectarLink's virtual camera setting alone left its minimized XDG autostart instance running outside the isolated service.

## Diagnose the process first

Close camera apps and browser tabs. Check that the privacy switch is open. Verify the label of the virtual device before using these examples.

```bash
v4l2-ctl --list-devices
sudo cat /run/galaxybook-camera-privacy-v1/health.json
systemctl --user stop camera-relay.service
sudo fuser -v /dev/video0
systemctl --user status app-nectarlink@autostart.service --no-pager
```

The privacy JSON exists only with the optional helper. Open corresponds to `closed: false` and `bound: true`. For a holder reported by fuser, inspect `cat /proc/PID/cgroup` with its current PID. PipeWire can be a legitimate client. The older `/dev/video42` was a Galaxy Book test loopback. Leave unrelated devices alone.

If the holder is unrelated, resume with `systemctl --user start camera-relay.service` and investigate that client. Use the following only if the competing unit and executable match and Camera Relay is `/dev/video0`.

## Set up a single minimized autostart

Save any in-progress phone transfers. Quit other NectarLink instances. Check for prior overrides with `systemctl --user cat nectarlink-relay-isolated.service`. Skip file creation if the existing service and drop-ins already match. The example combines the tested unit and minimized launch override.

```bash
(
  set -euC
  test -x /usr/lib/nectarlink/nectarlink-desktop
  grep -Fxq 'Camera Relay' /sys/class/video4linux/video0/name
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/nectarlink-relay-isolated.service" <<'UNIT'
[Unit]
Description=NectarLink with Camera Relay access blocked
PartOf=graphical-session.target

[Service]
Type=exec
PrivateUsers=yes
InaccessiblePaths=/dev/video0
ExecStart=/usr/lib/nectarlink/nectarlink-desktop --minimized
Restart=on-failure
RestartSec=3s

[Install]
WantedBy=graphical-session.target
UNIT
)
```

After verifying the file, replace the duplicate startup route.

```bash
systemctl --user daemon-reload
systemctl --user mask --now app-nectarlink@autostart.service &&
  systemctl --user enable --now nectarlink-relay-isolated.service
systemctl --user reset-failed camera-relay.service
systemctl --user start camera-relay.service
systemctl --user is-active nectarlink-relay-isolated.service camera-relay.service
sudo fuser -v /dev/video0
```

This blocks the service's direct access to that path. It does not revoke portal access or cover separate processes launched outside that unit. Recheck the path after device renumbering. Avoid the legacy relay tray's manual Start button.

## Acceptance test and undo

The last check showed only PipeWire and the relay monitor holding the device. After a fresh login, confirm phone integration, repeat the owner check, open Kamoso, close privacy, close Kamoso, reopen privacy and reopen Kamoso. Check for live frames. Repeat after suspend. These full-cycle checks remain pending. A running monitor alone is insufficient.

To undo only the new setup created here, stop the isolated instance with `systemctl --user disable --now nectarlink-relay-isolated.service`, remove just the new unit file, run `systemctl --user unmask app-nectarlink@autostart.service` and `systemctl --user daemon-reload`, then log in again. This can reintroduce the original conflict.
