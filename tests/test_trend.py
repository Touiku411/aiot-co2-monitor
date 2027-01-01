"""Historical trend statistics, independent of fan control."""
import unittest

from src.trend import analyze_trend


class TrendTests(unittest.TestCase):
    def history(self, slope, seconds=180):
        rows = [
            {"time_ms": t * 1000, "co2": 900 + slope * t / 60, "fan_on": False}
            for t in range(0, seconds + 1, 5)
        ]
        return {"latest": rows[-1], "history": rows}

    def test_describes_past_samples_only(self):
        for slope, direction in [(40, "上升"), (-40, "下降"), (0, "平穩")]:
            with self.subTest(direction=direction):
                result = analyze_trend(self.history(slope))
                self.assertEqual(result["direction"], direction)
                self.assertAlmostEqual(result["slope"], slope)
                self.assertNotIn("forecast", result)
                self.assertEqual(result["sample_count"], 37)

    def test_insufficient_history(self):
        self.assertIsNone(analyze_trend(self.history(40, seconds=60)))


if __name__ == "__main__":
    unittest.main()
