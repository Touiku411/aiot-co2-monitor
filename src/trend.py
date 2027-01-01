from statistics import linear_regression

from .config import (
    CO2_HIGH,
    PREDICTION_WINDOW_SECONDS,
    PREDICTION_MIN_SPAN_SECONDS,
    PREDICTION_MIN_SAMPLES,
    PREDICTION_MIN_SLOPE,
    PREDICTION_MIN_R2,
)


def analyze_trend(data):
    high = data["config"]["co2_high"]
    latest = data["latest"]
    end = latest["time_ms"]
    start = end - PREDICTION_WINDOW_SECONDS * 1000

    history = [
        row for row in data["history"]
        if start <= row["time_ms"] <= end
        and row["co2"] is not None
    ]

    history.sort(key=lambda row: row["time_ms"])

    if len(history) < PREDICTION_MIN_SAMPLES:
        return None

    span = (history[-1]["time_ms"] - history[0]["time_ms"]) / 1000

    if span < PREDICTION_MIN_SPAN_SECONDS:
        return None

    # 時間轉換為分鐘
    x = [
        (row["time_ms"] - history[0]["time_ms"]) / 60000
        for row in history
    ]

    y = [row["co2"] for row in history]

    # 線性迴歸
    slope, _ = linear_regression(x, y)

    if slope >= PREDICTION_MIN_SLOPE:
        direction = "上升"
    elif slope <= -PREDICTION_MIN_SLOPE:
        direction = "下降"
    else:
        direction = "平穩"

    # 使用現有控制器的預測結果
    prediction = latest.get("prediction") or {}
    eta = prediction.get("minutes_to_high")

    if latest["co2"] >= high:
        forecast = f"已達到 {high} ppm"

    elif latest["fan_on"]:
        forecast = "排風中，暫不預測達標時間"

    elif (
        eta is not None
        and eta > 0
        and prediction.get("r_squared", 0) >= PREDICTION_MIN_R2
        and prediction.get("slope_ppm_min", 0) >= PREDICTION_MIN_SLOPE
    ):
        forecast = f"約 {eta:.1f} 分鐘"

    else:
        forecast = "目前無可靠預測"

    return {
        "co2": latest["co2"],
        "direction": direction,
        "slope": slope,
        "forecast": forecast,
        "sample_count": len(history),
        "span": span,
        "fan_on": latest["fan_on"],
    }
