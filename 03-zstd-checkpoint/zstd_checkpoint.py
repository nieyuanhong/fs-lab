#!/usr/bin/env python3
"""Inspect RFC 8878 Zstd block headers and test cold resumption at every block boundary."""
import argparse
import ctypes
import ctypes.util
import gzip
import hashlib
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

try:
    from compression import zstd as pyzstd
except ImportError:
    pyzstd = None


def parse_zstd_frames(buf: bytes):
    pos = 0
    n = len(buf)
    frames = []
    while pos < n:
        magic = struct.unpack_from("<I", buf, pos)[0]
        if (magic & 0xFFFFFFF0) == 0x184D2A50:
            skip_sz = struct.unpack_from("<I", buf, pos + 4)[0]
            pos += 8 + skip_sz
            continue
        assert magic == 0xFD2FB528, f"Bad magic 0x{magic:08x} at {pos}"
        frame_start = pos
        pos += 4
        fhd = buf[pos]
        pos += 1
        fcs_flag = (fhd >> 6) & 3
        single_seg = (fhd >> 5) & 1
        checksum_flag = (fhd >> 2) & 1
        dict_id_flag = fhd & 3
        assert ((fhd >> 3) & 1) == 0

        window_size = None
        if not single_seg:
            wd = buf[pos]
            pos += 1
            exp, mant = wd >> 3, wd & 7
            wbase = 1 << (10 + exp)
            window_size = wbase + (wbase >> 3) * mant

        pos += [0, 1, 2, 4][dict_id_flag]
        fcs_len = [1 if single_seg else 0, 2, 4, 8][fcs_flag]
        fcs = None
        if fcs_len == 1:
            fcs = buf[pos]
        elif fcs_len == 2:
            fcs = struct.unpack_from("<H", buf, pos)[0] + 256
        elif fcs_len == 4:
            fcs = struct.unpack_from("<I", buf, pos)[0]
        elif fcs_len == 8:
            fcs = struct.unpack_from("<Q", buf, pos)[0]
        pos += fcs_len
        if single_seg:
            window_size = fcs

        header_bytes = buf[frame_start:pos]
        blocks = []
        while True:
            bstart = pos
            bhdr = buf[pos] | (buf[pos + 1] << 8) | (buf[pos + 2] << 16)
            pos += 3
            last_block = bhdr & 1
            block_type = (bhdr >> 1) & 3
            block_size = bhdr >> 3
            assert block_type != 3
            payload_len = 1 if block_type == 1 else block_size
            payload_start = pos
            payload_end = pos + payload_len
            info = {
                "offset": bstart,
                "last": last_block,
                "block_type": block_type,
                "payload_len": payload_len,
                "raw_block_bytes": buf[bstart:payload_end],
                "lit_type": None,
                "ll_mode": None,
                "of_mode": None,
                "ml_mode": None,
            }
            if block_type == 2:
                p = payload_start
                l0 = buf[p]
                lit_type = l0 & 3
                size_fmt = (l0 >> 2) & 3
                info["lit_type"] = lit_type
                if lit_type in (0, 1):
                    if size_fmt in (0, 2):
                        regen_sz, lhdr = l0 >> 3, 1
                    elif size_fmt == 1:
                        regen_sz, lhdr = (l0 >> 4) | (buf[p + 1] << 4), 2
                    else:
                        regen_sz, lhdr = (l0 >> 4) | (buf[p + 1] << 4) | (buf[p + 2] << 12), 3
                    lit_total = lhdr + (1 if lit_type == 1 else regen_sz)
                else:
                    if size_fmt in (0, 1):
                        val = buf[p] | (buf[p + 1] << 8) | (buf[p + 2] << 16)
                        comp_sz, lhdr = (val >> 14) & 0x3FF, 3
                    elif size_fmt == 2:
                        val = struct.unpack_from("<I", buf, p)[0]
                        comp_sz, lhdr = (val >> 18) & 0x3FFF, 4
                    else:
                        val = int.from_bytes(buf[p:p + 5], "little")
                        comp_sz, lhdr = (val >> 22) & 0x3FFFF, 5
                    lit_total = lhdr + comp_sz
                seq_p = payload_start + lit_total
                b_seq = buf[seq_p]
                seq_p += 1
                if b_seq == 0:
                    nb_seq = 0
                elif b_seq < 128:
                    nb_seq = b_seq
                elif b_seq < 255:
                    nb_seq = ((b_seq - 128) << 8) + buf[seq_p]
                    seq_p += 1
                else:
                    nb_seq = buf[seq_p] + (buf[seq_p + 1] << 8) + 0x7F00
                    seq_p += 2
                if nb_seq > 0:
                    scm = buf[seq_p]
                    assert (scm & 3) == 0
                    info["ll_mode"] = (scm >> 6) & 3
                    info["of_mode"] = (scm >> 4) & 3
                    info["ml_mode"] = (scm >> 2) & 3
            blocks.append(info)
            pos = payload_end
            if last_block:
                break
        if checksum_flag:
            pos += 4
        frames.append({"window_size": window_size, "header_bytes": header_bytes, "blocks": blocks})
    assert pos == n
    return frames


