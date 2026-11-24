"""Connexion Google (OAuth 2.0 / OpenID Connect, Authorization Code Flow + PKCE) via Authlib.

- L'utilisateur s'authentifie sur la page officielle de Google : son mot de passe Google n'est jamais saisi ici.
- Authlib génère et contrôle « state », « nonce » et le PKCE, puis vérifie l'ID token (signature RS256 via les clés
  publiques de Google, émetteur, audience, expiration, nonce). Ces contrôles sont répétés ci-dessous sur les
  revendications (défense en profondeur) et complétés par « email_verified ».
- Le compte est identifié par le champ stable « sub » (table identities), jamais par l'adresse e-mail seule :
  aucune fusion automatique avec un compte local qui porte la même adresse.
- Après Google, la 2FA par e-mail d'ÉcoSentinelle s'applique comme pour la connexion par mot de passe : la session
  complète n'est créée qu'après la saisie du code à 6 chiffres.
- Sans GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET, la connexion Google est indisponible (rien n'est simulé)."""
import time
from urllib.parse import urlencode

from authlib.integrations.base_client.errors import OAuthError
from flask import Blueprint, abort, current_app, redirect, request, session
from sqlalchemy import select

from ..extensions import db, oauth
from ..models.user import Identity
from ..security.sessions import current_user
from ..services import app_settings
from ..services import users as user_service
from ..utils.errors import ApiError
from ..utils.timeutil import utcnow
from ..utils.validation import EMAIL_RE, clean_name, clean_remote_photo

bp = Blueprint("oauth", __name__, url_prefix="/auth")

PROVIDER = "google"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"
INTENT_KEY = "oauth_intent"      # "login" | "link" (mémorisé dans la session signée, jamais dans l'URL)


@bp.before_request
def _disabled_unless_enabled():
    """Connexion Google désactivée temporairement : les routes ne sont pas accessibles publiquement (404).
    Réactivation : GOOGLE_OAUTH_ENABLED=true dans .env (+ GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET)."""
    if not current_app.config.get("GOOGLE_OAUTH_ENABLED"):
        abort(404)


def setup_oauth(app):
    cfg = app.config
    configured = set()
    if cfg.get("GOOGLE_OAUTH_ENABLED") and cfg.get("GOOGLE_CLIENT_ID") and cfg.get("GOOGLE_CLIENT_SECRET"):
        oauth.register(PROVIDER, client_id=cfg["GOOGLE_CLIENT_ID"], client_secret=cfg["GOOGLE_CLIENT_SECRET"],
                       server_metadata_url=METADATA_URL,
                       client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256"},
                       overwrite=True)
        configured.add(PROVIDER)
    app.extensions["oauth_configured"] = configured


def _configured():
    return PROVIDER in current_app.extensions.get("oauth_configured", set())


def back_to_login(code):
    return redirect("/index.html?" + urlencode({"auth_error": code}) + "#login")


def _begin(intent):
    if not _configured():
        return back_to_login("provider_unavailable")
    session[INTENT_KEY] = intent
    # l'URI de retour vient de la configuration, jamais de la requête (pas de redirection ouverte)
    return getattr(oauth, PROVIDER).authorize_redirect(current_app.config["GOOGLE_REDIRECT_URI"],
                                                       prompt="select_account")


@bp.get("/google/login")
def login():
    return _begin("login")


@bp.get("/google/link")
def link():
    """Associer Google à un compte DÉJÀ connecté (session complète) : seule voie pour rattacher Google à un compte local."""
    if not current_user():
        return back_to_login("session_expired")
    return _begin("link")


def _verified_claims(claims):
    """Contrôle défensif des revendications de l'ID token ; retourne (sub, email, name, photo) ou lève ValueError."""
    if not isinstance(claims, dict):
        raise ValueError("revendications absentes")
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("émetteur")
    aud = claims.get("aud")
    if current_app.config["GOOGLE_CLIENT_ID"] not in (aud if isinstance(aud, list) else [aud]):
        raise ValueError("audience")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] <= time.time():
        raise ValueError("expiration")
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub or len(sub) > 255:
        raise ValueError("sujet")
    email = claims.get("email")
    email = email.strip().lower() if isinstance(email, str) else ""
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ValueError("e-mail")
    if claims.get("email_verified") not in (True, "true"):
        raise PermissionError("e-mail non vérifié par Google")
    return sub, email, claims.get("name"), clean_remote_photo(claims.get("picture"))


