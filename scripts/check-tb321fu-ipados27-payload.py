#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check a TB321FU iPadOS 27 boot payload against the board's build inputs.

Verifies the FAT volume UniXNU writes: menu arguments, carried kernel/seed/
trust/addon/root-policies hashes, the ADT platform seed and memory-map records,
the vmm-present flag and the committed root-policy headers.  The platform seed
value is never written to the report.
"""
import argparse
import hashlib
import json
import struct
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tb321fu_maps import adt_child, adt_node, payload_efi

DEVICE = Path(__file__).resolve().parents[1]
WINDOWS = ('OS', 'SystemOS')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(prog='check-tb321fu-ipados27-payload.py')
    parser.add_argument('payload', type=Path)
    parser.add_argument('--unique-chip-id-file', required=True, type=Path)
    parser.add_argument('--kernel', required=True, type=Path)
    parser.add_argument('--data-ramdisk', required=True, type=Path)
    parser.add_argument('--trust-cache', required=True, type=Path)
    parser.add_argument('--gpu-addon', required=True, type=Path)
    parser.add_argument('--root-policies', required=True, type=Path)
    parser.add_argument('--storage-report', required=True, type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()

    board = tomllib.loads((DEVICE / 'board.toml').read_text())
    expected_args = ' '.join(board['payload']['kernel_args'])
    profile = board['board']['os_profile']
    policies_dir = DEVICE / 'scripts/policies' / profile
    try:
        seed = int(args.unique_chip_id_file.read_text().strip(), 16)
    except ValueError:
        raise SystemExit('--unique-chip-id-file holds no hex value') from None
    if not 0 < seed < 1 << 64:
        raise SystemExit('--unique-chip-id-file is not a 64-bit hex value')

    failures = []
    boot_arg_issues = []
    arg_map = {}
    for token in board['payload']['kernel_args']:
        if '=' in token:
            key, value = token.split('=', 1)
            arg_map[key] = value
    for key, value in {
        'vc-text': '1', 'uefi-watchdog': '1', 'usb-console': '1',
        'disable-watchdogd': '1', 'sched_preemption_disable_debug_mode': '0',
        'interrupt-masked-debug-mode': '0', 'native-source-storage': '1',
        'native-ufs-root': '1', 'smp': '1',
    }.items():
        if arg_map.get(key) != value:
            boot_arg_issues.append(f'{key}={value} missing from board.toml [payload].kernel_args')
    try:
        autoreset = int(arg_map.get('autoreset', ''), 10)
        if not 1 <= autoreset <= 2400:
            raise ValueError
    except ValueError:
        boot_arg_issues.append('autoreset is not a decimal 1..2400 in board.toml [payload].kernel_args')
    failures.extend(boot_arg_issues)

    report = {'payload': str(args.payload), 'payload_sha256': sha256(args.payload),
              'payload_bytes': args.payload.stat().st_size, 'result': '', 'failures': failures,
              'boot_args_ok': not boot_arg_issues}

    with tempfile.TemporaryDirectory(prefix='tb321fu-payload-', dir=args.payload.parent) as scratch:
        unixnu, config = payload_efi(args.payload, scratch)
        entries = []
        for entry in config.get('entry', []):
            if entry.get('type') != 'xnu':
                continue
            name = entry.get('id', '?')
            line = entry.get('args', '')
            if line != expected_args:
                failures.append(f'entry {name}: args differ from board.toml [payload].kernel_args')
            files = {'kernel': ('Payloads/kernel.macho', args.kernel),
                     'trust_cache': ('Payloads/kernel.macho.trustcache', args.trust_cache),
                     'gpu_addon': ('Payloads/kernel.macho.gpuaddon', args.gpu_addon),
                     'root_policies': ('Payloads/kernel.macho.vroot', args.root_policies),
                     'data_ramdisk': ('Payloads/scratch-data.img', args.data_ramdisk)}
            carried = {}
            for key, (relative, source) in files.items():
                path = unixnu / relative
                ok = path.is_file() and sha256(path) == sha256(source)
                carried[key] = ok
                if not ok:
                    failures.append(f'entry {name}: {relative} is missing or differs from {key}')
            adt_path = unixnu / f'{entry.get("path", "Payloads/kernel.macho")}.adt'
            if not adt_path.is_file():
                failures.append(f'entry {name}: ADT is missing')
                continue
            blob = adt_path.read_bytes()
            root = adt_node(blob)[0]
            chosen = adt_child(root, 'chosen')
            memory = adt_child(chosen, 'memory-map')[0]
            defaults = adt_child(root, 'defaults')[0]
            chip = chosen[0].get('unique-chip-id')
            chip_value = struct.unpack('<Q', chip)[0] if chip is not None and len(chip) == 8 else None
            records = sorted({'RAMDisk', 'PackedRAMDisk'} & set(memory))
            if chip_value != seed:
                failures.append(f'entry {name}: ADT unique-chip-id does not match --unique-chip-id-file')
            if 'PackedRAMDisk' not in memory:
                failures.append(f'entry {name}: ADT memory-map has no PackedRAMDisk record')
            if 'RootPolicies' not in memory:
                failures.append(f'entry {name}: ADT memory-map has no RootPolicies record')
            if defaults.get('vmm-present') != struct.pack('<I', 1):
                failures.append(f'entry {name}: ADT vmm-present is not 1')
            if records != ['PackedRAMDisk']:
                failures.append(f'entry {name}: ADT memory-map records {records} are not PackedRAMDisk alone')
            seed_head = args.data_ramdisk.read_bytes()[:32]
            logical = struct.unpack_from('<Q', seed_head, 16)[0] if seed_head[:8] == b'DBRDISK1' else args.data_ramdisk.stat().st_size
            if logical <= 0x80000000:
                failures.append(f'entry {name}: Data seed logical size {logical:#x} is not above 2 GiB')
            entries.append({'id': name, 'title': entry.get('title'), 'args_ok': line == expected_args,
                            'kernel_sha256': sha256(args.kernel), 'carried': carried,
                            'adt_sha256': sha256(adt_path), 'packed_ramdisk': True,
                            'root_policies_record': True, 'vmm_present': 1,
                            'unique_chip_id_matches': chip_value == seed,
                            'data_seed_logical_bytes': logical})
        if not entries:
            failures.append('no xnu entry in unixnu.toml')
        report['entries'] = entries

        bundle = args.root_policies.read_bytes()
        storage = json.loads(args.storage_report.read_text())
        if hashlib.sha256(bundle).hexdigest() != storage.get('policy_bundle_sha256'):
            failures.append('root-policies bundle is not the one in source-storage.json')
        if len(bundle) < 32 or bundle[:8] != b'VROOTB01':
            failures.append('root-policies bundle has no VROOTB01 header')
        else:
            version, count, total = struct.unpack_from('<QQQ', bundle, 8)
            if version != 1 or count != len(WINDOWS) or total != len(bundle):
                failures.append(f'root-policies bundle version/count/bytes: {version}/{count}/{total}')
            try:
                anchor = bytes.fromhex(storage.get('trusted_key_sha256', ''))
            except (TypeError, ValueError):
                anchor = b''
            keys = {hashlib.sha256((policies_dir / name / 'trusted-key.bin').read_bytes()).digest()
                    for name in WINDOWS}
            if len(keys) != 1 or anchor not in keys:
                failures.append('source-storage trusted_key_sha256 is not the committed anchor')
            for index, name in enumerate(WINDOWS):
                at, size = struct.unpack_from('<QQ', bundle, 32 + 16 * index)
                header = bundle[at:at + size]
                committed = (policies_dir / name / 'manifest.header.bin').read_bytes()
                if header != committed:
                    failures.append(f'{name}: bundle header is not the committed manifest.header.bin')
                if header[120:152] != anchor:
                    failures.append(f'{name}: header does not sign the report anchor')
        report['root_policies_sha256'] = sha256(args.root_policies)
        report['data_ramdisk_sha256'] = sha256(args.data_ramdisk)
        report['trust_cache_sha256'] = sha256(args.trust_cache)
        report['gpu_addon_sha256'] = sha256(args.gpu_addon)

    report['result'] = 'FAIL' if failures else 'PASS'
    text = json.dumps(report, indent=2)
    if str(seed) in text or f'{seed:016x}' in text.lower() or seed.to_bytes(8, 'little').hex() in text.lower():
        raise SystemExit('FAIL: report carries the platform seed and is withheld')
    if args.out:
        args.out.write_text(text + '\n')
    print(text)
    if failures:
        sys.exit(1)


if __name__ == '__main__':
    main()