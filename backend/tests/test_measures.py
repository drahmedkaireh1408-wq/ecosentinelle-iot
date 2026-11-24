"""Réception des mesures ESP32 et lecture par le dashboard (contrat de js/api.js)."""
import time
from datetime import timedelta

from app.extensions import db
from app.models import Device, Measure
from app.utils.timeutil import utcnow


def test_ingest_requires_valid_device_key(client, device):
    assert client.post("/api/measures", json={"temp": 25}).status_code == 401
    r = client.post("/api/measures", json={"temp": 25}, headers={"X-Device-Id": "ESP32-01", "X-Device-Key": "fausse"})
    assert r.status_code == 401
    r = client.post("/api/measures", json={"temp": 25}, headers={"X-Device-Id": "INCONNU", "X-Device-Key": "x"})
    assert r.status_code == 401


def test_ingest_ok_updates_last_seen(client, device, device_headers):
    r = client.post("/api/measures", json={"temp": 28.4, "hum": 65, "signal": 80, "battery": 95}, headers=device_headers)
    assert r.status_code == 201
    d = db.session.get(Device, "ESP32-01")
    assert d.last_seen is not None and d.signal == 80 and d.battery == 95
    assert Measure.query.count() == 1


def test_ingest_validation(client, device, device_headers):
    assert client.post("/api/measures", json={}, headers=device_headers).status_code == 400
    assert client.post("/api/measures", json={"hum": 140}, headers=device_headers).status_code == 400
    assert client.post("/api/measures", json={"temp": "chaud"}, headers=device_headers).status_code == 400
    future = int((time.time() + 3600) * 1000)
    assert client.post("/api/measures", json={"temp": 25, "t": future}, headers=device_headers).status_code == 400
    assert Measure.query.count() == 0


def test_ingest_seven_metrics_without_session_or_csrf(client, device, device_headers):
    """Module authentifié par sa clé seule (sans cookie ni jeton CSRF), avec les 7 grandeurs."""
    body = {"temp": 31.4, "hum": 58, "aqi": 112, "wind": 18.5, "dir": 135, "rain": 0.4, "press": 1009.8}
    r = client.post("/api/measures", json=body, headers=device_headers)
    assert r.status_code == 201
    m = db.session.get(Measure, r.get_json()["id"])
    assert (m.temp, m.hum, m.aqi, m.wind, m.dir, m.rain, m.press) == (31.4, 58, 112, 18.5, 135, 0.4, 1009.8)


def test_unknown_api_url_is_not_reported_as_expired_session(client, device, device_headers):
    """Faute dans l'URL (« /api/mesures ») : erreur de routage, pas un faux « Session expirée » (403 csrf)."""
    r = client.post("/api/mesures", json={"temp": 25}, headers=device_headers)
    assert r.status_code in (404, 405) and not (r.get_json() or {}).get("csrf")
    assert Measure.query.count() == 0
    # les routes existantes restent protégées par le CSRF
    r = client.post("/api/notifications/read-all")
    assert r.status_code == 403 and r.get_json()["csrf"] is True


def test_data_routes_require_login(client):
    for url in ("/api/current", "/api/history", "/api/alerts", "/api/sensors", "/api/forecast"):
        assert client.get(url).status_code == 401, url


def test_current_and_sensors(api, client, device, device_headers):
    api.register()
    empty = api.get("/api/current").get_json()
    assert empty["t"] is None and empty["temp"] is None and empty["sensors"]["temp"]["lastSeen"] is None
    client.post("/api/measures", json={"temp": 28.4, "hum": 65}, headers=device_headers)
    cur = api.get("/api/current").get_json()
    assert cur["temp"] == 28.4 and cur["hum"] == 65 and cur["aqi"] is None
    assert isinstance(cur["t"], int) and isinstance(cur["sensors"]["temp"]["lastSeen"], int)
    sensors = api.get("/api/sensors").get_json()
    assert {s["metric"] for s in sensors} == {"temp", "hum"}
    assert all(s["status"] == "online" and s["model"] == "ESP32 · DHT22" for s in sensors)


def test_sensor_status_offline_and_unavailable(api, device):
    api.register()
    assert {s["status"] for s in api.get("/api/sensors").get_json()} == {"unavailable"}
    device.last_seen = utcnow() - timedelta(minutes=5)
    device.signal = 70
    db.session.commit()
    s = api.get("/api/sensors").get_json()[0]
    assert s["status"] == "offline" and s["signal"] is None   # pas de signal affiché hors communication


def test_history_aggregates_without_inventing(api, device):
    api.register()
    now = utcnow()
    for minutes, temp in ((2, 20.0), (2, 22.0), (40, 30.0), (60 * 30, 99.0)):  # la dernière est hors période
        db.session.add(Measure(device_id="ESP32-01", recorded_at=now - timedelta(minutes=minutes), temp=temp))
    db.session.commit()
    rows = api.get("/api/history?range=1h").get_json()
    temps = sorted(r["temp"] for r in rows)
    assert 99.0 not in temps and 30.0 in temps
    assert all(r["hum"] is None for r in rows)          # aucune valeur inventée
    assert rows == sorted(rows, key=lambda r: r["t"])
    assert api.get("/api/history?range=30j").status_code == 200
    assert api.get("/api/history?range=1an").status_code == 400


def test_forecast_empty_until_a_model_exists(api):
    api.register()
    fc = api.get("/api/forecast?horizon=24h").get_json()
    assert fc == {"horizon": "24h", "generatedAt": None, "model": None, "points": []}
    assert api.get("/api/forecast?horizon=2h").status_code == 400
