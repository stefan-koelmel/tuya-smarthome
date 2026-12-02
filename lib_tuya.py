"""Der Dienst: Geräte abfragen, Werte per MQTT/Influx senden und ins smarthome-backend schreiben."""

import time

from lib_backend import BackendClient, BackendError
from lib_send import Send, SendData

import config
from lib_tuya_cloud import TuyaCloud, TuyaCloudError
from lib_tuya_local import LocalDevice, LocalDeviceError, convertCommand, tinytuyaDevice
from lib_tuya_to_backend import ensureObject, syncItems


def normalize(value, scale: float = 0):
    """Tuya-Wert für MQTT/Influx: bool -> 1/0, skalierte Zahlen geteilt (110 / 10 -> 11.0)."""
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
        self.settingValues = {}   # (id, name) -> Wert der Einstellung (Text, wie im Backend)
        self.controlling = False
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
        for devId, item in self.items.items():
            for name in self.devices[devId]["settings"]:
                setting = item.setting(name)
                if setting is not None:
                    self.settingValues[(devId, name)] = setting.value or ""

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
            self.publish(dev, name, normalize(value, dev["states"][name].get("scale", 0)))
        if dev["type"] == "dehumidifier":
            self.controlDehumidifier(devId)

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

    def command(self, parts: list, value: str) -> None:
        """tuya/<typ>/<id>/<state>/set aus MQTT (Text)."""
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
            self.setState(devId, name, convertCommand(value, spec.get("valueType")))
        except ValueError as e:
            print("befehl fehlgeschlagen", "/".join(parts), value, e)

    def setState(self, devId: str, name: str, value) -> bool:
        """Wert ans Gerät: lokal per DP, sonst über die Cloud. Danach sofort neu lesen."""
        dev = self.devices[devId]
        spec = dev["states"][name]
        tuyaValue = value
        if spec.get("scale") and isinstance(value, (int, float)) and not isinstance(value, bool):
            tuyaValue = int(round(value * spec["scale"]))
        try:
            if dev["mode"] == "local":
                self.localDevice(devId).set(spec["code"], tuyaValue)
                print("befehl lokal", devId, spec["code"], tuyaValue)
                self.apply(devId, self.localDevice(devId).status())
            else:
                self.cloud.command(dev["tuya_id"], spec["code"], tuyaValue)
                print("befehl cloud", devId, spec["code"], tuyaValue)
                self.apply(devId, self.cloud.status(dev["tuya_id"]))
            return True
        except (LocalDeviceError, TuyaCloudError, OSError) as e:
            self.local.pop(devId, None)
            print("befehl fehlgeschlagen", devId, name, value, e)
            return False

    # ------------------------------------------------------------ Einstellungen

    def settingChanged(self, devType: str, devId: str, name: str, value: str) -> None:
        """tuya/<typ>/<id>/settings/<name>/set: das Backend hat den Wert schon gespeichert, hier nur übernehmen."""
        dev = self.devices.get(devId)
        if dev is None or dev["type"] != devType or name not in dev["settings"]:
            return                    # tuyaId/connection gehören der Config
        self.settingValues[(devId, name)] = value
        print("einstellung", devId, name, value)
        if dev["type"] == "dehumidifier":
            self.controlDehumidifier(devId)

    def settingInt(self, devId: str, name: str) -> int:
        try:
            return int(float(self.settingValues.get((devId, name)) or 0))
        except ValueError:
            return 0

    def controlDehumidifier(self, devId: str) -> None:
        """Hysterese: ein ab powerOnHumidity, aus ab powerOffHumidity. Aus, solange nicht on > off > 0.
        Schaltet nur bei Erreichen der Grenzen; dazwischen bleibt, was in der App oder am Gerät gewählt wurde."""
        if self.controlling:
            return
        on, off = self.settingInt(devId, "powerOnHumidity"), self.settingInt(devId, "powerOffHumidity")
        humidity, power = self.last.get((devId, "humidity")), self.last.get((devId, "power"))
        if not (on > off > 0) or humidity is None or power is None:
            return
        wanted = None
        if humidity >= on and not power:
            wanted = True
        elif humidity <= off and power:
            wanted = False
        if wanted is None:
            return
        print("regelung %s: feuchte %s%%, ein ab %s, aus ab %s -> %s" % (devId, humidity, on, off, "an" if wanted else "aus"))
        self.controlling = True
        try:
            self.setState(devId, "power", wanted)
        finally:
            self.controlling = False
