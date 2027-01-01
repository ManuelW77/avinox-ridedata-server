"""Fahrhinweise (Fälle aus ``RideAdviceTest.kt`` der App), Übersicht, Fahrtseite und zusammengeführte Fahrt."""

import json

import pytest
from fastapi.testclient import TestClient

from avinox import advice as adv
from avinox.advice import combine_advice, ride_advice
from avinox.ride_rec import Sample
from avinox.server import ai, i18n
from avinox.server import store as store_mod
from avinox.server.app import create_app
from avinox.server.config import load_settings
from mtbbuilder import mtb_ride, sawtooth

T0 = 1_760_000_000


def smp(i, speed=20.0, assist=2, cad=80.0, rider=150.0, motor=100.0, torque=20.0, gear=6, grade=0.0, hr=None) -> Sample:
    return Sample(
        seq=i, timestamp=1000 + i, speed_kmh=speed, assist_level=assist, cadence_rpm=cad, motor_torque_nm=0.0, rider_torque_nm=torque,
        total_torque_nm=0.0, rider_power_w=rider, motor_power_w=motor, total_power_w=rider + motor, gear=gear, distance_m=0,
        latitude=None, longitude=None, imu=(None, None, None), altitude_m=None, gradient_pct=grade, temperature_c=None,
        pressure_kpa=None, heart_rate_bpm=hr, calories_kcal=None, battery_pct=None, odometer_m=None, event=0,
    )


def run(n, f) -> dict:
    return ride_advice([f(i) for i in range(n)])


def codes(a) -> list[str]:
    return [h["code"] for h in a["hints"]]


