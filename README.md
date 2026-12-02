# tuya-smarthome

Tuya-Plugin für das Smarthome auf docker. Eine Stelle für alle Tuya-Geräte: Der Dienst holt die Werte und
gibt sie per MQTT/Influx und über das smarthome-backend weiter. Bewässerung (`irrigation-smarthome`) und
Raumklima (`humidity-smarthome`) sprechen nicht selbst mit Tuya, sondern lesen hier mit.

## Stand: init

- **Tuya-Cloud** (Tuya IoT Platform, OpenAPI) mit Zugang aus der `.env`. Eigener kleiner Client
  `lib_tuya_cloud.py`, nur Standardbibliothek; Token wird selbst geholt und erneuert.
- **Geräte** stehen in [`devices.yaml`](devices.yaml). Daraus legt der Dienst beim Start das Objekt `tuya`
  und die Items `tuya.<id>` im smarthome-backend an und gleicht sie stündlich ab (Name, Typ, Settings
  `tuyaId` und `mode`). `active` und Raum gehören der App.
- **Werte:** alle `POLL_MINUTES` (Standard 5) den letzten Stand jedes Cloud-Geräts holen. Jeder Code, den das
  Gerät meldet, wird ein State `tuya.<id>.<code>` (z. B. `humidity`, `battery_percentage`). Geänderte Werte
  gehen als MQTT `tuya/<id>/<code>` (retained) und Influx `tuya.<id>.<code>` raus und werden im Backend gesetzt.
- **Backend schreibend:** braucht den Schreib-Token. Mit `BACKEND_WRITE=0` wird nur protokolliert.
- Noch nicht: lokale Steuerung (Entfeuchter, Steckdosen) und Befehle `tuya/<id>/<code>/set`.

Warum Cloud: Die WLAN-Bodensensoren laufen auf Batterie, schlafen fast immer und melden nur kurz an die Cloud.
Lokal sind sie praktisch nie erreichbar. Geräte am Strom kommen später lokal dazu (`mode: local`).

## Einrichten

1. Tuya IoT Platform (iot.tuya.com): Cloud-Projekt mit Rechenzentrum **Central Europe**, unter *Devices →
   Link App Account* das Smart-Life-Konto per QR-Code verknüpfen. Access ID und Secret in die `.env`.
2. `cp .env.example .env` und ausfüllen (Backend-Schreib-Token, MQTT, Influx, Tuya).
3. Geräte anzeigen und in `devices.yaml` übernehmen:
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
| `lib_tuya_cloud.py` | Tuya-Cloud: Signatur, Token, Geräte, Status, Befehle |
| `lib_tuya_config.py` | `devices.yaml` laden |
| `lib_tuya_to_backend.py` | Objekt, Items, Settings und States im smarthome-backend |
| `lib_tuya.py` | der Dienst: abfragen, senden, Backend setzen |
