"""Connexion Google : TESTS UNITAIRES AVEC GOOGLE SIMULÉ.

Ce qui est simulé : les serveurs de Google (métadonnées OpenID, clés publiques, échange du code). Ce qui est réel :
le code d'Authlib et d'ÉcoSentinelle (state, nonce, PKCE, vérification de la signature RS256, de l'émetteur, de
l'audience et de l'expiration d'un VRAI jeton signé par une clé de test, association des comptes, 2FA, sessions).

Ces tests ne prouvent PAS que votre client Google Cloud est correctement configuré : seul un essai réel avec Google
(voir les consignes de test) le démontre."""
import time
from urllib.parse import parse_qs, urlparse

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

from app.extensions import db, oauth
from app.models import AuthToken, Identity, User
from app.routes.oauth import setup_oauth
from tests.conftest import Api, mail_code, mails_to

CID, SECRET = "123-test.apps.googleusercontent.com", "GOCSPX-secret-de-test"
SUB, GMAIL = "108234567890123456789", "ali.google@gmail.com"
META = {"issuer": "https://accounts.google.com", "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_endpoint": "https://oauth2.googleapis.com/token", "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs"}
LOGIN_PW = "MotDePasse#2026"


@pytest.fixture
def g(app, monkeypatch):
    """Client Google configuré avec une paire de clés de test et des serveurs Google simulés."""
    app.config.update(GOOGLE_OAUTH_ENABLED=True, GOOGLE_CLIENT_ID=CID, GOOGLE_CLIENT_SECRET=SECRET,
                      GOOGLE_REDIRECT_URI="http://127.0.0.1:5001/auth/google/callback")
    setup_oauth(app)
    client = oauth.create_client("google")
    key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    jwks = KeySet([key]).as_dict(private=False)
    monkeypatch.setattr(client, "load_server_metadata", lambda: META)
    monkeypatch.setattr(client, "fetch_jwk_set", lambda force=False: jwks)

    class Ctx:
        pass
    ctx = Ctx()
    ctx.key, ctx.client, ctx.monkeypatch = key, client, monkeypatch
    return ctx


def _claims(nonce, **over):
    now = int(time.time())
    c = {"iss": "https://accounts.google.com", "aud": CID, "sub": SUB, "email": GMAIL, "email_verified": True,
         "name": "Ali Google", "picture": "https://lh3.googleusercontent.com/a/photo", "iat": now, "exp": now + 3600,
         "nonce": nonce}
    c.update(over)
    return {k: v for k, v in c.items() if v is not None}


def _sign(key, claims):
    return jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, key)


def begin(api, path="/auth/google/login"):
    r = api.c.get(path)
    assert r.status_code == 302, r.status_code
    return r.headers["Location"]


def finish(g, api, url, key=None, state=None, code="code-de-test", **over):
    """Simule le retour de Google : jeton signé par `key` (clé de test par défaut), avec le nonce de la requête."""
    qs = parse_qs(urlparse(url).query)
    nonce = over.pop("nonce", qs["nonce"][0])
    token = {"access_token": "at-test", "token_type": "Bearer", "expires_in": 3600,
             "id_token": _sign(key or g.key, _claims(nonce, **over))}
    g.monkeypatch.setattr(g.client, "fetch_access_token", lambda **kw: dict(token))
    return api.c.get("/auth/google/callback", query_string={"code": code, "state": state or qs["state"][0]})


def go(g, api, **over):
    return finish(g, api, begin(api), **over)


def loc(r):
    return r.headers["Location"]


def _me(api):
    return api.get("/api/auth/me").get_json()["user"]


def _login_code(email=GMAIL):
    return mail_code(mails_to(email)[-1])


# ---------------------------------------------------------------- requête d'autorisation
def test_redirect_to_google_with_state_nonce_pkce(g, api):
    url = begin(api)
    u, qs = urlparse(url), parse_qs(urlparse(url).query)
    assert f"{u.scheme}://{u.netloc}{u.path}" == META["authorization_endpoint"]
    assert qs["client_id"] == [CID] and qs["response_type"] == ["code"]
    assert qs["redirect_uri"] == ["http://127.0.0.1:5001/auth/google/callback"]   # vient de GOOGLE_REDIRECT_URI
    assert "openid" in qs["scope"][0].split() and "email" in qs["scope"][0].split()
    assert len(qs["state"][0]) >= 20 and len(qs["nonce"][0]) >= 20
    assert qs["code_challenge_method"] == ["S256"] and qs["code_challenge"] and qs["prompt"] == ["select_account"]
    assert SECRET not in url and "client_secret" not in url                       # le secret ne quitte jamais le serveur


def test_state_and_nonce_are_random_per_request(g, api):
    a, b = parse_qs(urlparse(begin(api)).query), parse_qs(urlparse(begin(api)).query)
    assert a["state"] != b["state"] and a["nonce"] != b["nonce"]


