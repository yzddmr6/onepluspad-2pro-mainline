#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""erhai-device-support must remap the stylus side button away from KEY_F21."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / 'packaging/erhai-device-support'
HWDB = PACKAGE / 'tree/usr/lib/udev/hwdb.d/90-erhai-pencil-button.hwdb'


class PencilButtonHwdbTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hwdb = HWDB.read_text()
        cls.postinst = (PACKAGE / 'postinst').read_text()
        cls.postrm = (PACKAGE / 'postrm').read_text()

    def test_hwdb_matches_modalias_and_maps_usage_to_f18(self):
        active = [
            line for line in self.hwdb.splitlines()
            if line and not line.startswith('#')
        ]
        self.assertEqual(active, [
            'evdev:input:b0005v330Ap0001*',
            ' KEYBOARD_KEY_70070=f18',
        ])

    def test_hwdb_syntax(self):
        self.assertTrue(self.hwdb.endswith('\n'))
        modalias = assignment = 0
        saw_modalias = False
        for line in self.hwdb.splitlines():
            if not line or line.startswith('#'):
                continue
            if line.startswith(' '):
                self.assertTrue(saw_modalias, line)
                self.assertRegex(line, r'^ KEYBOARD_KEY_[0-9A-Fa-f]+=[a-z0-9_]+$')
                assignment += 1
            else:
                self.assertRegex(line, r'^evdev:input:b[0-9A-Fa-f]{4}v[0-9A-Fa-f]{4}p[0-9A-Fa-f]{4}\*$')
                saw_modalias = True
                modalias += 1
        self.assertEqual(modalias, 1)
        self.assertEqual(assignment, 1)

    def test_systemd_hwdb_strict_compile_and_queries(self):
        tool = shutil.which('systemd-hwdb')
        if not tool:
            self.skipTest('systemd-hwdb not installed')
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            hwdb_dir = root / 'etc/udev/hwdb.d'
            hwdb_dir.mkdir(parents=True)
            (hwdb_dir / HWDB.name).write_text(self.hwdb)
            subprocess.run(
                [tool, f'--root={root}', '--strict', 'update'],
                check=True,
                capture_output=True,
                text=True,
            )
            pos = subprocess.run(
                [tool, f'--root={root}', 'query', 'evdev:input:b0005v330Ap0001e0100'],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(pos.stdout.strip().splitlines(), ['KEYBOARD_KEY_70070=f18'])
            neg = subprocess.run(
                [tool, f'--root={root}', 'query', 'evdev:input:b0005v0000p0000e0000'],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertNotIn('KEYBOARD_KEY_70070', neg.stdout)

    def test_postinst_and_postrm_hwdb_handling(self):
        self.assertIn('systemd-hwdb update', self.postinst)
        self.assertIn('udevadm control --reload', self.postinst)
        self.assertIn('/sys/bus/hid/devices/0005:330A:0001.*/input/input*/event*', self.postinst)
        self.assertIn('udevadm trigger --action=change', self.postinst)
        self.assertIn('systemd-hwdb update', self.postrm)
        self.assertIn('udevadm control --reload', self.postrm)


if __name__ == '__main__':
    unittest.main()
