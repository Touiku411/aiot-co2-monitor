import argparse
import sqlite3
import time

from dotenv import load_dotenv
from contextlib import ExitStack

from src.control_service import ControlService
from src.scheduler import Scheduler
from src.sensor import CO2Sensor
from src.fan import Fan
from src.device_manager import DeviceManager
from src.ventilation import VentilationMonitor, STATUS_LABELS
from src.data_logger import DataLogger
from src.worker import LLMWorker
from src.config import POLL_INTERVAL, LOG_DIR
from src.web_dashboard import (
    DashboardState,
    DashboardServer,
    DEFAULT_HOST,
    DEFAULT_PORT,
)

load_dotenv()


def main(*, web=False, web_host=DEFAULT_HOST, web_port=DEFAULT_PORT):

    with ExitStack() as stack:

        sensor = CO2Sensor()
        stack.callback(sensor.close)

        logger = DataLogger()
        stack.callback(logger.close)

        # 設備管理
        devices = DeviceManager()

        fan_backend = Fan()
        stack.callback(fan_backend.close)
        fan = devices.attach("fan", fan_backend)

        # 統一控制服務
        control = ControlService(fan)
        try:
            scheduler = Scheduler(LOG_DIR / "schedules.sqlite3")
        except (OSError, sqlite3.Error) as exc:
            print(f"[SCHEDULE] 無法啟動預約服務：{exc}")
            scheduler = None
        else:
            stack.callback(scheduler.close)

        # 換氣成效偵測
        ventilation = VentilationMonitor()

        # Web Dashboard
        dashboard = (
            DashboardState(
                device_manager=devices,
                control_service=control,
                scheduler=scheduler,
            )
            if web else None
        )

        if dashboard is not None:
            try:
                web_server = DashboardServer(
                    dashboard,
                    web_host,
                    web_port,
                )
            except (OSError, ValueError) as exc:
                print(f"[WEB] 啟動失敗，繼續本機監控：{exc}")
                dashboard = None
            else:
                stack.callback(web_server.close)
                web_server.start()

        # LLM 背景執行緒
        worker = (
            LLMWorker(on_result=dashboard.complete_analysis)
            if dashboard is not None
            else LLMWorker()
        )
        stack.callback(worker.close)

        print("\n智慧居家環境監控系統已啟動\n")

        try:
            while True:

                data = sensor.read()
                sample_time = time.monotonic()

                # 統一處理自動、手動及遠端控制
                if scheduler is not None:
                    try:
                        scheduler.dispatch(
                            control, data.co2 if data is not None else None
                        )
                    except sqlite3.Error as exc:
                        print(f"[SCHEDULE] 預約資料錯誤：{exc}")
                event = control.update(
                    data.co2 if data is not None else None,
                    now=sample_time,
                )

                if data is not None:

                    assessment, ventilation_event = ventilation.update(
                        data.co2,
                        fan.is_on,
                        now=sample_time,
                    )

                    logger.write(
                        data,
                        fan.is_on,
                        event,
                        ventilation=assessment,
                        ventilation_event=ventilation_event,
                    )

                    if dashboard is not None:
                        dashboard.record(
                            data,
                            fan.is_on,
                            event,
                            ventilation=assessment,
                            ventilation_event=ventilation_event,
                        )

                    status = "ON" if fan.is_on else "OFF"

                    print(
                        f"{data.timestamp} | "
                        f"CO2: {data.co2} ppm | "
                        f"溫度: {data.temperature:.1f} C | "
                        f"濕度: {data.humidity:.1f}% | "
                        f"FAN: {status}"
                    )

                    # 換氣成效
                    if assessment is not None and (
                        assessment.active
                        or event in ("FAN_OFF", "MANUAL_FAN_OFF")
                    ):
                        slope = assessment.after_slope
                        slope_text = (
                            f"{slope:+.1f} ppm/min"
                            if slope is not None
                            else "--"
                        )

                        eta = assessment.minutes_to_low
                        eta_text = (
                            f"{eta:.2f} min"
                            if eta is not None
                            else "--"
                        )

                        print(
                            f"[VENT] {STATUS_LABELS[assessment.status]} | "
                            f"CO2 變化: {assessment.change_ppm:+.0f} ppm | "
                            f"速率: {slope_text} | "
                            f"ETA: {eta_text}"
                        )

                    if ventilation_event:
                        print(f"[EVENT] {ventilation_event}")

                        worker.submit(
                            data,
                            fan.is_on,
                            ventilation_event,
                            ventilation=assessment,
                        )

                    # 自動與手動風扇事件
                    if event in (
                        "FAN_ON",
                        "FAN_OFF",
                        "MANUAL_FAN_ON",
                        "MANUAL_FAN_OFF",
                    ):
                        print(f"[EVENT] {event}")

                        submitted = worker.submit(
                            data,
                            fan.is_on,
                            event,
                        )

                        if dashboard is not None and not submitted:
                            dashboard.mark_queue_full(data, event)

                time.sleep(POLL_INTERVAL)

        except KeyboardInterrupt:
            print("\n[SYSTEM] 停止監控")


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="智慧居家環境監控系統"
    )

    parser.add_argument(
        "--web",
        action="store_true",
        help="啟用 Web 監控及控制 API",
    )

    parser.add_argument(
        "--web-host",
        default=DEFAULT_HOST,
    )

    parser.add_argument(
        "--web-port",
        type=int,
        default=DEFAULT_PORT,
    )

    args = parser.parse_args()

    main(
        web=args.web,
        web_host=args.web_host,
        web_port=args.web_port,
    )
