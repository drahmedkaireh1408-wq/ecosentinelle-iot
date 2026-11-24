"""Alertes de seuils (règles de js/data.js) et tâche de détection des modules hors ligne."""
from datetime import timedelta

from app.extensions import db
from app.models import Alert, Device
from app.tasks.jobs import check_offline_devices
from app.utils.timeutil import utcnow


def test_threshold_alerts_levels_and_format(api, client, device, device_headers):
    api.register()
    client.post("/api/measures", json={"temp": 36.0}, headers=device_headers)   # > 35 : Attention
    client.post("/api/measures", json={"temp": 41.0}, headers=device_headers)   # > 40 : Critique
    client.post("/api/measures", json={"hum": 15}, headers=device_headers)      # < 20 : Critique
    alerts = api.get("/api/alerts").get_json()
    assert [(a["type"], a["level"]) for a in alerts] == [("hum", "critical"), ("temp", "critical"), ("temp", "warning")]
    a = alerts[-1]
    assert a["source"] == "sensor" and a["key"] == "alert.tempHigh" and a["vars"] == {"m": "temp", "v": 36.0}
    assert a["title"] == "Température élevée : 36.0 °C" and isinstance(a["t"], int)


def test_no_repeat_within_10_minutes(client, device, device_headers):
    for _ in range(3):
        client.post("/api/measures", json={"temp": 36.0}, headers=device_headers)
    assert Alert.query.count() == 1


def test_normal_values_create_no_alert(client, device, device_headers):
    client.post("/api/measures", json={"temp": 28.0, "hum": 60}, headers=device_headers)
    assert Alert.query.count() == 0


def test_offline_detection_once_then_reconnect(app, client, device, device_headers):
    device.last_seen = utcnow() - timedelta(minutes=5)
    db.session.commit()
    assert check_offline_devices() == 1
    assert check_offline_devices() == 0                    # signalé une seule fois
    assert db.session.get(Device, "ESP32-01").offline_since is not None
    client.post("/api/measures", json={"temp": 27.0}, headers=device_headers)
    titles = [a.title for a in Alert.query.order_by(Alert.id)]
    assert titles[0].startswith("Module ESP32-01 hors ligne") and titles[1] == "Module ESP32-01 reconnecté"
    assert db.session.get(Device, "ESP32-01").offline_since is None


def test_never_seen_device_is_not_flagged(app, device):
    assert check_offline_devices() == 0


def test_cli_task_and_device_registration(app):
    runner = app.test_cli_runner()
    r = runner.invoke(args=["devices", "add", "ESP32-09", "--name", "Station", "--sensor", "aqi:MQ-135:Capteur air"])
    assert r.exit_code == 0 and "Clé à programmer" in r.output
    d = db.session.get(Device, "ESP32-09")
    assert d.sensors[0].metric == "aqi" and len(d.key_hash) == 64
    assert runner.invoke(args=["devices", "add", "ESP32-10", "--name", "X", "--sensor", "co2:X"]).exit_code != 0
    r = runner.invoke(args=["tasks", "run", "check-offline"])
    assert r.exit_code == 0 and "0 élément" in r.output
