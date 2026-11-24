"""Protection CSRF : jeton de session + contrôle de l'en-tête Origin sur toutes les écritures de /api."""
import hmac
from urllib.parse import urlparse

from flask import jsonify, request, session

# Routes appelées par les modules ESP32 (authentifiés par leur clé, sans cookie de session)
CSRF_EXEMPT_ENDPOINTS = {"measures.ingest"}


def init_csrf(app):
    @app.before_request
    def csrf_protect():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE") or not request.path.startswith("/api/"):
            return None
        if request.endpoint in CSRF_EXEMPT_ENDPOINTS:
            return None
        if request.url_rule is None:
            # aucune route ne correspond (ex. faute dans l'URL) : aucune vue ne s'exécutera, Flask renvoie 404/405.
            # Sans ce cas, une URL erronée recevait un trompeur « Session expirée » (403) au lieu de l'erreur réelle.
            return None
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc != request.host:
            return jsonify(error="Requête refusée."), 403
        sent, expected = request.headers.get("X-CSRF-Token", ""), session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):
            return jsonify(error="Session expirée. Rechargez la page.", csrf=True), 403
        return None
