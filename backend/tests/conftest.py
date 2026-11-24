"""Fixtures : application de test sur SQLite en mémoire (aucune connexion à MySQL, aucun e-mail réel)."""
import re

import pytest
from flask import current_app

from app import create_app
from app.extensions import db
from app.models import Device, Sensor
from app.security.devices import hash_device_key
from app.services.roles import sync_reference_data

DEVICE_KEY = "cle-module-de-test"


@pytest.fixture
def app():
    app = create_app("testing")
    # Tests uniquement : identifiants fictifs + expéditeur remplacé par une boîte en mémoire (aucun e-mail réel)
    app.config.update(SMTP_USERNAME="expediteur@test.dj", SMTP_PASSWORD="non-utilise", MAIL_FROM="expediteur@test.dj")
    outbox = []
    app.extensions["mail_outbox"] = outbox
    app.extensions["mail_sender"] = lambda cfg, msg: outbox.append(msg)
    with app.app_context():
        db.create_all()
        sync_reference_data()  # rôles et permissions (en MySQL : insérés par la migration 0002)
        yield app
        db.session.remove()
        db.drop_all()   # les compteurs de limitation sont en base : ils disparaissent avec elle


def mails_to(email):
    return [m for m in current_app.extensions["mail_outbox"] if m["To"] == email]


def mail_code(msg):
    """Code à 6 chiffres contenu dans un e-mail de vérification."""
    m = re.search(r"\b(\d{6})\b", msg.get_body(("plain",)).get_content())
    return m.group(1) if m else None


def link_token(msg, kind):
    """Jeton contenu dans le lien d'un e-mail envoyé (#verify=… ou #reset=…)."""
    m = re.search(rf"#{kind}=([A-Za-z0-9_-]+)", msg.get_body(("plain",)).get_content())
    return m.group(1) if m else None


@pytest.fixture
def client(app):
    return app.test_client()


class Api:
    """Client qui gère le jeton CSRF comme js/auth.js."""

    def __init__(self, client):
        self.c = client
        self.csrf = client.get("/api/auth/csrf").get_json()["csrf"]

    def _send(self, method, url, json=None, headers=None):
        h = {"X-CSRF-Token": self.csrf, **(headers or {})}
        r = getattr(self.c, method)(url, json=json, headers=h)
        data = r.get_json(silent=True) or {}
        if r.status_code == 403 and isinstance(data, dict) and data.get("csrf") is True:
            # session expirée ou fermée : nouveau jeton puis nouvel essai (comme api() dans js/auth.js)
            self.csrf = self.c.get("/api/auth/csrf").get_json()["csrf"]
            h["X-CSRF-Token"] = self.csrf
            r = getattr(self.c, method)(url, json=json, headers=h)
            data = r.get_json(silent=True) or {}
        if isinstance(data, dict) and isinstance(data.get("csrf"), str):
            self.csrf = data["csrf"]
        return r

    def get(self, url):
        return self.c.get(url)

    def post(self, url, json=None, **kw):
        return self._send("post", url, json, **kw)

    def patch(self, url, json=None):
        return self._send("patch", url, json)

    def delete(self, url):
        return self._send("delete", url)

    def register(self, name="Amina Test", email="amina@test.dj", password="MotDePasse#2026", login=True, **extra):
        """Parcours réel : inscription -> code à 6 chiffres reçu par e-mail -> vérification -> connexion.
        Retourne la réponse d'inscription si elle échoue (ou si login=False), sinon celle de la connexion."""
        r = self.post("/api/auth/register", {"name": name, "email": email, "password": password, **extra})
        if r.status_code != 202 or not login:
            return r
        code = mail_code(mails_to(email.lower())[-1])
        assert self.post("/api/auth/verify-code", {"email": email, "code": code}).status_code == 200
        return self.login(email, password)

    def login_with(self, body):
        return self.login(body["email"], body["password"], **{k: v for k, v in body.items() if k not in ("email", "password")})

    def login(self, email, password, **extra):
        """Connexion complète avec 2FA : mot de passe -> code reçu par e-mail -> validation.
        Retourne la réponse de validation, ou celle du mot de passe si elle n'ouvre pas l'étape 2FA."""
        from app.security.ratelimit import login2fa_cooldown
        login2fa_cooldown.clear()   # « une minute plus tard » : les tests de délai utilisent des appels directs
        r = self.post("/api/auth/login", {"email": email, "password": password, **extra})
        if r.status_code != 202:
            return r
        return self.post("/api/auth/login/verify", {"code": mail_code(mails_to(email.lower())[-1])})

    def register_admin(self, email="amina@test.dj"):
        """Inscription normale, puis promotion côté serveur (comme « flask admin promote »)."""
        from app.models.role import ADMIN
        from app.services import roles, users
        r = self.register(email=email)
        u = users.by_email(email)
        u.role = roles.get_role(ADMIN)
        db.session.commit()
        return r


@pytest.fixture
def api(client):
    return Api(client)


@pytest.fixture
def device(app):
    d = Device(id="ESP32-01", name="Station test", key_hash=hash_device_key(DEVICE_KEY))
    d.sensors.append(Sensor(metric="temp", model="DHT22", name="Capteur température"))
    d.sensors.append(Sensor(metric="hum", model="DHT22", name="Capteur humidité"))
    db.session.add(d)
    db.session.commit()
    return d


@pytest.fixture
def device_headers():
    return {"X-Device-Id": "ESP32-01", "X-Device-Key": DEVICE_KEY}
