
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
            "風扇狀態"
        ])

        self.file.flush()

        print(f"[LOG] 儲存至：{self.path}")

    def write(self, data, fan_on):
        self.writer.writerow([
            data.timestamp,
            data.co2,
            data.temperature,
            data.humidity,
            "ON" if fan_on else "OFF"
        ])

        self.file.flush()

    def close(self):
        self.file.close()
        print("[LOG] 紀錄已關閉")

