# Troubleshooting

## PSYS service fails and the device is absent

```bash
k=$(uname -r)
sudo journalctl -b -u galaxybook-ipu7-psys.service --no-pager
sudo journalctl -k -b --no-pager -g 'ipu7|psys|firmware|verification|Unknown symbol'
sudo dkms status galaxybook-ipu7-psys/1.0 -k "$k"
modinfo -F filename intel_ipu7_psys
modinfo -F signer intel_ipu7_psys
ls -l /dev/ipu7-psys0
```

- If the kernel reports `ENOENT` for `ipu7_fw.bin`, verify that the packaged `ipu7_fw.bin.xz` exists on disk and that `lsinitrd` lists it. Apply the [firmware configuration](boot.md#put-ipu7-firmware-in-the-initramfs) and reboot.
- If Secure Boot rejects the module, check the enrolled certificate and module signer. Use the existing MOK signing process described in [boot setup](boot.md#signing).
- If the module is missing after a kernel update, check `/lib/modules/$(uname -r)/build/Module.symvers` and the DKMS build log under `/var/lib/dkms/galaxybook-ipu7-psys/1.0/`. A layout rejection requires a source review for that kernel.
- If the sensor is missing after stream teardown or suspend, close camera clients and reboot into a known-good kernel. Capture the first relevant kernel error for diagnosis.

## Firmware package conflict

Older Negativo17 builds installed `intel-ipu8-firmware` as a dependency of `ipu7-camera-bins`. Fedora's `intel-vsc-firmware-20261124-1.fc45` began providing the same `intel/ipu/ipu8_fw.bin.xz` path, and the RPM transaction failed on duplicate ownership.

Update to a compatible camera-bins package when available and inspect the proposed DNF transaction before approving it. The newer repository index lists `0^20261123gitc538fdc-1.fc45` camera bins and no separate `intel-ipu8-firmware` RPM. Migrating an existing installation to that build has not been tested here. Check the proposed dependencies and confirm the existing HAL remains installed.

To allow other system packages to upgrade while the conflict is resolved, this one-run exclusion defers the matched firmware packages and their version-matched common package:

```bash
sudo dnf upgrade --refresh --exclude='*-firmware,linux-firmware-whence'
```

## icamerasrc missing or an undefined ScopedAtrace symbol

The packaged GStreamer plugin used during the original test had an ABI mismatch with the installed Intel HAL. Rebuild the pinned plugin against the installed `libcamhal-devel` with [the build script](../scripts/build-icamerasrc.sh). Then test through [the preview script](../scripts/preview.sh), which uses the private plugin path and registry. A new HAL package revision may require rebuilding or updating the compatible plugin source.

## Preview works but a desktop app is blank

- Close all clients, run the relay's `--verify` check, and inspect `journalctl --user -u camera-relay.service -b` if it fails.
- Check that the app selected the virtual camera and that the expected relay is writing to it. Device names and numbers can change. Check current ownership with `v4l2-ctl --list-devices` and `fuser -v`.
- Verify that the session user can open the PSYS node and the sensor subdevice. Check existing desktop ACL and udev rules. Keep device access scoped to the intended session.
- If the image is purple, upside down or has lines, retest the direct preview pipeline with explicit NV12 DMA-BUF, the GL download path and the 180-degree rotation. Compare the same scene in both apps to isolate processing from relay or display issues.

For a public issue, share the generic model, Fedora and kernel versions, package versions, the stage that failed, and a short scrubbed error excerpt.
