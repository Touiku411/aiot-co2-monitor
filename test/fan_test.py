from gpiozero import OutputDevice
from time import sleep

ina = OutputDevice(17, initial_value=False)
inb = OutputDevice(27, initial_value=False)

try:
    while True:
        print("風扇啟動")
        inb.off()
        ina.on()
        sleep(5)

        print("風扇停止")
        ina.off()
        inb.off()
        sleep(5)

except KeyboardInterrupt:
    print("結束測試")

finally:
    ina.off()
    inb.off()
    ina.close()
    inb.close()
