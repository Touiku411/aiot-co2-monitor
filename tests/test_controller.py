"""Hardware-free dual-threshold control regression tests."""
import unittest

from src.config import CO2_HIGH, CO2_LOW, CONTROL_DELAY, SENSOR_TIMEOUT
from src.controller import CO2Controller


class FakeFan:
    is_on = False

    def on(self):
        self.is_on = True

    def off(self):
        self.is_on = False


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.fan = FakeFan()
        self.controller = CO2Controller(self.fan)

    def hold(self, co2, start=0):
        for elapsed in range(CONTROL_DELAY):
            self.assertIsNone(self.controller.update(co2, now=start + elapsed))
        return self.controller.update(co2, now=start + CONTROL_DELAY)

    def test_starts_only_after_high_threshold_delay(self):
        self.assertEqual(self.hold(CO2_HIGH), "FAN_ON")
        self.assertTrue(self.fan.is_on)

    def test_rising_below_high_does_not_start(self):
        for t in range(181):
            co2 = CO2_LOW + (CO2_HIGH - CO2_LOW - 1) * t / 180
            self.assertIsNone(self.controller.update(co2, now=t))
            self.assertFalse(self.fan.is_on)

    def test_hysteresis_and_stop_delay(self):
        self.assertEqual(self.hold(CO2_HIGH), "FAN_ON")
        for t in range(CONTROL_DELAY + 1, CONTROL_DELAY + 61):
            self.assertIsNone(self.controller.update((CO2_LOW + CO2_HIGH) / 2, now=t))
            self.assertTrue(self.fan.is_on)
        self.assertEqual(self.hold(CO2_LOW, CONTROL_DELAY + 61), "FAN_OFF")
        self.assertFalse(self.fan.is_on)

    def test_threshold_timer_resets_after_gap(self):
        for t in range(CONTROL_DELAY):
            self.controller.update(CO2_HIGH, now=t)
        self.assertIsNone(self.controller.update(CO2_HIGH, now=CONTROL_DELAY + SENSOR_TIMEOUT))
        self.assertFalse(self.fan.is_on)

    def test_threshold_timer_resets_when_condition_clears(self):
        self.controller.update(CO2_HIGH, now=0)
        self.controller.update(CO2_HIGH - 1, now=1)
        self.assertEqual(self.hold(CO2_HIGH, 2), "FAN_ON")


if __name__ == "__main__":
    unittest.main()
