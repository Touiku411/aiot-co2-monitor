import json
from pathlib import Path

KNOWLEDGE_PATH = (
    Path(__file__).resolve().parents[1]
    / "knowledge"
    / "scenes.json"
)


def retrieve_knowledge(description):

    with open(KNOWLEDGE_PATH, encoding="utf-8") as file:
        knowledge_base = json.load(file)

    text = description.casefold()

    matches = [
        entry
        for entry in knowledge_base
        if any(
            keyword.casefold() in text
            for keyword in entry["keywords"]
        )
    ]

    if not matches:
        return None, "知識庫尚未收錄此場景，請補充環境用途。"

    entry = max(matches, key=lambda item: item["priority"])

    if any(
        keyword.casefold() in text
        for keyword in entry.get("excluded_keywords", [])
    ):
        return None, "目前知識庫不支援此生長階段。"

    for requirement in entry["required_context"]:

        if not any(
            keyword.casefold() in text
            for keyword in requirement["keywords"]
        ):
            return None, requirement["question"]

    return entry, None


def validate_knowledge(scene, entry):

    for key, (minimum, maximum) in entry["limits"].items():

        if not minimum <= scene[key] <= maximum:
            raise ValueError(
                f"{key} 不符合知識庫允許範圍"
            )

    gap = scene["co2_high"] - scene["co2_low"]

    if gap < 100:
        raise ValueError("實驗控制門檻至少需相差100 ppm")

    if (
        scene["prediction_enabled"]
        and scene["prediction_lead_ppm"] >= gap
    ):
        raise ValueError("提前排風距離必須小於遲滯區間")
