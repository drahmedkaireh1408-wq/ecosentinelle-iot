"""Comptes utilisateurs : création, recherche, administration."""
import secrets
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from ..extensions import db
from ..models.role import ADMIN, Role
from ..models.user import User
from ..utils.errors import ApiError
from ..utils.timeutil import utcnow
from ..utils.validation import clean_timezone
from . import roles

# Hash factice : on vérifie toujours un hash, même pour un compte inconnu (temps de réponse constant)
DUMMY_HASH = generate_password_hash(secrets.token_hex(8))


def by_email(email):
    return db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()


def count_admins():
    """Administrateurs ACTIFS : ce sont eux qui peuvent encore gérer l'application."""
    return db.session.scalar(select(func.count()).select_from(User).join(Role)
                             .where(Role.code == ADMIN, User.is_active.is_(True)))


def create_user(name, email, pass_hash, provider, provider_photo=None, role=None, timezone=None):
    """Toute création reçoit le rôle « utilisateur normal », sauf rôle explicite choisi par un administrateur
    (ou par la commande « flask admin create »). Une inscription ne donne jamais le rôle administrateur.
    created_at est fixé automatiquement en UTC."""
    user = User(id="u" + uuid.uuid4().hex[:16], name=name, email=email, pass_hash=pass_hash, provider=provider,
                provider_photo=provider_photo, role=role or roles.default_role(), timezone=timezone)
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("Un compte existe déjà avec cette adresse e-mail.", 409, "email")
    return user


def record_login(user, browser_timezone=None):
    """Connexion réussie : date en UTC ; le fuseau du navigateur n'est enregistré que si le profil n'en a pas
    (un choix fait dans le profil n'est jamais écrasé)."""
    user.last_login_at = utcnow()
    tz = clean_timezone(browser_timezone)
    if tz and not user.timezone:
        user.timezone = tz
    db.session.commit()


def list_users():
    return db.session.execute(select(User).order_by(User.created_at)).scalars().all()


def _keep_one_admin(target, new_role=None):
    """Refuse toute opération qui retirerait le dernier administrateur actif."""
    if target.is_admin and target.is_active and (new_role is None or new_role.code != ADMIN) and count_admins() < 2:
        raise ApiError("Il doit rester au moins un administrateur actif.", code="last_admin")


def _target(target_id):
    target = db.session.get(User, target_id)
    if not target:
        raise ApiError("Utilisateur introuvable.", 404)
    return target


def change_role(target_id, role_value, me):
    target = _target(target_id)
    if target.id == me.id:  # personne ne modifie son propre rôle par l'API, pas même un administrateur
        raise ApiError("Vous ne pouvez pas modifier votre propre rôle.", 403, code="self_role")
    new_role = roles.role_from_label(role_value)
    _keep_one_admin(target, new_role)
    target.role = new_role
    db.session.commit()
    return target


def set_active(target_id, active, me):
    if not isinstance(active, bool):
        raise ApiError("Valeur invalide pour « active » (vrai ou faux).", field="active")
    target = _target(target_id)
    if target.id == me.id and not active:
        raise ApiError("Vous ne pouvez pas désactiver votre propre compte.", 403, code="self_disable")
    if not active:
        _keep_one_admin(target)
    target.is_active = active
    db.session.commit()
    return target


def delete_user(target_id, me):
    target = db.session.get(User, target_id)
    if not target:
        raise ApiError("Utilisateur introuvable.", 404)
    if target.id == me.id:
        raise ApiError("Vous ne pouvez pas supprimer votre propre compte.")
    _keep_one_admin(target)
    db.session.delete(target)
    db.session.commit()
