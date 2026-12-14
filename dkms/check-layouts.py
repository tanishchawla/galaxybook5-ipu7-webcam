#!/usr/bin/env python3
"""Check the running Fedora IPU7 core and generate compile-time guards for PSYS."""
from pathlib import Path
import platform
import re
import struct
import sys

import btf_probe

CORE_FIELDS = {
    "pdev": 0, "devices": 8, "isys": 24, "psys": 32, "buttress": 40,
    "cpd_fw": 256, "cpd_fw_name": 264, "fw_code_region": 272, "base": 280,
    "pb_base": 288, "hw_ver": 296, "ipc_reinit": 297, "secure_mode": 298,
    "ipu7_bus_ready_to_probe": 299,
}
BUS_FIELDS = {
    "auxdev": 0, "auxdrv": 864, "auxdrv_data": 872, "list": 880,
    "subsys": 896, "pdata": 904, "mmu": 912, "isp": 920, "ctrl": 928,
    "dma_mask": 936, "fw_sgt": 944, "fw_entry": 960, "syscom": 968,
    "boot_config": 976, "boot_config_dma_addr": 984, "boot_config_size": 992,
}
REQUIRED = {
    "ipu7_device": (304, CORE_FIELDS),
    "ipu7_bus_device": (1000, BUS_FIELDS),
}
SHARED_TYPES = set(REQUIRED) | {
    "ipu_buttress", "ipu_buttress_ctrl", "ipu_buttress_ipc", "ipu7_mmu",
    "ipu7_mmu_info", "ipu7_syscom_context", "ipu7_hw_variants", "ipu7_mmu_hw",
    "ipu7_mmu_pdata", "ipu7_psys_pdata", "ipu_psys_internal_pdata", "ipu7_auxdrv_data",
}


def read_layouts(btf):
    btf_probe.TARGETS = SHARED_TYPES
    strings, _, kernel = btf_probe.parse_btf((btf / "vmlinux").read_bytes())
    _, _, module = btf_probe.parse_btf((btf / "intel_ipu7").read_bytes(), strings)
    layouts = {}
    for name, size, fields in kernel + module:
        layout = (size, fields)
        if name in layouts and layouts[name] != layout:
            raise ValueError(f"Conflicting kernel layouts for {name}")
        layouts[name] = layout
    return layouts


def validate_layouts(layouts):
    for name, (expected_size, expected_fields) in REQUIRED.items():
        if name not in layouts:
            raise ValueError(f"Kernel BTF is missing {name}")
        size, fields = layouts[name]
        actual = {member: bits // 8 for member, bits, width in fields
                  if not width and bits % 8 == 0}
        if size != expected_size or actual != expected_fields:
            raise ValueError(f"The running kernel's {name} layout differs from the tested layout")


def write_assertions(psys, layouts):
    lines = [
        "/* Compile against the layouts validated from the running kernel. */",
        "#include <linux/build_bug.h>",
        "#include <linux/stddef.h>",
        '#include "../ipu7.h"',
        '#include "../ipu7-bus.h"',
        '#include "../ipu7-mmu.h"',
        '#include "../ipu7-syscom.h"',
    ]
    for name, (size, fields) in sorted(layouts.items()):
        lines.append(f'static_assert(sizeof(struct {name}) == {size}, "{name} size");')
        for field, bits, width in fields:
            if not field or width or bits % 8:
                continue
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field):
                raise ValueError("Invalid kernel BTF member name")
            offset = bits // 8
            lines.append(f'static_assert(offsetof(struct {name}, {field}) == {offset}, "{name}.{field} offset");')
    (psys / "galaxybook-abi-check.c").write_text("\n".join(lines) + "\n")
    makefile = psys / "Makefile"
    content = makefile.read_text()
    entry = "intel-ipu7-psys-objs += galaxybook-abi-check.o"
    if entry not in content.splitlines():
        makefile.write_text(content.rstrip() + "\n\n" + entry + "\n")


def main(target):
    running = platform.release()
    if running != target or not re.fullmatch(r"7\.3\.\d+-\d+\.fc45\.x86_64", running):
        raise ValueError(f"Boot the target Fedora 45 7.3.x x86_64 kernel before building ({running=}, {target=})")
    if Path("/sys/class/dmi/id/product_name").read_text().strip() != "960QHA":
        raise ValueError("The source layout checks target Samsung 960QHA")
    btf = Path("/sys/kernel/btf")
    if not (btf / "intel_ipu7").is_file():
        raise ValueError("Load Fedora's intel_ipu7 core and verify it exposes kernel BTF")
    layouts = read_layouts(btf)
    validate_layouts(layouts)
    write_assertions(Path("drivers/media/pci/intel/ipu7/psys"), layouts)
    print(f"Validated the running IPU7 core layouts for {target}")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("Usage: python3 check-layouts.py KERNEL_RELEASE")
        main(sys.argv[1])
    except (OSError, ValueError, struct.error) as exc:
        sys.exit(f"PSYS build check: {exc}")
