
import requests

from .config import (
    OLLAMA_URL,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
    OLLAMA_MAX_TOKENS,
    CO2_HIGH,
    CO2_LOW
)


class AirQualityLLM:

    def __init__(self):
        self.url = f"{OLLAMA_URL}/api/generate"
        self.model = OLLAMA_MODEL

    def classify(self, co2):
        if co2 >= 2000:
            return "CO2濃度過高"
        elif co2 >= CO2_HIGH:
            return "CO2濃度偏高"
        elif co2 > CO2_LOW:
            return "CO2濃度介於控制門檻之間"
        else:
            return "CO2濃度低於或等於停止門檻"

    def analyze(self, data, fan_on):

        quality = self.classify(data.co2)

        status = "運轉中" if fan_on else "停止"

        system = """
你是室內空氣品質監控助手。
使用繁體中文回答。

規則：
1. 直接使用提供的空氣品質判定。
2. 不得修改或推測風扇控制狀態。
3. 不得預測風扇何時停止或啟動。
4. 降低CO2應以引入室外新鮮空氣為主。
5. 不得建議使用一般空氣清淨機降低CO2。
6. 不得捏造數據。
7. 回答簡潔，不超過80字。
"""

        prompt = f"""
CO2濃度：{data.co2} ppm
溫度：{data.temperature:.1f} °C
濕度：{data.humidity:.1f} %
空氣品質判定：{quality}
風扇目前狀態：{status}

請依照以下格式回答：

空氣品質：
設備狀態：
改善建議：
"""

        payload = {
            "model": self.model,
            "system": system,
            "prompt": prompt,
            "stream": False,
            "keep_alive": "10m",
            "options": {
                "temperature": 0.1,
                "num_predict": OLLAMA_MAX_TOKENS,
                "num_ctx": 2048
            }
        }

        try:
            response = requests.post(
                self.url,
                json=payload,
                timeout=OLLAMA_TIMEOUT
            )

            response.raise_for_status()

            result = response.json()

            return result["response"].strip()

        except (
            requests.RequestException,
            ValueError,
            KeyError
        ) as e:
            print(f"[LLM] 分析失敗：{e}")
            return None

