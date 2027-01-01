import json
from dataclasses import fields

import pytest

from avinox.analysis import analyze, assist_name, best_efforts, histogram
from avinox.buried import parse_buried
from avinox.ride_rec import Sample, parse_ride
from ridebuilder import ride
from test_buried import LINES

T0 = 1_800_000_000


def s(t, speed=18.0, rider=100, motor=200, assist=2, gear=5, battery=80):
    return {72: T0 + t, 7: int(speed * 100), 13: rider * 100, 14: motor * 100, 8: assist, 22: gear, 71: battery, 23: int(5 * t)}


def test_histogram_and_names():
    assert histogram([0, 10, 60, 60, 2000], [1, 1, 1, 2, 1], [1, 50, 1000]) == {"<1": 1, "1–50": 1, "50–1000": 3, "≥1000": 1}
    assert (assist_name(2), assist_name(4), assist_name(21), assist_name(9)) == ("trail", "auto", "eigen_21", "stufe_9")
    assert assist_name(21, {21: "Tour"}) == "Tour"


def test_best_efforts():
    values = [0] * 10 + [300] * 5 + [0] * 10
    assert best_efforts(values, [5, 10, 60]) == {"5s": 300, "10s": 150}


def test_analyze_synthetic_ride():
    samples = [s(t, assist=2, gear=5) for t in range(60)]
    samples += [s(60 + t, speed=0, rider=0, motor=0, assist=2, gear=5) for t in range(40)]  # Stopp 40 s
    samples += [s(100 + t, assist=4, gear=7, battery=79) for t in range(30)]
    a = analyze(parse_ride(ride(samples, start=T0, end=T0 + 130)))
    assert a["assist"]["seconds_per_mode"] == {"trail": 100, "auto": 30}
    assert a["assist"]["changes"] == 1
    assert a["gears"]["seconds_per_gear"] == {"5": 100, "7": 30} and a["gears"]["changes"] == 1
    assert a["assist"]["per_mode"]["trail"]["avg_moving_speed_kmh"] == 18
    assert len(a["stops"]) == 1 and a["stops"][0]["duration_s"] == 40
    assert a["energy"]["motor_share_pct"] == pytest.approx(66.7, abs=0.1)
    assert a["battery"]["used_pct"] == 1
    assert a["distributions"]["rider_power_s"]["100–150"] == 90
    assert a["series"]["bucket_s"] == 1 and len(a["series"]["rows"]) == 130
    assert a["device_stats"] is None and a["gps"]["points"] == 0
    json.dumps(a)  # muss serialisierbar sein


def test_series_is_downsampled():
    a = analyze(parse_ride(ride([s(t) for t in range(250)])), series_points=100)
    assert a["series"]["bucket_s"] == 3 and len(a["series"]["rows"]) == 84


def test_analyze_with_device_stats():
    end = T0 + 7712
    data = ride([s(0)], start=T0, end=end, count=7643, distance=18368)
    sessions = parse_buried(LINES.replace("2026-11-5-22:58:43", "2027-1-15-16:8:32"))
    a = analyze(parse_ride(data), sessions)
    assert a["device_stats"]["seconds_per_assist_mode"]["trail"] == 4933
    assert a["device_stats"]["session"]["boot_count"] == 7
    json.dumps(a)


def test_custom_mode_names():
    samples = [s(t, assist=21) for t in range(10)] + [s(10 + t, assist=20) for t in range(5)]
    a = analyze(parse_ride(ride(samples)), custom_names={21: "Tour"})
    assert a["assist"]["seconds_per_mode"] == {"eigen_20": 5, "Tour": 10}


