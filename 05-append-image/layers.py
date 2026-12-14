#!/usr/bin/env python3
"""Can two unmodified DwarFS readers address separate images in one append-only file?"""
import os
import random
import subprocess as sp
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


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


@contextmanager
def mounted(base, image, cmd):
    image.read_bytes()
    point = base / "mnt"
    point.mkdir()
    proc = sp.Popen([*cmd, image, point])
    try:
        deadline = time.monotonic() + 10
        while not point.is_mount():
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f"Mount failed: {image.name}")
            time.sleep(0.002)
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


def pack(tree, dest, names=None):
    cmd = [
        "mkdwarfs", "-i", tree, "-o", dest, "-S", "17", "-N", "1",
        "-C", "zstd:level=9", "--metadata-compression", "zstd:level=9",
        "--no-create-timestamp", "--no-history", "--order=path", "--log-level=warn",
    ]
    if names is None:
        sp.run(cmd, check=True)
    else:
        sp.run([*cmd, "--input-list=-"], input="".join(n + "\n" for n in names), text=True, check=True)
    return dest.stat().st_size


def read_range(base, container, offset, size, expected):
    opts = f"offset={offset},imagesize={size},debuglevel=warn"
    with mounted(base, container, ["dwarfs", "-f", "-o", opts]) as root:
        got = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        if got != expected:
            raise ValueError(f"Readback failed at {offset}")
        return got


def explore(archive, base):
    tree = base / "tree"
    old = load_corpus(archive, tree)
    container = base / "images"
    size = pack(tree, container)
    original = container.read_bytes()
    changed = {
        "lib/cli.js": old["lib/cli.js"] + b"\n// edit\n",
        "lib/new.js": b"module.exports = 42;\n",
    }
    removed = "bin/npm-cli.js"
    (tree / removed).unlink()
    for name, data in changed.items():
        (tree / name).write_bytes(data)
    patch = base / "patch"
    delta_size = pack(tree, patch, changed)
    with container.open("ab") as out:
        out.write(patch.read_bytes())
    with container.open("rb") as f:
        if f.read(size) != original:
            raise ValueError("Base bytes changed")
    view = read_range(base, container, 0, size, old)
    delta = read_range(base, container, size, delta_size, changed)
    # Model only the visible regular-file bytes. Unmodified dwarfs does not merge layers.
    view.update(delta)
    del view[removed]
    actual = {str(p.relative_to(tree)): p.read_bytes() for p in tree.rglob("*") if p.is_file()}
    if view != actual:
        raise ValueError("Merged bytes differ")
    print(f"Base: {size} B, {len(old)} regular files. Prefix unchanged.")
    print(f"Appended: {delta_size} B for {sum(map(len, changed.values()))} B in 2 files.")
    print(f"Verified both ranges and {len(view)} visible files after one external delete.")
    small = sorted(n for n in actual if 0 < len(actual[n]) <= 4096)
    random.Random(3000).shuffle(small)
    group = small[:32]
    separate = sum(pack(tree, base / f"one-{i}", [n]) for i, n in enumerate(group))
    together = pack(tree, base / "batch", group)
    print(
        f"32 files ({sum(len(actual[n]) for n in group)} B): "
        f"{separate} B as 32 images vs {together} B as one image."
    )


if __name__ == "__main__":
    if os.geteuid() == 0 or len(sys.argv) != 2:
        sys.exit("Run as an unprivileged Linux user with /dev/fuse: python3 layers.py npm-11.21.3.tgz")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="range-test-") as tmp:
        explore(sys.argv[1], Path(tmp))
