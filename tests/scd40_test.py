import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import time
import board
import adafruit_scd4x
import csv
from datetime import datetime
from pathlib import Path
from src.config import LOG_DIR

i2c = board.I2C()
sensor = adafruit_scd4x.SCD4X(i2c)

sensor.stop_periodic_measurement()
sensor.start_periodic_measurement()

print("等待感測器資料，第一次約需 5 秒……")

directory = Path(LOG_DIR)
directory.mkdir(parents=True, exist_ok=True)

filename = directory / datetime.now().strftime(
    "co2_%Y%m%d_%H%M%S.csv"
)

file = open(filename, "w", newline="", encoding="utf-8")
writer = csv.writer(file)
writer.writerow(["時間", "CO2_ppm", "溫度_C", "濕度_%"])
file.flush()

print(f"資料儲存至：{filename}")


try:
    while True:
        if sensor.data_ready:
            now = datetime.now().isoformat(timespec="seconds")
            co2 = sensor.CO2
            temperature = sensor.temperature
            humidity = sensor.relative_humidity

            writer.writerow([now, co2, temperature, humidity])
            file.flush()

            print(
                f"{now} | CO₂：{co2} ppm | "
                f"溫度：{temperature:.1f} °C | "
                f"濕度：{humidity:.1f} %"
            )

        time.sleep(1)

except KeyboardInterrupt:
    print("\n停止紀錄")

finally:
    file.close()
    try:
        sensor.stop_periodic_measurement()
    finally:
        i2c.deinit()
