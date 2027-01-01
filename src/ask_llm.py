import requests

from .config import (
    OLLAMA_URL,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
)


def control_advice(data):

    latest = data["latest"]
    config = data["config"]

    co2 = latest["co2"]
    high = config["co2_high"]
    low = config["co2_low"]
    delay = config["control_delay"]
    fan_on = latest["fan_on"]

    # 風扇運轉中
    if fan_on:

        if co2 <= low:

            return (
                f"目前 CO₂ 為 {co2:.0f} ppm，"
                f"已達停止門檻 {low} ppm。"
                f"若持續符合條件 {delay} 秒，"
                "系統將停止風扇。"
            )

        return (
            f"目前 CO₂ 為 {co2:.0f} ppm，"
            f"尚未達停止門檻 {low} ppm，"
            "目前維持風扇運轉。"
        )

    # 風扇停止，已達啟動門檻
    if co2 >= high:

        return (
            f"目前 CO₂ 為 {co2:.0f} ppm，"
            f"已達啟動門檻 {high} ppm。"
            f"若持續符合條件 {delay} 秒，"
            "系統將啟動風扇。"
        )

    # 風扇停止，低於停止門檻
    if co2 <= low:

        return (
            f"目前 CO₂ 為 {co2:.0f} ppm，"
            f"低於或等於停止門檻 {low} ppm，"
            "依目前控制規則無須啟動風扇。"
        )

    # 位於雙門檻之間
    return (
        f"目前 CO₂ 為 {co2:.0f} ppm，"
        f"介於 {low} 至 {high} ppm 之間。"
        "尚未達一般啟動條件，"
        "系統將持續監控濃度，達啟動門檻並持續符合設定時間後才啟動。"
    )


def is_control_question(question):

    question = "".join(question.split())

    keywords = [
        "目前建議",
        "現在建議",
        "要開風扇",
        "要關風扇",
        "要不要開風扇",
        "要不要關風扇",
        "風扇應該啟動",
        "風扇應該停止",
        "是否需要排風",
        "是否需要換氣",
    ]

    return any(
        keyword in question
        for keyword in keywords
    )


def ask_air_quality(question, data):

    latest = data["latest"]
    config = data["config"]

    advice = control_advice(data)

    high = config["co2_high"]
    low = config["co2_low"]
    delay = config["control_delay"]

    baseline = config.get("baseline_co2")

    baseline_text = (
        f"{baseline} ppm"
        if baseline is not None
        else "未進行環境基準校正"
    )

    mode = (
        "自適應控制"
        if config.get("adaptive_enabled")
        else "固定門檻控制"
    )

    fan_status = (
        "運轉中"
        if latest["fan_on"]
        else "停止"
    )

    system = """
你是 Raspberry Pi 上的智慧環境監控助手。

你的任務是解釋系統提供的感測資料，
並提供合理的環境改善建議。

重要規則：

1. 使用繁體中文回答。
2. 只能使用提供的感測資料，不得捏造數字。
3. 回答不超過150字。
4. 必須採用程式提供的控制判定。
5. 不得自行重新比較控制門檻。
6. 不得推翻程式的控制判定。
7. 不得聲稱已操作風扇或其他設備。
8. 不得自行預測風扇啟停時間。
9. 一般空氣清淨機不能直接有效移除CO2。
10. 控制門檻是原型實驗參數，
    並非人體健康安全標準。
11. 不得將低於控制門檻描述為絕對安全。
12. 若資料不足，應明確說明。
13. 不回答與本系統及環境監控無關的問題。
"""

    prompt = f"""
資料模式：
{"模擬資料" if data.get("demo") else "實際感測"}

感測時間：{latest["timestamp"]}

目前感測資料：
CO₂：{latest["co2"]} ppm
溫度：{latest["temperature"]} °C
濕度：{latest["humidity"]} %
風扇狀態：{fan_status}

控制設定：
控制模式：{mode}
環境基準：{baseline_text}
啟動門檻：{high} ppm
停止門檻：{low} ppm
控制延遲：{delay} 秒

Python 已完成的控制判定：
{advice}

上述控制判定為系統計算結果。
不得自行更改或推翻。

使用者問題：
{question}

請根據上述資料回答。
"""

    payload = {
        "model": OLLAMA_MODEL,
        "system": system,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "10m",
        "options": {
            "temperature": 0.1,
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