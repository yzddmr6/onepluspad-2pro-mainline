# SPDX-License-Identifier: GPL-2.0-only
"""Partition plans of prepare-dualboot.py for the dual-boot and Linux-only layouts."""
import importlib.util
from pathlib import Path
import unittest

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
spec = importlib.util.spec_from_file_location('prepare_dualboot', TOOLS / 'prepare-dualboot.py')
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)

START = 3617586
LAST = START + 470 * prepare.GIB // prepare.SECTOR
INFO = (f'Partition GUID code: EBD0A0A2-B9E5-4433-87C0-68B6B72699C7 (Microsoft basic data)\n'
        f'Partition unique GUID: 11111111-2222-3333-4444-555555555555\n'
        f'First sector: {START} (at 13.8 GiB)\nLast sector: {LAST} (at 483.8 GiB)\n'
        f'Attribute flags: 0000000000000000\nPartition name: \'userdata\'\n')


def ranges(command):
    return {int(a.split(':')[0][6:]): tuple(map(int, a.split(':')[1:])) for a in command if a.startswith('--new=')}


class Layouts(unittest.TestCase):
    def check(self, android_gib):
        command = prepare.layout_commands('/dev/sda', INFO, LAST, android_gib)
        parts = ranges(command)
        self.assertEqual(parts[15], (START, START + android_gib * prepare.GIB // prepare.SECTOR - 1))
        self.assertEqual(parts[16][0] % (8 * 1024 ** 2 // prepare.SECTOR), 0)
        self.assertEqual(parts[16][1] - parts[16][0] + 1, 60 * prepare.GIB // prepare.SECTOR)
        self.assertEqual(parts[17], (parts[16][1] + 1, LAST))
        self.assertIn('--change-name=15:userdata', command)
        self.assertIn('--partition-guid=15:11111111-2222-3333-4444-555555555555', command)
        return parts

    def test_default_is_the_dual_boot_layout(self):
        self.assertEqual(prepare.layout_commands('/dev/sda', INFO, LAST),
                         prepare.layout_commands('/dev/sda', INFO, LAST, 200))
        self.check(200)

    def test_linux_only_gives_the_rest_to_linux_data(self):
        dual, linux_only = self.check(200), self.check(16)
        gained = (linux_only[17][1] - linux_only[17][0]) - (dual[17][1] - dual[17][0])
        self.assertAlmostEqual(gained * prepare.SECTOR / prepare.GIB, 184, delta=0.01)

    def test_android_below_minimum_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, 'at least 16 GiB'):
            prepare.layout_commands('/dev/sda', INFO, LAST, 15)

    def test_android_leaving_no_linux_data_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, 'less than 8 GiB'):
            prepare.layout_commands('/dev/sda', INFO, LAST, 405)


if __name__ == '__main__':
    unittest.main()
