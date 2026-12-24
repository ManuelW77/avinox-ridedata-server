import pytest

from avinox.ride_rec import parse_ride
from avinox.summary import climb, summarize
from ridebuilder import ride

T0 = 1_800_000_000
STATS = [2.5, 5.5, 6.3, 50.6, 75.0, 1800.0, 15.0, 218.0, 46.0, 1250.0, 7.0, 116.0, 29.0, 1113.0, 8.0, 155.0, 13.7, 156.9, 305244.0]


def sample(t, speed=0, cadence=0, rider=0, motor=0, alt=None, dist=0, battery=None, hr=None):
    f = {72: T0 + t, 7: int(speed * 100), 9: int(cadence * 100), 13: int(rider * 100), 14: int(motor * 100), 23: dist}
    if alt is not None:
        f[39] = int(alt * 100)
    if battery is not None:
        f[71] = battery
    if hr is not None:
        f[51] = hr
    return {k: v for k, v in f.items() if v}


def test_app_values_come_from_header():
    data = ride([sample(0), sample(1)], distance=18363, ascent=73.0, descent=13.0, stats=STATS, start=T0, end=T0 + 7712, count=7643)
    s = summarize(parse_ride(data))
    assert s.duration_s == 7643 and s.elapsed_s == 7712
    assert s.distance_km == 18.363
    assert (s.ascent_m, s.descent_m) == (73, 13)
    assert s.avg_speed_kmh == pytest.approx(6.3) and s.max_speed_kmh == pytest.approx(50.6)
    assert s.header_avg_rider_power_w == 29 and s.avg_rider_torque_nm == 8 and s.max_rider_torque_nm == 155
    assert s.header_avg_motor_power_w == 46 and s.avg_total_power_w == 75
    assert s.avg_cadence_rpm is None and s.max_cadence_rpm == pytest.approx(156.9)
    assert s.calories_kcal == pytest.approx(305.244)


def test_sample_values():
    samples = [sample(t, speed=18, cadence=80, rider=150, motor=300, dist=5 * t, battery=90 - t // 5, hr=120 + t) for t in range(10)]
    samples += [sample(10 + t, dist=50) for t in range(5)]  # Stand
    s = summarize(parse_ride(ride(samples)))
    assert s.duration_s == 15 and s.moving_time_s == 10
    assert s.samples_avg_moving_speed_kmh == pytest.approx(18)
    assert s.rider_energy_kj == pytest.approx(1.5)
    assert s.motor_energy_wh == pytest.approx(3000 / 3600)
    assert (s.battery_start_pct, s.battery_end_pct) == (90, 89)
    assert s.max_heart_rate_bpm == 129
    assert s.start_time.timestamp() == T0


def test_pause_gap_is_not_counted():
    samples = [sample(0, speed=20, rider=100), sample(1, speed=20, rider=100), sample(600, speed=20, rider=100)]
    s = summarize(parse_ride(ride(samples)))
    assert s.moving_time_s == 2
    assert s.rider_energy_kj == pytest.approx(0.2)


def test_climb_ignores_noise():
    assert climb([100, 101, 100, 102, 100, 110, 109, 111, 105]) == (11, 6)


def test_climb_counts_full_descent_first():
    assert climb([200, 190, 180, 182, 170, 175]) == (5, 30)
    assert climb([100, 101, 102]) == (0, 0)


def test_empty_ride():
    s = summarize(parse_ride(ride([])))
    assert s.duration_s == 0 and s.samples_ascent_m is None and s.samples_avg_moving_speed_kmh is None


def test_avg_power_counts_only_moving_time():
    samples = [sample(0), sample(1), sample(2, speed=20, motor=100), sample(3, speed=20, rider=200, motor=300), sample(4, speed=20, rider=200, motor=300), sample(5, speed=20)]
    s = summarize(parse_ride(ride(samples, stats=STATS, start=T0, end=T0 + 6)))
    assert s.moving_time_s == 4
    assert s.avg_rider_power_w == 100 and s.avg_pedaling_power_w == 200
    assert s.header_avg_rider_power_w == 29
    assert s.avg_motor_power_w == 175 and s.avg_motor_assist_power_w == 233
    assert s.header_avg_motor_power_w == 46


def _cal_ride(values, **kw):
    samples = [{**sample(t, speed=10), 52: None if v is None else int(v * 1000)} for t, v in enumerate(values)]
    samples = [{k: v for k, v in s.items() if v is not None} for s in samples]
    return parse_ride(ride(samples, **kw))


def test_calories_counter_continues_from_previous_ride():
    s = summarize(_cal_ride([303.8, 350.0, None, 424.3], stats=STATS))
    assert s.calories_kcal == pytest.approx(120.5)


def test_calories_counter_starts_at_zero():
    s = summarize(_cal_ride([0.0, 2.0, 4.7], stats=STATS))
    assert s.calories_kcal == pytest.approx(4.7)


def test_calories_counter_reset_and_fallback():
    assert summarize(_cal_ride([300.0, 10.0, 25.0], stats=STATS)).calories_kcal == pytest.approx(25.0)
    assert summarize(_cal_ride([None, None], stats=STATS)).calories_kcal == pytest.approx(305.244)


def test_cadence_counts_only_pedaling_time():
    samples = [sample(0, speed=18, cadence=60, rider=100), sample(1, speed=18, cadence=80, rider=200)]
    samples += [sample(2, speed=18), sample(3, speed=18), sample(4, cadence=90, rider=50), sample(5)]  # Rollen, Stand
    s = summarize(parse_ride(ride(samples, stats=STATS)))
    assert s.avg_cadence_rpm == 70 and s.cadence_time_s == 2
    assert s.pedaling_time_s == 2 and s.avg_pedaling_power_w == 150 and s.avg_rider_power_w == 75


def test_cadence_without_pedaling_and_without_samples():
    s = summarize(parse_ride(ride([sample(0, speed=18), sample(1, speed=18)], stats=STATS)))
    assert s.avg_cadence_rpm is None and s.cadence_time_s == 0 and s.pedaling_time_s == 0
    empty = summarize(parse_ride(ride([], stats=STATS)))
    assert empty.avg_cadence_rpm == pytest.approx(13.7) and empty.cadence_time_s == 0
    assert summarize(parse_ride(ride([]))).avg_cadence_rpm is None
