"""PUT /api/v1/heart-rate: Pulsdaten der Handy-App (nur synthetische Daten)."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from avinox.server.app import create_app
from avinox.server.config import load_settings
from ridebuilder import ride
from test_track import T0, gps_sample

PATH = "ride_rec/4242/ride_rec_1000.proto"
URL = "/api/v1/heart-rate"


def hr_free(n=100) -> bytes:
    return ride([{k: v for k, v in gps_sample(t, 5 * t).items() if k != 51} for t in range(n)], start=T0, end=T0 + n, distance=5 * n)


def belt_ride(n=30) -> bytes:
    return ride([gps_sample(t, 5 * t) for t in range(n)], start=T0, end=T0 + n, distance=5 * n)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for key in ("AVINOX_UPLOAD_TOKEN", "AVINOX_WEB_USER", "AVINOX_WEB_PASSWORD", "AVINOX_DATA_DIR"):
        monkeypatch.delenv(key, raising=False)
    return load_settings(tmp_path / "data")


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def auth(settings):
    return {"Authorization": f"Bearer {settings.upload_token}", "X-Avinox-Device": "phone-test"}


def upload_ride(client, auth, data, path=PATH):
    r = client.put("/api/v1/upload", params={"path": path, "size": len(data), "offset": 0}, content=data, headers=auth)
    assert r.status_code == 200, r.text


def send(client, auth, body, path=PATH):
    return client.put(URL, params={"path": path}, json=body, headers=auth)


def pts(kind="w", n=10):
    return [[T0 + t * 10, 100 + t, kind] for t in range(n)]


def ride_analysis(client):
    rid = client.get("/api/v1/rides").json()
    rid = rid[0]["id"] if isinstance(rid, list) else rid["rides"][0]["id"]
    return client.get(f"/api/v1/rides/{rid}").json()["analysis"]


def test_requires_token(client):
    assert client.put(URL, params={"path": PATH}, json={"points": [], "origin": "apple_health"}).status_code == 401
    assert client.put(URL, params={"path": PATH}, json={}, headers={"Authorization": "Bearer falsch"}).status_code == 401


def test_unknown_path_404(client, auth):
    r = send(client, auth, {"points": pts(), "origin": "apple_health"}, path="ride_rec/1/ride_rec_9.proto")
    assert r.status_code == 404 and "detail" in r.json()


@pytest.mark.parametrize("body", [
    {"points": pts(), "origin": "garmin"},
    {"points": "x", "origin": "apple_health"},
    {"points": [[T0, 10, "w"]], "origin": "apple_health"},
    {"points": [[T0, 251, "w"]], "origin": "apple_health"},
    {"points": [[T0, 100, "x"]], "origin": "apple_health"},
    {"points": [[T0, 100]], "origin": "apple_health"},
    {"points": [[T0, 100, "w"]] * 50_001, "origin": "apple_health"},
    [1, 2],
])
def test_bad_body_400(client, auth, body):
    upload_ride(client, auth, hr_free())
    assert send(client, auth, body).status_code == 400


def test_invalid_json_400(client, auth):
    upload_ride(client, auth, hr_free())
    r = client.put(URL, params={"path": PATH}, content=b"{kaputt", headers=auth)
    assert r.status_code == 400


def test_points_stored_and_shown(client, auth):
    upload_ride(client, auth, hr_free())
    assert ride_analysis(client)["hr_source"] is None
    r = send(client, auth, {"points": pts("w") + [[T0 + 5000, 90, "w"]], "origin": "apple_health"})  # letzter Punkt weit außerhalb
    assert r.status_code == 200
    assert r.json() == {"ok": True, "source": "app_workout", "points": 10, "belt": False}
    a = ride_analysis(client)
    assert a["hr_source"] == "app_workout" and a["hr_origin"] == "apple_health"
    assert a["summary"]["max_heart_rate_bpm"] == 109
    assert send(client, auth, {"points": pts("m"), "origin": "health_connect"}).json()["source"] == "app_measurements"
    mixed = pts("w", 3) + [[T0 + 60, 120, "m"], [T0 + 70, 121, "m"]]
    assert send(client, auth, {"points": mixed, "origin": "health_connect"}).json()["source"] == "app_mixed"
    assert ride_analysis(client)["hr_origin"] == "health_connect"


def test_page_shows_source(client, auth, settings):
    upload_ride(client, auth, hr_free())
    send(client, auth, {"points": pts(), "origin": "apple_health"})
    rid = client.get("/api/v1/rides").json()
    rid = rid[0]["id"] if isinstance(rid, list) else rid["rides"][0]["id"]
    page = client.get(f"/rides/{rid}")
    assert "Puls: Handy (Apple Health)" in page.text


def test_belt_ride(client, auth):
    upload_ride(client, auth, belt_ride())
    r = send(client, auth, {"points": [[T0 + t, 60, "w"] for t in range(10)], "origin": "apple_health"})
    assert r.status_code == 200 and r.json()["belt"] is True and r.json()["source"] == "app_workout"
    assert ride_analysis(client)["hr_source"] == "belt"


def test_empty_points(client, auth):
    upload_ride(client, auth, hr_free())
    r = send(client, auth, {"points": [], "origin": "apple_health"})
    assert r.status_code == 200 and r.json() == {"ok": True, "source": None, "points": 0, "belt": False}
    assert ride_analysis(client)["hr_source"] is None
    # leere Meldung überschreibt keinen vorhandenen Puls
    send(client, auth, {"points": pts(), "origin": "apple_health"})
    send(client, auth, {"points": [], "origin": "apple_health"})
    assert ride_analysis(client)["hr_source"] == "app_workout"


def test_healthlog_skips_app_sources(settings):
    from avinox.server.store import Store

    store = Store(settings)
    try:
        store.add_file(PATH, hr_free())
        store.app_heart_rate(PATH, [tuple(p) for p in pts()], "apple_health")
        calls = []
        now = datetime.fromtimestamp(T0 + 3600, UTC)
        assert store.healthlog_pending(fetch=lambda s, e: calls.append(1), now=now) == 0 and calls == []
        assert store.hr_counts() == {"open": 0, "ok": 1}
        # app_*-Zeile mit Status none wird von retry_all nicht gelöscht
        store._save_hr(PATH + "x", "none", "app_workout")
        assert store.healthlog_retry_all() == 0
        # manueller Abruf darf überschreiben
        from avinox.server import healthlog as hl

        pk = store.list_rides()[0]["id"]
        res = store.healthlog_fetch_ride(pk, fetch=lambda s, e: hl.HrResult([(T0 + 5, 111, "w")], "healthlog_workout", "w1"))
        assert res == {"status": "ok", "source": "healthlog_workout"}
        a = store.get_ride(pk)["analysis"]
        assert a["hr_source"] == "healthlog_workout" and a["hr_origin"] is None
    finally:
        store.close()


def test_merge_group(client, auth, settings):
    p2 = "ride_rec/4242/ride_rec_1001.proto"
    a = ride([{k: v for k, v in gps_sample(t, 5 * t).items() if k != 51} for t in range(30)], start=T0, end=T0 + 30, distance=150)
    b = ride([{k: v for k, v in gps_sample(t, 5 * t).items() if k != 51} for t in range(30)], start=T0 + 60, end=T0 + 90, distance=150, ride_id=2)
    upload_ride(client, auth, a)
    upload_ride(client, auth, b, p2)
    ids = [r["id"] for r in (lambda x: x if isinstance(x, list) else x["rides"])(client.get("/api/v1/rides").json())]
    assert len(ids) == 2
    assert client.post("/api/v1/rides/merge", json={"ids": ids}).status_code == 200
    r = send(client, auth, {"points": [[T0 + t, 110, "w"] for t in range(30)], "origin": "health_connect"})
    assert r.status_code == 200 and r.json()["source"] == "app_workout"
    a = ride_analysis(client)
    assert a["hr_source"] == "app_mixed" and a["hr_origin"] == "health_connect"  # zweiter Teil ohne Puls, wie bei HealthLog "mixed"
