"""Abgleich devices.yaml -> smarthome-backend.

    Objekt   tuya                      mqttTopic tuya
    Item     tuya.wiese_vorne          mqttTopic soil-sensor/wiese-vorne
    State    tuya.wiese_vorne.temperature   mqttTopic temperature   -> tuya/soil-sensor/wiese-vorne/temperature
    Setting  tuya.wiese_vorne.setting.tuyaId                         -> tuya/soil-sensor/wiese-vorne/settings/tuyaId

Die Config ist die Quelle für Name, Typ, Topics und die Beschreibung der States (valueType, valueUnit, mode).
`active` und Raum gehören der App, die Werte dem Dienst; beides wird beim Abgleich nicht angefasst.
"""

from lib_backend import BackendClient, BackendError, SmarthomeItem, SmarthomeObject, SmarthomeSetting, SmarthomeState, to_value

SETTINGS = {
    "tuyaId": lambda d: d["tuya_id"],
    "connection": lambda d: d["mode"],         # cloud | local
}

STATE_FIELDS = ("valueType", "valueUnit", "mode")


def itemKey(dev: dict, objectKey: str = "tuya") -> str:
    return "%s.%s" % (objectKey, dev["key"])


def ensureObject(backend: BackendClient, objectKey: str, name: str, topic: str) -> None:
    obj = backend.get_object(objectKey)
    if obj is None:
        backend.create_object(SmarthomeObject(key=objectKey, name=name, mqttTopic=topic))
        print("objekt angelegt", objectKey)
        return
    changes = {f: v for f, v in (("name", name), ("mqttTopic", topic)) if getattr(obj, f) != v}
    if changes:
        backend.patch_object(objectKey, **changes)
        print("objekt geändert", objectKey, changes)


def syncItems(backend: BackendClient, devices: list, objectKey: str = "tuya") -> dict:
    """Items, Settings und States anlegen bzw. angleichen. Gibt {id: SmarthomeItem (mit States/Settings)} zurück."""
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
            _ensureStates(backend, item, dev)
            result[dev["id"]] = item
        except BackendError as e:
            print("item nicht abgeglichen", dev["id"], e)
    return result


def _create(backend, dev, objectKey):
    item = SmarthomeItem(key=itemKey(dev, objectKey), object=objectKey, name=dev["name"],
                         mqttTopic=dev["topic"], type=dev["type"], active=1)
    created = backend.create_item(item)
    created.states, created.settings = [], []
    return created


def _update(backend, item, dev):
    wanted = {"name": dev["name"], "mqttTopic": dev["topic"], "type": dev["type"]}
    changes = {f: v for f, v in wanted.items() if getattr(item, f) != v}
    if changes:
        backend.patch_item(item.key, **changes)
        for f, v in changes.items():
            setattr(item, f, v)
        print("item geändert", item.key, changes)


def _ensureSettings(backend, item, dev):
    # Einstellungen des Typs gehören dem Benutzer: nur anlegen (mit default), Beschreibung angleichen, Wert nie
    for name, spec in dev["settings"].items():
        wanted = {"valueType": spec.get("valueType") or None, "valueUnit": spec.get("valueUnit") or None}
        setting = item.setting(name)
        if setting is None:
            created = backend.create_setting(SmarthomeSetting(key=item.key + ".setting." + name, item=item.key,
                                                              value=to_value(spec.get("default", "")), **wanted))
            item.settings.append(created)
            print("setting angelegt", created.key)
            continue
        changes = {f: v for f, v in wanted.items() if getattr(setting, f) != v}
        if changes:
            backend.patch_setting(setting.key, **changes)
            for f, v in changes.items():
                setattr(setting, f, v)
    # Aus der Config: Wert wird angeglichen
    for name, getter in SETTINGS.items():
        value = to_value(getter(dev))
        setting = item.setting(name)
        if setting is None:
            created = backend.create_setting(SmarthomeSetting(key=item.key + ".setting." + name, item=item.key,
                                                              value=value, valueType="string"))
            item.settings.append(created)
        elif (setting.value or "") != value:
            backend.set_setting_value(setting.key, value)
            setting.value = value


def _ensureStates(backend, item, dev):
    """States aus dem Gerätetyp. States, die es im Typ nicht mehr gibt, bleiben stehen (nur Hinweis im Log)."""
    for name, spec in dev["states"].items():
        wanted = {f: spec.get(f) or None for f in STATE_FIELDS}
        wanted["mqttTopic"] = name
        state = item.state(name)
        if state is None:
            created = backend.create_state(SmarthomeState(key=item.key + "." + name, item=item.key, value="", **wanted))
            item.states.append(created)
            print("state angelegt", created.key)
            continue
        changes = {f: v for f, v in wanted.items() if getattr(state, f) != v}
        if changes:
            backend.patch_state(state.key, **changes)
            for f, v in changes.items():
                setattr(state, f, v)
            print("state geändert", state.key, changes)
    extra = [s.key for s in item.states if s.name not in dev["states"]]
    if extra:
        print("states nicht mehr im Typ (bleiben stehen):", ", ".join(extra))
