"""Authentification : contrat de js/auth.js."""


def test_csrf_required_for_writes(client):
    r = client.post("/api/auth/login", json={"email": "a@b.dj", "password": "x"})
    assert r.status_code == 403 and r.get_json()["csrf"] is True


def test_foreign_origin_rejected(api):
    r = api.post("/api/auth/login", {"email": "a@b.dj", "password": "x"}, headers={"Origin": "https://pirate.example"})
    assert r.status_code == 403


def test_register_first_user_is_regular_user_after_verification(api):
    r = api.register()                       # inscription -> vérification par e-mail -> connexion
    assert r.status_code == 200
    u = r.get_json()["user"]
    assert u["role"] == "Utilisateur" and u["has_password"] is True and isinstance(u["created"], int)
    assert u["emailVerified"] is True
    assert "users.manage" not in u["permissions"] and "dashboard.view" in u["permissions"]
    assert api.get("/api/auth/me").get_json()["user"]["email"] == "amina@test.dj"


def test_register_cannot_choose_admin_role(api):
    from app.models import User
    r = api.post("/api/auth/register", {"name": "Pirate Test", "email": "p@test.dj", "password": "MotDePasse#2026",
                                        "role": "Administrateur", "role_id": 1})
    assert r.status_code == 202
    assert User.query.filter_by(email="p@test.dj").one().role.label == "Utilisateur"


def test_second_user_is_regular_and_duplicate_email_not_revealed(api, client, app):
    from app.models import User
    from tests.conftest import mails_to
    api.register()
    api.post("/api/auth/logout")
    r = api.register(name="Ali Test", email="ali@test.dj")
    assert r.get_json()["user"]["role"] == "Utilisateur"
    api.post("/api/auth/logout")
    from app.security.ratelimit import code_cooldown
    code_cooldown.clear()                                        # une minute plus tard
    r = api.register(name="Autre", email="ALI@test.dj", login=False)
    # même réponse qu'une nouvelle adresse ; aucun second compte ; seul le propriétaire est prévenu par e-mail
    assert r.status_code == 202 and r.get_json() == {"ok": True, "email": "ali@test.dj", "expiresIn": 300}
    assert User.query.filter_by(email="ali@test.dj").count() == 1
    assert "Tentative d'inscription" in mails_to("ali@test.dj")[-1]["Subject"]
    assert User.query.filter_by(email="ali@test.dj").one().name == "Ali Test"     # rien n'est écrasé


def test_register_validation(api):
    r = api.register(password="court")
    assert r.status_code == 400 and r.get_json()["field"] == "password"
    r = api.register(email="pas-un-email")
    assert r.status_code == 400 and r.get_json()["field"] == "email"


def test_password_is_hashed(api, app):
    from app.models import User
    api.register()
    u = User.query.one()
    assert u.pass_hash and "MotDePasse#2026" not in u.pass_hash


def test_login_logout_and_bad_credentials(api):
    api.register()
    api.post("/api/auth/logout")
    assert api.get("/api/auth/me").get_json()["user"] is None
    r = api.post("/api/auth/login", {"email": "amina@test.dj", "password": "mauvais-mdp"})
    assert r.status_code == 401 and r.get_json()["error"] == "Adresse e-mail ou mot de passe incorrect."
    r = api.post("/api/auth/login", {"email": "inconnu@test.dj", "password": "mauvais-mdp"})
    assert r.status_code == 401
    r = api.login_with({"email": "amina@test.dj", "password": "MotDePasse#2026", "remember": True})
    assert r.status_code == 200 and r.get_json()["user"]["name"] == "Amina Test"


def test_login_rate_limited_after_5_failures(api):
    api.register()
    api.post("/api/auth/logout")
    for _ in range(5):
        api.post("/api/auth/login", {"email": "amina@test.dj", "password": "faux-faux"})
    r = api.post("/api/auth/login", {"email": "amina@test.dj", "password": "MotDePasse#2026"})
    assert r.status_code == 429


def test_profile_update(api):
    api.register()
    r = api.patch("/api/auth/profile", {"name": "Amina Nouvelle"})
    assert r.status_code == 200 and r.get_json()["user"]["name"] == "Amina Nouvelle"
    r = api.patch("/api/auth/profile", {"photo": "data:image/png;base64,AAAA"})
    assert r.status_code == 400  # signature de fichier invalide


def test_password_change_invalidates_other_sessions(app, api):
    api.register()
    other = app.test_client()
    from tests.conftest import Api
    other_api = Api(other)
    other_api.login_with({"email": "amina@test.dj", "password": "MotDePasse#2026"})
    assert other_api.get("/api/auth/me").get_json()["user"] is not None
    r = api.post("/api/auth/password", {"current": "MotDePasse#2026", "new": "Nouveau#2027"})
    assert r.status_code == 200
    assert api.get("/api/auth/me").get_json()["user"] is not None      # session courante conservée
    assert other_api.get("/api/auth/me").get_json()["user"] is None    # autre session invalidée


def test_providers_not_configured(client):
    assert client.get("/api/auth/providers").get_json() == {"google": False}
    # Google est désactivé temporairement : les routes OAuth ne sont pas accessibles publiquement
    for path in ("/auth/google/login", "/auth/google/callback?code=x&state=y", "/auth/google/link"):
        assert client.get(path).status_code == 404, path
    assert client.get("/auth/google/login", follow_redirects=False).headers.get("Location") is None
    assert client.get("/auth/microsoft/login").status_code == 404      # Microsoft et Facebook ne sont plus proposés