"""Fahrhinweise ohne KI (Port aus der App: ``RideAdvice.kt``).

Je Fahrt entsteht der Block ``advice`` (:func:`ride_advice`), für alle Fahrten fasst :func:`combine_advice`
die Blöcke zusammen. Die Ausgabe ist sprachneutral (Codes und Zahlen), Texte stehen in ``server/i18n.py``.
Schwellen und Rundungen wie in der App; die Verschleiß-Hinweise fehlen, der Server hat keine Garage.
"""

from __future__ import annotations

from .ride_rec import Sample
from .summary import MAX_GAP_S, MOVING_MIN_KMH, _intervals

GEAR_TOO_HEAVY = "gear_too_heavy"
GEAR_TOO_LIGHT = "gear_too_light"
HEAVY_START = "heavy_start"
SHIFT_UNDER_LOAD = "shift_under_load"
ASSIST_TOO_HIGH_FLAT = "assist_too_high_flat"
ASSIST_TOO_LOW_STEEP = "assist_too_low_steep"
OVER_25_HIGH_ASSIST = "over_25_high_assist"
CLIMB_FADE = "climb_fade"
HR_HIGH_LOW_ASSIST = "hr_high_low_assist"
TREND_HEAVY_BETTER = "trend_heavy_better"
TREND_HEAVY_WORSE = "trend_heavy_worse"

INFO, TIP, WARN = "info", "tip", "warn"

# Schwellen wie in der App
CAD_HEAVY_BELOW = 60.0
CAD_FIT_FROM = 70.0
CAD_FIT_TO = 95.0
CAD_LIGHT_ABOVE = 100.0
HIGH_MOTOR_W = 300.0
HIGH_TORQUE_NM = 40.0
LOW_LOAD_W = 150.0
SHIFT_LOAD_W = 800.0
FLAT_ABS_GRADE = 2.0
STEEP_GRADE = 8.0
OVER_SPEED_KMH = 25.0
CLIMB_GRADE = 4.0
CLIMB_MIN_S = 120
CLIMB_SMOOTH = 10
CLIMB_GAP_S = 15
CLIMB_MIN_FIRST_W = 50.0
CLIMB_FADE_RATIO = 0.75
HR_HIGH_SHARE = 0.85
HR_MIN_S = 600
HIGH_STARTS_MIN = 3
GEAR_MIN_MOVING_S = 30
TREND_RIDES = 10
"""Trend: die letzten 10 Fahrten gegen die davor."""

HIGH_ASSIST = (3, 5)
"""Turbo und Boost; „auto“ und eigene Modi zählen nicht."""
LOW_ASSIST = (0, 1)

# Mindestdauern für Hinweise: je Fahrt und gesamt
MINS_RIDE = {"pedaling": 300.0, "flat": 300.0, "over": 120.0, "steep": 60.0, "shifts": 10.0, "hr": 300.0}
MINS_TOTAL = {"pedaling": 1800.0, "flat": 1800.0, "over": 600.0, "steep": 300.0, "shifts": 30.0, "hr": 1800.0}


def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole > 0 else None


def _per_min(wh: float, s: float) -> float | None:
    return round(wh / (s / 60.0), 2) if s >= 60 else None


