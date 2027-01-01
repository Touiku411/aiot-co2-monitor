from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")

from matplotlib.figure import Figure
from matplotlib.dates import DateFormatter

from .config import CO2_HIGH, CO2_LOW


def generate_chart(data, minutes=10):
    high = data["config"]["co2_high"]
    low = data["config"]["co2_low"]
    latest = data["latest"]

    if latest is None:
        return None

    end = latest["time_ms"]
    start = end - minutes * 60 * 1000

    history = [
        row for row in data["history"]
        if start <= row["time_ms"] <= end
        and row["co2"] is not None
    ]

    history.sort(key=lambda row: row["time_ms"])

    if len(history) < 2:
        return None

    timezone = ZoneInfo("Asia/Taipei")

    times = [
        datetime.fromtimestamp(row["time_ms"] / 1000, timezone)
        for row in history
    ]

    co2 = [row["co2"] for row in history]
    fan = [int(row["fan_on"]) for row in history]

    # 建立圖表
    fig = Figure(figsize=(10, 5), layout="constrained")

    ax, fan_ax = fig.subplots(
        2, 1,
        sharex=True,
        gridspec_kw={"height_ratios": [4, 1]},
    )

    # CO2 曲線
    ax.plot(
        times,
        co2,
        color="#2563eb",
        linewidth=2,
        label="CO2",
    )

    # 控制門檻
    ax.axhline(
        CO2_HIGH,
        color="red",
        linestyle="--",
        label=f"High: {CO2_HIGH} ppm",
    )

    ax.axhline(
        CO2_LOW,
        color="green",
        linestyle="--",
        label=f"Low: {CO2_LOW} ppm",
    )

    # 標示風扇啟停位置
    for i in range(1, len(fan)):
        if fan[i] != fan[i - 1]:
            ax.axvline(
                times[i],
                color="green" if fan[i] else "gray",
                linestyle=":",
                alpha=0.8,
            )

    title = "CO2 Monitoring History"

    if data.get("demo"):
        title += " (DEMO)"

    ax.set_title(title)
    ax.set_ylabel("CO2 (ppm)")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.2)

    # 風扇狀態
    fan_ax.step(
        times,
        fan,
        where="post",
        color="#16a34a",
        linewidth=2,
    )

    fan_ax.set_yticks([0, 1], labels=["OFF", "ON"])
    fan_ax.set_ylim(-0.2, 1.2)
    fan_ax.set_ylabel("Fan")

    fan_ax.xaxis.set_major_formatter(
        DateFormatter("%H:%M", tz=timezone)
    )

    fan_ax.set_xlabel("Time (Taipei)")
    fan_ax.grid(alpha=0.2)

    # 直接輸出至記憶體，不產生額外圖片檔案
    buffer = BytesIO()
    fig.savefig(buffer, format="png", dpi=150)
    buffer.seek(0)

    return buffer
