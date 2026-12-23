#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline unit tests for erhai-thermal."""

import importlib.machinery
import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "packaging/erhai-device-support/tree/usr/libexec/erhai-thermal"
)
_loader = importlib.machinery.SourceFileLoader("erhai_thermal", str(SCRIPT))
_spec = importlib.util.spec_from_loader("erhai_thermal", _loader)
assert _spec is not None
et = importlib.util.module_from_spec(_spec)
_loader.exec_module(et)

CPU0_OPPS = [
    384000, 556800, 748800, 960000, 1152000, 1363200, 1555200, 1785600,
    1996800, 2227200, 2400000, 2745600, 2918400, 3072000, 3321600, 3532800,
]
CPU6_OPPS = [
    1017600, 1209600, 1401600, 1689600, 1958400, 2246400, 2438400,
    2649600, 2841600, 3072000, 3283200, 3513600, 3801600, 4089600,
]
GPU_OPPS = [
    160000000, 222000000, 342000000, 389000000, 443000000, 525000000,
    607000000, 660000000, 734000000, 832000000, 900000000, 967000000,
    1050000000, 1100000000,
]


class TestGearStateMachine(unittest.TestCase):
    def test_hysteresis_up_and_down(self):
        fsm = et.GearStateMachine()
        self.assertEqual(fsm.update(34.9), 3)
        self.assertEqual(fsm.update(35.0), 4)
        self.assertEqual(fsm.update(43.0), 9)
        # Dropping to 42.0 stays at gear 9 (down threshold for gear 9 is 41)
        self.assertEqual(fsm.update(42.0), 9)
        self.assertEqual(fsm.update(41.0), 8)
        # Sensor fault prevents decrease but still permits increase
        self.assertEqual(fsm.update(30.0, allow_decrease=False), 8)
        self.assertEqual(fsm.update(47.0, allow_decrease=False), 11)

    def test_profile_offsets_and_safety_override(self):
        offsets = et.DEFAULT_PROFILE_OFFSETS
        self.assertEqual(et.effective_gear(9, "balanced", offsets), 9)
        self.assertEqual(et.effective_gear(9, "power-saver", offsets), 10)
        self.assertEqual(et.effective_gear(9, "performance", offsets), 5)
        # At safety gear (>= 15), negative performance offset is suppressed
        self.assertEqual(et.effective_gear(15, "performance", offsets, safety_gear=15), 15)


class TestFreqMapping(unittest.TestCase):
    def test_exact_erhai_opps(self):
        # Gear 9: CPU0 1785600, CPU6 1689600, GPU 832000000
        # CPU0 desc: 3532800(0)..1785600(8)
        self.assertEqual(et.freq_to_cooling_state(1785600, CPU0_OPPS, 15), 8)
        # CPU6 has max_state=15 (2 boost states above 4089600): 4089600->2, ..., 1689600->12
        self.assertEqual(et.freq_to_cooling_state(1689600, CPU6_OPPS, 15), 12)
        # GPU desc: 1100(0), 1050(1), 967(2), 900(3), 832(4)
        self.assertEqual(et.freq_to_cooling_state(832000000, GPU_OPPS, 13), 4)
        self.assertEqual(et.freq_to_cooling_state(389000000, GPU_OPPS, 13), 10)
        self.assertEqual(et.freq_to_cooling_state(None, GPU_OPPS, 13), 0)


class TestEstimatorAndActuator(unittest.TestCase):
    def test_model_and_fallback_and_actuator_sysfs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            troot = root / "thermal"
            croot = root / "cpufreq"
            groot = root / "gpu"

            for idx, (ztype, temp) in enumerate([
                ("skin-thermal", 44000),
                ("wlan-thermal", 46000),
                ("qcom-battmgr-bat", 41000),
            ]):
                zd = troot / f"thermal_zone{idx}"
                zd.mkdir(parents=True)
                (zd / "type").write_text(ztype + "\n")
                (zd / "temp").write_text(f"{temp}\n")

            for idx, (ctype, mstate) in enumerate([
                ("devfreq-3d00000.gpu", 13),
                ("cpufreq-cpu0", 15),
                ("cpufreq-cpu6", 15),
            ]):
                cd = troot / f"cooling_device{idx}"
                cd.mkdir(parents=True)
                (cd / "type").write_text(ctype + "\n")
                (cd / "max_state").write_text(f"{mstate}\n")
                (cd / "cur_state").write_text("0\n")

            (croot / "policy0").mkdir(parents=True)
            (croot / "policy0/scaling_available_frequencies").write_text(" ".join(map(str, CPU0_OPPS)))
            (croot / "policy6").mkdir(parents=True)
            (croot / "policy6/scaling_available_frequencies").write_text(" ".join(map(str, CPU6_OPPS)))
            groot.mkdir(parents=True)
            (groot / "available_frequencies").write_text(" ".join(map(str, GPU_OPPS)))

            reader = et.ThermalZoneReader(troot)
            est = et.ShellEstimator(model=None)
            shell_c, fault, _ = est.step(reader)
            self.assertFalse(fault)
            self.assertIsNotNone(shell_c)
            # 0.65 * 46.0 + 0.35 * (41.0 + 2.0) = 29.9 + 15.05 = 44.95 C -> gear 9
            self.assertAlmostEqual(shell_c, 44.95, places=2)

            fsm = et.GearStateMachine()
            gear = fsm.update(shell_c)
            self.assertEqual(gear, 9)

            act = et.CoolingActuator(troot, croot, groot)
            states = act.apply(gear)
            self.assertEqual(states["cpufreq-cpu0"], 8)
            self.assertEqual(states["cpufreq-cpu6"], 12)
            self.assertEqual(states["devfreq-3d00000.gpu"], 4)
            self.assertEqual((troot / "cooling_device0/cur_state").read_text().strip(), "4")

            act.reset()
            self.assertEqual((troot / "cooling_device0/cur_state").read_text().strip(), "0")
            self.assertEqual((troot / "cooling_device1/cur_state").read_text().strip(), "0")
            self.assertEqual((troot / "cooling_device2/cur_state").read_text().strip(), "0")

    def test_multi_sensor_regression_model(self):
        with tempfile.TemporaryDirectory() as td:
            troot = Path(td)
            for idx, (ztype, temp) in enumerate([
                ("skin-thermal", 40000),
                ("qcom-battmgr-bat", 38000),
            ]):
                zd = troot / f"thermal_zone{idx}"
                zd.mkdir(parents=True)
                (zd / "type").write_text(ztype + "\n")
                (zd / "temp").write_text(f"{temp}\n")

            model = {
                "models": {
                    "back": {
                        "thermal_zone": ["sys-therm-2", "battery"],
                        "coefficients": [[0.5, 0.25], [0.25, 0.0]],
                        "const_coeff": 1000.0,
                    }
                }
            }
            reader = et.ThermalZoneReader(troot)
            est = et.ShellEstimator(model=model)
            # First sample: warmup falls back to blend
            c1, f1, _ = est.step(reader)
            self.assertFalse(f1)
            self.assertIsNotNone(c1)
            # Second sample: full window -> 0.5*40000 + 0.25*38000 + 0.25*40000 + 1000 = 40500 mC = 40.5 C
            c2, f2, details = est.step(reader)
            self.assertFalse(f2)
            self.assertAlmostEqual(c2, 40.5, places=2)
            self.assertIn("back", details)


if __name__ == "__main__":
    unittest.main()
