#!/usr/bin/env bash
set -euo pipefail

if (( $# > 0 )); then
    printf 'Usage: bash %s\nBuild an RPM from the signed PSYS module staged for the running Fedora kernel.\n' "${0##*/}" >&2
    exit 2
fi

kernel_release=$(uname -r)
if ! [[ "$kernel_release" =~ ^([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+\.fc[0-9]+)\.x86_64$ ]]; then
    printf 'Expected a stable Fedora x86_64 kernel, found %s.\n' "$kernel_release" >&2
    exit 1
fi
package_version=${BASH_REMATCH[1]}
package_release=${BASH_REMATCH[2]}.local1
module="/var/lib/galaxybook-camera/$kernel_release/intel-ipu7-psys.ko"

for tool in rpmbuild rpm2cpio cpio modinfo; do
    if ! command -v "$tool" >/dev/null; then
        printf 'Missing %s. Install rpm-build, rpm, cpio and kmod.\n' "$tool" >&2
        exit 1
    fi
done

if [[ ! -f "$module" ]]; then
    printf 'Could not find the signed module at %s.\n' "$module" >&2
    exit 1
fi
module_name=$(modinfo -F name "$module")
module_signer=$(modinfo -F signer "$module")
module_vermagic=$(modinfo -F vermagic "$module")
if [[ "$module_name" != intel_ipu7_psys || -z "$module_signer" || "${module_vermagic%% *}" != "$kernel_release" ]]; then
    printf 'Expected a signed intel_ipu7_psys module for %s.\n' "$kernel_release" >&2
    exit 1
fi

output="$PWD/galaxybook-ipu7-psys-$package_version-$package_release.x86_64.rpm"
if [[ -e "$output" || -L "$output" ]]; then
    printf 'The RPM already exists at %s. Move it before rebuilding.\n' "$output" >&2
    exit 1
fi

build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT
mkdir -p "$build_dir"/{SOURCES,SPECS,check}
install -m 0644 "$module" "$build_dir/SOURCES/intel-ipu7-psys.ko"

cat > "$build_dir/SPECS/galaxybook-ipu7-psys.spec" <<'SPEC'
# Keep the already signed module byte-for-byte intact.
%global debug_package %{nil}
%global __os_install_post %{nil}

Name:           galaxybook-ipu7-psys
Version:        %{psys_version}
Release:        %{psys_release}
Summary:        Locally built and signed Intel IPU7 PSYS module for the Galaxy Book
License:        GPL-2.0-only
Source0:        intel-ipu7-psys.ko
ExclusiveArch:  x86_64
Requires:       kernel-core-uname-r = %{psys_kernel}
Requires:       kmod
Provides:       ipu7-kmod

%description
The signed Intel IPU7 PSYS module built locally for Fedora kernel %{psys_kernel}.

%prep

%build

%install
install -D -m 0644 %{SOURCE0} %{buildroot}/usr/lib/modules/%{psys_kernel}/extra/galaxybook-ipu7/intel-ipu7-psys.ko

%post
depmod -a %{psys_kernel}

%postun
if [ -d /usr/lib/modules/%{psys_kernel} ]; then
    depmod -a %{psys_kernel}
fi

%files
%dir /usr/lib/modules/%{psys_kernel}/extra/galaxybook-ipu7
/usr/lib/modules/%{psys_kernel}/extra/galaxybook-ipu7/intel-ipu7-psys.ko
SPEC

rpmbuild -bb --define "_topdir $build_dir" \
    --define "psys_version $package_version" --define "psys_release $package_release" \
    --define "psys_kernel $kernel_release" "$build_dir/SPECS/galaxybook-ipu7-psys.spec" >&2

built_rpm="$build_dir/RPMS/x86_64/${output##*/}"
rpm2cpio "$built_rpm" | (cd "$build_dir/check" && cpio -id --quiet)
packaged_module="$build_dir/check/usr/lib/modules/$kernel_release/extra/galaxybook-ipu7/intel-ipu7-psys.ko"
if ! cmp -s "$module" "$packaged_module"; then
    printf 'The packaged module differs from the signed original.\n' >&2
    exit 1
fi
install -m 0644 "$built_rpm" "$output"
printf '%s\n' "$output"
