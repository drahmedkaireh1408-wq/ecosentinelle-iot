"""RBAC : chaque opération sensible est vérifiée côté serveur (401 anonyme, 403 sans permission)."""
import pytest

from app.extensions import db
from app.models import User
from app.models.role import ADMIN
from app.services import roles
from tests.conftest import Api

# (méthode, URL, corps) : opérations réservées à l'administrateur
ADMIN_ROUTES = [
    ("get", "/api/users", None),
    ("post", "/api/users", {"name": "Ali Test", "email": "ali@test.dj"}),
    ("patch", "/api/users/u0000000000000000", {"active": False}),
    ("delete", "/api/users/u0000000000000000", None),
    ("post", "/api/stations", {"id": "ESP32-09", "name": "Station"}),
    ("patch", "/api/stations/ESP32-09", {"name": "X"}),
    ("delete", "/api/stations/ESP32-09", None),
    ("post", "/api/stations/ESP32-09/sensors", {"metric": "temp", "model": "DHT22", "name": "T"}),
    ("patch", "/api/sensors/1", {"model": "X"}),
    ("delete", "/api/sensors/1", None),
    ("put", "/api/thresholds", {"temp": {"max": 30}}),
    ("delete", "/api/alerts/1", None),
    ("get", "/api/settings", None),
    ("put", "/api/settings", {"alert_repeat_minutes": 5}),
]
# opérations de l'utilisateur normal (consultation, son propre profil)
USER_ROUTES = ["/api/current", "/api/history?range=24h", "/api/sensors", "/api/stations", "/api/thresholds",
               "/api/alerts", "/api/notifications", "/api/forecast"]


def _call(api, method, url, body):
    if method == "get":
        return api.get(url)
    if method == "delete":
        return api.delete(url)
    return api._send(method, url, body)


def _admin(api, email="amina@test.dj"):
    api.register_admin(email=email)
    return api


def _user(app, email="ali@test.dj"):
    other = Api(app.test_client())
    other.register(name="Ali Test", email=email)
    return other


@pytest.mark.parametrize("method,url,body", ADMIN_ROUTES)
def test_admin_route_anonymous_401_user_403(app, client, method, url, body):
    anon = Api(client)
    assert _call(anon, method, url, body).status_code == 401, "anonyme"
    user = _user(app)
    assert _call(user, method, url, body).status_code == 403, "utilisateur normal"


@pytest.mark.parametrize("method,url,body", ADMIN_ROUTES)
def test_admin_route_allowed_for_admin(api, method, url, body):
    _admin(api)
    assert _call(api, method, url, body).status_code not in (401, 403)


def test_user_routes_and_own_profile(app):
    user = _user(app)
    for url in USER_ROUTES:
        assert user.get(url).status_code == 200, url
    assert user.get("/dashboard.html").status_code == 200
    assert user.patch("/api/auth/profile", {"name": "Ali Modifié"}).status_code == 200


def test_user_cannot_change_own_role_by_api(app):
    user = _user(app)
    me = user.get("/api/auth/me").get_json()["user"]
    # ni par la route d'administration…
    assert user.patch(f"/api/users/{me['id']}", {"role": "Administrateur"}).status_code == 403
    # …ni en glissant le rôle dans son profil (champ ignoré)
    r = user.patch("/api/auth/profile", {"name": "Ali Test", "role": "Administrateur", "role_id": 1, "permissions": ["users.manage"]})
    assert r.status_code == 200 and r.get_json()["user"]["role"] == "Utilisateur"
    assert User.query.filter_by(email="ali@test.dj").one().role.code == "user"
    assert user.get("/api/users").status_code == 403


def test_admin_cannot_change_own_role_or_disable_self(api):
    me = _admin(api).get("/api/auth/me").get_json()["user"]
    r = api.patch(f"/api/users/{me['id']}", {"role": "Utilisateur"})
    assert r.status_code == 403 and r.get_json()["code"] == "self_role"
    r = api.patch(f"/api/users/{me['id']}", {"active": False})
    assert r.status_code == 403 and r.get_json()["code"] == "self_disable"


def test_deactivate_blocks_login_and_closes_sessions(app, api):
    _admin(api)
    user = _user(app)
    uid = user.get("/api/auth/me").get_json()["user"]["id"]
    r = api.patch(f"/api/users/{uid}", {"active": False})
    assert r.status_code == 200 and r.get_json()["user"]["active"] is False
    assert user.get("/api/auth/me").get_json()["user"] is None              # session ouverte fermée
    assert user.get("/api/current").status_code == 401
    r = user.login_with({"email": "ali@test.dj", "password": "MotDePasse#2026"})
    assert r.status_code == 403 and r.get_json()["code"] == "account_disabled"
    bad = user.post("/api/auth/login", {"email": "ali@test.dj", "password": "faux-mot-de-passe"})
    assert bad.status_code == 401                                          # état révélé seulement au bon mot de passe
    assert api.patch(f"/api/users/{uid}", {"active": True}).get_json()["user"]["active"] is True
    assert user.login_with({"email": "ali@test.dj", "password": "MotDePasse#2026"}).status_code == 200


