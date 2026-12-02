"""Der Dienst: Geräte abfragen, Werte per MQTT/Influx senden und ins smarthome-backend schreiben."""

from lib_backend import BackendClient, BackendError
from lib_send import Send, SendData, topicFromList, topicFromName

import config
from lib_tuya_cloud import TuyaCloud, TuyaCloudError
from lib_tuya_to_backend import ensureObject, ensureState, syncItems


def normalize(value, scale: float = 0):
    """Tuya-Wert für MQTT/Influx: bool -> 1/0, skalierte Zahlen geteilt (110 / 10 -> 11.0)."""
    if isinstance(value, bool):
        return 1 if value else 0
    if scale and isinstance(value, (int, float)):
        return round(value / scale, 3)
    return value


class TuyaService:
    def __init__(self, devices: list, cloud: TuyaCloud, backend: BackendClient):
        self.devices = {d["id"]: d for d in devices}
        self.cloud = cloud
        self.backend = backend
        self.items = {}         # id -> SmarthomeItem
        self.last = {}          # (id, code) -> zuletzt gesendeter Wert
        self.send = None
        self.dt = None

    def start(self, send: Send, dt) -> None:
        self.send, self.dt = send, dt
        if not self.cloud.configured():
            print("WARNUNG: TUYA_ACCESS_ID / TUYA_ACCESS_SECRET fehlen in der .env, keine Cloud-Abfrage")
        print("geräte:", ", ".join("%s (%s)" % (d["id"], d["mode"]) for d in self.devices.values()) or "keine in devices.yaml")
        self.sync()
        self.poll()

    def onMinute(self, *args) -> None:
        """DateTime-Callback, einmal pro Minute."""
        now = self.dt.now()
        minuteOfDay = now.hour * 60 + now.minute
        if config.SYNC_EVERY_MINUTES and minuteOfDay % config.SYNC_EVERY_MINUTES == 0:
            self.sync()
        if config.POLL_MINUTES and minuteOfDay % config.POLL_MINUTES == 0:
            self.poll()

    # ------------------------------------------------------------ Backend

    def sync(self) -> None:
        try:
            ensureObject(self.backend, config.objectKey, config.objectName)
        except BackendError as e:
            print("objekt nicht abgeglichen", config.objectKey, e)
            return
        self.items.update(syncItems(self.backend, list(self.devices.values()), config.objectKey))

    # ------------------------------------------------------------ Abfrage

    def poll(self) -> None:
        if not self.cloud.configured():
            return
        for devId, dev in self.devices.items():
            if dev["mode"] != "cloud":
                continue          # lokal kommt in einem späteren Schritt
            try:
                status = self.cloud.status(dev["tuya_id"])
            except TuyaCloudError as e:
                print("tuya abfrage fehlgeschlagen", devId, e)
                continue
            for code, value in status.items():
                if dev["codes"] and code not in dev["codes"]:
                    continue
                self.publish(devId, code, normalize(value, dev["scale"].get(code, 0)))

    def publish(self, devId: str, code: str, value) -> None:
        """Wert senden, wenn er sich geändert hat: MQTT tuya/<id>/<code> + Influx, dazu State im Backend."""
        code = topicFromName(code)
        if self.last.get((devId, code)) == value:
            return
        self.last[(devId, code)] = value
        self.send.sendSingle(SendData(topicFromList([config.topic, devId, code]), value))
        item = self.items.get(devId)
        if item is None:
            return
        try:
            state = ensureState(self.backend, item, code)
            if (state.value or "") != str(value):
                self.backend.set_state_value(state.key, value)
                state.value = str(value)
        except BackendError as e:
            print("state nicht gesetzt", item.key, code, e)

    # ------------------------------------------------------------ Befehle

    def command(self, devId: str, code: str, value) -> None:
        """tuya/<id>/<code>/set – kommt mit den Geräten am Strom (Entfeuchter, Steckdosen)."""
        print("befehl noch nicht umgesetzt:", devId, code, value)
