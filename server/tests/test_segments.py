"""Anstiege, Abfahrten und Runden (Fälle aus ``MtbTest.kt`` der App) samt Fahrtseite – nur synthetische Daten."""

import math

import pytest

from avinox import analysis
from avinox.analysis import analyze
from avinox.ride_rec import parse_ride
from avinox.segments import analyze_segments, path_match_score, remove_steps, smooth_by_distance, turning_points
from mtbbuilder import DESCENT_A, DESCENT_B, Leg, M_PER_DEG, climb_leg, descent_leg, mtb_ride, sawtooth

T0 = 1_760_000_000


def segments(legs, **kw) -> dict:
    return analyze_segments(parse_ride(mtb_ride(1, T0, legs, **kw)))


def test_sawtooth_gives_climbs_and_descents():
    seg = segments(sawtooth(3, pause_in_second=True))
    assert [(s["kind"], s["number"]) for s in seg["segments"]] == [
        ("climb", 1), ("descent", 1), ("climb", 2), ("descent", 2), ("climb", 3), ("descent", 3)]
    down = [s for s in seg["segments"] if s["kind"] == "descent"]
    for s in down:
        assert abs(s["height_m"] - 70) < 6 and abs(s["length_m"] - 671) < 25
        assert -12 < s["avg_grade_pct"] < -9 and s["steepest_grade_pct"] <= s["avg_grade_pct"] + 0.5
        assert 70 <= s["coast_share_pct"] <= 95 and s["max_speed_kmh"] >= 24 and s["assist_level"] == 1
        assert s["start_offset_s"] < s["end_offset_s"] and s["start_distance_m"] <= s["steepest_distance_m"] <= s["end_distance_m"]
    assert [s["stops"] for s in down] == [0, 1, 0] and down[1]["stop_time_s"] == 8
    for s in (s for s in seg["segments"] if s["kind"] == "climb"):
        assert abs(s["height_m"] - 70) < 6 and 10 < s["avg_grade_pct"] < 13
        assert s["assist_level"] == 3 and s["coast_share_pct"] < 5
    d, c = seg["descents"], seg["climbs"]
    assert d["count"] == 3 and abs(d["descent_m"] - 210) < 18 and d["steepest_grade_pct"] < -9 and 70 <= d["coast_share_pct"] <= 95
    assert c["count"] == 3 and c["steep_time_s"] > 100 and c["steep_assist_level"] == 3 and c["steep_gear"] == 3
    assert abs(c["steep_cadence_rpm"] - 80) < 3 and abs(c["steep_motor_share_pct"] - 55.6) < 1
    assert not any("path" in s or "title" in s for s in seg["segments"])  # keine GPS-Pfade im Ergebnis


def test_hysteresis_and_small_waves():
    alt = []
    for i in range(400):
        base = 570.0 - 70.0 * i / 399
        alt.append(base + ((i - 150) * 0.3 if 150 <= i <= 170 else (190 - i) * 0.3 if 171 <= i <= 190 else 0.0))
    dist = [i * 2.0 for i in range(400)]
    assert len(turning_points(smooth_by_distance(alt, dist))) == 2
    wave = [500.0 + 4.0 * math.sin(i / 20.0) for i in range(400)]
    assert len(turning_points(smooth_by_distance(wave, dist), 10.0)) <= 1


def test_sensor_step_is_removed():
    alt = [100.0 if i < 10 else 120.0 for i in range(60)]
    times = [float(i) for i in range(60)]
    assert all(abs(a - 100) < 1e-9 for a in remove_steps(alt, times))
    down = [200.0 - 3.0 * i for i in range(60)]
    assert remove_steps(down, times) == down


def test_long_flat_section_is_no_descent():
    flat = Leg([(0.0, 0.0), (2000.0, 0.0)], 540.0, 500.0, 20.0, coast_pct=50)
    assert segments([flat])["segments"] == []


@pytest.mark.parametrize("kw", [{"gps": False}, {"altitude": False}])
def test_without_gps_or_altitude_empty(kw):
    seg = segments(sawtooth(1), **kw)
    assert seg["segments"] == [] and seg["laps"] == []
    assert seg["descents"]["count"] == 0 and seg["descents"]["descent_m"] == 0 and seg["descents"]["avg_speed_kmh"] is None
    assert seg["climbs"]["steep_assist_level"] is None


def test_laps_for_repeated_descent():
    laps = segments(sawtooth(3))["laps"]
    assert [lap["number"] for lap in laps] == [1, 2, 3]
    for lap in laps:
        assert 85 <= lap["descent_time_s"] <= 110 and lap["climb_time_s"] > 150
        assert lap["duration_s"] > lap["descent_time_s"] + lap["climb_time_s"] - 3
        assert lap["start_distance_m"] < lap["end_distance_m"] and lap["battery_used_pct"] is not None
    fastest = [lap["descent_time_s"] for lap in laps if lap["fastest_descent"]]
    assert fastest and fastest[0] == min(lap["descent_time_s"] for lap in laps)
    assert segments([climb_leg(), descent_leg(DESCENT_A), climb_leg(), descent_leg(DESCENT_B)])["laps"] == []


def test_path_match_distinguishes_direction_and_neighbours():
    def ll(path):
        return [(0.5 + y / M_PER_DEG, 0.5 + x / M_PER_DEG) for x, y in path]

    assert path_match_score(ll(DESCENT_A), ll([(x + 5, y - 4) for x, y in DESCENT_A])) is not None
    assert path_match_score(ll(DESCENT_A), ll(DESCENT_B)) is None
    assert path_match_score(ll(DESCENT_A), ll(DESCENT_A[::-1])) is None
    assert path_match_score(ll(DESCENT_A), ll([(600.0, 0.0), (0.0, 0.0)])) is None


def test_failure_does_not_break_analysis(monkeypatch, caplog):
    def boom(*a, **kw):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(analysis, "analyze_segments", boom)
    monkeypatch.setattr(analysis, "ride_advice", boom)
    result = analyze(parse_ride(mtb_ride(1, T0, sawtooth(1))))
    assert "segments" not in result and "advice" not in result and result["summary"]
    assert "fehlgeschlagen" in caplog.text
