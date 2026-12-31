"""使用最近的 CO2 取樣做線性迴歸，不依賴 LLM 或額外套件。"""

import math
import time
from collections import deque
from dataclasses import dataclass

from .config import (
    CO2_HIGH,
    PREDICTION_WINDOW_SECONDS,
    PREDICTION_MIN_SPAN_SECONDS,
    PREDICTION_MIN_SAMPLES,
    SENSOR_TIMEOUT,
)


@dataclass(frozen=True)
class CO2Prediction:
    slope_ppm_min: float
    r_squared: float
    minutes_to_high: float | None
    sample_count: int
    span_seconds: float


class CO2Predictor:
    """只使用風扇關閉期間的連續取樣，估計維持現有趨勢時的到達時間。"""

    def __init__(self, settings=None):
        self.settings = settings or {}
        self.samples = deque()

    def reset(self):
        self.samples.clear()

    def update(self, co2, fan_on=False, *, now=None):
        if now is None:
            now = time.monotonic()

        high = self.settings.get(
            "co2_high",
             CO2_HIGH,
        )

        window = self.settings.get(
            "prediction_window_seconds",
            PREDICTION_WINDOW_SECONDS,
        )

        min_span = self.settings.get(
            "prediction_min_span_seconds",
            PREDICTION_MIN_SPAN_SECONDS,
        )
        if fan_on or not math.isfinite(co2) or co2 <= 0:
            self.reset()
            return None

        if self.samples:
            gap = now - self.samples[-1][0]
            if gap <= 0 or gap > SENSOR_TIMEOUT:
                self.reset()

        self.samples.append((now, float(co2)))
        while now - self.samples[0][0] > PREDICTION_WINDOW_SECONDS:
            self.samples.popleft()

        count = len(self.samples)
        span = now - self.samples[0][0]
        if count < PREDICTION_MIN_SAMPLES or span < PREDICTION_MIN_SPAN_SECONDS:
            return None

        # 時間以分鐘表示，使用相對時間避免浮點數精度損失。
        start = self.samples[0][0]
        xs = [(timestamp - start) / 60.0 for timestamp, _ in self.samples]
        ys = [value for _, value in self.samples]
        x_mean = sum(xs) / count
        y_mean = sum(ys) / count
        sxx = sum((x - x_mean) ** 2 for x in xs)
        syy = sum((y - y_mean) ** 2 for y in ys)
        sxy = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))

        if sxx <= 0:
            return None

        slope = sxy / sxx
        r_squared = min(1.0, max(0.0, sxy ** 2 / (sxx * syy))) if syy > 0 else 0.0

        # 以最新實測濃度為起點，以迴歸斜率外推，不是精準的未來保證。
        if co2 >= CO2_HIGH:
            minutes_to_high = 0.0
        elif slope > 0:
            minutes_to_high = (CO2_HIGH - co2) / slope
        else:
            minutes_to_high = None

        return CO2Prediction(
            slope_ppm_min=slope,
            r_squared=r_squared,
            minutes_to_high=minutes_to_high,
            sample_count=count,
            span_seconds=span,
        )
