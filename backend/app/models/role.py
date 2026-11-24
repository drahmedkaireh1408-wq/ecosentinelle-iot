"""Rôles et permissions de l'APPLICATION (sans rapport avec les comptes MySQL)."""
from ..extensions import db

ADMIN, USER = "admin", "user"

# code -> description (référence ; insérée en base par la migration 0002)
PERMISSIONS = {
    "users.manage": "Gérer les utilisateurs et leurs rôles",
    "stations.manage": "Ajouter, modifier et supprimer des stations",
    "sensors.manage": "Gérer les capteurs",
    "thresholds.manage": "Configurer les seuils des alertes",
    "alerts.manage": "Gérer les alertes",
    "settings.manage": "Gérer les paramètres autorisés de l'application",
    "dashboard.view": "Consulter le tableau de bord",
    "measures.view": "Visualiser les mesures environnementales",
    "history.view": "Consulter les graphiques et les historiques",
    "notifications.view": "Recevoir et consulter les notifications",
    "profile.edit": "Modifier les informations autorisées de son propre profil",
}
USER_PERMISSIONS = ("dashboard.view", "measures.view", "history.view", "notifications.view", "profile.edit")
# code -> (libellé affiché par le frontend, permissions)
ROLES = {
    ADMIN: ("Administrateur", tuple(PERMISSIONS)),
    USER: ("Utilisateur", USER_PERMISSIONS),
}

role_permissions = db.Table(
    "role_permissions",
    db.Column("role_id", db.Integer, db.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    db.Column("permission_id", db.Integer, db.ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)


class Role(db.Model):
    __tablename__ = "roles"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    code = db.Column(db.String(20), nullable=False, unique=True)   # admin | user
    label = db.Column(db.String(40), nullable=False)               # Administrateur | Utilisateur

    permissions = db.relationship("Permission", secondary=role_permissions, lazy="selectin", back_populates="roles")


class Permission(db.Model):
    __tablename__ = "permissions"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    description = db.Column(db.String(200), nullable=False)

    roles = db.relationship("Role", secondary=role_permissions, back_populates="permissions")
