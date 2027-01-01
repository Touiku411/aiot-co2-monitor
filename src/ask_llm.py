import json
import math
import requests

from .config import OLLAMA_URL, OLLAMA_MODEL, OLLAMA_TIMEOUT

# 居家舒適參考範圍（非安全標準）
TEMP_MIN = 20.0
TEMP_MAX = 26.0
HUMIDITY_MIN = 40.0
HUMIDITY_MAX = 60.0

DEVICE_NAMES = {
    "fan": "排風扇",
    "air_conditioner": "冷氣",
    "heater": "暖氣",
    "dehumidifier": "除濕機",
}

TOPIC_NAMES = {
    "co2": "CO₂ 與換氣",
    "temperature": "溫度",
    "humidity": "濕度",
    "devices": "設備狀態",
}

MODE_NAMES = {
    "auto": "自動控制",
    "manual_on": "手動開啟",
    "manual_off": "手動關閉",
}


def _device_rows(data):

    return {
        row["id"]: row
        for row in (data.get("devices") or [])
        if isinstance(row, dict)
        and row.get("id") in DEVICE_NAMES
    }


def _device_state(rows, device):

    row = rows.get(device)

    if not row:
        return "尚無設備資料"

    if not row.get("available"):
        return "尚未連接"

    state = (
        "開啟" if row.get("is_on") is True
        else "關閉" if row.get("is_on") is False
        else "狀態未知"
    )

    source = (
        "模擬"
        if row.get("source") == "simulated"
        else "已連接"
    )

    return f"{source} · {state}"


def _equipment_note(rows, device):

    row = rows.get(device)
    name = DEVICE_NAMES[device]

    if row and row.get("available"):
        return f"{name}：{_device_state(rows, device)}。"

    if not row:
        return f"{name}的連接狀態未知，請自行確認。"

    return f"{name}目前尚未接入可控設備，請自行操作。"


def _readings(data):

    latest = data.get("latest")

    if not latest or not data.get("fresh"):
        raise ValueError("目前沒有有效的即時感測資料。")

    values = tuple(
        float(latest[key])
        for key in ("co2", "temperature", "humidity")
    )

    co2, temperature, humidity = values

    if (
        not all(math.isfinite(value) for value in values)
        or co2 <= 0
        or not 0 <= humidity <= 100
    ):
        raise ValueError("感測資料不完整或無效。")

    return co2, temperature, humidity


