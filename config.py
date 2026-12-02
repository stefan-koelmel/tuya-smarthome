import os

# Topic und Objekt im smarthome-backend. Läuft der alte tuya-Container noch, hier z. B. "tuya2" setzen,
# damit sich alte und neue Items bzw. Topics nicht in die Quere kommen.
topic = os.environ.get("TUYA_TOPIC", "tuya")
objectKey = os.environ.get("TUYA_OBJECT", topic)
objectName = os.environ.get("TUYA_OBJECT_NAME", "Tuya")

_here = os.path.dirname(os.path.abspath(__file__))

DEVICES_FILE = os.environ.get("DEVICES_FILE", os.path.join(_here, "devices.yaml"))

# Abfrage der Cloud-Geräte alle N Minuten (Batteriesensoren melden ohnehin nur alle paar Minuten)
POLL_MINUTES = int(os.environ.get("POLL_MINUTES", "5"))
LOCAL_POLL_SECONDS = int(os.environ.get("LOCAL_POLL_SECONDS", "30"))   # Geräte im LAN (mode: local)
SYNC_EVERY_MINUTES = int(os.environ.get("SYNC_EVERY_MINUTES", "60"))   # Items erneut abgleichen

# Backend schreiben: 1 = Items/States anlegen und Werte setzen, 0 = nur ins Log (z. B. beim ersten Start)
BACKEND_WRITE = os.environ.get("BACKEND_WRITE", "1") not in ("0", "false", "no", "")

# Zugangsdaten kommen aus der .env (docker-compose reicht sie über env_file durch)
mqttConfig = {
    'server': os.environ.get("MQTT_URI", ""),
    'user': os.environ.get("MQTT_USER", ""),
    'password': os.environ.get("MQTT_PASSWORD", ""),
    'port': int(os.environ.get("MQTT_PORT", "1883")),
    'keepAlive': 3600,
    'retain': True,             # letzter Wert bleibt auf dem Broker, wichtig bei seltenen Batteriemeldungen
    'subscripeList': [
        topic + "/+/+/+/set",           # Befehle: tuya/<typ>/<id>/<state>/set
        topic + "/+/+/settings/+/set",  # Einstellungen aus der App: tuya/<typ>/<id>/settings/<name>/set
    ]
}

influxConfig = {
    'server': os.environ.get("INFLUX_URI", ""),
    'user': os.environ.get("INFLUX_USER", ""),
    'password': os.environ.get("INFLUX_PASSWORD", ""),
    'db': os.environ.get("INFLUX_DB", "db0")
} if os.environ.get("INFLUX_URI") else None

statisticData = {}
