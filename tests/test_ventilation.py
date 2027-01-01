"""Hardware-free ventilation assessment and integration tests."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import urlopen

from src.config import CO2_LOW
from src.data_logger import DataLogger
from src.ventilation import VentilationMonitor, INEFFECTIVE_EVENT
from src.web_dashboard import DashboardState, DashboardServer, run_demo


def before(monitor):
    for t in range(0, 120, 5):
        monitor.update(1000 + t, False, now=t)
    return monitor.update(1120, True, now=120)


def on_samples(monitor, slope, end=120, start=5):
    result = event = None
    events = []
    for seconds in range(start, end + 1, 5):
        result, event = monitor.update(1120 + slope * seconds / 60, True, now=120 + seconds)
        if event:
            events.append(event)
    return result, events


class VentilationTests(unittest.TestCase):
    def test_starts_collecting_and_excludes_transition(self):
        monitor = VentilationMonitor()
        result, event = before(monitor)
        self.assertEqual(result.status, "collecting")
        self.assertAlmostEqual(result.before_slope, 60)
        self.assertEqual(result.sample_count, 0)
        self.assertIsNone(event)
        result, events = on_samples(monitor, -60, end=70)
        self.assertEqual(result.status, "collecting")
        self.assertEqual(events, [])
        self.assertIsNone(result.after_slope)
        result, _ = on_samples(monitor, -60, start=75, end=75)
        self.assertEqual(result.status, "improving")
        self.assertAlmostEqual(result.after_slope, -60)
        self.assertAlmostEqual(result.after_r2, 1)
        self.assertEqual(result.change_ppm, -75)
        self.assertAlmostEqual(result.minutes_to_low, (1045 - CO2_LOW) / 60)

    def test_continuing_rise_alert_once_only_after_confirmation(self):
        monitor = VentilationMonitor()
        before(monitor)
        result, events = on_samples(monitor, 60, end=100)
        self.assertEqual(result.status, "rising")
        self.assertFalse(result.alerted)
        self.assertIsNone(result.minutes_to_low)
        self.assertEqual(events, [])
        result, events = on_samples(monitor, 60, start=105, end=200)
        self.assertEqual(events, [INEFFECTIVE_EVENT])
        self.assertTrue(result.alerted)

    def test_plateau_alert_with_zero_r_squared(self):
        monitor = VentilationMonitor()
        before(monitor)
        result, events = on_samples(monitor, 0, end=135)
        self.assertEqual(result.status, "flat")
        self.assertEqual(result.after_r2, 0)
        self.assertEqual(events, [INEFFECTIVE_EVENT])

    def test_noisy_data_does_not_alert(self):
        monitor = VentilationMonitor()
        before(monitor)
        for s in range(5, 181, 5):
            result, event = monitor.update(1120 + (60 if s % 10 == 0 else -60), True, now=120 + s)
            self.assertIsNone(event)
        self.assertEqual(result.status, "uncertain")
        self.assertFalse(result.alerted)

    def test_target_reached_suppresses_alert_and_stop_retains_record(self):
        monitor = VentilationMonitor()
        before(monitor)
        result, _ = on_samples(monitor, -120, end=160)
        self.assertEqual(result.status, "target_reached")
        self.assertEqual(result.minutes_to_low, 0)
        result, event = monitor.update(790, False, now=285)
        self.assertFalse(result.active)
        self.assertEqual(result.current_co2, 790)
        self.assertIsNone(result.minutes_to_low)
        self.assertIsNone(event)
        self.assertEqual(monitor.update(810, False, now=290)[0], result)
        result, _ = monitor.update(820, True, now=295)
        self.assertTrue(result.active)
        self.assertFalse(result.alerted)
        self.assertEqual(result.status, "collecting")

    def test_gap_restarts_evidence_without_losing_alert_latch(self):
        monitor = VentilationMonitor()
        before(monitor)
        result, events = on_samples(monitor, 60, end=105)
        self.assertEqual(events, [INEFFECTIVE_EVENT])
        result, event = monitor.update(1250, True, now=250)
        self.assertTrue(result.interrupted)
        self.assertEqual(result.duration_seconds, 0)
        self.assertIsNone(result.before_slope)
        self.assertIsNone(result.after_slope)
        self.assertTrue(result.alerted)
        self.assertIsNone(event)
        for t in range(255, 385, 5):
            result, event = monitor.update(1250 + t - 250, True, now=t)
            self.assertIsNone(event)
        self.assertEqual(result.status, "rising")

    def test_invalid_sample_not_combined_with_previous_data(self):
        monitor = VentilationMonitor()
        before(monitor)
        on_samples(monitor, -60, end=80)
        self.assertEqual(monitor.update(float("nan"), True, now=205), (None, None))
        result, event = monitor.update(1040, True, now=210)
        self.assertEqual(result.status, "collecting")
        self.assertIsNone(result.before_slope)
        self.assertTrue(result.interrupted)
        self.assertIsNone(event)

    def test_slow_but_clear_fall_below_threshold_is_not_false_alert(self):
        monitor = VentilationMonitor()
        before(monitor)
        for s in range(5, 151, 5):
            result, event = monitor.update(780 - s / 60, True, now=120 + s)
            self.assertIsNone(event)
        self.assertEqual(result.status, "target_reached")


class IntegrationTests(unittest.TestCase):
    def test_dashboard_alert_does_not_replace_llm_analysis(self):
        monitor = VentilationMonitor()
        start, _ = before(monitor)
        data = SimpleNamespace(timestamp="test", co2=1120, temperature=25, humidity=50)
        state = DashboardState(demo=True, demo_scenario="ineffective")
        state.record(data, True, "FAN_ON", ventilation=start)
        state.complete_analysis(data, "FAN_ON", "test analysis", 1)
        result, events = on_samples(monitor, 60, end=105)
        data = SimpleNamespace(timestamp="later", co2=result.current_co2, temperature=25, humidity=50)
        state.record(data, True, ventilation=result, ventilation_event=events[0])
        self.assertEqual(state.snapshot()["analysis"]["text"], "test analysis")
        server = DashboardServer(state, "127.0.0.1", 0).start()
        try:
            with urlopen(f"http://127.0.0.1:{server.address[1]}/api/status", timeout=3) as response:
                snapshot = json.load(response)
            self.assertEqual(snapshot["events"][0]["event"], INEFFECTIVE_EVENT)
            self.assertTrue(snapshot["ventilation"]["alerted"])
            self.assertEqual(snapshot["demo_scenario"], "ineffective")
        finally:
            server.close()

    def test_demo_scenarios_use_real_monitor_and_controller(self):
        for scenario, expected, alerted in (
            ("normal", "improving", False),
            ("ineffective", "rising", True),
        ):
            with self.subTest(scenario=scenario):
                clock = [1000.0]
                samples = []
                def run_ticks(seconds):
                    if len(samples) >= 22:
                        raise KeyboardInterrupt
                    clock[0] += seconds
                    samples.append(server_state[0].snapshot())
                server_state = []
                def fake_server(state, host, port):
                    server_state.append(state)
                    return SimpleNamespace(start=lambda: SimpleNamespace(close=lambda: None))
                with patch("src.web_dashboard.DashboardServer", side_effect=fake_server), \
                     patch("src.web_dashboard.time.monotonic", side_effect=lambda: clock[0]), \
                     patch("src.web_dashboard.time.time", side_effect=lambda: clock[0]), \
                     patch("src.web_dashboard.time.sleep", side_effect=run_ticks):
                    run_demo("localhost", 0, scenario)
                rows = samples[0]["devices"]
                self.assertEqual(rows[0]["source"], "simulated")
                self.assertEqual(rows[0]["is_on"], samples[0]["latest"]["fan_on"])
                self.assertTrue(all(row["is_on"] is None for row in rows[1:]))
                assessments = [s["ventilation"] for s in samples if s["ventilation"]]
                self.assertTrue(any(a["status"] == expected for a in assessments))
                self.assertEqual(any(a["alerted"] for a in assessments), alerted)
                self.assertTrue(any(a["before_slope"] is not None for a in assessments))

    def test_logger_separate_alert_columns_and_no_stale_off_results(self):
        monitor = VentilationMonitor()
        before(monitor)
        result, events = on_samples(monitor, 60, end=105)
        data = SimpleNamespace(timestamp="test", co2=result.current_co2, temperature=25, humidity=50)
        completed, _ = monitor.update(790, False, now=230)
        with tempfile.TemporaryDirectory() as directory:
            with patch("src.data_logger.LOG_DIR", Path(directory)):
                logger = DataLogger()
                try:
                    logger.write(data, True, ventilation=result, ventilation_event=events[0])
                    logger.write(data, False, "FAN_OFF", ventilation=completed)
                    logger.write(data, False, ventilation=completed)
                finally:
                    logger.close()
                with logger.path.open(encoding="utf-8", newline="") as f:
                    first, end, after = list(csv.DictReader(f))
        self.assertNotIn(None, first)  # CSV header and data have the same length.
        self.assertIn("環境基準_ppm", first)
        self.assertIn("換氣資料曾中斷", first)
        self.assertNotIn("預測到達高門檻_min", first)
        self.assertEqual(first["換氣事件"], INEFFECTIVE_EVENT)
        self.assertEqual(first["換氣後速率_ppm_min"], "60.00")
        self.assertEqual(first["本輪已提醒"], "1")
        self.assertEqual(first["事件"], "")
        self.assertEqual(end["事件"], "FAN_OFF")
        self.assertEqual(end["換氣判定"], "target_reached")
        self.assertEqual(after["換氣判定"], "")


if __name__ == "__main__":
    unittest.main()
