"""Boot payload: the FAT volume that becomes the ramdisk of the boot image.

The volume is what UniXNU reads at boot: its config, the kernel Mach-O (optionally with the panic
screen patched into a copy), the device tree sidecar the board script generates, and optionally the
trust cache and the Data ramdisk seed. The loader (DarwinBoot) is part of the firmware volume.

Inputs that are not in a repository are options: the prelinked kernel (default: the output of
"build kernel"), --trust-cache, --data-ramdisk and the platform seed --unique-chip-id.
The volume is written with mtools, without mounting, so it is the same on every run.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
from pathlib import Path

from . import padgate
from .owner_data import verify_payload_inputs
from .util import Error, expand, log, run, sha256_file, tool

EPOCH = 315532800   # 1980-01-01, the first FAT timestamp; keeps the volume reproducible


def paths(ctx):
    out = ctx.work / 'payload'
    return out, out / 'payload.img', out / 'payload.json'


def check_args(arguments):
    for value in arguments:
        if not re.fullmatch(r'[A-Za-z0-9_.\-]+(=[A-Za-z0-9_.,\-]+)?', value):
            raise Error(f'unsupported kernel argument: {value}')
    line = ' '.join(arguments)
    # DarwinBoot copies the command line into a 1024-byte buffer and refuses a longer one.
    if len(line) > 1000:
        raise Error(f'the kernel command line is {len(line)} bytes; the limit is 1000')
    return line


def check_native_root(kernel, arguments):
    """Refuse the known bare-metal AMFI panic before the volume is written."""
    values = {}
    for argument in arguments:
        key, separator, value = argument.partition('=')
        if separator:
            values.setdefault(key, []).append(value)
    if '1' not in values.get('native-ufs-root', []):
        return
    if values.get('sheng-pmgr') != ['2']:
        raise Error('native UFS root boot needs exactly one sheng-pmgr=2; the unchanged target AMFI otherwise panics with No PMGR')
    symbols = run([tool('llvm-nm', 'brew install llvm'), '--defined-only', kernel], capture=True)
    if not any(line.split()[-1:] == ['_sheng_pmgr_run'] for line in symbols.splitlines()):
        raise Error('the native UFS root kernel lacks the linked sheng PMGR integration')


def kernel_segments(kernel):
    data = kernel.read_bytes()
    if len(data) < 32 or struct.unpack_from('<I', data, 0)[0] != 0xfeedfacf:
        raise Error(f'{kernel} is not a little-endian 64-bit Mach-O')
    ncmds = struct.unpack_from('<I', data, 16)[0]
    cursor = 32
    result = []
    for _ in range(ncmds):
        if cursor + 8 > len(data):
            raise Error(f'{kernel} has a truncated Mach-O load-command table')
        command, size = struct.unpack_from('<II', data, cursor)
        if size < 8 or cursor + size > len(data):
            raise Error(f'{kernel} has a malformed Mach-O load command')
        if command == 0x19:
            if size < 72:
                raise Error(f'{kernel} has a truncated LC_SEGMENT_64 command')
            name = data[cursor + 8:cursor + 24].split(b'\0', 1)[0].decode('ascii')
            values = struct.unpack_from('<QQQQ', data, cursor + 24)
            result.append((name, hex(values[0]), *values[1:]))
        cursor += size
    return result


def check_board_kernel_baseline(spec, kernel, arguments, line):
    """Enforce the board's versioned kernel, argument and segment baseline."""
    data = kernel.read_bytes()
    for marker, wanted in spec.get('required_kernel_marker_counts', {}).items():
        count = data.count(marker.encode('ascii'))
        if count != wanted:
            raise Error(f'kernel marker {marker!r} occurs {count} times; board baseline requires {wanted}')
    values = {}
    for argument in arguments:
        key, separator, value = argument.partition('=')
        values.setdefault(key, []).append(value if separator else None)
    for key, wanted in spec.get('required_kernel_arg_values', {}).items():
        actual = values.get(key, [])
        if actual != [wanted]:
            raise Error(f'kernel argument {key!r} is {actual!r}; board baseline requires exactly {wanted!r}')
    allowed_additions = set(spec.get('allowed_kernel_arg_additions', []))
    for addition in allowed_additions:
        if arguments.count(addition) > 1:
            raise Error(f'allowed kernel argument addition {addition!r} occurs more than once')
    baseline_arguments = [argument for argument in arguments if argument not in allowed_additions]
    expected_args = spec.get('kernel_args_sha256')
    args_digest = hashlib.sha256(' '.join(baseline_arguments).encode()).hexdigest()
    if expected_args and args_digest != expected_args:
        raise Error(f'kernel argument baseline hash {args_digest} != {expected_args}')
    expected_segments = spec.get('kernel_segments_sha256')
    segments = kernel_segments(kernel)
    segments_digest = hashlib.sha256(json.dumps(segments, separators=(',', ':')).encode()).hexdigest()
    if expected_segments and segments_digest != expected_segments:
        raise Error(f'kernel segment baseline hash {segments_digest} != {expected_segments}')
    required_symbols = spec.get('required_kernel_symbols', [])
    if required_symbols:
        symbols = run([tool('llvm-nm', 'brew install llvm'), '--defined-only', kernel], capture=True)
        defined = {line.split()[-1] for line in symbols.splitlines() if line.strip()}
        missing = [name for name in required_symbols if name not in defined]
        if missing:
            raise Error('kernel is missing required symbols: ' + ', '.join(missing))
    return {
        'kernel_args_sha256': args_digest,
        'kernel_segments_sha256': segments_digest,
        'required_kernel_marker_counts': spec.get('required_kernel_marker_counts', {}),
        'required_kernel_symbols': required_symbols,
    }


