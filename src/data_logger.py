
import csv

from pathlib import Path
from datetime import datetime
from .config import LOG_DIR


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
            "趨勢取樣時間_s"
        ])

        self.file.flush()

        print(f"[LOG] 儲存至：{self.path}")

    def write(self, data, fan_on, event=None, prediction=None):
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
            f"{prediction.span_seconds:.1f}" if prediction is not None else ""
        ])

        self.file.flush()

    def close(self):
        self.file.close()
        print("[LOG] 紀錄已關閉")