def load_libzstd(path: str | None):
    lib = path or ctypes.util.find_library("zstd")
    if not lib:
        raise SystemExit("Could not locate libzstd; pass --libzstd /path/to/libzstd")
    dll = ctypes.CDLL(lib)
    dll.ZSTD_createDCtx.restype = ctypes.c_void_p
    dll.ZSTD_freeDCtx.argtypes = [ctypes.c_void_p]
    dll.ZSTD_decompressBegin.argtypes = [ctypes.c_void_p]
    dll.ZSTD_decompressBegin.restype = ctypes.c_size_t
    dll.ZSTD_decompressBegin_usingDict.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    dll.ZSTD_decompressBegin_usingDict.restype = ctypes.c_size_t
    dll.ZSTD_decompressContinue.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t
    ]
    dll.ZSTD_decompressContinue.restype = ctypes.c_size_t
    dll.ZSTD_nextSrcSizeToDecompress.argtypes = [ctypes.c_void_p]
    dll.ZSTD_nextSrcSizeToDecompress.restype = ctypes.c_size_t
    dll.ZSTD_isError.argtypes = [ctypes.c_size_t]
    dll.ZSTD_isError.restype = ctypes.c_uint
    dll.ZSTD_getErrorName.argtypes = [ctypes.c_size_t]
    dll.ZSTD_getErrorName.restype = ctypes.c_char_p
    return dll


def build_minimal_frame_header(window_size: int) -> bytes:
    for exp in range(32):
        base = 1 << (10 + exp)
        for mant in range(8):
            if base + (base >> 3) * mant >= max(window_size, 1024):
                return struct.pack("<IBB", 0xFD2FB528, 0x00, (exp << 3) | mant)
    return struct.pack("<IBB", 0xFD2FB528, 0x00, 0xF8)


