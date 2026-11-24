"""
ÉcoSentinelle IoT – Backend d'authentification (Flask + SQLite).

* Sert aussi le front-end (même origine => cookies SameSite, pas de CORS).
* Comptes e-mail/mot de passe (hash scrypt via Werkzeug) et OAuth/OIDC Google, Microsoft, Facebook.
* Aucun secret dans le navigateur : tout vient de variables d'environnement (voir .env.example).

Lancement : voir server/README.md
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlparse

from authlib.integrations.flask_client import OAuth
from dotenv import load_dotenv
from flask import Flask, abort, g, jsonify, redirect, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
load_dotenv(HERE / ".env")

DATA_DIR = Path(os.environ.get("DATA_DIR", HERE / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "ecosentinelle.db"
BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000").rstrip("/")
IS_HTTPS = BASE_URL.startswith("https://")

SESSION_REMEMBER = 30 * 24 * 3600   # « Rester connecté »
SESSION_DEFAULT = 12 * 3600         # session de navigateur, plafonnée côté serveur
MAX_PHOTO_B64 = 400_000             # ~300 Ko d'image

app = Flask(__name__, static_folder=None)


def _secret_key():
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    # Pas de clé fournie : en générer une, stockée hors du dossier public.
    f = DATA_DIR / ".secret_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        try:
            f.chmod(0o600)
        except OSError:
            pass
    return f.read_text().strip()


app.config.update(
    SECRET_KEY=_secret_key(),
    SESSION_COOKIE_NAME="ecosentinelle_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=IS_HTTPS,
    SESSION_COOKIE_SAMESITE="Lax",  # Lax est requis pour le retour des fournisseurs OAuth
    PERMANENT_SESSION_LIFETIME=SESSION_REMEMBER,
    MAX_CONTENT_LENGTH=1024 * 1024,
)

# --------------------------------------------------------------------------- base de données
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  pass_hash TEXT,
  role TEXT NOT NULL DEFAULT 'Utilisateur',
  provider TEXT NOT NULL DEFAULT 'email',
  photo TEXT,
  provider_photo TEXT,
  sv INTEGER NOT NULL DEFAULT 0,
  created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS identities (
  provider TEXT NOT NULL,
  subject TEXT NOT NULL,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  PRIMARY KEY (provider, subject)
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


with sqlite3.connect(DB_PATH) as _c:
    _c.executescript(SCHEMA)

# --------------------------------------------------------------------------- validation
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
PHOTO_RE = re.compile(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)$")
MAGIC = {"jpeg": b"\xff\xd8\xff", "png": b"\x89PNG\r\n\x1a\n", "webp": b"RIFF"}


class ApiError(Exception):
    def __init__(self, msg, status=400, field=None):
        self.msg, self.status, self.field = msg, status, field


def clean_name(v):
    v = re.sub(r"\s+", " ", str(v or "")).strip()
    if not 2 <= len(v) <= 80 or re.search(r"[\x00-\x1f<>]", v):
        raise ApiError("Entrez un nom valide (2 à 80 caractères).", field="name")
    return v


def clean_email(v):
    v = str(v or "").strip().lower()
    if len(v) > 254 or not EMAIL_RE.match(v):
        raise ApiError("Veuillez saisir une adresse e-mail valide.", field="email")
    return v


def check_password(v):
    v = v if isinstance(v, str) else ""
    if not 8 <= len(v) <= 128:
        raise ApiError("Le mot de passe doit contenir entre 8 et 128 caractères.", field="password")
    return v


def clean_photo(v):
    """Photo envoyée par l'utilisateur : data URL JPEG/PNG/WebP de taille bornée, signature vérifiée."""
    m = PHOTO_RE.match(v or "")
    if not m or len(v) > MAX_PHOTO_B64:
        raise ApiError("Photo invalide (JPG, PNG ou WebP, 300 Ko maximum).", field="photo")
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except Exception:
        raise ApiError("Photo invalide.", field="photo")
    if not raw.startswith(MAGIC[m.group(1)]) or (m.group(1) == "webp" and raw[8:12] != b"WEBP"):
        raise ApiError("Photo invalide.", field="photo")
    return v