def test_share_gradient_cadence():
    def g(t, grad, rider, motor, cad=0, gear=5, speed=18.0):
        d = s(t, speed=speed, rider=rider, motor=motor, gear=gear)
        d[40] = int(grad * 100) & 0xFFFF if grad >= 0 else (int(grad * 100) + 65536)
        d[9] = int(cad * 100)
        return d
    samples = [g(t, 0, 0, 200) for t in range(10)]            # nur Motor
    samples += [g(10 + t, 0, 100, 100, cad=80) for t in range(20)]  # 50 %
    samples += [g(30 + t, 5, 150, 50, cad=60) for t in range(10)]   # 25 %, Steigung 3-6
    a = analyze(parse_ride(ride(samples, start=T0, end=T0 + 40)))
    bg = a["by_gradient"]
    assert bg["-1–1"]["seconds"] == 30 and bg["-1–1"]["avg_rider_power_w"] == 67
    assert bg["-1–1"]["avg_pedaling_power_w"] == 100 and bg["-1–1"]["pedaling_seconds"] == 20
    assert bg["3–6"] == {"seconds": 10, "avg_rider_power_w": 150, "avg_pedaling_power_w": 150, "pedaling_seconds": 10, "avg_motor_power_w": 50, "avg_speed_kmh": 18.0}
    assert a["gears"]["per_gear"]["5"]["avg_cadence_rpm"] == 73
    assert a["gears"]["per_gear"]["5"]["pedaling_seconds"] == 30
    json.dumps(a)


def test_motor_load_per_gear():
    def g(t, speed=18.0, motor=400, cad=40, gear=9):
        d = s(t, speed=speed, motor=motor, gear=gear)
        d[9] = int(cad * 100)
        return d
    samples = [g(t, motor=100, cad=80) for t in range(5)]        # nicht hoch
    samples += [g(5 + t) for t in range(4)]                      # 4 s schwer: zählt nicht
    samples += [g(9 + t, motor=100, cad=80) for t in range(2)]
    samples += [g(11 + t) for t in range(6)]                     # 6 s schwer: zählt
    samples += [g(17 + t, speed=0.0, motor=0, cad=0) for t in range(3)]  # Halt
    samples += [g(20 + t, gear=7, cad=80) for t in range(3)]     # Anfahren in Gang 7, hohe Last, nicht schwer
    a = analyze(parse_ride(ride(samples, start=T0, end=T0 + 25)))
    pg = a["gears"]["per_gear"]
    assert pg["9"]["high_motor_seconds"] == 10
    assert pg["9"]["grinding_seconds"] == 6
    assert pg["7"]["high_motor_seconds"] == 3 and pg["7"]["grinding_seconds"] == 0
    assert a["gears"]["starts_per_gear"] == {"7": 1}


def test_load_hints():
    def g(t, gear, cad=40, motor=400, speed=18.0):
        d = s(t, speed=speed, motor=motor, gear=gear)
        d[9] = int(cad * 100)
        return d
    # Gang 2 (leichtester) und Gang 9: je 70 s schwer; Gang 9 dazu 3 Anfahrten
    samples = [g(t, 2) for t in range(70)] + [g(70 + t, 9) for t in range(70)]
    t0 = 140
    for k in range(3):
        samples += [g(t0, 9, speed=0.0, motor=0, cad=0), g(t0 + 1, 9, cad=80, motor=0)]
        t0 += 2
    a = analyze(parse_ride(ride(samples, start=T0, end=T0 + t0)))
    assert a["gears"]["load_hints"] == {"grinding": [9], "heavy_starts": [9]}
    # nur ein Gang genutzt: nichts melden
    a = analyze(parse_ride(ride([g(t, 3) for t in range(70)], start=T0, end=T0 + 70)))
    assert a["gears"]["load_hints"] == {"grinding": [], "heavy_starts": []}


def test_load_hints_ignore_short_gears():
    def g(t, gear, speed=18.0, cad=40):
        d = s(t, speed=speed, motor=400, gear=gear)
        d[9] = int(cad * 100)
        return d
    samples = [g(t, 2) for t in range(40)] + [g(40 + t, 4) for t in range(70)]
    t0 = 110
    for k in range(3):  # 3 Anfahrten in Gang 6, aber nur ca. 6 s Fahrzeit
        samples += [g(t0, 6, speed=0.0), g(t0 + 1, 6, cad=80), g(t0 + 2, 6, cad=80)]
        t0 += 3
    samples += [g(t0 + k, 8, cad=80) for k in range(2)]
    a = analyze(parse_ride(ride(samples, start=T0, end=T0 + t0 + 2)))
    assert a["gears"]["starts_per_gear"]["6"] == 3
    assert a["gears"]["load_hints"] == {"grinding": [4], "heavy_starts": []}


