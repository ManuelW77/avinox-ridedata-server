# Erkenntnisse: Avinox-Fahrdaten

Stand: 12.11.2026. Bike: Amflow PR mit DJI Avinox, App auf dem iPhone.

## 1. Wege zu den Daten

| Weg | Ergebnis |
|---|---|
| Display per USB-C an Rechner (Mac) | **Funktioniert.** Display meldet sich als USB-Laufwerk. So liegen die Daten in `_demo-data/`. |
| Display per USB-C direkt ans iPhone (C auf C) | **Funktioniert nicht** (08.12.2026): iPhone lädt nur, kein Laufwerk. Vermutlich USB-C-Rollen (Display liefert Strom, iPhone wird Gerät). Mit Adapter USB-C→USB-A + Kabel A→C ungetestet. |
| Strava-Auto-Sync | Offiziell, aber dünn: FIT mit Fahrerleistung, Motorleistung nicht belegt. Auflösung laut Forum 10 s, nach Update evtl. 1 s. |
| ANT+ / BLE an Garmin | Geht nicht. Display empfängt nur (Pulsgurt), sendet keine E-Bike-Daten (kein ANT+ LEV). |
| Live-BLE mitlesen | Kein öffentlicher Decoder. BikeBridge (codeberg.org/bg443/BikeBridge) forscht daran. |
| Avinox-Cloud direkt | **Bewusst nicht verfolgt.** Die API (`api.avinox-ebike.com`) verlangt signierte Anfragen; die Signierung steckt in der nativen DJI-Bibliothek der App. Der Cloud-Import von avinox-beta.avinoxride.workers.dev läuft über den Server des Betreibers, der dabei die Avinox-Zugangsdaten durchreicht. Kein öffentlicher Client vorhanden, wäre instabil und ein Zugangsdaten-Risiko. |

## 2. Inhalt des Display-Laufwerks (`_demo-data/`, ca. 3 GB)

| Pfad | Inhalt |
|---|---|
| `ride_rec/ride_rec_<id>.proto` | **Fahrtaufzeichnungen.** Das ist die Hauptquelle. |
| `ride_rec/<konto-id>/ride_rec_<id>.proto` | Fahrten nach der Kopplung mit der App, Unterordner = ID im Header (Offset 128, vermutlich Konto). Zeiten als Unix-Zeit. |
| `ride_rec/ride_rec_<id>.proto` (Hauptordner) | Erste Fahrten vor der Kopplung. Zeiten = Sekunden seit Geräte-Start, **keine Uhrzeit**. |
| `ride_rec/**/ride_rec_index.dat` | 24 Byte: uint32 erste ID, letzte ID, letzte ID, ein weiterer Wert; Rest 0. |
| `ebike_log_<n>_<datum>_<zeit>.dat` | 2482 Systemlogs, zusammen ca. 3 GB, einzeln bis 268 MB. Kennung `DGS_EB100` / `DJI_LOG_V3`. Inhalt **verschlüsselt** (Entropie 7,5–7,8 Bit/Byte, sich wiederholende 8-Byte-Blöcke). Ohne DJI-Schlüssel nicht lesbar, wird nicht verfolgt. |
| `buried_rec/buried_file_cur.json` | **Nutzungsstatistik** („buried point“ = Analytics), JSON-Zeilen mit `event_id`, ca. 1000 Zeilen, siehe unten. Lesbar. |
| `hms_rec/hms_current_storage.proto` | Meldungen (DJI „HMS“): 32 Byte Header (Magic, Version, Seriennummer ab Offset 8), dann Frames Typ `0x01EB`; Protobuf Feld 1 = Code, Feld 4 = Unix-Zeit. Hier ein Eintrag (Code 43947 = `0xABAB`, Zeitpunkt des Anschlusses an den Rechner); er entsteht bei jedem Anschluss neu, ist also ein Marker und wird vom Server verworfen (`IGNORED_CODES`). Übrige Codes unbekannt, öffentlich keine Liste (Suche 16.12.2026). Beobachtet: `0x27030002`/`0x27030003` (29.11., gleiche Sekunde) und `0x27030003` + `0x2701007A` (08.12.): jeweils im Stand ohne Fahrt (08.12.: 7 min eingeschaltet, 0 km, Akku 57 %, 16–17 °C, Firmware unverändert 01.03.03.50). `0x2703xxxx` kam mit `level` 2 und war 24 s später mit `level` 0 wieder weg, `0x2701007A` hatte `level` 3 (siehe `device_hms`). Die oberen 16 Bit sehen nach Baugruppe aus (`0x2701`, `0x2703`), die unteren nach der Meldung – vermutet. Parser: `server/src/avinox/hms.py`. |
| `System/ebike_log_index.dat` | 12 Byte, uint32 = Anzahl der `ebike_log`-Dateien (2482). |
| `System/map/tracks/<hash>/` | Nur eine leere `thumbnail.jpg.tmp`. |

