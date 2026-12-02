"""Lokale Steuerung über das Tuya-Protokoll im LAN (tinytuya), für Geräte am Strom.

Lokal kennt ein Gerät nur DP-Nummern ("1": True), keine Codes. Die Zuordnung Code -> DP holt der Dienst aus der
Cloud (Schatten-Eigenschaften), abweichend oder ohne Cloud steht sie je Gerät in devices.yaml (`dps`).
Der local_key kommt aus der .env (TUYA_LOCAL_KEY_<ID>), sonst aus der Cloud-Geräteliste.

Achtung: Viele Tuya-Geräte erlauben lokal nur eine Verbindung. Läuft noch ein anderer Dienst (alter tuya-Container,
Home Assistant …) mit diesem Gerät, stören sie sich gegenseitig.
"""

import os
from typing import Any, Callable, Dict, Optional


def localKeyFromEnv(dev: dict) -> str:
    """TUYA_LOCAL_KEY_HOBBYKELLER für id hobbykeller (Bindestriche werden zu _)."""
    return os.environ.get("TUYA_LOCAL_KEY_" + dev["key"].upper(), "")


def tinytuyaDevice(dev: dict, localKey: str):
    import tinytuya
    d = tinytuya.Device(dev["tuya_id"], address=dev["ip"], local_key=localKey, version=float(dev["version"]))
    d.set_socketTimeout(5)
    d.set_socketRetryLimit(1)
    return d


class LocalDeviceError(Exception):
    pass


class LocalDevice:
    """Ein Gerät im LAN. dps: {code: dp-nummer als Text}."""

    def __init__(self, dev: dict, localKey: str, dps: Dict[str, str],
                 factory: Callable[[dict, str], Any] = tinytuyaDevice):
        self.dev = dev
        self.dps = {code: str(dp) for code, dp in dps.items()}
        self.codes = {dp: code for code, dp in self.dps.items()}
        self.device = factory(dev, localKey)

    def status(self) -> Dict[str, Any]:
        """{code: wert}. DPs ohne Code kommen als dp_<nummer>, damit sie im Log auffallen."""
        answer = self.device.status() or {}
        if "dps" not in answer:
            raise LocalDeviceError(answer.get("Error") or answer.get("Err") or str(answer))
        return {self.codes.get(str(dp), "dp_%s" % dp): value for dp, value in answer["dps"].items()}

    def set(self, code: str, value: Any) -> None:
        dp = self.dps.get(code)
        if dp is None:
            raise LocalDeviceError("keine DP-Nummer für %s" % code)
        answer = self.device.set_value(int(dp), value)
        if isinstance(answer, dict) and ("Error" in answer or "Err" in answer):
            raise LocalDeviceError(answer.get("Error") or answer.get("Err"))


def convertCommand(value: str, valueType: Optional[str]) -> Any:
    """Befehl aus MQTT (immer Text) in den Tuya-Wert: "1"/"true"/"on" -> True, "60" -> 60 …"""
    text = (value or "").strip()
    if valueType == "boolean":
        if text.lower() in ("1", "true", "on", "an", "ein"):
            return True
        if text.lower() in ("0", "false", "off", "aus"):
            return False
        raise ValueError("kein Schaltwert: %r" % value)
    if valueType == "integer":
        return int(float(text))
    if valueType == "float":
        return float(text)
    return text
