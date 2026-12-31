import json
import requests

from .config import (
    OLLAMA_URL,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
)
from .knowledge import (
    retrieve_knowledge,
    validate_knowledge,
)

from .scene_config import validate_scene


def generate_scene(description):
    entry, question = retrieve_knowledge(description)

    if entry is None:
        return {
            "status": "clarify",
            "question": question,
        }
    system = """
    你是智慧環境控制策略生成助手。
    
    根據使用者描述的環境及控制目標，
    產生適合的 CO2 監測與排風控制策略。
    
    設備能力：
    - SCD40：監測 CO2、溫度、濕度。
    - 風扇：提供換氣控制。
    - 線性迴歸：預測 CO2 變化趨勢。
    - 無法直接控制溫度與濕度。
    
    參數限制：
    - co2_high：450~2000 ppm。
    - co2_low：400~1950 ppm。
    - control_delay：0~300 秒。
    - prediction_window_seconds：120~600 秒。
    - prediction_lead_ppm：10~1000 ppm。
    - prediction_enabled：true 或 false。
    
    控制規則：
    1. 啟動門檻至少比停止門檻高 50 ppm。
    2. 快速反應可採用較短的控制延遲。
    3. 穩定控制可採用適當的遲滯區間及延遲。
    4. 根據使用者需求決定是否啟用趨勢預測。
    5. 不得捏造人體或生物的適宜 CO2 濃度。
    6. 缺乏可靠目標範圍時，要求使用者補充資訊。
    7. 不得將硬體量測上限當作推薦控制門檻。
    8. 參數與設定理由必須一致。
    9. 所有設定僅供原型控制實驗。
    
    資訊充足時輸出 JSON：
    - status：propose
    - name：場景名稱
    - co2_high：啟動門檻
    - co2_low：停止門檻
    - control_delay：控制延遲
    - prediction_enabled：是否啟用預測
    - prediction_window_seconds：預測窗口
    - prediction_lead_ppm：提前排風距離
    - reason：具體設定理由
    
    資訊不足時輸出 JSON：
    - status：clarify
    - question：需要補充的資訊
    
    只輸出合法 JSON，文字使用繁體中文。
    """
    system += f"""

    已檢索到的場景知識：

    {json.dumps(entry, ensure_ascii=False, indent=2)}
    
    額外規則：
    
    1. 必須根據上述知識產生控制策略。
    2. 參數必須符合 limits 內的限制。
    3. 不得自行捏造其他環境標準或資料來源。
    4. 設定理由應說明控制策略與使用者需求的關係。
    5. 不得將原型實驗範圍宣稱為最佳栽培條件。
    """


    payload = {
        "model": OLLAMA_MODEL,
        "system": system,
        "prompt": description,
        "format": "json",
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_predict": 512,
            "num_ctx": 4096,
        },
    }

    response = requests.post(
        f"{OLLAMA_URL}/api/generate",
        json=payload,
        timeout=OLLAMA_TIMEOUT,
    )

    response.raise_for_status()


    raw = response.json()["response"]

    print("\n[SCENE] LLM 原始輸出：")
    print(raw)

    result = json.loads(raw)

    if result.get("status") == "clarify":
        return result

    if result.get("status") != "propose":
        raise ValueError("模型未回傳有效場景")

    scene = {
        key: result[key]
        for key in [
            "name",
            "co2_high",
            "co2_low",
            "control_delay",
            "prediction_enabled",
            "prediction_window_seconds",
            "prediction_lead_ppm",
        ]
    }

    scene["description"] = description

    validate_scene(scene)

    return {
        "status": "propose",
        "scene": scene,
        "reason": str(result.get("reason", ""))[:500],
    }
