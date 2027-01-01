<p align="center"><img src="assets/icon/icon-rounded-512.png" width="128" alt="Icon"></p>

<p align="center"><a href="README.md">Deutsch</a> · <b>English</b></p>

[![build](https://github.com/ManuelW77/avinox-ridedata-server/actions/workflows/build.yml/badge.svg)](https://github.com/ManuelW77/avinox-ridedata-server/actions/workflows/build.yml)

# avinox-ridedata-server

Read and analyse ride data from the DJI Avinox e-bike drive (e.g. Amflow PR) straight from the display's USB drive – no Avinox cloud, no credentials.

**Website with manual:** [manuelw.de/avinox/en](https://www.manuelw.de/avinox/en/)

## It is that simple

**Plug an ESP32 into the display's USB port, set up Wi-Fi once, done.** From then on every ride lands on your own server automatically.

**All data stays local** in your own network. No cloud account, no sharing. Only if you turn on the AI analysis with a cloud provider are key figures (no GPS data) sent to that provider. With Ollama everything stays local.

## Explainer video

https://github.com/user-attachments/assets/c287f2eb-b306-4e56-b8a6-f7478fd79b21

Download in full size: [landscape](video/avinox-erklaervideo-en-quer.mp4) · [portrait](video/avinox-erklaervideo-en-hoch.mp4) · Deutsch: [quer](video/avinox-erklaervideo-de-quer.mp4) · [hochkant](video/avinox-erklaervideo-de-hoch.mp4)

## What you get

- **Your totals at a glance:** distance, riding time, elevation and calories per day, week, month, year or all time, compared with the previous period. A bar shows how much energy you pedalled yourself and how much the motor added.
- **Personal bests:** strongest 5 and 20 minutes, highest peak power, longest ride, most climbing, top speed, most efficient ride (km per percent of battery), best week.
- **Every ride in detail:** a map of the track, coloured by speed, rider or motor power, altitude or assist mode. Plus charts for altitude, speed, power, torque, cadence, battery and temperature.
- **Track in 3D:** replay the ride as a flight over the terrain, with exaggerated relief and buildings if you like.
- **How you ride:** time per assist mode and gear, motor energy per level (Wh and Wh/km), a timeline of the levels, cadence per gear, distributions of power, speed and gradient, power uphill and downhill.
- **Climbs, descents and laps:** sections detected from GPS and altitude with gradient, speed, power, gear and battery, highlighted on the map. Repeated descents count as laps.
- **Riding hints without AI:** fixed rules on gear choice, starting, shifting under load, assist level and heart rate, per ride and in the overview across all rides.
- **Battery health in one sentence:** “Your battery is in good shape” plus notes. Behind it: charges and full cycles, health trend (usable Wh), cell balance, voltage drop under load and charts for charge level, temperature, cell deviation and current.
- **Ride physics (estimate):** From weight, speed, gradient and power the server estimates rolling and air resistance, the power needed on flat ground, energy per km and motor share, climbing figures (W/kg, VAM, real assist factor per level) and, for out-and-back rides on the same road, rolling resistance with the wind averaged out. Requires your total weight in the settings. All values are estimates, not measurements. Available via `GET /api/v1/rides/{id}/physics`, `GET /api/v1/physics/compare` and the MCP tool `get_physics`.
- **Ride list** with automatic names (e.g. “Loop around …”, can be switched off), renaming, search, filters and route previews.
- **Export** as GPX (with power, cadence, heart rate), GeoJSON and JSON.
- **AI analysis (optional):** A language model writes short texts and tips for every ride and for periods, shown on the ride page and in the overview. Choose any provider (OpenRouter, OpenAI, Anthropic, Mistral, Groq, Ollama locally or your own address). Only key figures are sent, never GPS data, places, names or serial numbers.
- **Ask Claude or ChatGPT (MCP, optional):** The server offers read-only MCP access. Claude or ChatGPT can use it to query rides, periods, personal bests and battery health. Access only with a token, without GPS data and serial numbers.
- **Convenient:** light and dark mode, German and English, your own names for assist modes, file upload in the browser, Wi-Fi firmware updates for the ESP32, a sync page with the ESP32’s reports.

## Screenshots

<table>
<tr>
<td width="50%"><img src="assets/screenshots/dashboard-en.png" alt="Overview with period, rider and motor energy share and charts"><br><sub>Overview: totals, your share vs. the motor, charts</sub></td>
<td width="50%"><img src="assets/screenshots/ride-en.png" alt="Ride details with key figures, calories and AI summary"><br><sub>Ride: key figures, calories, AI summary</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/screenshots/battery-en.png" alt="Battery health with notes, charge cycles and health trend"><br><sub>Battery: health, cycles, trend, voltage drop</sub></td>
<td width="50%"><img src="assets/screenshots/bests-en.png" alt="Personal bests for power, motor, rides and periods"><br><sub>Personal bests</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/screenshots/stats-en.png" alt="Assist modes, gears and cadence per gear of a ride"><br><sub>Ride: modes, gears, cadence per gear</sub></td>
<td width="50%"><img src="assets/screenshots/battery-history-en.png" alt="Battery history: charge level, temperature, cell deviation and current"><br><sub>Battery history per session</sub></td>
</tr>
<tr>
<td width="50%"><img src="assets/screenshots/rides-en.png" alt="Ride list with monthly summary, search and filters"><br><sub>Rides: list with search and filters</sub></td>
<td width="50%"><img src="assets/screenshots/physics-en.png" alt="Ride physics compared: rolling resistance and power demand per ride"><br><sub>Ride physics compared</sub></td>
</tr>
</table>

The map and 3D view are left out on purpose because they show real GPS tracks.

## Requirements

- **ESP32-S3 board with two USB ports:** one native (to the display) and one UART port (for flashing).
  Recommended and tested: [ESP32-S3-N16R8 with RGB LED](https://link.amazon/B08n7R9ww). The LED shows the status, no extra parts needed.
- **Computer or NAS with Docker**, reachable on the same Wi-Fi.

## Installation

### a) Server with Docker

`docker-compose.yml`:

```yaml
services:
  avinox:
    image: ghcr.io/manuelw77/avinox-ridedata-server:latest
    restart: unless-stopped
    ports:
      - "8000:8000"
    volumes:
      - avinox-data:/data
    environment:
      AVINOX_DATA_DIR: /data
      # Optional: initial admin (turns the login on and locks it). The first administrator is only created this way
      # AVINOX_WEB_USER: "avinox"
      # AVINOX_WEB_PASSWORD: "change-me"

volumes:
  avinox-data:
```

```sh
docker compose up -d
```

The web page is then available at `http://<host>:8000/`. All data lives in the volume `/data`.

The server creates the upload token for the ESP32 on first start:

```sh
docker compose exec avinox cat /data/upload_token
```

**Login:** Sign-in is off by default. Only `AVINOX_WEB_USER`/`AVINOX_WEB_PASSWORD` create the first administrator at startup (this turns the login on permanently); this cannot be done through the web interface. You add more users under **Settings → Sign-in**. Signing in via OpenID Connect is optional, set up under Settings or with `AVINOX_OIDC_*` (see [server/README.md](server/README.md), German). **Warning:** While sign-in is off the web page is open to everyone on your LAN. Do not expose it to the internet without a login. All settings: [server/README.md](server/README.md) (German).

**AI analysis:** Off by default. Under **Settings → AI analysis** choose a provider, enter the key, test the connection and turn it on. The key stays in the database and is never shown. New rides are then analysed automatically, older ones with a button in the settings. Details: [server/README.md](server/README.md) (German).

**MCP:** Off by default. Turn it on under **Settings → MCP (Claude, ChatGPT)**. There you find the address (`/mcp`), the token and instructions for Claude and ChatGPT. Anyone with the token can read all ride data. claude.ai and ChatGPT connect from the internet, so the server must be publicly reachable over HTTPS (reverse proxy or tunnel). Details: [server/README.md](server/README.md) (German).

### b) Flash the ESP32 once

Download `avinox-sync-full.bin` from the [latest release](https://github.com/ManuelW77/avinox-ridedata-server/releases/latest). Connect the ESP32 to the **UART port** and flash:

```sh
esptool.py --chip esp32s3 write_flash 0x0 avinox-sync-full.bin
```

Build it yourself with ESP-IDF v6.0.2: `idf.py set-target esp32s3 build flash` in `esp32/avinox-sync`, see [esp32/avinox-sync/README.md](esp32/avinox-sync/README.md) (German).

Then connect the ESP32's **native port** to the display with a USB-C cable. The display powers it.

### c) First setup via the ESP32's Wi-Fi

1. Power the ESP32. Without a configuration it starts setup mode and the LED blinks purple.
2. With a phone or laptop, join the Wi-Fi `Avinox-Sync-XXXX`. The first time it is open. The portal usually opens by itself, otherwise browse to `http://192.168.4.1`.
3. Pick your home Wi-Fi and enter its password. Enter the server URL (e.g. `http://<host>:8000`) and the upload token. Set an **access password** (at least 8 characters, not your home Wi-Fi password). It protects the setup Wi-Fi `Avinox-Sync-XXXX` and the ESP32 web interface.
4. Optionally "Check connection": tests without saving whether Wi-Fi, server and token are correct (in the setup Wi-Fi the connection may drop briefly).
5. "Save and restart".

Set up again: hold the BOOT button for 3 s. Factory reset: hold BOOT for 10 s.

**Web interface in normal operation:** Once the ESP32 is on your home Wi-Fi, open `http://<ESP32 IP>/` (IP from your router). Login: user **`avinox`** (fixed), password = access password, the same as for the setup Wi-Fi. There you see the status and change Wi-Fi, server URL, token and password.

**Fallback (password forgotten or wrong Wi-Fi entered):** Hold the BOOT button for 3 s and release it. The ESP32 then opens the setup Wi-Fi **without a password**, and when saving you set a new access password and enter the upload token again (shown on the server under Settings). Without saving it restarts normally after 15 min.

### d) Updates over Wi-Fi (OTA)

Upload the new `avinox-sync.bin` (from the release) to the server under **Settings → Firmware** and mark it as current. This only works with the login turned on and as an administrator. The ESP32 checks after every sync and at the latest every 6 hours, downloads the new version and restarts. If the new firmware does not report to the server, it rolls back to the old one.

## How a sync works

```
Display (USB drive) ──read──▶ ESP32-S3 ──Wi-Fi──▶ Server (Docker) ──▶ Web page
```

1. The ESP32 waits for the drive and Wi-Fi.
2. It fetches the manifest from the server (known files with path and size).
3. It mounts the drive (read-only) and searches only `ride_rec/`, `buried_rec/` and `hms_rec/`.
4. A file is new if its name and size are not in the manifest. File times are ignored, the display reports the year 2098.
5. It uploads new files in chunks. After an interruption it resumes where the server left off.
6. It unmounts the drive and sends a sync report (page `/sync`).
7. The next sync follows after 10 minutes, as long as drive and Wi-Fi are present.

| LED | Meaning |
|---|---|
| purple blinking | setup mode |
| blue blinking | waiting for drive and/or Wi-Fi |
| orange blinking | no drive for 30 s: display on? Native port? |
| cyan | sync running |
| white, slow blinking | firmware update downloading |
| green | sync ok, up to date |
| yellow | sync with errors (server unreachable, wrong token …) |
| red | severe error (USB host, drive, storage, setup Wi-Fi) |

All states: [esp32/avinox-sync/README.md](esp32/avinox-sync/README.md) (German).

## Folders

| Folder / file | Content |
|---|---|
| [`server/`](server/README.md) | Parser, analysis, server, Docker |
| [`esp32/`](esp32/avinox-sync/README.md) | Firmware `avinox-sync`; next to it `usb-probe` = feasibility test |
| [`ERKENNTNISSE.md`](ERKENNTNISSE.md) | File format, data paths, field mapping (German) |
| `assets/` | Icon, Screenshots |

## Notes

- The file format is not officially documented. The field mapping comes from community reverse engineering, among others [lucad87/avinox-setup-app](https://github.com/lucad87/avinox-setup-app) (MIT), and our own checks. Verify values against the Avinox app before trusting them.
- Ride files contain the serial number and the GPS track. Do not share your own files publicly.
- The ESP32 firmware has seen little testing on the real device. Details: [esp32/avinox-sync/README.md](esp32/avinox-sync/README.md).

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).

---

© 2026 Manuel Weiser · Build with ❤️ and a 🚲 by Manuel Weiser in Leipzig · [manuelw.de](https://manuelw.de)
