"""Gerätetypen: welche States ein Gerät im Backend und im MQTT hat und aus welchem Tuya-Code sie kommen.

MQTT: tuya/<typ>/<id>/<state>, z. B. tuya/soil-sensor/wiese-vorne/temperature
Die Tuya-Codes sind die üblichen der Kategorie. Was ein Gerät wirklich meldet, zeigt tools/list_devices.py;
abweichende Codes oder Skalierungen stehen je Gerät in devices.yaml (states: …).

Felder je State:
    code       Tuya-Code (Status bzw. Befehl)
    valueType  boolean | integer | float | string (wie im smarthome-backend)
    valueUnit  Einheit für die App
    mode       read = nur Istwert, write = App darf setzen (Backend sendet dann <topic>/set)
    scale      Tuya-Wert wird geteilt (temp 110, scale 10 -> 11.0)

Settings je Typ (zusätzlich zu tuyaId und connection): stellt der Benutzer in der App ein. Der Dienst legt sie mit
`default` an und überschreibt sie nie; Änderungen kommen per MQTT (<topic>/settings/<name>/set).
"""

TYPES = {
    "soil-sensor": {
        "name": "Bodenfeuchtesensor",
        "states": {
            # WiFi soil sensor (Kategorie wsdcg): va_temperature in Zehntel Grad
            "humidity":     {"code": "va_humidity",        "valueType": "integer", "valueUnit": "%",  "mode": "read"},
            "temperature":  {"code": "va_temperature",     "valueType": "float",   "valueUnit": "°C", "mode": "read", "scale": 10},
            "battery":      {"code": "battery_percentage", "valueType": "integer", "valueUnit": "%",  "mode": "read"},
            "batteryState": {"code": "battery_state",      "valueType": "string",  "valueUnit": "",   "mode": "read"},
        },
    },
    "dehumidifier": {
        "name": "Luftentfeuchter",
        "states": {
            "power":       {"code": "switch",               "valueType": "boolean", "valueUnit": "",   "mode": "write"},
            "humidity":    {"code": "humidity_indoor",      "valueType": "integer", "valueUnit": "%",  "mode": "read"},
            "temperature": {"code": "temp_indoor",          "valueType": "float",   "valueUnit": "°C", "mode": "read"},
            "target":      {"code": "dehumidify_set_value", "valueType": "integer", "valueUnit": "%",  "mode": "write"},
            "mode":        {"code": "mode",                 "valueType": "string",  "valueUnit": "",   "mode": "write"},
            "fan":         {"code": "fan_speed_enum",       "valueType": "string",  "valueUnit": "",   "mode": "write"},
            "fault":       {"code": "fault",                "valueType": "integer", "valueUnit": "",   "mode": "read"},
            "ion":         {"code": "anion",                "valueType": "boolean", "valueUnit": "",   "mode": "write"},
            "light":       {"code": "light_1",              "valueType": "boolean", "valueUnit": "",   "mode": "write"},
        },
        # Einschalten ab powerOnHumidity, ausschalten ab powerOffHumidity (Hysterese). 0 = aus.
        "settings": {
            "powerOnHumidity":  {"valueType": "integer", "valueUnit": "%", "default": 0},
            "powerOffHumidity": {"valueType": "integer", "valueUnit": "%", "default": 0},
        },
    },
}

# Tuya-Kategorie -> Typ, nur als Vorschlag in tools/list_devices.py
CATEGORIES = {
    "zwjcy": "soil-sensor",
    "wsdcg": "soil-sensor",     # eigentlich Temperatur/Feuchte allgemein; die WiFi-Bodensensoren melden sich so
    "cs": "dehumidifier",
}


def settingsFor(dev: dict) -> dict:
    return {name: dict(spec) for name, spec in (TYPES[dev["type"]].get("settings") or {}).items()}


def statesFor(dev: dict) -> dict:
    """States eines Geräts: Typ-Standard, überschrieben mit `states` aus devices.yaml.
    Ein Eintrag `name: null` in devices.yaml entfernt einen State."""
    result = {name: dict(spec) for name, spec in TYPES[dev["type"]]["states"].items()}
    for name, override in (dev.get("states") or {}).items():
        if override is None:
            result.pop(name, None)
        else:
            result[name] = dict(result.get(name, {"valueType": "string", "valueUnit": "", "mode": "read"}), **override)
    return result
