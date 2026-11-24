"""Démarrage, configuration, en-têtes de sécurité, frontend servi."""
from app import create_app


def test_app_starts_in_testing_mode(app):
    assert app.config["TESTING"] is True
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    assert uri == "sqlite://" or uri.split("?")[0].endswith("_test")   # jamais la base de l'application


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.get_json() == {"status": "ok", "app": "ÉcoSentinelle IoT", "database": "ok", "mail": "configure",
                            "scheduler": False}


def test_security_headers(client):
    r = client.get("/api/health")
    csp = r.headers["Content-Security-Policy"]
    for host in ("https://cdn.jsdelivr.net", "https://unpkg.com", "https://nominatim.openstreetmap.org"):
        assert host in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "no-store"


def test_frontend_served_and_dashboard_protected(client):
    assert client.get("/index.html").status_code == 200
    assert client.get("/js/auth.js").status_code == 200
    r = client.get("/dashboard.html")
    assert r.status_code == 302 and r.headers["Location"].endswith("/index.html")
    assert client.get("/js/dashboard.js").status_code == 401
    assert client.get("/server/app.py").status_code == 404      # hors des dossiers autorisés
    assert client.get("/backend/.env.example").status_code == 404


def test_unknown_api_route_is_json(client):
    r = client.get("/api/nexiste-pas")
    assert r.status_code == 404 and r.get_json() == {"error": "Introuvable."}


def test_without_database_config_data_routes_return_503(monkeypatch):
    for k in ("DATABASE_URL", "DB_NAME"):
        monkeypatch.delenv(k, raising=False)
    app = create_app("development")
    c = app.test_client()
    assert app.config["DB_CONFIGURED"] is False
    assert c.get("/api/health").get_json()["database"] == "non_configuree"
    assert c.get("/api/auth/me").get_json()["user"] is None   # la page de connexion se charge
    assert c.get("/api/current").status_code == 503
    assert c.get("/index.html").status_code == 200
