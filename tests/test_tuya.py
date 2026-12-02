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
from lib_tuya_config import parseDevices, slug  # noqa: E402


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
            {"name": "Wiese vorne", "type": "soil-sensor", "tuya_id": "bf1",
             "states": {"temperature": {"scale": 100}, "battery": None, "light": {"code": "illumination"}}},
            {"name": "Wiese vorne", "type": "soil-sensor"},            # doppelt
            {"name": "Rabatte vorne", "id": "rabatte", "type": "soil-sensor"},
            {"name": "Aus", "type": "soil-sensor", "enabled": False},
            {"name": "Komisch", "type": "fernseher"},
            {"name": "Hobbykeller", "type": "dehumidifier", "mode": "zigbee"},
        ]})
        self.assertEqual([d["id"] for d in devs], ["wiese-vorne", "rabatte"])
        wiese, rabatte = devs
        self.assertEqual(wiese["key"], "wiese_vorne")
        self.assertEqual(wiese["topic"], "soil-sensor/wiese-vorne")
        self.assertEqual(wiese["states"]["temperature"], {"code": "va_temperature", "valueType": "float",
                                                          "valueUnit": "°C", "mode": "read", "scale": 100})
        self.assertNotIn("battery", wiese["states"])
        self.assertEqual(wiese["states"]["light"]["valueType"], "string")
        self.assertEqual(rabatte["tuya_id"], "")
        self.assertIn("battery", rabatte["states"])      # Typ-Standard nicht verändert

    def test_slug(self):
        self.assertEqual(slug("Büro Süd-Ost 2"), "buero-sued-ost-2")
        self.assertEqual(slug("wiese-vorne", "_"), "wiese_vorne")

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

    def patch_setting(self, key, **ch):
        for k, v in ch.items():
            setattr(self.settings[key], k, v)


class FakeSend:
    def __init__(self):
        self.sent = []

    def sendSingle(self, data):
        self.sent.append((data.measurement, data.value))


class FakeCloud:
    def __init__(self, status, dps=None, keys=None):
        self._status = status
        self._dps = dps or {}
        self._keys = keys or {}
        self.commands = []

    def devices(self):
        return [{"id": i, "local_key": k} for i, k in self._keys.items()]

    def dps(self, tuyaId):
        return dict(self._dps.get(tuyaId, {}))

    def command(self, tuyaId, code, value):
        self.commands.append((tuyaId, code, value))

    def configured(self):
        return True

    def status(self, tuyaId):
        return dict(self._status[tuyaId])


DEVICES = {"devices": [
    {"name": "Wiese vorne", "type": "soil-sensor", "tuya_id": "bf1"},
    {"name": "Rabatte vorne", "id": "rabatte", "type": "soil-sensor"},
    {"name": "Entfeuchter Hobbykeller", "id": "hobbykeller", "type": "dehumidifier", "tuya_id": "bf9"},
]}


