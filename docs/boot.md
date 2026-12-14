# Boot and DKMS

Run this after verifying the [preview](../README.md#3-build-icamerasrc-and-verify-a-live-picture). In the tested setup the fixed-kernel RPM supplied the initial Fedora 7.3.4 module. DKMS supplied the module after booting 7.3.6. The boot helper uses an existing module for the current kernel and builds only when one is missing.

## Register the source

Prepare the source with `scripts/prepare-psys-source.sh` before copying it. If `/usr/src/galaxybook-ipu7-psys-1.0` already exists, compare it before replacing anything. A clean register looks like this from the repository directory.

```bash
bash scripts/prepare-psys-source.sh "$PWD/build/dkms-source"
sudo cp -a --no-preserve=ownership build/dkms-source \
  /usr/src/galaxybook-ipu7-psys-1.0
sudo dkms add galaxybook-ipu7-psys/1.0
```

The DKMS build needs `kernel-devel` for the running target, the loaded Fedora IPU7 core, and its BTF data. `AUTOINSTALL="no"` leaves the build to the boot service because the layout check uses the **running** kernel. Before rebooting into a new kernel, make sure that kernel’s matching `kernel-devel` is installed.

### Signing

Check the enrolled certificate and the private key file. The private key stays in its existing root-only directory.

```bash
sudo mokutil --test-key /etc/pki/akmods/certs/public_key.der
sudo test -r /etc/pki/akmods/private/private_key.priv
```

If DKMS already uses an enrolled certificate, keep your current signing configuration. On the tested Fedora setup it used the existing akmods pair. To configure that pair in DKMS, use this drop-in after both checks pass. It applies to all DKMS builds on the system.

```bash
sudo install -d /etc/dkms/framework.conf.d
sudo tee /etc/dkms/framework.conf.d/90-galaxybook-signing.conf >/dev/null <<'CONF'
mok_signing_key="/etc/pki/akmods/private/private_key.priv"
mok_certificate="/etc/pki/akmods/certs/public_key.der"
CONF
```

## Put IPU7 firmware in the initramfs

On the tested system, IPU7 probed before it could access the on-disk firmware and logged `Requesting signed firmware intel/ipu/ipu7_fw.bin failed`. Including the firmware in the boot image resolved that failure.

```bash
k=$(uname -r)
test -r /usr/lib/firmware/intel/ipu/ipu7_fw.bin.xz &&
  sudo install -D -m 0644 dracut/90-galaxybook-ipu7-firmware.conf \
    /etc/dracut.conf.d/90-galaxybook-ipu7-firmware.conf &&
  sudo dracut --force --kver "$k" &&
  sudo lsinitrd "/boot/initramfs-$k.img" | grep -F 'intel/ipu/ipu7_fw.bin'
```

## Enable and verify the boot service

```bash
sudo install -D -m 0755 systemd/galaxybook-ipu7-psys-boot \
  /usr/local/sbin/galaxybook-ipu7-psys-boot
sudo install -D -m 0644 systemd/galaxybook-ipu7-psys.service \
  /etc/systemd/system/galaxybook-ipu7-psys.service
sudo systemctl daemon-reload
sudo systemctl enable --now galaxybook-ipu7-psys.service
```

After a normal reboot, run these before manually starting any camera service.

```bash
uname -r
systemctl is-active galaxybook-ipu7-psys.service
sudo dkms status galaxybook-ipu7-psys/1.0 -k "$(uname -r)"
modinfo -F filename intel_ipu7_psys
modinfo -F signer intel_ipu7_psys
ls -l /dev/ipu7-psys0
```

The first installation's packaged PSYS may be present even when DKMS reports no build on that kernel. On the tested upgrade, DKMS status showed `installed` for Fedora `7.3.6-300.fc45.x86_64`. Run the direct preview or the relay verification again after each kernel update.

## Disable the boot integration

```bash
sudo systemctl disable galaxybook-ipu7-psys.service
```

Use a normal reboot to clear the session state. To remove a DKMS build for a specific kernel, use `sudo dkms remove galaxybook-ipu7-psys/1.0 -k KERNEL_RELEASE` after checking the exact kernel in `dkms status`. The local RPM is managed separately. Removing it may also remove the HAL because of its package dependency. Inspect any DNF removal transaction before accepting it. To drop the extra firmware file from future initramfs builds, remove the repository's dracut drop-in and rebuild the intended image.