def test_secret_never_reaches_frontend(g, api):
    for url in ("/api/auth/providers", "/api/auth/me", "/index.html", "/js/auth.js"):
        body = api.get(url).get_data(as_text=True)
        assert SECRET not in body and "GOCSPX" not in body
    assert api.get("/api/auth/providers").get_json() == {"google": True}


# ---------------------------------------------------------------- nouvel utilisateur Google -> 2FA
def test_new_google_user_gets_2fa_before_any_access(g, api):
    r = go(g, api)
    assert r.status_code == 302 and loc(r).endswith("/index.html#2fa")
    u = User.query.filter_by(email=GMAIL).one()
    assert u.role.code == "user" and u.provider == "google" and u.pass_hash is None     # jamais administrateur
    assert u.email_verified_at is not None and u.is_active
    assert Identity.query.filter_by(provider="google", subject=SUB, user_id=u.id).count() == 1
    assert _me(api) is None                                                             # pas de session authentifiée
    for url in ("/api/users", "/api/stations", "/api/notifications"):
        assert api.get(url).status_code == 401
    assert api.get("/dashboard.html").status_code == 302
    assert "code de connexion" in mails_to(GMAIL)[-1]["Subject"]
    assert api.get("/api/auth/login/status").get_json()["pending"] is True


def test_google_user_enters_after_correct_code(g, api):
    go(g, api)
    r = api.post("/api/auth/login/verify", {"code": _login_code()})
    u = r.get_json()["user"]
    assert r.status_code == 200 and u["email"] == GMAIL and u["role"] == "Utilisateur"
    assert "users.manage" not in u["permissions"] and "dashboard.view" in u["permissions"]
    assert _me(api)["email"] == GMAIL and api.get("/api/users").status_code == 403


def test_wrong_code_after_google_refused_and_locks(g, api):
    go(g, api)
    code = _login_code()
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    res = [api.post("/api/auth/login/verify", {"code": wrong}).get_json()["code"] for _ in range(5)]
    assert res == ["code_invalid"] * 4 + ["code_locked"]
    assert api.post("/api/auth/login/verify", {"code": code}).status_code == 400 and _me(api) is None


def test_google_2fa_code_expires_and_can_be_resent(g, api):
    from datetime import timedelta

    from app.security.ratelimit import login2fa_cooldown
    from app.utils.timeutil import utcnow
    go(g, api)
    first = _login_code()
    tok = AuthToken.query.filter_by(purpose="login_2fa").one()
    tok.expires_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    assert api.post("/api/auth/login/verify", {"code": first}).get_json()["code"] == "code_expired"
    assert api.post("/api/auth/login/resend", {}).status_code == 429                    # 60 s entre deux envois
    login2fa_cooldown.clear()
    assert api.post("/api/auth/login/resend", {}).status_code == 200
    assert api.post("/api/auth/login/verify", {"code": _login_code()}).status_code == 200


def test_google_logout_then_new_login_needs_new_code(g, api):
    from app.security.ratelimit import login2fa_cooldown
    go(g, api)
    api.post("/api/auth/login/verify", {"code": _login_code()})
    assert _me(api)
    api.post("/api/auth/logout")
    assert _me(api) is None
    login2fa_cooldown.clear()
    r = go(g, api)                                                                      # même compte (identifié par « sub »)
    assert loc(r).endswith("#2fa") and _me(api) is None
    assert User.query.filter_by(email=GMAIL).count() == 1
    assert api.post("/api/auth/login/verify", {"code": _login_code()}).status_code == 200


def test_login_identified_by_sub_even_if_google_email_changes(g, api):
    from app.security.ratelimit import login2fa_cooldown
    go(g, api)
    api.post("/api/auth/login/verify", {"code": _login_code()})
    api.post("/api/auth/logout")
    login2fa_cooldown.clear()
    r = go(g, api, email="nouvelle.adresse@gmail.com")
    assert loc(r).endswith("#2fa") and User.query.count() == 1                          # pas de second compte
    assert api.get("/api/auth/login/status").get_json()["email"] == GMAIL               # le compte reste celui du « sub »


# ---------------------------------------------------------------- comptes locaux : aucune fusion automatique
def test_existing_local_account_is_never_merged_by_email(g, app):
    local = Api(app.test_client())
    local.register(name="Ali Local", email=GMAIL)
    before = User.query.filter_by(email=GMAIL).one()
    hash_before, role_before, sv_before = before.pass_hash, before.role_id, before.session_version
    local.post("/api/auth/logout")
    other = Api(app.test_client())
    n = len(mails_to(GMAIL))
    r = go(g, other)
    assert "auth_error=account_exists" in loc(r)
    u = User.query.filter_by(email=GMAIL).one()
    assert Identity.query.count() == 0                                                  # aucune association créée
    assert u.pass_hash == hash_before and u.role_id == role_before and u.session_version == sv_before
    assert u.provider == "email" and _me(other) is None and len(mails_to(GMAIL)) == n   # pas de code, pas de session
    # le mot de passe local fonctionne toujours
    assert Api(app.test_client()).login(GMAIL, LOGIN_PW).status_code == 200


