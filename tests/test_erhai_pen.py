# SPDX-License-Identifier: GPL-2.0-only
import importlib.machinery
import importlib.util
import io
import logging
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

from gi.repository import GLib


REPO = Path(__file__).resolve().parents[1]
PKG = REPO / 'packaging/erhai-device-support'
SCRIPT = PKG / 'tree/usr/libexec/erhai-pen-connect'


def load_module():
    loader = importlib.machinery.SourceFileLoader('erhai_pen_connect', str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    injected = {}
    try:
        import pyudev  # noqa: F401
    except ModuleNotFoundError:
        stub = types.ModuleType('pyudev')
        stub.Context = Mock()
        stub.Monitor = Mock()
        injected['pyudev'] = stub
    with patch.dict(sys.modules, injected):
        loader.exec_module(mod)
    return mod


def pack_objects(objects):
    def wrap_val(key, val):
        if isinstance(val, bool):
            return GLib.Variant('b', val)
        if isinstance(val, (tuple, list)):
            return GLib.Variant('as', list(val))
        return GLib.Variant('o' if key == 'Adapter' else 's', val)

    packed = {
        path: {
            iface: {key: wrap_val(key, val) for key, val in props.items()}
            for iface, props in ifaces.items()
        }
        for path, ifaces in objects.items()
    }
    return GLib.Variant('(a{oa{sa{sv}}})', (packed,))


class PenConnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def make_pen(self, tmp):
        bus = Mock()
        driver = tmp / 'cps8601-pen-charger'
        driver.mkdir()
        (driver / 'bind').write_text('')
        dev = driver / '2-0041'
        dev.mkdir()
        state = tmp / 'state/address'

        context_inst = Mock()
        monitor_inst = Mock()
        monitor_inst.fileno.return_value = 99
        monitor_inst.poll.return_value = None
        with patch.object(self.mod.pyudev, 'Context', return_value=context_inst), \
             patch.object(self.mod.pyudev.Monitor, 'from_netlink', return_value=monitor_inst), \
             patch.object(self.mod.GLib, 'io_add_watch', return_value=1), \
             patch.object(self.mod.Gio, 'bus_watch_name_on_connection', return_value=2):
            pen = self.mod.Pen(bus, driver=driver, state_path=state)
        pen.owner = ':1.99'
        return pen, dev, state, bus

    def test_systemd_units_postinst_and_postrm(self):
        unit = (PKG / 'tree/usr/lib/systemd/system/erhai-pen.service').read_text()
        self.assertIn('StateDirectory=erhai-pen', unit)
        self.assertIn('StateDirectoryMode=0700', unit)
        self.assertIn('UMask=0077', unit)
        dropin = (PKG / 'tree/usr/lib/systemd/system/bluetooth.service.d/10-erhai-experimental.conf').read_text()
        self.assertIn('ExecStart=\nExecStart=/usr/libexec/bluetooth/bluetoothd --experimental', dropin)
        postinst = (PKG / 'postinst').read_text()
        self.assertIn('BT_ADDR_UNITS=', postinst)
        self.assertIn('systemctl start $BT_ADDR_UNITS', postinst)
        self.assertIn('systemctl restart $COVER_UNIT', postinst)
        self.assertIn("pgrep -af 'bluetoothd.*--experimental'", postinst)
        self.assertIn('systemctl restart $PEN_UNIT', postinst)
        postrm = (PKG / 'postrm').read_text()
        self.assertIn('/var/lib/erhai-pen/address', postrm)

    def test_read_coil_state_missing_present_and_address_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            driver = tmp / 'drv'
            driver.mkdir()
            (driver / 'uevent').write_text('')
            dev = driver / '2-0041'
            dev.mkdir()
            (dev / 'pen_address').write_text('a1b2c3d4e5f6\n')
            self.assertEqual(self.mod.read_coil_state(driver), (None, 'A1:B2:C3:D4:E5:F6'))

            (dev / 'present').write_text('not-an-int\n')
            with self.assertLogs('erhai-pen-connect', level='WARNING'):
                self.assertEqual(self.mod.read_coil_state(driver), (None, 'A1:B2:C3:D4:E5:F6'))

            (dev / 'present').write_text('1\n')
            (dev / 'pen_address').write_text('000000000000\n')
            self.assertEqual(self.mod.read_coil_state(driver), (1, ''))

            state = tmp / 'var/address'
            self.mod.save_address('not-a-mac', state)
            self.assertFalse(state.exists())
            self.mod.save_address('A1:B2:C3:D4:E5:F6', state)
            self.assertEqual(self.mod.load_saved_address(state), 'A1:B2:C3:D4:E5:F6')

    def test_connect_device_already_exists_requeues_and_no_hijack(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            old_mac = '11:22:33:44:55:66'
            new_mac = 'A1:B2:C3:D4:E5:F6'
            (dev / 'present').write_text('1\n')
            (dev / 'pen_address').write_text('A1B2C3D4E5F6\n')
            (dev / 'fsk').write_text('0\n')

            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                '/org/bluez/hci0/dev_11_22_33_44_55_66': {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': old_mac,
                        'Name': 'OnePlus Pencil',
                        'Paired': True,
                        'Trusted': True,
                        'Connected': False,
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(objects)

            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=10):
                pen.refresh()

            # Must target new_mac via ConnectDevice rather than hijacking old_mac.
            self.assertEqual((dev / 'fsk').read_text(), '1\n')
            self.assertEqual(state.read_text().strip(), new_mac)
            _, path, iface, method, args, _, _, _, _, cb = bus.call.call_args.args
            self.assertEqual((path, iface, method), ('/org/bluez/hci0', self.mod.ADAPTER, 'ConnectDevice'))
            self.assertEqual(args.unpack()[0], {'Address': new_mac, 'AddressType': 'public'})

            # First AlreadyExists re-queues refresh(); a second stops the busy loop.
            bus.call_finish.side_effect = GLib.Error.new_literal(
                GLib.quark_from_string('test'), 'AlreadyExists', 0)
            with patch.object(self.mod.GLib, 'idle_add', return_value=77) as idle_add:
                cb(bus, Mock())
            idle_add.assert_called_once_with(pen.refresh)
            self.assertTrue(pen.already_exists_retried)
            self.assertFalse(pen.exhausted)

            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=11):
                pen.action('/org/bluez/hci0', self.mod.ADAPTER, 'ConnectDevice')
            cb2 = bus.call.call_args.args[-1]
            with patch.object(self.mod.GLib, 'idle_add') as idle_add, \
                 patch.object(self.mod.GLib, 'source_remove'), \
                 self.assertLogs('erhai-pen-connect', level='WARNING'):
                cb2(bus, Mock())
            idle_add.assert_not_called()
            self.assertTrue(pen.exhausted)

    def test_unpaired_foreign_stylus_not_adopted(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            (dev / 'present').write_text('0\n')
            (dev / 'pen_address').write_text('000000000000\n')
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                '/org/bluez/hci0/dev_11_22_33_44_55_66': {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': '11:22:33:44:55:66',
                        'Name': 'OnePlus Pencil',
                        'Paired': False,
                        'Trusted': False,
                        'Connected': False,
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(objects)
            pen.refresh()
            self.assertFalse(state.exists())
            bus.call.assert_not_called()

    def test_callback_chained_gatt_generation_guard_and_state_resets(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            self.mod.save_address(mac, state)
            pen.address = mac
            (dev / 'present').write_text('1\n')
            (dev / 'pen_address').write_text('000000000000\n')
            (dev / 'fsk').write_text('0\n')

            dev_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6'
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Trusted': True,
                        'Paired': True,
                        'Connected': True,
                        'ServicesResolved': True,
                    },
                },
            }
            for i, u in enumerate(self.mod.NOTIFY_UUIDS):
                flags = ('write-without-response', 'notify') if u == self.mod.UUID_INTERFACE_COM else ('notify',)
                objects[f'{dev_path}/service0010/char{i:04d}'] = {
                    self.mod.GATT_CHAR: {'UUID': u, 'Flags': flags},
                }

            log_stream = io.StringIO()
            handler = logging.StreamHandler(log_stream)
            logger = logging.getLogger('erhai-pen-connect')
            old_level = logger.level
            logger.setLevel(logging.WARNING)
            logger.addHandler(handler)
            try:
                bus.call_sync.return_value = pack_objects(objects)
                pen.refresh()

                self.assertTrue(pen.exhausted)
                notify_calls = [c.args for c in bus.call.call_args_list if c.args[3] == 'StartNotify']
                self.assertEqual(len(notify_calls), len(self.mod.NOTIFY_UUIDS))
                # WriteValue must wait for StartNotify completions rather than using a timer.
                self.assertEqual(
                    [c.args for c in bus.call.call_args_list if c.args[3] == 'WriteValue'],
                    [],
                )

                # Complete all StartNotify calls -> first WriteValue fires automatically.
                bus.call.reset_mock()
                bus.call_finish.side_effect = None
                bus.call_finish.return_value = None
                for call_args in notify_calls:
                    call_args[-1](bus, Mock())

                written = []
                while True:
                    writes = [c.args for c in bus.call.call_args_list if c.args[3] == 'WriteValue']
                    if not writes:
                        break
                    bus.call.reset_mock()
                    for w in writes:
                        self.assertEqual(w[4].unpack()[1], {'type': 'command'})
                        written.append(bytes(w[4].unpack()[0]))
                        w[-1](bus, Mock())

                self.assertEqual(
                    written,
                    [p for _, p in self.mod.INIT_FRAMES] + [self.mod.FRAME_HALL_IN],
                )

                # Manual disconnect even while docked (present=1) does NOT trigger Connect or FSK.
                bus.call.reset_mock()
                params = GLib.Variant('(sa{sv}as)', (
                    self.mod.DEVICE, {'Connected': GLib.Variant('b', False)}, []))
                pen.bluez_event(bus, ':1.99', dev_path, self.mod.PROPS, 'PropertiesChanged', params)
                self.assertFalse(pen.gatt_initialized)
                objects[dev_path][self.mod.DEVICE]['Connected'] = False
                bus.call_sync.return_value = pack_objects(objects)
                pen.refresh()
                self.assertEqual((dev / 'fsk').read_text(), '0\n')
                bus.call.assert_not_called()

                # ServicesResolved=False resets GATT and invalidates stale StartNotify callbacks.
                bus.call.reset_mock()
                pen.connected = True
                pen.services_resolved = True
                pen.start_notify(self.mod.UUID_INTERFACE_COM, f'{dev_path}/service0010/char0000')
                stale_cb = bus.call.call_args.args[-1]
                params2 = GLib.Variant('(sa{sv}as)', (
                    self.mod.DEVICE, {'ServicesResolved': GLib.Variant('b', False)}, []))
                pen.bluez_event(bus, ':1.99', dev_path, self.mod.PROPS, 'PropertiesChanged', params2)
                self.assertFalse(pen.services_resolved)
                stale_cb(bus, Mock())
                self.assertEqual(pen.notifying, set())

                # InterfacesRemoved while docked clears exhausted and re-queues refresh().
                pen.refresh_id = 0
                pen.dev_path = dev_path
                pen.exhausted = True
                rem_params = GLib.Variant('(oas)', (dev_path, [self.mod.DEVICE]))
                with patch.object(self.mod.GLib, 'idle_add', return_value=88) as idle_add:
                    pen.bluez_event(bus, ':1.99', '/', self.mod.OBJMGR, 'InterfacesRemoved', rem_params)
                self.assertFalse(pen.exhausted)
                idle_add.assert_called_once_with(pen.refresh)

                # Trigger BlueZ error path containing dev path & MAC -> redacted from LOG.warning.
                bus.call.reset_mock()
                with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=30):
                    pen.action(dev_path, self.mod.DEVICE, 'Connect')
                cb = bus.call.call_args.args[-1]
                bus.call_finish.side_effect = GLib.Error.new_literal(
                    GLib.quark_from_string('test'),
                    f'Method failed on {dev_path} ({mac})', 0)
                with patch.object(self.mod.GLib, 'source_remove'):
                    cb(bus, Mock())
                logged = log_stream.getvalue()
                self.assertIn('<redacted>', logged)
                self.assertNotIn(mac, logged)
                self.assertNotIn('A1_B2_C3_D4_E5_F6', logged)
            finally:
                logger.removeHandler(handler)
                logger.setLevel(old_level)

    def test_missing_present_sysfs_treats_coil_mac_as_docked(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            (dev / 'pen_address').write_text('A1B2C3D4E5F6\n')
            dev_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6'
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Trusted': True,
                        'Paired': True,
                        'Connected': True,
                        'ServicesResolved': True,
                    },
                },
                f'{dev_path}/service0010/char0000': {
                    self.mod.GATT_CHAR: {
                        'UUID': self.mod.UUID_INTERFACE_COM,
                        'Flags': ('write-without-response',),
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(objects)
            pen.refresh()
            self.assertEqual(pen.tx_queue[-1], ('hall_in', self.mod.FRAME_HALL_IN))

    def test_docked_full_paired_device_wakes_fsk_and_connects(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            self.mod.save_address(mac, state)
            pen.address = mac
            (dev / 'present').write_text('1\n')
            (dev / 'pen_address').write_text('000000000000\n')
            (dev / 'fsk').write_text('0\n')

            dev_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6'
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Trusted': True,
                        'Paired': True,
                        'Connected': False,
                        'ServicesResolved': False,
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(objects)
            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=12):
                pen.refresh()

            self.assertEqual((dev / 'fsk').read_text(), '1\n')
            _, path, iface, method, *_ = bus.call.call_args.args
            self.assertEqual((path, iface, method), (dev_path, self.mod.DEVICE, 'Connect'))

    def test_saved_address_absent_does_not_adopt_other_paired_pencil(self):
        with tempfile.TemporaryDirectory() as d:
            pen, _, state, _ = self.make_pen(Path(d))
            saved_mac = 'A1:B2:C3:D4:E5:F6'
            other_mac = '11:22:33:44:55:66'
            self.mod.save_address(saved_mac, state)
            pen.address = saved_mac
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                '/org/bluez/hci0/dev_11_22_33_44_55_66': {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': other_mac,
                        'Name': 'OnePlus Pencil',
                        'Paired': True,
                        'Trusted': True,
                        'Connected': True,
                    },
                },
            }
            self.assertEqual(pen.find_target_device(objects, '/org/bluez/hci0'), ('', None))
            self.assertEqual(pen.address, saved_mac)

    def test_pair_before_trust_and_unpaired_skips_ensure_gatt_and_path_switch_resets(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, _, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            (dev / 'present').write_text('1\n')
            (dev / 'pen_address').write_text('A1B2C3D4E5F6\n')
            dev_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6'
            pen.dev_path = '/org/bluez/hci0/dev_11_22_33_44_55_66'
            pen.gatt_initialized = True
            pen.chars = {'dummy': ('/dummy', ())}

            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Paired': False,
                        'Trusted': False,
                        'Connected': True,
                        'ServicesResolved': True,
                    },
                },
                f'{dev_path}/service0010/char0000': {
                    self.mod.GATT_CHAR: {
                        'UUID': self.mod.UUID_INTERFACE_COM,
                        'Flags': ('write-without-response',),
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(objects)
            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=14):
                pen.refresh()

            # Switching target path resets old GATT state, unpaired skips ensure_gatt, and Pair runs before Trusted.
            self.assertEqual(pen.dev_path, dev_path)
            self.assertFalse(pen.gatt_initialized)
            self.assertEqual(pen.chars, {})
            _, path, iface, method, *_ = bus.call.call_args.args
            self.assertEqual((path, iface, method), (dev_path, self.mod.DEVICE, 'Pair'))

            # Once Paired=True and Connected=True, Trusted is set next.
            bus.call.reset_mock()
            pen.pending = None
            objects[dev_path][self.mod.DEVICE]['Paired'] = True
            bus.call_sync.return_value = pack_objects(objects)
            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=15):
                pen.refresh()
            props_calls = [c.args for c in bus.call.call_args_list if c.args[3] == 'Set']
            self.assertEqual(len(props_calls), 1)
            self.assertEqual(props_calls[0][4].unpack()[1:], ('Trusted', True))

    def test_adapter_power_on_and_cold_manual_pair_events_requeue(self):
        with tempfile.TemporaryDirectory() as d:
            pen, _, _, bus = self.make_pen(Path(d))

            # Cold daemon with no saved address queues on manual InterfacesAdded and Device1.Paired.
            added = GLib.Variant('(oa{sa{sv}})', (
                '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6',
                {self.mod.DEVICE: {'Address': GLib.Variant('s', 'A1:B2:C3:D4:E5:F6')}},
            ))
            with patch.object(self.mod.GLib, 'idle_add', return_value=91) as idle_add:
                pen.bluez_event(bus, ':1.99', '/', self.mod.OBJMGR, 'InterfacesAdded', added)
            idle_add.assert_called_once_with(pen.refresh)

            pen.refresh_id = 0
            paired_evt = GLib.Variant('(sa{sv}as)', (
                self.mod.DEVICE, {'Paired': GLib.Variant('b', True)}, []))
            with patch.object(self.mod.GLib, 'idle_add', return_value=92) as idle_add:
                pen.bluez_event(bus, ':1.99', '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6',
                                self.mod.PROPS, 'PropertiesChanged', paired_evt)
            idle_add.assert_called_once_with(pen.refresh)

            # Docked pen recovers from exhausted when Adapter1.Powered flips True.
            pen.refresh_id = 0
            pen.exhausted = True
            pen.already_exists_retried = True
            pen.present = 1
            pwr_evt = GLib.Variant('(sa{sv}as)', (
                self.mod.ADAPTER, {'Powered': GLib.Variant('b', True)}, []))
            with patch.object(self.mod.GLib, 'idle_add', return_value=93) as idle_add:
                pen.bluez_event(bus, ':1.99', '/org/bluez/hci0',
                                self.mod.PROPS, 'PropertiesChanged', pwr_evt)
            self.assertFalse(pen.exhausted)
            self.assertFalse(pen.already_exists_retried)
            idle_add.assert_called_once_with(pen.refresh)


if __name__ == '__main__':
    unittest.main()
