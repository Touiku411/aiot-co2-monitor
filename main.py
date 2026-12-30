
import time

from contextlib import ExitStack

from src.sensor import CO2Sensor
from src.fan import Fan
from src.controller import CO2Controller
from src.predictor import CO2Predictor
from src.data_logger import DataLogger
from src.worker import LLMWorker
from src.config import POLL_INTERVAL


def main():

    with ExitStack() as stack:

        sensor = CO2Sensor()
        stack.callback(sensor.close)

        logger = DataLogger()
        stack.callback(logger.close)

        worker = LLMWorker()
        stack.callback(worker.close)

        fan = Fan()
        stack.callback(fan.close)

        controller = CO2Controller(fan)
        predictor = CO2Predictor()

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

                    logger.write(data, fan.is_on, event, prediction)

                    status = "ON" if fan.is_on else "OFF"

                    print(
                        f"{data.timestamp} | "
                        f"CO2: {data.co2} ppm | "
                        f"溫度: {data.temperature:.1f} C | "
                        f"濕度: {data.humidity:.1f}% | "
                        f"FAN: {status}"
                    )

                    # 風扇狀態改變時觸發 AI
                    if event:
                        print(f"[EVENT] {event}")

                        worker.submit(
                            data,
                            fan.is_on,
                            event,
                            prediction=(
                                prediction if event == "FAN_PREDICTED_ON" else None
                            )
                        )

                time.sleep(POLL_INTERVAL)

        except KeyboardInterrupt:
            print("\n[SYSTEM] 停止監控")


if __name__ == "__main__":
    main()

