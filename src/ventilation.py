"""Evaluate observed CO2 response after fan activation, without controlling GPIO."""
import math
import time
from collections import deque
from dataclasses import dataclass, replace
from statistics import linear_regression, mean

from .config import (
    CO2_LOW, SENSOR_TIMEOUT, VENTILATION_WINDOW_SECONDS,
    VENTILATION_SETTLE_SECONDS, VENTILATION_MIN_SPAN_SECONDS,
    VENTILATION_MIN_SAMPLES, VENTILATION_MIN_SLOPE, VENTILATION_MIN_R2,
    VENTILATION_FLAT_RANGE_PPM, VENTILATION_ALERT_CONFIRM_SECONDS,
)

INEFFECTIVE_EVENT = "VENTILATION_INEFFECTIVE"
STATUS_LABELS = {
    "collecting": "收集換氣後資料",
    "improving": "CO₂ 持續下降",
    "rising": "CO₂ 仍在上升",
    "flat": "CO₂ 未明顯下降",
    "uncertain": "趨勢波動，尚無法判定",
    "target_reached": "已達停止門檻",
}


@dataclass(frozen=True)
class VentilationAssessment:
    active: bool
    status: str
    duration_seconds: float
    start_co2: float
    current_co2: float
    change_ppm: float  # current - start
    before_slope: float | None
    before_r2: float | None
    after_slope: float | None
    after_r2: float | None
    sample_count: int
    span_seconds: float
    minutes_to_low: float | None
    alerted: bool
    interrupted: bool
    low_threshold: int


@dataclass(frozen=True)
class _Trend:
    slope: float
    r2: float
    spread: float


def _trend(samples):
    if len(samples) < VENTILATION_MIN_SAMPLES:
        return None
    span = samples[-1][0] - samples[0][0]
    if span < VENTILATION_MIN_SPAN_SECONDS:
        return None
    x = [(t - samples[0][0]) / 60 for t, _ in samples]
    y = [v for _, v in samples]
    slope, intercept = linear_regression(x, y)
    average = mean(y)
    total = sum((v - average) ** 2 for v in y)
    residual = sum((v - (slope * t + intercept)) ** 2 for t, v in zip(x, y))
    r2 = max(0.0, min(1.0, 1 - residual / total)) if total else 0.0
    return _Trend(slope, r2, max(y) - min(y))


class VentilationMonitor:
    """Separate OFF/ON windows; do not connect observations across sensor gaps."""

    def __init__(self):
        self._off = deque(maxlen=1800)
        self._on = deque(maxlen=1800)
        self._last_time = None
        self._fan_on = False
        self._start_time = None
        self._start_co2 = None
        self._before = None
        self._bad_since = None
        self._alerted = False
        self._interrupted = False
        self._latest = None

    @staticmethod
    def _append(samples, now, co2):
        samples.append((now, co2))
        while samples and now - samples[0][0] > VENTILATION_WINDOW_SECONDS:
            samples.popleft()

    def update(self, co2, fan_on, *, now=None):
        """Return (current/last assessment, new alert event or None).

        Call after controller.update with the resulting fan command. The
        activation sample represents the concentration immediately before
        physical response, not an ON-window sample.
        """
        now = time.monotonic() if now is None else float(now)
        try:
            co2 = float(co2)
        except (ValueError, TypeError, OverflowError):
            co2 = math.nan
        if not math.isfinite(co2) or co2 <= 0 or not math.isfinite(now):
            self._last_time = None
            self._off.clear()
            self._on.clear()
            self._bad_since = None
            # Preserve the alert latch only if the fan has remained commanded ON.
            self._alerted = self._alerted and self._fan_on and bool(fan_on)
            self._fan_on = bool(fan_on)
            self._start_time = None
            self._latest = None
            self._before = None
            return None, None

        gap = (
            self._last_time is None
            or not 0 < now - self._last_time <= SENSOR_TIMEOUT
        )
        was_on = self._fan_on
        if gap:
            self._off.clear()
            self._on.clear()
            self._bad_since = None
            self._before = None
            if was_on:
                # No trustworthy duration or start/end change across the gap.
                self._start_time = None
                self._latest = None
        self._last_time = now
        self._fan_on = bool(fan_on)

        if not fan_on:
            if was_on and not gap and self._start_time is not None:
                # The stop sample still reflects the preceding ON interval.
                self._append(self._on, now, co2)
                self._latest = replace(
                    self._assess(now, co2), active=False, minutes_to_low=None
                )
            self._on.clear()
            self._start_time = None
            self._bad_since = None
            self._alerted = False
            # Do not include the stop-transition sample in the OFF trend.
            if not was_on:
                self._append(self._off, now, co2)
            return self._latest, None

        if not was_on or self._start_time is None:
            self._interrupted = was_on
            if not was_on:
                self._alerted = False
            if not gap and not was_on:
                self._append(self._off, now, co2)
                self._before = _trend(self._off)
            else:
                self._before = None
            self._off.clear()
            self._on.clear()
            self._start_time = now
            self._start_co2 = co2
            self._bad_since = None

        if now - self._start_time >= VENTILATION_SETTLE_SECONDS:
            self._append(self._on, now, co2)
        result = self._assess(now, co2)
        event = None
        if result.status in ("rising", "flat"):
            if self._bad_since is None:
                self._bad_since = now
            if not self._alerted and now - self._bad_since >= VENTILATION_ALERT_CONFIRM_SECONDS:
                self._alerted = True
                event = INEFFECTIVE_EVENT
        else:
            self._bad_since = None
        self._latest = replace(result, alerted=self._alerted)
        return self._latest, event

    def _assess(self, now, co2):
        after = _trend(self._on)
        eta = None
        status = "collecting"
        if co2 <= CO2_LOW:
            status, eta = "target_reached", 0.0
        elif after is not None:
            if after.r2 >= VENTILATION_MIN_R2 and after.slope <= -VENTILATION_MIN_SLOPE:
                status = "improving"
                eta = (co2 - CO2_LOW) / -after.slope
            elif after.r2 >= VENTILATION_MIN_R2 and after.slope >= VENTILATION_MIN_SLOPE:
                status = "rising"
            elif abs(after.slope) < VENTILATION_MIN_SLOPE and after.spread <= VENTILATION_FLAT_RANGE_PPM:
                status = "flat"
            else:
                status = "uncertain"
        return VentilationAssessment(
            active=True, status=status,
            duration_seconds=now - self._start_time,
            start_co2=self._start_co2, current_co2=co2,
            change_ppm=co2 - self._start_co2,
            before_slope=self._before.slope if self._before else None,
            before_r2=self._before.r2 if self._before else None,
            after_slope=after.slope if after else None,
            after_r2=after.r2 if after else None,
            sample_count=len(self._on),
            span_seconds=self._on[-1][0] - self._on[0][0] if self._on else 0.0,
            minutes_to_low=eta, alerted=self._alerted,
            interrupted=self._interrupted, low_threshold=CO2_LOW,
        )
