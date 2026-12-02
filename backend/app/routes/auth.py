"""API d'authentification : comptes, connexion, vérification de l'adresse e-mail, récupération du mot de passe.
Les e-mails sont envoyés réellement par SMTP (services/mail.py) ; aucun envoi n'est simulé."""
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db
from ..models.token import LOGIN_2FA, RESET_PASSWORD, VERIFY_CODE, VERIFY_EMAIL
from ..security.ratelimit import (code_by_email, code_cooldown, code_send_by_email, login2fa_cooldown, login2fa_send,
                                  login2fa_try, login_limiter, mail_by_email, mail_by_ip, token_by_ip)
from ..security.sessions import (clear_pending_login, current_user, ensure_csrf, login_user, logout_user, pending_login,
                                 renew_pending_login, require_permission, require_user, start_pending_login)
from ..services import app_settings, mail, tokens
from ..services import users as user_service
from ..services.mail import MailNotConfigured, MailSendError
from ..utils.errors import ApiError
from ..utils.timeutil import utcnow
from ..utils.validation import (check_password, clean_country, clean_email, clean_name, clean_photo, clean_timezone,
                                country_timezones, json_body)

bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _lang(d):
    return "en" if d.get("lang") == "en" else "fr"


def _link(kind, raw):
    """Jeton placé dans le fragment (#) : il n'est ni transmis au serveur dans l'URL, ni envoyé en Referer."""
    return f"{current_app.config['BASE_URL']}/index.html#{kind}={raw}"


def _limit(*pairs):
    for limiter, key in pairs:
        if limiter.is_locked(key):
            raise ApiError("Trop de demandes. Réessayez dans quelques minutes.", 429, code="rate_limited")
    for limiter, key in pairs:
        limiter.record_fail(key)
    g.rl_pairs = pairs


def _refund_if_transient(err):
    """Panne SMTP côté serveur : la demande n'a rien envoyé, elle ne doit pas consommer le quota de l'utilisateur
    (sinon quelques échecs bloquent toute l'IP). Les refus de destinataire et les abus restent comptés."""
    if getattr(err, "transient", False):
        for limiter, key in g.pop("rl_pairs", ()):
            limiter.refund(key)


def _confirm_password_changed(user, lang):
    """E-mail de confirmation ; son échec ne remet pas en cause le changement, mais il est signalé honnêtement."""
    try:
        mail.send_password_changed(user, lang)
        return True
    except (MailNotConfigured, MailSendError):
        current_app.logger.warning("E-mail de confirmation de changement de mot de passe non envoyé.")
        return False


@bp.get("/csrf")
def csrf():
    return jsonify(csrf=ensure_csrf())


@bp.get("/me")
def me():
    u = current_user()
    return jsonify(user=u.to_json() if u else None, csrf=ensure_csrf())


@bp.get("/providers")
def providers():
    configured = current_app.extensions.get("oauth_configured", set())
    return jsonify({"google": "google" in configured})


@bp.post("/register")
def register():
    d = json_body(request)
    if not app_settings.get("allow_registration"):  # paramètre de l'application (administrateur)
        raise ApiError("La création de compte est désactivée. Contactez l'administrateur.", 403, code="registration_closed")
    name, email, pw = clean_name(d.get("name")), clean_email(d.get("email")), check_password(d.get("password"))
    mail.require_configured()  # aucun compte n'est créé si le code de vérification ne peut pas partir
    _limit((mail_by_ip, request.remote_addr), (code_send_by_email, email), (code_cooldown, email))
    lang, existing = _lang(d), user_service.by_email(email)
    if existing is None:
        # rôle « utilisateur normal » imposé ; compte actif mais adresse NON vérifiée : connexion refusée jusqu'au code
        user = user_service.create_user(name, email, generate_password_hash(pw), "email",
                                        timezone=clean_timezone(d.get("timezone")))
        try:
            _send_code(user, lang)
        except (MailNotConfigured, MailSendError):
            db.session.delete(user)  # pas de compte bloqué sans code de vérification
            db.session.commit()
            raise
    elif existing.email_verified_at is None:
        _send_code(existing, lang)  # nouveau code au propriétaire de l'adresse ; nom et mot de passe inchangés
    else:
        mail.send_account_exists(existing, lang)  # seul le propriétaire de l'adresse est prévenu
    # réponse identique que l'adresse soit nouvelle ou déjà enregistrée (aucune divulgation)
    return jsonify(ok=True, email=email, expiresIn=current_app.config["VERIFY_CODE_MINUTES"] * 60), 202


