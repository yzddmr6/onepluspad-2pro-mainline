# SPDX-License-Identifier: GPL-2.0-only
"""Exercise real file writes at the switcher's failure boundaries."""
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SWITCH = Path(__file__).resolve().parents[1] / 'switch/erhai-switch'
PARTS = ('boot', 'init_boot', 'vendor_boot')


class SwitchFailureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store, self.dev, self.bin = (root / x for x in ('store', 'dev', 'bin'))
        for path in (self.store, self.dev, self.bin):
            path.mkdir()
        self.wrapper('id', '[ "$1" = -u ] && { echo 0; exit; }; exec /usr/bin/id "$@"')
        self.env = {**os.environ, 'PATH': str(self.bin) + ':' + os.environ['PATH']}
        for kind in ('android', 'ubuntu'):
            directory = self.store / kind
            directory.mkdir()
            for name in PARTS:
                data = (kind + ' ' + name).encode().ljust(4096, b'\0')
                (directory / (name + '.img')).write_bytes(data)
                if kind == 'android':
                    (self.dev / (name + '_a')).write_bytes(data)
            self.sums(kind)
        battery = self.dev / 'power_supply/battery'
        battery.mkdir(parents=True)
        (battery / 'type').write_text('Battery\n')
        (battery / 'capacity').write_text('80\n')
        self.backup = {p.name: p.read_bytes() for p in (self.store / 'android').iterdir()}
        self.original = {p.name: p.read_bytes() for p in self.dev.iterdir() if p.is_file()}

    def tearDown(self):
        self.tmp.cleanup()

    def wrapper(self, name, body):
        p = self.bin / name
        p.write_text('#!/bin/sh\n' + body + '\n')
        p.chmod(0o755)

    def sums(self, kind):
        directory = self.store / kind
        (directory / 'SHA256SUMS').write_text(''.join(
            hashlib.sha256((directory / (n + '.img')).read_bytes()).hexdigest() + '  ' + n + '.img\n'
            for n in PARTS))

    def switch(self, command):
        return subprocess.run(['sh', str(SWITCH), command, '--no-reboot', '--slot', '_a',
                               '--store', str(self.store), '--dev-dir', str(self.dev)],
                              env=self.env, text=True, capture_output=True, timeout=10)

    def test_short_last_image_refused_before_first_write(self):
        (self.store / 'ubuntu/vendor_boot.img').write_bytes(b'short')
        self.sums('ubuntu')
        self.assertNotEqual(self.switch('to-ubuntu').returncode, 0)
        self.assertEqual({p.name: p.read_bytes() for p in self.dev.iterdir() if p.is_file()}, self.original)

    def test_unknown_mixed_triplet_does_not_replace_backup(self):
        (self.dev / 'vendor_boot_a').write_bytes(b'other'.ljust(4096, b'\0'))
        self.assertNotEqual(self.switch('to-ubuntu').returncode, 0)
        self.assertNotEqual(self.switch('stash-android').returncode, 0)
        self.assertEqual({p.name: p.read_bytes() for p in (self.store / 'android').iterdir()}, self.backup)

    def test_failed_rollback_keeps_recovery_copy_and_stops(self):
        self.wrapper('dd', 'for arg in "$@"; do case "$arg" in of=*/init_boot_a) echo broken >&2; exit 1;; esac; done; exec /usr/bin/dd "$@"')
        result = self.switch('to-ubuntu')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('rollback-failed', result.stderr)
        self.assertTrue((self.store / '.switch-incomplete').exists())
        self.assertEqual((self.dev / 'boot_a').read_bytes(), self.original['boot_a'])
        self.assertEqual((self.dev / 'vendor_boot_a').read_bytes(), self.original['vendor_boot_a'])
        self.assertNotEqual(self.switch('stash-android').returncode, 0)
        self.assertEqual({p.name: p.read_bytes() for p in (self.store / 'android').iterdir()}, self.backup)
        self.assertTrue((self.store / '.switch-rollback/boot.img').exists())

    def kernel_update(self, hooks=None):
        import shlex
        source = self.store.parent / 'new-kernel'
        source.mkdir()
        for name in PARTS:
            data = ('erhai.boot=mainline new ' + name).encode().ljust(4096, b'\0')
            (source / (name + '.img')).write_bytes(data)
            (self.dev / (name + '_a')).write_bytes(b'erhai.boot=mainline old'.ljust(4096, b'\0'))
        (source / 'SHA256SUMS').write_text(''.join(
            hashlib.sha256((source / (n + '.img')).read_bytes()).hexdigest() + '  ' + n + '.img\n'
            for n in PARTS))
        self.wrapper('switch-under-test', 'exec sh ' + shlex.join([
            str(SWITCH), '--store', str(self.store), '--dev-dir', str(self.dev), '--slot', '_a']) + ' "$@"')
        env = {**self.env, 'ERHAI_SWITCH_STORE': str(self.store),
               'ERHAI_SWITCH': str(self.bin / 'switch-under-test'),
               'ERHAI_SWITCH_UBUNTU_HOOKS': str(hooks or self.store.parent / 'no-hooks')}
        result = subprocess.run(['sh', str(SWITCH.with_name('erhai-switch-install-ubuntu-images')), str(source)],
                                env=env, capture_output=True, text=True, timeout=10)
        return source, result

    def test_kernel_update_reuses_parent_lock(self):
        source, result = self.kernel_update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in PARTS:
            self.assertEqual((self.dev / (name + '_a')).read_bytes(), (source / (name + '.img')).read_bytes())

    def hook(self, body):
        hooks = self.store.parent / 'ubuntu-set.d'
        hooks.mkdir()
        hook = hooks / '50-entry'
        hook.write_text('#!/bin/sh\nset -e\n' + body + '\n')
        hook.chmod(0o755)
        return hooks

    def test_kernel_update_installs_a_hook_derived_boot(self):
        # A hook replaces boot.img with its SHA256SUMS line; the store and the slot get its image.
        hooks = self.hook('[ "$ERHAI_SWITCH_ACTIVATE" = 1 ] && [ -f "$1/kernel.json" -o -f "$1/meta.json" ]\n'
                          '{ printf "erhai.boot=mainline derived"; head -c 4069 /dev/zero; } > "$1/boot.img"\n'
                          'sum=$(sha256sum "$1/boot.img" | cut -d" " -f1)\n'
                          'sed -i "s/^[0-9a-f]*  boot.img$/$sum  boot.img/" "$1/SHA256SUMS"')
        source, result = self.kernel_update(hooks)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        derived = b'erhai.boot=mainline derived'.ljust(4096, b'\0')
        self.assertEqual((self.store / 'ubuntu/boot.img').read_bytes(), derived)
        self.assertEqual((self.dev / 'boot_a').read_bytes(), derived)
        self.assertEqual((self.dev / 'vendor_boot_a').read_bytes(), (source / 'vendor_boot.img').read_bytes())

    def test_failing_or_inconsistent_hook_changes_nothing(self):
        before = {p.name: p.read_bytes() for p in (self.store / 'ubuntu').iterdir()}
        for body in ('exit 1', 'printf changed > "$1/boot.img"'):
            with self.subTest(hook=body):
                hooks = self.hook(body)
                source, result = self.kernel_update(hooks)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual({p.name: p.read_bytes() for p in (self.store / 'ubuntu').iterdir()}, before)
                for name in PARTS:
                    self.assertEqual((self.dev / (name + '_a')).read_bytes(),
                                     b'erhai.boot=mainline old'.ljust(4096, b'\0'))
                self.assertFalse((self.store / 'ubuntu.prev').exists())
                for path in (hooks, source):
                    for item in path.iterdir():
                        item.unlink()
                    path.rmdir()

    def test_shared_lock_refuses_a_second_writer(self):
        with (self.store / '.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(self.switch('to-ubuntu').returncode, 0)
        self.assertEqual({p.name: p.read_bytes() for p in self.dev.iterdir() if p.is_file()}, self.original)


if __name__ == '__main__':
    unittest.main()
