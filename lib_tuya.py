"""Der Dienst: Geräte abfragen, Werte per MQTT/Influx senden und ins smarthome-backend schreiben."""

import time

from lib_backend import BackendClient, BackendError
from lib_send import Send, SendData

import config
from lib_tuya_cloud import TuyaCloud, TuyaCloudError
from lib_tuya_local import LocalDevice, LocalDeviceError, convertCommand, tinytuyaDevice
from lib_tuya_to_backend import ensureObject, syncItems


def toNumber(value: str, valueType: str):
    """Zahl oder Schalter, den die Cloud als Text liefert ("110", "true"). None, wenn es keine ist."""
    text = value.strip()
    if valueType == "boolean" and text.lower() in ("true", "false"):
        return text.lower() == "true"
    try:
        number = float(text)
        return int(number) if number.is_integer() else number
    except (ValueError, OverflowError):
        return None


def normalize(value, scale: float = 0, valueType: str = ""):
    """Tuya-Wert für MQTT/Influx: bool -> 1/0, skalierte Zahlen geteilt (110 / 10 -> 11.0).

    Die Cloud liefert Zahlen manchmal als Text. Die müssen Zahlen werden, sonst bleibt der Wert unskaliert und
    Influx legt das Feld als Text an (danach wird jede echte Zahl abgelehnt). Unlesbares ergibt None.
    """
    if isinstance(value, str) and valueType in ("integer", "float", "boolean"):
        value = toNumber(value, valueType)
    if isinstance(value, bool):
        return 1 if value else 0
    if scale and isinstance(value, (int, float)):
        return round(value / scale, 3)
    return value


class TuyaService:
    def __init__(self, devices: list, cloud: TuyaCloud, backend: BackendClient, localFactory=tinytuyaDevice):
        self.devices = {d["id"]: d for d in devices}
        self.localFactory = localFactory
        self.local = {}         # id -> LocalDevice, beim ersten Abfragen verbunden
        self.localFailed = set()  # ids, deren letzter lokaler Versuch fehlschlug (nur Wechsel ins Log)
        self.nextLocalPoll = 0.0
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
        self.pollLocal()

    def loop(self) -> None:
        """Aus der Hauptschleife, jede Sekunde: Geräte im LAN alle LOCAL_POLL_SECONDS abfragen."""
        if time.time() >= self.nextLocalPoll:
            self.pollLocal()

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
                continue          # lokale Geräte: pollLocal
            try:
                status = self.cloud.status(dev["tuya_id"])
            except TuyaCloudError as e:
                print("tuya abfrage fehlgeschlagen", devId, e)
                continue
            self.apply(devId, status)

    # ------------------------------------------------------------ lokal

    def pollLocal(self) -> None:
        self.nextLocalPoll = time.time() + config.LOCAL_POLL_SECONDS
        for devId, dev in self.devices.items():
            if dev["mode"] != "local" or not dev["tuya_id"]:
                continue
            try:
                self.apply(devId, self.localDevice(devId).status())
                if devId in self.localFailed:
                    self.localFailed.discard(devId)
                    print("lokal wieder erreichbar", devId)
            except (LocalDeviceError, TuyaCloudError, OSError, ValueError) as e:
                self.local.pop(devId, None)        # nächstes Mal neu verbinden (Schlüssel/DPs neu holen)
                if devId not in self.localFailed:
                    self.localFailed.add(devId)
                    print("lokal nicht erreichbar", devId, dev["ip"], e)

    def localDevice(self, devId: str) -> LocalDevice:
        """Verbindung zum Gerät, beim ersten Mal mit Schlüssel (Cloud) und DP-Zuordnung (devices.yaml, sonst Cloud)."""
        if devId in self.local:
            return self.local[devId]
        dev = self.devices[devId]
        key = self.cloudLocalKey(dev)
        if not key:
            raise LocalDeviceError("kein local_key aus der Cloud")
        dps = dev["dps"] or (self.cloud.dps(dev["tuya_id"]) if self.cloud.configured() else {})
        if not dps:
            raise LocalDeviceError("keine DP-Zuordnung (dps in devices.yaml oder Cloud)")
        self.local[devId] = LocalDevice(dev, key, dps, self.localFactory)
        print("lokal verbunden", devId, dev["ip"], "dps", dps)
        return self.local[devId]

    def cloudLocalKey(self, dev: dict) -> str:
        if not self.cloud.configured():
            return ""
        for d in self.cloud.devices():
            if d.get("id") == dev["tuya_id"]:
                return d.get("local_key") or ""
        return ""

    # ------------------------------------------------------------ Werte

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
            spec = dev["states"][name]
            result = normalize(value, spec.get("scale", 0), spec.get("valueType", ""))
            if result is None:
                print("wert unlesbar: %s %s=%r" % (devId, code, value))
                continue
            self.publish(dev, name, result)

    def publish(self, dev: dict, name: str, value) -> None:
        """Wert senden, wenn er sich geändert hat: MQTT tuya/<typ>/<id>/<state> + Influx, dazu State im Backend."""
        if self.last.get((dev["id"], name)) == value:
            return
        self.last[(dev["id"], name)] = value
        # Measurement mit Punkten, SendData macht daraus das MQTT-Topic mit /
        try:
            self.send.sendSingle(SendData(".".join([config.topic, dev["type"], dev["id"], name]), value))
        except Exception as e:      # z. B. Influx nicht erreichbar oder anderer Feldtyp: Dienst läuft weiter
            print("senden fehlgeschlagen", dev["id"], name, value, e)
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

    def command(self, parts: list, value: str) -> None:
        """tuya/<typ>/<id>/<state>/set: lokal per DP, sonst über die Cloud. Danach sofort neu lesen."""
        devType, devId, name = parts
        dev = self.devices.get(devId)
        spec = dev["states"].get(name) if dev and dev["type"] == devType else None
        if spec is None or not spec.get("code"):
            print("befehl unbekannt:", "/".join(parts), value)
            return
        if spec.get("mode") != "write":
            print("befehl abgelehnt, nur lesbar:", "/".join(parts), value)
            return
        try:
            tuyaValue = convertCommand(value, spec.get("valueType"))
            if spec.get("scale") and isinstance(tuyaValue, (int, float)):
                tuyaValue = int(round(tuyaValue * spec["scale"]))
            if dev["mode"] == "local":
                self.localDevice(devId).set(spec["code"], tuyaValue)
                print("befehl lokal", devId, spec["code"], tuyaValue)
                self.apply(devId, self.localDevice(devId).status())
            else:
                self.cloud.command(dev["tuya_id"], spec["code"], tuyaValue)
                print("befehl cloud", devId, spec["code"], tuyaValue)
                self.apply(devId, self.cloud.status(dev["tuya_id"]))
        except (ValueError, LocalDeviceError, TuyaCloudError, OSError) as e:
            self.local.pop(devId, None)
            print("befehl fehlgeschlagen", "/".join(parts), value, e)
