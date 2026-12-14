#!/usr/bin/env python3
"""Run as an ordinary Linux user with /dev/fuse. See README.md."""
import csv
import os
import random
import subprocess as sp
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager
from math import ceil
from pathlib import Path

clock = time.perf_counter_ns
ROUNDS = 7


def load_corpus(archive, tree):
    data = {}
    with tarfile.open(archive, "r:gz") as tar:
        for entry in tar:
            if not entry.isfile():
                continue
            name = Path(entry.name).relative_to("package")
            if ".." in name.parts or str(name) in data:
                raise ValueError(entry.name)
            target = tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data[str(name)] = tar.extractfile(entry).read()
            target.write_bytes(data[str(name)])
    if (len(data), sum(map(len, data.values()))) != (1944, 12305084):
        raise ValueError("Expected the npm 11.21.3 tarball")
    return data


def build(base, tree):
    images = {"ext4": (tree, [])}
    for bits in (15, 17, 20, 24):
        kib = 2 ** (bits - 10)
        name = f"dw-{kib}"
        img = base / name
        sp.run(["mkdwarfs", "-i", tree, "-o", img, "-S", str(bits),
                "-C", "zstd:level=9", "--metadata-compression", "zstd:level=9",
                "--order=path", "-N", "1", "--no-history", "--no-create-timestamp",
                "--log-level=warn"], check=True)
        images[name] = img, ["dwarfs", "-f", "-o", "debuglevel=warn"]
        if kib == 1024:
            images["dw-1024-2m"] = img, ["dwarfs", "-f", "-o", "debuglevel=warn,cachesize=2m"]
    for kib, suffix, flags in [(32, "", []), (128, "", []), (1024, "", []),
                               (128, "-raw", ["-noF"]), (128, "-solo", ["-no-fragments"])]:
        name = f"sq-{kib}{suffix}"
        img = base / name
        sp.run(["mksquashfs", tree, img, "-processors", "1", "-noappend", "-quiet",
                "-no-progress", "-comp", "zstd", "-Xcompression-level", "9",
                "-b", f"{kib}K", "-all-time", "1700000000", "-mkfs-time", "1700000000",
                *flags], check=True, stdout=sp.DEVNULL)
        images[name] = img, ["squashfuse_ll", "-f"]
    return images


@contextmanager
def mounted(base, image, cmd, *, log=None):
    if not cmd:
        yield image
        return
    image.read_bytes()  # warm backing image only; no lookup inside the new mount
    point = base / "mnt"
    point.mkdir()
    proc = sp.Popen([*cmd, image, point], stderr=log)
    try:
        deadline = time.monotonic() + 10
        while not point.is_mount():
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f"Mount failed: {image.name}")
            time.sleep(.002)
        yield point
    finally:
        if point.is_mount():
            sp.run(["fusermount3", "-u", point], check=True)
        try:
            proc.wait(timeout=5)
        except sp.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)
        point.rmdir()


def sweep(root, names, expected):
    files = [(str(root / n), expected[n]) for n in names]
    samples = []
    start = clock()
    for path, want in files:
        t = clock()
        with open(path, "rb", buffering=0) as f:
            got = f.read(4096)
        samples.append(clock() - t)
        if got != want:
            raise ValueError(path)
    elapsed = clock() - start
    first32 = sum(samples[:32])
    samples.sort()
    quantiles = [samples[ceil(p * len(samples)) - 1] / 1000 for p in (.50, .95, .99)]
    return [elapsed / 1e6, first32 / 1e6, *quantiles]


def run(archive, base):
    tree = base / "tree"
    data = load_corpus(archive, tree)
    small = sorted(n for n in data if 0 < len(data[n]) <= 4096)
    print(len(small), "small files,", sum(len(data[n]) for n in small), "bytes", file=sys.stderr)
    images = build(base, tree)
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["round", "order", "reader", "bytes", "pass", "ms", "first32_ms",
                  "p50_us", "p95_us", "p99_us"])
    for r in range(ROUNDS):
        shuffled = small.copy()
        random.Random(3000 + r).shuffle(shuffled)
        jobs = [(name, order) for name in images for order in ("random", "sorted")]
        random.Random(5000 + r).shuffle(jobs)
        for name, order in jobs:
            paths = shuffled if order == "random" else small
            image, cmd = images[name]
            size = image.stat().st_size if cmd else sum(map(len, data.values()))
            if not cmd:
                for n in paths:
                    (tree / n).read_bytes()
            with mounted(base, image, cmd) as root:
                for phase in ("first", "repeat"):
                    out.writerow([r, order, name, size, phase, *sweep(root, paths, data)])
                if r == 0 and cmd and order == "random":
                    for n, expected in data.items():
                        if (root / n).read_bytes() != expected:
                            raise ValueError(n)
        print(f"Round {r+1}/{ROUNDS} OK", file=sys.stderr)


if __name__ == "__main__":
    if os.geteuid() == 0 or len(sys.argv) != 2:
        sys.exit("Run unprivileged: python3 bench.py npm-11.21.3.tgz")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="read-test-") as tmp:
        run(sys.argv[1], Path(tmp))