def write_volume(stage, image, label, size_mib):
    for tool_name in ('mformat', 'mcopy'):
        tool(tool_name, 'brew install mtools')
    image.unlink(missing_ok=True)
    env = dict(os.environ, MTOOLS_SKIP_CHECK='1', TZ='UTC')
    sectors = size_mib * 2048
    run(['mformat', '-C', '-F', '-T', str(sectors), '-v', label, '-N', '53484e47', '-i', image, '::'], env=env, capture=True)
    for entry in sorted(stage.iterdir()):
        run(['mcopy', '-i', image, '-s', '-Q', '-m', entry, '::/'], env=env, capture=True)


def skip_setup_seed(ctx, base, tool_path):
    """A copy of the Data seed whose preferences mark Setup (the Hello pages) as done; cached by the hash of the base."""
    tool('hdiutil')
    out = paths(ctx)[0]
    out.mkdir(parents=True, exist_ok=True)
    seed = out / f'data-skip-setup-{sha256_file(base)[:12]}.dbr'
    if not seed.is_file():
        log('payload: marking Setup as done in a copy of the Data seed (mounts the seed read-write, no root needed)')
        for stale in out.glob('data-skip-setup-*'):
            stale.unlink()
        (ctx.tree / 'build').mkdir(exist_ok=True)
        run(['python3', ctx.tree / tool_path, base, seed], cwd=ctx.tree, log_file=ctx.logs / 'payload-skip-setup.log')
    return seed


