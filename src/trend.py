from statistics import linear_regression

from .config import (
    TREND_WINDOW_SECONDS,
    TREND_MIN_SPAN_SECONDS,
    TREND_MIN_SAMPLES,
    TREND_MIN_SLOPE,
)


def analyze_trend(data):
    latest = data["latest"]
    end = latest["time_ms"]
    start = end - TREND_WINDOW_SECONDS * 1000

    history = [
        row for row in data["history"]
        if start <= row["time_ms"] <= end
        and row["co2"] is not None
    ]

    history.sort(key=lambda row: row["time_ms"])

    if len(history) < TREND_MIN_SAMPLES:
        return None

    span = (history[-1]["time_ms"] - history[0]["time_ms"]) / 1000

    if span < TREND_MIN_SPAN_SECONDS:
        return None

    # 時間轉換為分鐘
    x = [
        (row["time_ms"] - history[0]["time_ms"]) / 60000
        for row in history
    ]

    y = [row["co2"] for row in history]

    # 線性迴歸
    slope, _ = linear_regression(x, y)

    if slope >= TREND_MIN_SLOPE:
        direction = "上升"
    elif slope <= -TREND_MIN_SLOPE:
        direction = "下降"
    else:
        direction = "平穩"

    return {
        "co2": latest["co2"],
        "direction": direction,
        "slope": slope,
        "sample_count": len(history),
        "span": span,
        "fan_on": latest["fan_on"],
    }
