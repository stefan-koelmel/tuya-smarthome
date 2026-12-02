"""devices.yaml laden. Die übrigen Einstellungen stehen in config.py und der .env."""

from lib_send import topicFromName

MODES = ("cloud", "local")


def loadDevices(path: str) -> list:
    import yaml
    with open(path, encoding="utf-8") as f:
        return parseDevices(yaml.safe_load(f) or {})


def parseDevices(data: dict) -> list:
    """Liste der Geräte-Einträge (dicts) mit eingesetzten Standardwerten.
    Nicht aktivierte Geräte (enabled: false) sind nicht enthalten."""
    defaults = data.get("defaults") or {}
    result = []
    seen = set()
    for entry in data.get("devices") or []:
        dev = dict(defaults)
        dev.update(entry or {})
        devId = topicFromName(str(dev.get("id") or dev.get("name") or ""))
        if not devId:
            print("devices.yaml: Eintrag ohne Namen übersprungen", entry)
            continue
        if devId in seen:
            print("devices.yaml: id doppelt, übersprungen", devId)
            continue
        seen.add(devId)
        if dev.get("enabled", True) is False:
            continue
        if not dev.get("tuya_id"):
            print("devices.yaml: tuya_id fehlt, übersprungen", devId)
            continue
        dev["id"] = devId
        dev["tuya_id"] = str(dev["tuya_id"])
        dev["mode"] = str(dev.get("mode") or "cloud")
        if dev["mode"] not in MODES:
            print("devices.yaml: mode %s unbekannt, übersprungen" % dev["mode"], devId)
            continue
        dev["codes"] = [str(c) for c in (dev.get("codes") or [])]
        dev["scale"] = {str(k): float(v) for k, v in (dev.get("scale") or {}).items() if v}
        result.append(dev)
    return result
