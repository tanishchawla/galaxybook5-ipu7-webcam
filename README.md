# Galaxy Book5 Pro 360 webcam on Fedora

Intel IPU7 hardware ISP for the built-in OmniVision OV02E10 camera on the Samsung Galaxy Book5 Pro 360 (960QHA). This repository supplies the PSYS build and Fedora integration. Fedora supplies the camera sensor and IPU7 capture driver. Intel supplies the PSYS driver, HAL, and camera tuning.

| Test | Observed on the 960QHA |
| --- | --- |
| Intel HAL preview | Fedora 45, kernel `7.3.4-300.fc45.x86_64`. Upright video, correct colours, and visibly less noise. |
| Secure Boot and DKMS | Fedora 45, kernel `7.3.6-300.fc45.x86_64`. DKMS installed the signed module and `/dev/ipu7-psys0` appeared automatically after reboot with the firmware included in the initramfs. |
| On-demand desktop relay | Camera Relay on `/dev/video0` started the Intel pipeline when a reader opened the device and stopped it after the reader closed. Kamoso showed live video. |
| Browser and privacy | Select the virtual Camera Relay device. Brave image quality and reliable Fn+F11 recovery across boots and suspend remain unverified. |

The module builds against the running kernel's IPU7 core. Keep a known-good kernel in the boot menu. The source preparation and layout checks here reproduce the tested source tree and gate new builds. The consolidated setup has not been run end to end on a clean Fedora installation.

## 1. Check the hardware and install prerequisites

Run from the Fedora desktop. Open the camera privacy switch and close apps holding the camera.

```bash
cat /sys/class/dmi/id/product_name
uname -r
lspci -nn -d 8086:645d
grep -Hi ov02e10 /sys/class/video4linux/v4l-subdev*/name
modinfo -F filename intel_ipu7
```

