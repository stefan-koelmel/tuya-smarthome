"""Kleiner Client für die Tuya-Cloud (Tuya IoT Platform / OpenAPI).

Nur Standardbibliothek, wie lib_backend. Zugang aus der .env:

    TUYA_ACCESS_ID      Access ID / Client ID des Cloud-Projekts
    TUYA_ACCESS_SECRET  Access Secret / Client Secret
    TUYA_API_ENDPOINT   Rechenzentrum, Standard https://openapi.tuyaeu.com (Central Europe)

Das Token holt der Client selbst und erneuert es vor Ablauf bzw. wenn die Cloud es ablehnt.

Signatur (Tuya „new signature“, seit 2021):
    stringToSign = METHOD \\n SHA256(body) \\n (signierte Header, hier leer) \\n Pfad?sortierte Query
    sign = HMAC-SHA256(secret, clientId [+ accessToken] + t + nonce + stringToSign), hex, Großbuchstaben
"""

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

DEFAULT_ENDPOINT = "https://openapi.tuyaeu.com"
DEFAULT_TIMEOUT = 10.0

# Fehlercodes der Cloud, bei denen ein neues Token hilft
_TOKEN_ERRORS = {1010, 1011, 1012}


class TuyaCloudError(Exception):
    def __init__(self, code: Any, msg: str, method: str = "", path: str = ""):
        self.code = code
        self.msg = msg
        super().__init__("%s %s -> %s %s" % (method, path, code, msg))


class TuyaCloud:
    def __init__(self, accessId: Optional[str] = None, accessSecret: Optional[str] = None,
                 endpoint: Optional[str] = None, timeout: float = DEFAULT_TIMEOUT):
        self.accessId = accessId if accessId is not None else os.environ.get("TUYA_ACCESS_ID", "")
        self.accessSecret = accessSecret if accessSecret is not None else os.environ.get("TUYA_ACCESS_SECRET", "")
        self.endpoint = (endpoint or os.environ.get("TUYA_API_ENDPOINT") or DEFAULT_ENDPOINT).rstrip("/")
        self.timeout = timeout
        self.token = ""
        self.tokenExpires = 0.0      # time.time(), ab wann das Token neu geholt wird

    def configured(self) -> bool:
        return bool(self.accessId and self.accessSecret)

    # ------------------------------------------------------------ Signatur

    @staticmethod
    def signedPath(path: str, params: Optional[Dict[str, Any]] = None) -> str:
        """Pfad mit alphabetisch sortierter Query, so wie er signiert und aufgerufen wird."""
        query = sorted((k, str(v)) for k, v in (params or {}).items() if v is not None)
        if not query:
            return path
        return path + "?" + "&".join("%s=%s" % (k, v) for k, v in query)

    def sign(self, method: str, url: str, body: bytes, t: str, nonce: str, token: str = "") -> str:
        stringToSign = "\n".join([method.upper(), hashlib.sha256(body).hexdigest(), "", url])
        message = self.accessId + token + t + nonce + stringToSign
        return hmac.new(self.accessSecret.encode("utf-8"), message.encode("utf-8"),
                        hashlib.sha256).hexdigest().upper()

    # ------------------------------------------------------------ HTTP

    def _call(self, method: str, path: str, params: Optional[Dict[str, Any]] = None,
              body: Any = None, token: str = "") -> Any:
        url = self.signedPath(path, params)
        data = b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        t = str(int(time.time() * 1000))
        nonce = uuid.uuid4().hex
        headers = {
            "client_id": self.accessId,
            "t": t,
            "nonce": nonce,
            "sign_method": "HMAC-SHA256",
            "sign": self.sign(method, url, data, t, nonce, token),
        }
        if token:
            headers["access_token"] = token
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.endpoint + url, data=data if body is not None else None,
                                     headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise TuyaCloudError(e.code, e.read().decode("utf-8", "replace"), method, path) from None
        except (urllib.error.URLError, OSError) as e:
            raise TuyaCloudError(0, str(getattr(e, "reason", e)), method, path) from None
        answer = json.loads(raw.decode("utf-8")) if raw else {}
        if not answer.get("success", False):
            raise TuyaCloudError(answer.get("code"), answer.get("msg", ""), method, path)
        return answer.get("result")

    def refreshToken(self) -> None:
        result = self._call("GET", "/v1.0/token", {"grant_type": 1})
        self.token = result["access_token"]
        # 60 s vor Ablauf erneuern
        self.tokenExpires = time.time() + max(60, int(result.get("expire_time", 7200)) - 60)

    def request(self, method: str, path: str, params: Optional[Dict[str, Any]] = None, body: Any = None) -> Any:
        """Aufruf mit Token. Lehnt die Cloud das Token ab, wird es einmal neu geholt."""
        if not self.token or time.time() >= self.tokenExpires:
            self.refreshToken()
        try:
            return self._call(method, path, params, body, self.token)
        except TuyaCloudError as e:
            if e.code not in _TOKEN_ERRORS:
                raise
            self.refreshToken()
            return self._call(method, path, params, body, self.token)

    # ------------------------------------------------------------ Geräte

    def devices(self) -> List[Dict[str, Any]]:
        """Alle Geräte der mit dem Cloud-Projekt verknüpften App-Konten (Smart Life), mit Status."""
        result: List[Dict[str, Any]] = []
        lastRowKey = ""
        while True:
            page = self.request("GET", "/v1.0/iot-01/associated-users/devices",
                                {"size": 100, "last_row_key": lastRowKey or None}) or {}
            result.extend(page.get("devices") or [])
            lastRowKey = page.get("last_row_key") or ""
            if not page.get("has_more") or not lastRowKey:
                return result

    def status(self, deviceId: str) -> Dict[str, Any]:
        """Letzter Stand eines Geräts: {code: wert}, z. B. {"humidity": 36, "battery_percentage": 59}.
        Bei schlafenden Batteriegeräten ist das der Wert der letzten Meldung."""
        items = self.request("GET", "/v1.0/devices/%s/status" % urllib.parse.quote(deviceId, safe="")) or []
        return {s["code"]: s.get("value") for s in items if "code" in s}

    def dps(self, deviceId: str) -> Dict[str, str]:
        """Zuordnung Code -> DP-Nummer (Text) für die lokale Steuerung, aus den Schatten-Eigenschaften."""
        result = self.request("GET", "/v2.0/cloud/thing/%s/shadow/properties" % urllib.parse.quote(deviceId, safe="")) or {}
        return {p["code"]: str(p["dp_id"]) for p in result.get("properties") or [] if "code" in p and "dp_id" in p}

    def command(self, deviceId: str, code: str, value: Any) -> Any:
        """Befehl über die Cloud, z. B. command(id, "switch", True). Für Geräte am Strom später lokal."""
        return self.request("POST", "/v1.0/devices/%s/commands" % urllib.parse.quote(deviceId, safe=""),
                            body={"commands": [{"code": code, "value": value}]})
