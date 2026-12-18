#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent verification of the TB321FU iPadOS boot.img.

Checks the Android v2 header layout, gzip(BootShim + SILICIUM_UEFI.fd),
the 64 MiB payload ramdisk, DTB ABL gates + splash_region, and the AVB
footer/signature.  Intended to run after build-tb321fu-bootimg.py in CI.
"""
import argparse
import gzip
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def parse_v2(image):
    if image[:8] != b'ANDROID!':
        raise ValueError('boot image magic missing')
    kernel_size, _, ramdisk_size, _, second_size, _, _, page = struct.unpack_from('<8I', image, 8)
    version = struct.unpack_from('<I', image, 40)[0]
    recovery_size = struct.unpack_from('<I', image, 1632)[0]
    dtb_size = struct.unpack_from('<I', image, 1648)[0]

    def pages(n):
        return (n + page - 1) // page * page

    kernel_at = page
    ramdisk_at = kernel_at + pages(kernel_size)
    second_at = ramdisk_at + pages(ramdisk_size)
    dtb_at = second_at + pages(second_size) + pages(recovery_size)
    return {
        'version': version, 'page': page,
        'kernel_size': kernel_size, 'ramdisk_size': ramdisk_size, 'dtb_size': dtb_size,
        'kernel': image[kernel_at:kernel_at + kernel_size],
        'ramdisk': image[ramdisk_at:ramdisk_at + ramdisk_size],
        'dtb': image[dtb_at:dtb_at + dtb_size],
    }


def fdt_nodes(blob):
    magic, total, off_struct, off_strings, _, _, _, _, size_strings, size_struct = struct.unpack_from('>10I', blob, 0)
    if magic != 0xd00dfeed:
        raise ValueError(f'bad FDT magic {magic:#x}')
    if total != len(blob):
        raise ValueError(f'FDT total {total} != {len(blob)}')
    strings = blob[off_strings:off_strings + size_strings]

    def cstr(off):
        end = strings.index(b'\0', off)
        return strings[off:end].decode()

    pos = off_struct
    stack = []
    nodes = {}
    while pos < off_struct + size_struct:
        tok = struct.unpack_from('>I', blob, pos)[0]
        pos += 4
        if tok == 1:
            end = blob.index(b'\0', pos)
            name = blob[pos:end].decode()
            pos = (end + 4) & ~3
            stack.append(name)
            path = '/' + '/'.join(part for part in stack if part)
            nodes[path] = {}
        elif tok == 2:
            stack.pop()
        elif tok == 3:
            length, nameoff = struct.unpack_from('>II', blob, pos)
            pos += 8
            data = blob[pos:pos + length]
            pos = (pos + length + 3) & ~3
            path = '/' + '/'.join(part for part in stack if part)
            nodes[path][cstr(nameoff)] = data
        elif tok == 4:
            pass
        elif tok == 9:
            break
        else:
            raise ValueError(f'unknown FDT token {tok}')
    return nodes


def main():
    parser = argparse.ArgumentParser(prog='verify-tb321fu-bootimg.py')
    parser.add_argument('boot', type=Path)
    parser.add_argument('--firmware', type=Path, required=True)
    parser.add_argument('--ramdisk', type=Path, required=True)
    parser.add_argument('--avb-key', type=Path, required=True)
    parser.add_argument('--abl-budget', type=int, default=87547904)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()

    boot = args.boot.read_bytes()
    firmware = (args.firmware / 'SILICIUM_UEFI.fd').read_bytes()
    firmware_json = json.loads((args.firmware / 'firmware.json').read_text())
    ramdisk = args.ramdisk.read_bytes()
    failures = []
    checks = {}

    def check(name, ok, detail=''):
        checks[name] = {'ok': bool(ok), 'detail': str(detail)}
        print(f'{"PASS" if ok else "FAIL"}  {name}' + (f'  [{detail}]' if detail else ''))
        if not ok:
            failures.append(name)

    check('boot.img size == 96 MiB', len(boot) == 100663296, str(len(boot)))
    parts = parse_v2(boot)
    check('header_version == 2', parts['version'] == 2, str(parts['version']))
    check('page size == 4096', parts['page'] == 4096, str(parts['page']))
    raw_kernel = gzip.decompress(parts['kernel'])
    check('kernel gzip is shim + FD', raw_kernel.endswith(firmware) and len(raw_kernel) - len(firmware) == 544,
          f'{len(raw_kernel)} bytes, shim {len(raw_kernel) - len(firmware)}')
    check('FD matches firmware.json fd_sha256', sha256(firmware) == firmware_json['fd_sha256'], sha256(firmware)[:16])
    check('ramdisk section == payload.img', parts['ramdisk'] == ramdisk, f'{len(parts["ramdisk"])} bytes sha {sha256(parts["ramdisk"])[:16]}')
    check('kernel + ramdisk within ABL budget', len(raw_kernel) + len(parts['ramdisk']) <= args.abl_budget,
          f'{len(raw_kernel) + len(parts["ramdisk"])} <= {args.abl_budget}')
    nodes = fdt_nodes(parts['dtb'])
    for path in ('/', '/soc/cache-controller@25000000', '/__symbols__', '/reserved-memory', '/reserved-memory/splash_region'):
        check(f'DTB node {path}', path in nodes)
    splash = nodes.get('/reserved-memory/splash_region', {})
    check('splash_region label == cont_splash_region', splash.get('label', b'\0').rstrip(b'\0') == b'cont_splash_region')
    reg = struct.unpack('>4I', splash.get('reg', b'')) if len(splash.get('reg', b'')) == 16 else None
    check('splash_region reg == 0xd5100000 + 0x2b00000', reg == (0, 0xd5100000, 0, 0x2b00000), repr(reg))
    check('DTB region_country == PRC', nodes.get('/', {}).get('region_country', b'\0').rstrip(b'\0') == b'PRC')
    check('DTB msm-id 241:20000', nodes.get('/', {}).get('qcom,msm-id') == struct.pack('>2I', 0x241, 0x20000))
    check('DTB board-id 0:0', nodes.get('/', {}).get('qcom,board-id') == struct.pack('>2I', 0, 0))
    check('AVB footer magic', boot[-64:-60] == b'AVBf', repr(boot[-64:-60]))
    r = subprocess.run(['avbtool', 'info_image', '--image', str(args.boot)], capture_output=True, text=True)
    check('avbtool info_image parses footer', r.returncode == 0, (r.stdout.strip().splitlines()[-1] if r.stdout else r.stderr[:120]))
    r2 = subprocess.run(['avbtool', 'verify_image', '--image', str(args.boot), '--key', str(args.avb_key)],
                        capture_output=True, text=True)
    check('avbtool verify_image with AOSP testkey', r2.returncode == 0,
          ((r2.stdout or '') + (r2.stderr or '')).strip().splitlines()[-1] if (r2.stdout or r2.stderr) else '')
    report = {'boot_sha256': sha256(boot), 'boot_bytes': len(boot),
              'kernel_image_size': len(raw_kernel), 'ramdisk_sha256': sha256(parts['ramdisk']),
              'dtb_sha256': sha256(parts['dtb']), 'checks': checks,
              'result': 'PASS' if not failures else 'FAIL', 'failures': failures}
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'result': report['result'], 'failures': failures}))
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()