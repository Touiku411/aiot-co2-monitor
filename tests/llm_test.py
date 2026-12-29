import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import time

from datetime import datetime
from src.sensor import SensorData
from src.llm import AirQualityLLM
def main():

    llm = AirQualityLLM()

    data = SensorData(
        timestamp=datetime.now().isoformat(),
        co2=2461,
        temperature=28.5,
        humidity=55.1
    )

    print("[LLM] 開始分析...")

    start = time.monotonic()

    result = llm.analyze(
        data,
        fan_on=True
    )

    elapsed = time.monotonic() - start

    print("\n===== AI 空氣品質分析 =====")

    print(result)

    print(f"\n推理耗時：{elapsed:.2f} 秒")


if __name__ == "__main__":
    main()

