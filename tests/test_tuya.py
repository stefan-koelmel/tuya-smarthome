"""Tests ohne Netz, Broker und Backend.

    python3 -m unittest discover tests          (smarthome-pylib neben diesem Repo oder im PYTHONPATH)
    docker compose run --rm tuya python3 -m unittest discover tests
"""

import hashlib
import hmac
import os
import sys
import types
import unittest

_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _root)
sys.path.append(os.path.join(_root, "..", "smarthome-pylib"))

# lib_send braucht paho/influxdb nur für Send; für topicFromName/SendData reichen Platzhalter
for _name, _attr in (("lib_mqtt", "Mqtt"), ("lib_influx", "Influx"), ("lib_statistic", "Statistic"),
                     ("lib_datetime", "DateTime")):
    try:
        __import__(_name)
    except ImportError:
        sys.modules[_name] = types.SimpleNamespace(**{_attr: object})

from lib_backend import NotFound, SmarthomeItem, SmarthomeObject  # noqa: E402

import config  # noqa: E402
from lib_tuya import TuyaService, normalize  # noqa: E402
from lib_tuya_cloud import TuyaCloud, TuyaCloudError  # noqa: E402
from lib_tuya_config import parseDevices  # noqa: E402


class CloudSignTest(unittest.TestCase):
    def test_signed_path_sorts_query(self):
        self.assertEqual(TuyaCloud.signedPath("/v1.0/x", {"size": 100, "a": "b", "skip": None}),
                         "/v1.0/x?a=b&size=100")
        self.assertEqual(TuyaCloud.signedPath("/v1.0/x"), "/v1.0/x")

    def test_sign(self):
        cloud = TuyaCloud("id1", "secret1", "https://example")
        url = "/v1.0/token?grant_type=1"
        empty = hashlib.sha256(b"").hexdigest()
        self.assertEqual(empty, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        expected = hmac.new(b"secret1", ("id1" + "tok" + "123" + "n" + "GET\n" + empty + "\n\n" + url).encode(),
                            hashlib.sha256).hexdigest().upper()
        self.assertEqual(cloud.sign("GET", url, b"", "123", "n", "tok"), expected)

    def test_token_refresh_on_invalid_token(self):
        cloud = TuyaCloud("id", "secret", "https://example")
        calls = []

        def fake(method, path, params=None, body=None, token=""):
            calls.append((path, token))
            if path == "/v1.0/token":
                return {"access_token": "t%d" % len(calls), "expire_time": 7200}
            if token == "t1":
                raise TuyaCloudError(1010, "token invalid")
            return [{"code": "humidity", "value": 36}]

        cloud._call = fake
        self.assertEqual(cloud.status("dev1"), {"humidity": 36})
        self.assertEqual([c[0] for c in calls], ["/v1.0/token", "/v1.0/devices/dev1/status",
                                                  "/v1.0/token", "/v1.0/devices/dev1/status"])


class ConfigTest(unittest.TestCase):
    def test_parse(self):
        devs = parseDevices({"defaults": {"mode": "cloud"}, "devices": [
            {"name": "Wiese vorne", "tuya_id": "bf1", "scale": {"temp_current": 10}},
            {"name": "Wiese vorne", "tuya_id": "bf2"},           # doppelt
            {"name": "Ohne ID"},
            {"name": "Aus", "tuya_id": "bf3", "enabled": False},
            {"name": "Komisch", "tuya_id": "bf4", "mode": "zigbee"},
        ]})
        self.assertEqual([d["id"] for d in devs], ["wiese_vorne"])
        self.assertEqual(devs[0]["scale"], {"temp_current": 10.0})
        self.assertEqual(devs[0]["codes"], [])

    def test_normalize(self):
        self.assertEqual(normalize(True), 1)
        self.assertEqual(normalize(110, 10), 11.0)
        self.assertEqual(normalize("dry", 10), "dry")


class FakeBackend:
    """Backend im Speicher, gleiche Aufrufe wie BackendClient."""

    def __init__(self):
        self.objects, self.items, self.states, self.settings = {}, {}, {}, {}
        self.setValues = []

    def get_object(self, key):
        return self.objects.get(key)

    def create_object(self, obj):
        self.objects[obj.key] = obj
        return obj

    def patch_object(self, key, **ch):
        for k, v in ch.items():
            setattr(self.objects[key], k, v)

    def get_item(self, key, children=False):
        item = self.items.get(key)
        if item is None:
            return None
        copy = SmarthomeItem.from_dict(item.to_dict())
        copy.states = [s for s in self.states.values() if s.item == key]
        copy.settings = [s for s in self.settings.values() if s.item == key]
        return copy

    def create_item(self, item):
        self.items[item.key] = item
        return SmarthomeItem.from_dict(item.to_dict())

    def patch_item(self, key, **ch):
        for k, v in ch.items():
            setattr(self.items[key], k, v)

    def create_state(self, st):
        self.states[st.key] = st
        return st

    def patch_state(self, key, **ch):
        for k, v in ch.items():
            setattr(self.states[key], k, v)

    def set_state_value(self, key, value):
        if key not in self.states:
            raise NotFound(404, "fehlt", "PATCH", key)
        self.states[key].value = str(value)
        self.setValues.append((key, value))

    def create_setting(self, se):
        self.settings[se.key] = se
        return se

    def set_setting_value(self, key, value):
        self.settings[key].value = value


class FakeSend:
    def __init__(self):
        self.sent = []

    def sendSingle(self, data):
        self.sent.append((data.measurement, data.value))


class FakeCloud:
    def __init__(self, status):
        self._status = status

    def configured(self):
        return True

    def status(self, tuyaId):
        return dict(self._status[tuyaId])


class ServiceTest(unittest.TestCase):
    def test_sync_and_publish(self):
        devs = parseDevices({"devices": [{"name": "Wiese vorne", "tuya_id": "bf1", "type": "soil_sensor",
                                          "scale": {"temp_current": 10}}]})
        backend = FakeBackend()
        cloud = FakeCloud({"bf1": {"humidity": 36, "temp_current": 110, "battery_percentage": 59}})
        service = TuyaService(devs, cloud, backend)
        send = FakeSend()
        service.start(send, None)

        obj = backend.objects[config.objectKey]
        self.assertIsInstance(obj, SmarthomeObject)
        self.assertEqual(obj.mqttTopic, config.objectKey)
        key = config.objectKey + ".wiese_vorne"
        self.assertEqual(backend.items[key].subType, "soil_sensor")
        self.assertEqual(backend.settings[key + ".setting.tuyaId"].value, "bf1")
        self.assertEqual(backend.states[key + ".temp_current"].value, "11.0")
        self.assertEqual(backend.states[key + ".humidity"].mqttTopic, "humidity")
        self.assertIn((config.topic + ".wiese_vorne.humidity", 36), send.sent)

        # gleiche Werte: nichts Neues senden; geänderter Wert: nur der
        send.sent.clear()
        backend.setValues.clear()
        service.poll()
        self.assertEqual(send.sent, [])
        cloud._status["bf1"]["humidity"] = 40
        service.poll()
        self.assertEqual(send.sent, [(config.topic + ".wiese_vorne.humidity", 40)])
        self.assertEqual(backend.setValues, [(key + ".humidity", 40)])

        # zweiter Start mit vorhandenen Items legt nichts doppelt an
        service2 = TuyaService(devs, cloud, backend)
        service2.start(FakeSend(), None)
        self.assertEqual(len(backend.items), 1)


if __name__ == "__main__":
    unittest.main()