def _send_code(user, lang):
    """Émet un code (empreinte HMAC en base) et l'envoie ; en cas d'échec SMTP, le code est aussitôt annulé."""
    code = tokens.issue_code(user, VERIFY_CODE, tokens.minutes(current_app.config["VERIFY_CODE_MINUTES"]))
    db.session.commit()
    try:
        mail.send_code(user, code, lang)
    except (MailNotConfigured, MailSendError) as e:
        tokens.invalidate(user, VERIFY_CODE)  # code jamais reçu : annulé
        db.session.commit()
        _refund_if_transient(e)
        raise


@bp.post("/resend-code")
def resend_code():
    d = json_body(request)
    email = clean_email(d.get("email"))
    mail.require_configured()
    # au plus 1 envoi par minute et 3 par 15 minutes pour une même adresse ; 10 par heure pour une même IP
    _limit((mail_by_ip, request.remote_addr), (code_send_by_email, email), (code_cooldown, email))
    user = user_service.by_email(email)
    if user and user.email_verified_at is None and user.is_active:
        _send_code(user, _lang(d))
    # réponse identique que le compte existe ou non (pas de divulgation des adresses enregistrées)
    return jsonify(ok=True, expiresIn=current_app.config["VERIFY_CODE_MINUTES"] * 60)


@bp.post("/resend-verification")
def resend_verification():
    """Ancienne route (lien) : envoie désormais un code."""
    return resend_code()


@bp.post("/verify-code")
def verify_code():
    d = json_body(request)
    email = str(d.get("email") or "").strip().lower()[:254]
    code = str(d.get("code") or "").strip()
    _limit((token_by_ip, request.remote_addr), (code_by_email, email))
    user = user_service.by_email(email) if email else None
    if user is not None and user.email_verified_at is not None:
        user = None  # adresse déjà vérifiée : même réponse qu'un code faux (aucune divulgation)
    tok = tokens.verify_code(user, VERIFY_CODE, code)  # 5 essais par code, puis code annulé
    tok.user.email_verified_at = utcnow()
    db.session.commit()
    return jsonify(ok=True, email=tok.user.email)


@bp.post("/verify-email")
def verify_email():
    d = json_body(request)
    _limit((token_by_ip, request.remote_addr))
    tok = tokens.consume(d.get("token"), VERIFY_EMAIL)
    if tok.user.email_verified_at is None:
        tok.user.email_verified_at = utcnow()
    db.session.commit()
    return jsonify(ok=True, email=tok.user.email)


@bp.post("/login")
def login():
    d = json_body(request)
    email = str(d.get("email") or "").strip().lower()[:254]
    pw = d.get("password") if isinstance(d.get("password"), str) else ""
    key = (request.remote_addr, email)
    if login_limiter.is_locked(key):
        raise ApiError("Trop de tentatives. Réessayez dans quelques minutes.", 429)
    user = user_service.by_email(email)
    # un hash est toujours vérifié (compte inconnu ou sans mot de passe) : pas de fuite par le temps de réponse
    ok = check_password_hash(user.pass_hash if user and user.pass_hash else user_service.DUMMY_HASH, pw)
    if not (ok and user and user.pass_hash):
        login_limiter.record_fail(key)
        raise ApiError("Adresse e-mail ou mot de passe incorrect.", 401)
    login_limiter.reset(key)
    # états du compte révélés seulement après un mot de passe correct
    if not user.is_active:
        raise ApiError("Ce compte est désactivé. Contactez l'administrateur.", 403, code="account_disabled")
    if user.email_verified_at is None:
        raise ApiError("Adresse e-mail non vérifiée. Saisissez le code reçu par e-mail ou demandez un nouveau code.",
                       403, code="email_unverified")
    # 2FA obligatoire (administrateurs comme utilisateurs) : identifiants corrects -> code envoyé par e-mail,
    # session « en attente » SANS identité (aucun accès au tableau de bord ni aux API tant que le code n'est pas validé)
    mail.require_configured()
    _limit((mail_by_ip, request.remote_addr), (login2fa_send, user.id), (login2fa_cooldown, user.id))
    ttl = current_app.config["LOGIN_CODE_MINUTES"] * 60
    csrf = start_pending_login(user, 0, ttl, bool(d.get("remember")), d.get("timezone"))
    _send_login_code(user, _lang(d), ttl)
    return jsonify(ok=True, mfaRequired=True, email=user.email, expiresIn=ttl, csrf=csrf), 202


