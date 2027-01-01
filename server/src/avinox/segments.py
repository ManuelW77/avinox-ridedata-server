"""Anstiege, Abfahrten und Runden einer Fahrt (Port aus der App: ``Segments.kt``, ``SegmentStore.kt``).

Gesucht wird auf den GPS-Punkten mit Höhe, die Kennzahlen kommen aus den Samples, damit Stillstand und
Rollen sekundengenau zählen. Konstanten, Schwellen und Rundungen wie in der App, damit die Zahlen gleich sind.
Statt Indizes in die vereinfachte Strecke stehen hier Zeit (``offset_s``) und Strecke (``distance_m``) im Ergebnis;
GPS-Pfade werden nicht gespeichert (nur zum Erkennen der Runden gebraucht).
"""

from __future__ import annotations

import math
from bisect import bisect_left

from .ride_rec import Ride
from .summary import MOVING_MIN_KMH, _intervals
from .track import EARTH_RADIUS_M, TrackPoint, haversine_m, simplify, track_points

CLIMB = "climb"
DESCENT = "descent"

SEG_SMOOTH_HALF_M = 15.0
"""Höhenglättung: gleitender Mittelwert über ± 15 m Strecke."""
SEG_REVERSAL_M = 10.0
"""Hysterese: ein Gipfel/Tal gilt erst, wenn die Höhe danach um 10 m in die Gegenrichtung läuft."""
SEG_MIN_HEIGHT_M = 25.0
SEG_MIN_LENGTH_M = 200.0
SEG_MIN_AVG_GRADE_PCT = 3.0
SEG_STEP_MIN_M = 6.0
"""Höhensprünge des Sensors (Nachkalibrieren) ab 6 m und schneller als 5 m/s werden herausgerechnet."""
SEG_STEP_MAX_MS = 5.0
SEG_GRADE_WINDOW_M = 50.0
COAST_MIN_KMH = 5.0
COAST_MAX_RIDER_W = 10.0
SEG_STOP_KMH = 2.0
SEG_STOP_MIN_S = 5
SEG_STEEP_PCT = 10.0

PATH_END_RADIUS_M = 50.0
PATH_MIN_LENGTH_RATIO = 0.75
PATH_FRECHET_M = 40.0
PATH_DTW_MEAN_M = 15.0
PATH_RESAMPLE_M = 10.0
LAT_M = math.pi / 180 * 6_371_000.0
assert EARTH_RADIUS_M == 6_371_000


def _rd(v: float, digits: int) -> float:
    """Wie ``rd`` der App (``kotlin.math.round`` auf dem skalierten Wert, bei .5 zur geraden Zahl)."""
    f = 10.0 ** digits
    return round(v * f) / f


def _add(values) -> float:
    """Einfaches Aufaddieren wie Kotlins ``sumOf`` (Pythons ``sum`` rechnet bei Kommazahlen genauer)."""
    total = 0.0
    for v in values:
        total += v
    return total


def _most_common(weights: dict[int, int]) -> int | None:
    """Schlüssel mit dem größten Gewicht, bei Gleichstand der größte Schlüssel."""
    return max(weights.items(), key=lambda kv: (kv[1], kv[0]))[0] if weights else None


def turning_points(a: list[float], reversal: float = SEG_REVERSAL_M) -> list[int]:
    """Indizes der Gipfel und Täler mit Hysterese; erster und letzter Eintrag sind Anfang/Ende der Bewegung."""
    out: list[int] = []
    if len(a) < 2:
        return out
    direction = max_i = min_i = 0
    for i in range(1, len(a)):
        if a[i] > a[max_i]:
            max_i = i
        if a[i] < a[min_i]:
            min_i = i
        if direction == 0:
            if a[i] - a[min_i] >= reversal:
                out.append(min_i)
                direction, max_i = 1, i
            elif a[max_i] - a[i] >= reversal:
                out.append(max_i)
                direction, min_i = -1, i
        elif direction == 1:
            if a[max_i] - a[i] >= reversal:
                out.append(max_i)
                direction, min_i = -1, i
        elif a[i] - a[min_i] >= reversal:
            out.append(min_i)
            direction, max_i = 1, i
    if direction > 0:
        out.append(max_i)
    elif direction < 0:
        out.append(min_i)
    return out


