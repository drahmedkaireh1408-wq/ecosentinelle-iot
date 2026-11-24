"""2FA obligatoire à chaque connexion : code à 6 chiffres par e-mail (SMTP simulé, base de test isolée)."""
import hashlib
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import AuthToken, RateLimitHit, User
from app.security.ratelimit import (login2fa_cooldown, login2fa_send, login2fa_try, login_limiter)
from app.utils.timeutil import utcnow
from tests.conftest import Api, mail_code, mails_to

EMAIL, PW = "amina@test.dj", "MotDePasse#2026"


@pytest.fixture
def acct(api, app):
    """Compte utilisateur vérifié, déconnecté. Retourne (api, client)."""
    api.register()                                   # inscription + code d'inscription + 1re connexion 2FA
    api.post("/api/auth/logout")
    return api


def _step1(api, email=EMAIL, pw=PW, **extra):
    login2fa_cooldown.clear()
    return api.post("/api/auth/login", {"email": email, "password": pw, **extra})


def _code(email=EMAIL):
    return mail_code(mails_to(email)[-1])


def _wrong(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


def _tok():
    return AuthToken.query.filter_by(purpose="login_2fa").order_by(AuthToken.id.desc()).first()


def _me(api):
    return api.get("/api/auth/me").get_json()["user"]


# ---------------------------------------------------------------- étape 1 : identifiants
def test_correct_password_sends_code_and_gives_no_access(acct):
    n = len(mails_to(EMAIL))
    r = _step1(acct)
    j = r.get_json()
    assert r.status_code == 202 and j["mfaRequired"] is True and j["email"] == EMAIL and j["expiresIn"] == 300
    assert "user" not in j and "permissions" not in j                  # aucune identité renvoyée
    assert len(mails_to(EMAIL)) == n + 1
    mail = mails_to(EMAIL)[-1]
    assert "code de connexion" in mail["Subject"] and _code() not in mail["Subject"]
    assert _me(acct) is None                                           # pas de session authentifiée


def test_wrong_password_sends_no_code(acct):
    n = len(mails_to(EMAIL))
    assert _step1(acct, pw="mauvais-mdp").status_code == 401
    assert _step1(acct, email="inconnu@test.dj").status_code == 401
    assert len(mails_to(EMAIL)) == n and AuthToken.query.filter_by(purpose="login_2fa").count() == 1  # celui du fixture


def test_unverified_or_disabled_account_gets_no_2fa_code(api):
    api.register(login=False)                                          # adresse non vérifiée
    n = len(mails_to(EMAIL))
    r = _step1(api)
    assert r.status_code == 403 and r.get_json()["code"] == "email_unverified" and len(mails_to(EMAIL)) == n


def test_disabled_account_refused_before_code(acct):
    u = User.query.filter_by(email=EMAIL).one()
    u.is_active = False
    db.session.commit()
    n = len(mails_to(EMAIL))
    r = _step1(acct)
    assert r.status_code == 403 and r.get_json()["code"] == "account_disabled" and len(mails_to(EMAIL)) == n


# ---------------------------------------------------------------- étape 2 : code
def test_correct_code_opens_full_session(acct):
    _step1(acct)
    r = acct.post("/api/auth/login/verify", {"code": _code()})
    u = r.get_json()["user"]
    assert r.status_code == 200 and u["email"] == EMAIL and u["role"] == "Utilisateur"
    assert "dashboard.view" in u["permissions"] and "users.manage" not in u["permissions"]
    assert _me(acct)["email"] == EMAIL
    assert acct.get("/api/users").status_code == 403                   # RBAC inchangé


def test_wrong_code_refused_then_correct_accepted(acct):
    _step1(acct)
    code = _code()
    r = acct.post("/api/auth/login/verify", {"code": _wrong(code)})
    assert r.status_code == 400 and r.get_json()["code"] == "code_invalid"
    assert _me(acct) is None
    for bad in ("12345", "abcdef", None):                              # formats invalides : comptés (1 + 3 = 4 essais sur 5)
        assert acct.post("/api/auth/login/verify", {"code": bad}).status_code == 400
    assert acct.post("/api/auth/login/verify", {"code": code}).status_code == 200   # encore valable (5 essais)


def test_expired_code_refused(acct):
    _step1(acct)
    code = _code()
    _tok().expires_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    r = acct.post("/api/auth/login/verify", {"code": code})
    assert r.status_code == 400 and r.get_json()["code"] == "code_expired" and _me(acct) is None


def test_used_code_cannot_be_replayed(acct, app):
    _step1(acct)
    code = _code()
    assert acct.post("/api/auth/login/verify", {"code": code}).status_code == 200
    # rejeu depuis le même navigateur (session rouverte) et depuis un autre navigateur
    acct.post("/api/auth/logout")
    assert acct.post("/api/auth/login/verify", {"code": code}).status_code == 401
    other = Api(app.test_client())
    assert other.post("/api/auth/login/verify", {"code": code}).status_code == 401
    assert _me(other) is None


def test_locked_after_5_wrong_codes_even_with_right_code(acct):
    _step1(acct)
    code = _code()
    res = [acct.post("/api/auth/login/verify", {"code": _wrong(code)}).get_json()["code"] for _ in range(5)]
    assert res == ["code_invalid"] * 4 + ["code_locked"]
    r = acct.post("/api/auth/login/verify", {"code": code})
    assert r.status_code == 400 and _me(acct) is None                  # le bon code ne sert plus à rien
    assert _tok().used_at is not None


def test_code_is_bound_to_the_browser_that_logged_in(acct, app):
    """Un code intercepté ne peut pas être utilisé depuis une autre session sans avoir saisi le mot de passe."""
    _step1(acct)
    code = _code()
    attacker = Api(app.test_client())
    assert attacker.post("/api/auth/login/verify", {"code": code}).status_code == 401
    assert _me(attacker) is None
    assert acct.post("/api/auth/login/verify", {"code": code}).status_code == 200


def test_only_hmac_fingerprint_stored_and_separate_purpose(acct):
    _step1(acct)
    code = _code()
    tok = _tok()
    assert tok.purpose == "login_2fa" and code not in tok.token_hash
    assert tok.token_hash != hashlib.sha256(code.encode()).hexdigest() and len(tok.token_hash) == 64
    assert tok.expires_at - tok.created_at == timedelta(minutes=5)
    # un code d'inscription (verify_code) n'ouvre jamais une connexion, et inversement
    assert AuthToken.query.filter_by(purpose="verify_code").count() == 1


def test_registration_code_does_not_work_as_login_code(api):
    api.register(login=False)
    reg_code = _code()
    api.post("/api/auth/verify-code", {"email": EMAIL, "code": reg_code})
    _step1(api)
    login_code = _code()
    r = api.post("/api/auth/login/verify", {"code": reg_code})
    if reg_code != login_code:
        assert r.status_code == 400 and _me(api) is None
    assert api.post("/api/auth/login/verify", {"code": login_code}).status_code == 200


def test_login_code_does_not_verify_registration(api):
    api.register(login=False)
    reg_code = _code()
    r = api.post("/api/auth/login/verify", {"code": reg_code})
    assert r.status_code == 401                                         # aucune étape 2FA en cours
    assert User.query.filter_by(email=EMAIL).one().email_verified_at is None


# ---------------------------------------------------------------- aucun accès avant le code
def test_no_access_before_code(acct, app):
    _step1(acct)
    assert _me(acct) is None
    for url in ("/api/users", "/api/settings", "/api/stations", "/api/measures/latest", "/api/notifications"):
        assert acct.get(url).status_code in (401, 404), url
    assert acct.post("/api/auth/password", {"current": PW, "new": "Nouveau#2027x"}).status_code == 401
    assert acct.patch("/api/auth/profile", {"name": "Pirate Test"}).status_code == 401
    r = acct.get("/dashboard.html")
    assert r.status_code == 302 and "index.html" in r.headers["Location"]
    assert acct.get("/js/dashboard.js").status_code == 401


def test_forged_pre2fa_session_is_rejected(acct, app):
    """Un cookie de session « à l'ancienne » (uid sans drapeau mfa) ne donne aucun accès."""
    u = User.query.filter_by(email=EMAIL).one()
    with acct.c.session_transaction() as s:
        s.clear()
        s.update(uid=u.id, sv=u.session_version, iat=int(utcnow().timestamp()), remember=False)
    assert _me(acct) is None
    assert acct.get("/api/users").status_code == 401


def test_pending_session_cannot_reach_protected_api_even_with_uid_less_state(acct):
    _step1(acct)
    with acct.c.session_transaction() as s:
        assert "uid" not in s and "l2fa" in s


# ---------------------------------------------------------------- renvoi et limites
def test_resend_requires_60_seconds_and_invalidates_previous(acct):
    _step1(acct)
    first = _code()
    r = acct.post("/api/auth/login/resend", {})
    assert r.status_code == 429 and r.get_json()["code"] == "rate_limited"     # < 60 s
    login2fa_cooldown.clear()                                                  # 60 secondes plus tard
    r = acct.post("/api/auth/login/resend", {})
    assert r.status_code == 200 and r.get_json()["expiresIn"] == 300
    second = _code()
    assert len(mails_to(EMAIL)) >= 2
    if first != second:
        assert acct.post("/api/auth/login/verify", {"code": first}).status_code == 400   # ancien code annulé
    assert acct.post("/api/auth/login/verify", {"code": second}).status_code == 200


def test_resend_limited_to_5_per_15_minutes_per_account(acct):
    login2fa_send.clear()
    _step1(acct)                                                               # envoi 1
    codes = []
    for _ in range(5):
        login2fa_cooldown.clear()
        codes.append(acct.post("/api/auth/login/resend", {}).status_code)
    assert codes == [200, 200, 200, 200, 429]


def test_resend_without_pending_login_refused(api):
    assert api.post("/api/auth/login/resend", {}).status_code == 401


def test_rate_limit_is_persistent_in_database(acct):
    _step1(acct)
    assert RateLimitHit.query.count() > 0
    row = RateLimitHit.query.first()
    assert len(row.key_hash) == 64 and EMAIL not in row.key_hash and "127.0.0.1" not in row.key_hash   # pas de clé en clair
    # un nouveau « processus » (nouvel objet limiteur) voit les mêmes compteurs : l'état est en base
    from app.security.ratelimit import DbLimiter
    fresh = DbLimiter(login2fa_cooldown.bucket, max_fails=1, window=60)
    uid = User.query.filter_by(email=EMAIL).one().id
    assert fresh.is_locked(uid) and fresh.retry_after(uid) > 0


def test_password_attempts_still_limited(acct):
    login_limiter.clear()
    for _ in range(5):
        acct.post("/api/auth/login", {"email": EMAIL, "password": "faux-faux"})
    assert acct.post("/api/auth/login", {"email": EMAIL, "password": PW}).status_code == 429


def test_total_code_attempts_limited_across_codes(acct):
    login2fa_try.clear()
    codes = 0
    for _ in range(12):
        login2fa_cooldown.clear()
        acct.post("/api/auth/login", {"email": EMAIL, "password": PW})
        bad = _wrong(_code())
        s = acct.post("/api/auth/login/verify", {"code": bad}).status_code
        codes = s
        if s == 429:
            break
    assert codes == 429                                                        # demander un nouveau code ne remet pas les essais à zéro


# ---------------------------------------------------------------- déconnexion, rôles, annulation, SMTP
def test_each_login_after_logout_requires_a_new_code(acct):
    r1 = acct.login(EMAIL, PW)
    assert r1.status_code == 200 and _me(acct)
    code1 = _code()
    acct.post("/api/auth/logout")
    assert _me(acct) is None
    r = _step1(acct)
    assert r.status_code == 202 and _me(acct) is None                          # mot de passe seul : pas d'accès
    code2 = _code()
    if code1 != code2:                                                         # l'ancien code (déjà utilisé) ne sert plus
        assert acct.post("/api/auth/login/verify", {"code": code1}).status_code == 400
    assert acct.post("/api/auth/login/verify", {"code": code2}).status_code == 200
    assert _me(acct)


def test_admin_has_exactly_the_same_rule(api, app):
    api.register_admin()                                                       # promotion serveur
    api.post("/api/auth/logout")
    r = _step1(api)
    assert r.status_code == 202 and "user" not in r.get_json() and _me(api) is None
    assert api.get("/api/users").status_code == 401
    r = api.post("/api/auth/login/verify", {"code": _code()})
    assert r.status_code == 200 and r.get_json()["user"]["role"] == "Administrateur"
    assert api.get("/api/users").status_code == 200                            # permissions RBAC appliquées après le code


def test_user_and_admin_both_get_codes(api, app):
    api.register_admin()
    other = Api(app.test_client())
    other.register(name="Ali Test", email="ali@test.dj")
    other.post("/api/auth/logout")
    assert _step1(other, email="ali@test.dj").status_code == 202
    assert mails_to("ali@test.dj")[-1]["Subject"].startswith("Votre code de connexion")


def test_cancel_discards_pending_code(acct):
    _step1(acct)
    code = _code()
    assert acct.post("/api/auth/login/cancel", {}).status_code == 200
    assert acct.post("/api/auth/login/verify", {"code": code}).status_code == 401
    assert _tok().used_at is not None


def test_login_status_reports_pending_step(acct):
    assert acct.get("/api/auth/login/status").get_json() == {"pending": False}
    _step1(acct)
    j = acct.get("/api/auth/login/status").get_json()
    assert j["pending"] is True and j["email"] == EMAIL and "code" not in j


def test_password_change_between_steps_invalidates_pending(acct, app):
    _step1(acct)
    code = _code()
    u = User.query.filter_by(email=EMAIL).one()
    u.session_version += 1                                                     # mot de passe changé ailleurs
    db.session.commit()
    assert acct.post("/api/auth/login/verify", {"code": code}).status_code == 401


def test_smtp_failure_gives_no_session_and_cancels_code(acct, app):
    import smtplib

    def refuse(cfg, msg):
        raise smtplib.SMTPServerDisconnected("down")
    app.extensions["mail_sender"] = refuse
    r = _step1(acct)
    assert r.status_code == 502 and r.get_json()["code"] == "smtp_failed"
    assert _me(acct) is None and _tok().used_at is not None
    assert acct.get("/api/auth/login/status").get_json() == {"pending": False}


def test_smtp_not_configured_blocks_login_without_session(acct, app):
    app.config.update(SMTP_PASSWORD=None, MAIL_FROM=None)
    r = _step1(acct)
    assert r.status_code == 503 and r.get_json()["code"] == "smtp_not_configured" and _me(acct) is None


def test_csrf_required_on_2fa_routes(acct, client):
    _step1(acct)
    anonymous = client                                                         # sans jeton CSRF
    for url in ("/api/auth/login/verify", "/api/auth/login/resend", "/api/auth/login/cancel"):
        r = anonymous.post(url, json={"code": "123456"})
        assert r.status_code == 403 and r.get_json()["csrf"] is True


def test_code_and_password_never_logged(acct, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    _step1(acct)
    code = _code()
    acct.post("/api/auth/login/verify", {"code": _wrong(code)})
    acct.post("/api/auth/login/verify", {"code": code})
    assert code not in caplog.text and PW not in caplog.text


def test_remember_and_timezone_survive_the_2fa_step(acct):
    _step1(acct, remember=True, timezone="Africa/Djibouti")
    r = acct.post("/api/auth/login/verify", {"code": _code()})
    u = r.get_json()["user"]
    assert u["timezone"] == "Africa/Djibouti" and u["lastLogin"]
    with acct.c.session_transaction() as s:
        assert s["remember"] is True and s["mfa"] is True


def test_existing_flows_untouched(api):
    """Inscription par code, mot de passe oublié et profil fonctionnent comme avant."""
    api.register()
    assert api.patch("/api/auth/profile", {"name": "Amina Nouvelle"}).status_code == 200
    assert api.post("/api/auth/password", {"current": PW, "new": "Nouveau#2027x"}).status_code == 200
    assert _me(api)["name"] == "Amina Nouvelle"                                # session renouvelée, toujours authentifiée
