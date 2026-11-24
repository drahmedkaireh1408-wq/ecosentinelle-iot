"""Vérification d'e-mail et récupération de compte (aucun e-mail réel : boîte en mémoire, ou SMTP factice local)."""
import hashlib
import smtplib
from datetime import timedelta

from flask import current_app

from app.extensions import db
from app.models import AuthToken, User
from app.utils.timeutil import utcnow
from tests.conftest import Api, link_token, mail_code, mails_to

EMAIL, PW = "amina@test.dj", "MotDePasse#2026"


def _user():
    return User.query.filter_by(email=EMAIL).one()


# (inscription et vérification par code : voir tests/test_verification_code.py)


# ---------------------------------------------------------------- SMTP absent ou en échec : jamais de faux succès
def test_smtp_not_configured_returns_503_and_creates_nothing(app, api):
    app.config.update(SMTP_PASSWORD=None, MAIL_FROM=None)
    r = api.register(login=False)
    j = r.get_json()
    assert r.status_code == 503 and j["code"] == "smtp_not_configured" and set(j["missing"]) == {"SMTP_PASSWORD", "MAIL_FROM"}
    assert User.query.count() == 0
    assert api.post("/api/auth/forgot-password", {"email": EMAIL}).status_code == 503
    assert current_app.extensions["mail_outbox"] == []
    assert api.get("/api/health").get_json()["mail"] == "non_configure"


def test_smtp_failure_returns_502_and_rolls_back(app, api):
    def refuse(cfg, msg):
        raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    app.extensions["mail_sender"] = refuse
    r = api.register(login=False)
    assert r.status_code == 502 and r.get_json()["code"] == "smtp_failed"
    assert User.query.count() == 0                                     # pas de compte bloqué sans e-mail


# ---------------------------------------------------------------- mot de passe oublié
def test_forgot_password_unknown_email_sends_nothing(api):
    r = api.post("/api/auth/forgot-password", {"email": "personne@test.dj"})
    assert r.status_code == 200 and r.get_json()["minutes"] == 15 and current_app.extensions["mail_outbox"] == []


def test_reset_flow_single_use_15_minutes_and_sessions_invalidated(app, api):
    api.register()                                                     # connecté (session A)
    other = Api(app.test_client())
    other.login_with({"email": EMAIL, "password": PW})   # session B
    assert other.get("/api/auth/me").get_json()["user"] is not None
    anon = Api(app.test_client())
    assert anon.post("/api/auth/forgot-password", {"email": EMAIL}).status_code == 200
    mail = mails_to(EMAIL)[-1]
    raw = link_token(mail, "reset")
    assert "15 minutes" in mail.get_body(("plain",)).get_content()
    tok = AuthToken.query.filter_by(purpose="reset_password").one()
    assert tok.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert timedelta(minutes=14) < tok.expires_at - utcnow() <= timedelta(minutes=15)
    assert anon.post("/api/auth/reset-password/status", {"token": raw}).get_json()["valid"] is True
    assert anon.post("/api/auth/reset-password", {"token": raw, "password": "court"}).status_code == 400
    r = anon.post("/api/auth/reset-password", {"token": raw, "password": "Nouveau#2027x"})
    assert r.status_code == 200 and r.get_json()["confirmationSent"] is True
    assert "a été modifié" in mails_to(EMAIL)[-1]["Subject"]          # e-mail de confirmation
    assert api.get("/api/auth/me").get_json()["user"] is None          # anciennes sessions invalidées
    assert other.get("/api/auth/me").get_json()["user"] is None
    assert anon.post("/api/auth/reset-password", {"token": raw, "password": "Encore#2028x"}).get_json()["code"] == "token_invalid"
    assert anon.post("/api/auth/login", {"email": EMAIL, "password": PW}).status_code == 401
    assert anon.login_with({"email": EMAIL, "password": "Nouveau#2027x"}).status_code == 200


