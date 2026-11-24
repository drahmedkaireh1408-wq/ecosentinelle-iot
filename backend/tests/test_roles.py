"""Rôles de l'application : droits de l'administrateur et de l'utilisateur normal, notifications, CLI admin."""
from datetime import timedelta

from app.extensions import db
from app.models import Device, HourlySummary, Measure, MeasureArchive, Notification, User
from app.models.role import PERMISSIONS, USER_PERMISSIONS
from app.tasks.jobs import archive_old_measures, compute_hourly_summaries
from app.utils.timeutil import utcnow

ADMIN_ONLY = [
    ("get", "/api/users", None),
    ("post", "/api/stations", {"id": "ESP32-05", "name": "Station B"}),
    ("patch", "/api/stations/ESP32-01", {"name": "X"}),
    ("delete", "/api/stations/ESP32-01", None),
    ("post", "/api/stations/ESP32-01/sensors", {"metric": "aqi", "model": "MQ-135", "name": "Air"}),
    ("delete", "/api/sensors/1", None),
    ("put", "/api/thresholds", {"temp": {"max": 30}}),
    ("delete", "/api/alerts/1", None),
]
USER_ALLOWED = ["/api/current", "/api/history?range=24h", "/api/sensors", "/api/stations", "/api/thresholds",
                "/api/alerts", "/api/notifications", "/api/forecast"]


def _call(api, method, url, body):
    if method == "get":
        return api.get(url)
    if method == "put":
        return api._send("put", url, body)
    return getattr(api, method)(url, body) if method != "delete" else api.delete(url)


def test_permission_sets(api):
    api.register_admin()
    me = api.get("/api/auth/me").get_json()["user"]
    assert me["role"] == "Administrateur" and set(me["permissions"]) == set(PERMISSIONS)
    api.post("/api/auth/logout")
    user = api.register(name="Ali Test", email="ali@test.dj").get_json()["user"]
    assert user["role"] == "Utilisateur" and set(user["permissions"]) == set(USER_PERMISSIONS)


def test_regular_user_access_matrix(api, device):
    api.register()
    for url in USER_ALLOWED:
        assert api.get(url).status_code == 200, url
    for method, url, body in ADMIN_ONLY:
        assert _call(api, method, url, body).status_code == 403, (method, url)
    assert api.patch("/api/auth/profile", {"name": "Nom Modifié"}).status_code == 200   # son propre profil
    assert api.get("/dashboard.html").status_code == 200


def test_admin_manages_stations_sensors_thresholds_alerts(api, client, device, device_headers):
    api.register_admin()
    r = api.post("/api/stations", {"id": "ESP32-05", "name": "Station B", "location": "Balbala"})
    assert r.status_code == 201 and len(r.get_json()["deviceKey"]) > 30
    assert db.session.get(Device, "ESP32-05").key_hash != r.get_json()["deviceKey"]      # seule l'empreinte est stockée
    assert api.patch("/api/stations/ESP32-05", {"location": "Campus"}).get_json()["station"]["location"] == "Campus"
    s = api.post("/api/stations/ESP32-05/sensors", {"metric": "aqi", "model": "MQ-135", "name": "Air"})
    assert s.status_code == 201
    sid = s.get_json()["sensor"]["id"]
    assert api.post("/api/stations/ESP32-05/sensors", {"metric": "aqi", "model": "X", "name": "Y"}).status_code == 409
    assert api.patch(f"/api/sensors/{sid}", {"model": "MQ-135B"}).get_json()["sensor"]["model"] == "MQ-135B"
    assert api.delete(f"/api/sensors/{sid}").status_code == 200
    assert api.delete("/api/stations/ESP32-05").status_code == 200                       # sans mesures : autorisé
    client.post("/api/measures", json={"temp": 28.0}, headers=device_headers)
    r = api.delete("/api/stations/ESP32-01")
    assert r.status_code == 409 and Measure.query.count() == 1                            # mesures conservées
    # seuils
    assert api._send("put", "/api/thresholds", {"temp": {"max": 27}}).get_json()["temp"] == {"max": 27.0}
    assert api._send("put", "/api/thresholds", {"temp": {"max": 500}}).status_code == 400
    client.post("/api/measures", json={"temp": 28.0}, headers=device_headers)
    alerts = api.get("/api/alerts").get_json()
    assert alerts[0]["type"] == "temp" and alerts[0]["level"] == "warning"
    aid = int(alerts[0]["id"][1:])
    assert api.delete(f"/api/alerts/{aid}").status_code == 200
    assert Notification.query.filter_by(alert_id=aid).count() == 0


def test_notifications_per_user(api, app, client, device, device_headers):
    api.register()
    from tests.conftest import Api
    other = Api(app.test_client())
    other.register(name="Ali Test", email="ali@test.dj")
    client.post("/api/measures", json={"temp": 41.0}, headers=device_headers)
    j = api.get("/api/notifications").get_json()
    assert j["unread"] == 1 and j["notifications"][0]["alert"]["level"] == "critical"
    nid = j["notifications"][0]["id"]
    assert other.post(f"/api/notifications/{nid}/read").status_code == 404               # pas la sienne
    assert api.post(f"/api/notifications/{nid}/read").get_json()["unread"] == 0
    assert other.get("/api/notifications").get_json()["unread"] == 1
    assert other.post("/api/notifications/read-all").get_json()["unread"] == 0


def test_cli_admin_create_hidden_password(app):
    runner = app.test_cli_runner()
    r = runner.invoke(args=["admin", "create", "--email", "Chef@Test.dj", "--name", "Chef Test"],
                      input="faible\nfaible\n")
    assert r.exit_code != 0 and "12" in r.output
    pw = "TresSolide2026x"
    r = runner.invoke(args=["admin", "create", "--email", "Chef@Test.dj", "--name", "Chef Test"], input=f"{pw}\n{pw}\n")
    assert r.exit_code == 0, r.output
    assert pw not in r.output
    u = User.query.filter_by(email="chef@test.dj").one()
    assert u.is_admin and u.pass_hash.startswith(("scrypt:", "pbkdf2:")) and pw not in u.pass_hash
    r = runner.invoke(args=["admin", "create", "--email", "chef@test.dj", "--name", "Chef Test"], input=f"{pw}\n{pw}\n")
    assert r.exit_code != 0


def test_hourly_summaries_and_archive(app, device):
    hour = (utcnow() - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    for minute, temp in ((5, 20.0), (35, 30.0)):
        db.session.add(Measure(device_id="ESP32-01", recorded_at=hour + timedelta(minutes=minute), temp=temp))
    db.session.add(Measure(device_id="ESP32-01", recorded_at=utcnow() - timedelta(days=40), temp=10.0))
    db.session.commit()
    assert compute_hourly_summaries() == 1
    s = HourlySummary.query.one()
    assert (s.avg_value, s.min_value, s.max_value, s.sample_count) == (25.0, 20.0, 30.0, 2)
    assert compute_hourly_summaries() == 1 and HourlySummary.query.count() == 1          # pas de doublon
    assert archive_old_measures() == 0                                                  # désactivé par défaut
    app.config["ARCHIVE_AFTER_DAYS"] = 30
    assert archive_old_measures() == 1
    assert Measure.query.count() == 2 and MeasureArchive.query.one().temp == 10.0       # déplacée, pas perdue
