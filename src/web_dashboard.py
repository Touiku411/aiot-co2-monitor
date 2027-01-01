"""Live dashboard and authenticated local command queue; no direct GPIO access."""

import argparse
import hmac
import ipaddress
import json
import math
import os
import sqlite3
import threading
import time
from collections import deque
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from dotenv import dotenv_values

from .device_manager import DeviceManager
from .scheduler import Scheduler
from .config import (
    CO2_HIGH, CO2_LOW, CONTROL_DELAY, SENSOR_TIMEOUT,
    VENTILATION_SETTLE_SECONDS, VENTILATION_MIN_SPAN_SECONDS,
    VENTILATION_MIN_SAMPLES, VENTILATION_ALERT_CONFIRM_SECONDS,
    BASELINE_CO2, BASELINE_WARN,
)

WEB_DIR = Path(__file__).resolve().parent / "web"
HISTORY_SECONDS = 30 * 60
MAX_SAMPLES = 1800
EVENT_LIMIT = 20
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_CONTROL_BODY = 4096
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def _number(value):
    """Keep JSON valid even if a sensor returns a non-finite number."""
    if value is None:
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


class DashboardState:
    """Small bounded shared state, written by the main loop and LLM worker."""

    def __init__(self, *, demo=False, demo_scenario="normal",
                 device_manager=None, control_service=None, scheduler=None):
        self._device_manager = device_manager
        self.control_service = control_service
        self.scheduler = scheduler
        self.demo = bool(demo)
        self.demo_scenario = demo_scenario if demo else None
        self._ventilation = None
        self._lock = threading.Lock()
        self._history = deque(maxlen=MAX_SAMPLES)
        self._events = deque(maxlen=EVENT_LIMIT)
        self._latest = None
        self._last_reading_at = None
        self._analysis = None
        self._last_event_id = 0

    def record(self, data, fan_on, event=None, *, wall_time=None,
               ventilation=None, ventilation_event=None):
        now = time.time() if wall_time is None else float(wall_time)
        reading = {
            "timestamp": str(data.timestamp),
            "time_ms": round(now * 1000),
            "co2": _number(data.co2),
            "temperature": _number(data.temperature),
            "humidity": _number(data.humidity),
            "fan_on": bool(fan_on),
        }
        with self._lock:
            self._latest = reading
            self._ventilation = asdict(ventilation) if ventilation is not None else None
            self._last_reading_at = time.monotonic()
            self._history.append(reading.copy())
            while self._history and now - self._history[0]["time_ms"] / 1000 > HISTORY_SECONDS:
                self._history.popleft()
            if event:
                self._last_event_id += 1
                item = {
                    "id": self._last_event_id,
                    "event": str(event),
                    "timestamp": reading["timestamp"],
                    "time_ms": reading["time_ms"],
                    "co2": reading["co2"],
                    "fan_on": reading["fan_on"],
                }
                self._events.appendleft(item)
                self._analysis = {
                    "event_id": item["id"],
                    "event": str(event),
                    "timestamp": reading["timestamp"],
                    "status": "pending",
                    "text": None,
                    "elapsed_seconds": None,
                }

            if ventilation_event:
                self._last_event_id += 1
                self._events.appendleft({
                    "id": self._last_event_id,
                    "event": str(ventilation_event),
                    "timestamp": reading["timestamp"],
                    "time_ms": reading["time_ms"],
                    "co2": reading["co2"],
                    "fan_on": reading["fan_on"],
                })

    def complete_analysis(self, data, event, result, elapsed_seconds):
        """Accept only the latest matching event, even if an older task finishes late."""
        with self._lock:
            if (
                self._analysis is None
                or self._analysis["timestamp"] != str(data.timestamp)
                or self._analysis["event"] != event
            ):
                return
            text = result.strip()[:2000] if isinstance(result, str) else ""
            self._analysis = {
                **self._analysis,
                "status": "ready" if text else "unavailable",
                "text": text or None,
                "elapsed_seconds": _number(elapsed_seconds),
            }

    def mark_queue_full(self, data, event):
        with self._lock:
            if (
                self._analysis is not None
                and self._analysis["timestamp"] == str(data.timestamp)
                and self._analysis["event"] == event
                and self._analysis["status"] == "pending"
            ):
                self._analysis = {**self._analysis, "status": "queue_full"}

    def snapshot(self):
        with self._lock:
            age = (
                time.monotonic() - self._last_reading_at
                if self._last_reading_at is not None else None
            )
            latest = self._latest
            valid = (
                latest is not None
                and all(latest[key] is not None for key in ("co2", "temperature", "humidity"))
                and latest["co2"] > 0
                and 0 <= latest["humidity"] <= 100
            )
            fresh = bool(valid and age is not None and age <= SENSOR_TIMEOUT)
            return {
                "demo": self.demo,
                "demo_scenario": self.demo_scenario,
                "devices": self._device_manager.snapshot() if self._device_manager is not None else [],
                "control": (
                    self.control_service.snapshot()
                    if self.control_service is not None else None
                ),
                "ventilation": self._ventilation,
                "latest": latest,
                "history": list(self._history),
                "events": list(self._events),
                "analysis": self._analysis,
                "sample_age_seconds": round(age, 1) if age is not None else None,
                "fresh": fresh,
                "config": {
                    "baseline_co2": BASELINE_CO2,
                    "adaptive_enabled": BASELINE_CO2 is not None,
                    "baseline_warning": (
                        BASELINE_CO2 is not None
                        and BASELINE_CO2 > BASELINE_WARN
                    ),
                    "co2_high": CO2_HIGH,
                    "co2_low": CO2_LOW,
                    "control_delay": CONTROL_DELAY,
                    "sensor_timeout": SENSOR_TIMEOUT,
                    "ventilation_settle_seconds": VENTILATION_SETTLE_SECONDS,
                    "ventilation_min_span_seconds": VENTILATION_MIN_SPAN_SECONDS,
                    "ventilation_min_samples": VENTILATION_MIN_SAMPLES,
                    "ventilation_alert_confirm_seconds": VENTILATION_ALERT_CONFIRM_SECONDS,
                    "history_seconds": HISTORY_SECONDS,
                },
            }


