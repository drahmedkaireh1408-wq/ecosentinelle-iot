"""En-têtes de sécurité. La CSP autorise exactement les ressources externes utilisées par le frontend :
Chart.js (jsDelivr), Leaflet (unpkg), police Inter (Google Fonts), tuiles et recherche OpenStreetMap."""
import base64
import hashlib
import re

from flask import request


def _inline_script_hashes(frontend_dir):
    out = []
    for f in ("index.html", "dashboard.html"):
        try:
            html = (frontend_dir / f).read_text(encoding="utf-8")
        except OSError:
            continue
        for m in re.finditer(r"<script>(.*?)</script>", html, re.S):
            out.append("'sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode() + "'")
    return " ".join(out)


def build_csp(frontend_dir):
    return (
        "default-src 'self'; "
        f"script-src 'self' https://cdn.jsdelivr.net https://unpkg.com {_inline_script_hashes(frontend_dir)}; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://unpkg.com; "
        "font-src https://fonts.gstatic.com; "
        "img-src 'self' data: blob: https:; "
        "connect-src 'self' https://nominatim.openstreetmap.org; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )


def init_headers(app, protected_paths):
    csp = build_csp(app.config["FRONTEND_DIR"])

    @app.after_request
    def secure_headers(r):
        r.headers["Content-Security-Policy"] = csp
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if app.config["IS_HTTPS"]:
            r.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/api/") or request.path in protected_paths:
            r.headers["Cache-Control"] = "no-store"
        return r