def environment_assessment(data):

    co2, temperature, humidity = _readings(data)

    config = data["config"]

    high = float(config["co2_high"])
    low = float(config["co2_low"])
    delay = int(config["control_delay"])

    if (
        not math.isfinite(high)
        or not math.isfinite(low)
        or high <= low
        or delay < 0
    ):
        raise ValueError("CO₂ 控制參數無效。")

    control = data.get("control") or {}
    mode = control.get("mode")

    rows = _device_rows(data)

    fan_row = rows.get("fan") or {}
    fan_on = fan_row.get("is_on")

    if type(fan_on) is not bool:
        fan_on = data["latest"].get("fan_on")

    fan_text = (
        "開啟" if fan_on is True
        else "關閉" if fan_on is False
        else "未知"
    )

    mode_text = MODE_NAMES.get(
        mode,
        "控制模式未知"
    )

    remaining = control.get("remaining_seconds")

    if (
        mode in ("manual_on", "manual_off")
        and isinstance(remaining, (int, float))
        and math.isfinite(remaining)
    ):
        mode_text += (
            f"（剩餘約 "
            f"{math.ceil(max(0, remaining))} 秒）"
        )

    if control.get("pending"):
        mode_text += "；有待處理指令"

    # CO₂ 濃度分析
    if co2 >= high:

        co2_level = (
            f"已達啟動門檻 {high:.0f} ppm，"
            "建議引入室外新鮮空氣。"
        )

    elif co2 <= low:

        co2_level = (
            f"已達停止門檻 {low:.0f} ppm，"
            "暫無因濃度啟動排風的需求。"
        )

    else:

        co2_level = (
            "介於啟動與停止門檻之間，"
            "持續觀察。"
        )

    # 風扇控制分析
    if mode == "manual_on":

        fan_rule = (
            "目前手動開啟；"
            "期限結束才恢復自動控制，"
            "並非達停止門檻立即關閉。"
        )

    elif mode == "manual_off":

        fan_rule = (
            "已達啟動門檻；"
            "下一筆符合條件的有效取樣會解除手動關閉，"
            "再由自動規則判斷。"
            if co2 >= high
            else
            "目前手動關閉；"
            "到期或濃度達啟動門檻時恢復自動控制。"
        )

    elif mode == "auto":

        if fan_on is True and co2 <= low:

            fan_rule = (
                f"若連續符合停止條件 {delay} 秒，"
                "系統將停止風扇。"
            )

        elif fan_on is False and co2 >= high:

            fan_rule = (
                f"若連續符合啟動條件 {delay} 秒，"
                "系統將啟動風扇。"
            )

        elif fan_on is True:

            fan_rule = (
                "目前維持運轉，"
                "未符合自動停止條件。"
            )

        elif fan_on is False:

            fan_rule = (
                "目前維持停止，"
                "未符合自動啟動條件。"
            )

        else:

            fan_rule = "目前無法確認風扇控制狀態。"

    else:

        fan_rule = (
            "目前無法取得自動或手動控制模式，"
            "不推測風扇動作。"
        )

    co2_advice = (
        f"CO₂ {co2:.0f} ppm，"
        f"{co2_level}\n{fan_rule}"
    )

    # 溫度分析
    if temperature < TEMP_MIN:

        temp_advice = (
            "低於舒適參考範圍，"
            "可考慮保暖或使用暖氣。"
        )

        temp_advice += _equipment_note(
            rows, "heater"
        )

    elif temperature > TEMP_MAX:

        temp_advice = (
            "高於舒適參考範圍，"
            "可考慮開啟冷氣。"
        )

        temp_advice += _equipment_note(
            rows, "air_conditioner"
        )

    else:

        temp_advice = (
            "位於舒適參考範圍，"
            "暫無明顯冷暖氣需求。"
        )

    temp_advice = (
        f"目前 {temperature:.1f}°C，"
        f"{temp_advice}"
    )

    # 濕度分析
    if humidity > HUMIDITY_MAX:

        humidity_advice = (
            "高於舒適參考範圍，"
            "可考慮除濕。"
        )

        humidity_advice += _equipment_note(
            rows, "dehumidifier"
        )

        humidity_advice += (
            "缺少室外濕度資料，"
            "不能保證換氣可降濕。"
        )

    elif humidity < HUMIDITY_MIN:

        humidity_advice = (
            "低於舒適參考範圍，"
            "可考慮適度加濕或減少不必要的除濕。"
        )

    else:

        humidity_advice = (
            "位於舒適參考範圍，"
            "暫無明顯除濕或加濕需求。"
        )

    humidity_advice = (
        f"目前 {humidity:.1f}% RH，"
        f"{humidity_advice}"
    )

    # 設備狀態分析
    device_advice = "\n".join(
        f"{name}：{_device_state(rows, key)}"
        for key, name in DEVICE_NAMES.items()
    )

    return {
        "co2": co2,
        "temperature": temperature,
        "humidity": humidity,
        "fan_text": fan_text,
        "mode_text": mode_text,
        "high": high,
        "low": low,
        "advice": {
            "co2": co2_advice,
            "temperature": temp_advice,
            "humidity": humidity_advice,
            "devices": device_advice,
        },
    }


