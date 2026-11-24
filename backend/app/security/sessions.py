"""Sessions en cookie signé HttpOnly (même fonctionnement que server/app.py)."""
import secrets
import time

from flask import current_app, session

from ..extensions import db
from ..models.user import User
from ..utils.errors import ApiError


def new_csrf():
    session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def ensure_csrf():
    return session.get("csrf") or new_csrf()


def current_user():
    uid = session.get("uid")
    cfg = current_app.config
    if not uid or not cfg["DB_CONFIGURED"]:
        return None
    if session.get("mfa") is not True:
        # session antérieure à la 2FA (ou falsifiée) : jamais acceptée, l'utilisateur doit se reconnecter
        session.clear()
        return None
    max_age = cfg["SESSION_REMEMBER"] if session.get("remember") else cfg["SESSION_DEFAULT"]
    if time.time() - session.get("iat", 0) > max_age:
        session.clear()
        return None
    user = db.session.get(User, uid)
    # session_version change avec le mot de passe : les anciennes sessions deviennent invalides ;
    # un compte désactivé perd immédiatement l'accès, même avec une session ouverte
    if not user or user.session_version != session.get("sv") or not user.is_active:
        session.clear()
        return None
    return user


def login_user(user, remember):
    """Session ENTIÈREMENT authentifiée. À n'appeler qu'après la validation du code 2FA de connexion
    (ou pour renouveler une session déjà entièrement authentifiée, ex. changement de mot de passe)."""
    session.clear()  # nouvelle session : pas de fixation
    session.permanent = bool(remember)
    session.update(uid=user.id, sv=user.session_version, iat=int(time.time()), remember=bool(remember), mfa=True)
    new_csrf()


# ---------------------------------------------------------------- étape intermédiaire : code 2FA attendu
PENDING = "l2fa"
PENDING_MAX_AGE = 30 * 60  # durée maximale d'une étape 2FA (renvois compris) avant de ressaisir le mot de passe


def start_pending_login(user, token_id, ttl_seconds, remember, timezone=None):
    """Mot de passe correct : la session ne contient AUCUN « uid », seulement le défi en attente.
    current_user() reste donc None : tableau de bord et API protégées sont inaccessibles."""
    session.clear()
    session.permanent = False
    session[PENDING] = {"uid": user.id, "sv": user.session_version, "tid": token_id, "remember": bool(remember),
                        "tz": timezone if isinstance(timezone, str) else None,
                        "iat": int(time.time()), "exp": int(time.time()) + int(ttl_seconds)}
    return new_csrf()


def renew_pending_login(token_id, ttl_seconds):
    p = dict(session[PENDING])
    p.update(tid=token_id, exp=int(time.time()) + int(ttl_seconds))
    session[PENDING] = p


def pending_login():
    """Défi 2FA en attente pour ce navigateur (ou None)."""
    p = session.get(PENDING)
    if not (isinstance(p, dict) and p.get("uid") and p.get("tid")):
        return None
    if time.time() - p.get("iat", 0) > PENDING_MAX_AGE:  # au-delà : le mot de passe doit être ressaisi
        session.pop(PENDING, None)
        return None
    return p


def clear_pending_login():
    session.pop(PENDING, None)


def logout_user():
    session.clear()
    return new_csrf()


def require_user():
    u = current_user()
    if not u:
        raise ApiError("Authentification requise.", 401)
    return u


def require_permission(code):
    """Contrôle d'accès : l'utilisateur connecté doit avoir la permission via son rôle (lu en base à chaque requête)."""
    u = require_user()
    if not u.has_permission(code):
        raise ApiError("Accès refusé.", 403)
    return u


def require_admin():
    u = require_user()
    if not u.is_admin:
        raise ApiError("Accès refusé.", 403)
    return u
