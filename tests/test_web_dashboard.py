"""Dashboard state and HTTP tests; use Python stdlib, no GPIO required."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from src.config import SENSOR_TIMEOUT
from src.device_manager import DeviceManager
from src.web_dashboard import DashboardServer, DashboardState, HISTORY_SECONDS, MAX_SAMPLES


def reading(co2=900, timestamp="2026-12-31T10:00:00"):
    return SimpleNamespace(timestamp=timestamp, co2=co2, temperature=25.0, humidity=60.0)


class DashboardStateTests(unittest.TestCase):
    def test_initial_waiting_state(self):
        result = DashboardState().snapshot()
        self.assertFalse(result["fresh"])
        self.assertFalse(result["demo"])
        self.assertIsNone(result["latest"])
        self.assertIsNone(result["analysis"])
        self.assertEqual(result["history"], [])

    def test_reading_and_staleness(self):
        state = DashboardState()
        with patch("src.web_dashboard.time.monotonic", return_value=10):
            state.record(reading(), False, wall_time=1000)
            s = state.snapshot()
            self.assertTrue(s["fresh"])
            self.assertEqual(s["latest"]["co2"], 900)
            self.assertFalse(s["latest"]["fan_on"])
            self.assertEqual(s["history"][0]["time_ms"], 1000000)
        with patch("src.web_dashboard.time.monotonic", return_value=10 + SENSOR_TIMEOUT + 1):
            s = state.snapshot()
            self.assertFalse(s["fresh"])
            self.assertEqual(s["latest"]["co2"], 900)

    def test_fan_event_and_analysis(self):
        state = DashboardState()
        data = reading()
        state.record(data, True, "FAN_ON", wall_time=1000)
        s = state.snapshot()
        self.assertEqual(s["events"][0]["event"], "FAN_ON")
        self.assertEqual(s["analysis"]["status"], "pending")
        self.assertNotIn("prediction", s["latest"])
        self.assertNotIn("prediction", s["events"][0])
        self.assertFalse(any(k.startswith("prediction_") for k in s["config"]))
        state.complete_analysis(data, "FAN_ON", "分析結果", 3.89)
        s = state.snapshot()
        self.assertEqual(s["analysis"]["text"], "分析結果")
        self.assertEqual(s["analysis"]["elapsed_seconds"], 3.89)
        state.record(reading(891, "2026-12-31T10:00:05"), True, wall_time=1005)
        self.assertEqual(state.snapshot()["events"][0]["event"], "FAN_ON")

    def test_late_analysis_does_not_overwrite_newest_event(self):
        state = DashboardState()
        first, second = reading(1100), reading(750, "2026-12-31T10:00:05")
        state.record(first, True, "FAN_ON")
        state.record(second, False, "FAN_OFF")
        state.complete_analysis(first, "FAN_ON", "old", 5)
        self.assertEqual(state.snapshot()["analysis"]["status"], "pending")
        self.assertEqual(state.snapshot()["analysis"]["event"], "FAN_OFF")
        state.complete_analysis(second, "FAN_OFF", "new", 1)
        self.assertEqual(state.snapshot()["analysis"]["text"], "new")

    def test_failed_and_queue_full_analysis(self):
        state = DashboardState()
        data = reading(1100)
        state.record(data, True, "FAN_ON")
        state.mark_queue_full(data, "FAN_ON")
        self.assertEqual(state.snapshot()["analysis"]["status"], "queue_full")
        state.complete_analysis(data, "FAN_ON", None, 1)
        self.assertEqual(state.snapshot()["analysis"]["status"], "unavailable")

    def test_invalid_values_are_json_safe(self):
        state = DashboardState()
        state.record(reading(float("nan")), False)
        result = state.snapshot()
        self.assertIsNone(result["latest"]["co2"])
        self.assertFalse(result["fresh"])
        json.dumps(result, allow_nan=False)

    def test_history_is_time_and_size_bounded(self):
        state = DashboardState()
        state.record(reading(), False, wall_time=1000)
        state.record(reading(), False, wall_time=1000+HISTORY_SECONDS+1)
        self.assertEqual(len(state.snapshot()["history"]), 1)
        # Very high sampling rate cannot grow memory unbounded.
        for i in range(MAX_SAMPLES + 5):
            state.record(reading(), False, wall_time=3000+i/10)
        self.assertEqual(len(state.snapshot()["history"]), MAX_SAMPLES)

    def test_demo_flag_explicit(self):
        self.assertTrue(DashboardState(demo=True).snapshot()["demo"])


class DashboardHTTPTests(unittest.TestCase):
    def setUp(self):
        self.devices = DeviceManager()
        self.state = DashboardState(device_manager=self.devices)
        self.state.record(reading(), False)
        self.server = DashboardServer(self.state, "127.0.0.1", 0).start()
        self.addCleanup(self.server.close)
        self.url = f"http://127.0.0.1:{self.server.address[1]}"

    def fetch(self, path):
        return urlopen(self.url+path, timeout=3)

    def test_api_and_static_assets(self):
        with self.fetch("/api/status") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(json.load(response)["latest"]["co2"], 900)
        for path in ["/", "/style.css", "/app.js"]:
            with self.fetch(path) as response:
                self.assertEqual(response.status, 200)
                self.assertGreater(len(response.read()), 200)
                self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])

    def test_api_refreshes_after_new_sample(self):
        self.state.record(reading(1020, "2026-12-31T10:01:00"), True, "FAN_ON")
        with self.fetch("/api/status") as response:
            s = json.load(response)
            self.assertEqual(s["latest"]["co2"], 1020)
            self.assertEqual(s["events"][0]["event"], "FAN_ON")

    def test_devices_api_contains_unconnected_entries(self):
        with self.fetch("/api/status") as response:
            rows = json.load(response)["devices"]
        self.assertEqual(len(rows), 4)
        self.assertFalse(rows[0]["available"])
        for row in rows[1:]:
            self.assertEqual(row["source"], "unconnected")
            self.assertIsNone(row["is_on"])

    def test_no_files_or_control_endpoints(self):
        for path in ["/.env", "/../main.py", "/logs/", "/api/fan", "/api/devices"]:
            with self.assertRaises(HTTPError) as error:
                self.fetch(path)
            self.assertEqual(error.exception.code, 404)
        req = Request(self.url+"/api/status", method="POST", data=b"{}")
        with self.assertRaises(HTTPError) as error:
            urlopen(req, timeout=3)
        self.assertEqual(error.exception.code, 405)


if __name__ == "__main__":
    unittest.main()