class Totals:
    """Rohsummen; aus einer Fahrt oder aus den Blöcken vieler Fahrten, dann :meth:`block`."""

    SUMS = (
        "moving_s", "pedaling_s", "heavy_s", "fit_s", "light_s", "heavy_wh", "fit_wh", "shifts", "loaded_shifts", "flat_s",
        "high_flat_s", "high_flat_wh", "steep_low_s", "over_s", "over_dist_m", "moving_dist_m", "over_high_s", "climbs",
        "fades", "worst_drop", "worst_first_w", "worst_last_w", "hr_s", "hr_max", "hr_high_s", "hr_high_low_s",
    )

    def __init__(self) -> None:
        for name in self.SUMS:
            setattr(self, name, 0.0)
        self.heavy_by_gear: dict[str, float] = {}
        self.light_by_gear: dict[str, float] = {}
        self.heavy_start_gears: set[int] = set()
        self.heavy_start_rides = 0

    def block(self) -> dict:
        def top(m: dict[str, float]) -> list[int]:
            ranked = sorted((-v, int(k)) for k, v in m.items() if v > 0)
            return [g for _, g in ranked[:3]]

        def by_gear(m: dict[str, float]) -> dict[str, int]:
            return {k: round(v) for k, v in sorted(m.items(), key=lambda kv: int(kv[0]))}

        return {
            "version": 1,
            "moving_s": round(self.moving_s),
            "pedaling_s": round(self.pedaling_s),
            "gear": {
                "heavy_s": round(self.heavy_s),
                "fit_s": round(self.fit_s),
                "light_s": round(self.light_s),
                "heavy_pct": _pct(self.heavy_s, self.pedaling_s),
                "fit_pct": _pct(self.fit_s, self.pedaling_s),
                "light_pct": _pct(self.light_s, self.pedaling_s),
                "heavy_gears": top(self.heavy_by_gear),
                "light_gears": top(self.light_by_gear),
                "heavy_by_gear": by_gear(self.heavy_by_gear),
                "light_by_gear": by_gear(self.light_by_gear),
                "heavy_motor_wh": round(self.heavy_wh, 2),
                "fit_motor_wh": round(self.fit_wh, 2),
                "heavy_wh_per_min": _per_min(self.heavy_wh, self.heavy_s),
                "fit_wh_per_min": _per_min(self.fit_wh, self.fit_s),
            },
            "start": {"heavy_gears": sorted(self.heavy_start_gears), "heavy_rides": self.heavy_start_rides},
            "shifts": {
                "total": round(self.shifts),
                "under_load": round(self.loaded_shifts),
                "under_load_pct": _pct(self.loaded_shifts, self.shifts),
            },
            "terrain": {
                "flat_s": round(self.flat_s),
                "high_assist_flat_s": round(self.high_flat_s),
                "high_assist_flat_pct": _pct(self.high_flat_s, self.flat_s),
                "high_assist_flat_motor_wh": round(self.high_flat_wh, 2),
                "steep_low_assist_s": round(self.steep_low_s),
            },
            "over_25": {
                "s": round(self.over_s),
                "pct": _pct(self.over_s, self.moving_s),
                "distance_m": round(self.over_dist_m),
                "distance_pct": _pct(self.over_dist_m, self.moving_dist_m),
                "moving_distance_m": round(self.moving_dist_m),
                "high_assist_s": round(self.over_high_s),
                "high_assist_pct": _pct(self.over_high_s, self.over_s),
            },
            "climbs": {
                "count": round(self.climbs),
                "fade_count": round(self.fades),
                "worst_drop_pct": round(self.worst_drop, 1) if self.fades > 0 else None,
                "worst_first_w": round(self.worst_first_w) if self.fades > 0 else None,
                "worst_last_w": round(self.worst_last_w) if self.fades > 0 else None,
            },
            "heart_rate": {
                "seconds": round(self.hr_s), "max_bpm": round(self.hr_max), "high_s": round(self.hr_high_s),
                "high_low_assist_s": round(self.hr_high_low_s),
            } if self.hr_s >= 1 else None,
        }

    def add(self, b: dict) -> None:
        """Addiert den Block einer Fahrt (Gegenstück zu :meth:`block`)."""
        d = lambda *path: float(_get(b, *path) or 0)  # noqa: E731
        self.moving_s += d("moving_s")
        self.pedaling_s += d("pedaling_s")
        self.heavy_s += d("gear", "heavy_s")
        self.fit_s += d("gear", "fit_s")
        self.light_s += d("gear", "light_s")
        self.heavy_wh += d("gear", "heavy_motor_wh")
        self.fit_wh += d("gear", "fit_motor_wh")
        for key, into in (("heavy_by_gear", self.heavy_by_gear), ("light_by_gear", self.light_by_gear)):
            for gear, seconds in (_get(b, "gear", key) or {}).items():
                into[gear] = into.get(gear, 0.0) + (seconds or 0)
        gears = _get(b, "start", "heavy_gears") or []
        self.heavy_start_gears.update(gears)
        if gears:
            self.heavy_start_rides += 1
        self.shifts += d("shifts", "total")
        self.loaded_shifts += d("shifts", "under_load")
        self.flat_s += d("terrain", "flat_s")
        self.high_flat_s += d("terrain", "high_assist_flat_s")
        self.high_flat_wh += d("terrain", "high_assist_flat_motor_wh")
        self.steep_low_s += d("terrain", "steep_low_assist_s")
        self.over_s += d("over_25", "s")
        self.over_dist_m += d("over_25", "distance_m")
        self.over_high_s += d("over_25", "high_assist_s")
        self.moving_dist_m += d("over_25", "moving_distance_m")
        self.climbs += d("climbs", "count")
        self.fades += d("climbs", "fade_count")
        drop = d("climbs", "worst_drop_pct")
        if drop > self.worst_drop:
            self.worst_drop = drop
            self.worst_first_w = d("climbs", "worst_first_w")
            self.worst_last_w = d("climbs", "worst_last_w")
        self.hr_s += d("heart_rate", "seconds")
        self.hr_high_s += d("heart_rate", "high_s")
        self.hr_high_low_s += d("heart_rate", "high_low_assist_s")
        self.hr_max = max(self.hr_max, d("heart_rate", "max_bpm"))


