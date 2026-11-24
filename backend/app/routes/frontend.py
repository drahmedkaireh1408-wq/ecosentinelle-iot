"""Sert le frontend (même origine que l'API : cookies SameSite, pas de CORS). Le frontend n'est pas modifié."""
from pathlib import Path

from flask import Blueprint, abort, current_app, redirect, send_from_directory

from ..security.sessions import current_user

bp = Blueprint("frontend", __name__)

PAGES = {"index.html", "dashboard.html", "manifest.webmanifest", "sw.js"}
# Types MIME absents du registre Windows / réponses à revalider à chaque fois (mise à jour du service worker)
MIMETYPES = {"manifest.webmanifest": "application/manifest+json", "sw.js": "text/javascript"}
NO_CACHE = {"sw.js", "manifest.webmanifest"}
ALLOWED_DIRS = {"css", "js", "assets"}
# Fichiers utilisés uniquement par le tableau de bord : refusés sans session
PROTECTED = {
    "/dashboard.html", "/css/dashboard.css", "/css/env.css",
    "/js/dashboard.js", "/js/data.js", "/js/api.js", "/js/env-data.js", "/js/env-cards.js",
    "/js/env-forecast.js", "/js/env-charts.js", "/js/notify.js",
}


@bp.get("/")
def home():
    return redirect("/dashboard.html" if current_user() else "/index.html")


@bp.get("/<path:p>")
def static_files(p):
    parts = Path(p).parts
    if p not in PAGES and (len(parts) < 2 or parts[0] not in ALLOWED_DIRS):
        abort(404)
    if "/" + p in PROTECTED:
        u = current_user()
        if not u or not u.has_permission("dashboard.view"):
            if p == "dashboard.html":
                return redirect("/index.html")
            abort(401)
    resp = send_from_directory(current_app.config["FRONTEND_DIR"], p, mimetype=MIMETYPES.get(p))
    if p in NO_CACHE:
        resp.headers["Cache-Control"] = "no-cache"
    return resp
