#!/usr/bin/env python3
"""Derive the actual owner Data UUID or verify it against a compiled kernel."""

import argparse
import json
from pathlib import Path
import sys

from unixnu.owner_data import kernel_contains_uuid, volume_uuid


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--data-ramdisk", type=Path, required=True)
parser.add_argument("--kernel", type=Path)
args = parser.parse_args()

try:
    evidence = volume_uuid(args.data_ramdisk)
    if args.kernel:
        evidence.update(kernel_contains_uuid(args.kernel, evidence["volume_uuid"]))
except (OSError, RuntimeError, ValueError) as error:
    print(f"owner Data UUID check failed: {error}", file=sys.stderr)
    raise SystemExit(2)
print(json.dumps(evidence, indent=2))
