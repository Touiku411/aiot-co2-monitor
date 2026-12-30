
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

    def __init__(self, fan):
        self.fan = fan
        self.condition_start = None
        self.last_sample = None

    def update(self, co2, prediction=None, *, now=None):
        if now is None:
            now = time.monotonic()

        # 避免感測器中斷後繼續累計時間
        if self.last_sample is not None:
            if now - self.last_sample > SENSOR_TIMEOUT:
                self.condition_start = None

        self.last_sample = now

        # 只有未超過啟動門檻、風扇關閉且趨勢可信時才提前排風。
        # 到達 1000 ppm 後仍沿用原本的 30 秒延遲控制。
        if (
            PREDICTION_ENABLED
            and not self.fan.is_on
            and CO2_LOW < co2 < CO2_HIGH
            and co2 >= PREDICTION_MIN_CO2
            and prediction is not None
            and prediction.slope_ppm_min >= PREDICTION_MIN_SLOPE
            and prediction.r_squared >= PREDICTION_MIN_R2
            and prediction.minutes_to_high is not None
            and 0 < prediction.minutes_to_high <= PREDICTION_HORIZON_MINUTES
        ):
            self.condition_start = None
            self.fan.on()
            return "FAN_PREDICTED_ON"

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

