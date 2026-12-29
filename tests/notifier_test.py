import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datetime import datetime

from src.sensor import SensorData
from src.notifier import DiscordNotifier


def main():

    notifier = DiscordNotifier()

    data = SensorData(
        timestamp=datetime.now().isoformat(
            timespec="seconds"
        ),
        co2=3870,
        temperature=24.2,
        humidity=61.1
    )

    analysis = (
        "空氣品質：CO2濃度過高\n"
        "設備狀態：運轉中\n"
        "改善建議：引入室外新鮮空氣。"
    )

    notifier.send(
        data=data,
        fan_on=True,
        event="TEST",
        analysis=analysis
    )


if __name__ == "__main__":
    main()

