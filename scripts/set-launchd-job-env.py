#!/usr/bin/env python3
"""Set one EnvironmentVariables entry on one cached launchd job plist."""

import argparse
import plistlib
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--job", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--value", required=True)
    args = parser.parse_args()

    data = plistlib.loads(args.input.read_bytes())
    jobs = data.get("LaunchDaemons", {})
    matches = [job for path, job in jobs.items() if job.get("Label") == args.job]
    if len(matches) != 1:
        raise SystemExit(f"expected one launchd job {args.job!r}, found {len(matches)}")
    environment = dict(matches[0].get("EnvironmentVariables", {}))
    environment[args.name] = args.value
    matches[0]["EnvironmentVariables"] = environment
    args.output.write_bytes(plistlib.dumps(data, fmt=plistlib.FMT_BINARY))
    print(f"{args.output}: {args.job} {args.name}={args.value}")


if __name__ == "__main__":
    main()
