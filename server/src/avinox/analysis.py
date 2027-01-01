"""Weitergehende Auswertung einer Fahrt für Webansicht und Export.

``analyze()`` liefert ein JSON-taugliches dict: Kennzahlen (wie App), Zeit je
Unterstützungsstufe und Gang, Verteilungen, Bestleistungen, Akku, Stopps,
Zeitreihe für Diagramme, GPS-Infos und – falls vorhanden – die passenden
Werte aus der Nutzungsstatistik (``buried_rec``).
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from dataclasses import fields

from .advice import ride_advice
from .buried import RideStats, Session, match_ride
from .ride_rec import Ride, Sample
from .segments import analyze_segments
from .summary import MAX_GAP_S, MOVING_MIN_KMH, _intervals, summarize
from .track import bounds, track_length_m, track_points

log = logging.getLogger("avinox.analysis")

ASSIST_LEVELS = {0: "aus", 1: "eco", 2: "trail", 3: "turbo", 4: "auto", 5: "boost"}
"""Zuordnung Feld 8 -> Modus, abgeglichen mit ``assist_mode_usage`` (3 = turbo vermutet).

Ab 20 folgen die in der App selbst angelegten Modi. Ihre Namen stehen nicht auf
dem Laufwerk; sie heißen ``eigen_<nummer>``, solange ``custom_names`` sie nicht benennt.
"""
CUSTOM_MODE_MIN = 20

POWER_BINS = [1, 50, 100, 150, 200, 300, 400, 600, 800, 1000]
CADENCE_BINS = [1, 40, 60, 70, 80, 90, 100, 120]
SPEED_BINS = [1, 5, 10, 15, 20, 25, 30, 40]
GRADIENT_BINS = [-10, -6, -3, -1, 1, 3, 6, 10]
HEART_RATE_BINS = [1, 100, 120, 140, 160, 180]
BEST_EFFORT_S = [5, 10, 30, 60, 300, 600, 1200, 3600]
STOP_MIN_S = 30
"""Stillstand ab dieser Dauer zählt als Stopp."""
SERIES_MAX_POINTS = 1000
HIGH_MOTOR_W = 300
"""Ab dieser Motorleistung gilt der Motor als stark gefordert."""
GRIND_MAX_RPM = 60
"""Unter dieser Trittfrequenz (bei viel Motorleistung) tritt der Fahrer schwer."""
GRIND_MIN_S = 5
GEAR_MIN_MOVING_S = 30
"""Gänge mit weniger Fahrzeit werden in der Karte „Motorlast je Gang“ weder gezeigt noch gemeldet."""
"""Mindestdauer eines zusammenhängenden Abschnitts mit schwerem Treten."""
MIN_KM_VALUE_DISTANCE_M = 500
"""Ab dieser Strecke in einer Stufe gibt es ``motor_wh_per_km`` (darunter wäre der Wert Zufall)."""


def assist_name(level: int, custom_names: dict[int, str] | None = None) -> str:
    if custom_names and level in custom_names:
        return custom_names[level]
    if level in ASSIST_LEVELS:
        return ASSIST_LEVELS[level]
    return f"eigen_{level}" if level >= CUSTOM_MODE_MIN else f"stufe_{level}"


def _label(bins: list[float], i: int) -> str:
    if i == 0:
        return f"<{bins[0]:g}"
    if i == len(bins):
        return f"≥{bins[-1]:g}"
    return f"{bins[i - 1]:g}–{bins[i]:g}"


def histogram(values: list[float], weights: list[int], bins: list[float]) -> dict[str, int]:
    """Sekunden je Bereich. Ein Wert fällt in den Bereich [bins[i-1], bins[i])."""
    out = {_label(bins, i): 0 for i in range(len(bins) + 1)}
    for v, w in zip(values, weights):
        if w <= 0 or v is None:
            continue
        i = sum(1 for b in bins if v >= b)
        out[_label(bins, i)] += w
    return out


def best_efforts(values: list[float], durations: list[int] = BEST_EFFORT_S) -> dict[str, float]:
    """Höchster Durchschnitt über ``d`` aufeinanderfolgende Samples (≈ Sekunden)."""
    out: dict[str, float] = {}
    n = len(values)
    prefix = [0.0]
    for v in values:
        prefix.append(prefix[-1] + v)
    for d in durations:
        if d > n:
            break
        best = max((prefix[i + d] - prefix[i]) for i in range(n - d + 1)) / d
        out[f"{d}s"] = round(best, 1)
    return out


def _stops(samples: list[Sample], dts: list[int]) -> list[dict]:
    stops, start, length = [], None, 0
    t = 0
    for i, (s, dt) in enumerate(zip(samples, dts)):
        if s.speed_kmh < MOVING_MIN_KMH:
            if start is None:
                start, length = (i, t), 0
            length += dt
        else:
            if start is not None and length >= STOP_MIN_S and start[0] > 0:
                stops.append({"index": start[0], "offset_s": start[1], "duration_s": length, "distance_m": samples[start[0]].distance_m})
            start = None
        t += dt
    return stops


def _series(samples: list[Sample], dts: list[int], max_points: int) -> dict:
    """Zeitreihe in gleich großen Blöcken gemittelt (Stufe/Gang: häufigster Wert)."""
    n = len(samples)
    if not n:
        return {"bucket_s": 0, "fields": [], "rows": []}
    size = max(1, math.ceil(n / max_points))
    fields = ["offset_s", "distance_m", "altitude_m", "speed_kmh", "rider_power_w", "motor_power_w", "cadence_rpm",
              "heart_rate_bpm", "battery_pct", "gradient_pct", "temperature_c", "assist_level", "gear",
              "rider_torque_nm", "motor_torque_nm"]
    rows = []
    offset = 0
    offsets = []
    for dt in dts:
        offsets.append(offset)
        offset += dt

    def avg(chunk: list[Sample], attr: str, digits: int) -> float | None:
        vals = [getattr(s, attr) for s in chunk if getattr(s, attr) is not None]
        return round(sum(vals) / len(vals), digits) if vals else None

    for start in range(0, n, size):
        chunk = samples[start : start + size]
        rows.append([
            offsets[start],
            chunk[-1].distance_m,
            avg(chunk, "altitude_m", 1),
            avg(chunk, "speed_kmh", 1),
            avg(chunk, "rider_power_w", 0),
            avg(chunk, "motor_power_w", 0),
            avg(chunk, "cadence_rpm", 0),
            avg(chunk, "heart_rate_bpm", 0),
            chunk[-1].battery_pct,
            avg(chunk, "gradient_pct", 1),
            avg(chunk, "temperature_c", 1),
            Counter(s.assist_level for s in chunk).most_common(1)[0][0],
            Counter(s.gear for s in chunk).most_common(1)[0][0],
            avg(chunk, "rider_torque_nm", 1),
            avg(chunk, "motor_torque_nm", 1),
        ])
    return {"bucket_s": size, "fields": fields, "rows": rows}


def _by_gradient(samples: list[Sample], moving_w: list[int]) -> dict:
    """Leistung und Tempo je Steigungsbereich (nur in Bewegung, Bereiche ohne Zeit entfallen)."""
    groups: dict[str, list[tuple[Sample, int]]] = {}
    for x, w in zip(samples, moving_w):
        if w <= 0 or x.gradient_pct is None:
            continue
        i = sum(1 for b in GRADIENT_BINS if x.gradient_pct >= b)
        groups.setdefault(_label(GRADIENT_BINS, i), []).append((x, w))
    out = {}
    for i in range(len(GRADIENT_BINS) + 1):
        items = groups.get(_label(GRADIENT_BINS, i))
        if not items:
            continue
        sec = sum(w for _, w in items)
        ped = [(x, w) for x, w in items if x.rider_power_w > 0]
        pt = sum(w for _, w in ped)
        out[_label(GRADIENT_BINS, i)] = {
            "seconds": sec,
            "avg_rider_power_w": round(sum(x.rider_power_w * w for x, w in items) / sec),
            "avg_pedaling_power_w": round(sum(x.rider_power_w * w for x, w in ped) / pt) if pt else None,
            "pedaling_seconds": pt,
            "avg_motor_power_w": round(sum(x.motor_power_w * w for x, w in items) / sec),
            "avg_speed_kmh": round(sum(x.speed_kmh * w for x, w in items) / sec, 1),
        }
    return out


def _grind_seconds(samples: list[Sample], dts: list[int]) -> list[int]:
    """Je Sample die Sekunden, die zu einem schweren Abschnitt (>= GRIND_MIN_S, selber Gang) gehören, sonst 0."""
    out = [0] * len(samples)
    run: list[int] = []

    def flush() -> None:
        if sum(dts[i] for i in run) >= GRIND_MIN_S:
            for i in run:
                out[i] = dts[i]
        run.clear()

    for i, s in enumerate(samples):
        hit = (s.speed_kmh >= MOVING_MIN_KMH and s.motor_power_w >= HIGH_MOTOR_W
               and 0 < s.cadence_rpm < GRIND_MAX_RPM)
        if hit and run and samples[run[-1]].gear != s.gear:
            flush()
        if hit:
            run.append(i)
        else:
            flush()
    flush()
    return out


def _starts_per_gear(samples: list[Sample]) -> dict[str, int]:
    out: Counter = Counter()
    prev_moving = True  # Fahrtbeginn mitten in der Bewegung zählt nicht als Anfahren
    for s in samples:
        moving = s.speed_kmh >= MOVING_MIN_KMH
        if moving and not prev_moving and s.gear:
            out[str(s.gear)] += 1
        prev_moving = moving
    return dict(sorted(out.items(), key=lambda kv: int(kv[0])))


def _load_hints(per_gear: dict, starts: dict[str, int]) -> dict[str, list[int]]:
    """Auffällige Gänge: schweres Treten (nicht im leichtesten Gang) und Anfahren im schweren Gang."""
    gears = [int(g) for g in per_gear]
    if not gears:
        return {"grinding": [], "heavy_starts": []}
    lo, hi = min(gears), max(gears)
    grinding = sorted(int(g) for g, m in per_gear.items() if m["grinding_seconds"] >= 60 and int(g) != lo
                      and m["moving_seconds"] >= GEAR_MIN_MOVING_S)
    heavy = sorted(int(g) for g, n in starts.items()
                   if n >= 3 and int(g) * 2 > hi and hi >= 8
                   and per_gear.get(g, {}).get("moving_seconds", 0) >= GEAR_MIN_MOVING_S)
    return {"grinding": grinding, "heavy_starts": heavy}


def _per_level(samples: list[Sample], dts: list[int], key, motor_energy: bool = False) -> dict:
    """``motor_energy``: zusätzlich ``motor_wh`` und ``motor_wh_per_km``, auf derselben Rechenbasis wie
    ``motor_energy_wh`` in ``summarize`` (alle Samples, auch im Stand)."""
    grind = _grind_seconds(samples, dts)
    groups: dict[object, list[tuple[Sample, int]]] = {}
    grinds: dict[object, int] = {}
    for s, dt, g in zip(samples, dts, grind):
        groups.setdefault(key(s), []).append((s, dt))
        grinds[key(s)] = grinds.get(key(s), 0) + g
    out = {}
    for k, items in sorted(groups.items(), key=lambda kv: kv[0]):
        secs = sum(dt for _, dt in items)
        moving = [(s, dt) for s, dt in items if s.speed_kmh >= MOVING_MIN_KMH]
        mt = sum(dt for _, dt in moving)
        ped = [(s, dt) for s, dt in moving if s.rider_power_w > 0]
        pt = sum(dt for _, dt in ped)
        ast = [(s, dt) for s, dt in moving if s.motor_power_w > 0]
        cad = [(s, dt) for s, dt in moving if s.cadence_rpm > 0]
        ct = sum(dt for _, dt in cad)
        at = sum(dt for _, dt in ast)
        out[str(k)] = {
            "seconds": secs,
            "moving_seconds": mt,
            "distance_m": round(sum(s.speed_kmh / 3.6 * dt for s, dt in items)),
            "avg_moving_speed_kmh": round(sum(s.speed_kmh * dt for s, dt in moving) / mt, 1) if mt else None,
            "avg_motor_power_w": round(sum(s.motor_power_w * dt for s, dt in moving) / mt) if mt else None,
            "avg_motor_assist_power_w": round(sum(s.motor_power_w * dt for s, dt in ast) / at) if at else None,
            "avg_rider_power_w": round(sum(s.rider_power_w * dt for s, dt in moving) / mt) if mt else None,
            "avg_pedaling_power_w": round(sum(s.rider_power_w * dt for s, dt in ped) / pt) if pt else None,
            "pedaling_seconds": pt,
            "avg_cadence_rpm": round(sum(s.cadence_rpm * dt for s, dt in cad) / ct) if ct else None,
            "cadence_seconds": ct,
            "high_motor_seconds": sum(dt for s, dt in moving if s.motor_power_w >= HIGH_MOTOR_W),
            "grinding_seconds": grinds.get(k, 0),
        }
        if motor_energy:
            wh = sum(s.motor_power_w * dt for s, dt in items) / 3600
            distance = out[str(k)]["distance_m"]
            out[str(k)]["motor_wh"] = round(wh, 1)
            out[str(k)]["motor_wh_per_km"] = round(wh / (distance / 1000), 1) if distance >= MIN_KM_VALUE_DISTANCE_M else None
    return out


def _assist_timeline(samples: list[Sample], dts: list[int], custom_names: dict[int, str] | None) -> list[dict]:
    """Zusammenhängende Abschnitte gleicher Stufe auf der Zeitachse der Serie (``offset_s``).

    Eine Aufzeichnungslücke (Abstand über ``MAX_GAP_S`` oder Rücksprung der Uhr) beendet den Abschnitt;
    auf dieser Zeitachse hat die Pause selbst keine Länge.
    """
    out: list[dict] = []
    t = 0
    start: int | None = None
    level = 0

    def close() -> None:
        nonlocal start
        if start is not None:
            out.append({"start_s": start, "end_s": t, "mode": assist_name(level, custom_names)})
        start = None

    for i, (s, dt) in enumerate(zip(samples, dts)):
        if dt > 0:
            if start is not None and s.assist_level != level:
                close()
            if start is None:
                start, level = t, s.assist_level
            t += dt
        nxt = samples[i + 1].timestamp if i + 1 < len(samples) else None
        if s.timestamp is not None and nxt is not None and not 0 <= nxt - s.timestamp <= MAX_GAP_S:
            close()
    close()
    return out


def _changes(values: list[int]) -> int:
    return sum(1 for a, b in zip(values, values[1:]) if a != b and a and b)


def _ride_stats_dict(stats: RideStats) -> dict:
    d = {f.name: getattr(stats, f.name) for f in fields(stats) if f.name != "session"}
    d["end_time"] = stats.end_time.isoformat() if stats.end_time else None
    session = stats.session
    if session:
        d["session"] = {
            "boot_count": session.boot_count,
            "power_on_s": session.power_on_s,
            "firmware": session.firmware,
            "battery": session.battery,
            "battery_temp_s": session.battery_temp_s,
            "motor_electronics_temp_s": session.motor_electronics_temp_s,
            "thermal_limit": session.thermal_limit,
            "pitch_km": session.pitch_km,
            "roll_km": session.roll_km,
            "controller_presses": session.controller_presses,
            "assist_mode_settings": session.assist_mode_settings,
            "rides_in_session": len(session.rides),
        }
    return d


def analyze(
    ride: Ride,
    sessions: list[Session] | None = None,
    series_points: int = SERIES_MAX_POINTS,
    custom_names: dict[int, str] | None = None,
) -> dict:
    """``custom_names``: Namen für eigene Modi, z. B. ``{21: "Tour"}``."""
    s = ride.samples
    dts = _intervals(s)
    summary = summarize(ride)
    moving_w = [dt if x.speed_kmh >= MOVING_MIN_KMH else 0 for x, dt in zip(s, dts)]

    rider_kj = summary.rider_energy_kj
    motor_kj = summary.motor_energy_wh * 3.6
    battery = [x.battery_pct for x in s if x.battery_pct is not None]
    used = (battery[0] - battery[-1]) if battery else None
    km = summary.distance_km
    temps = [x.temperature_c for x in s if x.temperature_c is not None]
    press = [x.pressure_kpa for x in s if x.pressure_kpa is not None]
    alts = [x.altitude_m for x in s if x.altitude_m is not None]
    hr = [x.heart_rate_bpm for x in s if x.heart_rate_bpm]

    points = track_points(ride)
    box = bounds(points)
    per_mode = {assist_name(int(k), custom_names): v for k, v in _per_level(s, dts, lambda x: x.assist_level, motor_energy=True).items()}
    per_gear = {k: v for k, v in _per_level(s, dts, lambda x: x.gear).items() if k != "0"}

    starts = _starts_per_gear(s)
    result = {
        "ride_id": ride.header.ride_id,
        "summary": summary.to_dict(),
        "warnings": list(ride.warnings),
        "assist": {
            "seconds_per_mode": {k: v["seconds"] for k, v in per_mode.items()},
            "per_mode": per_mode,
            "changes": _changes([x.assist_level for x in s]),
            "timeline": _assist_timeline(s, dts, custom_names),
        },
        "gears": {
            "seconds_per_gear": {k: v["seconds"] for k, v in per_gear.items()},
            "per_gear": per_gear,
            "changes": _changes([x.gear for x in s]),
            "starts_per_gear": starts,
            "min_moving_s": GEAR_MIN_MOVING_S,
            "load_hints": _load_hints(per_gear, starts),
        },
        "distributions": {
            "rider_power_s": histogram([x.rider_power_w for x in s], moving_w, POWER_BINS),
            "motor_power_s": histogram([x.motor_power_w for x in s], moving_w, POWER_BINS),
            "cadence_s": histogram([x.cadence_rpm for x in s], moving_w, CADENCE_BINS),
            "speed_s": histogram([x.speed_kmh for x in s], dts, SPEED_BINS),
            "gradient_s": histogram([x.gradient_pct for x in s], moving_w, GRADIENT_BINS),
            "heart_rate_s": histogram([x.heart_rate_bpm for x in s], dts, HEART_RATE_BINS) if hr else None,
        },
        "by_gradient": _by_gradient(s, moving_w),
        "best_efforts": {
            "rider_power_w": best_efforts([x.rider_power_w for x in s]),
            "motor_power_w": best_efforts([x.motor_power_w for x in s]),
            "total_power_w": best_efforts([x.total_power_w for x in s]),
            "speed_kmh": best_efforts([x.speed_kmh for x in s]),
        },
        "energy": {
            "rider_kj": round(rider_kj, 1),
            "motor_kj": round(motor_kj, 1),
            "motor_wh": round(summary.motor_energy_wh, 1),
            "motor_share_pct": round(100 * motor_kj / (rider_kj + motor_kj), 1) if rider_kj + motor_kj else None,
            "calories_kcal": round(summary.calories_kcal),
        },
        "battery": {
            "start_pct": battery[0] if battery else None,
            "end_pct": battery[-1] if battery else None,
            "used_pct": used,
            "pct_per_km": round(used / km, 2) if used and km else None,
            "km_per_pct": round(km / used, 2) if used and km else None,
            "pct_per_100m_ascent": round(100 * used / summary.ascent_m, 2) if used and summary.ascent_m else None,
            "motor_wh_per_km": round(summary.motor_energy_wh / km, 1) if km else None,
            "motor_wh_per_pct": round(summary.motor_energy_wh / used, 2) if used and used >= 5 else None,
        },
        "environment": {
            "temperature_min_c": min(temps, default=None),
            "temperature_max_c": max(temps, default=None),
            "temperature_avg_c": round(sum(temps) / len(temps), 1) if temps else None,
            "pressure_min_kpa": min(press, default=None),
            "pressure_max_kpa": max(press, default=None),
        },
        "altitude": {
            "min_m": min(alts, default=None),
            "max_m": max(alts, default=None),
            "start_m": alts[0] if alts else None,
            "end_m": alts[-1] if alts else None,
            "samples_ascent_m": summary.samples_ascent_m,
            "samples_descent_m": summary.samples_descent_m,
        },
        "stops": _stops(s, dts),
        "gps": {
            "points": len(points),
            "coverage_pct": round(100 * sum(1 for x in s if x.latitude is not None) / len(s), 1) if s else 0,
            "length_m": round(track_length_m(points)) if points else 0,
            "bbox": list(box) if box else None,
            "preview": [list(p) for p in ride.header.preview],
        },
        "series": _series(s, dts, series_points),
        "device_stats": None,
    }
    # Nachrangige Auswertungen: ein Fehler darin darf den Import der Fahrt nicht verhindern.
    for key, compute in (("segments", lambda: analyze_segments(ride, dts, points)), ("advice", lambda: ride_advice(s, dts))):
        try:
            result[key] = compute()
        except Exception:
            log.exception("Auswertung '%s' der Fahrt %s fehlgeschlagen", key, ride.header.ride_id)
    if sessions:
        stats = match_ride(ride, sessions)
        if stats:
            result["device_stats"] = _ride_stats_dict(stats)
    return result