def _get(m, *path):
    for key in path:
        m = m.get(key) if isinstance(m, dict) else None
    return m


def _used_gear_range(samples: list[Sample], dts: list[int]) -> tuple[int, int] | None:
    """Leichtester und schwerster Gang mit mindestens ``GEAR_MIN_MOVING_S`` Fahrzeit."""
    seconds: dict[int, int] = {}
    for s, dt in zip(samples, dts):
        if s.speed_kmh >= MOVING_MIN_KMH and s.gear:
            seconds[s.gear] = seconds.get(s.gear, 0) + dt
    gears = [g for g, sec in seconds.items() if sec >= GEAR_MIN_MOVING_S]
    return (min(gears), max(gears)) if gears else None


def find_climbs(samples: list[Sample], dts: list[int]) -> list[range]:
    """Steigungen ab ``CLIMB_GRADE`` % von mindestens ``CLIMB_MIN_S`` Sekunden als Indexbereiche."""
    n = len(samples)
    half = CLIMB_SMOOTH // 2
    smooth: list[float | None] = [None] * n
    for i in range(n):
        total, count = 0.0, 0
        for j in range(max(0, i - half), min(n - 1, i + half) + 1):
            g = samples[j].gradient_pct
            if g is not None:
                total += g
                count += 1
        if count >= half:
            smooth[i] = total / count
    out: list[range] = []
    start = last = -1
    gap = 0

    def close() -> None:
        nonlocal start
        if start >= 0 and sum(dts[start : last + 1]) >= CLIMB_MIN_S:
            out.append(range(start, last + 1))
        start = -1

    for i in range(n):
        if smooth[i] is not None and smooth[i] >= CLIMB_GRADE and samples[i].speed_kmh >= MOVING_MIN_KMH:
            if start < 0:
                start = i
            last = i
            gap = 0
        elif start >= 0:
            gap += max(dts[i], 1)
            if gap > CLIMB_GAP_S:
                close()
    close()
    return out


