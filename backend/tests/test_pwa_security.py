"""PWA (manifest, service worker, icônes) et audit du contrôle d'accès de TOUTES les routes /api."""
import json
import re
from pathlib import Path

import pytest

from tests.conftest import Api

FRONT = Path(__file__).resolve().parents[2]

# Routes volontairement accessibles sans session (authentification, santé, réception des modules par clé)
PUBLIC = {"/api/health", "/api/auth/csrf", "/api/auth/me", "/api/auth/providers", "/api/auth/register",
          "/api/auth/resend-code", "/api/auth/resend-verification", "/api/auth/verify-code", "/api/auth/verify-email",
          "/api/auth/login", "/api/auth/login/status", "/api/auth/login/cancel", "/api/auth/logout",
          "/api/auth/forgot-password", "/api/auth/reset-password/status", "/api/auth/reset-password",
          "/api/auth/login/verify", "/api/auth/login/resend"}   # ces deux dernières exigent un défi 2FA en cours


def _api_routes(app):
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/"):
            continue
        path = re.sub(r"<(?:int:)?[^>]+>", "1", rule.rule)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            yield rule.rule, path, method


def test_every_private_api_route_rejects_anonymous(app, client):
    anon = Api(client)                      # jeton CSRF valide : c'est bien la permission qui doit refuser
    checked = 0
    for rule, path, method in _api_routes(app):
        if rule in PUBLIC:
            continue
        r = anon._send(method.lower(), path, json={}) if method != "GET" else anon.get(path)
        assert r.status_code in (401, 403), f"{method} {rule} accessible sans session : {r.status_code}"
        checked += 1
    assert checked >= 25


def test_normal_user_cannot_reach_admin_routes(app):
    user = Api(app.test_client())
    user.register(email="ali@test.dj")
    for method, path in (("post", "/api/stations"), ("put", "/api/thresholds"), ("put", "/api/settings"),
                         ("post", "/api/alerts/1/ack"), ("post", "/api/alerts/1/resolve"), ("delete", "/api/alerts/1"),
                         ("get", "/api/users"), ("get", "/api/settings")):
        r = user.get(path) if method == "get" else user._send(method, path, json={})
        assert r.status_code == 403, (method, path, r.status_code)


def test_manifest_and_icons(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.mimetype == "application/manifest+json"
    m = json.loads(r.get_data(as_text=True))
    assert m["display"] == "standalone" and m["start_url"] == "/" and m["scope"] == "/"
    sizes = {i["sizes"] for i in m["icons"]}
    assert {"192x192", "512x512"} <= sizes and any(i.get("purpose") == "maskable" for i in m["icons"])
    for icon in m["icons"]:
        png = client.get(icon["src"])
        assert png.status_code == 200 and png.data[:8] == b"\x89PNG\r\n\x1a\n", icon["src"]
        w, h = int.from_bytes(png.data[16:20], "big"), int.from_bytes(png.data[20:24], "big")
        assert f"{w}x{h}" == icon["sizes"]


def test_service_worker_served_and_never_caches_private_data(client):
    r = client.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.mimetype and r.headers["Cache-Control"] == "no-cache"
    sw = r.get_data(as_text=True)
    assert "startsWith('/api/')" in sw and "startsWith('/auth/')" in sw and "no-store" in sw
    for protected in ("dashboard.html", "dashboard.js", "data.js", "api.js"):   # jamais pré-chargés
        assert protected not in sw.split("const SHELL")[1].split("];")[0]
    assert client.get("/js/pwa.js").status_code == 200


@pytest.mark.parametrize("page", ["index.html", "dashboard.html"])
def test_pages_declare_manifest_and_register_sw(page):
    html = (FRONT / page).read_text(encoding="utf-8")
    assert '<link rel="manifest" href="/manifest.webmanifest">' in html and 'src="js/pwa.js"' in html


def test_dashboard_static_contract_for_seven_metrics():
    html = (FRONT / "dashboard.html").read_text(encoding="utf-8")
    for needle in ('value="30j"', 'id="chPress"', 'id="chUpdated"', 'data-set="windMax"', 'data-set="pressMin"',
                   'data-set="pressMax"', 'data-set="rainMax"', 'id="asEmail"', 'data-f="open"', 'data-f="resolved"'):
        assert needle in html, needle
    cards = (FRONT / "js" / "env-cards.js").read_text(encoding="utf-8")
    assert "key: 'press'" in cards
