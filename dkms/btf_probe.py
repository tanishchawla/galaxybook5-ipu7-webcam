#!/usr/bin/env python3
"""Read-only IPU7 compatibility probe v1. No installs, loads, or system changes.

Reads running-kernel BTF metadata and module identification. This inventories
shared structure layouts; it does not certify PSYS runtime compatibility.
"""
from pathlib import Path
import hashlib
import platform
import shutil
import struct
import subprocess

TARGETS = {'ipu7_device', 'ipu7_bus_device'}
EXTRA = {1: 4, 2: 0, 3: 12, 4: None, 5: None, 6: None, 7: 0,
         8: 0, 9: 0, 10: 0, 11: 0, 12: 0, 13: None, 14: 4,
         15: None, 16: 0, 17: 4, 18: 0, 19: None}
UNIT = {4: 12, 5: 12, 6: 8, 13: 8, 15: 12, 19: 12}


def parse_btf(data, base_strings=b''):
    if len(data) < 24:
        raise ValueError('Truncated BTF header')
    fields = struct.unpack_from('<HBB5I', data)
    magic, version, flags, hlen, toff, tlen, soff, slen = fields
    if magic != 0xeb9f or version != 1 or hlen < 24:
        raise ValueError('Unsupported BTF header')
    start, end = hlen + toff, hlen + toff + tlen
    ss, se = hlen + soff, hlen + soff + slen
    if start < hlen or max(end, se) > len(data):
        raise ValueError('BTF section outside file')
    strings = data[ss:se]

    def name(offset):
        if offset < len(base_strings):
            table = base_strings
        else:
            offset -= len(base_strings)
            table = strings
        if offset >= len(table):
            raise ValueError('BTF name outside string section')
        stop = table.find(b'\0', offset)
        if stop < 0:
            raise ValueError('Unterminated BTF name')
        return table[offset:stop].decode('utf-8', errors='replace')

    pos, count, found = start, 0, []
    while pos < end:
        if pos + 12 > end:
            raise ValueError('Truncated BTF type')
        noff, info, size = struct.unpack_from('<III', data, pos)
        kind, vlen, kflag = (info >> 24) & 31, info & 65535, info >> 31
        if kind not in EXTRA:
            raise ValueError(f'Unsupported BTF kind {kind}')
        extra = UNIT[kind] * vlen if EXTRA[kind] is None else EXTRA[kind]
        if pos + 12 + extra > end:
            raise ValueError('BTF type payload outside type section')
        if kind == 4:
            typename = name(noff)
            if typename in TARGETS:
                members = []
                for i in range(vlen):
                    mnoff, type_id, offset = struct.unpack_from('<III', data, pos+12+i*12)
                    width = offset >> 24 if kflag else 0
                    bits = offset & 0xffffff if kflag else offset
                    members.append((name(mnoff), bits, width))
                found.append((typename, size, members))
        count += 1
        pos += 12 + extra
    return strings, count, found


def module_info(module, field):
    if not shutil.which('modinfo'):
        return 'modinfo unavailable'
    try:
        r = subprocess.run(['modinfo', '-F', field, module], text=True,
                           capture_output=True, timeout=10, check=False)
        return r.stdout.strip() or '(not available)'
    except (OSError, subprocess.TimeoutExpired) as e:
        return type(e).__name__


def main():
    print('GalaxyBook IPU7 compatibility probe v1 — READ ONLY', flush=True)
    release = platform.release()
    print('Kernel:', release)
    print('Matching build directory:', Path('/lib/modules', release, 'build').is_dir())
    print('Processing devices:', ', '.join(str(p) for p in Path('/dev').glob('ipu*')) or '(none)')
    for mod in ('intel_ipu7', 'intel_ipu7_isys', 'intel_ipu7_psys'):
        print(f'{mod}: loaded={Path("/sys/module", mod).exists()}')
        for field in ('filename', 'vermagic', 'signer'):
            print(f'  {field}: {module_info(mod, field)}')
    base_path = Path('/sys/kernel/btf/vmlinux')
    try:
        data = base_path.read_bytes()
        base_strings, count, found = parse_btf(data)
    except (OSError, ValueError, struct.error) as e:
        print('Kernel BTF unavailable:', str(e))
        print('No changes made. Share this output; another metadata route is needed.')
        return
    print('Kernel BTF SHA256:', hashlib.sha256(data).hexdigest())
    sources = [('vmlinux', found)]
    for mod in ('intel_ipu7', 'intel_ipu7_isys'):
        path = Path('/sys/kernel/btf', mod)
        if not path.exists():
            print(f'{mod}: no module BTF metadata')
            continue
        try:
            raw = path.read_bytes()
            _, _, found = parse_btf(raw, base_strings)
            print(f'{mod} BTF SHA256:', hashlib.sha256(raw).hexdigest())
            sources.append((mod, found))
        except (OSError, ValueError, struct.error) as e:
            print(f'{mod} BTF could not be decoded:', str(e))
    matches = 0
    for source, found in sources:
        for typename, size, members in found:
            matches += 1
            print(f'\nSTRUCT {typename}: size={size} bytes; source={source}')
            for name, bits, width in members:
                where = str(bits // 8) if bits % 8 == 0 else f'{bits // 8}+{bits % 8}/8'
                suffix = f'; bitfield width={width}' if width else ''
                print(f'  byte {where:>6}: {name}{suffix}')
    if not matches:
        print('No target IPU7 structure definitions found in available BTF.')
    print('\nNo modules built, installed, loaded, unloaded or reconfigured.')
    print('This report is evidence for review, not a runtime compatibility PASS.')


if __name__ == '__main__':
    main()
