import math

from . import config
from .scene_config import load_scene
from .controller import CO2Controller
from .predictor import CO2Predictor


DEFAULT_SCENE = {
    "name": "預設環境",
    "description": "原始控制策略",
    "co2_high": config.CO2_HIGH,
    "co2_low": config.CO2_LOW,
    "control_delay": config.CONTROL_DELAY,
    "prediction_enabled": config.PREDICTION_ENABLED,
    "prediction_window_seconds": (
        config.PREDICTION_WINDOW_SECONDS
    ),
    "prediction_lead_ppm": (
        config.CO2_HIGH - config.PREDICTION_MIN_CO2
    ),
}


class SceneRuntime:

    def __init__(self, fan):

        self.fan = fan
        self.revision = 0
        self.last_error = None

        self._install(load_scene() or DEFAULT_SCENE)

    def _install(self, scene):

        self.scene = dict(scene)

        self.settings = {
            "scene_name": scene["name"],
            "scene_description": scene["description"],
            "scene_revision": self.revision,

            "co2_high": scene["co2_high"],
            "co2_low": scene["co2_low"],
            "control_delay": scene["control_delay"],

            "prediction_enabled":
                scene["prediction_enabled"],

            "prediction_window_seconds":
                scene["prediction_window_seconds"],

            "prediction_min_span_seconds": min(
                config.PREDICTION_MIN_SPAN_SECONDS,
                scene["prediction_window_seconds"] - 10,
            ),

            "prediction_min_samples":
                config.PREDICTION_MIN_SAMPLES,

            "prediction_min_co2": max(
                scene["co2_low"] + 1,
                scene["co2_high"]
                - scene["prediction_lead_ppm"],
            ),

            "prediction_min_slope":
                config.PREDICTION_MIN_SLOPE,

            "prediction_min_r2":
                config.PREDICTION_MIN_R2,

            "prediction_horizon_minutes":
                config.PREDICTION_HORIZON_MINUTES,

            "sensor_timeout": config.SENSOR_TIMEOUT,
        }

        # 重建控制器及預測器，保留同一個風扇物件
        self.controller = CO2Controller(
            self.fan,
            self.settings,
        )

        self.predictor = CO2Predictor(
            self.settings
        )

        print(
            f"[SCENE] 已套用：{scene['name']} | "
            f"revision={self.revision}"
        )

    def refresh(self):

        try:
            new_scene = load_scene() or DEFAULT_SCENE

        except (OSError, ValueError, TypeError, KeyError) as e:

            message = str(e)

            if message != self.last_error:
                print(f"[SCENE] 保留目前設定：{message}")

            self.last_error = message
            return

        self.last_error = None

        if new_scene != self.scene:

            self.revision += 1
            self._install(new_scene)

    def update(self, co2, *, now=None):

        if (
            co2 is None
            or not math.isfinite(co2)
            or co2 <= 0
        ):
            self.controller.condition_start = None
            self.controller.last_sample = None
            self.predictor.reset()

            return None, None

        self.refresh()

        prediction = self.predictor.update(
            co2,
            self.fan.is_on,
            now=now,
        )

        event = self.controller.update(
            co2,
            prediction,
            now=now,
        )

        if event:
            self.predictor.reset()

        return prediction, event