def remove_steps(alt: list[float], t: list[float]) -> list[float]:
    """Entfernt Höhensprünge; ``t`` = Sekunden je Punkt."""
    out = list(alt)
    offset = 0.0
    for i in range(1, len(alt)):
        d = alt[i] - alt[i - 1]
        dt = max(1.0, t[i] - t[i - 1])
        if abs(d) >= SEG_STEP_MIN_M and abs(d) / dt > SEG_STEP_MAX_MS:
            offset -= d
        out[i] = alt[i] + offset
    return out


def smooth_by_distance(alt: list[float], dist: list[float], half_m: float = SEG_SMOOTH_HALF_M) -> list[float]:
    """Gleitender Mittelwert über ± ``half_m`` Strecke (``dist`` aufsteigend)."""
    n = len(alt)
    prefix = [0.0] * (n + 1)
    for i in range(n):
        prefix[i + 1] = prefix[i] + alt[i]
    out = [0.0] * n
    lo = hi = 0
    for i in range(n):
        while dist[lo] < dist[i] - half_m:
            lo += 1
        hi = max(hi, i)
        while hi + 1 < n and dist[hi + 1] <= dist[i] + half_m:
            hi += 1
        out[i] = (prefix[hi + 1] - prefix[lo]) / (hi - lo + 1)
    return out


def _nearest_index(a: list[int], v: int) -> int:
    i = bisect_left(a, v)
    if i == 0:
        return 0
    if i >= len(a):
        return len(a) - 1
    return i - 1 if v - a[i - 1] <= a[i] - v else i


# ------------------------------------------------------------------ Pfadvergleich (Runden)


def _to_xy(ll: list[tuple[float, float]], lat0: float, lon0: float) -> list[tuple[float, float]]:
    c = math.cos(lat0 * math.pi / 180)
    return [((lon - lon0) * LAT_M * c, (lat - lat0) * LAT_M) for lat, lon in ll]


def _length(p: list[tuple[float, float]]) -> float:
    total = 0.0
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        total += math.hypot(x1 - x0, y1 - y0)
    return total


