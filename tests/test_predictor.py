"""不需 Raspberry Pi、Ollama 或 Discord 的趨勢控制測試。"""

import csv
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.controller import CO2Controller
from src.data_logger import DataLogger
from src.predictor import CO2Predictor


class FakeFan:
    def __init__(self):
        self.is_on = False

    def on(self):
        self.is_on = True

    def off(self):
        self.is_on = False


def rising_samples(predictor, start=0):
    # 期中報告範例：780、820、860、900 ppm，每分鐘上升 40 ppm。
    result = None
    for seconds in range(0, 181, 5):
        result = predictor.update(780 + 40 * seconds / 60, now=start + seconds)
    return result


class TestPredictor(unittest.TestCase):
    def test_report_example(self):
        result = rising_samples(CO2Predictor())
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result.slope_ppm_min, 40.0)
        self.assertAlmostEqual(result.minutes_to_high, 2.5)
        self.assertAlmostEqual(result.r_squared, 1.0)
        self.assertEqual(result.sample_count, 37)
        self.assertEqual(result.span_seconds, 180)

    def test_no_prediction_until_enough_history(self):
        predictor = CO2Predictor()
        for seconds in range(0, 150, 5):
            self.assertIsNone(predictor.update(900, now=seconds))

    def test_flat_and_falling_data(self):
        for slope in (0, -20):
            with self.subTest(slope=slope):
                predictor = CO2Predictor()
                for seconds in range(0, 181, 5):
                    result = predictor.update(950 + slope * seconds / 60, now=seconds)
                self.assertAlmostEqual(result.slope_ppm_min, slope)
                self.assertIsNone(result.minutes_to_high)

    def test_sample_gap_resets_window(self):
        predictor = CO2Predictor()
        rising_samples(predictor)
        self.assertIsNone(predictor.update(950, now=196))
        self.assertEqual(len(predictor.samples), 1)

    def test_running_fan_clears_history(self):
        predictor = CO2Predictor()
        rising_samples(predictor)
        self.assertIsNone(predictor.update(900, fan_on=True, now=185))
        self.assertEqual(len(predictor.samples), 0)
        self.assertIsNone(predictor.update(780, now=190))

    def test_window_trims_older_samples(self):
        predictor = CO2Predictor()
        rising_samples(predictor)
        result = predictor.update(780 + 40 * 185 / 60, now=185)
        self.assertEqual(result.sample_count, 37)
        self.assertEqual(predictor.samples[0][0], 5)

    def test_noisy_trend_not_used_to_start_fan(self):
        predictor = CO2Predictor()
        for seconds in range(0, 181, 5):
            co2 = 925 if seconds % 10 == 0 else 850
            result = predictor.update(co2, now=seconds)
        self.assertLess(result.r_squared, 0.7)
        fan = FakeFan()
        self.assertIsNone(CO2Controller(fan).update(925, result, now=180))
        self.assertFalse(fan.is_on)


class TestPredictiveControl(unittest.TestCase):
    def setUp(self):
        self.fan = FakeFan()
        self.controller = CO2Controller(self.fan)
        self.prediction = rising_samples(CO2Predictor())

    def test_early_start_with_rolling_history(self):
        predictor = CO2Predictor()
        for seconds in range(0, 181, 5):
            co2 = 780 + 40 * seconds / 60
            prediction = predictor.update(co2, self.fan.is_on, now=seconds)
            event = self.controller.update(co2, prediction, now=seconds)
            if seconds < 180:
                self.assertIsNone(event)
                self.assertFalse(self.fan.is_on)
        self.assertEqual(event, "FAN_PREDICTED_ON")
        self.assertTrue(self.fan.is_on)

    def test_no_repeated_event_after_early_start_and_normal_stop(self):
        self.assertEqual(
            self.controller.update(900, self.prediction, now=180),
            "FAN_PREDICTED_ON",
        )
        self.assertIsNone(self.controller.update(900, self.prediction, now=185))
        self.assertTrue(self.fan.is_on)
        for seconds in range(190, 220, 5):
            self.assertIsNone(self.controller.update(790, now=seconds))
        self.assertEqual(self.controller.update(790, now=220), "FAN_OFF")
        self.assertFalse(self.fan.is_on)

    def test_original_high_threshold_delay(self):
        for seconds in range(0, 30, 5):
            self.assertIsNone(self.controller.update(1100, now=seconds))
        self.assertEqual(self.controller.update(1100, now=30), "FAN_ON")
        self.assertTrue(self.fan.is_on)

    def test_prediction_cannot_bypass_delay_at_or_above_high_threshold(self):
        self.assertIsNone(self.controller.update(1000, self.prediction, now=0))
        self.assertFalse(self.fan.is_on)

    def test_prediction_gates(self):
        for co2, prediction in (
            (899, self.prediction),
            (900, replace(self.prediction, r_squared=0.5)),
            (900, replace(self.prediction, slope_ppm_min=5)),
            (900, replace(self.prediction, minutes_to_high=4)),
            (900, replace(self.prediction, minutes_to_high=None)),
        ):
            with self.subTest(co2=co2, prediction=prediction):
                self.assertIsNone(self.controller.update(co2, prediction))
                self.assertFalse(self.fan.is_on)

    def test_disabled_predictive_control(self):
        with patch("src.controller.PREDICTION_ENABLED", False):
            self.assertIsNone(self.controller.update(900, self.prediction, now=180))
            self.assertFalse(self.fan.is_on)
            for seconds in range(185, 215, 5):
                self.assertIsNone(self.controller.update(1100, now=seconds))
            self.assertEqual(self.controller.update(1100, now=215), "FAN_ON")

    def test_threshold_timer_resets_after_sample_gap(self):
        for seconds in range(0, 30, 5):
            self.controller.update(1100, now=seconds)
        self.assertIsNone(self.controller.update(1100, now=45))
        self.assertFalse(self.fan.is_on)

    def test_csv_records_prediction_and_event(self):
        data = SimpleNamespace(
            timestamp="2026-12-30T15:00:00",
            co2=900,
            temperature=24.5,
            humidity=61.2,
        )
        with tempfile.TemporaryDirectory() as directory:
            with patch("src.data_logger.LOG_DIR", Path(directory)):
                logger = DataLogger()
                try:
                    logger.write(data, True, "FAN_PREDICTED_ON", self.prediction)
                    logger.write(data, True)
                finally:
                    logger.close()
                with logger.path.open(encoding="utf-8", newline="") as file:
                    first, second = list(csv.DictReader(file))
        self.assertEqual(first["事件"], "FAN_PREDICTED_ON")
        self.assertEqual(first["CO2趨勢_ppm_min"], "40.00")
        self.assertEqual(first["預測到達高門檻_min"], "2.50")
        self.assertEqual(first["趨勢R2"], "1.000")
        self.assertEqual(second["CO2趨勢_ppm_min"], "")


if __name__ == "__main__":
    unittest.main()
