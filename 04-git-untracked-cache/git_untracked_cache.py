#!/usr/bin/env python3
"""Measure Git core.untrackedCache with normal status, -uall, -u, and status.showUntrackedFiles=all."""
import argparse
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


def run_git(repo: Path, args: list[str], trace: bool = False):
    env = os.environ.copy()
    tf = None
    if trace:
        fd, path = tempfile.mkstemp(prefix="git-t2-", suffix=".log")
        os.close(fd)
        tf = Path(path)
        env["GIT_TRACE2_PERF"] = str(tf)
    t0 = time.perf_counter()
    subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, stdout=subprocess.DEVNULL)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    out = {"ms": ms}
    if tf:
        for line in tf.read_text(errors="replace").splitlines():
            if "| data " in line or "| data_json " in line:
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 9 and ":" in parts[8]:
                    k, v = parts[8].split(":", 1)
                    if any(w in k for w in ("preload/sum_lstat", "paths-visited", "opendir", "node-creation")):
                        out[k.lstrip(".")] = v
        tf.unlink(missing_ok=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dirs", type=int, default=200)
    ap.add_argument("--files-per-dir", type=int, default=100)
    ap.add_argument("--no-fsmonitor", action="store_true")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="git-uc-") as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        run_git(repo, ["init", "-q"])
        run_git(repo, ["config", "user.name", "Test"])
        run_git(repo, ["config", "user.email", "test@example.com"])
        for d in range(args.dirs):
            ddir = repo / "src" / f"pkg-{d:03d}"
            ddir.mkdir(parents=True, exist_ok=True)
            for f in range(args.files_per_dir):
                (ddir / f"mod-{f:03d}.js").write_text(f"export const id = {d * args.files_per_dir + f};\n")
        run_git(repo, ["add", "."])
        run_git(repo, ["commit", "-q", "-m", "init"])
        time.sleep(1.2)
        run_git(repo, ["config", "core.untrackedCache", "true"])
        if not args.no_fsmonitor:
            run_git(repo, ["config", "core.fsmonitor", "true"])

        try:
            for label, cmd in [
                ("normal (1st populate)", ["status", "--porcelain"]),
                ("normal (2nd warm)", ["status", "--porcelain"]),
                ("-unormal", ["status", "--porcelain", "-unormal"]),
                ("-uall ONLY (1st)", ["status", "--porcelain", "-uall"]),
                ("-uall ONLY (2nd)", ["status", "--porcelain", "-uall"]),
                ("-u ONLY", ["status", "--porcelain", "-u"]),
                ("normal after -uall", ["status", "--porcelain"]),
                ("-c config=all + -uall (1st)", ["-c", "status.showUntrackedFiles=all", "status", "--porcelain", "-uall"]),
                ("-c config=all + -uall (2nd)", ["-c", "status.showUntrackedFiles=all", "status", "--porcelain", "-uall"]),
                ("normal after -c config=all", ["status", "--porcelain"]),
            ]:
                print(f"{label:30s} -> {run_git(repo, cmd, trace=True)}")
        finally:
            if not args.no_fsmonitor:
                subprocess.run(["git", "-C", str(repo), "fsmonitor--daemon", "stop"], capture_output=True)


if __name__ == "__main__":
    main()
