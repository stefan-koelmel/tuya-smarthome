"""Alle Geräte aus der Tuya-Cloud anzeigen, im Format von devices.yaml.

    docker compose run --rm tuya python3 tools/list_devices.py
    ./run.sh tools/list_devices.py        (direkt auf dem Host)

Nur lesen, ändert nichts. local_key und IP stehen nicht in der Ausgabe (die kommen für den lokalen Betrieb später
in die .env bzw. werden dann direkt geholt).
"""

import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
_root = os.path.dirname(_here)
sys.path.insert(0, _root)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(_root, ".env"))
except ImportError:
    pass

from lib_tuya_cloud import TuyaCloud, TuyaCloudError  # noqa: E402
from lib_tuya_types import CATEGORIES  # noqa: E402


def main():
    cloud = TuyaCloud()
    if not cloud.configured():
        sys.exit("TUYA_ACCESS_ID / TUYA_ACCESS_SECRET fehlen in der .env")
    try:
        devices = cloud.devices()
    except TuyaCloudError as e:
        sys.exit("Tuya-Cloud: %s" % e)
    print("# %d Geräte in der Tuya-Cloud (%s)" % (len(devices), cloud.endpoint))
    print("devices:")
    for d in sorted(devices, key=lambda d: d.get("name") or ""):
        status = {s.get("code"): s.get("value") for s in d.get("status") or []}
        print("  - name: %s" % (d.get("name") or d.get("id")))
        print("    type: %s" % CATEGORIES.get(d.get("category"), "?"))
        print("    tuya_id: %s" % d.get("id"))
        print("    # %s, Kategorie %s, %s" % (d.get("product_name") or "?", d.get("category") or "?",
                                             "online" if d.get("online") else "offline"))
        if status:
            print("    # meldet: %s" % ", ".join("%s=%s" % kv for kv in status.items()))


if __name__ == "__main__":
    main()
