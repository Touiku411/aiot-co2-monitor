import os
import sys
import time
import math

from collections import deque
from statistics import median

from .config import (
    BASE_DIR,
    BASELINE_MIN,
    BASELINE_MAX,
    BASELINE_WARN,
)


def collect_baseline(sensor):

    samples = deque()

    start = time.monotonic()

    settle_seconds = 60
    window_seconds = 60
    timeout_seconds = 240

    print("[CALIBRATION] 等待感測器穩定")

    while time.monotonic() - start < timeout_seconds:

        data = sensor.read()

        if data is not None:

            now = time.monotonic()
            elapsed = now - start

            co2 = float(data.co2)

            print(
                f"[CALIBRATION] {co2:.0f} ppm | "
                f"{elapsed:.0f} 秒"
            )

            if not math.isfinite(co2) or co2 <= 0:
                samples.clear()

            elif elapsed >= settle_seconds:

                # 感測器中斷時重新累積
                if samples and now - samples[-1][0] > 15:
                    samples.clear()

                samples.append((now, co2))

                # 保留最近 60 秒資料
                while samples and now - samples[0][0] > window_seconds:
                    samples.popleft()

                if len(samples) >= 12:

                    span = samples[-1][0] - samples[0][0]

                    values = [value for _, value in samples]

                    spread = max(values) - min(values)

                    # 確認資料足夠且濃度穩定
                    if span >= 55 and spread <= 100:

                        return math.ceil(median(values))

        time.sleep(1)

    raise TimeoutError("校正逾時，未取得穩定資料")


def notify_baseline(title, message):

    import requests

    from .notifier import DiscordNotifier

    notifier = DiscordNotifier()

    if not notifier.webhook_url:
        return False

    try:

        response = requests.post(
            notifier.webhook_url,
            json={
                "embeds": [
                    {
                        "title": title,
                        "description": message,
                        "color": 0xF39C12,
                    }
                ]
            },
            timeout=10,
        )

        response.raise_for_status()

        print("[DISCORD] 校正提醒已發送")

        return True

    except requests.RequestException:

        print("[DISCORD] 校正提醒發送失敗")

        return False


def main():

    from .sensor import CO2Sensor

    print("===== 環境基準校正 =====")

    input(
        "請將 SCD40 放在箱外進氣環境，"
        "完成後按 Enter："
    )

    sensor = CO2Sensor()

    try:

        baseline = collect_baseline(sensor)

    except (OSError, RuntimeError, ValueError) as exc:

        print(f"[CALIBRATION] 校正失敗：{exc}")

        return 1

    finally:

        sensor.close()

    print(f"[CALIBRATION] 基準濃度：{baseline} ppm")

    # 拒絕超出校正範圍的環境
    if not BASELINE_MIN <= baseline <= BASELINE_MAX:

        message = (
            f"目前基準濃度為 {baseline} ppm，"
            f"超出原型校正範圍 "
            f"{BASELINE_MIN}～{BASELINE_MAX} ppm。\n"
            "本次自動校正未通過，請檢查進氣環境後重新校正。"
        )

        print(message)

        notify_baseline(
            "⚠️ 環境基準校正失敗",
            message,
        )

        return 1

    # 基準偏高，但仍在允許範圍
    if baseline > BASELINE_WARN:

        notify_baseline(
            "⚠️ 環境基準濃度偏高",
            f"目前基準濃度為 {baseline} ppm，"
            "仍在原型校正允許範圍內。",
        )

    high = baseline + 400
    low = baseline + 100

    print("\n===== 校正結果 =====")
    print(f"環境基準：{baseline} ppm")
    print(f"啟動門檻：{high} ppm")
    print(f"停止門檻：{low} ppm")
    print(f"提前排風最低濃度：{high - 100} ppm")

    input(
        "\n請將 SCD40 放回實驗箱內，"
        "完成後按 Enter 啟動監控："
    )

    env = os.environ.copy()

    env["AIOT_CO2_BASELINE"] = str(baseline)

    # 以校正後的環境變數啟動主程式
    os.execve(
        sys.executable,
        [
            sys.executable,
            str(BASE_DIR / "main.py"),
            *sys.argv[1:],
        ],
        env,
    )


if __name__ == "__main__":

    raise SystemExit(main())