#!/usr/bin/env python3
"""Validate and reconstruct the H872 in-memory source/scanout frame pair."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import struct
import zlib

HEADER_RE = re.compile(
    r"NATIVE_H872_FRAME_HEADER: v=(\d+) boot=([0-9a-fA-F]+) seq=(\d+) "
    r"time_us=(\d+) request=0x([0-9a-fA-F]+) surface=0x([0-9a-fA-F]+) "
    r"surface_id=(\d+) width=(\d+) height=(\d+) source_format=([0-9a-fA-F]+) "
    r"source_stride=(\d+) target_stride=(\d+) source_nonblack=(\d+) "
    r"target_nonblack=(\d+) source_bbox=(\d+),(\d+)-(\d+),(\d+) "
    r"target_bbox=(\d+),(\d+)-(\d+),(\d+) records=(\d+) max=(\d+) omitted=(\d+) "
    r"source_crc=([0-9a-fA-F]+) target_crc=([0-9a-fA-F]+) "
    r"record_crc=([0-9a-fA-F]+) flags=(\d+)"
)
DATA_RE = re.compile(
    r"NATIVE_H872_FRAME_DATA: offset=(\d+) count=(\d+) crc=([0-9a-fA-F]{8}) "
    r"data=([0-9a-fA-F]+)"
)
END_RE = re.compile(
    r"NATIVE_H872_FRAME_END: status=(ok|truncated) records=(\d+) omitted=(\d+) "
    r"source_crc=([0-9a-fA-F]+) target_crc=([0-9a-fA-F]+) "
    r"record_crc=([0-9a-fA-F]+)"
)
RECORD_BYTES = 12


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + kind + payload +
            struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))


def write_png(path: pathlib.Path, width: int, height: int, rgb: bytearray) -> None:
    rows = bytearray()
    stride = width * 3
    for y in range(height):
        rows.append(0)
        rows.extend(rgb[y * stride:(y + 1) * stride])
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.write_bytes(signature + png_chunk(b"IHDR", ihdr) + png_chunk(
        b"IDAT", zlib.compress(bytes(rows), 9)) + png_chunk(b"IEND", b""))


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def update_bbox(box: list[int], x: int, y: int) -> None:
    box[0] = min(box[0], x)
    box[1] = min(box[1], y)
    box[2] = max(box[2], x)
    box[3] = max(box[3], y)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=pathlib.Path, required=True,
                        help="canonical decoded CDC text")
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()

    text = args.input.read_text(encoding="utf-8", errors="replace")
    headers = list(HEADER_RE.finditer(text))
    if len(headers) != 1:
        raise SystemExit(f"expected one H872 header, found {len(headers)}")
    h = headers[0]
    values = h.groups()
    header = {
        "version": int(values[0]),
        "boot_token": int(values[1], 16),
        "swap_seq": int(values[2]),
        "time_us": int(values[3]),
        "request": int(values[4], 16),
        "surface": int(values[5], 16),
        "surface_id": int(values[6]),
        "width": int(values[7]),
        "height": int(values[8]),
        "source_format": int(values[9], 16),
        "source_stride": int(values[10]),
        "target_stride": int(values[11]),
        "source_nonblack": int(values[12]),
        "target_nonblack": int(values[13]),
        "source_bbox": [int(values[i]) for i in range(14, 18)],
        "target_bbox": [int(values[i]) for i in range(18, 22)],
        "records": int(values[22]),
        "max_records": int(values[23]),
        "omitted": int(values[24]),
        "source_crc32": int(values[25], 16),
        "target_crc32": int(values[26], 16),
        "record_crc32": int(values[27], 16),
        "flags": int(values[28]),
    }
    ends = list(END_RE.finditer(text[h.end():]))
    if not ends:
        raise SystemExit("H872 end marker not found")
    end = ends[-1]
    end_status, end_records, end_omitted, end_sc, end_tc, end_rc = end.groups()
    if header["flags"] or end_status != "ok":
        raise SystemExit(f"frame pair incomplete: header_flags={header['flags']} end_status={end_status}")
    if int(end_records) != header["records"] or int(end_omitted) != header["omitted"]:
        raise SystemExit("record counts differ between header and end marker")

    chunks: dict[int, bytes] = {}
    for match in DATA_RE.finditer(text[h.end():h.end() + end.start()]):
        offset, count, line_crc, hex_data = match.groups()
        offset, count = int(offset), int(count)
        data = bytes.fromhex(hex_data)
        if len(data) != count * RECORD_BYTES:
            raise SystemExit(f"offset {offset}: count/byte mismatch")
        if crc32(data) != int(line_crc, 16):
            raise SystemExit(f"offset {offset}: line CRC mismatch")
        if offset in chunks:
            raise SystemExit(f"duplicate data offset {offset}")
        chunks[offset] = data
    expected = 0
    records = bytearray()
    for offset in sorted(chunks):
        if offset != expected:
            raise SystemExit(f"data gap: expected {expected}, got {offset}")
        records.extend(chunks[offset])
        expected = offset + len(chunks[offset]) // RECORD_BYTES
    if expected != header["records"] or len(records) != header["records"] * RECORD_BYTES:
        raise SystemExit(f"record coverage incomplete: {expected}/{header['records']}")
    source_crc = crc32(b"".join(records[i:i+8] for i in range(0, len(records), RECORD_BYTES)))
    target_crc = crc32(b"".join(records[i:i+4] + records[i+8:i+12]
                                 for i in range(0, len(records), RECORD_BYTES)))
    record_crc = crc32(bytes(records))
    if (source_crc, target_crc, record_crc) != (
            header["source_crc32"], header["target_crc32"], header["record_crc32"]):
        raise SystemExit("whole-pair CRC mismatch")
    if (source_crc, target_crc, record_crc) != (
            int(end_sc, 16), int(end_tc, 16), int(end_rc, 16)):
        raise SystemExit("end-marker CRC mismatch")

    width, height = header["width"], header["height"]
    source = bytearray(width * height * 3)
    target = bytearray(width * height * 3)
    difference = bytearray(width * height * 3)
    seen_source = [width, height, -1, -1]
    seen_target = [width, height, -1, -1]
    source_count = target_count = rgb_mismatch = argb_mismatch = 0
    for i in range(0, len(records), RECORD_BYTES):
        x, y, s, t = struct.unpack_from("<HHII", records, i)
        if x >= width or y >= height:
            raise SystemExit(f"record outside frame: {x},{y}")
        sb, sg, sr, sa = s.to_bytes(4, "little")
        tb, tg, tr, ta = t.to_bytes(4, "little")
        p = (y * width + x) * 3
        source[p:p+3] = bytes((sr, sg, sb))
        target[p:p+3] = bytes((tr, tg, tb))
        sn = bool(sr | sg | sb)
        tn = bool(tr | tg | tb)
        if sn:
            source_count += 1
            update_bbox(seen_source, x, y)
        if tn:
            target_count += 1
            update_bbox(seen_target, x, y)
        if (sr, sg, sb) != (tr, tg, tb):
            rgb_mismatch += 1
            difference[p:p+3] = b"\xff\x00\xff"
        elif s != t:
            argb_mismatch += 1
            difference[p:p+3] = b"\x80\x80\x80"
        elif sn:
            difference[p:p+3] = b"\x20\xc0\x20"

    if source_count != header["source_nonblack"] or target_count != header["target_nonblack"]:
        raise SystemExit("decoded nonblack counts differ from header")
    if seen_source != header["source_bbox"] or seen_target != header["target_bbox"]:
        raise SystemExit("decoded bbox differs from header")

    args.output.mkdir(parents=True, exist_ok=True)
    source_png = args.output / "source.png"
    target_png = args.output / "scanout.png"
    diff_png = args.output / "difference.png"
    records_path = args.output / "frame-pair.records.bin"
    write_png(source_png, width, height, source)
    write_png(target_png, width, height, target)
    write_png(diff_png, width, height, difference)
    records_path.write_bytes(records)
    report = {
        **header,
        "status": "ok",
        "rgb_mismatch_pixels": rgb_mismatch,
        "alpha_only_mismatch_pixels": argb_mismatch,
        "source_png_sha256": hashlib.sha256(source_png.read_bytes()).hexdigest(),
        "scanout_png_sha256": hashlib.sha256(target_png.read_bytes()).hexdigest(),
        "difference_png_sha256": hashlib.sha256(diff_png.read_bytes()).hexdigest(),
        "records_sha256": hashlib.sha256(records).hexdigest(),
        "transport": "in-memory source/scanout records over existing CDC msgbuf protocol; no UFS frame write",
    }
    (args.output / "frame-pair.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