Expected hardware is DMI product `960QHA`, Intel PCI device `8086:645d` and the OV02E10 sensor. Resolve a missing sensor through the [Galaxy Book5 base webcam guide](https://github.com/Andycodeman/samsung-galaxy-book-linux-fixes/tree/main/webcam-fix-book5) before proceeding.

```bash
k=$(uname -r)
sudo dnf install "kernel-devel-$k" gcc make git curl elfutils-libelf-devel \
  python3 kmod dkms akmods mokutil dracut rpm-build cpio \
  intel-vsc-firmware v4l-utils gstreamer1-tools \
  gstreamer1-plugins-base gstreamer1-plugins-good
```

Check that this firmware file exists. Fedora provides its compressed form.

```bash
ls -l /usr/lib/firmware/intel/ipu/ipu7_fw.bin.xz
```

**Secure Boot.** The tested system used the existing, enrolled Fedora akmods key. Check the public certificate before building a signed module. For a fresh setup, use the Fedora guide or the instructions in `/usr/share/doc/akmods/README.secureboot` to generate and enroll your own key, then return after reboot.

```bash
sudo mokutil --test-key /etc/pki/akmods/certs/public_key.der
```

## 2. Build PSYS and install the HAL dependency

Run these commands from the repository directory on the target kernel.

```bash
bash scripts/prepare-psys-source.sh
sudo modprobe intel_ipu7
k=$(uname -r)
src="$PWD/build/galaxybook-ipu7-psys-1.0"
make -C "$src" -f dkms-build.mk target_kernel="$k"
modinfo -F vermagic "$src/drivers/media/pci/intel/ipu7/psys/intel-ipu7-psys.ko"
```

The build script checks live kernel BTF and the expected IPU7 core layouts, then passes compile-time size and offset assertions to Kbuild. A rejection requires inspecting the new Fedora kernel layout before proceeding.

The tested HAL RPM required an `ipu7-kmod` package. The local RPM step satisfies that dependency while packaging only the signed PSYS module. If the HAL and its required packages are already installed, skip signing, RPM packaging and the first DNF install below. Install the development dependencies for the plugin build.

```bash
signed="/var/lib/galaxybook-camera/$k/intel-ipu7-psys.ko"
sudo install -D -m 0644 \
  "$src/drivers/media/pci/intel/ipu7/psys/intel-ipu7-psys.ko" "$signed"
sudo "/usr/src/kernels/$k/scripts/sign-file" sha256 \
  /etc/pki/akmods/private/private_key.priv \
  /etc/pki/akmods/certs/public_key.der "$signed"
modinfo -F signer "$signed"
psys_rpm=$(bash extras/package-signed-psys.sh)
```

The third-party HAL came from the [Negativo17 IPU camera repository](https://negativo17.org/repos/ipu-camera/fedora-45/x86_64/). The following temporary repository configuration limits package selection to userspace and firmware. Review the transaction and signing-key prompt before accepting.

```bash
repo=(
  --repofrompath=ipu-camera-test,https://negativo17.org/repos/ipu-camera/fedora-45/x86_64/
  --setopt=ipu-camera-test.pkg_gpgcheck=1
  --setopt=ipu-camera-test.gpgkey=https://negativo17.org/repos/RPM-GPG-KEY-slaanesh
  '--setopt=ipu-camera-test.includepkgs=ipu7-camera-*,libcamhal*,intel-ipu8-firmware'
)
sudo dnf "${repo[@]}" install "$psys_rpm" ipu7-camera-hal libcamhal
sudo dnf "${repo[@]}" install libcamhal-devel autoconf automake libtool gcc-c++ \
  gstreamer1-plugins-base-devel 'pkgconfig(gstreamer-va-1.0)' libdrm-devel libva-devel
sudo modprobe intel_ipu7_psys
ls -l /dev/ipu7-psys0
```

The original working HAL was `0^20261021git30ad691-1.fc45`, with camera bins `0^20261021git0525cdf-1.fc45`. The repository has since moved to newer builds. Treat a fresh install with those builds as a new compatibility test. See [firmware package conflicts](docs/troubleshooting.md#firmware-package-conflict) for the older duplicate firmware issue.

## 3. Build icamerasrc and verify a live picture

```bash
bash scripts/build-icamerasrc.sh
bash scripts/preview.sh
```

The rebuilt plugin uses Intel's slim CAMHAL API and negotiates NV12 DMA-BUF. The preview downloads the processed frame through GStreamer GL and rotates it 180 degrees with the sensor flips cleared. Check colour, orientation, and motion in the preview before configuring a relay.

The working kernel and HAL logs reported `Found IPU: IPU7`, `sensors/ov02e10-uf.json` and `OV02E10_CBG202N3_LNL.aiqb`. The tuning comes from the Intel HAL packages.

## 4. Keep PSYS available over reboots and kernel updates

Follow the [DKMS and boot configuration](docs/boot.md) to install the source for DKMS, use the enrolled signing key, include the IPU7 firmware in dracut, and enable the boot service. It builds once per missing kernel module on a compatible target kernel and reports why it stops if the build fails.

## 5. Expose the camera to KDE and browsers

For the tested on-demand relay, follow the [desktop configuration](docs/desktop.md). The guide covers the existing Camera Relay monitor, creating and selecting a loopback, Kamoso, Brave, the optional privacy switch helper, and isolation of a competing relay. [Troubleshooting](docs/troubleshooting.md) covers boot logs, firmware ownership conflicts, and how to check whether the Intel pipeline is active.

## Upstream projects

- [Intel IPU7 driver](https://github.com/intel/ipu7-drivers), pinned to `be28ac0f2c2e7885858b48d24867acdd01f6219a` for the validated DKMS source.
- [Intel PSYS ABI fix](https://github.com/intel/ipu7-drivers/pull/120), patch commit `273ab7996c6c1d67fdba61db1b21bda8b98cf944`. The local [Fedora layout patch](patches/fedora-ipu7-core-layout.patch) is applied afterward and follows the Intel driver's GPL-2.0 license.
- [Intel IPU7 HAL](https://github.com/intel/ipu7-camera-hal), [Intel camera binaries](https://github.com/intel/ipu7-camera-bins), and [Intel icamerasrc](https://github.com/intel/icamerasrc/tree/fe01f98a09b7b864c36ef60a146cdc4e1bf125a6).
- [Samsung Galaxy Book Linux Fixes](https://github.com/Andycodeman/samsung-galaxy-book-linux-fixes/tree/main/webcam-fix-book5), for Camera Relay and the base webcam setup.

Driver source and tuning binaries are retrieved from their upstream projects or package repositories. Module signing uses the local machine's key.

## Related fixes

See the [Galaxy Book5 Linux overview](https://github.com/tanishchawla/galaxybook5-linux) for speakers and sensors. If Fn+F11 reattaches the sensor but the relay reports a busy device, see [NectarLink isolation and recovery](docs/nectarlink.md).