def _send_login_code(user, lang, ttl):
    """Émet un code 2FA lié à CE navigateur (identifiant du jeton en session) et l'envoie ; échec SMTP -> code annulé."""
    code, tid = tokens.issue_code_with_id(user, LOGIN_2FA, tokens.minutes(current_app.config["LOGIN_CODE_MINUTES"]))
    db.session.commit()
    renew_pending_login(tid, ttl)
    try:
        mail.send_login_code(user, code, lang)
    except (MailNotConfigured, MailSendError) as e:
        tokens.invalidate(user, LOGIN_2FA)
        db.session.commit()
        clear_pending_login()  # l'étape 2FA ne peut pas aboutir : le mot de passe devra être ressaisi
        _refund_if_transient(e)
        raise


def _pending_user():
    """Compte du défi 2FA en attente dans cette session, ou ApiError 401 (le mot de passe doit être ressaisi)."""
    p = pending_login()
    user = db.session.get(user_service.User, p["uid"]) if p else None
    if not p or not user or user.session_version != p["sv"] or not user.is_active or user.email_verified_at is None:
        clear_pending_login()
        raise ApiError("Reconnectez-vous avec votre mot de passe.", 401, code="mfa_expired")
    return p, user


@bp.get("/login/status")
def login_status():
    """Étape 2FA en cours pour ce navigateur ? (adresse masquée, jamais le code)"""
    p = pending_login()
    if not p:
        return jsonify(pending=False)
    user = db.session.get(user_service.User, p["uid"])
    return jsonify(pending=bool(user), email=user.email if user else None, expiresAt=p.get("exp"))


@bp.post("/login/verify")
def login_verify():
    d = json_body(request)
    p, user = _pending_user()
    _limit((token_by_ip, request.remote_addr), (login2fa_try, user.id))
    code = str(d.get("code") or "").strip()
    tok = tokens.verify_code(user, LOGIN_2FA, code, token_id=p["tid"])  # 5 essais / code, usage unique, lié à la session
    if tok.expires_at <= utcnow() or p.get("exp", 0) < int(utcnow().timestamp()):
        raise ApiError("Ce code a expiré. Demandez un nouveau code.", 400, code="code_expired")
    login2fa_try.reset(user.id)
    user_service.record_login(user, p.get("tz"))
    login_user(user, p.get("remember", False))  # session entièrement authentifiée : les permissions RBAC s'appliquent
    db.session.commit()
    return jsonify(user=user.to_json(), csrf=session["csrf"])


@bp.post("/login/resend")
def login_resend():
    d = json_body(request)
    p, user = _pending_user()
    mail.require_configured()
    _limit((mail_by_ip, request.remote_addr), (login2fa_send, user.id), (login2fa_cooldown, user.id))  # 60 s, 5 / 15 min
    ttl = current_app.config["LOGIN_CODE_MINUTES"] * 60
    _send_login_code(user, _lang(d), ttl)
    return jsonify(ok=True, expiresIn=ttl)


@bp.post("/login/cancel")
def login_cancel():
    """Abandon de l'étape 2FA (retour à la saisie du mot de passe) : le code en attente est annulé."""
    p = pending_login()
    if p:
        user = db.session.get(user_service.User, p["uid"])
        if user:
            tokens.invalidate(user, LOGIN_2FA)
            db.session.commit()
    clear_pending_login()
    return jsonify(ok=True, csrf=ensure_csrf())


