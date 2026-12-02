import os
import sys
from dotenv import load_dotenv

# Start direkt auf dem Host (python3 app.py): .env laden und smarthome-pylib in den Suchpfad.
# Im Container setzen docker-compose und PYTHONPATH das schon, load_dotenv ändert dann nichts.
_here = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_here, ".env"))
sys.path.append(os.path.join(_here, "..", "smarthome-pylib"))

import time

from lib_backend import BackendClient
from lib_datetime import DateTime
from lib_send import Send

import config
from lib_tuya import TuyaService
from lib_tuya_cloud import TuyaCloud
from lib_tuya_config import loadDevices

backend = BackendClient()   # URL/Token aus SMARTHOME_BACKEND_URL / SMARTHOME_BACKEND_TOKEN (Schreib-Token)
if not config.BACKEND_WRITE:
    backend.setWrite(False)  # BACKEND_WRITE=0: Anlegen und Setzen nur ins Log
service = TuyaService(loadDevices(config.DEVICES_FILE), TuyaCloud(), backend)


def sendMessageCallback(mqttTopic: str, value):
    """Befehle tuya/<typ>/<id>/<state>/set, Einstellungen tuya/<typ>/<id>/settings/<name>/set."""
    parts = mqttTopic.split("/")
    if not parts or parts[0] != config.topic or parts[-1] != "set":
        return
    if len(parts) == 5:
        service.command(parts[1:4], value)
    elif len(parts) == 6 and parts[3] == "settings":
        service.settingChanged(parts[1], parts[2], parts[4], value)


dt: DateTime = DateTime(service.onMinute)
send = Send(config.mqttConfig, config.influxConfig, sendMessageCallback, config.statisticData, dt)
send.mqttClient.setReceiveRetained(False)      # nur neue Befehle, keine alten vom Broker
service.start(send, dt)

try:
    while True:
        dt.loop()
        send.loop()
        service.loop()
        time.sleep(1)
except KeyboardInterrupt:
    print("Interrupt.")
