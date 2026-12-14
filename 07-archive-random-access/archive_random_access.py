#!/usr/bin/env python3
"""Compare reading only the first vs last file across ZIP, tar.gz, tar.zst, tar.xz, and 7z."""
import argparse
import gzip
import io
import lzma
import shutil
import statistics
import subprocess
import tarfile
import tempfile
import time
import zipfile
from compression import zstd
from pathlib import Path


class CountingFile(io.RawIOBase):
    def __init__(self, path: Path):
        self._f = open(path, "rb")
        self.bytes_read = 0
        self.seeks = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def read(self, n=-1):
        b = self._f.read(n)
        self.bytes_read += len(b)
        return b

    def readinto(self, b):
        data = self._f.read(len(b))
        n = len(data)
        b[:n] = data
        self.bytes_read += n
        return n

    def seek(self, offset, whence=io.SEEK_SET):
        self.seeks += 1
        return self._f.seek(offset, whence)

    def tell(self):
        return self._f.tell()

    def close(self):
        self._f.close()
        super().close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tgz", type=Path, help="Path to npm-11.21.3.tgz")
    ap.add_argument("--rounds", type=int, default=7)
    args = ap.parse_args()

    files_map = {}
    with tarfile.open(args.tgz, "r:gz") as tf:
        for m in tf:
            if not m.isfile():
                continue
            rel = Path(m.name).relative_to("package").as_posix()
            files_map[rel] = tf.extractfile(m).read()
    names = sorted(files_map)
    first_name, last_name = names[0], names[-1]
    print(f"Corpus: {len(names)} files, {sum(len(v) for v in files_map.values()):,} B | first={first_name}, last={last_name}")

    with tempfile.TemporaryDirectory(prefix="arch-ra-") as tmp:
        work = Path(tmp)
        sorted_tar = work / "sorted.tar"
        with tarfile.open(sorted_tar, "w:") as tf:
            for rel in names:
                ti = tarfile.TarInfo(name=rel)
                ti.size = len(files_map[rel])
                tf.addfile(ti, io.BytesIO(files_map[rel]))
        raw_tar = sorted_tar.read_bytes()

        zip_p = work / "out.zip"
        with zipfile.ZipFile(zip_p, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for rel in names:
                zf.writestr(rel, files_map[rel])

        gz_p = work / "out.tar.gz"
        with gzip.open(gz_p, "wb", compresslevel=6) as f:
            f.write(raw_tar)

        zst_p = work / "out.tar.zst"
        zst_p.write_bytes(zstd.compress(raw_tar, level=3))

        xz_p = work / "out.tar.xz"
        xz_p.write_bytes(lzma.compress(raw_tar))

        def bench_zip(target):
            ts, br = [], 0
            for _ in range(args.rounds):
                cf = CountingFile(zip_p)
                t0 = time.perf_counter()
                with zipfile.ZipFile(cf, "r") as zf:
                    got = zf.read(target)
                ts.append((time.perf_counter() - t0) * 1000.0)
                assert got == files_map[target]
                br = cf.bytes_read
                cf.close()
            return statistics.median(ts), br

        def bench_tar(path, opener, target):
            ts, br = [], 0
            for _ in range(args.rounds):
                cf = CountingFile(path)
                t0 = time.perf_counter()
                with opener(cf) as stream:
                    with tarfile.open(fileobj=stream, mode="r|") as tf:
                        for m in tf:
                            if m.name == target:
                                got = tf.extractfile(m).read()
                                break
                ts.append((time.perf_counter() - t0) * 1000.0)
                assert got == files_map[target]
                br = cf.bytes_read
                cf.close()
            return statistics.median(ts), br

        for label, p, fn in [
            ("ZIP", zip_p, bench_zip),
            ("tar.gz", gz_p, lambda t: bench_tar(gz_p, lambda f: gzip.GzipFile(fileobj=f), t)),
            ("tar.zst", zst_p, lambda t: bench_tar(zst_p, lambda f: zstd.ZstdFile(f, "rb"), t)),
            ("tar.xz", xz_p, lambda t: bench_tar(xz_p, lambda f: lzma.LZMAFile(f, "rb"), t)),
        ]:
            t1, b1 = fn(first_name)
            t2, b2 = fn(last_name)
            print(f"{label:10s} | size={p.stat().st_size:10,d} B | first={t1:6.2f} ms ({b1:9,d} B) | last={t2:6.2f} ms ({b2:9,d} B)")

        sevenz = shutil.which("7z")
        if sevenz:
            tree = work / "tree"
            for rel in names:
                dst = tree / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(files_map[rel])
            for label, mode in [("7z -ms=off", "-ms=off"), ("7z -ms=on", "-ms=on")]:
                p = work / f"{mode}.7z"
                subprocess.run([sevenz, "a", "-t7z", mode, "-mmt=1", str(p), "."], cwd=tree, check=True, stdout=subprocess.DEVNULL)
                res = []
                for target in (first_name, last_name):
                    ts = []
                    for _ in range(args.rounds):
                        t0 = time.perf_counter()
                        proc = subprocess.run([sevenz, "e", "-so", str(p), target], capture_output=True, check=True)
                        ts.append((time.perf_counter() - t0) * 1000.0)
                        assert proc.stdout == files_map[target]
                    res.append(statistics.median(ts))
                print(f"{label:10s} | size={p.stat().st_size:10,d} B | first={res[0]:6.2f} ms (CLI) | last={res[1]:6.2f} ms (CLI)")


if __name__ == "__main__":
    main()