def _two_admins(app, api):
    """Administrateur A (api) + B (promu), tous deux actifs."""
    _admin(api)
    b = _user(app, "chef2@test.dj")
    bid = b.get("/api/auth/me").get_json()["user"]["id"]
    assert api.patch(f"/api/users/{bid}", {"role": "Administrateur"}).status_code == 200
    a = User.query.filter_by(email="amina@test.dj").one()
    return a, User.query.get(bid), b


def test_admin_can_manage_other_admin_while_two_are_active(app, api):
    a, b_user, b = _two_admins(app, api)
    # avec deux administrateurs actifs, B peut rétrograder puis rétablir A
    assert b.patch(f"/api/users/{a.id}", {"role": "Utilisateur"}).status_code == 200
    assert api.get("/api/users").status_code == 403                  # A n'a plus la permission users.manage
    assert b.patch(f"/api/users/{a.id}", {"role": "Administrateur"}).status_code == 200
    assert api.get("/api/users").status_code == 200


def test_last_active_admin_cannot_be_removed(app, api):
    from app.services import users as svc
    from app.utils.errors import ApiError
    a, b_user, b = _two_admins(app, api)
    assert api.patch(f"/api/users/{b_user.id}", {"active": False}).status_code == 200   # A reste admin actif
    assert svc.count_admins() == 1                                   # un admin DÉSACTIVÉ ne compte pas
    # B désactivé ne peut plus agir ; et aucune opération ne peut retirer A, dernier admin actif
    assert b.patch(f"/api/users/{a.id}", {"active": False}).status_code == 401
    for op in (lambda: svc.set_active(a.id, False, b_user), lambda: svc.change_role(a.id, "Utilisateur", b_user),
               lambda: svc.delete_user(a.id, b_user)):
        with pytest.raises(ApiError) as e:
            op()
        assert e.value.code == "last_admin"
    db.session.rollback()
    # B réactivé : de nouveau deux admins actifs -> B peut désactiver A, mais plus l'inverse ensuite
    assert api.patch(f"/api/users/{b_user.id}", {"active": True}).status_code == 200
    b.login_with({"email": "chef2@test.dj", "password": "MotDePasse#2026"})
    assert b.patch(f"/api/users/{a.id}", {"active": False}).status_code == 200
    r = b.delete(f"/api/users/{b_user.id}")
    assert r.status_code == 400                                      # sa propre suppression reste interdite
    assert User.query.get(a.id).role.code == ADMIN and svc.count_admins() == 1


def test_new_accounts_are_regular_users(api):
    r = api.register()
    assert r.get_json()["user"]["role"] == "Utilisateur"
    assert "users.manage" not in r.get_json()["user"]["permissions"]


# ---------------------------------------------------------------- paramètres de l'application
def test_settings_crud_and_validation(api):
    _admin(api)
    s = api.get("/api/settings").get_json()
    assert set(s) == {"allow_registration", "sensor_online_max_age", "alert_repeat_minutes", "alert_email_level"}
    assert s["allow_registration"]["value"] is True and s["sensor_online_max_age"]["value"] == 120
    r = api._send("put", "/api/settings", {"alert_repeat_minutes": 5, "sensor_online_max_age": 300})
    assert r.status_code == 200 and r.get_json()["alert_repeat_minutes"]["value"] == 5
    assert r.get_json()["alert_repeat_minutes"]["updatedBy"]
    for bad in ({"alert_repeat_minutes": 0}, {"sensor_online_max_age": "300"}, {"inconnu": 1}, {"allow_registration": "oui"}, {}):
        assert api._send("put", "/api/settings", bad).status_code == 400, bad


def test_registration_can_be_closed(app, api):
    _admin(api)
    api._send("put", "/api/settings", {"allow_registration": False})
    r = Api(app.test_client()).post("/api/auth/register", {"name": "Nouveau", "email": "n@test.dj", "password": "MotDePasse#2026"})
    assert r.status_code == 403 and r.get_json()["code"] == "registration_closed"
    assert User.query.filter_by(email="n@test.dj").count() == 0


def test_sensor_online_delay_setting_applies(api, device):
    from datetime import timedelta
    from app.utils.timeutil import utcnow
    _admin(api)
    device.last_seen = utcnow() - timedelta(minutes=3)
    db.session.commit()
    assert {s["status"] for s in api.get("/api/sensors").get_json()} == {"offline"}   # défaut : 120 s
    api._send("put", "/api/settings", {"sensor_online_max_age": 600})
    assert {s["status"] for s in api.get("/api/sensors").get_json()} == {"online"}
