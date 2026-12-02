"""devices.yaml laden. Die übrigen Einstellungen stehen in config.py und der .env."""

import re

from lib_tuya_types import TYPES, settingsFor, statesFor

MODES = ("cloud", "local")


def slug(name: str, sep: str = "-") -> str:
    """Name -> Teil eines Topics bzw. Schlüssels: "Wiese vorne" -> wiese-vorne, "Büro Süd" -> buero-sued.
    sep="_" für Backend-Schlüssel (wiese_vorne)."""
    t = (name or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", sep, t).strip(sep)


def loadDevices(path: str) -> list:
    import yaml
    with open(path, encoding="utf-8") as f:
        return parseDevices(yaml.safe_load(f) or {})


def parseDevices(data: dict) -> list:
    """Liste der Geräte-Einträge (dicts) mit eingesetzten Standardwerten.
    Nicht aktivierte Geräte (enabled: false) sind nicht enthalten. Geräte ohne tuya_id werden im Backend
    angelegt, aber nicht abgefragt."""
    defaults = data.get("defaults") or {}
    result = []
    seen = set()
    for entry in data.get("devices") or []:
        dev = dict(defaults)
        dev.update(entry or {})
        devId = slug(str(dev.get("id") or dev.get("name") or ""))
        if not devId:
            print("devices.yaml: Eintrag ohne Namen übersprungen", entry)
            continue
        if devId in seen:
            print("devices.yaml: id doppelt, übersprungen", devId)
            continue
        seen.add(devId)
        if dev.get("enabled", True) is False:
            continue
        dev["type"] = slug(str(dev.get("type") or ""))
        if dev["type"] not in TYPES:
            print("devices.yaml: type %r unbekannt (%s), übersprungen" % (dev["type"], ", ".join(TYPES)), devId)
            continue
        dev["mode"] = str(dev.get("mode") or "cloud")
        if dev["mode"] not in MODES:
            print("devices.yaml: mode %s unbekannt, übersprungen" % dev["mode"], devId)
            continue
        dev["id"] = devId
        dev["key"] = slug(devId, "_")                   # Item tuya.<key>, z. B. tuya.wiese_vorne
        dev["topic"] = dev["type"] + "/" + devId        # Item-Topic, z. B. soil-sensor/wiese-vorne
        dev["name"] = str(dev.get("name") or devId)
        dev["tuya_id"] = str(dev.get("tuya_id") or "")
        dev["states"] = statesFor(dev)
        dev["settings"] = settingsFor(dev)
        dev["ip"] = str(dev.get("ip") or "")
        dev["version"] = str(dev.get("version") or "3.3")
        dev["dps"] = {str(k): str(v) for k, v in (dev.get("dps") or {}).items()}
        if dev["mode"] == "local" and not dev["ip"]:
            print("devices.yaml: mode local ohne ip, nehme cloud", devId)
            dev["mode"] = "cloud"
        result.append(dev)
    return result