@bp.get("/google/callback")
def callback():
    if not _configured():
        return back_to_login("provider_unavailable")
    intent = session.pop(INTENT_KEY, "login")
    if request.args.get("error"):  # l'utilisateur a refusé, ou Google a signalé une erreur
        return back_to_login("access_denied" if request.args["error"] == "access_denied" else "oauth_failed")
    client = getattr(oauth, PROVIDER)
    try:
        token = client.authorize_access_token()  # state + PKCE + échange du code + ID token (signature, iss, aud, exp, nonce)
        sub, email, name, photo = _verified_claims(token.get("userinfo"))
    except PermissionError:
        return back_to_login("google_email_unverified")
    except OAuthError as e:
        # jamais d'exception complète dans les journaux (elle peut contenir des éléments de la requête)
        current_app.logger.warning("Échec OAuth Google (%s).", e.error)
        return back_to_login("oauth_state" if e.error in ("mismatching_state", "missing_state") else "oauth_failed")
    except Exception as e:
        current_app.logger.warning("Échec OAuth Google (%s).", e.__class__.__name__)
        return back_to_login("oauth_failed")

    ident = db.session.get(Identity, (PROVIDER, sub))
    if intent == "link":
        return _finish_link(ident, sub, photo)
    if ident:  # compte déjà associé à ce « sub » : c'est lui, même si l'adresse e-mail a changé chez Google
        user = ident.user
    else:
        if user_service.by_email(email):
            # une adresse n'identifie pas son propriétaire : pas de fusion automatique (voir /auth/google/link)
            return back_to_login("account_exists")
        if not app_settings.get("allow_registration"):
            return back_to_login("registration_closed")
        try:
            name = clean_name(name or email.split("@")[0].ljust(2, "_"))
        except ApiError:
            name = email.split("@")[0][:80].ljust(2, "_")
        user = user_service.create_user(name, email, None, PROVIDER, photo)  # rôle « utilisateur » uniquement
        user.email_verified_at = utcnow()                                    # adresse certifiée par Google
        db.session.add(Identity(provider=PROVIDER, subject=sub, user_id=user.id))
        db.session.commit()
    if not user.is_active:
        return back_to_login("account_disabled")
    if photo and photo != user.provider_photo:
        user.provider_photo = photo
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    db.session.commit()
    return _start_2fa(user)


def _finish_link(ident, sub, photo):
    user = current_user()
    if not user:
        return back_to_login("session_expired")
    if ident and ident.user_id != user.id:
        return redirect("/dashboard.html?" + urlencode({"google_link": "already_used"}) + "#settings")
    if not ident:
        if any(i.provider == PROVIDER for i in user.identities):
            return redirect("/dashboard.html?" + urlencode({"google_link": "already_linked"}) + "#settings")
        db.session.add(Identity(provider=PROVIDER, subject=sub, user_id=user.id))
        if photo:
            user.provider_photo = photo
        db.session.commit()
    return redirect("/dashboard.html?" + urlencode({"google_link": "ok"}) + "#settings")


def _start_2fa(user):
    """Identité Google validée : la session complète n'est créée qu'après la saisie du code 2FA reçu par e-mail."""
    from ..security.ratelimit import login2fa_cooldown, login2fa_send, mail_by_ip
    from ..security.sessions import start_pending_login
    from ..services.mail import MailNotConfigured, MailSendError
    from .auth import _limit, _send_login_code
    ttl = current_app.config["LOGIN_CODE_MINUTES"] * 60
    try:
        _limit((mail_by_ip, request.remote_addr), (login2fa_send, user.id), (login2fa_cooldown, user.id))
        start_pending_login(user, 0, ttl, False)
        _send_login_code(user, "fr", ttl)
    except (ApiError, MailNotConfigured, MailSendError):
        return back_to_login("mfa_unavailable")
    return redirect("/index.html#2fa")
