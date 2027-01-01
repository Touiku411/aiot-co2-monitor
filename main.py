
import argparse
import time

from contextlib import ExitStack

from src.sensor import CO2Sensor
from src.fan import Fan
from src.controller import CO2Controller
from src.predictor import CO2Predictor
from src.ventilation import VentilationMonitor, STATUS_LABELS
from src.data_logger import DataLogger
from src.worker import LLMWorker
from src.config import POLL_INTERVAL
from src.web_dashboard import DashboardState, DashboardServer, DEFAULT_HOST, DEFAULT_PORT


def main(*, web=False, web_host=DEFAULT_HOST, web_port=DEFAULT_PORT):

    with ExitStack() as stack:

        sensor = CO2Sensor()
        stack.callback(sensor.close)

        logger = DataLogger()
        stack.callback(logger.close)

        dashboard = DashboardState() if web else None
        if dashboard is not None:
            try:
                web_server = DashboardServer(dashboard, web_host, web_port)
            except (OSError, ValueError) as exc:
                print(f"[WEB] 啟動失敗，繼續本機監控：{exc}")
                dashboard = None
            else:
                stack.callback(web_server.close)
                web_server.start()

        worker = (
            LLMWorker(on_result=dashboard.complete_analysis)
            if dashboard is not None else LLMWorker()
        )
        stack.callback(worker.close)

        fan = Fan()
        stack.callback(fan.close)

        controller = CO2Controller(fan)
        predictor = CO2Predictor()
        ventilation = VentilationMonitor()

        print("\n智慧 CO2 監控系統已啟動\n")

        try:
            while True:

                data = sensor.read()

                if data is not None:

                    sample_time = time.monotonic()
                    prediction = predictor.update(
                        data.co2, fan.is_on, now=sample_time
                    )
                    event = controller.update(
                        data.co2, prediction, now=sample_time
                    )

                    if prediction is not None:
                        eta = prediction.minutes_to_high
                        eta_text = f"{eta:.2f} min" if eta is not None else "--"
                        print(
                            f"[PREDICT] {prediction.slope_ppm_min:+.1f} ppm/min | "
                            f"R²: {prediction.r_squared:.2f} | "
                            f"ETA: {eta_text}"
                        )

                    if event:
                        predictor.reset()

                    assessment, ventilation_event = ventilation.update(
                        data.co2, fan.is_on, now=sample_time
                    )
                    logger.write(data, fan.is_on, event, prediction,
                                 ventilation=assessment, ventilation_event=ventilation_event)

                    if dashboard is not None:
                        dashboard.record(data, fan.is_on, event, prediction,
                                         ventilation=assessment, ventilation_event=ventilation_event)

                    status = "ON" if fan.is_on else "OFF"

                    print(
                        f"{data.timestamp} | "
                        f"CO2: {data.co2} ppm | "
                        f"溫度: {data.temperature:.1f} C | "
                        f"濕度: {data.humidity:.1f}% | "
                        f"FAN: {status}"
                    )

                    if assessment is not None and (assessment.active or event == "FAN_OFF"):
                        slope = assessment.after_slope
                        slope_text = f"{slope:+.1f} ppm/min" if slope is not None else "--"
                        eta = assessment.minutes_to_low
                        eta_text = f"{eta:.2f} min" if eta is not None else "--"
                        print(
                            f"[VENT] {STATUS_LABELS[assessment.status]} | "
                            f"CO2 變化: {assessment.change_ppm:+.0f} ppm | "
                            f"速率: {slope_text} | ETA: {eta_text}"
                        )
                    if ventilation_event:
                        print(f"[EVENT] {ventilation_event}")
                        worker.submit(data, fan.is_on, ventilation_event, ventilation=assessment)

                    # 風扇狀態改變時觸發 AI
                    if event:
                        print(f"[EVENT] {event}")

                        submitted = worker.submit(
                            data,
                            fan.is_on,
                            event,
                            prediction=(
                                prediction if event == "FAN_PREDICTED_ON" else None
                            )
                        )
                        if dashboard is not None and not submitted:
                            dashboard.mark_queue_full(data, event)

                time.sleep(POLL_INTERVAL)

        except KeyboardInterrupt:
            print("\n[SYSTEM] 停止監控")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="智慧 CO2 監控系統")
    parser.add_argument("--web", action="store_true", help="啟用唯讀 Web 監控介面")
    parser.add_argument("--web-host", default=DEFAULT_HOST, help="監控網頁綁定位址")
    parser.add_argument("--web-port", type=int, default=DEFAULT_PORT, help="監控網頁連接埠")
    args = parser.parse_args()
    main(web=args.web, web_host=args.web_host, web_port=args.web_port)