Hinweis: Die Dateizeiten auf dem Laufwerk sind unbrauchbar (Jahr 2098). Neue Dateien also über Name + Größe erkennen, nicht über Änderungszeit.

## 3. Format der `ride_rec_*.proto` (geprüft an `ride_rec_1002.proto`)

Quelle der Feldzuordnung: Community-Reverse-Engineering, v. a. `lucad87/avinox-setup-app` (MIT), Datei `public/avinox-proto-parser.js`. Nicht offiziell, nicht über alle Firmwarestände verifiziert.

**Header (251 Byte, little-endian)**
- Offset 0: Magic `0xA5A5A5A5` · Offset 4: uint16 = 8 (vermutlich Formatversion)
- Offset 6: rideId (uint32). **IDs wiederholen sich zwischen Hauptordner und Konto-Ordner**, eindeutig ist nur der Pfad.
- Offset 10 / 14: Start / Ende (uint32), Unix-Zeit oder Sekunden seit Geräte-Start (siehe oben)
- Offset 18: Distanz in m (uint32), = letzter Wert von Feld 23
- Offset 22 / 26: Höhengewinn / Höhenabnahme (float32), **= App-Werte** (geprüft). Deutlich kleiner als aus den Höhen-Samples (dort ca. 165 / 161 statt 73 / 13).
- Offset 30–109: 10 Vorschaupunkte (int32 Breite, int32 Länge, je × 1e7), liegen exakt auf der GPS-Spur; 0 ohne GPS
- Offset 110–127: Seriennummer (ASCII, nullterminiert) – privat
- Offset 128: Konto-ID mit Längenbyte (ASCII), leer im Hauptordner – privat
- Offset 161–236: **Kennzahlen, die die App anzeigt** (19 × float32, geprüft an Fahrt vom 05.11.2026 gegen App; Gesamt = Fahrer + Motor geht in allen 12 Fahrten exakt auf):
  Ø / max Steigung % · Ø / max Tempo km/h · Gesamt Ø / max Leistung W · Gesamt Ø / max Drehmoment Nm · Motor Ø / max Leistung · Motor Ø / max Drehmoment · Fahrer Ø / max Leistung · Fahrer Ø / max Drehmoment · Ø / max Trittfrequenz · Kalorien × 1000
  Die Durchschnitte rechnet das Display selbst; sie lassen sich aus den Samples nicht nachbilden (Ø Tempo 6,3 km/h, Distanz/Dauer ergäbe 8,6). Die App schneidet Nachkommastellen ab (13,77 → 13 U/min), Steigung zeigt sie in Grad.
  Die Ø-Trittfrequenz im Header zählt Rollen und Stand mit; wir rechnen sie deshalb aus den Samples (nur in Bewegung mit Trittfrequenz > 0).
- Offset 237–244: 0
- Offset 245: Anzahl Samples (uint32) = **Dauer in der App** (Sekunden). Manchmal ein Frame mehr in der Datei.
- Offset 249–250: Prüfsumme über Byte 0–248 (Verfahren siehe Frames; passt bei 12 von 12 Fahrten)

