import json
import os
import tempfile
from pathlib import Path

SCENE_PATH = Path(__file__).resolve().parents[1] / "scene.json"


def validate_scene(scene):
    bounds = {
        "co2_high": (450, 2000),
        "co2_low": (400, 1950),
        "control_delay": (0, 300),
        "prediction_window_seconds": (120, 600),
        "prediction_lead_ppm": (10, 1000),
    }

    for key, (minimum, maximum) in bounds.items():
        value = scene.get(key)

        if type(value) is not int:
            raise ValueError(f"{key} 必須為整數")

        if not minimum <= value <= maximum:
            raise ValueError(f"{key} 超出允許範圍")

    if scene["co2_high"] - scene["co2_low"] < 50:
        raise ValueError("啟動與停止門檻至少相差 50 ppm")

    if type(scene.get("prediction_enabled")) is not bool:
        raise ValueError("prediction_enabled 必須為布林值")

    for key, limit in [("name", 40), ("description", 300)]:
        value = scene.get(key)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} 格式錯誤")

        if len(value) > limit:
            raise ValueError(f"{key} 過長")

    return scene


def load_scene():
    if not SCENE_PATH.exists():
        return None

    with open(SCENE_PATH, encoding="utf-8") as file:
        return validate_scene(json.load(file))


def save_scene(scene):
    validate_scene(scene)

    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=SCENE_PATH.parent,
        delete=False,
    ) as file:
        json.dump(scene, file, ensure_ascii=False, indent=4)
        temporary_path = file.name

    os.replace(temporary_path, SCENE_PATH)
