"""Common binary device interface; importing this module never accesses GPIO."""

from threading import RLock
from typing import Protocol


class BinaryDevice(Protocol):
    """An adapter reports its last control state; this is not physical feedback."""

    @property
    def is_on(self) -> bool: ...
    def on(self) -> None: ...
    def off(self) -> None: ...


class DeviceUnavailableError(RuntimeError):
    """An operation was requested for a device with no attached backend."""


class ManagedDevice:
    def __init__(self, device_id: str, name: str):
        self.device_id = device_id
        self.name = name
        self._backend: BinaryDevice | None = None
        self._source = "unconnected"
        self._lock = RLock()

    def attach(self, backend: BinaryDevice, *, simulated: bool = False) -> None:
        with self._lock:
            if self._backend is not None:
                raise RuntimeError(f"{self.device_id} already has a backend")
            self._backend = backend
            self._source = "simulated" if simulated else "physical"

    @property
    def is_on(self) -> bool | None:
        with self._lock:
            return self._backend.is_on if self._backend is not None else None

    def _require_backend(self) -> BinaryDevice:
        if self._backend is None:
            raise DeviceUnavailableError(f"{self.name} 尚未連接")
        return self._backend

    def on(self) -> None:
        with self._lock:
            self._require_backend().on()

    def off(self) -> None:
        with self._lock:
            self._require_backend().off()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "id": self.device_id,
                "name": self.name,
                "source": self._source,
                "available": self._backend is not None,
                "is_on": self.is_on,
            }


class DeviceManager:
    """Single registry used by the controller and read-only status consumers."""

    def __init__(self):
        self._devices = {
            device_id: ManagedDevice(device_id, name)
            for device_id, name in (
                ("fan", "排風扇"),
                ("air_conditioner", "冷氣"),
                ("heater", "暖氣"),
                ("dehumidifier", "除濕機"),
            )
        }

    def get(self, device_id: str) -> ManagedDevice:
        return self._devices[device_id]

    def attach(self, device_id: str, backend: BinaryDevice, *,
               simulated: bool = False) -> ManagedDevice:
        device = self.get(device_id)
        device.attach(backend, simulated=simulated)
        return device

    def snapshot(self) -> list[dict]:
        return [device.snapshot() for device in self._devices.values()]
