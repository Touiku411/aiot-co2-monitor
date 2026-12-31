import requests

from .config import (
    OLLAMA_URL,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
    CO2_HIGH,
    CO2_LOW,
    CONTROL_DELAY,
)


def ask_air_quality(question, data):

    latest = data["latest"]
    fan = "運轉中" if latest["fan_on"] else "停止"

    system = """
你是智慧室內空氣品質監控助手。

規則：
1. 使用繁體中文回答。
2. 根據提供的感測資料回答，不得捏造數據。
3. 回答控制在150字以內。
4. 不得修改風扇狀態或宣稱已操作設備。
5. 降低CO2應以引入室外新鮮空氣為主。
6. 不回答與本監控系統及空氣品質無關的問題。
7. CO2控制門檻不代表健康安全標準。
"""

    prompt = f"""
資料模式：{"模擬資料" if data.get("demo") else "實際感測"}
感測時間：{latest["timestamp"]}
CO2濃度：{latest["co2"]} ppm
溫度：{latest["temperature"]} °C
濕度：{latest["humidity"]} %
風扇狀態：{fan}

系統控制規則：
連續 {CONTROL_DELAY} 秒達到或高於 {CO2_HIGH} ppm 啟動風扇。
連續 {CONTROL_DELAY} 秒低於或等於 {CO2_LOW} ppm 關閉風扇。
系統也可能依據趨勢預測提前啟動風扇。

使用者問題：
{question}
"""

    payload = {
        "model": OLLAMA_MODEL,
        "system": system,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "10m",
        "options": {
            "temperature": 0.2,
            "num_predict": 256,
            "num_ctx": 2048,
        },
    }

    response = requests.post(
        f"{OLLAMA_URL}/api/generate",
        json=payload,
        timeout=OLLAMA_TIMEOUT,
    )

    response.raise_for_status()

    return response.json()["response"].strip()