def build(ctx, kernel=None):
    log('payload')
    spec = ctx.board.get('payload')
    if not spec:
        raise Error('board.toml has no [payload]')
    args = ctx.args
    kernel = expand(kernel or getattr(args, 'kernel', None) or ctx.work / 'kernel/kernel.macho')
    if not kernel.is_file():
        raise Error(f'kernel not found: {kernel}; run "unixnu build kernel" or pass --kernel FILE')
    extra = list(getattr(args, 'kernel_arg', None) or [])
    deleted = set(getattr(args, 'kernel_arg_delete', None) or [])
    for name in deleted:
        if not re.fullmatch(r'[A-Za-z0-9_.\-]+', name):
            raise Error(f'unsupported deleted kernel argument: {name}')
    # An extra NAME=VALUE replaces the board's argument of the same name.
    names = {item.split('=', 1)[0] for item in extra}
    overlap = names & deleted
    if overlap:
        raise Error('kernel arguments cannot be both replaced and deleted: ' + ', '.join(sorted(overlap)))
    names.update(deleted)
    arguments = [item for item in spec.get('kernel_args', []) if item.split('=', 1)[0] not in names] + extra
    line = check_args(arguments)
    baseline_evidence = check_board_kernel_baseline(spec, kernel, arguments, line)
    check_native_root(kernel, arguments)
    owner_trust = getattr(args, 'owner_trust_cache', None)
    trust = expand(owner_trust or args.trust_cache) if (owner_trust or getattr(args, 'trust_cache', None)) else None
    if trust:
        allowed = spec.get('trust_cache_sha256')
        if not trust.is_file():
            raise Error(f'trust cache not found: {trust}')
        if allowed and not owner_trust and sha256_file(trust) not in allowed:
            raise Error(f'{trust} is not one of the trust caches this board accepts (board.toml [payload] trust_cache_sha256)')
    data = expand(args.data_ramdisk) if getattr(args, 'data_ramdisk', None) else None
    if data and not data.is_file():
        raise Error(f'Data ramdisk not found: {data}')
    if getattr(args, 'skip_setup', False):
        if not data:
            raise Error('--skip-setup edits the Data seed: pass the original one with --data-ramdisk FILE')
        if not spec.get('skip_setup_tool'):
            raise Error('board.toml [payload] has no skip_setup_tool')
        data = skip_setup_seed(ctx, data, spec['skip_setup_tool'])
    owner_data_evidence = None
    if data:
        try:
            owner_data_evidence = verify_payload_inputs(data, kernel)
        except (OSError, RuntimeError, ValueError) as error:
            raise Error(f'owner Data UUID gate failed: {error}') from error
    addon = expand(args.gpu_addon) if getattr(args, 'gpu_addon', None) else None
    if addon and (not addon.is_file() or addon.read_bytes()[:8] != b'NGPUADD2'):
        raise Error(f'GPU addon not found or not made by scripts/make-gpu-addon.py: {addon}')
    seed = getattr(args, 'unique_chip_id', None) or os.environ.get('UNIXNU_UNIQUE_CHIP_ID')
    adt = spec.get('adt', {})
    if adt.get('unique_chip_id') == 'required' and not seed:
        raise Error('the platform seed is not stored in any repository: pass --unique-chip-id HEX (or UNIXNU_UNIQUE_CHIP_ID)')
    out, image, report = paths(ctx)
    stage = out / 'stage'
    shutil.rmtree(stage, ignore_errors=True)
    payloads = stage / 'EFI/UniXNU/Payloads'
    payloads.mkdir(parents=True)
    shutil.copyfile(kernel, payloads / 'kernel.macho')
    if spec.get('panic_screen'):
        run(['python3', ctx.tree / 'scripts/patch-xnu-entry-probe.py', payloads / 'kernel.macho', '--panic-screen', '--no-reset'],
            cwd=ctx.tree, env=dict(os.environ, UNIXNU_UEFI=str(ctx.uefi or '')), log_file=ctx.logs / 'payload-patch.log')
    if trust:
        shutil.copyfile(trust, payloads / 'kernel.macho.trustcache')
    if addon:
        shutil.copyfile(addon, payloads / 'kernel.macho.gpuaddon')
    if data:
        shutil.copyfile(data, payloads / 'scratch-data.img')
    command = ['python3', ctx.tree / adt['tool'], '--output', payloads / 'kernel.macho.adt', '--dram-size', str(spec['dram_size'])]
    for key, flag in (('owned_memory_size', '--owned-memory-size'), ('root_match_volume_uuid', '--root-match-volume-uuid'),
                      ('cpu_regs', '--cpu-regs'), ('psci_method', '--psci-method')):
        if adt.get(key) is not None:
            command += [flag, str(adt[key])]
    if seed:
        command += ['--unique-chip-id', seed]
    chip_id = getattr(args, 'chip_id', None) or adt.get('chip_id')
    if chip_id:
        command += ['--chip-id', str(chip_id)]
    if data:
        command.append('--packed-data-ramdisk' if adt.get('packed_data_ramdisk') else '--data-ramdisk')
    if trust:
        command.append('--trust-cache')
    if addon:
        command.append('--gpu-addon')
    if adt.get('ipad_identity'):
        command.append('--ipad-identity')
    if data and adt.get('persistent_data'):
        command.append('--persistent-data')
    # Fixups of signed text (patches/xnu/native-text-fixup.patch) travel in /chosen/text-fixups, outside the 1000-byte command line.
    for fixup in spec.get('text_fixups', []):
        if not re.fullmatch(r'[A-Za-z0-9_.\-]{1,63},[0-9a-fA-F]{1,16},(?:[0-9a-fA-F]{2}){1,16},(?:[0-9a-fA-F]{2}){1,16}', fixup) or len(fixup) >= 160:
            raise Error(f'malformed text fixup in board.toml [payload] text_fixups: {fixup}')
        command += ['--text-fixup', fixup]
    run(command, cwd=ctx.tree, env=dict(os.environ, UNIXNU_UEFI=str(ctx.uefi or '')), log_file=ctx.logs / 'payload-adt.log')
    if data:
        try:
            packed_evidence = verify_payload_inputs(payloads / 'scratch-data.img', payloads / 'kernel.macho')
        except (OSError, RuntimeError, ValueError) as error:
            raise Error(f'packed owner Data UUID readback failed: {error}') from error
        if packed_evidence['logical_sha256'] != owner_data_evidence['logical_sha256']:
            raise Error('packed owner Data logical hash differs from the input volume')
        owner_data_evidence.update(packed=packed_evidence)
    initrd = 'initrd = "Payloads/scratch-data.img"\n' if data else ''
    loader = '' if spec.get('loader', 'firmware') == 'firmware' else '[[driver]]\npath = "Payloads/DarwinBoot.efi"\n'
    menu = spec.get('menu', [])
    menu_entries = ''.join(
        f'[[entry]]\nid = "{item["id"]}"\ntitle = "{item["title"]}"\ntype = "action"\naction = "{item["action"]}"\n'
        for item in menu)
    (stage / 'EFI/UniXNU/unixnu.toml').write_text(
        f'version = 1\n[boot]\ntimeout = {spec.get("timeout", 3)}\ndefault = "xnu"\n[kits]\nautoload = false\n'
        f'[ui]\ntitle = "{spec.get("ui_title", "UniXNU")}"\nlogo = {str(spec.get("logo", True)).lower()}\n{loader}'
        f'[[entry]]\nid = "xnu"\ntitle = "{spec.get("title", "UniXNU")}"\ntype = "xnu"\npath = "Payloads/kernel.macho"\n{initrd}'
        f'args = "{line}"\n{menu_entries}')
    for path in [stage, *stage.rglob('*')]:
        os.utime(path, (EPOCH, EPOCH))
    size = int(spec.get('size_mib', 192))
    content = sum(p.stat().st_size for p in stage.rglob('*') if p.is_file())
    if content > size * 1024 * 1024 * 0.95:
        raise Error(f'the payload files take {content >> 20} MiB; raise size_mib (now {size}) in board.toml [payload]')
    label = spec.get('volume', 'UNIXNU')[:11]
    # Kernel load-offset safety gate (STATUS 563-571): pin the kernel.macho
    # FAT residue off 0x0 before anything can boot from this volume.
    target = padgate.parse_target(os.environ.get('UNIXNU_PAD_TARGET'))
    configured_residue = spec.get('kernel_fat_residue')
    configured_offset = spec.get('kernel_fat_offset')
    if configured_residue is not None:
        expected_target = int(str(configured_residue), 0)
        if target != expected_target:
            raise Error(f'kernel FAT residue target must be {configured_residue}; got {os.environ.get("UNIXNU_PAD_TARGET", "default")}')
    manual = int(os.environ.get('UNIXNU_PAD_BYTES', '0'))
    pad_bytes = residue = None
    if target is not None:
        padgate.write_pad(payloads, manual)
        write_volume(stage, image, label, size)
        pad_bytes, residue = padgate.ensure_residue(
            image, payloads, target, lambda: write_volume(stage, image, label, size))
    else:
        padgate.write_pad(payloads, manual)
        write_volume(stage, image, label, size)
    kernel_offset = padgate.find_kernel_offset(image)
    if configured_offset is not None and kernel_offset != int(str(configured_offset), 0):
        raise Error(f'kernel FAT offset is {kernel_offset:#x}; board baseline requires {configured_offset}')
    if configured_residue is not None and residue != int(str(configured_residue), 0):
        raise Error(f'kernel FAT residue is {residue}; board baseline requires {configured_residue}')
    data_report = {'kernel_sha256': sha256_file(kernel), 'payload_kernel_sha256': sha256_file(payloads / 'kernel.macho'),
                   'adt_sha256': sha256_file(payloads / 'kernel.macho.adt'), 'kernel_args': line,
                   'trust_cache_sha256': sha256_file(trust) if trust else None, 'gpu_addon_sha256': sha256_file(addon) if addon else None,
                   'data_ramdisk_sha256': sha256_file(data) if data else None, 'skip_setup': bool(getattr(args, 'skip_setup', False)), 'panic_screen': bool(spec.get('panic_screen')),
                   'payload_sha256': sha256_file(image), 'payload_bytes': image.stat().st_size, 'hardware_tested': False,
                   'owner_data_uuid_evidence': owner_data_evidence,
                   'board_kernel_baseline': baseline_evidence,
                   'pad_bytes': pad_bytes, 'kernel_offset_residue': hex(residue) if residue is not None else None,
                   'pad_target': hex(target) if target is not None else 'off'}
    report.write_text(json.dumps(data_report, indent=2) + '\n')
    shutil.rmtree(stage)
    log(f'payload: {image} ({image.stat().st_size >> 20} MiB)')
    return image