class _DashboardHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(5)
        return sock, address


class DashboardServer:
    """Serve static monitoring assets and accept local authenticated commands."""

    def __init__(self, state, host=DEFAULT_HOST, port=DEFAULT_PORT):
        self.state = state

        # Use the environment first; otherwise read the existing project .env.
        # The token is only used on the server and is never included in status.
        control_token = os.environ.get("CONTROL_API_TOKEN")
        if control_token is None:
            control_token = dotenv_values(ENV_PATH).get("CONTROL_API_TOKEN")
        control_token = (control_token or "").strip()
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        }
        # Read assets during startup; no arbitrary files can be requested.
        content = {route: ((WEB_DIR / name).read_bytes(), mime)
                   for route, (name, mime) in assets.items()}

        class Handler(BaseHTTPRequestHandler):
            server_version = "CO2Dashboard"

            def log_message(self, format, *args):
                # Frequent browser polling should not overwhelm sensor logs.
                pass

            def _send(self, status, body, mime):
                self.send_response(status)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; connect-src 'self'; "
                                 "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    pass

            def do_GET(self):
                path = urlsplit(self.path).path
                if path == "/api/status":
                    body = json.dumps(state.snapshot(), ensure_ascii=False,
                                      allow_nan=False, separators=(",", ":")).encode("utf-8")
                    self._send(200, body, "application/json; charset=utf-8")
                elif path == "/api/schedules":
                    if not self._authorize_control():
                        return
                    if state.scheduler is None:
                        self._control_error(503, "預約服務尚未啟用")
                        return
                    try:
                        self._send_json(200, {
                            "ok": True, "demo": state.demo,
                            **state.scheduler.snapshot(),
                        })
                    except sqlite3.Error:
                        self._control_error(503, "預約資料暫時無法讀取")
                elif path == "/favicon.ico":
                    self._send(204, b"", "image/x-icon")
                elif path in content:
                    self._send(200, *content[path])
                else:
                    self._send(404, b"Not found", "text/plain; charset=utf-8")

            def _send_json(self, status, payload):
                body = json.dumps(
                    payload, ensure_ascii=False, allow_nan=False,
                    separators=(",", ":")
                ).encode("utf-8")
                self._send(status, body, "application/json; charset=utf-8")

            def _control_error(self, status, message):
                self._send_json(status, {
                    "ok": False,
                    "error": message,
                    "message": message,
                })

            def _authorize_control(self):
                # The dashboard can be accessed over LAN/Tailscale, but
                # control requests must originate on the Pi itself.
                if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                    self._control_error(403, "僅允許本機控制請求")
                    return False

                if not control_token or state.control_service is None:
                    self._control_error(503, "控制服務尚未啟用")
                    return False

                authorization = self.headers.get("Authorization", "")
                expected = "Bearer " + control_token
                if not hmac.compare_digest(
                    authorization.encode("utf-8"), expected.encode("utf-8")
                ):
                    self._control_error(401, "控制權杖驗證失敗")
                    return False
                return True

            def do_POST(self):
                path = urlsplit(self.path).path
                if path not in ("/api/control", "/api/schedules/cancel"):
                    self._send(405, b"Method not allowed",
                               "text/plain; charset=utf-8")
                    return
                if not self._authorize_control():
                    return

                if self.headers.get("Transfer-Encoding"):
                    self._control_error(400, "不支援此請求編碼")
                    return

                if self.headers.get_content_type() != "application/json":
                    self._control_error(415, "請使用 application/json")
                    return

                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._control_error(400, "無效的請求長度")
                    return

                if length <= 0:
                    self._control_error(400, "缺少請求內容")
                    return
                if length > MAX_CONTROL_BODY:
                    self._control_error(413, "請求內容過大")
                    return

                try:
                    raw = self.rfile.read(length)
                    if len(raw) != length:
                        raise ValueError("incomplete request")
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, ValueError, RecursionError, OSError):
                    self._control_error(400, "無效的 JSON 請求")
                    return

                if not isinstance(payload, dict):
                    self._control_error(400, "JSON 必須為物件")
                    return

                if path == "/api/schedules/cancel":
                    if state.scheduler is None:
                        self._control_error(503, "預約服務尚未啟用")
                        return
                    if set(payload) != {"id"}:
                        self._control_error(400, "取消預約只接受 id")
                        return
                    try:
                        job = state.scheduler.cancel(payload["id"])
                    except ValueError as exc:
                        self._control_error(400, str(exc))
                        return
                    except sqlite3.Error:
                        self._control_error(503, "預約資料暫時無法寫入")
                        return
                    self._send_json(200, {
                        "ok": True, "message": "預約已取消",
                        "schedule": job,
                    })
                    return

                if set(payload) - {"device", "action", "minutes", "run_at"}:
                    self._control_error(400, "包含不支援的控制欄位")
                    return

                # A scheduled command only writes the queue; it does not enter
                # the controller until the monitoring loop reaches its time.
                if "run_at" in payload:
                    if state.scheduler is None:
                        self._control_error(503, "預約服務尚未啟用")
                        return
                    try:
                        job = state.scheduler.create(
                            payload.get("device"),
                            payload.get("action"),
                            payload.get("minutes", 5),
                            payload["run_at"],
                        )
                    except ValueError as exc:
                        self._control_error(400, str(exc))
                        return
                    except sqlite3.Error:
                        self._control_error(503, "預約資料暫時無法寫入")
                        return
                    self._send_json(201, {
                        "ok": True, "message": "預約已建立",
                        "schedule": job, "demo": state.demo,
                    })
                    return

                try:
                    state.control_service.submit(
                        payload.get("device"),
                        payload.get("action"),
                        payload.get("minutes", 5),
                    )
                except ValueError as exc:
                    self._control_error(400, str(exc))
                    return

                # Acceptance only: the monitoring loop validates the next
                # sensor sample and decides whether to execute the command.
                self._send_json(202, {
                    "ok": True,
                    "message": "操作已排入佇列，等待監控迴圈處理",
                    "control": state.control_service.snapshot(),
                })

        self._server = _DashboardHTTPServer((host, port), Handler)
        self._thread = None

    @property
    def address(self):
        return self._server.server_address

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._server.serve_forever,
                kwargs={"poll_interval": 0.2},
                daemon=True,
                name="DashboardHTTP",
            )
            self._thread.start()
            print(f"[WEB] 監控介面：http://{self.address[0]}:{self.address[1]}")
        return self

    def close(self):
        if self._thread is not None:
            self._server.shutdown()
            self._thread.join(timeout=2)
            self._thread = None
        self._server.server_close()
        print("[WEB] 監控介面已停止")


