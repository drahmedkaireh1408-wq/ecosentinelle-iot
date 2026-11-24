"""Rôles et permissions de l'application."""
from sqlalchemy import select

from ..extensions import db
from ..models.role import PERMISSIONS, ROLES, USER, Permission, Role
from ..utils.errors import ApiError


def get_role(code):
    role = db.session.execute(select(Role).where(Role.code == code)).scalar_one_or_none()
    if role is None:
        raise RuntimeError(f"Rôle « {code} » absent : appliquez les migrations (flask db upgrade).")
    return role


def role_from_label(value):
    """Accepte le libellé du frontend (« Administrateur » / « Utilisateur ») ou le code (admin / user)."""
    for code, (label, _) in ROLES.items():
        if value in (code, label):
            return get_role(code)
    raise ApiError("Rôle inconnu.", field="role")


def default_role():
    """Rôle attribué à toute inscription : jamais administrateur."""
    return get_role(USER)


def sync_reference_data():
    """Insère les rôles et permissions manquants (utilisé par les tests ; la migration 0002 fait de même)."""
    perms = {p.code: p for p in db.session.execute(select(Permission)).scalars()}
    for code, desc in PERMISSIONS.items():
        if code not in perms:
            perms[code] = Permission(code=code, description=desc)
            db.session.add(perms[code])
    for code, (label, codes) in ROLES.items():
        role = db.session.execute(select(Role).where(Role.code == code)).scalar_one_or_none()
        if role is None:
            role = Role(code=code, label=label)
            db.session.add(role)
        role.permissions = [perms[c] for c in codes]
    db.session.commit()
