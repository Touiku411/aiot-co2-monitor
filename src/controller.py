
import time

from .config import (
    CO2_HIGH,
    CO2_LOW,
    CONTROL_DELAY,
    SENSOR_TIMEOUT,
)


class CO2Controller:

    def __init__(self, fan):
        self.fan = fan
        self.condition_start = None
        self.last_sample = None

    def update(self, co2, *, now=None):
        if now is None:
            now = time.monotonic()

        # 避免感測器中斷後繼續累計時間
        if self.last_sample is not None:
            if now - self.last_sample > SENSOR_TIMEOUT:
                self.condition_start = None

        self.last_sample = now

        if self.fan.is_on:
            condition = co2 <= CO2_LOW
        else:
            condition = co2 >= CO2_HIGH

        if not condition:
            self.condition_start = None
            return None

        if self.condition_start is None:
            self.condition_start = now

        elapsed = now - self.condition_start

        print(
            f"[CTRL] 計時："
            f"{elapsed:.1f}/{CONTROL_DELAY} 秒"
        )

        if elapsed < CONTROL_DELAY:
            return None

        self.condition_start = None

        if self.fan.is_on:
            self.fan.off()
            return "FAN_OFF"

        self.fan.on()
        return "FAN_ON"

