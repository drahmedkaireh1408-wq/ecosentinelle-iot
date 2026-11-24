"""État du serveur (supervision, démarrage sur Hetzner). La base n'est interrogée que si elle est configurée."""
from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from ..extensions import db

bp = Blueprint("health", __name__, url_prefix="/api")


@bp.get("/health")
def health():
    cfg = current_app.config
    if not cfg["DB_CONFIGURED"]:
        database = "non_configuree"
    else:
        try:
            db.session.execute(text("SELECT 1"))
            database = "ok"
        except Exception:
            database = "indisponible"
    from ..services.mail import missing_settings
    return jsonify(status="ok", app="ÉcoSentinelle IoT", database=database,
                   mail="configure" if not missing_settings() else "non_configure",  # jamais d'identifiant
                   scheduler=bool(current_app.extensions.get("scheduler")))
