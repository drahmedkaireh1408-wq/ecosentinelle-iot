"""Finalisation : incidents d'alerte (états, e-mails), mesures sans doublon, historique par résumés horaires,
archivage vérifié / restauration, tâches sous verrou, masquage des secrets dans les journaux."""
import logging
import smtplib
from datetime import timedelta

import pytest
from flask import current_app

from app.extensions import db
from app.models import Alert, HourlySummary, Measure, MeasureArchive, TaskRun
from app.services import measures as measure_service
from app.tasks import jobs
from app.utils.logs import RedactFilter, redact, register_secrets
from app.utils.timeutil import utcnow
from tests.conftest import Api

ADMIN = "amina@test.dj"


def post(client, headers, **body):
    return client.post("/api/measures", json=body, headers=headers)


def alert_mails():
    return [m for m in current_app.extensions["mail_outbox"] if m["Subject"].startswith("[ÉcoSentinelle IoT]")]


# ---------------------------------------------------------------- incidents d'alerte
def test_incident_lifecycle_escalation_and_auto_resolution(client, device, device_headers):
    post(client, device_headers, temp=36.0)                       # Attention
    post(client, device_headers, temp=37.0)                       # même incident : rien de nouveau
    post(client, device_headers, temp=42.0)                       # aggravation : nouvelle alerte critique
    rows = Alert.query.order_by(Alert.id).all()
    assert [(a.level, a.status) for a in rows] == [("warning", "resolved"), ("critical", "active")]
    post(client, device_headers, hum=60)                          # température absente : l'incident reste ouvert
    assert db.session.get(Alert, rows[1].id).status == "active"
    post(client, device_headers, temp=28.0)                       # retour à la normale
    a = db.session.get(Alert, rows[1].id)
    assert a.status == "resolved" and a.resolved_at is not None


def test_flapping_value_reopens_instead_of_new_alert(client, device, device_headers):
    for v in (36.0, 30.0, 36.5, 30.0, 36.2):                      # oscillation autour du seuil 35 °C
        post(client, device_headers, temp=v)
    assert Alert.query.count() == 1 and Alert.query.one().status == "active"


def test_new_metrics_wind_rain_pressure_alerts(api, client, device, device_headers):
    api.register()
    post(client, device_headers, wind=80.0, rain=12.0, press=975.0)
    got = {(a["type"], a["level"], a["key"]) for a in api.get("/api/alerts").get_json()}
    assert got == {("wind", "critical", "alert.windHigh"), ("rain", "critical", "alert.rainHigh"),
                   ("press", "critical", "alert.pressLow")}
    post(client, device_headers, press=1035.0)                    # pression haute : autre incident
    assert Alert.query.filter_by(message_key="alert.pressHigh").one().level == "warning"
    assert Alert.query.filter_by(message_key="alert.pressLow").one().status == "resolved"


def test_thresholds_extended_and_validated(api):
    api.register_admin()
    th = api.get("/api/thresholds").get_json()
    assert th == {"temp": {"max": 35.0}, "hum": {"min": 30.0}, "aqi": {"max": 100.0}, "wind": {"max": 50.0},
                  "rain": {"max": 5.0}, "press": {"min": 990.0, "max": 1030.0}}
    r = api._send("put", "/api/thresholds", {"press": {"min": 980}, "wind": {"max": 60}})
    assert r.status_code == 200 and r.get_json()["press"] == {"min": 980.0, "max": 1030.0}
    assert api._send("put", "/api/thresholds", {"press": {"min": 1040}}).status_code == 400   # min >= max
    assert api._send("put", "/api/thresholds", {"wind": {"max": 999}}).status_code == 400     # hors plage


