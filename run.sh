#!/bin/bash
# Direkter Start auf dem Host (ohne Docker). Braucht: pip install -r requirements.txt
# ./run.sh                       Dienst
# ./run.sh tools/list_devices.py Geräte aus der Tuya-Cloud anzeigen
cd "$(dirname "$0")"
set -a; source .env; set +a
export PYTHONPATH="${PYTHONPATH:-$(cd ../smarthome-pylib && pwd)}"
exec python3 -u "${1:-app.py}" "${@:2}"
