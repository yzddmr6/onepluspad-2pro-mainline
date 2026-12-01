# SPDX-License-Identifier: GPL-2.0-only
"""Run init-ncm's persistent-root path to its end with a one-second recovery window.

The recovery timer, the root block, the hand-off function and the closing guard
are taken from initramfs/init-ncm unchanged except for paths; mounts, root-fsck,
sync and reboot are host fakes. This establishes the shell flow, not hardware
recovery: after any exit that does not reach switch_root the timer runs again,
and it never runs while root-fsck does.
"""
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[1]


def between(text, start, end):
    head = text.index(start)
    return text[head:text.index(end, head)]


class InitramfsRecovery(unittest.TestCase):
    def run_init(self, fsck_status, with_systemd):
        source = (REPO / 'initramfs/init-ncm').read_text()
        arm = between(source, 'arm_recovery() {\n', '\n}\n') + '\n}\n'
        handoff = between(source, 'switch_to_newroot() {\n', '\n}\n') + '\n}\n'
        root = between(source, '\tif [ -n "$ROOT_SPEC" ]; then\n\t\t{\n', '\nelse\n\techo USB_SETUP_FAILURE')
        tail = between(source, '# Nothing was handed off', 'while :; do sleep 60; done')
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            bin_dir, evidence, newroot = tmp / 'bin', tmp / 'evidence', tmp / 'newroot'
            for path in (bin_dir, evidence, newroot):
                path.mkdir()
            if with_systemd:
                (newroot / 'usr/lib/systemd').mkdir(parents=True)
                (newroot / 'usr/lib/systemd/systemd').write_text('#!/bin/sh\n')
                (newroot / 'usr/lib/systemd/systemd').chmod(0o755)
            log = tmp / 'events'
            # Name the fake by path: a busybox sh may prefer its own reboot applet over PATH.
            self.assertEqual(arm.count(' reboot -f -n'), 1)
            arm = arm.replace(' reboot -f -n', f' {bin_dir}/reboot -f -n')
            fakes = {
                'root-fsck': 'echo FSCK_START >> "$EVENTS"; sleep 2; echo FSCK_DONE >> "$EVENTS"; exit "$FSCK_STATUS"',
                'reboot': 'echo "REBOOT $*" >> "$EVENTS"',
                'sync': ':',
            }
            for name, body in fakes.items():
                (bin_dir / name).write_text('#!/bin/sh\n' + body + '\n')
                (bin_dir / name).chmod(0o755)
            script = ('ROOT_SPEC=PARTLABEL=linux_rootfs\nWATCHDOG_SECONDS=1\nSESSION_EXPLICIT=0\n'
                      'ROOTFS_URL=\nDEBUG_CHANNEL=0\nHEARTBEAT_PID=\n'
                      'find_partlabel() { echo /dev/test-root; }\n'
                      'pidof() { :; }\n'
                      # Only the ext4 root mount succeeds; moving it over / fails, so the hand-off returns.
                      'mount() { echo "MOUNT $*" >> "$EVENTS"; case "$*" in *"-o move"*) return 1 ;; esac; }\n'
                      'grep() { case "$*" in *"ext4 "*) [ -n "$MOUNTED" ] ;; *) return 0 ;; esac; }\n'
                      + arm + handoff + 'arm_recovery\n' + root + '\n' + tail + 'sleep 8\n')
            # MOUNTED stands in for /proc/mounts in the "root is mounted" check after the root block.
            script = script.replace('\tif [ -n "$ROOT_SPEC" ] && grep -q', '\t[ "$FSCK_STATUS" = 0 ] && MOUNTED=1\n\tif [ -n "$ROOT_SPEC" ] && grep -q', 1)
            for old, new in (('/run/evidence', str(evidence)), ('/dev/console', str(tmp / 'console')),
                             ('/proc/sysrq-trigger', str(tmp / 'sysrq')), ('/newroot', str(newroot)),
                             ('/bin/erhai-physical-platform', str(bin_dir / 'absent'))):
                script = script.replace(old, new)
            env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', EVENTS=str(log),
                       FSCK_STATUS=str(fsck_status))
            started = time.monotonic()
            shell = subprocess.Popen(['sh', '-c', script], env=env, start_new_session=True,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                while time.monotonic() - started < 8:
                    if log.exists() and 'REBOOT' in log.read_text():
                        break
                    time.sleep(0.1)
            finally:
                os.killpg(shell.pid, signal.SIGKILL)
                shell.wait()
            events = log.read_text().splitlines() if log.exists() else []
            return events, (tmp / 'console').read_text() if (tmp / 'console').exists() else ''

    def test_failed_root_check_restarts_after_the_window(self):
        events, console = self.run_init(4, with_systemd=True)
        self.assertIn('REBOOT -f -n', events)
        # The one-second timer did not fire during the two-second check.
        self.assertLess(events.index('FSCK_DONE'), events.index('REBOOT -f -n'))
        self.assertFalse(any(e.startswith('MOUNT -t ext4') for e in events))
        self.assertIn('Root fsck failed', console)

    def test_returned_hand_off_restarts_after_the_window(self):
        events, console = self.run_init(0, with_systemd=True)
        self.assertLess(events.index('FSCK_DONE'), events.index('REBOOT -f -n'))
        # The hand-off disarmed the timer and returned; the closing guard armed it again.
        self.assertTrue(any('-o move' in e for e in events))
        self.assertIn('boot stopped; restarting in 1s', console)

    def test_root_without_systemd_restarts_after_the_window(self):
        events, _ = self.run_init(0, with_systemd=False)
        self.assertTrue(any(e.startswith('MOUNT -t ext4') for e in events))
        self.assertFalse(any('-o move' in e for e in events))
        self.assertIn('REBOOT -f -n', events)


if __name__ == '__main__':
    unittest.main()