def test_ack_and_resolve_require_alerts_manage(app, api, client, device, device_headers):
    post(client, device_headers, temp=36.0)
    aid = Alert.query.one().id
    user = Api(app.test_client())
    user.register(email="ali@test.dj")
    assert user.post(f"/api/alerts/{aid}/ack").status_code == 403          # utilisateur normal : refusé
    assert client.post(f"/api/alerts/{aid}/ack").status_code == 403        # anonyme : CSRF / refus
    api.register_admin()
    r = api.post(f"/api/alerts/{aid}/ack")
    assert r.status_code == 200 and r.get_json()["alert"]["status"] == "acknowledged"
    assert api.post(f"/api/alerts/{aid}/ack").status_code == 409
    post(client, device_headers, temp=36.5)                                 # incident pris en charge : rien
    assert Alert.query.count() == 1
    r = api.post(f"/api/alerts/{aid}/resolve")
    assert r.status_code == 200 and r.get_json()["alert"]["status"] == "resolved"
    assert [a["status"] for a in api.get("/api/alerts?status=open").get_json()] == []


# ---------------------------------------------------------------- e-mails d'alerte
def test_critical_alert_emailed_once_to_admins_in_bcc(app, api, client, device, device_headers):
    api.register_admin()
    Api(app.test_client()).register(email="ali@test.dj")                   # utilisateur normal : pas d'e-mail
    post(client, device_headers, temp=36.0)                                # Attention : pas d'e-mail par défaut
    post(client, device_headers, temp=45.0)                                # Critique : e-mail
    assert [a.email_state for a in Alert.query.order_by(Alert.id)] == ["skipped", "pending"]
    assert jobs.run_job("alert-emails") == 1
    assert jobs.run_job("alert-emails") == 0                               # jamais envoyé deux fois
    (m,) = alert_mails()
    assert m["Bcc"] == ADMIN and "ali@test.dj" not in str(m) and "Critique" in m["Subject"]
    body = m.get_body(("plain",)).get_content()
    assert "45 °C" in body and "Africa/Djibouti" in body and "/dashboard.html#alerts" in body
    assert TaskRun.query.filter_by(name="alert-emails", status="ok").count() == 2


def test_alert_email_retried_then_failed(app, api, client, device, device_headers):
    api.register_admin()
    def down(cfg, msg):
        raise smtplib.SMTPServerDisconnected("coupure")
    app.extensions["mail_sender"] = down
    post(client, device_headers, temp=45.0)
    for _ in range(jobs.EMAIL_MAX_ATTEMPTS):
        jobs.run_job("alert-emails")
    a = Alert.query.one()
    assert (a.email_state, a.email_attempts) == ("failed", jobs.EMAIL_MAX_ATTEMPTS)


def test_alert_email_level_setting(api, client, device, device_headers):
    api.register_admin()
    assert api._send("put", "/api/settings", {"alert_email_level": "warning"}).status_code == 200
    post(client, device_headers, temp=36.0)
    assert Alert.query.one().email_state == "pending"
    assert api._send("put", "/api/settings", {"alert_email_level": "jamais"}).status_code == 400


# ---------------------------------------------------------------- mesures sans doublon
def test_measure_id_prevents_duplicates(client, device, device_headers):
    r1 = post(client, device_headers, mid="9f1c2e4a-0000-4000-8000-000000000001", temp=25.0)
    r2 = post(client, device_headers, mid="9f1c2e4a-0000-4000-8000-000000000001", temp=25.0)
    assert r1.status_code == 201 and r2.status_code == 200
    assert r2.get_json() == {"ok": True, "id": r1.get_json()["id"], "duplicate": True}
    assert Measure.query.count() == 1
    assert post(client, device_headers, mid="x", temp=25.0).status_code == 400
    assert post(client, device_headers, temp=26.0).status_code == 201       # sans « mid » : toujours accepté


# ---------------------------------------------------------------- historique
def test_history_7d_uses_summaries_without_double_counting(app, device):
    old_hour = (utcnow() - timedelta(hours=5)).replace(minute=0, second=0, microsecond=0)
    for minute, (temp, d) in ((10, (20.0, 350)), (40, (30.0, 10))):
        db.session.add(Measure(device_id="ESP32-01", recorded_at=old_hour + timedelta(minutes=minute), temp=temp, dir=d))
    db.session.add(Measure(device_id="ESP32-01", recorded_at=utcnow() - timedelta(minutes=1), temp=40.0))
    db.session.commit()
    jobs.compute_hourly_summaries()
    assert HourlySummary.query.filter_by(metric="dir").one().avg_value == 0.0   # moyenne circulaire, pas 180°
    pts = measure_service.history("7j")
    assert [p["temp"] for p in pts] == [25.0, 40.0] and pts[0]["dir"] == 0
    # après archivage des mesures brutes, les résumés gardent l'historique
    db.session.query(Measure).filter(Measure.recorded_at < utcnow() - timedelta(hours=2)).delete()
    db.session.commit()
    assert [p["temp"] for p in measure_service.history("7j")] == [25.0, 40.0]


