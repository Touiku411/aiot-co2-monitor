import time

from .config import (
    CO2_HIGH,
    CO2_LOW,
    CONTROL_DELAY,
    SENSOR_TIMEOUT,
    PREDICTION_ENABLED,
    PREDICTION_MIN_CO2,
    PREDICTION_MIN_SLOPE,
    PREDICTION_MIN_R2,
    PREDICTION_HORIZON_MINUTES,
)


class CO2Controller:

    def __init__(self, fan, settings=None):

        self.settings = settings or {}
        self.fan = fan
        self.condition_start = None
        self.last_sample = None

    def update(self, co2, prediction=None, *, now=None):

        if now is None:
            now = time.monotonic()

        high = self.settings.get("co2_high", CO2_HIGH)
        low = self.settings.get("co2_low", CO2_LOW)
        delay = self.settings.get("control_delay", CONTROL_DELAY)

        enabled = self.settings.get(
            "prediction_enabled",
            PREDICTION_ENABLED,
        )

        minimum = self.settings.get(
            "prediction_min_co2",
            PREDICTION_MIN_CO2,
        )

        if self.last_sample is not None:

            if now - self.last_sample > SENSOR_TIMEOUT:
                self.condition_start = None

        self.last_sample = now

        if (
            enabled
            and not self.fan.is_on
            and low < co2 < high
            and co2 >= minimum
            and prediction is not None
            and prediction.slope_ppm_min >= PREDICTION_MIN_SLOPE
            and prediction.r_squared >= PREDICTION_MIN_R2
            and prediction.minutes_to_high is not None
            and 0 < prediction.minutes_to_high
                <= PREDICTION_HORIZON_MINUTES
        ):
            self.condition_start = None
            self.fan.on()

            return "FAN_PREDICTED_ON"

        if self.fan.is_on:
            condition = co2 <= low
        else:
            condition = co2 >= high

        if not condition:
            self.condition_start = None
            return None

        if self.condition_start is None:
            self.condition_start = now

        elapsed = now - self.condition_start

        print(f"[CTRL] 計時：{elapsed:.1f}/{delay} 秒")

        if elapsed < delay:
            return None

        self.condition_start = None

        if self.fan.is_on:
            self.fan.off()
            return "FAN_OFF"

        self.fan.on()
        return "FAN_ON"