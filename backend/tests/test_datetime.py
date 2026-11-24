"""Dates des comptes (UTC) et fuseau horaire de l'utilisateur."""
import time
from datetime import timezone

from app.models import User
from tests.conftest import mail_code, mails_to


def _user():
    return User.query.filter_by(email="amina@test.dj").one()


def _register_and_verify(api, **extra):
    r = api.register(login=False, **extra)
    api.post("/api/auth/verify-code", {"email": "amina@test.dj", "code": mail_code(mails_to("amina@test.dj")[-1])})
    return r


def test_register_stores_created_at_utc_and_browser_timezone(api):
    before = time.time()
    r = api.register(login=False, timezone="Africa/Djibouti")
    assert r.status_code == 202
    u = _user()
    assert u.created_at.tzinfo is None                     # DATETIME UTC naïf
    assert abs(u.created_at.replace(tzinfo=timezone.utc).timestamp() - before) < 5   # instant UTC, sans décalage
    assert u.timezone == "Africa/Djibouti" and u.last_login_at is None


def test_invalid_timezone_ignored_at_register(api):
    assert api.register(login=False, timezone="Mars/Olympus").status_code == 202
    assert _user().timezone is None


def test_login_records_last_login_and_fills_missing_timezone(api):
    _register_and_verify(api)                              # sans fuseau, jamais connecté
    assert _user().last_login_at is None
    bad = api.post("/api/auth/login", {"email": "amina@test.dj", "password": "mauvais-mdp", "timezone": "Europe/Paris"})
    assert bad.status_code == 401 and _user().last_login_at is None and _user().timezone is None  # échec : rien
    before = time.time() * 1000
    r = api.login_with({"email": "amina@test.dj", "password": "MotDePasse#2026", "timezone": "Africa/Djibouti"})
    u = r.get_json()["user"]
    assert abs(u["lastLogin"] - before) < 5000 and u["timezone"] == "Africa/Djibouti"


def test_login_never_overwrites_profile_timezone(api):
    api.register()
    assert api.patch("/api/auth/profile", {"timezone": "Europe/Paris"}).get_json()["user"]["timezone"] == "Europe/Paris"
    api.post("/api/auth/logout")
    r = api.login_with({"email": "amina@test.dj", "password": "MotDePasse#2026", "timezone": "Asia/Tokyo"})
    assert r.get_json()["user"]["timezone"] == "Europe/Paris"


def test_profile_timezone_validation(api):
    api.register()
    r = api.patch("/api/auth/profile", {"timezone": "Pas/UnFuseau"})
    assert r.status_code == 400 and r.get_json()["field"] == "timezone"
    assert api.patch("/api/auth/profile", {"timezone": None}).get_json()["user"]["timezone"] is None
