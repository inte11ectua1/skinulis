"""Balance whole integration files across independent CI PostgreSQL services."""

import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path


def partition(collection: str, count: int) -> list[list[str]]:
    if count < 1:
        raise ValueError("Shard count must be positive")
    files: Counter[str] = Counter()
    for line in collection.splitlines():
        match = re.match(r"^(tests/integration/test_[a-z0-9_]+\.py)::", line)
        if match:
            files[match[1]] += 1
    total = re.search(r"(\d+) tests? collected", collection)
    if not files or not total or sum(files.values()) != int(total[1]):
        raise ValueError("Incomplete integration collection; refusing to shard")
    if count > len(files):
        raise ValueError("Every shard must contain tests")
    buckets: list[list[str]] = [[] for _ in range(count)]
    sizes = [0] * count
    for file, weight in sorted(files.items(), key=lambda pair: (-pair[1], pair[0])):
        index = min(range(count), key=lambda i: sizes[i])
        buckets[index].append(file)
        sizes[index] += weight
    return [sorted(bucket) for bucket in buckets]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 <= args.index < args.count:
        parser.error("Invalid shard index/count")
    collection = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/integration",
            "--collect-only",
            "-q",
            "-m",
            "integration",
        ],
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    files = partition(collection, args.count)[args.index]
    args.output.write_text("\n".join(files) + "\n")
    print(f"Integration shard {args.index + 1}/{args.count}: {len(files)} files")


if __name__ == "__main__":
    main()
