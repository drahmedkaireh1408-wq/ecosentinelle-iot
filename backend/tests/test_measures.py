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


def _post_minute(client, headers, minutes_ago, rain, mid=None, **extra):
    t = int((time.time() - minutes_ago * 60) * 1000)
    body = {"t": t, "rain": rain, "temp": 30.0, "hum": 60, "aqi": 80, "wind": 12.5, "dir": 90, "press": 1010.0, **extra}
    if mid:
        body["mid"] = mid
    return client.post("/api/measures", json=body, headers=headers)


def test_current_rain_dry_period_is_zero_not_invented(api, client, device, device_headers):
    api.register()
    assert api.get("/api/current").get_json()["rain"] is None        # aucune mesure : rien d'inventé
    for m in range(5):
        _post_minute(client, device_headers, m, 0.0)
    cur = api.get("/api/current").get_json()
    assert cur["rain"] == 0.0 and cur["rainRate"] == 0.0 and cur["rainInterval"] == 0.0


def test_current_rain_is_last_hour_cumulative(api, client, device, device_headers):
    """Cumul exact sur 60 min : mesures plus anciennes exclues ; intensité = 10 dernières min × 6."""
    api.register()
    _post_minute(client, device_headers, 90, 5.0)                     # hors de la dernière heure
    for m, mm in ((50, 0.2), (30, 0.4), (8, 0.3), (4, 0.5), (1, 0.1)):
        assert _post_minute(client, device_headers, m, mm).status_code == 201
    cur = api.get("/api/current").get_json()
    assert cur["rain"] == 1.5                                         # 0.2 + 0.4 + 0.3 + 0.5 + 0.1
    assert cur["rainRate"] == 5.4                                     # (0.3 + 0.5 + 0.1) × 6
    assert cur["rainInterval"] == 0.1                                 # dernière mesure
    assert Measure.query.count() == 6                                 # la mesure ancienne reste en base


def test_rain_resend_after_reconnection_is_not_double_counted(api, client, device, device_headers):
    api.register()
    for _ in range(3):                                                # même mesure renvoyée (file d'attente)
        r = _post_minute(client, device_headers, 2, 0.8, mid="mesure-pluie-0001")
    assert r.status_code == 200 and r.get_json()["duplicate"] is True
    assert Measure.query.count() == 1
    assert api.get("/api/current").get_json()["rain"] == 0.8


def test_history_has_all_seven_metrics_and_sums_rain(api, client, device, device_headers):
    api.register()
    for m, mm in ((14, 0.2), (13, 0.3), (12, 0.5)):                   # 24h : intervalles de 15 min
        _post_minute(client, device_headers, m, mm)
    rows = api.get("/api/history?range=1h").get_json()
    assert all({"t", "temp", "hum", "aqi", "press", "wind", "dir", "rain"} <= set(r) for r in rows)
    assert round(sum(r["rain"] for r in rows), 2) == 1.0              # 1 point par minute : valeurs brutes
    rows24 = api.get("/api/history?range=24h").get_json()
    assert round(sum(r["rain"] for r in rows24), 2) == 1.0            # agrégé : somme, pas moyenne
    assert all(r["wind"] == 12.5 and r["dir"] == 90 and r["press"] == 1010.0 for r in rows24)


def test_history_7j_rain_from_hourly_summaries_without_double_count(api, device):
    """7 j : heures terminées lues dans hourly_summaries (moyenne × nombre = cumul), heure en cours en brut."""
    from app.tasks.jobs import compute_hourly_summaries
    api.register()
    now = utcnow()
    for minutes in (125, 124, 123):                                   # heure terminée
        db.session.add(Measure(device_id="ESP32-01", recorded_at=now - timedelta(minutes=minutes), rain=0.4))
    db.session.commit()
    compute_hourly_summaries(hours_back=6)
    db.session.add(Measure(device_id="ESP32-01", recorded_at=now - timedelta(seconds=30), rain=0.1))
    db.session.commit()
    rows = api.get("/api/history?range=7j").get_json()
    assert round(sum(r["rain"] or 0 for r in rows), 2) == 1.3         # 3 × 0.4 + 0.1


def test_forecast_empty_until_a_model_exists(api):
    api.register()
    fc = api.get("/api/forecast?horizon=24h").get_json()
    assert fc == {"horizon": "24h", "generatedAt": None, "model": None, "points": []}
    assert api.get("/api/forecast?horizon=2h").status_code == 400