class ServiceTest(unittest.TestCase):
    def test_backend_structure(self):
        backend = FakeBackend()
        service = TuyaService(parseDevices(DEVICES), FakeCloud({"bf1": {}, "bf9": {}}), backend)
        service.start(FakeSend(), None)

        obj = backend.objects["tuya"]
        self.assertEqual((obj.name, obj.mqttTopic), ("Tuya", "tuya"))
        self.assertEqual(sorted(backend.items), ["tuya.hobbykeller", "tuya.rabatte", "tuya.wiese_vorne"])
        wiese = backend.items["tuya.wiese_vorne"]
        self.assertEqual((wiese.name, wiese.mqttTopic, wiese.type), ("Wiese vorne", "soil-sensor/wiese-vorne", "soil-sensor"))
        self.assertEqual(backend.items["tuya.hobbykeller"].mqttTopic, "dehumidifier/hobbykeller")

        self.assertEqual(sorted(k for k in backend.states if k.startswith("tuya.rabatte.")),
                         ["tuya.rabatte.battery", "tuya.rabatte.batteryState", "tuya.rabatte.humidity", "tuya.rabatte.temperature"])
        temp = backend.states["tuya.wiese_vorne.temperature"]
        self.assertEqual((temp.mqttTopic, temp.valueType, temp.valueUnit, temp.mode), ("temperature", "float", "°C", "read"))
        power = backend.states["tuya.hobbykeller.power"]
        self.assertEqual((power.valueType, power.mode, power.valueUnit), ("boolean", "write", None))
        self.assertEqual(len([k for k in backend.states if k.startswith("tuya.hobbykeller.")]), 9)

        self.assertEqual(backend.settings["tuya.wiese_vorne.setting.tuyaId"].value, "bf1")
        self.assertEqual(backend.settings["tuya.rabatte.setting.tuyaId"].value, "")
        self.assertEqual(backend.settings["tuya.hobbykeller.setting.connection"].value, "cloud")

        # zweiter Start: nichts doppelt, nichts geändert
        before = (len(backend.items), len(backend.states), len(backend.settings))
        TuyaService(parseDevices(DEVICES), FakeCloud({"bf1": {}, "bf9": {}}), backend).start(FakeSend(), None)
        self.assertEqual((len(backend.items), len(backend.states), len(backend.settings)), before)

    def test_values(self):
        backend = FakeBackend()
        cloud = FakeCloud({"bf1": {"va_humidity": 34, "va_temperature": 110, "battery_percentage": 59, "battery_state": "middle",
                                   "temp_unit_convert": "c"},
                           "bf9": {"switch": True, "humidity_indoor": 62, "remind": "off"}})
        service = TuyaService(parseDevices(DEVICES), cloud, backend)
        send = FakeSend()
        service.start(send, None)

        self.assertIn(("tuya.soil-sensor.wiese-vorne.temperature", 11.0), send.sent)
        self.assertIn(("tuya.dehumidifier.hobbykeller.power", 1), send.sent)
        self.assertIn(("tuya.soil-sensor.wiese-vorne.batteryState", "middle"), send.sent)
        self.assertNotIn("temp_unit_convert", str(send.sent))     # nicht zugeordnet: nur Log
        self.assertEqual(backend.states["tuya.wiese_vorne.humidity"].value, "34")
        self.assertEqual(backend.states["tuya.hobbykeller.humidity"].value, "62")

        # gleiche Werte: nichts Neues; geänderter Wert: nur der
        send.sent.clear()
        backend.setValues.clear()
        service.poll()
        self.assertEqual(send.sent, [])
        cloud._status["bf1"]["va_humidity"] = 40
        service.poll()
        self.assertEqual(send.sent, [("tuya.soil-sensor.wiese-vorne.humidity", 40)])
        self.assertEqual(backend.setValues, [("tuya.wiese_vorne.humidity", 40)])

    def test_mqtt_topic(self):
        from lib_send import SendData
        self.assertEqual(SendData("tuya.soil-sensor.wiese-vorne.temperature", 1).getMqttData(),
                         {"tuya/soil-sensor/wiese-vorne/temperature": 1})


class FakeTinyTuya:
    """Wie tinytuya.Device: status() -> {"dps": {...}}, set_value(dp, wert)."""

    def __init__(self, dps):
        self.dps = dps
        self.sets = []
        self.fail = False

    def status(self):
        if self.fail:
            return {"Error": "Network Error: Unable to Connect", "Err": "901"}
        return {"dps": dict(self.dps)}

    def set_value(self, dp, value):
        self.sets.append((dp, value))
        self.dps[str(dp)] = value
        return {"dps": {str(dp): value}}


LOCAL_DEVICES = {"devices": [
    {"name": "Entfeuchter Hobbykeller", "id": "hobbykeller", "type": "dehumidifier", "tuya_id": "bf9",
     "mode": "local", "ip": "172.16.30.161"},
]}


