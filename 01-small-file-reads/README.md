# Reproduce the small-file read experiment

The accompanying article presents the results. To reproduce the counter behind the headline first, run `counters.py`. To measure the difference between a fresh mount and a second pass, run `bench.py`. The scripts use a public package as a data set. They never install it or run its code.

## Environment

Use an ordinary, non-root Linux account with access to /dev/fuse, fusermount3, an ext4 temporary directory and a few hundred MiB free. All mounts are read-only, under a new temporary directory, one at a time. Don't run this on a busy shared server. The scripts do not drop system caches.

The recorded run used Alpine 3.21.3 on WSL2 (Linux 6.18.47, x86-64), Intel Core i7-1165G7, Python 3.12.16, [DwarFS 0.15.10](https://github.com/mhx/dwarfs/releases/tag/v0.15.10) Linux x86-64 tools, [squashfs-tools 4.6.1](https://github.com/plougher/squashfs-tools/releases/tag/4.6.1) and [squashfuse 0.5.2](https://github.com/vasi/squashfuse/tree/0.5.2) (Alpine 0.5.2-r0). The DwarFS binaries report Zstd 1.5.7; the system has libzstd 1.5.6. Python needs only its standard library.

Put `mkdwarfs`, `dwarfs`, `mksquashfs`, `squashfuse_ll` and `fusermount3` on PATH. Run these commands from this directory. Each script builds fresh images, unmounts them and removes its own temporary tree on normal exit. Keep the supplied CSVs as the reference run.

```sh
curl -fL https://registry.npmjs.org/npm/-/npm-11.21.3.tgz -o npm-11.21.3.tgz
python3 counters.py npm-11.21.3.tgz > my-counters.csv
python3 bench.py npm-11.21.3.tgz > my-runs.csv
python3 budget.py npm-11.21.3.tgz > my-budget.csv
```

## Reading the data

- [runs.csv](runs.csv): medians over seven rounds grouped by reader, order and pass. A fresh mount precedes each pair. `dw-1024` and `dw-1024-2m` use one image; the only mount-option difference is `cachesize=2m`. Numeric suffixes are block sizes in KiB. `sq-128-raw` uses uncompressed fragment blocks (`-noF`); `sq-128-solo` disables fragments (`-no-fragments`). `ext4` is a pre-read native tree, not a fresh mount. Its byte column is the sum of file lengths, not allocated extents.
- [counters.csv](counters.csv): separate verbose diagnostics from [counters.py](counters.py). Compare one-pass rows for 1,024 KiB blocks with `order=random`. The 2 MiB row reports 1,005,777,830 bytes / 1,776,780 bytes = 566.07. Use 1,048,576 bytes per MiB. The two-pass row counts both passes combined. Block requests need not equal file counts. The reader can split a file across blocks and prefetch data.
- [budget.csv](budget.csv): [budget.py](budget.py) compares only fresh mounts, all at a configured 2 MiB of DwarFS block cache. Compute the median of each column per block size. The p95 is the median of per-round nearest-rank p95s, not a pooled percentile.

All three scripts use [the same builder and reader](bench.py). Each image contains 1,944 regular files. The timed trace filters for 0 < size ≤ 4,096 bytes, sorts relative paths and shuffles with seed 3000 + round. The counter replay uses seed 3000. Images are reused within a run, not across scripts. The byte sizes can differ slightly across builds. The counters are from the diagnostic run and are not attached to individual timing samples.

The stopwatch covers the loop, including comparisons against original bytes. Individual latencies cover open, a single unbuffered read of up to 4,096 bytes, and close; `first32_ms` sums the first 32 such latencies. All data reads are single-client, synchronous. The mount processes retain their own default threading. No package-manager commands, metadata-only probes, drive-cache flushes, or application startup timings are included.

For example, print the median shuffled first-pass time for each reader:

```sh
python3 - <<'PY'
import csv, statistics
from collections import defaultdict
times = defaultdict(list)
with open("runs.csv", newline="") as f:
    for row in csv.DictReader(f):
        if row["order"] == "random" and row["pass"] == "first":
            times[row["reader"]].append(float(row["ms"]))
for name in sorted(times):
    print(name, round(statistics.median(times[name]), 1), "ms")
PY
```
