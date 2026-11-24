"""Vérification obligatoire de l'adresse e-mail par code à 6 chiffres (boîte d'envoi en mémoire, aucun e-mail réel)."""
import hashlib
from datetime import timedelta

from app.extensions import db
from app.models import AuthToken, User
from app.utils.timeutil import utcnow
from tests.conftest import Api, mail_code, mails_to

EMAIL, PW = "amina@test.dj", "MotDePasse#2026"


def _user():
    return User.query.filter_by(email=EMAIL).one()


def _code_token():
    return AuthToken.query.filter_by(purpose="verify_code", used_at=None).order_by(AuthToken.id.desc()).first()


def _wrong(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


def _register(api, **kw):
    r = api.register(login=False, **kw)
    return r, mail_code(mails_to(EMAIL)[-1])


def _verify(api, code, email=EMAIL):
    return api.post("/api/auth/verify-code", {"email": email, "code": code})


# ---------------------------------------------------------------- inscription
def test_valid_registration_creates_unverified_user_and_sends_code(api):
    r, code = _register(api)
    assert r.status_code == 202 and r.get_json() == {"ok": True, "email": EMAIL, "expiresIn": 300}
    assert api.get("/api/auth/me").get_json()["user"] is None          # aucune session ouverte
    u = _user()
    assert u.email_verified_at is None and u.is_active is True          # actif, mais pas vérifié
    assert u.role.code == "user"
    mail = mails_to(EMAIL)[-1]
    assert code and len(code) == 6 and "code de vérification" in mail["Subject"]
    assert code not in mail["Subject"]                                  # le sujet est journalisé : jamais le code
    assert "5 minutes" in mail.get_body(("plain",)).get_content()


def test_code_and_password_never_logged(app, api, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    _, code = _register(api)
    _verify(api, _wrong(code))
    _verify(api, code)
    api.post("/api/auth/login", {"email": EMAIL, "password": PW})
    logs = caplog.text
    assert code not in logs and PW not in logs


def test_only_a_keyed_fingerprint_of_the_code_is_stored(api):
    _, code = _register(api)
    tok = _code_token()
    assert tok.expires_at - tok.created_at == timedelta(minutes=5)
    assert code not in tok.token_hash
    assert tok.token_hash != hashlib.sha256(code.encode()).hexdigest()  # HMAC avec clé, pas un simple SHA-256
    assert len(tok.token_hash) == 64 and tok.attempts == 0


def test_codes_are_random(api, app):
    from app.services import tokens
    _register(api)
    u = _user()
    codes = set()
    for _ in range(20):
        codes.add(tokens.issue_code(u, "verify_code", tokens.minutes(5)))
        db.session.commit()
    assert len(codes) > 15 and all(len(c) == 6 and c.isdigit() for c in codes)


def test_invalid_email_format_refused(api):
    r = api.register(email="pas-un-email", login=False)
    assert r.status_code == 400 and r.get_json()["field"] == "email"
    assert User.query.count() == 0


# ---------------------------------------------------------------- vérification
def test_correct_code_verifies_and_allows_login(api):
    _, code = _register(api)
    r = api.post("/api/auth/login", {"email": EMAIL, "password": PW})
    assert r.status_code == 403 and r.get_json()["code"] == "email_unverified"   # refus avant vérification
    assert "code" in r.get_json()["error"]
    r = _verify(api, code)
    assert r.status_code == 200 and r.get_json() == {"ok": True, "email": EMAIL}
    assert _user().email_verified_at is not None
    r = api.login(EMAIL, PW)                                            # mot de passe + code 2FA de connexion
    assert r.status_code == 200 and r.get_json()["user"]["emailVerified"] is True


def test_email_case_insensitive_on_verify(api):
    _, code = _register(api)
    assert _verify(api, code, email="  AMINA@test.dj ").status_code == 200


def test_wrong_code_refused_and_counted(api):
    _, code = _register(api)
    r = _verify(api, _wrong(code))
    assert r.status_code == 400 and r.get_json()["code"] == "code_invalid"
    assert _code_token().attempts == 1 and _user().email_verified_at is None
    for bad in ("12345", "1234567", "abcdef"):                          # formats invalides : comptés aussi
        assert _verify(api, bad).get_json()["code"] == "code_invalid"
    assert _code_token().attempts == 4
    assert _verify(api, code).status_code == 200                        # toujours valable avant le 5e essai


def test_expired_code_refused(api):
    _, code = _register(api)
    tok = _code_token()
    tok.expires_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    r = _verify(api, code)
    assert r.status_code == 400 and r.get_json()["code"] == "code_expired"
    assert _user().email_verified_at is None


def test_used_code_refused(api):
    _, code = _register(api)
    assert _verify(api, code).status_code == 200
    r = _verify(api, code)
    assert r.status_code == 400 and r.get_json()["code"] == "code_invalid"   # déjà vérifiée : réponse générique


def test_code_locked_after_5_wrong_attempts(api):
    _, code = _register(api)
    results = [_verify(api, _wrong(code)).get_json()["code"] for _ in range(5)]
    assert results == ["code_invalid"] * 4 + ["code_locked"]
    assert _verify(api, code).get_json()["code"] == "code_invalid"    # même le bon code est refusé ensuite
    assert _user().email_verified_at is None


def test_verify_attempts_rate_limited_per_email(api):
    from app.security.ratelimit import code_by_email
    _register(api)
    code_by_email.clear()
    for _ in range(10):
        _verify(api, "000000", email="autre@test.dj")
    r = _verify(api, "000000", email="autre@test.dj")
    assert r.status_code == 429 and r.get_json()["code"] == "rate_limited"


def test_unknown_email_gets_generic_answer(api):
    r = _verify(api, "123456", email="inconnu@test.dj")
    assert r.status_code == 400 and r.get_json()["code"] == "code_invalid"


# ---------------------------------------------------------------- renvoi du code
def test_resend_code_invalidates_previous_and_is_rate_limited(app, api):
    from app.security.ratelimit import code_cooldown
    _, first = _register(api)
    r = api.post("/api/auth/resend-code", {"email": EMAIL})
    assert r.status_code == 429 and r.get_json()["code"] == "rate_limited"   # 1 envoi par minute
    code_cooldown.clear()                                        # une minute plus tard
    r = api.post("/api/auth/resend-code", {"email": EMAIL})
    assert r.status_code == 200 and r.get_json() == {"ok": True, "expiresIn": 300}
    second = mail_code(mails_to(EMAIL)[-1])
    assert len(mails_to(EMAIL)) == 2
    if first != second:
        assert _verify(api, first).get_json()["code"] == "code_invalid"   # l'ancien code est annulé
    assert _verify(api, second).status_code == 200


def test_resend_limited_to_3_per_15_minutes(api):
    from app.security.ratelimit import code_cooldown
    _register(api)
    statuses = []
    for _ in range(3):
        code_cooldown.clear()
        statuses.append(api.post("/api/auth/resend-code", {"email": EMAIL}).status_code)
    assert statuses == [200, 200, 429]                                  # inscription + 2 renvois = 3 envois


def test_resend_is_generic_for_unknown_or_verified_email(api):
    r = api.post("/api/auth/resend-code", {"email": "inconnu@test.dj"})
    assert r.status_code == 200 and r.get_json() == {"ok": True, "expiresIn": 300}
    assert mails_to("inconnu@test.dj") == []
    api.register()                                                      # compte vérifié
    from app.security.ratelimit import code_cooldown
    code_cooldown.clear()
    n = len(mails_to(EMAIL))
    assert api.post("/api/auth/resend-code", {"email": EMAIL}).get_json() == {"ok": True, "expiresIn": 300}
    assert len(mails_to(EMAIL)) == n                                    # aucun code envoyé à un compte vérifié


def test_reregister_unverified_sends_new_code_without_overwriting(api):
    from app.security.ratelimit import code_cooldown
    _register(api)
    hash_before = _user().pass_hash
    code_cooldown.clear()
    r = api.register(name="Usurpateur", password="Autre#Motdepasse1", login=False)
    assert r.status_code == 202 and r.get_json() == {"ok": True, "email": EMAIL, "expiresIn": 300}
    u = _user()
    assert User.query.count() == 1 and u.name == "Amina Test" and u.pass_hash == hash_before


def test_smtp_failure_on_resend_cancels_code(app, api):
    import smtplib
    from app.security.ratelimit import code_cooldown
    _register(api)
    code_cooldown.clear()

    def refuse(cfg, msg):
        raise smtplib.SMTPServerDisconnected("down")
    app.extensions["mail_sender"] = refuse
    r = api.post("/api/auth/resend-code", {"email": EMAIL})
    assert r.status_code == 502 and r.get_json()["code"] == "smtp_failed"
    assert _code_token() is None                                        # aucun code valide jamais reçu


# ---------------------------------------------------------------- is_active, rôles et comptes existants
def test_disabled_account_message_differs_from_unverified(api):
    _, code = _register(api)
    _verify(api, code)
    u = _user()
    u.is_active = False
    db.session.commit()
    r = api.post("/api/auth/login", {"email": EMAIL, "password": PW})
    assert r.status_code == 403 and r.get_json()["code"] == "account_disabled"
    assert _user().email_verified_at is not None                        # la désactivation ne touche pas la vérification


def test_existing_verified_accounts_unchanged(api):
    api.register_admin()
    before = _user().email_verified_at
    api.post("/api/auth/logout")
    r = api.login_with({"email": EMAIL, "password": PW})
    assert r.status_code == 200 and _user().email_verified_at == before


def test_admin_and_user_rights_intact(app, api):
    api.register_admin()
    assert api.get("/api/users").status_code == 200
    other = Api(app.test_client())
    other.register(name="Ali Test", email="ali@test.dj")
    me = other.get("/api/auth/me").get_json()["user"]
    assert me["role"] == "Utilisateur" and "users.manage" not in me["permissions"]
    assert other.get("/api/users").status_code == 403
    assert other.patch(f"/api/users/{me['id']}", {"role": "admin"}).status_code == 403   # pas d'auto-promotion



# ---------------------------------------------------------------- pannes SMTP : retry unique et quota remboursé
def test_smtp_disconnect_is_retried_once(app, api):
    import smtplib
    calls = []
    outbox = app.extensions["mail_outbox"]

    def flaky(cfg, msg):
        calls.append(1)
        if len(calls) == 1:
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        outbox.append(msg)
    app.extensions["mail_sender"] = flaky
    r = api.post("/api/auth/register", {"name": "Amina Test", "email": "retry@test.dj", "password": PW})
    assert r.status_code == 202 and len(calls) == 2


def test_smtp_outage_does_not_consume_quota(app, api):
    """Des pannes SMTP répétées ne doivent pas verrouiller l'IP (429) ; la protection reste active ensuite."""
    import smtplib
    from app.security.ratelimit import mail_by_ip

    def down(cfg, msg):
        raise smtplib.SMTPServerDisconnected("down")
    good = app.extensions["mail_sender"]
    app.extensions["mail_sender"] = down
    for i in range(12):                                   # > 10 / heure / IP
        r = api.post("/api/auth/register", {"name": "Amina Test", "email": f"u{i}@test.dj", "password": PW})
        assert r.status_code == 502
    assert mail_by_ip.count("127.0.0.1") == 0
    app.extensions["mail_sender"] = good
    for i in range(10):                                   # envois réussis : la limite de 10 / heure s'applique toujours
        assert api.post("/api/auth/register", {"name": "Amina Test", "email": f"ok{i}@test.dj", "password": PW}).status_code == 202
    r = api.post("/api/auth/register", {"name": "Amina Test", "email": "ok99@test.dj", "password": PW})
    assert r.status_code == 429
