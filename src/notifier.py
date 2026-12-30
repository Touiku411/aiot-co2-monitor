
import os
import requests

from pathlib import Path
from dotenv import load_dotenv
from .config import CO2_HIGH


class DiscordNotifier:

    def __init__(self):
        env_path = Path(__file__).resolve().parent.parent / ".env"
        load_dotenv(env_path)

        self.webhook_url = os.getenv("DISCORD_WEBHOOK_URL")

        if self.webhook_url:
            print("[DISCORD] 初始化完成")
        else:
            print("[DISCORD] 未設定 Webhook URL")

    def send(self, data, fan_on, event, analysis=None, prediction=None):

        if not self.webhook_url:
            return False

        if event == "FAN_ON":
            title = "⚠️ CO₂ 濃度過高 — 自動換氣啟動"
            color = 0xE74C3C

        elif event == "FAN_PREDICTED_ON":
            title = "📈 CO₂ 趨勢預警 — 提前啟動換氣"
            color = 0xF39C12

        elif event == "FAN_OFF":
            title = "✅ CO₂ 達到停止門檻 — 自動換氣停止"
            color = 0x2ECC71

        else:
            title = "📊 空氣品質監控報告"
            color = 0x3498DB

        status = "🟢 運轉中" if fan_on else "⚫ 已停止"

        payload = {
            "username": "AIoT 空氣品質監控",
            "allowed_mentions": {
                "parse": []
            },
            "embeds": [
                {
                    "title": title,
                    "color": color,
                    "fields": [
                        {
                            "name": "CO₂ 濃度",
                            "value": f"{data.co2} ppm",
                            "inline": True
                        },
                        {
                            "name": "風扇狀態",
                            "value": status,
                            "inline": True
                        },
                        {
                            "name": "溫度",
                            "value": f"{data.temperature:.1f} °C",
                            "inline": True
                        },
                        {
                            "name": "濕度",
                            "value": f"{data.humidity:.1f} %",
                            "inline": True
                        },
                        {
                            "name": "🤖 AI 空氣品質分析",
                            "value": (
                                analysis or "暫時無法取得 AI 分析"
                            )[:1024],
                            "inline": False
                        },
                        {
                            "name": "感測時間",
                            "value": data.timestamp,
                            "inline": False
                        }
                    ],
                    "footer": {
                        "text": "Raspberry Pi 5 | SCD40 | Ollama"
                    }
                }
            ]
        }

        if prediction is not None and prediction.minutes_to_high is not None:
            payload["embeds"][0]["fields"].insert(
                4,
                {
                    "name": "📈 啟動前趨勢預測",
                    "value": (
                        f"上升速率：{prediction.slope_ppm_min:.1f} ppm/min\n"
                        f"預估達到 {CO2_HIGH} ppm："
                        f"{prediction.minutes_to_high:.2f} 分鐘\n"
                        f"R²：{prediction.r_squared:.2f}（{prediction.sample_count} 筆）\n"
                        "以啟動前趨勢估計，並非換氣後的實際結果。"
                    ),
                    "inline": False,
                }
            )

        try:
            response = requests.post(
                self.webhook_url,
                json=payload,
                timeout=10
            )

            response.raise_for_status()

            print("[DISCORD] 通知發送成功")
            return True

        except requests.RequestException as e:
            # 避免例外訊息洩漏 Webhook URL
            print(f"[DISCORD] 發送失敗：{type(e).__name__}")
            return False
