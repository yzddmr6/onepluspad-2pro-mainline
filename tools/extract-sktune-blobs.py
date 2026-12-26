#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Extract default AWINIC SKTune (CKV 0) calibration blobs from erhai ACDB.

Extracts the two proprietary calibration payloads loaded by the kernel SKTune
support (sound/soc/qcom/qdsp6/audioreach.c) from the device's own ColorOS
vendor_sun_mtp_acdb_cal.acdb (on the ColorOS vendor/odm partition; exact path
varies by build) into /usr/lib/firmware/qcom/sm8750/erhai/:
  - sktune_pre.bin  (SG 0xb0000002, CKV 0, PID 0x10013d26)
  - sktune_rx.bin   (SG 0xb0000002, CKV 0, PID 0x10013d12)

Note: ACDB chunks do not carry a verified board identity string here; run this
only on OnePlus Pad 2 Pro (erhai / OPD2413) vendor_sun_mtp_acdb_cal.acdb.
"""

import hashlib
import json
import os
import struct
import sys
import tempfile
from pathlib import Path

SG_DEVICE_RX_SPEAKER = 0xB0000002
KEY_CKV = 0xEF000000
CKV_MUSIC = 0
PID_SKTUNE_RX_CFG = 0x10013D12
PID_SKTUNE_PRE_CFG = 0x10013D26
TARGETS = {
    PID_SKTUNE_PRE_CFG: "sktune_pre.bin",
    PID_SKTUNE_RX_CFG: "sktune_rx.bin",
}
REQUIRED_CHUNKS = ("POOL", "CSLU", "CAKT", "CDLU", "CDDE", "CDDO")


def unpack_checked(fmt: str, buf: bytes, off: int, label: str):
    size = struct.calcsize(fmt)
    if off < 0 or off + size > len(buf):
        raise ValueError(f"{label} out of bounds at offset {off:#x} (need {size}, len {len(buf)})")
    return struct.unpack_from(fmt, buf, off), off + size


def parse_acdb_chunks(data: bytes) -> dict[str, bytes]:
    if len(data) < 12:
        raise ValueError("ACDB file is too short")
    # Header is <4sII> (magic, flags, total_size); total_size convention varies
    # across tools, so enforce exact chunk bounds below instead of assuming it.
    (magic, _flags, _total_size), off = unpack_checked("<4sII", data, 0, "ACDB header")
    if magic != b"ACDB":
        raise ValueError(f"Not an ACDB file: magic={magic!r}")
    chunks: dict[str, bytes] = {}
    while off < len(data):
        if len(data) - off < 8:
            raise ValueError(f"Trailing {len(data) - off} byte(s) after last ACDB chunk")
        (cid, csize), off = unpack_checked("<4sI", data, off, "ACDB chunk header")
        if off + csize > len(data):
            raise ValueError(f"Truncated ACDB chunk {cid!r} at {off:#x} (size {csize})")
        name = cid.decode("latin1")
        if name in chunks:
            raise ValueError(f"Duplicate ACDB chunk {name!r}")
        chunks[name] = data[off : off + csize]
        off += csize
    missing = [name for name in REQUIRED_CHUNKS if name not in chunks]
    if missing:
        raise ValueError(f"Missing required ACDB chunk(s): {missing}")
    return chunks


def read_pool_blob(pool: bytes, poff: int) -> bytes:
    (sz,), start = unpack_checked("<I", pool, poff, "POOL blob length")
    if start + sz > len(pool):
        raise ValueError(f"Truncated POOL blob at {poff:#x} (size {sz}, pool {len(pool)})")
    return pool[start : start + sz]


def extract_subgraph_cals(chunks: dict[str, bytes], target_sg: int,
                          target_keys: tuple[int, ...], target_vals: tuple[int, ...]):
    pool = chunks["POOL"]
    cslu, cakt = chunks["CSLU"], chunks["CAKT"]
    cdlu, cdde, cddo = chunks["CDLU"], chunks["CDDE"], chunks["CDDO"]

    (ncslu,), pos = unpack_checked("<I", cslu, 0, "CSLU count")
    matched = []
    for _ in range(ncslu):
        (sg_id, ntables), pos = unpack_checked("<II", cslu, pos, "CSLU subgraph entry")
        if pos + ntables * 8 > len(cslu):
            raise ValueError(f"Truncated CSLU table list for SG {sg_id:#x}")
        tables = []
        for _ in range(ntables):
            pair, pos = unpack_checked("<II", cslu, pos, "CSLU table ref")
            tables.append(pair)
        if sg_id != target_sg:
            continue
        for ck_off, lut_off in tables:
            (nkeys,), ck_pos = unpack_checked("<I", cakt, ck_off, "CAKT key count")
            if ck_pos + nkeys * 4 > len(cakt):
                raise ValueError(f"Truncated CAKT key list at {ck_off:#x}")
            keys = struct.unpack_from(f"<{nkeys}I", cakt, ck_pos) if nkeys else ()
            if keys != target_keys:
                continue
            (nk, ne), p = unpack_checked("<II", cdlu, lut_off, "CDLU header")
            if nk != nkeys:
                raise ValueError(f"CDLU key count {nk} does not match CAKT count {nkeys}")
            for _ in range(ne):
                if p + nk * 4 > len(cdlu):
                    raise ValueError(f"Truncated CDLU key values at {p:#x}")
                vals = struct.unpack_from(f"<{nk}I", cdlu, p) if nk else ()
                p += 4 * nk
                # Third u32 in CDLU entry is unused by this lookup path (observed on Erhai_20250730_V16).
                (de_off, do_off, _extra), p = unpack_checked("<III", cdlu, p, "CDLU entry")
                if vals != target_vals:
                    continue
                (nparams,), de_pos = unpack_checked("<I", cdde, de_off, "CDDE param count")
                (ndoffs,), do_pos = unpack_checked("<I", cddo, do_off, "CDDO offset count")
                if nparams != ndoffs:
                    raise ValueError(f"CDDE count {nparams} does not match CDDO count {ndoffs}")
                params = []
                for _ in range(nparams):
                    (iid, pid), de_pos = unpack_checked("<II", cdde, de_pos, "CDDE param entry")
                    (poff,), do_pos = unpack_checked("<I", cddo, do_pos, "CDDO param offset")
                    params.append((iid, pid, read_pool_blob(pool, poff)))
                matched.append(params)
    return matched


def write_atomic(path: Path, payload: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def extract_sktune_blobs(data: bytes) -> dict[str, bytes]:
    chunks = parse_acdb_chunks(data)
    found: dict[str, bytes] = {}

    for params in extract_subgraph_cals(chunks, SG_DEVICE_RX_SPEAKER, (KEY_CKV,), (CKV_MUSIC,)):
        for _iid, pid, blob in params:
            fname = TARGETS.get(pid)
            if not fname:
                continue
            if fname in found:
                raise ValueError(f"Duplicate SKTune CKV {CKV_MUSIC} blob for PID {pid:#x}")
            # Offset 4..10 == b"SKTune" observed in Erhai_20250730_V16 CKV 0 payloads.
            if len(blob) < 10 or blob[4:10] != b"SKTune":
                raise ValueError(f"Unexpected magic for PID {pid:#x}: {blob[:16]!r}")
            found[fname] = blob

    missing = sorted(set(TARGETS.values()) - set(found))
    if missing:
        raise ValueError(f"Missing SKTune CKV {CKV_MUSIC} blob(s) in ACDB: {missing}")
    return found


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <vendor_sun_mtp_acdb_cal.acdb> <out_dir>", file=sys.stderr)
        return 1

    acdb_path = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    data = acdb_path.read_bytes()
    blobs = extract_sktune_blobs(data)

    out_dir.mkdir(parents=True, exist_ok=True)
    # Validate both blobs before replacing anything; each file is replaced
    # atomically with fsync + os.replace() (not a single transaction across both).
    extracted = {}
    for pid, fname in TARGETS.items():
        blob = blobs[fname]
        write_atomic(out_dir / fname, blob)
        extracted[fname] = {
            "pid": hex(pid),
            "size": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
        }

    summary = {
        "source_name": acdb_path.name,
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "subgraph": hex(SG_DEVICE_RX_SPEAKER),
        "ckv": CKV_MUSIC,
        "files": extracted,
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
