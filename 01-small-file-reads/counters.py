#!/usr/bin/env python3
"""Replay seed 3000, outside timing, and collect the reader's own diagnostics."""
import csv
import os
import random
import re
import sys
import tempfile
from pathlib import Path

from bench import build, load_corpus, mounted, sweep

FIELDS = ["blocks created", "blocks evicted", "total requests",
          "sequential prefetches", "total bytes decompressed"]


def replay(archive, base):
    data = load_corpus(archive, base / "tree")
    paths = sorted(n for n in data if 0 < len(data[n]) <= 4096)
    shuffled = paths.copy()
    random.Random(3000).shuffle(shuffled)
    images = build(base, base / "tree")
    rows = csv.writer(sys.stdout, lineterminator="\n")
    rows.writerow(["block_kib", "image_bytes", "cache", "order", "passes",
                   "payload_bytes", *FIELDS])
    configs = [(1024, c, "random", 1) for c in ("default", "2m", "4m", "8m", "12m")]
    configs += [(1024, "2m", "sorted", 1), (1024, "2m", "random", 2),
                (32, "2m", "random", 1), (128, "2m", "random", 1)]
    for kib, cache, order, passes in configs:
        image = images[f"dw-{kib}"][0]
        opts = "debuglevel=verbose"
        if cache != "default":
            opts += ",cachesize=" + cache
        with tempfile.TemporaryFile("w+") as log:
            with mounted(base, image, ["dwarfs", "-f", "-o", opts], log=log) as root:
                for _ in range(passes):
                    sweep(root, shuffled if order == "random" else paths, data)
            log.seek(0)
            text = log.read()
        values = []
        for field in FIELDS:
            matches = re.findall(re.escape(field) + r": (\d+)", text)
            if len(matches) != 1:
                raise RuntimeError(f"Missing or ambiguous {field}: {text[-800:]}")
            values.append(int(matches[0]))
        rows.writerow([kib, image.stat().st_size, cache, order, passes,
                       sum(len(data[n]) for n in paths) * passes, *values])


if __name__ == "__main__":
    if os.geteuid() == 0 or len(sys.argv) != 2:
        sys.exit("Run unprivileged: python3 counters.py npm-11.21.3.tgz")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="counter-test-") as tmp:
        replay(sys.argv[1], Path(tmp))
