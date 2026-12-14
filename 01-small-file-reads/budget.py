#!/usr/bin/env python3
"""Follow-up: vary block size at a fixed 2 MiB reader-cache setting."""
import csv
import os
import random
import sys
import tempfile
from pathlib import Path

from bench import ROUNDS, build, load_corpus, mounted, sweep


def compare(archive, base):
    data = load_corpus(archive, base / "tree")
    paths = sorted(n for n in data if 0 < len(data[n]) <= 4096)
    images = build(base, base / "tree")
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["round", "block_kib", "image_bytes", "ms", "first32_ms",
                  "p50_us", "p95_us", "p99_us"])
    for r in range(ROUNDS):
        trace = paths.copy()
        random.Random(3000 + r).shuffle(trace)
        sizes = [32, 128, 1024]
        random.Random(7000 + r).shuffle(sizes)
        for kib in sizes:
            image = images[f"dw-{kib}"][0]
            cmd = ["dwarfs", "-f", "-o", "debuglevel=warn,cachesize=2m"]
            with mounted(base, image, cmd) as root:
                out.writerow([r, kib, image.stat().st_size, *sweep(root, trace, data)])


if __name__ == "__main__":
    if os.geteuid() == 0 or len(sys.argv) != 2:
        sys.exit("Run unprivileged: python3 budget.py npm-11.21.3.tgz")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="budget-test-") as tmp:
        compare(sys.argv[1], Path(tmp))
