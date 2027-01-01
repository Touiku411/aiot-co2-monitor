"""Read-only live dashboard; no GPIO access or additional dependencies."""

import argparse
import json
import math
import threading
import time
from collections import deque
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from .config import (
    CO2_HIGH, CO2_LOW, CONTROL_DELAY, PREDICTION_ENABLED,
    PREDICTION_WINDOW_SECONDS, PREDICTION_MIN_SPAN_SECONDS,
    PREDICTION_MIN_SAMPLES, PREDICTION_MIN_CO2, PREDICTION_MIN_SLOPE,
    PREDICTION_MIN_R2, PREDICTION_HORIZON_MINUTES, SENSOR_TIMEOUT,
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


def _number(value):
    """Keep JSON valid even if a sensor returns a non-finite number."""
    if value is None:
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _prediction_dict(prediction):
    if prediction is None:
        return None
    return {key: _number(value) for key, value in asdict(prediction).items()}


class DashboardState:
    """Small bounded shared state, written by the main loop and LLM worker."""

    def __init__(self, *, demo=False, demo_scenario="normal"):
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

    def record(self, data, fan_on, event=None, prediction=None, *, wall_time=None,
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
        prediction_data = _prediction_dict(prediction)
        reading["prediction"] = prediction_data
        with self._lock:
            self._latest = reading
            self._ventilation = asdict(ventilation) if ventilation is not None else None
            self._last_reading_at = time.monotonic()
            # Keep chart data separate from prediction metadata.
            self._history.append({k: v for k, v in reading.items() if k != "prediction"})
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
                    "prediction": prediction_data if event == "FAN_PREDICTED_ON" else None,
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
                    "prediction": None,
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
                    "prediction_enabled": PREDICTION_ENABLED,
                    "prediction_window_seconds": PREDICTION_WINDOW_SECONDS,
                    "prediction_min_span_seconds": PREDICTION_MIN_SPAN_SECONDS,
                    "prediction_min_samples": PREDICTION_MIN_SAMPLES,
                    "prediction_min_co2": PREDICTION_MIN_CO2,
                    "prediction_min_slope": PREDICTION_MIN_SLOPE,
                    "prediction_min_r2": PREDICTION_MIN_R2,
                    "prediction_horizon_minutes": PREDICTION_HORIZON_MINUTES,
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
    """Serve fixed static assets and one JSON endpoint, without a writable API."""

    def __init__(self, state, host=DEFAULT_HOST, port=DEFAULT_PORT):
        self.state = state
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
                elif path == "/favicon.ico":
                    self._send(204, b"", "image/x-icon")
                elif path in content:
                    self._send(200, *content[path])
                else:
                    self._send(404, b"Not found", "text/plain; charset=utf-8")

            def do_POST(self):
                self._send(405, b"Read-only dashboard", "text/plain; charset=utf-8")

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
    from .predictor import CO2Predictor
    from .controller import CO2Controller
    from .ventilation import VentilationMonitor

    class DemoFan:
        is_on = False

        def on(self):
            self.is_on = True

        def off(self):
            self.is_on = False

    state = DashboardState(demo=True, demo_scenario=scenario)
    ventilation = VentilationMonitor()
    fan = DemoFan()
    predictor = CO2Predictor()
    controller = CO2Controller(fan)
    co2 = 700
    base_wall = time.time() - 240
    base_mono = time.monotonic() - 240

    def tick(wall, monotonic):
        nonlocal co2
        co2 = max(680, co2 - 5) if fan.is_on and scenario == "normal" else co2 + 5
        data = SimpleNamespace(
            timestamp=datetime.fromtimestamp(wall).isoformat(timespec="seconds"),
            co2=co2,
            temperature=24.6,
            humidity=61.2,
        )
        prediction = predictor.update(co2, fan.is_on, now=monotonic)
        event = controller.update(co2, prediction, now=monotonic)
        if event:
            predictor.reset()
        assessment, ventilation_event = ventilation.update(co2, fan.is_on, now=monotonic)
        state.record(data, fan.is_on, event, prediction, wall_time=wall,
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