def test_admin_account_cannot_be_taken_over_by_google_email(g, app):
    admin = Api(app.test_client())
    admin.register_admin(email=GMAIL)
    admin.post("/api/auth/logout")
    r = go(g, Api(app.test_client()))
    assert "account_exists" in loc(r) and Identity.query.count() == 0
    assert User.query.filter_by(email=GMAIL).one().is_admin


def test_link_google_from_authenticated_session_then_google_login(g, app):
    from app.security.ratelimit import login2fa_cooldown
    local = Api(app.test_client())
    local.register(name="Ali Local", email="ali@test.dj")
    url = begin(local, "/auth/google/link")
    r = finish(g, local, url)                                                           # Google : compte ali.google@gmail.com
    assert "google_link=ok" in loc(r)
    me = User.query.filter_by(email="ali@test.dj").one()
    assert Identity.query.filter_by(provider="google", subject=SUB, user_id=me.id).count() == 1
    assert _me(local)["email"] == "ali@test.dj"                                         # la session locale est conservée
    assert User.query.filter_by(email=GMAIL).count() == 0                               # pas de second compte
    local.post("/api/auth/logout")
    login2fa_cooldown.clear()
    r = go(g, local)                                                                    # connexion Google : compte local + 2FA
    assert loc(r).endswith("#2fa")
    assert local.get("/api/auth/login/status").get_json()["email"] == "ali@test.dj"
    assert local.post("/api/auth/login/verify", {"code": mail_code(mails_to("ali@test.dj")[-1])}).status_code == 200


def test_link_requires_full_session(g, api):
    r = api.c.get("/auth/google/link")
    assert r.status_code == 302 and "session_expired" in loc(r)
    go(g, api)                                                                          # session 2FA en attente : pas suffisante
    r = api.c.get("/auth/google/link")
    assert "session_expired" in loc(r)


def test_google_account_already_linked_to_someone_else_refused(g, app):
    first = Api(app.test_client())
    go(g, first)
    first.post("/api/auth/login/verify", {"code": _login_code()})
    other = Api(app.test_client())
    other.register(name="Autre Local", email="autre@test.dj")
    r = finish(g, other, begin(other, "/auth/google/link"))
    assert "already_used" in loc(r)
    assert Identity.query.filter_by(subject=SUB).one().user.email == GMAIL


# ---------------------------------------------------------------- jetons et réponses invalides
def _rejected(g, api, r, error, users_before=0):
    assert r.status_code == 302 and f"auth_error={error}" in loc(r), loc(r)
    assert _me(api) is None and api.get("/api/auth/login/status").get_json()["pending"] is False
    assert User.query.count() == users_before and Identity.query.count() == 0 and mails_to(GMAIL) == []


def test_id_token_signed_with_unknown_key_refused(g, api):
    forged = RSAKey.generate_key(2048, parameters={"kid": "test-key"})                  # même kid, autre clé
    _rejected(g, api, go(g, api, key=forged), "oauth_failed")


def test_id_token_wrong_audience_refused(g, api):
    _rejected(g, api, go(g, api, aud="autre-client.apps.googleusercontent.com"), "oauth_failed")


def test_id_token_wrong_issuer_refused(g, api):
    _rejected(g, api, go(g, api, iss="https://evil.example.com"), "oauth_failed")


def test_id_token_expired_refused(g, api):
    _rejected(g, api, go(g, api, exp=int(time.time()) - 3600, iat=int(time.time()) - 7200), "oauth_failed")


def test_id_token_wrong_nonce_refused(g, api):
    _rejected(g, api, go(g, api, nonce="nonce-rejoue-d-une-autre-session"), "oauth_failed")


def test_unverified_google_email_refused(g, api):
    _rejected(g, api, go(g, api, email_verified=False), "google_email_unverified")
    _rejected(g, Api(api.c), go(g, api, email_verified=None), "google_email_unverified")


def test_missing_subject_or_email_refused(g, api):
    _rejected(g, api, go(g, api, sub=None), "oauth_failed")
    _rejected(g, api, go(g, api, email="pas-un-email"), "oauth_failed")


def test_forged_state_refused(g, api):
    url = begin(api)
    _rejected(g, api, finish(g, api, url, state="etat-forge-par-un-attaquant"), "oauth_state")