@bp.post("/logout")
def logout():
    return jsonify(ok=True, csrf=logout_user())


@bp.post("/forgot-password")
def forgot_password():
    d = json_body(request)
    email = clean_email(d.get("email"))
    mail.require_configured()  # vérifié avant toute recherche : même réponse que le compte existe ou non
    _limit((mail_by_ip, request.remote_addr), (mail_by_email, email))
    user = user_service.by_email(email)
    if user:
        raw = tokens.issue(user, RESET_PASSWORD, tokens.minutes(current_app.config["RESET_TOKEN_MINUTES"]))
        db.session.commit()
        try:
            mail.send_reset(user, _link("reset", raw), _lang(d))
        except (MailNotConfigured, MailSendError) as e:
            tokens.consume(raw, RESET_PASSWORD)  # lien jamais reçu : immédiatement invalidé
            db.session.commit()
            _refund_if_transient(e)
            raise
    return jsonify(ok=True, minutes=current_app.config["RESET_TOKEN_MINUTES"])


@bp.post("/reset-password/status")
def reset_status():
    """Indique si un lien de réinitialisation est encore utilisable (sans le consommer)."""
    d = json_body(request)
    _limit((token_by_ip, request.remote_addr))
    tok = tokens.check(d.get("token"), RESET_PASSWORD)
    return jsonify(valid=True, expiresIn=int((tok.expires_at - utcnow()).total_seconds()))


@bp.post("/reset-password")
def reset_password():
    d = json_body(request)
    _limit((token_by_ip, request.remote_addr))
    new = check_password(d.get("password"))
    tok = tokens.consume(d.get("token"), RESET_PASSWORD)  # usage unique
    u = tok.user
    u.pass_hash = generate_password_hash(new)
    u.session_version += 1                       # toutes les sessions existantes deviennent invalides
    if u.email_verified_at is None:
        u.email_verified_at = utcnow()           # le lien reçu prouve la possession de l'adresse
    db.session.commit()
    logout_user()                                # pas de connexion automatique : l'utilisateur se reconnecte
    sent = _confirm_password_changed(u, _lang(d))
    return jsonify(ok=True, confirmationSent=sent, csrf=session["csrf"])


@bp.patch("/profile")
def profile():
    u, d = require_permission("profile.edit"), json_body(request)
    if "name" in d:
        u.name = clean_name(d["name"])
    if "photo" in d:  # '' ou null : supprime la photo personnelle
        u.photo = clean_photo(d["photo"]) if d["photo"] else None
    if "timezone" in d:  # choix explicite dans le profil ; null : revenir au fuseau du navigateur
        u.timezone = clean_timezone(d["timezone"], strict=True) if d["timezone"] else None
    if "country" in d:  # pays de résidence (ISO 3166-1 alpha-2) ; null : non renseigné
        u.country = clean_country(d["country"]) if d["country"] else None
    db.session.commit()
    return jsonify(user=u.to_json())


@bp.get("/timezones")
def timezones():
    """Fuseaux IANA de chaque pays (base tzdata) : { "FR": ["Europe/Paris"], "US": [...], ... }."""
    require_user()
    return jsonify(countries=country_timezones())


@bp.post("/password")
def password():
    u, d = require_permission("profile.edit"), json_body(request)
    if not u.pass_hash:
        raise ApiError("Ce compte utilise un fournisseur externe.", 400)
    cur = d.get("current") if isinstance(d.get("current"), str) else ""
    if not check_password_hash(u.pass_hash, cur):
        raise ApiError("Le mot de passe actuel est incorrect.", 400, "current")
    new = check_password(d.get("new"))
    if new == cur:
        raise ApiError("Le nouveau mot de passe doit être différent de l’actuel.", 400, "new")
    u.pass_hash = generate_password_hash(new)
    u.session_version += 1  # invalide les autres sessions
    db.session.commit()
    login_user(u, session.get("remember"))
    sent = _confirm_password_changed(u, _lang(d))
    return jsonify(ok=True, confirmationSent=sent, csrf=session["csrf"])
