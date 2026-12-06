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
        dev = driver / '2-0041'
        dev.mkdir()
        touch_driver = tmp / 'nt36536'
        touch_driver.mkdir()
        touch_dev = touch_driver / 'spi0.0'
        touch_dev.mkdir()
        (touch_dev / 'pen_type').write_text('1\n')
        state = tmp / 'state/address'
        pen_type_state = tmp / 'state/pen_type'

        context_inst = Mock()
        monitor_inst = Mock()
        monitor_inst.fileno.return_value = 99
        monitor_inst.poll.return_value = None
        with patch.object(self.mod.pyudev, 'Context', return_value=context_inst), \
             patch.object(self.mod.pyudev.Monitor, 'from_netlink', return_value=monitor_inst), \
             patch.object(self.mod.GLib, 'io_add_watch', return_value=1), \
             patch.object(self.mod.Gio, 'bus_watch_name_on_connection', return_value=2):
            pen = self.mod.Pen(
                bus, driver=driver, state_path=state,
                touch_driver=touch_driver, pen_type_path=pen_type_state,
            )
        pen.owner = ':1.99'
        return pen, dev, state, bus

    def test_systemd_units_postinst_and_postrm(self):
        unit = (PKG / 'tree/usr/lib/systemd/system/erhai-pen.service').read_text()
        self.assertTrue(unit.startswith('# SPDX-License-Identifier: GPL-2.0-only\n'))
        self.assertIn('StateDirectory=erhai-pen', unit)
        self.assertIn('StateDirectoryMode=0700', unit)
        self.assertIn('UMask=0077', unit)
        self.assertIn('PartOf=bluetooth.service', unit)
        self.assertIn('WantedBy=bluetooth.service', unit)
        self.assertNotIn('Wants=bluetooth.service', unit)
        dropin = (PKG / 'tree/usr/lib/systemd/system/bluetooth.service.d/10-erhai-experimental.conf').read_text()
        self.assertIn('ExecStart=\nExecStart=/usr/libexec/bluetooth/bluetoothd --experimental', dropin)
        postinst = (PKG / 'postinst').read_text()
        self.assertIn('BT_ADDR_UNITS=', postinst)
        self.assertIn('systemctl start $BT_ADDR_UNITS', postinst)
        self.assertIn('systemctl restart $COVER_UNIT', postinst)
        self.assertIn('systemctl is-active --quiet bluetooth.service', postinst)
        self.assertIn('systemctl restart $PEN_UNIT', postinst)
        self.assertIn('/etc/systemd/system/multi-user.target.wants/erhai-pen.service', postinst)
        self.assertIn('[ -L /etc/systemd/system/multi-user.target.wants/erhai-pen.service ]', postinst)
        self.assertIn('deb-systemd-helper purge erhai-pen.service', postinst)
        self.assertLess(
            postinst.index('deb-systemd-helper purge erhai-pen.service'),
            postinst.index('deb-systemd-helper enable "$unit"'),
        )
        self.assertIn('restart bluetooth.service', postinst)
        self.assertIn('/proc/$bt_pid/cmdline', postinst)
        self.assertNotIn('pgrep', postinst)
        postrm = (PKG / 'postrm').read_text()
        self.assertIn('/var/lib/erhai-pen/address', postrm)
        self.assertIn('/var/lib/erhai-pen/pen_type', postrm)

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

            pen.address = old_mac
            self.mod.save_address(old_mac, state)
            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=10):
                pen.refresh()

            # Must target new_mac via ConnectDevice rather than hijacking old_mac, without touching fsk
            # or overwriting saved paired address before Paired=True.
            self.assertEqual((dev / 'fsk').read_text(), '0\n')
            self.assertEqual(pen.address, old_mac)
            self.assertEqual(state.read_text().strip(), old_mac)
            self.assertEqual(pen.coil_address, new_mac)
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
                f'{dev_path}/service0010/char0000': {
                    self.mod.GATT_CHAR: {
                        'UUID': self.mod.UUID_INTERFACE_COM,
                        'Flags': ('write-without-response', 'notify'),
                    },
                },
                f'{dev_path}/service0010/char0001': {
                    self.mod.GATT_CHAR: {
                        'UUID': '180937bc-2a69-11ec-8d3d-0242ac130003',
                        'Flags': ('notify',),
                    },
                },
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

                self.assertFalse(pen.exhausted)
                notify_calls = [c.args for c in bus.call.call_args_list if c.args[3] == 'StartNotify']
                self.assertEqual(len(notify_calls), 1)
                self.assertEqual(notify_calls[0][1], f'{dev_path}/service0010/char0000')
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
                    [self.mod.FRAME_QUERY_FW, self.mod.FRAME_HALL_IN],
                )

                # Unexpected disconnect while docked (present=1) reconnects cleanly without touching fsk.
                bus.call.reset_mock()
                params = GLib.Variant('(sa{sv}as)', (
                    self.mod.DEVICE, {'Connected': GLib.Variant('b', False)}, []))
                pen.bluez_event(bus, ':1.99', dev_path, self.mod.PROPS, 'PropertiesChanged', params)
                self.assertFalse(pen.gatt_initialized)
                objects[dev_path][self.mod.DEVICE]['Connected'] = False
                bus.call_sync.return_value = pack_objects(objects)
                with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=29):
                    pen.refresh()
                self.assertEqual((dev / 'fsk').read_text(), '0\n')
                _, c_path, c_iface, c_method, *_ = bus.call.call_args.args
                self.assertEqual((c_path, c_iface, c_method), (dev_path, self.mod.DEVICE, 'Connect'))
                pen.pending = None
                pen.deadline = 0

                # ServicesResolved=False resets GATT and invalidates stale StartNotify callbacks.
                bus.call.reset_mock()
                pen.connected = True
                pen.services_resolved = True
                pen.start_notify(f'{dev_path}/service0010/char0000')
                self.assertEqual(pen.notify_inflight, 1)
                stale_cb = bus.call.call_args.args[-1]
                params2 = GLib.Variant('(sa{sv}as)', (
                    self.mod.DEVICE, {'ServicesResolved': GLib.Variant('b', False)}, []))
                pen.bluez_event(bus, ':1.99', dev_path, self.mod.PROPS, 'PropertiesChanged', params2)
                self.assertFalse(pen.services_resolved)
                self.assertEqual(pen.notify_inflight, 0)
                stale_cb(bus, Mock())
                self.assertEqual(pen.notify_inflight, 0)

                # Non-Device1 InterfacesRemoved (e.g. Battery1) keeps address, pen_type, and dev_path intact.
                pen.refresh_id = 0
                pen.dev_path = dev_path
                pen.exhausted = True
                pen.pen_type = 5
                pen.pen_type_path.write_text('5\n')
                (pen.touch_driver / 'spi0.0/pen_type').write_text('5\n')
                bat_rem = GLib.Variant('(oas)', (dev_path, ['org.bluez.Battery1']))
                pen.bluez_event(bus, ':1.99', '/', self.mod.OBJMGR, 'InterfacesRemoved', bat_rem)
                self.assertEqual(pen.dev_path, dev_path)
                self.assertEqual(pen.address, mac)
                self.assertTrue(state.exists())

                # Device1 InterfacesRemoved clears address, state, and resets nt36536 pen_type back to 1,
                # keeping exhausted while docked coil_address stays present, then clearing exhausted
                # once coil_address is absent.
                pen.coil_address = mac
                rem_params = GLib.Variant('(oas)', (dev_path, [self.mod.DEVICE]))
                with patch.object(self.mod.GLib, 'idle_add', return_value=88) as idle_add:
                    pen.bluez_event(bus, ':1.99', '/', self.mod.OBJMGR, 'InterfacesRemoved', rem_params)
                self.assertTrue(pen.exhausted)
                self.assertEqual(pen.address, '')
                self.assertIsNone(pen.pen_type)
                self.assertFalse(state.exists())
                self.assertFalse(pen.pen_type_path.exists())
                self.assertEqual((pen.touch_driver / 'spi0.0/pen_type').read_text(), '1\n')
                idle_add.assert_called_once_with(pen.refresh)

                pen.coil_address = None
                pen.exhausted = True
                pen.refresh_id = 0
                pen.dev_path = dev_path
                with patch.object(self.mod.GLib, 'idle_add', return_value=89):
                    pen.bluez_event(bus, ':1.99', '/', self.mod.OBJMGR, 'InterfacesRemoved', rem_params)
                self.assertFalse(pen.exhausted)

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

    def test_missing_present_sysfs_skips_wake_fsk_and_treats_coil_mac_as_docked(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            (dev / 'pen_address').write_text('A1B2C3D4E5F6\n')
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
            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=13):
                pen.refresh()
            # Pre-#16 kernels without present sysfs must NOT write fsk (avoids MCU shutdown).
            self.assertEqual((dev / 'fsk').read_text(), '0\n')

            pen.pending = None
            objects[dev_path][self.mod.DEVICE]['Connected'] = True
            objects[dev_path][self.mod.DEVICE]['ServicesResolved'] = True
            objects[f'{dev_path}/service0010/char0000'] = {
                self.mod.GATT_CHAR: {
                    'UUID': self.mod.UUID_INTERFACE_COM,
                    'Flags': ('write-without-response',),
                },
            }
            bus.call_sync.return_value = pack_objects(objects)
            with patch.object(self.mod.GLib, 'source_remove'):
                pen.refresh()
            self.assertEqual(pen.tx_queue[-1], ('hall_in', self.mod.FRAME_HALL_IN))

    def test_docked_full_paired_device_connects_without_fsk(self):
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

            self.assertEqual((dev / 'fsk').read_text(), '0\n')
            _, path, iface, method, *_ = bus.call.call_args.args
            self.assertEqual((path, iface, method), (dev_path, self.mod.DEVICE, 'Connect'))

    def test_saved_address_absent_does_not_adopt_other_paired_pencil(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            saved_mac = 'A1:B2:C3:D4:E5:F6'
            other_mac = '11:22:33:44:55:66'
            self.mod.save_address(saved_mac, state)
            pen.address = saved_mac
            pen.pen_type = 5
            pen.pen_type_applied = True
            pen.pen_type_path.write_text('5\n')
            (pen.touch_driver / 'spi0.0/pen_type').write_text('5\n')
            other_path = '/org/bluez/hci0/dev_11_22_33_44_55_66'
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                other_path: {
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
            # While docked (with saved MAC or even empty saved MAC), never adopt another paired pencil.
            pen.present = 1
            self.assertEqual(pen.find_target_device(objects, '/org/bluez/hci0'), ('', None))
            self.assertEqual(pen.address, saved_mac)
            pen.address = ''
            self.assertEqual(pen.find_target_device(objects, '/org/bluez/hci0'), ('', None))

            # When undocked and the old pen was unpaired, manual pairing of another stylus adopts it
            # via refresh() and clears stale pen_type state across both memory and disk.
            pen.address = saved_mac
            (dev / 'present').write_text('0\n')
            (dev / 'pen_address').write_text('000000000000\n')
            bus.call_sync.return_value = pack_objects(objects)
            pen.refresh()
            self.assertEqual(pen.dev_path, other_path)
            self.assertEqual(pen.address, other_mac)
            self.assertEqual(state.read_text().strip(), other_mac)
            self.assertIsNone(pen.pen_type)
            self.assertFalse(pen.pen_type_path.exists())
            self.assertEqual((pen.touch_driver / 'spi0.0/pen_type').read_text(), '1\n')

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

    def test_fw_version_mapping_and_sysfs_sync_across_stylus_models(self):
        cases = [
            ('2c0601054d4504000b', '4D45.04.00.0B', 5),
            ('2c0601054d45030012', '4D45.03.00.12', 3),
            ('2c0601055357010013', '5357.01.00.13', 4),
            ('2c0601094f50494c5146010256', '4F50.494C.514601.02.56', 1),
            ('2c0601054d45050021', '4D45.05.00.21', 6),
            ('2c0601054d4501011f', '4D45.01.01.1F', 2),
            ('2c060105485701000d', '4857.01.00.0D', 1),
        ]
        for raw_hex, expected_fw, expected_type in cases:
            fw = self.mod.parse_fw_version_notify(bytes.fromhex(raw_hex))
            self.assertEqual(fw, expected_fw)
            self.assertEqual(self.mod.pen_type_for_fw_version(fw), expected_type)

        self.assertEqual(self.mod.FRAME_QUERY_FW, bytes.fromhex('2c060105'))
        self.assertFalse(self.mod.is_valid_pen_type(True))
        self.assertFalse(self.mod.is_valid_pen_type(0))
        self.assertTrue(self.mod.is_valid_pen_type(5))
        self.assertEqual(self.mod.parse_fw_version_notify(b'\x2c\x01\x01\x01\x00'), '')
        self.assertEqual(self.mod.parse_fw_version_notify(b'\x2c\x06\x01\x09\x00\x01'), '')
        self.assertIsNone(self.mod.pen_type_for_fw_version(''))
        # Must match prefixes only; unknown non-empty firmware strings fall back to default Type 1.
        self.assertEqual(self.mod.pen_type_for_fw_version('XXXX.4D45.04'), 1)

        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            pen, _, _, bus = self.make_pen(tmp)
            char_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6/service0010/char0000'
            pen.chars[self.mod.UUID_INTERFACE_COM] = (char_path, ('write-without-response', 'notify'))
            touch_sysfs = pen.touch_driver / 'spi0.0/pen_type'

            # Type 5 firmware response updates nt36536 pen_type and persists without queue().
            evt5 = GLib.Variant('(sa{sv}as)', (
                self.mod.GATT_CHAR,
                {'Value': GLib.Variant('ay', bytes.fromhex('2c0601054d4504000b'))},
                [],
            ))
            with patch.object(self.mod.GLib, 'idle_add') as idle_add:
                pen.bluez_event(bus, ':1.99', char_path, self.mod.PROPS, 'PropertiesChanged', evt5)
            idle_add.assert_not_called()
            self.assertEqual(touch_sysfs.read_text(), '5\n')
            self.assertEqual(pen.pen_type_path.read_text(), '5\n')

            # Switching to a OnePlus Pencil Pro / OnePlus Stylo 2 / OPPO Pencil 2 Pro (Type 3)
            # updates pen_type cleanly.
            evt3 = GLib.Variant('(sa{sv}as)', (
                self.mod.GATT_CHAR,
                {'Value': GLib.Variant('ay', bytes.fromhex('2c0601054d45030012'))},
                [],
            ))
            pen.bluez_event(bus, ':1.99', char_path, self.mod.PROPS, 'PropertiesChanged', evt3)
            self.assertEqual(touch_sysfs.read_text(), '3\n')
            self.assertEqual(pen.pen_type_path.read_text(), '3\n')

            # Restarting daemon restores saved pen_type onto nt36536 sysfs.
            touch_sysfs.write_text('1\n')
            with patch.object(self.mod.pyudev, 'Context', return_value=Mock()), \
                 patch.object(self.mod.pyudev.Monitor, 'from_netlink', return_value=Mock(fileno=lambda: 99)), \
                 patch.object(self.mod.GLib, 'io_add_watch', return_value=1), \
                 patch.object(self.mod.Gio, 'bus_watch_name_on_connection', return_value=2):
                pen2 = self.mod.Pen(
                    bus, driver=pen.driver, state_path=pen.state_path,
                    touch_driver=pen.touch_driver, pen_type_path=pen.pen_type_path,
                )
            self.assertTrue(pen2.pen_type_applied)
            self.assertEqual(touch_sysfs.read_text(), '3\n')

            # Older kernel lacking pen_type sysfs skips cleanly; later nt36536 spi bind uevent restores it
            # without forcing a BlueZ refresh().
            touch_sysfs.unlink()
            self.assertFalse(self.mod.apply_touch_pen_type(5, pen.touch_driver))
            pen2.monitor.poll.side_effect = [
                types.SimpleNamespace(subsystem='spi', action='bind', driver='nt36536'),
                None,
            ]
            touch_sysfs.write_text('1\n')
            with patch.object(self.mod.GLib, 'idle_add') as idle_add:
                pen2.coil_event(99, self.mod.GLib.IOCondition.IN)
            idle_add.assert_not_called()
            self.assertTrue(pen2.pen_type_applied)
            self.assertEqual(touch_sysfs.read_text(), '3\n')

            # Unrelated spi device bind does not touch nt36536 pen_type or call idle_add.
            touch_sysfs.write_text('1\n')
            pen2.monitor.poll.side_effect = [
                types.SimpleNamespace(subsystem='spi', action='bind', driver='other', sys_path='/sys/devices/spi1.0'),
                None,
            ]
            with patch.object(self.mod.GLib, 'idle_add') as idle_add:
                pen2.coil_event(99, self.mod.GLib.IOCondition.IN)
            idle_add.assert_not_called()
            self.assertEqual(touch_sysfs.read_text(), '1\n')

            # nt36536 unbind + rebind after pen_type_applied was already True still re-applies 3.
            pen2.monitor.poll.side_effect = [
                types.SimpleNamespace(subsystem='spi', action='bind', driver='nt36536'),
                None,
            ]
            with patch.object(self.mod.GLib, 'idle_add') as idle_add:
                pen2.coil_event(99, self.mod.GLib.IOCondition.IN)
            idle_add.assert_not_called()
            self.assertEqual(touch_sysfs.read_text(), '3\n')

            # cps8601 i2c uevent queues a BlueZ refresh(); unrelated i2c device does not.
            pen2.monitor.poll.side_effect = [
                types.SimpleNamespace(subsystem='i2c', action='change', driver='other', sys_path='/sys/devices/1-0020'),
                None,
            ]
            with patch.object(self.mod.GLib, 'idle_add') as idle_add:
                pen2.coil_event(99, self.mod.GLib.IOCondition.IN)
            idle_add.assert_not_called()

            pen2.monitor.poll.side_effect = [
                types.SimpleNamespace(subsystem='i2c', action='change', driver='cps8601-pen-charger'),
                None,
            ]
            with patch.object(self.mod.GLib, 'idle_add', return_value=71) as idle_add:
                pen2.coil_event(99, self.mod.GLib.IOCondition.IN)
            idle_add.assert_called_once_with(pen2.refresh)

    def test_start_notify_and_write_value_failures_retry_bounded(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, _, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            dev_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6'
            char_path = f'{dev_path}/service0010/char0000'
            pen.address = mac
            pen.dev_path = dev_path
            pen.connected = True
            pen.services_resolved = True
            (dev / 'present').write_text('0\n')
            (dev / 'pen_address').write_text('000000000000\n')
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Paired': True,
                        'Trusted': True,
                        'Connected': True,
                        'ServicesResolved': True,
                    },
                },
                char_path: {
                    self.mod.GATT_CHAR: {
                        'UUID': self.mod.UUID_INTERFACE_COM,
                        'Flags': ('write-without-response', 'notify'),
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(objects)

            # 1st StartNotify failure schedules 300ms gatt_retry_id (gatt_retries=1 <= MAX_GATT_RETRIES).
            pen.ensure_gatt(objects)
            cb = bus.call.call_args.args[-1]
            bus.call.reset_mock()
            bus.call_finish.side_effect = GLib.Error.new_literal(
                GLib.quark_from_string('test'), 'Failed', 0)
            with patch.object(self.mod.GLib, 'timeout_add', return_value=61) as to_add, \
                 self.assertLogs('erhai-pen-connect', level='WARNING'):
                cb(bus, Mock())
            self.assertFalse(pen.gatt_initialized)
            self.assertEqual(pen.gatt_retries, 1)
            self.assertEqual(pen.gatt_retry_id, 61)
            self.assertEqual(pen.retry_id, 0)
            self.assertIsNone(pen.last_hall_sent)
            self.assertEqual(pen.tx_queue, [])
            to_add.assert_called_once_with(300, pen._retry_gatt_refresh)
            bus.call.assert_not_called()

            # Incidental refresh() during the 300ms GATT backoff must neither cancel nor bypass gatt_retry_id.
            with patch.object(self.mod.GLib, 'source_remove') as src_rm:
                pen.refresh()
            src_rm.assert_not_called()
            self.assertEqual(pen.gatt_retry_id, 61)
            bus.call.assert_not_called()

            # 2nd failure via WriteValue schedules 300ms retry (gatt_retries=2).
            pen.gatt_retry_id = 0
            bus.call.reset_mock()
            bus.call_finish.side_effect = None
            bus.call_finish.return_value = None
            pen.ensure_gatt(objects)
            notify_cb = bus.call.call_args.args[-1]
            bus.call.reset_mock()
            notify_cb(bus, Mock())
            write_cb = bus.call.call_args.args[-1]
            bus.call.reset_mock()
            bus.call_finish.side_effect = GLib.Error.new_literal(
                GLib.quark_from_string('test'), 'Write failed', 0)
            with patch.object(self.mod.GLib, 'timeout_add', return_value=62) as to_add, \
                 self.assertLogs('erhai-pen-connect', level='WARNING'):
                write_cb(bus, Mock())
            self.assertEqual(pen.gatt_retries, 2)
            self.assertEqual(pen.gatt_retry_id, 62)
            self.assertFalse(pen.tx_inflight)
            self.assertEqual(pen.tx_queue, [])
            to_add.assert_called_once_with(300, pen._retry_gatt_refresh)

            # 3rd failure exceeds MAX_GATT_RETRIES -> stops re-queuing and subsequent ensure_gatt() no-ops.
            pen.gatt_retry_id = 0
            bus.call.reset_mock()
            bus.call_finish.side_effect = None
            bus.call_finish.return_value = None
            pen.ensure_gatt(objects)
            notify_cb2 = bus.call.call_args.args[-1]
            bus.call.reset_mock()
            bus.call_finish.side_effect = GLib.Error.new_literal(
                GLib.quark_from_string('test'), 'Failed 3', 0)
            with patch.object(self.mod.GLib, 'timeout_add') as to_add, \
                 self.assertLogs('erhai-pen-connect', level='WARNING'):
                notify_cb2(bus, Mock())
            self.assertEqual(pen.gatt_retries, 3)
            to_add.assert_not_called()
            bus.call.reset_mock()
            pen.ensure_gatt(objects)
            bus.call.assert_not_called()

            # Write-only characteristic (without 'notify' flag) writes directly without calling StartNotify.
            pen.gatt_retry_id = 63
            with patch.object(self.mod.GLib, 'source_remove') as src_rm:
                pen.reset_gatt()
            src_rm.assert_called_once_with(63)
            self.assertEqual(pen.gatt_retry_id, 0)
            bus.call.reset_mock()
            objects[char_path][self.mod.GATT_CHAR]['Flags'] = ('write-without-response',)
            pen.ensure_gatt(objects)
            methods = [c.args[3] for c in bus.call.call_args_list]
            self.assertNotIn('StartNotify', methods)
            self.assertEqual(methods, ['WriteValue'])

    def test_oneplus_stylo_and_realme_paired_adoption(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('OnePlus Stylo 2', 'realme Pencil'):
                sub = Path(d) / name.replace(' ', '_')
                sub.mkdir()
                pen, dev, state, bus = self.make_pen(sub)
                mac = '22:33:44:55:66:77'
                dev_path = '/org/bluez/hci0/dev_22_33_44_55_66_77'
                (dev / 'present').write_text('0\n')
                (dev / 'pen_address').write_text('000000000000\n')
                objects = {
                    '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                    dev_path: {
                        self.mod.DEVICE: {
                            'Adapter': '/org/bluez/hci0',
                            'Address': mac,
                            'Name': name,
                            'Paired': True,
                            'Trusted': True,
                            'Connected': True,
                        },
                    },
                }
                bus.call_sync.return_value = pack_objects(objects)
                pen.refresh()
                self.assertEqual(pen.dev_path, dev_path)
                self.assertEqual(pen.address, mac)
                self.assertEqual(state.read_text().strip(), mac)

    def test_coil_clear_cancels_pairing_adapter_off_resets_and_inprogress_handled(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            dev_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6'
            pen.coil_address = mac
            pen.address = mac
            pen.pairing = dev_path
            pen.pending = Mock()
            pen.deadline = 42
            (dev / 'present').write_text('0\n')
            (dev / 'pen_address').write_text('000000000000\n')
            bus.call_sync.return_value = pack_objects({})

            # Clearing coil_mac on pen removal (when disconnected) cancels in-flight Pair directly.
            pen.dev_path = dev_path
            pen.connected = False
            pen.services_resolved = False
            pen.gatt_initialized = False
            bus.call_sync.return_value = pack_objects({'/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}}})
            with patch.object(self.mod.GLib, 'source_remove') as src_rm:
                pen.refresh()
            self.assertEqual(pen.coil_address, '')
            self.assertEqual(pen.pairing, '')
            self.assertIsNone(pen.pending)
            src_rm.assert_called_with(42)
            cancel_calls = [c.args for c in bus.call.call_args_list if c.args[3] == 'CancelPairing']
            self.assertEqual(len(cancel_calls), 1)

            # Undocking while ConnectDevice-initiated Pair is active (Connected=True, Paired=False)
            # must also cancel pairing instead of wiping dev_path and orphaning self.pairing.
            bus.call.reset_mock()
            pen.present = 1
            pen.coil_address = mac
            pen.address = ''
            pen.dev_path = dev_path
            pen.connected = True
            pen.pairing = dev_path
            pen.pending = Mock()
            pen.deadline = 43
            (dev / 'present').write_text('0\n')
            (dev / 'pen_address').write_text('000000000000\n')
            bus.call_sync.return_value = pack_objects({
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Paired': False,
                        'Connected': True,
                    },
                },
            })
            with patch.object(self.mod.GLib, 'source_remove') as src_rm:
                pen.refresh()
            src_rm.assert_called_with(43)
            self.assertEqual(pen.pairing, '')
            self.assertIsNone(pen.pending)
            self.assertEqual(pen.deadline, 0)
            self.assertEqual(
                len([c.args for c in bus.call.call_args_list if c.args[3] == 'CancelPairing']),
                1,
            )

            # InProgress on Pair and Connect keeps 35s deadline intact and schedules a 2s retry timer.
            pen.deadline = 0
            for method in ('Pair', 'Connect'):
                bus.call.reset_mock()
                pen.exhausted = False
                pen.retry_id = 0
                with patch.object(self.mod.GLib, 'timeout_add_seconds', side_effect=[50, 51]) as to_add:
                    pen.action(dev_path, self.mod.DEVICE, method)
                    cb = bus.call.call_args.args[-1]
                    bus.call_finish.side_effect = GLib.Error.new_literal(
                        GLib.quark_from_string('test'), 'Operation already in progress (InProgress)', 0)
                    with patch.object(self.mod.GLib, 'source_remove') as src_rm:
                        cb(bus, Mock())
                src_rm.assert_not_called()
                self.assertEqual(pen.deadline, 50)
                self.assertEqual(pen.retry_id, 51)
                self.assertFalse(pen.exhausted)
                self.assertIsNone(pen.pending)
                # Active retry_id holds off new Pair/Connect calls until _retry_refresh fires.
                bus.call.reset_mock()
                pen.refresh()
                bus.call.assert_not_called()
                pen.deadline = 0
                pen.retry_id = 0
                to_add.assert_any_call(2, pen._retry_refresh)

            # UnknownMethod on ConnectDevice logs upgrade message and marks exhausted.
            bus.call.reset_mock()
            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=52):
                pen.action('/org/bluez/hci0', self.mod.ADAPTER, 'ConnectDevice')
            cb_um = bus.call.call_args.args[-1]
            bus.call_finish.side_effect = GLib.Error.new_literal(
                GLib.quark_from_string('test'), 'GDBus.Error:org.freedesktop.DBus.Error.UnknownMethod', 0)
            with patch.object(self.mod.GLib, 'source_remove'), \
                 self.assertLogs('erhai-pen-connect', level='WARNING') as um_logs:
                cb_um(bus, Mock())
            self.assertTrue(pen.exhausted)
            self.assertIn('--experimental', um_logs.output[0])

            # Monitor filters both i2c (cps8601) and spi (nt36536).
            self.assertEqual(
                [c.args for c in pen.monitor.filter_by.call_args_list],
                [('i2c',), ('spi',)],
            )

            # Same-MAC coil_mac arriving after present=1 does NOT cancel in-flight Connect.
            pen.coil_address = ''
            pen.address = mac
            pending_tok = Mock()
            pen.pending = pending_tok
            pen.deadline = 60
            (dev / 'present').write_text('1\n')
            (dev / 'pen_address').write_text('A1B2C3D4E5F6\n')
            bus.call_sync.return_value = pack_objects({
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Paired': True,
                        'Trusted': True,
                        'Connected': False,
                    },
                },
            })
            with patch.object(self.mod.GLib, 'source_remove') as src_rm:
                pen.refresh()
            self.assertIs(pen.pending, pending_tok)
            src_rm.assert_not_called()
            pending_tok.cancel.assert_not_called()

            # Full undocked unpair -> pair replacement flow clears stale address without manually resetting exhausted.
            pen.pending = None
            pen.deadline = 0
            (dev / 'present').write_text('0\n')
            (dev / 'pen_address').write_text('000000000000\n')
            pen.present = 0
            pen.coil_address = ''
            pen.address = mac
            self.mod.save_address(mac, state)
            pen.dev_path = dev_path
            pen.exhausted = True
            rem_params = GLib.Variant('(oas)', (dev_path, [self.mod.DEVICE]))
            with patch.object(self.mod.GLib, 'idle_add', return_value=94) as idle_add:
                pen.bluez_event(bus, ':1.99', '/', self.mod.OBJMGR, 'InterfacesRemoved', rem_params)
            self.assertFalse(pen.exhausted)
            self.assertEqual(pen.address, '')
            self.assertFalse(state.exists())
            idle_add.assert_called_once_with(pen.refresh)

            pen.exhausted = True  # Even if exhausted was set, Paired=True on another path still queues.
            pen.refresh_id = 0
            pen.dev_path = ''
            new_mac = '22:33:44:55:66:77'
            new_path = '/org/bluez/hci0/dev_22_33_44_55_66_77'
            paired_evt = GLib.Variant('(sa{sv}as)', (
                self.mod.DEVICE, {'Paired': GLib.Variant('b', True)}, []))
            with patch.object(self.mod.GLib, 'idle_add', return_value=95) as idle_add:
                pen.bluez_event(bus, ':1.99', new_path,
                                self.mod.PROPS, 'PropertiesChanged', paired_evt)
            idle_add.assert_called_once_with(pen.refresh)
            oppo_objs = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                new_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': new_mac,
                        'Name': 'OPPO Pencil 2 Pro',
                        'Paired': True,
                        'Trusted': True,
                        'Connected': True,
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(oppo_objs)
            pen.refresh()
            self.assertEqual(pen.dev_path, new_path)
            self.assertEqual(pen.address, new_mac)

    def test_stale_bond_empty_gatt_while_docked_removes_device_once(self):
        with tempfile.TemporaryDirectory() as d:
            pen, dev, state, bus = self.make_pen(Path(d))
            mac = 'A1:B2:C3:D4:E5:F6'
            dev_path = '/org/bluez/hci0/dev_A1_B2_C3_D4_E5_F6'
            self.mod.save_address(mac, state)
            pen.address = mac
            objects = {
                '/org/bluez/hci0': {self.mod.ADAPTER: {'Powered': True}},
                dev_path: {
                    self.mod.DEVICE: {
                        'Adapter': '/org/bluez/hci0',
                        'Address': mac,
                        'Paired': True,
                        'Trusted': True,
                        'Connected': True,
                        'ServicesResolved': True,
                    },
                },
            }
            bus.call_sync.return_value = pack_objects(objects)

            # While undocked (no coil_address), missing GATT chars must not retry or RemoveDevice.
            (dev / 'present').write_text('0\n')
            (dev / 'pen_address').write_text('000000000000\n')
            pen.refresh()
            self.assertEqual(pen.gatt_retries, 0)
            self.assertEqual(pen.gatt_retry_id, 0)
            self.assertFalse(pen.stale_bond_removed)
            bus.call.assert_not_called()

            # Once docked with coil_address present and zero GATT chars (e.g. PIN or Key Missing),
            # wait 2x 300ms checks, then call RemoveDevice once and do not cancel it mid-flight.
            (dev / 'present').write_text('1\n')
            (dev / 'pen_address').write_text('A1B2C3D4E5F6\n')
            with patch.object(self.mod.GLib, 'timeout_add', side_effect=[71, 72]) as to_add:
                pen.refresh()
                self.assertEqual(pen.gatt_retries, 1)
                self.assertEqual(pen.gatt_retry_id, 71)
                pen.gatt_retry_id = 0
                pen.refresh()
                self.assertEqual(pen.gatt_retries, 2)
                self.assertEqual(pen.gatt_retry_id, 72)
            self.assertEqual(to_add.call_count, 2)
            bus.call.assert_not_called()

            pen.gatt_retry_id = 0
            with patch.object(self.mod.GLib, 'timeout_add_seconds', return_value=73), \
                 self.assertLogs('erhai-pen-connect', level='WARNING') as logs:
                pen.refresh()
            self.assertIn('removing stale bond', logs.output[0])
            self.assertTrue(pen.stale_bond_removed)
            self.assertIsNotNone(pen.pending)
            _, path, iface, method, args, *_ = bus.call.call_args.args
            self.assertEqual((path, iface, method), ('/org/bluez/hci0', self.mod.ADAPTER, 'RemoveDevice'))
            self.assertEqual(args.unpack(), (dev_path,))

            # Incidental refresh() while RemoveDevice is in-flight keeps pending intact and does not repeat.
            bus.call.reset_mock()
            pending_tok = pen.pending
            with patch.object(self.mod.GLib, 'source_remove') as src_rm:
                pen.refresh()
            src_rm.assert_not_called()
            self.assertIs(pen.pending, pending_tok)
            bus.call.assert_not_called()

            # Even after pending completes before InterfacesRemoved arrives, do not RemoveDevice twice.
            pen.pending = None
            pen.deadline = 0
            pen.refresh()
            bus.call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
