
from gpiozero import OutputDevice
from gpiozero.pins.lgpio import LGPIOFactory

from .config import FAN_INA, FAN_INB


class Fan:

    def __init__(self):
        self.factory = LGPIOFactory()

        self.ina = OutputDevice(
            FAN_INA,
            initial_value=False,
            pin_factory=self.factory
        )

        self.inb = OutputDevice(
            FAN_INB,
            initial_value=False,
            pin_factory=self.factory
        )

        self.is_on = False

        print("[FAN] L9110 初始化完成")

    def on(self):
        if self.is_on:
            return

        self.inb.off()
        self.ina.on()
        self.is_on = True

        print("[FAN] 已啟動")

    def off(self):
        self.ina.off()
        self.inb.off()

        if self.is_on:
            print("[FAN] 已停止")

        self.is_on = False

    def close(self):
        self.off()
        self.ina.close()
        self.inb.close()
        self.factory.close()

        print("[FAN] GPIO 已釋放")