def test_state_cannot_be_replayed(g, api):
    url = begin(api)
    qs = parse_qs(urlparse(url).query)
    first = finish(g, api, url)
    assert loc(first).endswith("#2fa")
    api.post("/api/auth/login/cancel", {})
    again = finish(g, api, url, state=qs["state"][0])                                   # même state rejoué
    assert "auth_error=oauth_state" in loc(again) and _me(api) is None


def test_callback_without_login_start_refused(g, api):
    r = api.c.get("/auth/google/callback", query_string={"code": "x", "state": "y"})
    assert "auth_error=" in loc(r) and _me(api) is None and User.query.count() == 0


def test_user_denies_consent(g, api):
    begin(api)
    r = api.c.get("/auth/google/callback", query_string={"error": "access_denied"})
    assert "auth_error=access_denied" in loc(r) and User.query.count() == 0 and _me(api) is None


def test_google_error_response(g, api):
    begin(api)
    r = api.c.get("/auth/google/callback", query_string={"error": "server_error"})
    assert "auth_error=oauth_failed" in loc(r)


def test_token_exchange_failure_is_handled(g, api):
    from authlib.integrations.base_client.errors import OAuthError
    url = begin(api)

    def boom(**kw):
        raise OAuthError(error="invalid_grant", description="Bad Request")
    g.monkeypatch.setattr(g.client, "fetch_access_token", boom)
    r = api.c.get("/auth/google/callback", query_string={"code": "x", "state": parse_qs(urlparse(url).query)["state"][0]})
    assert "auth_error=oauth_failed" in loc(r) and User.query.count() == 0


# ---------------------------------------------------------------- règles de compte
def test_disabled_account_refused_after_google(g, app, api):
    from app.security.ratelimit import login2fa_cooldown
    go(g, api)
    api.post("/api/auth/login/verify", {"code": _login_code()})
    api.post("/api/auth/logout")
    User.query.filter_by(email=GMAIL).one().is_active = False
    db.session.commit()
    n = len(mails_to(GMAIL))
    login2fa_cooldown.clear()
    r = go(g, api)
    assert "auth_error=account_disabled" in loc(r) and len(mails_to(GMAIL)) == n and _me(api) is None


def test_registration_closed_blocks_new_google_accounts(g, api):
    from app.models import AppSetting
    db.session.add(AppSetting(key="allow_registration", value="false"))     # valeur encodée en JSON
    db.session.commit()
    r = go(g, api)
    assert "auth_error=registration_closed" in loc(r) and User.query.count() == 0


def test_google_claims_cannot_grant_admin(g, api):
    r = go(g, api, role="admin", roles=["admin"], is_admin=True, hd="ecosentinelle.dj")
    assert loc(r).endswith("#2fa")
    assert User.query.filter_by(email=GMAIL).one().role.code == "user"


def test_google_only_account_has_no_usable_password(g, api, app):
    go(g, api)
    u = User.query.filter_by(email=GMAIL).one()
    assert u.to_json()["has_password"] is False
    anon = Api(app.test_client())
    for pw in ("", "password", LOGIN_PW):
        assert anon.post("/api/auth/login", {"email": GMAIL, "password": pw}).status_code == 401


def test_smtp_failure_after_google_gives_no_session(g, app, api):
    import smtplib

    def refuse(cfg, msg):
        raise smtplib.SMTPServerDisconnected("down")
    app.extensions["mail_sender"] = refuse
    r = go(g, api)
    assert "auth_error=mfa_unavailable" in loc(r) and _me(api) is None
    assert api.get("/api/auth/login/status").get_json()["pending"] is False


def test_both_methods_independent_same_permissions(g, app):
    """Méthode A (mot de passe + 2FA) et méthode B (Google + 2FA) mènent au même système de session et de droits."""
    a = Api(app.test_client())
    a.register(name="Chef Local", email="chef@test.dj")
    me_a = _me(a)
    b = Api(app.test_client())
    go(g, b)
    b.post("/api/auth/login/verify", {"code": _login_code()})
    me_b = _me(b)
    assert me_a["role"] == me_b["role"] == "Utilisateur" and me_a["permissions"] == me_b["permissions"]
    assert a.get("/api/users").status_code == b.get("/api/users").status_code == 403


def test_no_secrets_codes_or_tokens_in_logs(g, api, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    url = begin(api)
    r = finish(g, api, url)
    code = _login_code()
    api.post("/api/auth/login/verify", {"code": "000000" if code != "000000" else "111111"})
    api.post("/api/auth/login/verify", {"code": code})
    finish(g, Api(api.c), begin(api), key=RSAKey.generate_key(2048, parameters={"kid": "test-key"}))   # jeton forgé
    qs = parse_qs(urlparse(url).query)
    for secret in (SECRET, code, "at-test", qs["state"][0], qs["nonce"][0], qs["code_challenge"][0], "code-de-test"):
        assert secret not in caplog.text, secret
    assert "eyJ" not in caplog.text                                                     # aucun jeton JWT
