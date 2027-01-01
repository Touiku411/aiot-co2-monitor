"""No real GPIO, Discord, or Ollama needed."""
import unittest

from src.config import CO2_HIGH, CO2_LOW, CONTROL_DELAY
from src.controller import CO2Controller
from src.device_manager import DeviceManager, DeviceUnavailableError
from src.web_dashboard import DashboardState


class FakeFan:
    def __init__(self):
        self.is_on = False

    def on(self):
        self.is_on = True

    def off(self):
        self.is_on = False


class DeviceManagerTests(unittest.TestCase):
    def setUp(self):
        self.devices = DeviceManager()

    def test_registry_initially_has_four_unconnected_devices(self):
        rows = self.devices.snapshot()
        self.assertEqual([row["id"] for row in rows],
                         ["fan", "air_conditioner", "heater", "dehumidifier"])
        for row in rows:
            self.assertFalse(row["available"])
            self.assertIsNone(row["is_on"])
            self.assertEqual(row["source"], "unconnected")

    def test_unconnected_operation_is_rejected(self):
        heater = self.devices.get("heater")
        for operation in (heater.on, heater.off):
            with self.assertRaises(DeviceUnavailableError):
                operation()
        self.assertIsNone(heater.is_on)

    def test_physical_adapter_delegates_operations(self):
        backend = FakeFan()
        fan = self.devices.attach("fan", backend)
        self.assertFalse(fan.is_on)
        fan.on()
        self.assertTrue(backend.is_on)
        self.assertEqual(self.devices.snapshot()[0]["source"], "physical")
        self.assertTrue(self.devices.snapshot()[0]["is_on"])
        fan.off()
        self.assertFalse(backend.is_on)

    def test_demo_is_distinct_from_physical(self):
        fan = self.devices.attach("fan", FakeFan(), simulated=True)
        fan.on()
        rows = self.devices.snapshot()
        self.assertEqual(rows[0]["source"], "simulated")
        self.assertTrue(rows[0]["is_on"])
        self.assertTrue(all(row["source"] == "unconnected" for row in rows[1:]))

    def test_unknown_id_and_duplicate_attachment(self):
        with self.assertRaises(KeyError):
            self.devices.get("unknown")
        self.devices.attach("fan", FakeFan())
        with self.assertRaises(RuntimeError):
            self.devices.attach("fan", FakeFan())

    def test_existing_controller_and_status_share_one_backend(self):
        backend = FakeFan()
        fan = self.devices.attach("fan", backend)
        state = DashboardState(device_manager=self.devices)
        controller = CO2Controller(fan)
        for t in range(CONTROL_DELAY):
            self.assertIsNone(controller.update(CO2_HIGH, now=t))
        self.assertEqual(controller.update(CO2_HIGH, now=CONTROL_DELAY), "FAN_ON")
        self.assertTrue(backend.is_on)
        self.assertTrue(state.snapshot()["devices"][0]["is_on"])

        start = CONTROL_DELAY + 1
        for t in range(start, start + CONTROL_DELAY):
            self.assertIsNone(controller.update(CO2_LOW, now=t))
        self.assertEqual(controller.update(CO2_LOW, now=start + CONTROL_DELAY), "FAN_OFF")
        self.assertFalse(backend.is_on)
        self.assertFalse(state.snapshot()["devices"][0]["is_on"])


if __name__ == "__main__":
    unittest.main()
