#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Lightweight iPadOS 27 kernel artifact check for TB321FU.

The macOS baseline's check-tb321fu-kernel.py asserts symbols injected by the
device patch series (owner-root open gate, boot watchdog policy, user VA width).
Those patches are not applied in the v0.1 iPadOS minimal OS stack, so this
script only checks what is true of the plain prelinked kernel:

  * it is an arm64e kernel collection (MH_FILESET, filetype 12);
  * the root-policy anchor file (trusted-key.bin) is consistent across windows
    when scripts/policies/<build> is present;
  * it reports size / sha256 / kernel args count for the CI log.
"""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

MAGIC = 0xFEEDFACF
CPU_ARM64 = 0x0100000C
SUBTYPE_ARM64E = 2
MH_FILESET = 12


def main():
    p = argparse.ArgumentParser(prog='check-tb321fu-ipados27-kernel.py')
    p.add_argument('kernel', type=Path)
    p.add_argument('--policies', type=Path, help='device scripts/policies/<build> directory, optional')
    args = p.parse_args()

    blob = args.kernel.read_bytes()
    if len(blob) < 32:
        raise SystemExit(f'{len(blob)} bytes is no kernel')
    magic, cpu, subtype, filetype = struct.unpack_from('<4I', blob, 0)
    failures = []
    if magic != MAGIC:
        failures.append(f'magic {magic:#x} is not MH_MAGIC_64')
    if cpu != CPU_ARM64:
        failures.append(f'cputype {cpu:#x} is not arm64')
    if subtype & 0xff != SUBTYPE_ARM64E:
        failures.append(f'subtype {subtype:#x} is not arm64e')
    if filetype != MH_FILESET:
        failures.append(f'filetype {filetype} is not a kernel collection (12)')

    report = {
        'kernel': str(args.kernel),
        'bytes': len(blob),
        'mib': round(len(blob) / 1048576, 3),
        'sha256': hashlib.sha256(blob).hexdigest(),
        'magic': hex(magic), 'cputype': hex(cpu), 'subtype': hex(subtype), 'filetype': filetype,
        'policies': {},
        'failures': failures,
    }
    if args.policies and args.policies.is_dir():
        keys = {}
        for name in ('OS', 'SystemOS', 'App'):
            d = args.policies / name
            if not (d / 'manifest.header.bin').is_file():
                continue
            key = (d / 'trusted-key.bin').read_bytes() if (d / 'trusted-key.bin').is_file() else b''
            header = (d / 'manifest.header.bin').read_bytes()
            keys[name] = hashlib.sha256(key).hexdigest()
            report['policies'][name] = {
                'header_bytes': len(header),
                'key_bytes': len(key),
            }
        if len(set(keys.values())) > 1:
            failures.append('policy windows do not share one trusted-key.bin anchor')
        report['policies']['anchors'] = keys
    elif args.policies:
        report['policies']['note'] = f'{args.policies} is absent (run the userdata sign flow first)'

    print(json.dumps(report, indent=2))
    if failures:
        raise SystemExit('\n'.join(failures))


if __name__ == '__main__':
    main()