def _rule_topics(question):

    text = "".join(question.lower().split())

    if any(word in text for word in (
        "目前建議",
        "現在建議",
        "整體",
        "回家",
        "哪些設備",
        "環境如何",
        "環境狀況",
        "空氣品質",
        "綜合",
    )):

        return [
            "co2",
            "temperature",
            "humidity",
            "devices",
        ]

    keywords = {
        "co2": (
            "co2", "co₂", "二氧化碳",
            "風扇", "換氣", "排風", "通風",
        ),
        "temperature": (
            "溫度", "冷氣", "暖氣",
            "冷暖", "太熱", "太冷", "空調",
        ),
        "humidity": (
            "濕度", "除濕", "潮濕",
            "乾燥", "加濕", "相對濕度",
        ),
        "devices": (
            "設備狀態", "已連接", "未連接",
            "控制模式", "剩餘時間",
        ),
    }

    return [
        topic
        for topic, words in keywords.items()
        if any(word in text for word in words)
    ]


def _llm_topics(question):

    system = """
你是智慧居家環境的問題分類器，不是設備控制器。

只輸出 JSON 物件，欄位 topics 必須是字串陣列。

可用代號：

co2 = CO₂、換氣、風扇控制
temperature = 溫度、冷氣、暖氣
humidity = 濕度、除濕
devices = 設備連線及控制狀態
all = 一般居家環境建議或返家前的整體調整
unrelated = 與居家環境無關

可以選擇多個相關代號，
但 all 與 unrelated 必須單獨選用。

例如：
{"topics": ["co2", "humidity"]}

不得回答問題、產生數值、控制設備或輸出其他文字。
"""

    response = requests.post(
        f"{OLLAMA_URL}/api/generate",
        json={
            "model": OLLAMA_MODEL,
            "system": system,
            "prompt": question,
            "stream": False,
            "format": "json",
            "keep_alive": "10m",
            "options": {
                "temperature": 0,
                "num_predict": 100,
                "num_ctx": 2048,
            },
        },
        timeout=OLLAMA_TIMEOUT,
    )

    response.raise_for_status()

    result = json.loads(
        response.json()["response"]
    )

    if not isinstance(result, dict):
        raise ValueError("無效的 AI 分類結果")

    topics = result.get("topics")

    allowed = set(TOPIC_NAMES) | {
        "all",
        "unrelated",
    }

    if (
        type(topics) is not list
        or not topics
        or any(
            not isinstance(item, str)
            or item not in allowed
            for item in topics
        )
    ):
        raise ValueError("無效的 AI 分類結果")

    if "all" in topics or "unrelated" in topics:

        if len(topics) != 1:
            raise ValueError("無效的 AI 分類結果")

    return list(dict.fromkeys(topics))


def answer_environment(question, data):

    if (
        not isinstance(question, str)
        or not 1 <= len(question.strip()) <= 300
    ):
        raise ValueError("問題必須介於1至300字。")

    summary = environment_assessment(data)

    topics = _rule_topics(question)

    source = "Python 規則判定"

    # 無法由關鍵字判斷時，交由 Ollama 辨識
    if not topics:

        try:

            topics = _llm_topics(question)

            source = "Ollama 意圖辨識＋Python 判定"

        except (
            requests.RequestException,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ):

            topics = ["all"]

            source = "規則備援（AI 無法辨識）"

    if topics == ["unrelated"]:

        answer = (
            "目前只能提供居家環境、換氣、"
            "冷暖及濕度相關建議。"
        )

    else:

        if topics == ["all"]:
            topics = list(TOPIC_NAMES)

        parts = [
            f"**{TOPIC_NAMES[topic]}**\n"
            f"{summary['advice'][topic]}"
            for topic in topics
        ]

        text = "".join(
            question.lower().split()
        )

        if "冷氣" in text and any(
            word in text
            for word in (
                "co2", "co₂", "二氧化碳", "換氣"
            )
        ):

            parts.append(
                "一般循環式冷氣不能代替引入室外空氣的換氣。"
            )

        if "回家" in text:

            parts.append(
                "上述建議依目前量測，"
                "不能保證返家時環境仍相同。"
            )

        answer = "\n\n".join(parts)

    return {
        "answer": answer,
        "source": source,
        "summary": summary,
    }


# 相容舊版函式
def control_advice(data):

    return environment_assessment(data)["advice"]["co2"]


def is_control_question(question):

    return _rule_topics(question) == ["co2"]


def ask_air_quality(question, data):

    return answer_environment(question, data)["answer"]