def clean_remote_photo(url):
    """URL de photo fournie par un fournisseur OAuth : https uniquement."""
    if isinstance(url, str) and len(url) <= 600 and urlparse(url).scheme == "https":
        return url
    return None


# --------------------------------------------------------------------------- utilisateurs / sessions
def user_json(r):
    return {
        "id": r["id"], "name": r["name"], "email": r["email"], "role": r["role"], "provider": r["provider"],
        "photo": r["photo"] or r["provider_photo"] or "", "created": r["created"], "has_password": bool(r["pass_hash"]),
    }


def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    max_age = SESSION_REMEMBER if session.get("remember") else SESSION_DEFAULT
    if time.time() - session.get("iat", 0) > max_age:
        session.clear()
        return None
    row = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    # sv change quand le mot de passe change : les anciennes sessions deviennent invalides
    if not row or row["sv"] != session.get("sv"):
        session.clear()
        return None
    return row


def login_user(row, remember):
    session.clear()  # nouvelle session (pas de fixation)
    session.permanent = bool(remember)
    session.update(uid=row["id"], sv=row["sv"], iat=int(time.time()), remember=bool(remember), csrf=secrets.token_urlsafe(32))


def create_user(name, email, pass_hash, provider, provider_photo=None):
    db = get_db()
    first = db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    uid = "u" + uuid.uuid4().hex[:16]
    db.execute(
        "INSERT INTO users (id, name, email, pass_hash, role, provider, provider_photo, created) VALUES (?,?,?,?,?,?,?,?)",
        (uid, name, email, pass_hash, "Administrateur" if first else "Utilisateur", provider, provider_photo, int(time.time() * 1000)),
    )
    db.commit()
    return db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def require_user():
    u = current_user()
    if not u:
        raise ApiError("Authentification requise.", 401)
    return u


def require_admin():
    u = require_user()
    if u["role"] != "Administrateur":
        raise ApiError("Accès refusé.", 403)
    return u


# --------------------------------------------------------------------------- anti force brute (en mémoire)
_fails = {}
MAX_FAILS, WINDOW = 5, 15 * 60
DUMMY_HASH = generate_password_hash(secrets.token_hex(8))


def _key(email):
    return (request.remote_addr, email)


def is_locked(email):
    now = time.time()
    hits = [t for t in _fails.get(_key(email), []) if now - t < WINDOW]
    _fails[_key(email)] = hits
    return len(hits) >= MAX_FAILS


def record_fail(email):
    _fails.setdefault(_key(email), []).append(time.time())


# --------------------------------------------------------------------------- CSRF + erreurs + en-têtes
@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith("/api/"):
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc != request.host:
            return jsonify(error="Requête refusée."), 403
        sent, expected = request.headers.get("X-CSRF-Token", ""), session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):
            return jsonify(error="Session expirée. Rechargez la page.", csrf=True), 403


@app.errorhandler(ApiError)
def on_api_error(e):
    return jsonify(error=e.msg, field=e.field), e.status


@app.errorhandler(404)
def on_404(e):
    return (jsonify(error="Introuvable."), 404) if request.path.startswith("/api/") else ("Introuvable.", 404)


@app.errorhandler(405)
def on_405(e):
    return jsonify(error="Méthode non autorisée."), 405


@app.errorhandler(Exception)
def on_error(e):
    if hasattr(e, "code") and isinstance(e.code, int) and e.code < 500:
        return jsonify(error="Requête invalide."), e.code
    app.logger.exception("Erreur interne")
    return jsonify(error="Erreur du serveur. Réessayez plus tard."), 500  # aucun détail technique


