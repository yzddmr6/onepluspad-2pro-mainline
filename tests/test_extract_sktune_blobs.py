# SPDX-License-Identifier: GPL-2.0-only
"""Unit tests for tools/extract-sktune-blobs.py using synthetic ACDB buffers."""
import importlib.util
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'tools/extract-sktune-blobs.py'
spec = importlib.util.spec_from_file_location('extract_sktune_blobs', SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def build_acdb(pre_blob=b'\x01\x00\x00\x00SKTunePRE!', rx_blob=b'\x02\x00\x00\x00SKTuneRX!!',
               params_override=None, dup_chunk=False):
    pool = bytearray()

    def add_pool(b):
        off = len(pool)
        pool.extend(struct.pack('<I', len(b)))
        pool.extend(b)
        return off

    if params_override is None:
        params = [
            (0x4301, mod.PID_SKTUNE_PRE_CFG, pre_blob),
            (0x4302, mod.PID_SKTUNE_RX_CFG, rx_blob),
        ]
    else:
        params = params_override

    cdde = bytearray(struct.pack('<I', len(params)))
    cddo = bytearray(struct.pack('<I', len(params)))
    for iid, pid, blob in params:
        cdde.extend(struct.pack('<II', iid, pid))
        cddo.extend(struct.pack('<I', add_pool(blob)))

    cakt = struct.pack('<II', 1, mod.KEY_CKV)
    cdlu = struct.pack('<IIIIII', 1, 1, mod.CKV_MUSIC, 0, 0, 0)
    cslu = struct.pack('<IIIII', 1, mod.SG_DEVICE_RX_SPEAKER, 1, 0, 0)

    chunks = [
        (b'POOL', bytes(pool)),
        (b'CSLU', cslu),
        (b'CAKT', cakt),
        (b'CDLU', cdlu),
        (b'CDDE', bytes(cdde)),
        (b'CDDO', bytes(cddo)),
    ]
    if dup_chunk:
        chunks.append((b'CAKT', cakt))

    body = b''.join(struct.pack('<4sI', cid, len(payload)) + payload for cid, payload in chunks)
    return struct.pack('<4sII', b'ACDB', 0, len(body)) + body


class ExtractSktuneBlobs(unittest.TestCase):
    def test_valid_extraction_writes_0644_files(self):
        pre = b'\x00\x00\x00\x00SKTune_pre_test'
        rx = b'\x00\x00\x00\x00SKTune_rx_test_data'
        acdb = build_acdb(pre, rx)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / 'test.acdb'
            out = td / 'out'
            src.write_bytes(acdb)
            proc = subprocess.run([sys.executable, str(SCRIPT), str(src), str(out)],
                                  check=True, capture_output=True, text=True)
            self.assertIn('sktune_pre.bin', proc.stdout)
            self.assertEqual((out / 'sktune_pre.bin').read_bytes(), pre)
            self.assertEqual((out / 'sktune_rx.bin').read_bytes(), rx)
            self.assertEqual(stat.S_IMODE((out / 'sktune_pre.bin').stat().st_mode), 0o644)
            self.assertEqual(stat.S_IMODE((out / 'sktune_rx.bin').stat().st_mode), 0o644)

    def test_rejects_truncated_and_duplicate_chunks(self):
        acdb = build_acdb()
        with self.assertRaises(ValueError):
            mod.parse_acdb_chunks(acdb[:-1])
        with self.assertRaises(ValueError):
            mod.parse_acdb_chunks(build_acdb(dup_chunk=True))

    def test_rejects_bad_magic_and_duplicate_pid(self):
        with self.assertRaises(ValueError):
            mod.extract_sktune_blobs(build_acdb(pre_blob=b'\x00\x00\x00\x00NotSKT!!!!'))
        dup = [
            (0x4301, mod.PID_SKTUNE_PRE_CFG, b'\x00\x00\x00\x00SKTune1111'),
            (0x4301, mod.PID_SKTUNE_PRE_CFG, b'\x00\x00\x00\x00SKTune2222'),
            (0x4302, mod.PID_SKTUNE_RX_CFG, b'\x00\x00\x00\x00SKTuneRX!!'),
        ]
        with self.assertRaises(ValueError):
            mod.extract_sktune_blobs(build_acdb(params_override=dup))

    def test_missing_rx_leaves_no_partial_output(self):
        only_pre = [(0x4301, mod.PID_SKTUNE_PRE_CFG, b'\x00\x00\x00\x00SKTunePRE!')]
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / 'only_pre.acdb'
            out = td / 'out'
            src.write_bytes(build_acdb(params_override=only_pre))
            proc = subprocess.run([sys.executable, str(SCRIPT), str(src), str(out)],
                                  capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(out.exists() and any(out.iterdir()))

    def test_truncated_cdlu_and_pool_rejected(self):
        chunks = mod.parse_acdb_chunks(build_acdb())
        chunks['CDLU'] = chunks['CDLU'][:12]
        with self.assertRaises(ValueError):
            mod.extract_subgraph_cals(chunks, mod.SG_DEVICE_RX_SPEAKER,
                                      (mod.KEY_CKV,), (mod.CKV_MUSIC,))
        chunks2 = mod.parse_acdb_chunks(build_acdb())
        chunks2['POOL'] = chunks2['POOL'][:6]
        with self.assertRaises(ValueError):
            mod.extract_subgraph_cals(chunks2, mod.SG_DEVICE_RX_SPEAKER,
                                      (mod.KEY_CKV,), (mod.CKV_MUSIC,))

    def test_bad_acdb_magic_and_count_mismatches_rejected(self):
        with self.assertRaises(ValueError):
            mod.parse_acdb_chunks(b'NOPE' + b'\x00' * 16)
        chunks = mod.parse_acdb_chunks(build_acdb())
        chunks['CDLU'] = struct.pack('<II', 2, 1) + chunks['CDLU'][8:]
        with self.assertRaises(ValueError):
            mod.extract_subgraph_cals(chunks, mod.SG_DEVICE_RX_SPEAKER,
                                      (mod.KEY_CKV,), (mod.CKV_MUSIC,))
        chunks2 = mod.parse_acdb_chunks(build_acdb())
        chunks2['CDDO'] = struct.pack('<I', 1) + chunks2['CDDO'][4:]
        with self.assertRaises(ValueError):
            mod.extract_subgraph_cals(chunks2, mod.SG_DEVICE_RX_SPEAKER,
                                      (mod.KEY_CKV,), (mod.CKV_MUSIC,))

    def test_skips_unrelated_tables_and_ckv_values(self):
        chunks = mod.parse_acdb_chunks(build_acdb())
        # Append an unrelated key table and a non-zero CKV entry pointing at invalid offsets.
        other_ck_off = len(chunks['CAKT'])
        chunks['CAKT'] += struct.pack('<II', 1, 0xDEADBEEF)
        chunks['CDLU'] = (struct.pack('<II', 1, 2)
                          + struct.pack('<IIII', 99, 0xFFFF, 0xFFFF, 0)
                          + chunks['CDLU'][8:])
        other_lut_off = 0xFFFF
        chunks['CSLU'] = struct.pack('<IIIIIII', 1, mod.SG_DEVICE_RX_SPEAKER, 2,
                                     other_ck_off, other_lut_off, 0, 0)
        body = b''.join(struct.pack('<4sI', k.encode(), len(v)) + v
                        for k, v in chunks.items())
        acdb = struct.pack('<4sII', b'ACDB', 0, len(body)) + body
        found = mod.extract_sktune_blobs(acdb)
        self.assertEqual(set(found), {'sktune_pre.bin', 'sktune_rx.bin'})


if __name__ == '__main__':
    unittest.main()
