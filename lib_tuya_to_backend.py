"""Abgleich devices.yaml -> Items im smarthome-backend (Objekt `tuya`).

Die Config ist die Quelle für Name, Typ und Tuya-ID. `active` und Raum gehören der App und werden
nicht überschrieben. States entstehen aus den Codes, die das Gerät meldet (z. B. humidity,
battery_percentage): Schlüssel tuya.<id>.<code>, mqttTopic <code>. Zusammen mit Objekt-Topic `tuya`
und Item-Topic `<id>` ergibt das im Backend tuya/<id>/<code> – dasselbe Topic, das der Dienst sendet.
"""

from lib_backend import BackendClient, BackendError, SmarthomeItem, SmarthomeObject, SmarthomeSetting, SmarthomeState, to_value

SETTINGS = {
    "tuyaId": lambda d: d["tuya_id"],
    "mode": lambda d: d["mode"],
}


def itemKey(dev: dict, objectKey: str = "tuya") -> str:
    return "%s.%s" % (objectKey, dev["id"])


def ensureObject(backend: BackendClient, objectKey: str, name: str) -> None:
    """Objekt anlegen, falls es fehlt. Objekt-Topic = Objekt-Schlüssel, damit die Topics tuya/<id>/<code> sind."""
    obj = backend.get_object(objectKey)
    if obj is None:
        backend.create_object(SmarthomeObject(key=objectKey, name=name, mqttTopic=objectKey))
        print("objekt angelegt", objectKey)
    elif obj.mqttTopic != objectKey:
        backend.patch_object(objectKey, mqttTopic=objectKey)
        print("objekt %s: mqttTopic gesetzt" % objectKey)


def syncItems(backend: BackendClient, devices: list, objectKey: str = "tuya") -> dict:
    """Items und Settings anlegen bzw. angleichen. Gibt {id: SmarthomeItem (mit States/Settings)} zurück."""
    result = {}
    for dev in devices:
        try:
            item = backend.get_item(itemKey(dev, objectKey), children=True)
            if item is None:
                item = _create(backend, dev, objectKey)
                print("item angelegt", item.key, dev["name"])
            else:
                _update(backend, item, dev)
            _ensureSettings(backend, item, dev)
            result[dev["id"]] = item
        except BackendError as e:
            print("item nicht abgeglichen", dev["id"], e)
    return result


def ensureState(backend: BackendClient, item: SmarthomeItem, code: str) -> SmarthomeState:
    """State tuya.<id>.<code> anlegen, falls das Gerät einen neuen Code meldet."""
    state = item.state(code)
    if state is None:
        state = backend.create_state(SmarthomeState(key=item.key + "." + code, item=item.key, value="",
                                                    mode="read", mqttTopic=code))
        item.states.append(state)
        print("state angelegt", state.key)
    elif state.mqttTopic != code:
        backend.patch_state(state.key, mqttTopic=code)
        state.mqttTopic = code
    return state


def _create(backend, dev, objectKey):
    item = SmarthomeItem(key=itemKey(dev, objectKey), object=objectKey, name=dev["name"],
                         mqttTopic=dev["id"], type="tuya", subType=dev.get("type"), active=1)
    created = backend.create_item(item)
    created.states, created.settings = [], []
    return created


def _update(backend, item, dev):
    wanted = {"name": dev["name"], "mqttTopic": dev["id"], "type": "tuya"}
    if dev.get("type"):
        wanted["subType"] = dev["type"]
    changes = {f: v for f, v in wanted.items() if getattr(item, f) != v}
    if changes:
        backend.patch_item(item.key, **changes)
        for f, v in changes.items():
            setattr(item, f, v)
        print("item geändert", item.key, changes)


def _ensureSettings(backend, item, dev):
    for name, getter in SETTINGS.items():
        value = to_value(getter(dev))
        setting = item.setting(name)
        if setting is None:
            created = backend.create_setting(SmarthomeSetting(key=item.key + ".setting." + name, item=item.key, value=value))
            item.settings.append(created)
        elif (setting.value or "") != value:
            backend.set_setting_value(setting.key, value)
            setting.value = value
