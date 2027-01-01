
import csv

from pathlib import Path
from datetime import datetime
from .config import LOG_DIR, BASELINE_CO2, CO2_HIGH, CO2_LOW


class DataLogger:

    def __init__(self):
        directory = Path(LOG_DIR)
        directory.mkdir(parents=True, exist_ok=True)

        filename = datetime.now().strftime(
            "co2_%Y%m%d_%H%M%S.csv"
        )

        self.path = directory / filename

        self.file = open(
            self.path,
            "w",
            newline="",
            encoding="utf-8"
        )

        self.writer = csv.writer(self.file)

        self.writer.writerow([
            "時間",
            "CO2_ppm",
            "溫度_C",
            "濕度_%",
            "風扇狀態",
            "事件",
            "CO2趨勢_ppm_min",
            "預測到達高門檻_min",
            "趨勢R2",
            "趨勢取樣數",
            "趨勢取樣時間_s",
            "換氣事件", "換氣判定", "換氣觀察時間_s", "換氣起始CO2_ppm",
            "換氣CO2變化_ppm", "換氣前速率_ppm_min", "換氣前R2",
            "換氣後速率_ppm_min", "換氣後R2", "換氣後取樣數",
            "換氣後取樣時間_s", "預測到達低門檻_min", "本輪已提醒",
            "換氣資料曾中斷"
            "環境基準_ppm",
            "啟動門檻_ppm",
            "停止門檻_ppm",
        ])

        self.file.flush()

        print(f"[LOG] 儲存至：{self.path}")

    def write(self, data, fan_on, event=None, prediction=None, *,
              ventilation=None, ventilation_event=None):
        # Completed-cycle assessment belongs only on the stop row, not future OFF rows.
        a = ventilation if ventilation is not None and (ventilation.active or event == "FAN_OFF") else None
        def fmt(name, digits=2):
            value = getattr(a, name, None)
            return f"{value:.{digits}f}" if value is not None else ""
        eta = prediction.minutes_to_high if prediction is not None else None
        self.writer.writerow([
            data.timestamp,
            data.co2,
            data.temperature,
            data.humidity,
            "ON" if fan_on else "OFF",
            event or "",
            f"{prediction.slope_ppm_min:.2f}" if prediction is not None else "",
            f"{eta:.2f}" if eta is not None else "",
            f"{prediction.r_squared:.3f}" if prediction is not None else "",
            prediction.sample_count if prediction is not None else "",
            f"{prediction.span_seconds:.1f}" if prediction is not None else "",
            ventilation_event or "",
            a.status if a else "", fmt("duration_seconds", 1), fmt("start_co2", 0),
            fmt("change_ppm", 0), fmt("before_slope"), fmt("before_r2", 3),
            fmt("after_slope"), fmt("after_r2", 3), a.sample_count if a else "",
            fmt("span_seconds", 1), fmt("minutes_to_low"),
            int(a.alerted) if a else "", int(a.interrupted) if a else "",
            BASELINE_CO2,
            CO2_HIGH,
            CO2_LOW,
        ])

        self.file.flush()

    def close(self):
        self.file.close()
        print("[LOG] 紀錄已關閉")

