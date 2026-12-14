#!/usr/bin/env python3
"""Split 16 MiB across 1..32,768 files and measure create, stat, read, delete, and allocation."""
import argparse
import ctypes
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

TOTAL_BYTES = 16 * 1024 * 1024
CONFIGS = [
    (1, 16 * 1024 * 1024),
    (16, 1 * 1024 * 1024),
    (256, 64 * 1024),
    (4096, 4 * 1024),
    (16384, 1 * 1024),
    (32768, 512),
]

if sys.platform == "win32":
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class FILE_STANDARD_INFO(ctypes.Structure):
        _fields_ = [
            ("AllocationSize", ctypes.c_int64),
            ("EndOfFile", ctypes.c_int64),
            ("NumberOfLinks", wintypes.DWORD),
            ("DeletePending", wintypes.BOOLEAN),
            ("Directory", wintypes.BOOLEAN),
        ]

    def get_alloc(path: str) -> int:
        h = k32.CreateFileW(path, 0x0080, 7, None, 3, 0x02000000, None)
        if h == wintypes.HANDLE(-1).value:
            raise OSError(ctypes.get_last_error())
        try:
            info = FILE_STANDARD_INFO()
            if not k32.GetFileInformationByHandleEx(h, 1, ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError(ctypes.get_last_error())
            return info.AllocationSize
        finally:
            k32.CloseHandle(h)
else:
    def get_alloc(path: str) -> int:
        return os.stat(path).st_blocks * 512


def run_once(root: Path, count: int, fsize: int):
    n_dirs = max(1, (count + 255) // 256)
    payload = (b"0123456789abcdef" * ((fsize // 16) + 1))[:fsize]
    work = root / f"r_{count}_{fsize}"
    work.mkdir()
    t0 = time.perf_counter()
    dirs = []
    for d in range(n_dirs):
        dp = work / f"d{d:03d}"
        dp.mkdir()
        dirs.append(dp)
    for i in range(count):
        with open(dirs[i // 256] / f"f{i:05d}.bin", "wb") as f:
            f.write(payload)
    create_ms = (time.perf_counter() - t0) * 1000.0
    alloc = get_alloc(str(dirs[0] / "f00000.bin"))

    t0 = time.perf_counter()
    seen, total = 0, 0
    for dp in dirs:
        with os.scandir(dp) as it:
            for e in it:
                seen += 1
                total += e.stat(follow_symlinks=False).st_size
    stat_ms = (time.perf_counter() - t0) * 1000.0
    assert seen == count and total == TOTAL_BYTES

    t0 = time.perf_counter()
    got = 0
    for i in range(count):
        with open(dirs[i // 256] / f"f{i:05d}.bin", "rb") as f:
            got += len(f.read())
    read_ms = (time.perf_counter() - t0) * 1000.0
    assert got == TOTAL_BYTES

    t0 = time.perf_counter()
    shutil.rmtree(work)
    del_ms = (time.perf_counter() - t0) * 1000.0
    return create_ms, stat_ms, read_ms, del_ms, alloc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=3)
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="sf16-") as tmp:
        root = Path(tmp)
        if sys.platform == "win32":
            print("NTFS resident-file cutoff by filename length:")
            for name in ("a", "a.bin", "f00000.bin", "a_much_longer_filename_for_testing_mft_space.bin"):
                p = root / name
                for sz in range(0, 1025):
                    p.write_bytes(b"x" * sz)
                    a = get_alloc(str(p))
                    if a >= 4096:
                        print(f"  {name:50s} jumps to {a} B at {sz} B")
                        break
                p.unlink()
        print(f"\n16 MiB split ({sys.platform}, median of {args.rounds} rounds):")
        for count, fsize in CONFIGS:
            rows = [run_once(root, count, fsize) for _ in range(args.rounds)]
            c = statistics.median(r[0] for r in rows)
            s = statistics.median(r[1] for r in rows)
            r = statistics.median(r[2] for r in rows)
            d = statistics.median(r[3] for r in rows)
            a = rows[0][4]
            print(f"  {count:6d} x {fsize:8d} B | create={c:8.1f} ms | stat={s:6.1f} ms | read={r:7.1f} ms | del={d:7.1f} ms | alloc/file={a:8d} B | total={a*count/(1024*1024):6.2f} MiB")


if __name__ == "__main__":
    main()
