"""Der Dienst: Geräte abfragen, Werte per MQTT/Influx senden und ins smarthome-backend schreiben."""

from lib_backend import BackendClient, BackendError
from lib_send import Send, SendData

import config
from lib_tuya_cloud import TuyaCloud, TuyaCloudError
from lib_tuya_to_backend import ensureObject, syncItems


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
        self.last = {}          # (id, state) -> zuletzt gesendeter Wert
        self.unknown = set()    # (id, code), schon als „nicht zugeordnet“ gemeldet
        self.send = None
        self.dt = None

    def start(self, send: Send, dt) -> None:
        self.send, self.dt = send, dt
        if not self.cloud.configured():
            print("WARNUNG: TUYA_ACCESS_ID / TUYA_ACCESS_SECRET fehlen in der .env, keine Cloud-Abfrage")
        for d in self.devices.values():
            print("gerät %s/%s (%s)%s" % (config.topic, d["topic"], d["mode"],
                                       "" if d["tuya_id"] else ", ohne tuya_id: wird nicht abgefragt"))
        if not self.devices:
            print("keine Geräte in devices.yaml")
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
            ensureObject(self.backend, config.objectKey, config.objectName, config.topic)
        except BackendError as e:
            print("objekt nicht abgeglichen", config.objectKey, e)
            return
        self.items.update(syncItems(self.backend, list(self.devices.values()), config.objectKey))

    # ------------------------------------------------------------ Abfrage

    def poll(self) -> None:
        if not self.cloud.configured():
            return
        for devId, dev in self.devices.items():
            if dev["mode"] != "cloud" or not dev["tuya_id"]:
                continue          # lokal kommt in einem späteren Schritt
            try:
                status = self.cloud.status(dev["tuya_id"])
            except TuyaCloudError as e:
                print("tuya abfrage fehlgeschlagen", devId, e)
                continue
            self.apply(devId, status)

    def apply(self, devId: str, status: dict) -> None:
        """Tuya-Status {code: wert} auf die States des Geräts verteilen."""
        dev = self.devices[devId]
        byCode = {spec["code"]: name for name, spec in dev["states"].items() if spec.get("code")}
        for code, value in status.items():
            name = byCode.get(code)
            if name is None:
                if (devId, code) not in self.unknown:
                    self.unknown.add((devId, code))
                    print("nicht zugeordnet: %s %s=%r (in devices.yaml unter states eintragen)" % (devId, code, value))
                continue
            self.publish(dev, name, normalize(value, dev["states"][name].get("scale", 0)))

    def publish(self, dev: dict, name: str, value) -> None:
        """Wert senden, wenn er sich geändert hat: MQTT tuya/<typ>/<id>/<state> + Influx, dazu State im Backend."""
        if self.last.get((dev["id"], name)) == value:
            return
        self.last[(dev["id"], name)] = value
        # Measurement mit Punkten, SendData macht daraus das MQTT-Topic mit /
        self.send.sendSingle(SendData(".".join([config.topic, dev["type"], dev["id"], name]), value))
        item = self.items.get(dev["id"])
        state = item.state(name) if item else None
        if state is None:
            return
        try:
            if (state.value or "") != str(value):
                self.backend.set_state_value(state.key, value)
                state.value = str(value)
        except BackendError as e:
            print("state nicht gesetzt", state.key, e)

    # ------------------------------------------------------------ Befehle

    def command(self, parts: list, value) -> None:
        """tuya/<typ>/<id>/<state>/set – kommt mit den Geräten am Strom (Entfeuchter, Steckdosen)."""
        print("befehl noch nicht umgesetzt:", "/".join(parts), value)
