"""SQLite-Speicher. Bewusst ohne ORM: wenige Tabellen, JSON-Spalten für die Auswertung."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL,          -- Pfad auf dem Display-Laufwerk, z. B. ride_rec/123/ride_rec_1008.proto
    size        INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    kind        TEXT NOT NULL,          -- ride | buried | hms | index
    received_at TEXT NOT NULL,
    UNIQUE (path, size)
);

CREATE TABLE IF NOT EXISTS rides (
    id               INTEGER PRIMARY KEY,
    path             TEXT NOT NULL UNIQUE,   -- eindeutig, rideIds wiederholen sich zwischen Ordnern
    file_id          INTEGER NOT NULL REFERENCES files(id),
    ride_id          INTEGER NOT NULL,
    start_utc        TEXT,                   -- NULL: Display hatte noch keine Uhrzeit
    duration_s       INTEGER NOT NULL,
    moving_time_s    INTEGER NOT NULL,
    distance_m       INTEGER NOT NULL,
    ascent_m         REAL,
    descent_m        REAL,
    avg_speed_kmh    REAL,
    max_speed_kmh    REAL,
    avg_rider_power_w REAL,
    avg_motor_power_w REAL,
    avg_cadence_rpm  REAL,
    calories_kcal    REAL,
    battery_start_pct INTEGER,
    battery_end_pct  INTEGER,
    has_gps          INTEGER NOT NULL,
    has_device_stats INTEGER NOT NULL,
    warnings         INTEGER NOT NULL,
    parser_version   INTEGER NOT NULL,
    analysis_json    TEXT NOT NULL,
    geojson          TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rides_start ON rides(start_utc);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_events (
    id        INTEGER PRIMARY KEY,
    ts        TEXT NOT NULL,
    client_ip TEXT,
    device_id TEXT,
    kind      TEXT NOT NULL,   -- manifest | upload_chunk_error | file_new | file_known | auth_error | report | heartbeat
    path      TEXT,
    size      INTEGER,
    bytes     INTEGER,
    status    INTEGER,
    detail    TEXT
);
CREATE INDEX IF NOT EXISTS sync_events_ts ON sync_events(ts);

CREATE TABLE IF NOT EXISTS devices (
    device_id        TEXT PRIMARY KEY,
    last_seen        TEXT,
    last_ip          TEXT,
    firmware         TEXT,
    last_report_json TEXT,
    last_sync_json   TEXT,
    last_sync_at     TEXT
);

CREATE TABLE IF NOT EXISTS firmware (
    id          INTEGER PRIMARY KEY,
    version     TEXT NOT NULL,
    project     TEXT NOT NULL,
    size        INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    is_current  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (project, version)
);

-- Gelöschte Fahrten: Pfad = rides.path; gesperrt für jede Größe dieses Pfads (kein Wiederauftauchen bei Sync/Neuberechnung)
CREATE TABLE IF NOT EXISTS deleted_rides (
    path        TEXT PRIMARY KEY,
    deleted_at  TEXT NOT NULL
);

-- Zusammengeführte Fahrten: die Teile stehen NICHT mehr in rides (nur in files), die Gruppe als eine Zeile mit
-- path = group_path ("merge:<Pfad der ersten Teilfahrt>"). Überlebt Neuberechnung; Trennen löscht die Zeile.
CREATE TABLE IF NOT EXISTS ride_merges (
    group_path        TEXT PRIMARY KEY,
    member_paths_json TEXT NOT NULL,   -- ["ride_rec/…", …] zeitlich sortiert
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ride_meta (
    path        TEXT PRIMARY KEY,   -- = rides.path (bleibt bei Neuberechnung stabil)
    custom_name TEXT,               -- von Hand gesetzt, NULL = automatisch
    places_json TEXT,               -- {"start": "...", "end": "...", "far": "..."} (Werte können null sein)
    geocoded_at TEXT                -- gesetzt, sobald erfolgreich (auch wenn keine Orte gefunden)
);

-- Puls aus HealthLog je Fahrt (Schlüssel = rides.path, bleibt bei Neuberechnung erhalten)
CREATE TABLE IF NOT EXISTS ride_hr (
    path        TEXT PRIMARY KEY,
    source      TEXT,               -- healthlog_workout | healthlog_measurements | healthlog_mixed | app_workout | app_measurements | app_mixed
    workout_id  TEXT,
    points_json TEXT,               -- [[unix_ts, bpm, "w"|"m"], ...]
    status      TEXT NOT NULL,      -- ok | none | error
    detail      TEXT,
    fetched_at  TEXT NOT NULL,
    origin      TEXT                -- nur bei app_*: apple_health | health_connect
);

-- Fahrphysik je Fahrt (Zwischenspeicher; cache_key = Datei, Gewicht, CdA, Akku, Code-Version)
CREATE TABLE IF NOT EXISTS ride_physics (
    ride_id     INTEGER PRIMARY KEY REFERENCES rides(id) ON DELETE CASCADE,
    cache_key   TEXT NOT NULL,
    result_json TEXT NOT NULL,
    computed_at TEXT NOT NULL
);

-- Anmeldung: Passwortbenutzer (password_hash) und OIDC-Benutzer (oidc_issuer + oidc_sub)
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT,                 -- scrypt$n$r$p$salt$hash; NULL = nur über OIDC
    oidc_sub      TEXT,
    oidc_issuer   TEXT,
    email         TEXT,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created       TEXT NOT NULL,
    last_login    TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS users_oidc ON users(oidc_issuer, oidc_sub) WHERE oidc_sub IS NOT NULL;

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,        -- SHA-256 des Cookie-Tokens, nie der Klartext
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created    TEXT NOT NULL,
    expires    TEXT NOT NULL,
    last_seen  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);

-- KI-Texte: kind = ride (ref = rides.id) | period (ref z. B. week:2026-W45, month:2026-11, year:2026, all)
CREATE TABLE IF NOT EXISTS ai_texts (
    kind       TEXT NOT NULL,
    ref        TEXT NOT NULL,
    lang       TEXT NOT NULL,
    input_hash TEXT NOT NULL,       -- sha256 über Fakten + Modell + Prompt-Version
    content    TEXT,                -- JSON (normalisierte Schlüssel); bleibt bei Fehlern vom letzten Erfolg stehen
    model      TEXT,
    created_at TEXT NOT NULL,
    error      TEXT,                -- Meldung des letzten Versuchs, NULL = ok
    PRIMARY KEY (kind, ref, lang)
);

CREATE TABLE IF NOT EXISTS geocache (
    key        TEXT PRIMARY KEY,    -- "lat,lon" auf 3 Nachkommastellen gerundet
    name       TEXT,                -- NULL = Dienst kannte nichts
    fetched_at TEXT NOT NULL
);

-- Format-Wächter: Abweichungen vom bekannten Datenformat (kind != hms) und Rad-Meldungen (kind = hms)
CREATE TABLE IF NOT EXISTS format_findings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    key        TEXT NOT NULL,
    detail     TEXT,
    file_path  TEXT,
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    count      INTEGER NOT NULL DEFAULT 1,
    seen       INTEGER NOT NULL DEFAULT 0,
    UNIQUE(kind, key)
);
"""


class Database:
    """Dünne Hülle um sqlite3; eine Verbindung, durch ein Lock geschützt."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Spalten nachrüsten, die ältere Datenbanken noch nicht haben (``CREATE TABLE IF NOT EXISTS`` ändert nichts)."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(ride_hr)")}
        if "origin" not in cols:
            with self._conn:
                self._conn.execute("ALTER TABLE ride_hr ADD COLUMN origin TEXT")

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock, self._conn:
            return self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def get_setting(self, key: str, default=None):
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()
