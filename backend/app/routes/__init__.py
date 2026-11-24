"""Enregistrement des blueprints et garde « base de données non configurée »."""
from flask import jsonify, request

from . import admin, auth, frontend, health, measures, monitoring, oauth, settings, users

# Points d'accès utilisables sans base : la page de connexion peut se charger avant la configuration MySQL
NO_DB_ENDPOINTS = {"health.health", "auth.csrf", "auth.me", "auth.providers", "auth.logout"}


def register_blueprints(app):
    for module in (auth, users, oauth, measures, monitoring, admin, settings, health, frontend):
        app.register_blueprint(module.bp)
    oauth.setup_oauth(app)

    @app.before_request
    def require_database():
        if app.config["DB_CONFIGURED"] or request.endpoint in NO_DB_ENDPOINTS:
            return None
        if request.path.startswith("/api/") or request.path.startswith("/auth/"):
            return jsonify(error="Base de données non configurée."), 503
        return None
