import time
import math
import threading

from .config import CO2_HIGH, CO2_LOW, SENSOR_TIMEOUT
from .controller import CO2Controller


class ControlService:

    def __init__(self, fan):
        self.fan = fan
        self.controller = CO2Controller(fan)

        self.mode = "auto"
        self.manual_until = None
        self.pending = None
        self.last_result = None

        self.lock = threading.Lock()

    def submit(self, device, action, minutes=5):

        if device != "fan":
            raise ValueError("此設備尚未支援控制")

        if action not in ("on", "off", "auto"):
            raise ValueError("不支援的操作")

        if type(minutes) is not int or not 1 <= minutes <= 30:
            raise ValueError("控制時間必須介於 1 至 30 分鐘")

        with self.lock:
            if self.pending is not None:
                raise ValueError("上一筆操作尚未完成")

            self.pending = {
                "action": action,
                "minutes": minutes,
                "created_at": time.monotonic(),
            }

            self.last_result = "操作已排入佇列"

    def _auto(self):
        if self.mode != "auto":
            self.controller.condition_start = None
            self.controller.last_sample = None

        self.mode = "auto"
        self.manual_until = None

    def update(self, co2=None, *, now=None):

        if now is None:
            now = time.monotonic()

        with self.lock:

            valid = (
                co2 is not None
                and math.isfinite(co2)
                and co2 > 0
            )

            # 手動期限結束
            if (
                self.manual_until is not None
                and now >= self.manual_until
            ):
                self._auto()
                self.last_result = "手動控制到期，恢復自動模式"

            # 處理遠端指令
            if self.pending is not None:

                request = self.pending
                action = request["action"]

                if now - request["created_at"] >= SENSOR_TIMEOUT:
                    self.pending = None
                    self.last_result = "操作逾時，未執行"

                elif action == "auto":
                    self.pending = None
                    self._auto()
                    self.last_result = "已恢復自動模式"

                elif valid:
                    self.pending = None

                    if action == "off" and co2 > CO2_LOW:
                        self.last_result = "濃度尚未達停止門檻，拒絕關閉"

                    else:
                        was_on = self.fan.is_on

                        if action == "on":
                            self.fan.on()
                            self.mode = "manual_on"
                        else:
                            self.fan.off()
                            self.mode = "manual_off"

                        self.manual_until = (
                            now + request["minutes"] * 60
                        )

                        self.last_result = "手動控制已執行"

                        if was_on != self.fan.is_on:
                            return (
                                "MANUAL_FAN_ON"
                                if self.fan.is_on
                                else "MANUAL_FAN_OFF"
                            )

            if not valid:
                return None

            # 濃度升高時解除手動關閉
            if self.mode == "manual_off" and co2 >= CO2_HIGH:
                self._auto()
                self.last_result = "已達啟動門檻，恢復自動控制"

            # 自動模式沿用原控制器
            if self.mode == "auto":
                return self.controller.update(co2, now=now)

            return None

    def snapshot(self):

        with self.lock:
            remaining = None

            if self.manual_until is not None:
                remaining = max(
                    0,
                    self.manual_until - time.monotonic()
                )

            return {
                "mode": self.mode,
                "remaining_seconds": remaining,
                "pending": self.pending is not None,
                "last_result": self.last_result,
            }
