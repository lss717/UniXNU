"""Kernel load-offset safety gate (STATUS 563-571).

Measured mechanism: the FAT byte offset of kernel.macho inside the payload
volume mod 4096 == 0x0 correlates 5/5 with early boot failure (class-A);
every non-zero residue observed enumerated and entered the kernel (8/8),
and the P1 experiment changed a byte-identical payload from failure to
enumeration by moving the kernel residue to 0xc00 alone.  Until the FAT
block-I/O branch in the early loader is root-caused, the build pins the
residue: it writes a padding file that sorts before kernel.macho, and
after every volume write it scans the real offset, adjusts the pad by the
measured residue and rewrites the volume (max 3 rounds), then refuses a
final 0x0 residue unless the gate is disabled.

FAT facts this relies on: mformat lays data in 1 KiB clusters and copies
files in name order, so a whole-cluster pad shifts every later file by
exactly its size; a target that is a multiple of 0x400 is therefore
reachable from any residue in one adjustment.

Environment knobs:
  UNIXNU_PAD_TARGET  residue to pin: hex or decimal, default 0xc00;
                     "off" disables scanning/pinning entirely.
  UNIXNU_PAD_BYTES   manual pad (multiple of 1024) used as the first
                     attempt; the automatic adjustment still verifies.
"""
from __future__ import annotations

import os
from pathlib import Path

from .util import Error, log

CLUSTER = 1024
MAX_ROUNDS = 3


def find_kernel_offset(image: Path) -> int:
    """Byte offset of the prelinked kernel Mach-O in the raw FAT image.

    Same heuristic as the offline koff tool: the 0xfeedfacf magic whose
    header word is the arm64 cputype (0x0100000c) with both __BOOTDATA and
    __PRELINK_INFO strings within 4 MB.  FAT stores files cluster-
    contiguous, so this is the offset the loader reads.
    """
    data = image.read_bytes()
    magic = b"\xcf\xfa\xed\xfe"
    start = 0
    while True:
        i = data.find(magic, start)
        if i < 0:
            return -1
        if len(data) >= i + 8 and int.from_bytes(data[i + 4:i + 8], "little") == 0x0100000C:   # arm64 cputype
            window = data[i:i + 4_000_000]
            if b"__BOOTDATA" in window and b"__PRELINK_INFO" in window:
                return i
        start = i + 8


def parse_target(value: str | None) -> int | None:
    """Residue to pin, or None when the gate is disabled."""
    if value is None or value == "":
        return 0xC00
    if value.strip().lower() == "off":
        return None
    text = value.strip().lower()
    target = int(text, 16) if text.startswith("0x") else int(text)
    if target % CLUSTER or target >= 4096:
        raise Error(f"padgate: target residue {value} must be a multiple of {CLUSTER} below 4096")
    return target


def write_pad(payloads: Path, size: int) -> None:
    pad = payloads / "aapad.bin"
    if size <= 0:
        pad.unlink(missing_ok=True)
        return
    if size % CLUSTER:
        raise Error(f"padgate: pad {size} is not a multiple of the {CLUSTER}-byte cluster")
    # "aapad.bin" sorts before the EFI volume walk that places kernel.macho;
    # the name is a fixed contract with the calibration loop.
    pad.write_bytes(b"\0" * size)
    epoch = 315532800
    os.utime(pad, (epoch, epoch))


def ensure_residue(image: Path, payloads: Path, target: int, rewrite) -> tuple[int, int]:
    """Pin the kernel residue: scan, adjust the pad, rewrite, repeat.

    `rewrite()` re-lays the FAT volume from the staged directory.
    Returns (pad_bytes, residue).  A non-zero residue that misses the
    target after the rounds is accepted with a warning (non-zero is the
    safety property; the exact value only carries the 8/8 evidence).
    """
    pad = payloads / "aapad.bin"
    for attempt in range(MAX_ROUNDS):
        off = find_kernel_offset(image)
        if off < 0:
            raise Error("padgate: kernel.macho not found in the payload image; refusing an unmeasured boot volume")
        residue = off % 4096
        if residue == target:
            size = pad.stat().st_size if pad.is_file() else 0
            log(f"padgate: kernel offset {off:#x} residue {residue:#x} pinned (attempt {attempt + 1}, pad {size})")
            return size, residue
        if residue and attempt == MAX_ROUNDS - 1:
            size = pad.stat().st_size if pad.is_file() else 0
            log(f"padgate: WARNING kernel residue {residue:#x} != target {target:#x} but non-zero; proceeding (pad {size})")
            return size, residue
        current = pad.stat().st_size if pad.is_file() else 0
        delta = (target - residue) % 4096
        write_pad(payloads, current + delta)
        rewrite()
    raise Error("padgate: unreachable")