def _inline_script_hashes():
    out = []
    for f in ("index.html", "dashboard.html"):
        try:
            html = (ROOT / f).read_text(encoding="utf-8")
        except OSError:
            continue
        for m in re.finditer(r"<script>(.*?)</script>", html, re.S):
            out.append("'sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode() + "'")
    return " ".join(out)


CSP = (
    "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net " + _inline_script_hashes() + "; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
    "img-src 'self' data: https:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@app.after_request
def secure_headers(r):
    r.headers["Content-Security-Policy"] = CSP
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if IS_HTTPS:
        r.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.path.startswith("/api/") or request.path in PROTECTED:
        r.headers["Cache-Control"] = "no-store"
    return r


# --------------------------------------------------------------------------- API : authentification
def body():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ApiError("Requête invalide.")
    return d


@app.get("/api/auth/csrf")
def api_csrf():
    session.setdefault("csrf", secrets.token_urlsafe(32))
    return jsonify(csrf=session["csrf"])


@app.get("/api/auth/me")
def api_me():
    u = current_user()
    session.setdefault("csrf", secrets.token_urlsafe(32))
    return jsonify(user=user_json(u) if u else None, csrf=session["csrf"])


@app.get("/api/auth/providers")
def api_providers():
    return jsonify({p: p in CONFIGURED for p in ("google", "microsoft", "facebook")})


@app.post("/api/auth/register")
def api_register():
    d = body()
    name, email, pw = clean_name(d.get("name")), clean_email(d.get("email")), check_password(d.get("password"))
    if get_db().execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise ApiError("Un compte existe déjà avec cette adresse e-mail.", 409, "email")
    try:
        row = create_user(name, email, generate_password_hash(pw), "email")
    except sqlite3.IntegrityError:
        raise ApiError("Un compte existe déjà avec cette adresse e-mail.", 409, "email")
    login_user(row, True)
    return jsonify(user=user_json(row), csrf=session["csrf"]), 201


@app.post("/api/auth/login")
def api_login():
    d = body()
    email = str(d.get("email") or "").strip().lower()[:254]
    pw = d.get("password") if isinstance(d.get("password"), str) else ""
    if is_locked(email):
        raise ApiError("Trop de tentatives. Réessayez dans quelques minutes.", 429)
    row = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    # on vérifie toujours un hash (même compte inconnu / sans mot de passe) : pas de fuite par le temps de réponse
    ok = check_password_hash(row["pass_hash"] if row and row["pass_hash"] else DUMMY_HASH, pw) and row and row["pass_hash"]
    if not ok:
        record_fail(email)
        raise ApiError("Adresse e-mail ou mot de passe incorrect.", 401)
    _fails.pop(_key(email), None)
    login_user(row, bool(d.get("remember")))
    return jsonify(user=user_json(row), csrf=session["csrf"])


@app.post("/api/auth/logout")
def api_logout():
    session.clear()
    session["csrf"] = secrets.token_urlsafe(32)
    return jsonify(ok=True, csrf=session["csrf"])


@app.patch("/api/auth/profile")
def api_profile():
    u, d = require_user(), body()
    db = get_db()
    if "name" in d:
        db.execute("UPDATE users SET name = ? WHERE id = ?", (clean_name(d["name"]), u["id"]))
    if "photo" in d:  # '' ou null => supprimer la photo personnelle
        db.execute("UPDATE users SET photo = ? WHERE id = ?", (clean_photo(d["photo"]) if d["photo"] else None, u["id"]))
    db.commit()
    return jsonify(user=user_json(db.execute("SELECT * FROM users WHERE id = ?", (u["id"],)).fetchone()))


@app.post("/api/auth/password")
def api_password():
    u, d = require_user(), body()
    if not u["pass_hash"]:
        raise ApiError("Ce compte utilise un fournisseur externe.", 400)
    if not check_password_hash(u["pass_hash"], d.get("current") if isinstance(d.get("current"), str) else ""):
        raise ApiError("Le mot de passe actuel est incorrect.", 400, "current")
    new = check_password(d.get("new"))
    if new == d.get("current"):
        raise ApiError("Le nouveau mot de passe doit être différent de l’actuel.", 400, "new")
    db = get_db()
    db.execute("UPDATE users SET pass_hash = ?, sv = sv + 1 WHERE id = ?", (generate_password_hash(new), u["id"]))
    db.commit()
    login_user(db.execute("SELECT * FROM users WHERE id = ?", (u["id"],)).fetchone(), session.get("remember"))
    return jsonify(ok=True, csrf=session["csrf"])


# --------------------------------------------------------------------------- API : administration des utilisateurs
@app.get("/api/users")
def api_users():
    require_admin()
    rows = get_db().execute("SELECT * FROM users ORDER BY created").fetchall()
    return jsonify(users=[user_json(r) for r in rows])


@app.post("/api/users")
def api_add_user():
    require_admin()
    d = body()
    name, email = clean_name(d.get("name")), clean_email(d.get("email"))
    if get_db().execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise ApiError("Cette adresse e-mail est déjà utilisée.", 409, "email")
    temp = secrets.token_urlsafe(9)
    row = create_user(name, email, generate_password_hash(temp), "email")
    role = "Administrateur" if d.get("role") == "Administrateur" else "Utilisateur"
    get_db().execute("UPDATE users SET role = ? WHERE id = ?", (role, row["id"]))
    get_db().commit()
    return jsonify(ok=True, temp=temp), 201


@app.delete("/api/users/<uid>")
def api_del_user(uid):
    me = require_admin()
    db = get_db()
    t = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not t:
        raise ApiError("Utilisateur introuvable.", 404)
    if t["id"] == me["id"]:
        raise ApiError("Vous ne pouvez pas supprimer votre propre compte.")
    if t["role"] == "Administrateur" and db.execute("SELECT COUNT(*) FROM users WHERE role = 'Administrateur'").fetchone()[0] < 2:
        raise ApiError("Il doit rester au moins un administrateur.")
    db.execute("DELETE FROM users WHERE id = ?", (uid,))
    db.commit()
    return jsonify(ok=True)


# --------------------------------------------------------------------------- OAuth / OIDC
oauth = OAuth(app)
CONFIGURED = set()
_env = os.environ.get


def _setup_oauth():
    if _env("GOOGLE_CLIENT_ID") and _env("GOOGLE_CLIENT_SECRET"):
        oauth.register(
            "google", client_id=_env("GOOGLE_CLIENT_ID"), client_secret=_env("GOOGLE_CLIENT_SECRET"),
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )
        CONFIGURED.add("google")
    if _env("MICROSOFT_CLIENT_ID") and _env("MICROSOFT_CLIENT_SECRET"):
        tenant = _env("MICROSOFT_TENANT", "common")
        oauth.register(
            "microsoft", client_id=_env("MICROSOFT_CLIENT_ID"), client_secret=_env("MICROSOFT_CLIENT_SECRET"),
            server_metadata_url=f"https://login.microsoftonline.com/{tenant}/v2.0/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
            # avec le tenant « common », l'émetteur du jeton contient l'identifiant du tenant réel
            claims_options={"iss": {"essential": True, "validate": lambda c, v: bool(re.fullmatch(r"https://login\.microsoftonline\.com/[0-9a-f-]{36}/v2\.0", v or ""))}} if tenant in ("common", "organizations", "consumers") else None,
        )
        CONFIGURED.add("microsoft")
    if _env("FACEBOOK_APP_ID") and _env("FACEBOOK_APP_SECRET"):
        oauth.register(
            "facebook", client_id=_env("FACEBOOK_APP_ID"), client_secret=_env("FACEBOOK_APP_SECRET"),
            authorize_url="https://www.facebook.com/dialog/oauth", access_token_url="https://graph.facebook.com/oauth/access_token",
            api_base_url="https://graph.facebook.com/v21.0/", client_kwargs={"scope": "email public_profile"},
        )
        CONFIGURED.add("facebook")


_setup_oauth()


def back_to_login(code):
    return redirect("/index.html?" + urlencode({"auth_error": code}) + "#login")


@app.get("/auth/<provider>/login")
def oauth_login(provider):
    if provider not in CONFIGURED:
        return back_to_login("provider_unavailable")
    # l'URI de retour vient de la configuration, jamais de la requête (pas de redirection ouverte)
    return getattr(oauth, provider).authorize_redirect(f"{BASE_URL}/auth/{provider}/callback")


@app.get("/auth/<provider>/callback")
def oauth_callback(provider):
    if provider not in CONFIGURED:
        return back_to_login("provider_unavailable")
    client = getattr(oauth, provider)
    try:
        token = client.authorize_access_token()
        if provider == "facebook":
            info = client.get("me?fields=id,name,email,picture.type(large)", token=token).json()
            subject, email, verified = info.get("id"), info.get("email"), False
            name, photo = info.get("name"), ((info.get("picture") or {}).get("data") or {}).get("url")
        else:
            claims = token.get("userinfo") or client.parse_id_token(token)
            subject = claims.get("sub")
            email = claims.get("email") or (claims.get("preferred_username") if provider == "microsoft" else None)
            verified = provider == "google" and claims.get("email_verified") is True
            name, photo = claims.get("name"), claims.get("picture")
        if not subject:
            raise ValueError("sujet manquant")
        email = email.strip().lower() if isinstance(email, str) and EMAIL_RE.match(email.strip()) and len(email) <= 254 else None
        photo = clean_remote_photo(photo)
    except Exception:
        app.logger.warning("Échec OAuth %s", provider, exc_info=True)
        return back_to_login("oauth_failed")

    db = get_db()
    row = db.execute("SELECT u.* FROM identities i JOIN users u ON u.id = i.user_id WHERE i.provider = ? AND i.subject = ?", (provider, str(subject))).fetchone()
    if row:  # compte déjà associé : connexion directe
        if photo:
            db.execute("UPDATE users SET provider_photo = ? WHERE id = ?", (photo, row["id"]))
            db.commit()
    else:
        if not email:
            return back_to_login("email_missing")
        existing = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            # Association automatique uniquement si le fournisseur certifie l'e-mail (Google). Le mot de passe
            # éventuel est supprimé : il a pu être posé par quelqu'un qui n'est pas le propriétaire de l'adresse.
            if not verified:
                return back_to_login("email_conflict")
            db.execute("UPDATE users SET pass_hash = NULL, provider = ?, sv = sv + 1, provider_photo = COALESCE(?, provider_photo) WHERE id = ?", (provider, photo, existing["id"]))
            row = existing
        else:
            try:
                name = clean_name(name or email.split("@")[0].ljust(2, "_"))
            except ApiError:
                name = email.split("@")[0][:80].ljust(2, "_")
            row = create_user(name, email, None, provider, photo)
        db.execute("INSERT INTO identities (provider, subject, user_id) VALUES (?,?,?)", (provider, str(subject), row["id"]))
        db.commit()
    row = db.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
    login_user(row, False)
    return redirect("/dashboard.html")


# --------------------------------------------------------------------------- pages et fichiers statiques
PROTECTED = {"/dashboard.html", "/css/dashboard.css", "/js/dashboard.js", "/js/data.js"}
ALLOWED_DIRS = {"css", "js", "assets"}


@app.get("/")
def home():
    return redirect("/dashboard.html" if current_user() else "/index.html")


@app.get("/<path:p>")
def static_files(p):
    parts = Path(p).parts
    if p not in ("index.html", "dashboard.html") and (len(parts) < 2 or parts[0] not in ALLOWED_DIRS):
        abort(404)
    if "/" + p in PROTECTED and not current_user():
        if p == "dashboard.html":
            return redirect("/index.html")
        abort(401)
    return send_from_directory(ROOT, p)


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")), debug=False)
