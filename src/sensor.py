
import board
import adafruit_scd4x

from dataclasses import dataclass
from datetime import datetime


@dataclass
class SensorData:
    timestamp: str
    co2: int
    temperature: float
    humidity: float


class CO2Sensor:

    def __init__(self):
        self.i2c = board.I2C()

        try:
            self.sensor = adafruit_scd4x.SCD4X(self.i2c)
            self.sensor.stop_periodic_measurement()
            self.sensor.start_periodic_measurement()
        except Exception:
            self.i2c.deinit()
            raise

        print("[SENSOR] SCD40 初始化完成")

    def read(self):
        if not self.sensor.data_ready:
            return None

        return SensorData(
            timestamp=datetime.now().isoformat(
                timespec="seconds"
            ),
            co2=self.sensor.CO2,
            temperature=self.sensor.temperature,
            humidity=self.sensor.relative_humidity
        )

    def close(self):
        try:
            self.sensor.stop_periodic_measurement()
        finally:
            self.i2c.deinit()

        print("[SENSOR] 已關閉")