def test_gear_categories_and_limits():
    kinds = [dict(cad=55, motor=400, gear=9), dict(cad=80), dict(cad=110, rider=149, motor=400, gear=3), dict(cad=65), dict(cad=97),
             dict(cad=70), dict(cad=95), dict(cad=55, motor=400, gear=2)]
    a = run(480, lambda i: smp(i, **kinds[i // 60]))
    g = a["gear"]
    assert (g["heavy_s"], g["fit_s"], g["light_s"], a["pedaling_s"]) == (60, 180, 60, 480)
    assert g["heavy_gears"] == [9] and g["light_gears"] == [3]
    assert g["heavy_motor_wh"] == 6.67 and g["heavy_pct"] == 12.5


def test_high_load_by_torque():
    a = run(400, lambda i: smp(i, cad=50, motor=100, torque=40, gear=3 if i < 100 else 9))
    assert a["gear"]["heavy_s"] == 300 and adv.GEAR_TOO_HEAVY in codes(a)
    assert a["hints"][0]["severity"] == "warn"
    assert run(400, lambda i: smp(i, cad=50, motor=299, torque=39.9, gear=3 if i < 100 else 9))["gear"]["heavy_s"] == 0


def test_no_gear_rating_without_pedaling_and_short_ride():
    a = run(400, lambda i: smp(i, cad=50, rider=0, motor=400, gear=9))
    assert a["pedaling_s"] == 0 and a["gear"]["heavy_s"] == 0 and a["hints"] == []
    assert run(400, lambda i: smp(i, speed=0.5, cad=50, motor=400, gear=9))["moving_s"] == 0
    assert run(200, lambda i: smp(i, cad=50, motor=400, gear=3 if i < 20 else 9))["hints"] == []


def test_shifting_under_load():
    a = run(400, lambda i: smp(i, gear=5 + (i // 20) % 2, rider=450 if i < 190 else 100, motor=450 if i < 190 else 100))
    assert a["shifts"]["total"] == 19 and a["shifts"]["under_load"] == 9 and adv.SHIFT_UNDER_LOAD in codes(a)
    for power, expected in ((799, 0), (800, 1)):
        assert run(40, lambda i: smp(i, gear=5 if i < 20 else 6, rider=power / 2, motor=power / 2))["shifts"]["under_load"] == expected


def test_assist_and_terrain():
    def f(i):
        if i < 400:
            return smp(i, assist=3, grade=1.9, motor=360)
        if i < 500:
            return smp(i, assist=3, grade=2.0, motor=360)
        if i < 700:
            return smp(i, assist=1, grade=8, cad=59 if i < 600 else 60)
        if i < 800:
            return smp(i, assist=0, grade=7.9, cad=50)
        return smp(i, assist=2, grade=0)

    a = run(1000, f)
    t = a["terrain"]
    assert (t["flat_s"], t["high_assist_flat_s"], t["steep_low_assist_s"], t["high_assist_flat_motor_wh"]) == (600, 400, 100, 40.0)
    assert adv.ASSIST_TOO_HIGH_FLAT in codes(a) and adv.ASSIST_TOO_LOW_STEEP in codes(a)


def test_over_25():
    a = run(600, lambda i: smp(i, speed=24.9 if i < 100 else 25.0 if i < 400 else 30.0, assist=3 if i < 400 else 2))
    o = a["over_25"]
    assert (o["s"], o["high_assist_s"], o["high_assist_pct"], o["pct"]) == (500, 300, 60.0, 83.3)
    assert adv.OVER_25_HIGH_ASSIST in codes(a)
    assert run(300, lambda i: smp(i, speed=30, assist=5 if i < 150 else 4))["over_25"]["high_assist_s"] == 150


def test_climb_fade():
    def ride(last_w, grade=5.0, secs=300):
        def f(i):
            if i >= secs:
                return smp(i)
            return smp(i, grade=grade, speed=10, rider=200 if i < secs // 3 else last_w if i >= secs * 2 // 3 else 180)

        return run(secs + 60, f)

    drop = ride(140)["climbs"]
    assert (drop["count"], drop["fade_count"]) == (1, 1) and abs(drop["worst_drop_pct"] - 30) <= 1
    assert adv.CLIMB_FADE in codes(ride(140))
    assert ride(150)["climbs"]["fade_count"] == 0
    assert ride(140, grade=3.9)["climbs"]["count"] == 0
    assert ride(140, secs=100)["climbs"]["count"] == 0


def test_heart_rate():
    h = run(1000, lambda i: smp(i, hr=175 if i < 200 else 100, assist=1 if i < 100 else 2))["heart_rate"]
    assert (h["max_bpm"], h["high_s"], h["high_low_assist_s"]) == (175, 200, 100)
    assert run(1000, smp)["heart_rate"] is None
    assert run(300, lambda i: smp(i, hr=170))["heart_rate"] is None
    b = run(1000, lambda i: smp(i, hr=200 if i == 0 else 170, assist=1))
    assert b["heart_rate"]["high_s"] == 1000 and adv.HR_HIGH_LOW_ASSIST in codes(b)


def test_heavy_start():
    a = run(500, lambda i: smp(i, speed=0 if i % 100 < 10 else 20, gear=10 if i < 400 else 12))
    assert a["start"]["heavy_gears"] == [10] and adv.HEAVY_START in codes(a)


def heavy_block(cad):
    return ride_advice([smp(i, cad=cad, motor=400, gear=3 if i < 30 else 9) for i in range(600)])


def test_combined_totals_and_trend():
    c = combine_advice([heavy_block(50 if k < 2 else 80) for k in range(4)])
    assert c["block"]["pedaling_s"] == 2400 and c["block"]["gear"]["heavy_s"] == 2 * 570
    assert c["block"]["gear"]["heavy_pct"] == 47.5 and c["trend"] is None
    assert adv.GEAR_TOO_HEAVY in codes(c)
    better = combine_advice([heavy_block(50)] * 5 + [heavy_block(80)] * 10)
    assert better["trend"] == {"recent_rides": 10, "previous_rides": 5, "recent_pct": 0.0, "previous_pct": 95.0, "delta_pct": -95.0}
    assert adv.TREND_HEAVY_BETTER in codes(better)
    assert adv.TREND_HEAVY_WORSE in codes(combine_advice([heavy_block(80)] * 5 + [heavy_block(50)] * 10))


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_every_hint_has_a_text(lang):
    samples = {
        "gear_too_heavy": dict(heavy_pct=31.0, gears=[9], heavy_wh_per_min=5.5, fit_wh_per_min=4.0),
        "gear_too_light": dict(light_pct=20.0, gears=[3]), "heavy_start": dict(gears=[10], rides=4),
        "shift_under_load": dict(pct=30.0, count=9, total=30), "assist_too_high_flat": dict(seconds=600, pct=40.0, wh=20.4),
        "assist_too_low_steep": dict(seconds=90), "over_25_high_assist": dict(over_pct=12.0, pct=50.0),
        "climb_fade": dict(count=1, climbs=3, worst_drop_pct=30.0, first_w=200, last_w=140),
        "hr_high_low_assist": dict(seconds=400, max_bpm=170), "trend_heavy_better": dict(recent_pct=5.0, previous_pct=20.0),
        "trend_heavy_worse": dict(recent_pct=20.0, previous_pct=5.0),
    }
    for code, values in samples.items():
        text = i18n.advice_text({"code": code, "values": values}, lang)
        assert text and "{" not in text and "adv." not in text, code
    assert i18n.advice_text({"code": "unbekannt", "values": {}}, lang) is None
    text = i18n.advice_text({"code": "gear_too_heavy", "values": samples["gear_too_heavy"]}, "de")
    assert "31 %" in text and "5,5 statt 4 Wh" in text


# ------------------------------------------------------------------ Server


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for key in ("AVINOX_UPLOAD_TOKEN", "AVINOX_WEB_USER", "AVINOX_WEB_PASSWORD", "AVINOX_DATA_DIR", "AVINOX_PUBLIC_URL"):
        monkeypatch.delenv(key, raising=False)
    return load_settings(tmp_path / "data")


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def add(client, settings, n, legs, start=T0, **kw) -> int:
    data = mtb_ride(n, start, legs, **kw)
    r = client.put("/api/v1/upload", params={"path": f"ride_rec/4242/ride_rec_{n}.proto", "size": len(data), "offset": 0},
                   content=data, headers={"Authorization": f"Bearer {settings.upload_token}"})
    assert r.status_code == 200, r.text
    store = client.app.state.store
    return store.db.one("SELECT id FROM rides WHERE ride_id = ?", (n,))["id"]


def test_ride_page_dashboard_and_prompts(client, settings):
    store = client.app.state.store
    pk = add(client, settings, 1, sawtooth(3, assist=21))
    store.set_mode_names({21: "<Tour>"})
    html = client.get(f"/rides/{pk}").text
    for text in ("Fahrhinweise", "Anstiege und Abfahrten", "Abfahrt 3", "Anstieg 1", "Runde 2", 'data-from="', "adv-card"):
        assert text in html, text
    assert "&lt;Tour&gt;" in html and "<Tour>" not in html
    assert "Descent 3" in client.get(f"/rides/{pk}?lang=en").text

    dash = client.get("/?lang=de").text
    assert 'id="sec-advice"' in dash and "über alle Fahrten" in dash
    # unabhängig vom gewählten Zeitraum (auch in einem ohne Fahrten)
    old = store.dashboard("week", 0)
    assert old["advice"]["rides"] == 1 and old["advice"]["rides_missing"] == 0
    assert 'id="sec-advice"' in client.get("/?period=week&offset=0").text

    # weder Abschnitte noch Hinweise wandern in die KI-Fakten (und damit in Prompts oder Cache-Schlüssel)
    for facts in (ai.ride_facts(store, pk), ai.facts_for(store, "period", "all", "de")):
        text = json.dumps(facts)
        assert facts and not any(k in text for k in ("heavy_pct", "steepest_grade", "hints", "rides_missing"))


def test_old_analysis_and_no_gps_render(client, settings):
    store = client.app.state.store
    pk = add(client, settings, 1, sawtooth(1), gps=False)
    html = client.get(f"/rides/{pk}").text
    assert "adv-card" in html and 'id="sec-segments"' not in html

    row = store.db.one("SELECT analysis_json FROM rides WHERE id = ?", (pk,))
    old = json.loads(row["analysis_json"])
    del old["segments"], old["advice"]
    store.db.execute("UPDATE rides SET analysis_json = ?, parser_version = 9 WHERE id = ?", (json.dumps(old), pk))
    html = client.get(f"/rides/{pk}").text
    assert client.get(f"/rides/{pk}").status_code == 200 and "adv-card" not in html and 'id="sec-segments"' not in html
    assert client.get("/").status_code == 200 and 'id="sec-advice"' not in client.get("/").text
    assert store.dashboard("all", 0)["advice"]["rides_missing"] == 1

    # Neue Parser-Version rechnet alles neu
    assert store_mod.PARSER_VERSION == 10
    assert store.reprocess() == 1
    assert store.dashboard("all", 0)["advice"]["rides"] == 1


def test_merged_ride_and_later_heart_rate(client, settings):
    store = client.app.state.store
    a = add(client, settings, 1, sawtooth(1))
    b = add(client, settings, 2, sawtooth(1), start=T0 + 1000)
    merged = store.merge_rides([a, b])
    seg = store.get_ride(merged)["analysis"]["segments"]
    assert seg["descents"]["count"] == 2 and seg["climbs"]["count"] == 2 and len(seg["laps"]) == 2
    assert seg["segments"][-1]["start_distance_m"] > seg["segments"][1]["end_distance_m"]
    assert store.dashboard("all", 0)["advice"]["rides"] == 1
    assert client.get(f"/rides/{merged}").status_code == 200

    # Nachträglich gelieferter Puls fließt in die Hinweise ein
    assert store.get_ride(merged)["analysis"]["advice"]["heart_rate"] is None
    for n, start in ((1, T0), (2, T0 + 1000)):
        add_hr = store.app_heart_rate(f"ride_rec/4242/ride_rec_{n}.proto", [[start + t, 150, "w"] for t in range(0, 360, 5)], "apple_health")
        assert add_hr["points"] > 0
    merged = store.db.one("SELECT id FROM rides")["id"]
    assert store.get_ride(merged)["analysis"]["advice"]["heart_rate"]["max_bpm"] == 150
