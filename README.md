# fs-lab

Standalone reproduction scripts and raw measurements for the field notes on [mount ~/world](https://nieyuanhong.github.io/).

None of the scripts execute code from the public `npm-11.21.3.tgz` tarball—it is used purely as a reproducible corpus of 1,944 small files.

## Experiments

| Directory | Write-up (EN / 中文) | What it measures |
|---|---|---|
| [`01-small-file-reads/`](01-small-file-reads/) | [SquashFS vs DwarFS](https://nieyuanhong.github.io/en/posts/first-pass/) ([中文](https://nieyuanhong.github.io/zh/posts/first-pass/)) · [959 MiB decompression](https://nieyuanhong.github.io/en/posts/decompression/) ([中文](https://nieyuanhong.github.io/zh/posts/decompression/)) | First pass vs immediate repeat over FUSE (`dwarfs`, `squashfuse_ll`), block-cache evictions, and block-size trade-offs. Includes raw `runs.csv`, `counters.csv`, and `budget.csv`. |
| [`03-zstd-checkpoint/`](03-zstd-checkpoint/) | [Zstd cold-resume corruption](https://nieyuanhong.github.io/en/posts/zstd-checkpoint/) ([中文](https://nieyuanhong.github.io/zh/posts/zstd-checkpoint/)) | RFC 8878 block header parser + cold-resuming every non-first block via `libzstd`, showing inherited-table errors and silent repeat-offset corruption. |
| [`04-git-untracked-cache/`](04-git-untracked-cache/) | [How `-uall` bypasses untrackedCache](https://nieyuanhong.github.io/en/posts/git-untracked-cache/) ([中文](https://nieyuanhong.github.io/zh/posts/git-untracked-cache/)) | `GIT_TRACE2_PERF` measurements of `core.untrackedCache`, `-uall` / `-u` bypass, and `-c status.showUntrackedFiles=all` cache thrashing. |
| [`05-append-image/`](05-append-image/) | [Appending a DwarFS image](https://nieyuanhong.github.io/en/posts/append-image/) ([中文](https://nieyuanhong.github.io/zh/posts/append-image/)) | Mounting two concatenated DwarFS images via `offset` / `imagesize`, plus 32 single-file images vs 1 batched image. |
| [`06-win-port-traps/`](06-win-port-traps/) | [Windows porting bugs](https://nieyuanhong.github.io/en/posts/win-port-traps/) ([中文](https://nieyuanhong.github.io/zh/posts/win-port-traps/)) | Minimal 15-line C reproducer for Windows LLP64 `(unsigned long)` pointer truncation. |
| [`07-archive-random-access/`](07-archive-random-access/) | [Reading just `package.json`](https://nieyuanhong.github.io/en/posts/archive-random-access/) ([中文](https://nieyuanhong.github.io/zh/posts/archive-random-access/)) | Bytes read and 7-run medians for extracting the first file (`LICENSE`) vs last file (`package.json`) across ZIP, `tar.gz`, `tar.zst`, `tar.xz`, and solid/non-solid `7z`. |
| [`08-small-files-16m/`](08-small-files-16m/) | [The same 16 MiB](https://nieyuanhong.github.io/en/posts/sixteen-megabytes/) ([中文](https://nieyuanhong.github.io/zh/posts/sixteen-megabytes/)) | Splitting 16 MiB across 1 to 32,768 files (create, `scandir+stat`, read, delete, disk allocation) plus the NTFS resident `$DATA` filename-length cutoff probe. |

## Quick start

Fetch the public corpus once for the archive / DwarFS / Zstd experiments:

```bash
curl -LO https://registry.npmjs.org/npm/-/npm-11.21.3.tgz
```

Run any experiment directly, for example:

```bash
python3 03-zstd-checkpoint/zstd_checkpoint.py npm-11.21.3.tgz
python3 04-git-untracked-cache/git_untracked_cache.py --dirs 200 --files-per-dir 100
python3 07-archive-random-access/archive_random_access.py npm-11.21.3.tgz
python3 08-small-files-16m/small_files_16m.py --rounds 3
```

If you run these on another OS or filesystem (macOS APFS, Linux Btrfs/ZFS, Windows ReFS) and see different numbers, feel free to open an issue with your OS/tool versions and output.