def _totals(samples: list[Sample], dts: list[int]) -> Totals:
    t = Totals()
    n = len(samples)
    gear_range = _used_gear_range(samples, dts)
    moving_dist = max_hr = hr_seconds = 0.0
    for x, w in zip(samples, dts):
        dt = float(w)
        if dt <= 0.0:
            continue
        h = x.heart_rate_bpm
        if h is not None and h > 0:
            hr_seconds += dt
            max_hr = max(max_hr, float(h))
        if x.speed_kmh < MOVING_MIN_KMH:
            continue
        t.moving_s += dt
        dist_m = x.speed_kmh / 3.6 * dt
        moving_dist += dist_m
        high = x.assist_level in HIGH_ASSIST
        if x.speed_kmh >= OVER_SPEED_KMH:
            t.over_s += dt
            t.over_dist_m += dist_m
            if high:
                t.over_high_s += dt
        grade = x.gradient_pct
        if grade is not None:
            if abs(grade) < FLAT_ABS_GRADE:
                t.flat_s += dt
                if high:
                    t.high_flat_s += dt
                    t.high_flat_wh += x.motor_power_w * dt / 3600.0
            if grade >= STEEP_GRADE and x.assist_level in LOW_ASSIST and 0 < x.cadence_rpm < CAD_HEAVY_BELOW:
                t.steep_low_s += dt
        if x.cadence_rpm > 0 and x.rider_power_w > 0:
            t.pedaling_s += dt
            c = x.cadence_rpm
            wh = x.motor_power_w * dt / 3600.0
            gear = x.gear
            high_load = x.motor_power_w >= HIGH_MOTOR_W or x.rider_torque_nm >= HIGH_TORQUE_NM
            low_load = x.rider_power_w < LOW_LOAD_W
            if c < CAD_HEAVY_BELOW and high_load and gear and (gear_range is None or gear != gear_range[0]):
                t.heavy_s += dt
                t.heavy_wh += wh
                t.heavy_by_gear[str(gear)] = t.heavy_by_gear.get(str(gear), 0.0) + dt
            elif CAD_FIT_FROM <= c <= CAD_FIT_TO:
                t.fit_s += dt
                t.fit_wh += wh
            elif c > CAD_LIGHT_ABOVE and low_load and gear and (gear_range is None or gear != gear_range[1]):
                t.light_s += dt
                t.light_by_gear[str(gear)] = t.light_by_gear.get(str(gear), 0.0) + dt
    t.moving_dist_m = moving_dist

    # Schalten unter Last: Wechsel zwischen zwei Gängen (beide nicht 0), Last aus den Samples um den Wechsel.
    for i in range(1, n):
        a, b = samples[i - 1], samples[i]
        if a.gear == b.gear or not a.gear or not b.gear or not 1 <= dts[i - 1] <= MAX_GAP_S:
            continue
        t.shifts += 1
        peak = max([0.0] + [s.rider_power_w + s.motor_power_w for s in samples[max(0, i - 2) : min(n - 1, i + 1) + 1]])
        if peak >= SHIFT_LOAD_W:
            t.loaded_shifts += 1

    # Anfahren im schweren Gang (Fahrtbeginn mitten in der Bewegung zählt nicht)
    if gear_range is not None and gear_range[1] >= 8:
        starts: dict[int, int] = {}
        prev_moving = True
        for s in samples:
            moving = s.speed_kmh >= MOVING_MIN_KMH
            if moving and not prev_moving and s.gear:
                starts[s.gear] = starts.get(s.gear, 0) + 1
            prev_moving = moving
        t.heavy_start_gears.update(g for g, c in starts.items() if c >= HIGH_STARTS_MIN and g * 2 > gear_range[1])
        if t.heavy_start_gears:
            t.heavy_start_rides = 1

    # Einteilung am Anstieg: Fahrerleistung im ersten gegen das letzte Drittel (nach Zeit)
    for r in find_climbs(samples, dts):
        total = sum(dts[k] for k in r)
        acc = 0
        first_sum = first_t = last_sum = last_t = 0.0
        for k in r:
            if acc * 3 < total:
                first_sum += samples[k].rider_power_w * dts[k]
                first_t += dts[k]
            if acc * 3 >= total * 2:
                last_sum += samples[k].rider_power_w * dts[k]
                last_t += dts[k]
            acc += dts[k]
        if first_t <= 0 or last_t <= 0:
            continue
        first, last = first_sum / first_t, last_sum / last_t
        if first < CLIMB_MIN_FIRST_W:
            continue
        t.climbs += 1
        if last < CLIMB_FADE_RATIO * first:
            t.fades += 1
            drop = 100 * (1 - last / first)
            if drop > t.worst_drop:
                t.worst_drop, t.worst_first_w, t.worst_last_w = drop, first, last

    # Puls (nur mit genug Messwerten): Zeit ab 85 % des höchsten Pulses dieser Fahrt, davon bei Eco/aus
    if hr_seconds >= HR_MIN_S and max_hr >= 100:
        t.hr_s, t.hr_max = hr_seconds, max_hr
        for s, dt in zip(samples, dts):
            h = s.heart_rate_bpm
            if h is not None and dt > 0 and h >= HR_HIGH_SHARE * max_hr:
                t.hr_high_s += dt
                if s.assist_level in LOW_ASSIST and s.speed_kmh >= MOVING_MIN_KMH:
                    t.hr_high_low_s += dt
    return t


def _hint(code: str, severity: str, **values) -> dict:
    return {"code": code, "severity": severity, "values": values}


def _by_severity(hints: list[dict]) -> list[dict]:
    rank = {WARN: 0, TIP: 1}
    return sorted(hints, key=lambda h: rank.get(h["severity"], 2))  # stabil: gleiche Stufe behält die Reihenfolge