**Frames ab Offset 251**
- `uint16 typ (0x02EB) | uint16 länge | Protobuf (länge Byte) | 2 Byte Prüfsumme`
- Prüfsumme: DJI-DUML-CRC-16 (Startwert `0x3692`, Polynom `0x8408` gespiegelt, little-endian, kein Final-XOR), nur über den Protobuf-Teil ohne die 4 Byte Frame-Kopf. Hinweis von stereodreieck86 (PR #13), an 26 599 von 26 599 Frames bestätigt, nur für Formatversion 8 belegt. Bei Abweichung warnt der Server und liest trotzdem.
- Geprüft an 12 Fahrten / 26 599 Frames: alle Typ `0x02EB`, keine Restbytes, ca. 1 Sample pro Sekunde (Zeitsprünge 0–2 s, Pausen länger)

**Sample-Felder (Protobuf-Feldnummer → Kanal, Skalierung)**

Fehlende Felder: Protobuf lässt Nullwerte weg. Leistung, Geschwindigkeit, Stufe usw. sind dann 0; Höhe, GPS, Temperatur, Druck, Puls dagegen unbekannt.

| Feld | Kanal | Skalierung |
|---|---|---|
| 6 | laufender Zähler | roh |
| 7 | Geschwindigkeit km/h | ÷100 |
| 8 | Unterstützungsmodus | 0 aus, 1 Eco, 2 Trail, 3 Turbo (vermutet), 4 Auto, 5 Boost (Sekunden je Modus = `assist_mode_usage` ±1 s). **Ab 20 = in der App angelegte eigene Modi** (bestätigt: es gibt mehrere). Namen stehen nicht auf dem Laufwerk; werden in `assist_mode_usage` nicht gezählt. In den Testdaten 20 (3 min im Stand, ohne Motor) und 21 (Motor/Fahrer ≈ 1,6). |
| 9 | Trittfrequenz U/min | ÷100 |
| 10 / 11 / 12 | Drehmoment Motor / Fahrer / gesamt Nm | ÷100 |
| 13 / 14 / 15 | Leistung Fahrer / Motor / gesamt W | ÷100 |
| 22 | Gang | roh (1–12) |
| 23 | Distanz der Fahrt in m | roh (geprüft gegen Kilometerstand, GPS und Geschwindigkeit) |
| 31 / 32 | Breite / Länge | float64 |
| 36–38 | IMU x/y/z | float32 |
| 39 / 40 | Höhe m / Steigung % | signed ÷100 |
| 41 | Temperatur °C | signed ÷100, -99900 → unbekannt |
| 42 | Luftdruck **kPa** | ÷100 (z. B. 101,49) |
| 51 | Puls | roh |
| 52 | Kalorien kcal bisher | ÷1000; letzter Wert = Header-Kalorien. Läuft bei kurz aufeinanderfolgenden Fahrten teils weiter; Server rechnet je Fahrt Differenz letzter–erster Sample-Wert |
| 71 | Akku % | roh |
| 72 | Zeitstempel | wie Header-Start |
| 73 | Kilometerstand in m | roh |
| 75 | Ereignis | 2 = letztes Sample der Fahrt, sonst 0 |

Parser: `server/src/avinox/ride_rec.py`, Kennzahlen: `server/src/avinox/summary.py`, Auswertung: `server/src/avinox/analysis.py`, GPS: `server/src/avinox/track.py`, Nutzungsstatistik: `server/src/avinox/buried.py`.
Streckenabschnitte (`segments.py`) und Fahrhinweise (`advice.py`) sind Ports der App (`Segments.kt`, `SegmentStore.kt`, `RideAdvice.kt`) mit denselben Schwellen. Änderungen dort nachziehen; beide liegen im `analysis_json` (`segments`, `advice`).

**GPS:** Feld 31/32 nicht in jeder Sekunde neu (Position wiederholt sich), Fahrten ohne Fix haben keine Koordinaten. Für die Karte: Ausreißer > 150 km/h entfernen, Douglas-Peucker mit 3 m → ca. 350 statt 4600 Punkte für 18 km.

## 3a. Nutzungsstatistik `buried_rec/buried_file_cur.json`

JSON pro Zeile. `{"general_msg":{"boot_times":n}}` beginnt einen Einschaltvorgang (Session, kann mehrere Fahrten enthalten). Ein Ereignis ist oft auf mehrere Zeilen mit gleicher `event_id` + `time_now` verteilt. Werte als Strings.

**Zeit:** `time_now` = `J-M-T-h:m:s` in **UTC+8 ohne Tageswechsel** (Stunde bis über 24, z. B. `2026-10-30-30:45:52` = 22:45:52 UTC). Vor Uhrzeit-Sync Jahr 1970. Fahrt-Ereignisse tragen exakt die Endzeit der Fahrt aus dem `ride_rec`-Header → Zuordnung über Endzeit, sonst Dauer + Distanz (11 von 12 Testfahrten zugeordnet, die zwölfte fehlt in der Datei).

**Erst nach dem Ausschalten vollständig (beobachtet 25.11.2026):** Die Ereignisse der letzten Fahrt stehen erst in der Datei, wenn das Bike nach der Fahrt einmal ausgeschaltet wurde. Wird das Laufwerk vorher gelesen (ESP32 sofort angesteckt), ist die Fahrtdatei in `ride_rec` schon da, `buried_file_cur.json` hat für diese Fahrt aber noch nichts. Die Daten kommen beim nächsten Lesen nach erneutem Einschalten. Die Datei hat dann eine neue Größe und wird neu eingelesen. Erkennbar ist eine solche Fahrt daran, dass die neueste Fahrt mit Uhrzeit keinen Treffer in `match_ride` hat.

Gefundene `event_id`:

| event_id | Inhalt |
|---|---|
| `Firmware_version` | Versionen Paket, Display, Motor, BLE, Akku |
| `single_ride` / `single_power` | Distanz, Akku, Starthöhe / Distanz, Dauer |
| `rider_cadence`, `rider_torque`, `rider_heart_rate` | Ø / max (= Header-Werte der Fahrt) |
| `ride_power`, `motor_torque` | Sekunden je Leistungs- (W, `power_less_500` … `power_900`) bzw. Motor-Drehmomentbereich (Nm, `torque_less_50` … `torque_110`); `motor_torque` summiert sich auf die Fahrtdauer |
| `gear_shift` | **Sekunden je Gang** (`gear_shift_1` … `_12`, Summe = Fahrtdauer), keine Schaltvorgänge |
| `assist_mode_usage`, `assist_mode_order`, `boost_mode`, `ass_mode_para` | Dauer je Unterstützungsmodus, Wechsel, Boost, Modus-Parameter |
| `battery_usage`, `battery_circle` | Akku Start/Ende %, Temperaturen, max. Strom (mA, negativ = Entladen), min./max. Zellspannung und max. Differenz (mV), min. Gesamtspannung; Ladezyklen |
| `mos_ntc_temperture`, `battery_temperture` | Sekunden je Temperaturbereich Motor-Elektronik / Akku, `limit` = Drosselung |
| `bike_pitch_attitude`, `bike_horizontal_attitude` | **km je Längsneigung** (Grad, Summe = Distanz) bzw. Seitenneigung (Einheit unsicher) |
| `ass_mode_para` | Beim Wechsel **in** einen Modus (und beim Ausschalten): Name und Parameter des neuen Modus (max. Leistung W, max. Drehmoment Nm, Koeffizienten), `duration` = km seit dem letzten Eintrag. Leerer Name mit lauter 0 = Boost. Leerer Name mit `max_power` 3564–3827 (sinkt mit dem Akkustand, wirkt wie eine Spannung) und `max_torque`/`ass_coeff` 13–14 = Wechsel in Modus 21. |
| `assist_mode_order` | Platz der Modi in der Auswahlliste. Bis 02.11. 4 Plätze (auto 1, eco 2, trail 3, turbo 4), ab 03.11. 5 Plätze mit einem unbenannten (eco 1, auto 2/3, trail 4, turbo 5) – zeitgleich taucht Modus 21 auf. |
| `single_power` | Distanz und Einschaltdauer der Session |
| `device_hms` | HMS-Meldung auf dem Display (gesehen 08.12.2026): Zeile mit `type` (Meldungscode dezimal, gleicher Code wie in `hms_rec`, Zeit sekundengleich) und `level` (0–3, 0 vermutlich = behoben); Folgezeile mit `number` (laufende Nr. der Anzeige) und `click` (1 = angetippt/quittiert, vermutet) |
| `eb_cilck` | (Schreibweise des Herstellers) Tipps in der Navigation: `ele_id` = `navigation`, `action_type` z. B. `start_nav`, `map_locate`, `nav_map_all`, `map_back`, `screen_name` `nav_preview` / `nav_main`. Gesehen ab 16.12.2026. `map_locate` kommt teils ohne Tippen: in derselben Sekunde wie `start_nav` und zweimal in einer Sekunde. Am 16.12. kamen bei km 1,2–1,3 acht Einträge in 24 s (`nav_map_all` und `map_locate` im Wechsel), ohne dass der Fahrer etwas angetippt hat – vermutlich schaltet das Display die Kartenansicht selbst um, Auslöser unbekannt |
| `eb_exprouse` | Ablauf einer Navigation: `exprouse_type` `starting_nav` → `gnss_sear` (GPS-Suche, mit `status` = `success` und `duration` in ms) → `endpoint_nav` (Ziel erreicht: kam am 16.12. bei km 2,9 von geplanten 3,03 km und ein zweites Mal bei km 3,8, als der Fahrer am Ziel vorbei und einmal herum gefahren war; die Navigation läuft also nach dem Ziel weiter und meldet jede neue Ankunft); `book_distance` = geplante Strecke in m, `book_time` = geplante Zeit in s, `book_reverse` = `positive` (Route nicht umgedreht, vermutet) |
| `wireless_controller_usage` / `_customize` | Tastendrücke an der Fernbedienung, Belegung |

Zuordnung zu einzelnen Fahrten: über Zeitstempel bzw. Distanz (`single_ride.distance` = Fahrtdistanz).

## 3b. USB-Verbindung zum ESP32-S3 (getestet 12.11.2026)

- Display meldet sich als `AVINOX EBIKE` / `MCU MASS STORAGE`, VID `0x2CA3`, PID `0x0020`, USB 2.0. Am ESP32-S3 Full Speed.
- 4 Interfaces: 0 = Massenspeicher (SCSI, Bulk-Only), 1–3 = herstellereigen (Klasse `ff`). Alle Bulk-Endpunkte melden MPS 512 – auch bei Full Speed (normwidrig; Full Speed erlaubt 64).
- Speicher: 122 159 103 Sektoren à 512 Byte (ca. 59,6 GB), FAT32.
- Das Display liefert über USB-C Strom (bis 60 W) und versorgt den ESP32 mit. Am ESP32 hängt das Display an der nativen USB-Buchse, die UART-Buchse (CH343) bleibt frei für Log/Flashen.
- Ohne Anpassung scheitert der ESP-IDF-USB-Host: „EP MPS (512) exceeds supported limit (408)“. Mit MPS 64 für alle Endpunkte: Anmeldung und READ CAPACITY gehen, READ10 bricht mit Overflow ab – das Display schickt auch bei Full Speed echte 512-Byte-Pakete.
- **Lösung:** eigene FIFO-Aufteilung (RX 184 / NPTX 16 / PTX 0 Zeilen von 200 → IN bis 728 Byte) und MPS 64 nur für Bulk-OUT (dort gehen nur 31-Byte-Befehle). Damit wird das Laufwerk vollständig gelesen, ca. 845 KB/s. Umsetzung: `esp32/usb-probe/` (gepatchte Komponente `components/usb/`, siehe `PATCH.md`).
- Dateigrößen auf dem Laufwerk stimmen exakt mit der Kopie in `_demo-data` überein → Abgleich über Name + Größe funktioniert.

## 4. Bestehende Community-Projekte

- `lucad87/avinox-setup-app` (MIT): Parser + Setup-Rechner, gehostet avinox-calculator.lucad.cloud
- Avinox Ride Explorer (avinox.avinoxride.workers.dev): Anzeige, Export FIT/TCX/GPX, lokal im Browser
- `AndrewAtkinson/avinox`, `sgmess/avinox`: Dashboards
- `Pr0zak/myvitals`: holt fertig ausgewertete Fahrten per JSON von einem eigenen Avinox-Server (Felder u. a. `avg_rider_power_w`, `avg_motor_power_w`, `avg_cadence`, `hr_samples`) – nützliche Vorlage für die eigene Server-API
- `chaffed/avinox-ride-privacy-review`: Analyse der App (Hosts, Funktionen)
