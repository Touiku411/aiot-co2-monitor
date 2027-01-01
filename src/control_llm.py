import json
import requests

from .config import (
    OLLAMA_URL,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
)


def parse_control(command):
    normalized = "".join(command.split()).strip("。！!")

    auto_commands = {
        "恢復自動換氣",
        "恢復自動控制",
        "恢復風扇自動控制",
        "切換自動換氣",
        "切換自動模式",
        "風扇恢復自動",
        "幫我恢復自動換氣",
    }

    if normalized in auto_commands:
        return {
            "device": "fan",
            "action": "auto",
            "minutes": 5,
        }

    system = """
你是智慧居家設備指令解析助手。

你的任務是將使用者的自然語言轉換成設備控制參數。
你不能直接操作任何設備。

設備代號：
- fan：風扇、排風扇、排風、換氣
- air_conditioner：冷氣、空調
- heater：暖氣
- dehumidifier：除濕機

特別注意：
- 換氣與冷氣是不同設備。
- 自動換氣是指 fan 的 auto 模式。
- 恢復自動換氣不能解析成 air_conditioner。

操作代號：
- on：開啟
- off：關閉
- auto：恢復自動控制

規則：
1. 控制時間使用分鐘，必須介於1至30分鐘。
2. 若未指定時間，預設為5分鐘。
3. 恢復自動控制時，minutes 固定為5。
4. 不得將冷氣、暖氣或其他設備替換成風扇。
5. 若需求不明確、包含多個操作或不是控制指令，
   status 必須為 clarify。
6. 不得自行捏造控制需求。
7. 只輸出合法 JSON，不包含其他文字。

有效指令範例：

使用者：幫我開風扇十分鐘
輸出：
{"status":"ready","device":"fan","action":"on","minutes":10}

使用者：暫時關閉風扇
輸出：
{"status":"ready","device":"fan","action":"off","minutes":5}

使用者：恢復自動換氣
輸出：
{"status":"ready","device":"fan","action":"auto","minutes":5}

使用者：幫我開冷氣
輸出：
{"status":"ready","device":"air_conditioner","action":"on","minutes":5}

使用者：現在空氣怎麼樣
輸出：
{"status":"clarify"}
"""

    response = requests.post(
        f"{OLLAMA_URL}/api/generate",
        json={
            "model": OLLAMA_MODEL,
            "system": system,
            "prompt": command,
            "stream": False,
            "format": "json",
            "keep_alive": "10m",
            "options": {
                "temperature": 0,
                "num_predict": 128,
                "num_ctx": 2048,
            },
        },
        timeout=OLLAMA_TIMEOUT,
    )

    response.raise_for_status()

    raw = response.json()["response"].strip()

    print("[AI CONTROL] 原始輸出：", raw)

    result = json.loads(raw)

    # Python 參數驗證
    if not isinstance(result, dict):
        raise ValueError("無效的 AI 輸出")

    if result.get("status") != "ready":
        raise ValueError("請明確描述要控制的設備及操作")

    device = result.get("device")
    action = result.get("action")
    minutes = result.get("minutes")

    if device not in (
        "fan",
        "air_conditioner",
        "heater",
        "dehumidifier",
    ):
        raise ValueError("未知設備")

    if action not in ("on", "off", "auto"):
        raise ValueError("不支援的操作")

    if type(minutes) is not int or not 1 <= minutes <= 30:
        raise ValueError("控制時間必須介於1至30分鐘")

    if device != "fan":
        raise ValueError("此設備尚未連接，無法操作")

    return {
        "device": device,
        "action": action,
        "minutes": minutes,
    }