def test_expired_reset_link_refused(api):
    api.register()
    api.post("/api/auth/forgot-password", {"email": EMAIL})
    raw = link_token(mails_to(EMAIL)[-1], "reset")
    tok = AuthToken.query.filter_by(purpose="reset_password").one()
    tok.expires_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    r = api.post("/api/auth/reset-password", {"token": raw, "password": "Nouveau#2027x"})
    assert r.status_code == 400 and r.get_json()["code"] == "token_expired"


def test_new_request_invalidates_previous_link(api):
    api.register()
    api.post("/api/auth/forgot-password", {"email": EMAIL})
    first = link_token(mails_to(EMAIL)[-1], "reset")
    api.post("/api/auth/forgot-password", {"email": EMAIL})
    assert api.post("/api/auth/reset-password/status", {"token": first}).status_code == 400


def test_forgot_password_rate_limited(api):
    api.register()
    codes = [api.post("/api/auth/forgot-password", {"email": EMAIL}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_password_change_sends_confirmation(api):
    api.register()
    r = api.post("/api/auth/password", {"current": PW, "new": "Nouveau#2027x"})
    assert r.status_code == 200 and r.get_json()["confirmationSent"] is True
    assert "a été modifié" in mails_to(EMAIL)[-1]["Subject"]


def test_admin_invite_sends_verification(api):
    api.register_admin()
    r = api.post("/api/users", {"name": "Ali Test", "email": "ali@test.dj"})
    assert r.status_code == 201 and r.get_json()["verificationSent"] is True
    code = mail_code(mails_to("ali@test.dj")[-1])
    ali = User.query.filter_by(email="ali@test.dj").one()
    assert code and AuthToken.query.filter_by(purpose="verify_code", user_id=ali.id).one().token_hash != code
    assert ali.email_verified_at is None and ali.role.code == "user"


def test_smtp_send_uses_starttls_on_587(app, monkeypatch):
    """Le vrai code d'envoi (smtp_send) : port 587, STARTTLS avec contexte TLS vérifié, puis authentification."""
    from app.services import mail
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls.append(("connect", host, port))
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def ehlo(self):
            calls.append(("ehlo",))
        def starttls(self, context):
            calls.append(("starttls", context.verify_mode.name, context.check_hostname))
        def login(self, user, pw):
            calls.append(("login", user))
        def send_message(self, msg):
            calls.append(("send", msg["To"]))
            return {}

    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    app.extensions.pop("mail_sender")                                  # code de production
    app.config.update(SMTP_HOST="smtp.gmail.com", SMTP_PORT=587)
    mail.send_test("dest@test.dj")
    assert calls[0] == ("connect", "smtp.gmail.com", 587)
    assert ("starttls", "CERT_REQUIRED", True) in calls
    assert calls.index(("starttls", "CERT_REQUIRED", True)) < calls.index(("login", "expediteur@test.dj"))
    assert calls[-1] == ("send", "dest@test.dj")


def test_smtp_auth_refusal_not_masked_by_disconnect(app, monkeypatch, caplog):
    """Comme Gmail : 535 sur AUTH PLAIN, puis coupure si l'on essaie AUTH LOGIN. Le 535 doit être journalisé,
    sans nouvelle tentative de connexion ni secret dans le journal."""
    import pytest
    from app.services import mail
    connects, mechs = [], []

    class GmailLike:
        esmtp_features = {"auth": " LOGIN PLAIN XOAUTH2"}
        def __init__(self, host, port, timeout):
            connects.append(host)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def ehlo(self):
            pass
        def starttls(self, context):
            pass
        def auth_plain(self, challenge=None):
            return ""
        def auth(self, mech, obj, **kw):
            mechs.append(mech)
            if len(mechs) > 1:
                raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
            raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
        def login(self, user, pw):  # comportement de smtplib : PLAIN puis LOGIN
            self.auth("PLAIN", None)

    monkeypatch.setattr(mail.smtplib, "SMTP", GmailLike)
    app.extensions.pop("mail_sender")
    with pytest.raises(mail.MailSendError) as e:
        mail.send_test("dest@test.dj")
    assert e.value.transient and mechs == ["PLAIN"] and len(connects) == 1
    assert "authentification refusée (code 535)" in caplog.text and "non-utilise" not in caplog.text