def test_gradient_bin_without_pedaling():
    a = analyze(parse_ride(ride([{**s(t, rider=0, motor=100), 40: 500} for t in range(5)])))
    (b,) = a["by_gradient"].values()
    assert b["avg_pedaling_power_w"] is None and b["pedaling_seconds"] == 0 and b["avg_rider_power_w"] == 0


def _sample(i: int, t: int, assist: int, motor: float = 200.0, rider_nm: float = 20.0, motor_nm: float = 40.0) -> Sample:
    """Erfundenes Sample mit 18 km/h (5 m/s)."""
    values = {f.name: None for f in fields(Sample)}
    values.update(
        seq=i, timestamp=1_700_000_000 + t, speed_kmh=18.0, assist_level=assist, cadence_rpm=70.0,
        motor_torque_nm=motor_nm, rider_torque_nm=rider_nm, total_torque_nm=0.0, rider_power_w=100.0,
        motor_power_w=motor, total_power_w=100.0 + motor, gear=5, distance_m=0, imu=(), event=0, extra={},
    )
    return Sample(**values)


def _ride(samples: list[Sample]):
    parsed = parse_ride(ride([], distance=2000))
    parsed.samples = samples
    return parsed


def test_motor_energy_per_mode():
    # 200 s Stufe 1 (1 km), 150 s Stufe 2, 50 s Stufe 3 (250 m, ohne Wert je Kilometer)
    samples = [_sample(i, i, 1 if i < 200 else 2 if i < 350 else 3, motor=137.0 + i % 7) for i in range(400)]
    a = analyze(_ride(samples))
    modes = a["assist"]["per_mode"]
    assert sum(m["motor_wh"] for m in modes.values()) == pytest.approx(a["energy"]["motor_wh"], abs=0.05 * len(modes) + 0.05)
    assert modes["eco"]["motor_wh_per_km"] == pytest.approx(modes["eco"]["motor_wh"], abs=0.1)
    assert modes["turbo"]["motor_wh_per_km"] is None
    assert "motor_wh" not in a["gears"]["per_gear"]["5"]


@pytest.mark.parametrize("seconds,has_value", [(100, True), (99, False)])
def test_motor_wh_per_km_from_500_m(seconds, has_value):
    mode = analyze(_ride([_sample(i, i, 1) for i in range(seconds)]))["assist"]["per_mode"]["eco"]
    assert (mode["motor_wh_per_km"] is not None) == has_value


def test_assist_timeline_with_change_and_pause():
    # 10 s Stufe 1, 10 s Stufe 2, Pause von 10 min, 10 s Stufe 2
    samples = [_sample(i, i + (600 if i >= 20 else 0), 1 if i < 10 else 2) for i in range(30)]
    parts = analyze(_ride(samples))["assist"]["timeline"]
    assert [p["mode"] for p in parts] == ["eco", "trail", "trail"]
    # das letzte Sample vor der Pause zählt wie in den Intervallen mit 0 s
    assert [(p["start_s"], p["end_s"]) for p in parts] == [(0, 10), (10, 19), (19, 29)]


def test_series_torque_columns_at_end():
    samples = [_sample(i, i, 1, rider_nm=20.0 + i, motor_nm=40.0 + (i % 2) * 0.25) for i in range(10)]
    series = analyze(_ride(samples), series_points=5)["series"]
    assert series["fields"][-2:] == ["rider_torque_nm", "motor_torque_nm"]
    assert [r[-2] for r in series["rows"]] == [20.5, 22.5, 24.5, 26.5, 28.5]
    assert [r[-1] for r in series["rows"]] == [40.1] * 5
