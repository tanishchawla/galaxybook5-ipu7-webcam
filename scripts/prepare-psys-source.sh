#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "$0")/.." && pwd)
destination=$(realpath -m -- "${1:-$root/build/galaxybook-ipu7-psys-1.0}")
if [[ -e "$destination" || -L "$destination" ]]; then
    printf 'Build directory already exists: %s\n' "$destination" >&2
    exit 1
fi

stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
driver=be28ac0f2c2e7885858b48d24867acdd01f6219a
patch=273ab7996c6c1d67fdba61db1b21bda8b98cf944
curl -fLSs --retry 2 "https://codeload.github.com/intel/ipu7-drivers/tar.gz/$driver" -o "$stage/driver.tar.gz"
curl -fLSs --retry 2 "https://github.com/intel/ipu7-drivers/commit/$patch.patch" -o "$stage/psys.patch"
(
    cd "$stage"
    sha256sum -c <<'CHECKSUMS'
025d8a4731c103679e655e0ba33ea7fb925fdb06d3eeae4e2bae93abf47779ee  driver.tar.gz
e8696038f9f902b5d8b129b73cfb29fcee0173dfb122fb2af40563f41652277f  psys.patch
CHECKSUMS
)
mkdir "$stage/source"
tar -xzf "$stage/driver.tar.gz" -C "$stage/source" --strip-components=1
git -C "$stage/source" apply "$stage/psys.patch" "$root/patches/fedora-ipu7-core-layout.patch"
install -m 0644 "$root"/dkms/{btf_probe.py,check-layouts.py,dkms-build.mk,dkms.conf} "$stage/source/"
mkdir -p -- "$(dirname -- "$destination")"
mv -T -- "$stage/source" "$destination"
printf 'Prepared PSYS source in %s\n' "$destination"
