
import threading
import queue
import time

from .llm import AirQualityLLM
from .notifier import DiscordNotifier

class LLMWorker:

    def __init__(self, on_result=None):
        self.on_result = on_result
        self.llm = AirQualityLLM()
        self.notifier = DiscordNotifier()
        self.tasks = queue.Queue(maxsize=10)
        self.stop_event = threading.Event()

        self.thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="LLMWorker"
        )

        self.thread.start()

        print("[WORKER] LLM 背景執行緒已啟動")

    def submit(self, data, fan_on, event, prediction=None, *, ventilation=None):
        if self.stop_event.is_set():
            return False

        try:
            self.tasks.put_nowait(
                (data, fan_on, event, prediction, ventilation)
            )
            print(f"[WORKER] 已加入任務：{event}")
            return True

        except queue.Full:
            print("[WORKER] 任務佇列已滿")
            return False

    def _report_result(self, data, event, result, elapsed):
        if self.on_result is None:
            return
        try:
            self.on_result(data, event, result, elapsed)
        except Exception as e:
            print(f"[WORKER] Web 狀態更新失敗：{type(e).__name__}")

    def _run(self):

        while not self.stop_event.is_set():

            try:
                data, fan_on, event, prediction, ventilation = self.tasks.get(
                    timeout=1
                )

            except queue.Empty:
                continue

            reported = False
            start = time.monotonic()
            try:
                if ventilation is not None:
                    # Numerical alert: no Ollama inference, no overwrite of fan-event analysis.
                    self.notifier.send_ventilation(data, ventilation)
                    continue
                print(f"\n[LLM] 開始分析：{event}")

                start = time.monotonic()

                result = self.llm.analyze(
                    data,
                    fan_on,
                    prediction=prediction
                )

                elapsed = time.monotonic() - start
                self._report_result(data, event, result, elapsed)
                reported = True

                self.notifier.send(
                    data=data,
                    fan_on=fan_on,
                    event=event,
                    analysis=result,
                    prediction=prediction
                )
                
                if result:
                    print(
                        f"\n===== AI 空氣品質分析 =====\n"
                        f"事件：{event}\n"
                        f"感測時間：{data.timestamp}\n"
                        f"{result}\n"
                        f"推理耗時：{elapsed:.2f} 秒\n"
                        f"==========================\n"
                    )

            except Exception as e:
                if not reported and ventilation is None:
                    self._report_result(data, event, None, time.monotonic() - start)
                print(f"[WORKER] 發生錯誤：{e}")

            finally:
                self.tasks.task_done()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=2)

        if self.thread.is_alive():
            print("[WORKER] 尚有推理正在結束")
        else:
            print("[WORKER] 已停止")