def _resample(p: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    """Stützpunkte im Abstand ``step`` entlang des Pfads, erster und letzter Punkt bleiben."""
    if len(p) < 2:
        return p
    out = [p[0]]
    carry = 0.0
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        dx, dy = x1 - x0, y1 - y0
        seg = math.hypot(dx, dy)
        if seg == 0.0:
            continue
        pos = step - carry
        while pos <= seg:
            out.append((x0 + dx * pos / seg, y0 + dy * pos / seg))
            pos += step
        carry = seg - (pos - step)
    lx, ly = p[-1]
    if math.hypot(out[-1][0] - lx, out[-1][1] - ly) > 1e-6:
        out.append((lx, ly))
    return out


def path_match_score(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float | None:
    """Fréchet-Abstand in m, wenn beide Pfade (lat, lon) dieselbe Strecke in derselben Richtung beschreiben, sonst None."""
    if len(a) < 2 or len(b) < 2:
        return None
    if haversine_m(a[0][0], a[0][1], b[0][0], b[0][1]) > PATH_END_RADIUS_M:
        return None
    if haversine_m(a[-1][0], a[-1][1], b[-1][0], b[-1][1]) > PATH_END_RADIUS_M:
        return None
    lat0, lon0 = a[0]
    xa, xb = _to_xy(a, lat0, lon0), _to_xy(b, lat0, lon0)
    la, lb = _length(xa), _length(xb)
    if la <= 0.0 or lb <= 0.0 or min(la, lb) / max(la, lb) < PATH_MIN_LENGTH_RATIO:
        return None
    step = max(PATH_RESAMPLE_M, max(la, lb) / 400.0)
    pa, pb = _resample(xa, step), _resample(xb, step)
    # Zeilenweise Fréchet- und DTW-Tabelle; bei Gleichstand gewinnt (i-1, j) vor (i, j-1) vor (i-1, j-1).
    prev_fr: list[float] = []
    prev_dtw: list[float] = []
    prev_len: list[int] = []
    hypot = math.hypot
    for i, (x, y) in enumerate(pa):
        fr: list[float] = []
        dtw: list[float] = []
        ln: list[int] = []
        for j, (bx, by) in enumerate(pb):
            d = hypot(x - bx, y - by)
            if i == 0 and j == 0:
                fr.append(d)
                dtw.append(d)
                ln.append(1)
                continue
            best_fr = best_dtw = math.inf
            best_len = 0
            if i:
                best_fr, best_dtw, best_len = prev_fr[j], prev_dtw[j], prev_len[j]
            if j:
                if fr[j - 1] < best_fr:
                    best_fr = fr[j - 1]
                if dtw[j - 1] < best_dtw:
                    best_dtw, best_len = dtw[j - 1], ln[j - 1]
                if i:
                    if prev_fr[j - 1] < best_fr:
                        best_fr = prev_fr[j - 1]
                    if prev_dtw[j - 1] < best_dtw:
                        best_dtw, best_len = prev_dtw[j - 1], prev_len[j - 1]
            fr.append(best_fr if best_fr > d else d)
            dtw.append(best_dtw + d)
            ln.append(best_len + 1)
        # Jede Zuordnung läuft durch jede Zeile: liegt die ganze Zeile zu weit weg, steht das Ergebnis schon fest.
        if min(fr) > PATH_FRECHET_M:
            return None
        prev_fr, prev_dtw, prev_len = fr, dtw, ln
    frechet = prev_fr[-1]
    mean = prev_dtw[-1] / prev_len[-1]
    return frechet if frechet <= PATH_FRECHET_M and mean <= PATH_DTW_MEAN_M else None


# ------------------------------------------------------------------ Abschnitte


def _find_segments(ride: Ride, dts: list[int], points: list[TrackPoint] | None) -> list[dict]:
    """Abschnitte in Fahrtreihenfolge mit allen Zwischensummen (leer ohne GPS oder Höhe)."""
    everything = track_points(ride) if points is None else points
    if len(everything) < 10:
        return []
    simp_idx = [p.index for p in simplify(everything)]
    pts = [p for p in everything if p.altitude_m is not None]
    n = len(pts)
    if n < 10:
        return []
    offsets = []
    acc = 0
    for dt in dts:
        offsets.append(acc)
        acc += dt

    # Strecke: Sensor-Wegstrecke, sonst Haversine über die GPS-Punkte.
    dist = [0.0] * n
    if pts[-1].distance_m - pts[0].distance_m > 0:
        m = 0.0
        for i in range(n):
            m = max(m, float(pts[i].distance_m - pts[0].distance_m))
            dist[i] = m
    else:
        for i in range(1, n):
            dist[i] = dist[i - 1] + haversine_m(pts[i - 1].lat, pts[i - 1].lon, pts[i].lat, pts[i].lon)
    alt = remove_steps([p.altitude_m for p in pts], [float(offsets[p.index]) for p in pts])
    sm = smooth_by_distance(alt, dist)
    tps = turning_points(sm)

    out: list[dict] = []
    per_kind: dict[str, int] = {}
    for p, q in zip(tps, tps[1:]):
        dh = sm[q] - sm[p]
        length = dist[q] - dist[p]
        if abs(dh) < SEG_MIN_HEIGHT_M or length < SEG_MIN_LENGTH_M or abs(dh) / length * 100.0 < SEG_MIN_AVG_GRADE_PCT:
            continue
        kind = CLIMB if dh > 0 else DESCENT
        per_kind[kind] = per_kind.get(kind, 0) + 1
        out.append(_build(ride, pts, sm, dist, p, q, kind, per_kind[kind], simp_idx, dts, offsets, length, abs(dh)))
    return out


def _build(ride, pts, sm, dist, p, q, kind, number, simp_idx, dts, offsets, length, height) -> dict:
    s = ride.samples
    sa, sb = pts[p].index, pts[q].index
    climb = kind == CLIMB

    # Steigung über mindestens 50 m: steilste Stelle und (bei Anstiegen) die Samples des Steilstücks.
    steep = bytearray(len(s))
    steepest: float | None = None
    steepest_sample = sa
    j = p
    for i in range(p, q + 1):
        j = max(j, i)
        while j < q and dist[j] - dist[i] < SEG_GRADE_WINDOW_M:
            j += 1
        span = dist[j] - dist[i]
        if span < SEG_GRADE_WINDOW_M:
            break
        g = (sm[j] - sm[i]) / span * 100.0
        if steepest is None or (climb and g > steepest) or (not climb and g < steepest):
            steepest = g
            steepest_sample = pts[(i + j) // 2].index
        if climb and g > SEG_STEEP_PCT:
            for k in range(pts[i].index, pts[j].index):
                steep[k] = 1

    moving_s = fast = coast = stops = stop_s = run = gear_changes = steep_s = 0
    rider_ws = motor_ws = max_speed = 0.0
    steep_cad = steep_motor = steep_rider = 0.0
    assist: dict[int, int] = {}
    steep_assist: dict[int, int] = {}
    steep_gear: dict[int, int] = {}
    batt_first = batt_last = None
    for k in range(sa, sb):
        x = s[k]
        w = dts[k]
        max_speed = max(max_speed, x.speed_kmh)
        if x.speed_kmh >= MOVING_MIN_KMH:
            moving_s += w
            rider_ws += x.rider_power_w * w
            motor_ws += x.motor_power_w * w
            assist[x.assist_level] = assist.get(x.assist_level, 0) + w
        if x.speed_kmh > COAST_MIN_KMH:
            fast += w
            if x.cadence_rpm <= 0.0 or x.rider_power_w < COAST_MAX_RIDER_W:
                coast += w
        if x.speed_kmh < SEG_STOP_KMH:
            run += w
        else:
            if run > SEG_STOP_MIN_S:
                stops += 1
                stop_s += run
            run = 0
        if k > sa and x.gear != s[k - 1].gear and x.gear and s[k - 1].gear:
            gear_changes += 1
        if x.battery_pct is not None:
            if batt_first is None:
                batt_first = x.battery_pct
            batt_last = x.battery_pct
        if steep[k]:
            steep_s += w
            steep_cad += x.cadence_rpm * w
            steep_motor += x.motor_power_w * w
            steep_rider += x.rider_power_w * w
            steep_assist[x.assist_level] = steep_assist.get(x.assist_level, 0) + w
            if x.gear:
                steep_gear[x.gear] = steep_gear.get(x.gear, 0) + w
    if run > SEG_STOP_MIN_S:
        stops += 1
        stop_s += run

    duration = offsets[sb] - offsets[sa]
    steepest_m = None
    if steepest is not None:
        steepest_m = s[simp_idx[_nearest_index(simp_idx, steepest_sample)]].distance_m
    path = [(_rd(t.lat, 6), _rd(t.lon, 6)) for t in simplify(pts[p : q + 1])]
    return {
        "public": {
            "kind": kind,
            "number": number,
            "start_offset_s": offsets[sa],
            "end_offset_s": offsets[sb],
            "start_distance_m": s[sa].distance_m,
            "end_distance_m": s[sb].distance_m,
            "duration_s": duration,
            "length_m": _rd(length, 1),
            "height_m": _rd(height, 1),
            "avg_grade_pct": _rd(height / length * 100.0 * (1 if climb else -1), 1),
            "steepest_grade_pct": None if steepest is None else _rd(steepest, 1),
            "steepest_distance_m": steepest_m,
            "avg_speed_kmh": _rd(length / duration * 3.6, 1) if duration > 0 else None,
            "max_speed_kmh": _rd(max_speed, 1),
            "avg_rider_power_w": _rd(rider_ws / moving_s, 0) if moving_s > 0 else None,
            "avg_motor_power_w": _rd(motor_ws / moving_s, 0) if moving_s > 0 else None,
            "assist_level": _most_common(assist),
            "gear_changes": gear_changes,
            "coast_share_pct": _share(coast, fast),
            "stops": stops,
            "stop_time_s": stop_s,
            "battery_used_pct": None if batt_first is None else max(0, batt_first - batt_last),
        },
        "fast_s": fast, "coast_s": coast, "steep_s": steep_s, "steep_assist": _most_common(steep_assist),
        "steep_gear": _most_common(steep_gear), "steep_cad_ws": steep_cad, "steep_motor_ws": steep_motor,
        "steep_rider_ws": steep_rider, "path": path,
    }


def _share(part: int, whole: int) -> float | None:
    return _rd(part / whole * 100.0, 1) if whole > 0 else None


def _weighted_mode(rows: list[dict], key: str) -> int | None:
    weights: dict[int, int] = {}
    for r in rows:
        if r[key] is not None:
            weights[r[key]] = weights.get(r[key], 0) + r["steep_s"]
    return _most_common(weights)


def _steepest(rows: list[dict], pick) -> dict:
    """Erster Abschnitt mit dem extremsten Gefälle bzw. der größten Steigung (leeres dict ohne Werte)."""
    with_value = [r["public"] for r in rows if r["public"]["steepest_grade_pct"] is not None]
    return pick(with_value, key=lambda s: s["steepest_grade_pct"]) if with_value else {}


def _descent_summary(rows: list[dict]) -> dict:
    pub = [r["public"] for r in rows]
    time = sum(s["duration_s"] for s in pub)
    length = _add(s["length_m"] for s in pub)
    steepest = _steepest(rows, min)
    return {
        "count": len(rows),
        "descent_m": _rd(_add(s["height_m"] for s in pub), 1),
        "time_s": time,
        "length_m": _rd(length, 1),
        "avg_speed_kmh": _rd(length / time * 3.6, 1) if time > 0 else None,
        "max_speed_kmh": max((s["max_speed_kmh"] for s in pub if s["max_speed_kmh"] is not None), default=None),
        "steepest_grade_pct": steepest.get("steepest_grade_pct"),
        "steepest_distance_m": steepest.get("steepest_distance_m"),
        "coast_share_pct": _share(sum(r["coast_s"] for r in rows), sum(r["fast_s"] for r in rows)),
    }


def _climb_summary(rows: list[dict]) -> dict:
    pub = [r["public"] for r in rows]
    time = sum(s["duration_s"] for s in pub)
    length = _add(s["length_m"] for s in pub)
    steepest = _steepest(rows, max)
    steep_s = sum(r["steep_s"] for r in rows)
    motor = _add(r["steep_motor_ws"] for r in rows)
    rider = _add(r["steep_rider_ws"] for r in rows)
    return {
        "count": len(rows),
        "ascent_m": _rd(_add(s["height_m"] for s in pub), 1),
        "time_s": time,
        "length_m": _rd(length, 1),
        "avg_speed_kmh": _rd(length / time * 3.6, 1) if time > 0 else None,
        "steepest_grade_pct": steepest.get("steepest_grade_pct"),
        "steepest_distance_m": steepest.get("steepest_distance_m"),
        "steep_time_s": steep_s,
        "steep_assist_level": _weighted_mode(rows, "steep_assist"),
        "steep_gear": _weighted_mode(rows, "steep_gear"),
        "steep_cadence_rpm": _rd(_add(r["steep_cad_ws"] for r in rows) / steep_s, 1) if steep_s > 0 else None,
        "steep_motor_share_pct": _rd(motor / (motor + rider) * 100.0, 1) if motor + rider > 0 else None,
    }


def _laps(rows: list[dict]) -> list[dict]:
    """Runden: die am häufigsten gleich gefahrene Abfahrt samt dem Anstieg davor (ab zwei Durchfahrten)."""
    descents = [i for i, r in enumerate(rows) if r["public"]["kind"] == DESCENT]
    if len(descents) < 2:
        return []
    clusters: list[list[int]] = []
    for i in descents:
        home = next((c for c in clusters if path_match_score(rows[c[0]]["path"], rows[i]["path"]) is not None), None)
        if home is None:
            clusters.append([i])
        else:
            home.append(i)
    best = max(clusters, key=len)
    if len(best) < 2:
        return []
    fastest = min(rows[i]["public"]["duration_s"] for i in best)
    out = []
    for number, i in enumerate(best, 1):
        d = rows[i]["public"]
        prev = rows[i - 1]["public"] if i and rows[i - 1]["public"]["kind"] == CLIMB else None
        start = prev or d
        batt = [v for v in ((prev or {}).get("battery_used_pct"), d["battery_used_pct"]) if v is not None]
        out.append({
            "number": number,
            "start_offset_s": start["start_offset_s"],
            "end_offset_s": d["end_offset_s"],
            "start_distance_m": start["start_distance_m"],
            "end_distance_m": d["end_distance_m"],
            "duration_s": d["start_offset_s"] + d["duration_s"] - start["start_offset_s"],
            "descent_time_s": d["duration_s"],
            "descent_number": d["number"],
            "climb_time_s": prev["duration_s"] if prev else 0,
            "battery_used_pct": sum(batt) if batt else None,
            "fastest_descent": d["duration_s"] == fastest,
        })
    return out


def analyze_segments(ride: Ride, dts: list[int] | None = None, points: list[TrackPoint] | None = None) -> dict:
    """``{segments, descents, climbs, laps}``; ohne GPS oder Höhe sind die Listen leer und die Summen 0/None."""
    rows = _find_segments(ride, _intervals(ride.samples) if dts is None else dts, points)
    return {
        "segments": [r["public"] for r in rows],
        "descents": _descent_summary([r for r in rows if r["public"]["kind"] == DESCENT]),
        "climbs": _climb_summary([r for r in rows if r["public"]["kind"] == CLIMB]),
        "laps": _laps(rows),
    }