class LocalTest(unittest.TestCase):
    def setUp(self):
        self.tiny = FakeTinyTuya({"1": True, "4": 60, "6": 62, "7": 15, "101": "x"})
        self.made = []

        def factory(dev, key):
            self.made.append((dev["ip"], dev["version"], key))
            return self.tiny

        self.cloud = FakeCloud({}, dps={"bf9": {"switch": "1", "dehumidify_set_value": "4",
                                                "humidity_indoor": "6", "temp_indoor": "7"}},
                               keys={"bf9": "geheim"})
        self.backend = FakeBackend()
        self.send = FakeSend()
        self.service = TuyaService(parseDevices(LOCAL_DEVICES), self.cloud, self.backend, factory)
        self.service.start(self.send, None)

    def test_status(self):
        self.assertEqual(self.made, [("172.16.30.161", "3.3", "geheim")])
        self.assertIn(("tuya.dehumidifier.hobbykeller.power", 1), self.send.sent)
        self.assertIn(("tuya.dehumidifier.hobbykeller.humidity", 62), self.send.sent)
        self.assertNotIn("dp_101", str(self.send.sent))
        self.assertEqual(self.backend.states["tuya.hobbykeller.target"].value, "60")

    def test_command(self):
        self.send.sent.clear()
        self.service.command(["dehumidifier", "hobbykeller", "power"], "0")
        self.service.command(["dehumidifier", "hobbykeller", "target"], "55")
        self.service.command(["dehumidifier", "hobbykeller", "humidity"], "10")    # nur lesbar
        self.service.command(["dehumidifier", "hobbykeller", "power"], "vielleicht")
        self.assertEqual(self.tiny.sets, [(1, False), (4, 55)])
        self.assertEqual(self.send.sent, [("tuya.dehumidifier.hobbykeller.power", 0),
                                          ("tuya.dehumidifier.hobbykeller.target", 55)])

    def test_reconnect(self):
        self.tiny.fail = True
        self.service.pollLocal()
        self.assertNotIn("hobbykeller", self.service.local)
        self.tiny.fail = False
        self.tiny.dps["6"] = 58
        self.service.pollLocal()
        self.assertEqual(len(self.made), 2)
        self.assertEqual(self.backend.states["tuya.hobbykeller.humidity"].value, "58")

    def test_settings_created_not_overwritten(self):
        on = self.backend.settings["tuya.hobbykeller.setting.powerOnHumidity"]
        self.assertEqual((on.value, on.valueType, on.valueUnit), ("0", "integer", "%"))
        on.value = "73"                        # in der App geändert
        self.service.sync()
        self.assertEqual(self.backend.settings["tuya.hobbykeller.setting.powerOnHumidity"].value, "73")
        self.assertEqual(self.service.settingInt("hobbykeller", "powerOnHumidity"), 73)

    def test_hysteresis(self):
        self.tiny.dps.update({"1": False, "6": 70})
        self.service.pollLocal()
        self.service.settingChanged("dehumidifier", "hobbykeller", "powerOnHumidity", "73")
        self.assertEqual(self.tiny.sets, [])                         # aus solange powerOff fehlt
        self.service.settingChanged("dehumidifier", "hobbykeller", "powerOffHumidity", "63")
        self.assertEqual(self.tiny.sets, [])                         # 70: zwischen den Grenzen, bleibt aus
        self.tiny.dps["6"] = 74
        self.service.pollLocal()
        self.assertEqual(self.tiny.sets, [(1, True)])
        self.tiny.dps["6"] = 66
        self.service.pollLocal()
        self.assertEqual(self.tiny.sets, [(1, True)])                # 66: bleibt an
        self.tiny.dps["6"] = 63
        self.service.pollLocal()
        self.assertEqual(self.tiny.sets, [(1, True), (1, False)])
        self.service.settingChanged("dehumidifier", "hobbykeller", "powerOnHumidity", "0")
        self.tiny.dps["6"] = 90
        self.service.pollLocal()
        self.assertEqual(len(self.tiny.sets), 2)                     # 0 = Regelung aus

    def test_cloud_command(self):
        devs = parseDevices(DEVICES)
        cloud = FakeCloud({"bf1": {}, "bf9": {"switch": False}})
        service = TuyaService(devs, cloud, FakeBackend())
        service.start(FakeSend(), None)
        service.command(["dehumidifier", "hobbykeller", "power"], "1")
        self.assertEqual(cloud.commands, [("bf9", "switch", True)])


if __name__ == "__main__":
    unittest.main()