def test_resumption(dll, frame, raw_tar: bytes):
    dctx = dll.ZSTD_createDCtx()
    full_out = ctypes.create_string_buffer(len(raw_tar))
    full_addr = ctypes.addressof(full_out)
    assert not dll.ZSTD_isError(dll.ZSTD_decompressBegin(dctx))
    hdr = frame["header_bytes"]
    hi = 0
    while hi < len(hdr):
        need = dll.ZSTD_nextSrcSizeToDecompress(dctx)
        assert not dll.ZSTD_isError(dll.ZSTD_decompressContinue(dctx, full_addr, len(raw_tar), hdr[hi:hi + need], need))
        hi += need
    slices = []
    uoff = 0
    for blk in frame["blocks"]:
        assert not dll.ZSTD_isError(dll.ZSTD_decompressContinue(dctx, full_addr + uoff, len(raw_tar) - uoff, blk["raw_block_bytes"][:3], 3))
        r2 = dll.ZSTD_decompressContinue(dctx, full_addr + uoff, len(raw_tar) - uoff, blk["raw_block_bytes"][3:], blk["payload_len"])
        assert not dll.ZSTD_isError(r2)
        assert full_out.raw[uoff:uoff + r2] == raw_tar[uoff:uoff + r2]
        slices.append((uoff, r2))
        uoff += r2
    assert uoff == len(raw_tar)

    out_buf = ctypes.create_string_buffer(128 * 1024)
    syn_hdr = build_minimal_frame_header(frame["window_size"])
    err, silent, exact = 0, 0, 0
    for i in range(1, len(frame["blocks"])):
        blk = frame["blocks"][i]
        u_start, u_len = slices[i]
        expected = raw_tar[u_start:u_start + u_len]
        window = raw_tar[max(0, u_start - frame["window_size"]):u_start]
        assert not dll.ZSTD_isError(dll.ZSTD_decompressBegin_usingDict(dctx, window, len(window)))
        hi = 0
        while hi < len(syn_hdr):
            need = dll.ZSTD_nextSrcSizeToDecompress(dctx)
            assert not dll.ZSTD_isError(dll.ZSTD_decompressContinue(dctx, out_buf, len(out_buf), syn_hdr[hi:hi + need], need))
            hi += need
        r1 = dll.ZSTD_decompressContinue(dctx, out_buf, len(out_buf), blk["raw_block_bytes"][:3], 3)
        if dll.ZSTD_isError(r1):
            err += 1
            continue
        r2 = dll.ZSTD_decompressContinue(dctx, out_buf, len(out_buf), blk["raw_block_bytes"][3:], blk["payload_len"])
        if dll.ZSTD_isError(r2):
            err += 1
            continue
        if out_buf.raw[:r2] == expected:
            exact += 1
        else:
            silent += 1
    dll.ZSTD_freeDCtx(dctx)
    return err, silent, exact


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tgz", type=Path, help="Path to npm-11.21.3.tgz")
    ap.add_argument("--zstd", default=shutil.which("zstd") or "zstd")
    ap.add_argument("--libzstd", default=None)
    args = ap.parse_args()

    raw_tar = gzip.decompress(args.tgz.read_bytes())
    print(f"Raw tar: {len(raw_tar):,} B (SHA256={hashlib.sha256(raw_tar).hexdigest()[:16]})")
    dll = load_libzstd(args.libzstd)

    with tempfile.TemporaryDirectory(prefix="zstd-chk-") as tmp:
        tar_path = Path(tmp) / "input.tar"
        tar_path.write_bytes(raw_tar)
        for level in (1, 3, 9, 19):
            zst_path = Path(tmp) / f"L{level}.zst"
            subprocess.run([args.zstd, f"-{level}", "-T1", "--no-check", "-f", "-q", str(tar_path), "-o", str(zst_path)], check=True)
            buf = zst_path.read_bytes()
            f = parse_zstd_frames(buf)[0]
            nonfirst = f["blocks"][1:]
            treeless = sum(1 for b in nonfirst if b["lit_type"] == 3)
            fse_rep = sum(1 for b in nonfirst if b["block_type"] == 2 and (b["ll_mode"] == 3 or b["of_mode"] == 3 or b["ml_mode"] == 3))
            err, silent, exact = test_resumption(dll, f, raw_tar)
            print(
                f"level=-{level:2d} | size={len(buf):9,d} B | window={f['window_size']:9,d} B | "
                f"nonfirst={len(nonfirst):3d} (treeless={treeless:2d}, fse_rep={fse_rep:3d}) | "
                f"err={err:3d} silent_wrong={silent:2d} exact={exact:3d}"
            )
    if pyzstd is not None:
        print("\nMulti-frame independent Zstd totals:")
        for level in (3, 9):
            for kib in (128, 256, 512, 1024):
                csz = kib * 1024
                total = sum(len(pyzstd.compress(raw_tar[o:o + csz], level=level)) for o in range(0, len(raw_tar), csz))
                print(f"  level=-{level} {kib:4d} KiB frames: {total:,} B")


if __name__ == "__main__":
    main()
