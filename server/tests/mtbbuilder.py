"""Erfundene MTB-Fahrten für Abschnitts-Tests (Port von ``MtbTestSupport.kt`` der App), Ursprung im Atlantik."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from ridebuilder import ride

LAT0 = LON0 = 0.5
M_PER_DEG = math.pi / 180 * 6_371_000.0

CLIMB_PATH = [(0.0, 0.0), (600.0, 0.0)]
DESCENT_A = [(600.0, 0.0), (300.0, 150.0), (0.0, 0.0)]
DESCENT_B = [(600.0, 0.0), (300.0, -150.0), (0.0, 0.0)]


@dataclass
class Leg:
    """Teilstück: Polylinie in Metern (Ost, Nord), Höhe linear, ``coast_pct`` = Anteil der Sekunden ohne Treten."""

    path: list
    alt_from: float
    alt_to: float
    speed_kmh: float
    coast_pct: int = 0
    rider_w: int = 150
    motor_w: int = 200
    assist: int = 2
    gear: int = 5
    pause_at: float | None = None
    pause_s: int = 0
    rest_s: int = 0


def climb_leg(speed_kmh: float = 10.0, assist: int = 3) -> Leg:
    return Leg(CLIMB_PATH, 500.0, 570.0, speed_kmh, rider_w=200, motor_w=250, assist=assist, gear=3)


def descent_leg(path=DESCENT_A, pause_at=None, pause_s=0) -> Leg:
    return Leg(path, 570.0, 500.0, 25.0, 80, rider_w=120, motor_w=60, assist=1, gear=7, pause_at=pause_at, pause_s=pause_s, rest_s=8)


def sawtooth(laps: int, pause_in_second: bool = False, assist: int = 3) -> list[Leg]:
    return [leg for i in range(laps)
            for leg in (climb_leg(assist=assist), descent_leg(pause_at=0.5 if pause_in_second and i == 1 else None, pause_s=8))]


def _at(path, s):
    for i in range(1, len(path)):
        (ax, ay), (bx, by) = path[i - 1], path[i]
        seg = math.hypot(bx - ax, by - ay)
        if s <= seg or i == len(path) - 1:
            t = 0.0 if seg == 0 else min(1.0, max(0.0, s / seg))
            return ax + (bx - ax) * t, ay + (by - ay) * t
        s -= seg
    return path[-1]


def mtb_ride(ride_id: int, start: int, legs: list[Leg], noise: float = 0.0, seed: int = 1, gps: bool = True, altitude: bool = True) -> bytes:
    """Fahrt im Sekundentakt mit GPS, Höhe, Tempo, Trittfrequenz, Leistung, Stufe, Gang und Akku (90 %, -1 je 60 s)."""
    rnd = random.Random(seed)
    rows: list[tuple] = []  # x, y, alt, speed, cadence, rider, motor, assist, gear, dist
    travelled = 0.0
    for leg in legs:
        length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(leg.path, leg.path[1:]))
        v = leg.speed_kmh / 3.6
        k, paused = 0, False
        while True:
            s = min(length, k * v)
            x, y = _at(leg.path, s)
            alt = leg.alt_from + (leg.alt_to - leg.alt_from) * s / length
            coast = leg.coast_pct > 0 and k % 10 < leg.coast_pct // 10

            def emit(speed, still):
                pedal = not still and not coast
                rows.append((x, y, alt + (rnd.random() - 0.5) * 0.3, speed, 80 if pedal else 0, leg.rider_w if pedal else 0,
                             0 if still else leg.motor_w, leg.assist, leg.gear, int(travelled + s)))

            emit(leg.speed_kmh, False)
            if not paused and leg.pause_at is not None and s >= leg.pause_at * length:
                paused = True
                for _ in range(leg.pause_s):
                    emit(0.0, True)
            if s >= length:
                break
            k += 1
        x, y = leg.path[-1]
        rows += [(x, y, leg.alt_to, 0.0, 0, 0, 0, leg.assist, leg.gear, int(travelled + length))] * leg.rest_s
        travelled += length

    cos_lat = math.cos(LAT0 * math.pi / 180)
    samples = []
    for i, (x, y, alt, speed, cadence, rider, motor, assist, gear, dist) in enumerate(rows):
        nx = (rnd.random() - 0.5) * 2 * noise if noise else 0.0
        ny = (rnd.random() - 0.5) * 2 * noise if noise else 0.0
        fields = {6: i, 7: int(speed * 100), 8: assist, 9: cadence * 100, 13: rider * 100, 14: motor * 100, 22: gear, 23: dist,
                  71: 90 - i // 60, 72: start + i}
        if gps:
            fields[31] = float(LAT0 + (y + ny) / M_PER_DEG)
            fields[32] = float(LON0 + (x + nx) / (M_PER_DEG * cos_lat))
        if altitude:
            fields[39] = int(alt * 100)
        samples.append(fields)
    return ride(samples, ride_id=ride_id, start=start, end=start + len(rows), distance=int(travelled))