def _build_hints(b: dict, mins: dict, total: bool) -> list[dict]:
    """Nur Hinweise über den Schwellen, nach Dringlichkeit sortiert."""
    out: list[dict] = []
    gear = b["gear"]
    num = lambda *path: _get(b, *path) or 0  # noqa: E731
    pedaling = num("pedaling_s")
    heavy_pct, heavy_s = gear["heavy_pct"], num("gear", "heavy_s")
    if pedaling >= mins["pedaling"] and heavy_pct is not None and heavy_pct >= 15.0 and heavy_s >= 60:
        out.append(_hint(
            GEAR_TOO_HEAVY, WARN if heavy_pct >= 30.0 else TIP, heavy_pct=heavy_pct, heavy_s=heavy_s, gears=gear["heavy_gears"],
            heavy_wh=gear["heavy_motor_wh"], heavy_wh_per_min=gear["heavy_wh_per_min"], fit_wh_per_min=gear["fit_wh_per_min"],
        ))
    light_pct = gear["light_pct"]
    if pedaling >= mins["pedaling"] and light_pct is not None and light_pct >= 15.0:
        out.append(_hint(GEAR_TOO_LIGHT, INFO, light_pct=light_pct, light_s=gear["light_s"], gears=gear["light_gears"]))
    start_gears = _get(b, "start", "heavy_gears") or []
    start_rides = num("start", "heavy_rides")
    if start_gears and (not total or start_rides >= 3):
        out.append(_hint(HEAVY_START, TIP, gears=start_gears, rides=start_rides if total else None))
    shifts, loaded, loaded_pct = num("shifts", "total"), num("shifts", "under_load"), b["shifts"]["under_load_pct"]
    if shifts >= mins["shifts"] and loaded_pct is not None and loaded_pct >= 25.0:
        out.append(_hint(SHIFT_UNDER_LOAD, TIP, count=loaded, total=shifts, pct=loaded_pct))
    flat, high_flat, high_flat_pct = num("terrain", "flat_s"), num("terrain", "high_assist_flat_s"), b["terrain"]["high_assist_flat_pct"]
    if flat >= mins["flat"] and high_flat >= 120 and high_flat_pct is not None and high_flat_pct >= 30.0:
        out.append(_hint(ASSIST_TOO_HIGH_FLAT, TIP, seconds=high_flat, pct=high_flat_pct, wh=b["terrain"]["high_assist_flat_motor_wh"]))
    steep_low = num("terrain", "steep_low_assist_s")
    if steep_low >= mins["steep"]:
        out.append(_hint(ASSIST_TOO_LOW_STEEP, TIP, seconds=steep_low))
    over_s, over_high, over_high_pct = num("over_25", "s"), num("over_25", "high_assist_s"), b["over_25"]["high_assist_pct"]
    if over_s >= mins["over"] and over_high >= 60 and over_high_pct is not None and over_high_pct >= 40.0:
        out.append(_hint(OVER_25_HIGH_ASSIST, INFO, seconds=over_high, pct=over_high_pct, over_pct=b["over_25"]["pct"]))
    climbs = b["climbs"]
    if num("climbs", "fade_count") >= 1:
        out.append(_hint(
            CLIMB_FADE, TIP, count=climbs["fade_count"], climbs=climbs["count"], worst_drop_pct=climbs["worst_drop_pct"],
            first_w=climbs["worst_first_w"], last_w=climbs["worst_last_w"],
        ))
    hr_low = num("heart_rate", "high_low_assist_s")
    if num("heart_rate", "seconds") >= mins["hr"] and hr_low >= 300:
        out.append(_hint(HR_HIGH_LOW_ASSIST, TIP, seconds=hr_low, max_bpm=_get(b, "heart_rate", "max_bpm")))
    return _by_severity(out)


def ride_advice(samples: list[Sample], dts: list[int] | None = None) -> dict:
    """Hinweis-Block einer Fahrt; Gewicht je Sample ist seine Dauer (``dts``)."""
    block = _totals(samples, _intervals(samples) if dts is None else dts).block()
    block["hints"] = _build_hints(block, MINS_RIDE, total=False)
    return block


def _heavy_pct(blocks: list[dict]) -> float | None:
    t = Totals()
    for b in blocks:
        t.add(b)
    return t.block()["gear"]["heavy_pct"]


def combine_advice(blocks: list[dict]) -> dict:
    """Gesamtauswertung über die Blöcke vieler Fahrten, ``blocks`` in zeitlicher Reihenfolge (älteste zuerst).

    ``{block, hints, trend}``; ``trend`` vergleicht den Zu-schwer-Anteil der letzten 10 Fahrten mit den Fahrten davor.
    """
    t = Totals()
    for b in blocks:
        t.add(b)
    block = t.block()
    hints = _build_hints(block, MINS_TOTAL, total=True)
    trend = None
    recent, previous = blocks[-TREND_RIDES:], blocks[:-TREND_RIDES]
    if recent and previous:
        a, b = _heavy_pct(recent), _heavy_pct(previous)
        if a is not None and b is not None:
            trend = {"recent_rides": len(recent), "previous_rides": len(previous), "recent_pct": a, "previous_pct": b,
                     "delta_pct": round(a - b, 1)}
            if abs(trend["delta_pct"]) >= 5.0:
                hints.append(_hint(TREND_HEAVY_BETTER if trend["delta_pct"] < 0 else TREND_HEAVY_WORSE, INFO,
                                   recent_pct=a, previous_pct=b, delta_pct=trend["delta_pct"]))
    return {"block": block, "hints": _by_severity(hints), "trend": trend}