def run_demo(host, port, scenario="normal"):
    """Explicit synthetic data for viewing the dashboard without Pi hardware."""
    from .control_service import ControlService
    from .ventilation import VentilationMonitor

    class DemoFan:
        is_on = False

        def on(self):
            self.is_on = True

        def off(self):
            self.is_on = False

    devices = DeviceManager()
    fan = devices.attach("fan", DemoFan(), simulated=True)
    control = ControlService(fan)
    # Demo schedules are isolated and never persisted in the hardware DB.
    scheduler = Scheduler()
    state = DashboardState(
        demo=True,
        demo_scenario=scenario,
        device_manager=devices,
        control_service=control,
        scheduler=scheduler,
    )
    ventilation = VentilationMonitor()
    co2 = CO2_HIGH - 100
    base_wall = time.time() - 240
    base_mono = time.monotonic() - 240

    def tick(wall, monotonic):
        nonlocal co2
        co2 = max(400, CO2_LOW - 100, co2 - 5) if fan.is_on and scenario == "normal" else co2 + 5
        data = SimpleNamespace(
            timestamp=datetime.fromtimestamp(wall).isoformat(timespec="seconds"),
            co2=co2,
            temperature=24.6,
            humidity=61.2,
        )
        scheduler.dispatch(control, co2, now=wall)
        event = control.update(co2, now=monotonic)
        assessment, ventilation_event = ventilation.update(co2, fan.is_on, now=monotonic)
        state.record(data, fan.is_on, event, wall_time=wall,
                     ventilation=assessment, ventilation_event=ventilation_event)
        if event:
            state.complete_analysis(
                data, event,
                "模擬分析：依據濃度變化調整換氣，並觀察後續 CO₂ 趨勢。\n此內容並非 Ollama 實際輸出。",
                1.2,
            )

    for i in range(49):
        tick(base_wall + i * 5, base_mono + i * 5)
    server = DashboardServer(state, host, port).start()
    print("[WEB] 模擬資料模式：不存取實體感測器、GPIO 或 Ollama。")
    try:
        while True:
            time.sleep(5)
            tick(time.time(), time.monotonic())
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
        scheduler.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CO₂ Dashboard 模擬模式")
    parser.add_argument("--demo", action="store_true", required=True,
                        help="使用模擬資料，不讀取 GPIO 或真實感測器")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--scenario", choices=("normal", "ineffective"), default="normal",
                        help="模擬正常濃度下降或風扇啟動後濃度仍上升")
    args = parser.parse_args()
    run_demo(args.host, args.port, args.scenario)