# ---------------------------------------------------------------- archivage / restauration
def _old(device_id="ESP32-01", days=40, **v):
    m = Measure(device_id=device_id, recorded_at=utcnow() - timedelta(days=days), **v)
    db.session.add(m)
    db.session.commit()
    return m


def test_archive_verifies_before_delete_and_is_idempotent(app, device):
    app.config["ARCHIVE_AFTER_DAYS"] = 30
    keep = _old(days=1, temp=20.0).id
    a_id = _old(temp=10.0, client_id="mid-0000000a").id
    _old(temp=11.0)
    assert jobs.run_job("archive") == 2
    assert [m.id for m in Measure.query.all()] == [keep] and MeasureArchive.query.count() == 2
    assert db.session.get(MeasureArchive, a_id).client_id == "mid-0000000a"
    assert HourlySummary.query.filter_by(metric="temp").count() >= 1          # statistiques conservées
    assert jobs.run_job("archive") == 0                                        # nouvel essai : aucun doublon


def test_archive_mismatch_deletes_nothing(app, device):
    app.config["ARCHIVE_AFTER_DAYS"] = 30
    m = _old(temp=10.0)
    db.session.add(MeasureArchive(id=m.id, device_id="ESP32-01", recorded_at=m.recorded_at,
                                  received_at=m.received_at, temp=99.0))        # archive divergente
    db.session.commit()
    with pytest.raises(jobs.ArchiveVerificationError):
        jobs.run_job("archive")
    assert db.session.get(Measure, m.id).temp == 10.0                          # mesure intacte
    assert TaskRun.query.filter_by(name="archive").one().status == "error"


def test_restore_archives_roundtrip(app, device):
    app.config["ARCHIVE_AFTER_DAYS"] = 30
    m = _old(temp=12.5, hum=40.0)
    jobs.run_job("archive")
    start, end = utcnow() - timedelta(days=41), utcnow() - timedelta(days=39)
    assert jobs.restore_archives(start, end, dry_run=True) == 1
    assert jobs.restore_archives(start, end) == 1
    back = db.session.get(Measure, m.id)
    assert (back.temp, back.hum) == (12.5, 40.0) and MeasureArchive.query.count() == 0
    r = app.test_cli_runner().invoke(args=["tasks", "restore-archives", "--from", "2026-01-01", "--to", "2026-01-02"])
    assert r.exit_code == 0 and "0 mesure(s) restaurée(s)" in r.output


# ---------------------------------------------------------------- tâches sous verrou
def test_job_lock_prevents_concurrent_runs_and_marks_interrupted(app, device):
    db.session.add(TaskRun(name="check-offline", status="running", started_at=utcnow() - timedelta(hours=1)))
    db.session.commit()
    with jobs.job_lock("check-offline"):
        assert jobs.run_job("check-offline") is None                           # déjà en cours : ignorée
    assert jobs.run_job("check-offline") == 0
    assert [r.status for r in TaskRun.query.order_by(TaskRun.id)] == ["interrupted", "ok"]
    r = app.test_cli_runner().invoke(args=["tasks", "status"])
    assert r.exit_code == 0 and "check-offline" in r.output and "measure_archives" in r.output


# ---------------------------------------------------------------- journaux sans secret
def test_logs_redact_secrets(app, caplog):
    app.config["SMTP_PASSWORD"] = "motdepasse-tres-secret"
    register_secrets(app.config)
    assert redact("échec avec motdepasse-tres-secret") == "échec avec ***"
    assert redact("mysql+pymysql://user:pw123456@host/db") == "mysql+pymysql://user:***@host/db"
    logger = logging.getLogger("test.redact")
    caplog.handler.addFilter(RedactFilter())
    logger.error("connexion refusée : %s", "motdepasse-tres-secret")
    assert "motdepasse-tres-secret" not in caplog.text and "***" in caplog.text
