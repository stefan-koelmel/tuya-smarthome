# tuya-smarthome

Tuya-Plugin für das Smarthome auf docker. Eine Stelle für alle Tuya-Geräte: Der Dienst holt die Werte und
gibt sie per MQTT/Influx und über das smarthome-backend weiter. Bewässerung (`irrigation-smarthome`) und
Raumklima (`humidity-smarthome`) sprechen nicht selbst mit Tuya, sondern lesen hier mit.

## Stand: init

**Struktur** (MQTT, Influx und Backend passen zusammen):

| | Backend | MQTT / Influx |
|---|---|---|
| Objekt | `tuya` (mqttTopic `tuya`) | `tuya/…` |
| Item | `tuya.wiese_vorne` (mqttTopic `soil-sensor/wiese-vorne`) | `tuya/soil-sensor/wiese-vorne/…` |
| State | `tuya.wiese_vorne.temperature` (mqttTopic `temperature`) | `tuya/soil-sensor/wiese-vorne/temperature` |
| Setting | `tuya.wiese_vorne.setting.tuyaId` | `tuya/soil-sensor/wiese-vorne/settings/tuyaId` |

**Geräte** in [`devices.yaml`](devices.yaml): `wiese-vorne` und `rabatte` (soil-sensor), `hobbykeller` (dehumidifier).
Beim Start und stündlich legt der Dienst Objekt, Items, Settings und States an bzw. gleicht sie an.
`active`, Raum und die Werte selbst werden dabei nicht angefasst.

**States je Typ** (`lib_tuya_types.py`, Tuya-Code in Klammern; abweichende Codes je Gerät in `devices.yaml`):

| Typ | States |
|---|---|
| soil-sensor | `humidity` % (va_humidity), `temperature` °C (va_temperature ÷ 10), `battery` % (battery_percentage), `batteryState` (battery_state) |
| dehumidifier | `power` ✎ (switch), `humidity` % (humidity_indoor), `temperature` °C (temp_indoor), `target` ✎ % (dehumidify_set_value), `mode` ✎, `fan` ✎ (fan_speed_enum), `fault`, `ion` ✎ (anion), `light` ✎ (light_1) |

Bewusst nicht übernommen (nur einmal im Log): `temp_unit_convert` der Sensoren, `remind` des Qlima.

✎ = `mode: write`, die App darf setzen; das Backend sendet dann `…/<state>/set`, der Dienst schaltet das Gerät
(lokal per DP, sonst über die Cloud) und liest danach sofort neu.

**Lokal (`mode: local`):** Geräte am Strom im LAN über tinytuya, abgefragt alle `LOCAL_POLL_SECONDS` (Standard 30).
In `devices.yaml` stehen `ip` und `version` (Standard 3.3). Die DP-Nummern holt der Dienst aus der Cloud
(oder `dps` in `devices.yaml`), den `local_key` aus der Cloud.
Viele Tuya-Geräte erlauben lokal nur **eine** Verbindung: Der alte tuya-Container muss dafür aus sein.

**Settings je Item:** `tuyaId` (Geräte-ID bei Tuya) und `connection` (`cloud` | `local`), beide aus der Config.

**Settings des Entfeuchters** (gehören dem Benutzer, der Dienst legt sie nur mit 0 an):

| Setting | Wirkung |
|---|---|
| `powerOnHumidity` % | ab dieser Feuchte einschalten |
| `powerOffHumidity` % | ab dieser Feuchte ausschalten |

Die Regelung läuft nur, wenn `powerOnHumidity > powerOffHumidity > 0`; 0 = aus. Geschaltet wird nur beim Erreichen
einer Grenze, dazwischen bleibt, was in der App oder am Gerät gewählt wurde. Änderungen in der App kommen per MQTT
`tuya/dehumidifier/hobbykeller/settings/<name>/set` und gelten sofort. Später kann humidity-smarthome das übernehmen
(dann beide auf 0).

**Werte:** alle `POLL_MINUTES` (Standard 5) holt der Dienst den letzten Stand jedes Cloud-Geräts mit `tuya_id`.
Geänderte Werte gehen per MQTT (retained) und Influx raus und werden im Backend gesetzt. Codes, die keinem
State zugeordnet sind, stehen einmal im Log (`nicht zugeordnet: …`).

**Backend schreibend:** braucht den Schreib-Token. Mit `BACKEND_WRITE=0` wird nur protokolliert.

Warum Cloud: Die WLAN-Bodensensoren laufen auf Batterie, schlafen fast immer und melden nur kurz an die Cloud.
Lokal sind sie praktisch nie erreichbar. Geräte am Strom kommen später lokal dazu (`mode: local`).

## Einrichten

1. Tuya IoT Platform (iot.tuya.com): Cloud-Projekt mit Rechenzentrum **Central Europe**, unter *Devices →
   Link App Account* das Smart-Life-Konto per QR-Code verknüpfen. Access ID und Secret in die `.env`.
2. `cp .env.example .env` und ausfüllen (Backend-Schreib-Token, MQTT, Influx, Tuya).
3. Geräte anzeigen und die `tuya_id` in `devices.yaml` eintragen (Items ohne `tuya_id` werden angelegt, aber nicht abgefragt):
   ```
   docker compose run --rm tuya python3 tools/list_devices.py
   ```
4. Erster Start am besten mit `BACKEND_WRITE=0` in der `.env`, Log ansehen, dann die Zeile entfernen:
   ```
   docker compose up -d --build
   docker compose logs -f
   ```

**Alter tuya-Container:** Läuft er noch, solange `TUYA_TOPIC=tuya2` setzen, damit sich Topics und Items nicht
überschneiden. Der neue Container heißt `tuya-smarthome`, nicht `tuya` (so heißen der alte und `midea/tuya`).

## Werkzeuge und Tests

| Befehl | Zweck |
|---|---|
| `docker compose run --rm tuya python3 tools/list_devices.py` | Geräte aus der Cloud, im Format von `devices.yaml` (nur lesen) |
| `docker compose run --rm tuya python3 -m unittest discover tests` | Tests ohne Netz, Broker und Backend |

Direkt auf dem Host: `./run.sh` bzw. `./run.sh tools/list_devices.py` (braucht `smarthome-pylib` daneben).

## Dateien

| Datei | Inhalt |
|---|---|
| `app.py` | Start, MQTT/Influx über `Send` aus smarthome-pylib, Minutentakt |
| `config.py` | Topic/Objekt, Abfrage-Intervall, MQTT/Influx aus der `.env` |
| `lib_tuya_cloud.py` | Tuya-Cloud: Signatur, Token, Geräte, Status, DP-Nummern, Befehle |
| `lib_tuya_local.py` | Geräte im LAN (tinytuya), Befehle von Text in Tuya-Werte |
| `lib_tuya_config.py` | `devices.yaml` laden, Topics und Schlüssel bilden |
| `lib_tuya_types.py` | Gerätetypen: States, Tuya-Codes, Einheiten |
| `lib_tuya_to_backend.py` | Objekt, Items, Settings und States im smarthome-backend |
| `lib_tuya.py` | der Dienst: abfragen, senden, Backend setzen |
