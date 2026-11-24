"""Administration des utilisateurs et de leurs rôles (permission users.manage)."""
import secrets

from flask import Blueprint, current_app, jsonify, request
from werkzeug.security import generate_password_hash

from ..extensions import db
from ..models.role import ADMIN, USER
from ..models.token import VERIFY_CODE
from ..security.sessions import require_permission
from ..services import mail, roles, tokens
from ..services.mail import MailNotConfigured, MailSendError
from ..services import users as user_service
from ..utils.errors import ApiError
from ..utils.validation import clean_email, clean_name, json_body

bp = Blueprint("users", __name__, url_prefix="/api/users")


@bp.get("")
def list_users():
    require_permission("users.manage")
    return jsonify(users=[u.to_json() for u in user_service.list_users()])


@bp.post("")
def add_user():
    require_permission("users.manage")
    d = json_body(request)
    name, email = clean_name(d.get("name")), clean_email(d.get("email"))
    if user_service.by_email(email):
        raise ApiError("Cette adresse e-mail est déjà utilisée.", 409, "email")
    mail.require_configured()  # la personne invitée doit recevoir son code de vérification
    temp = secrets.token_urlsafe(9)  # mot de passe temporaire, affiché une seule fois à l'administrateur
    role = roles.get_role(ADMIN if d.get("role") in ("Administrateur", ADMIN) else USER)
    user = user_service.create_user(name, email, generate_password_hash(temp), "email", role=role)
    code = tokens.issue_code(user, VERIFY_CODE, tokens.minutes(current_app.config["VERIFY_CODE_MINUTES"]))
    db.session.commit()
    try:
        mail.send_code(user, code, "en" if d.get("lang") == "en" else "fr")
    except (MailNotConfigured, MailSendError):
        db.session.delete(user)
        db.session.commit()
        raise
    return jsonify(ok=True, temp=temp, verificationSent=True), 201


@bp.patch("/<uid>")
def update_user(uid):
    """Corps : {"role": "Administrateur" | "Utilisateur"} et/ou {"active": true | false}."""
    me = require_permission("users.manage")
    d = json_body(request)
    if not ({"role", "active"} & d.keys()):
        raise ApiError("Rien à modifier (champs acceptés : role, active).")
    user = None
    if "role" in d:
        user = user_service.change_role(uid, d["role"], me)
    if "active" in d:
        user = user_service.set_active(uid, d["active"], me)
    return jsonify(user=user.to_json())


@bp.delete("/<uid>")
def delete_user(uid):
    me = require_permission("users.manage")
    user_service.delete_user(uid, me)
    return jsonify(ok=True)
