"""Comptes utilisateurs de l'application et identités OAuth."""
from sqlalchemy.dialects import mysql

from ..extensions import db
from ..utils.timeutil import to_ms, utcnow
from .role import ADMIN

# Libellés de rôle attendus par le frontend (js/auth.js, js/dashboard.js)
ROLE_ADMIN = "Administrateur"
ROLE_USER = "Utilisateur"


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.String(32), primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(254), nullable=False, unique=True)
    pass_hash = db.Column(db.String(255))  # NULL : compte créé via un fournisseur externe
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False, index=True)
    provider = db.Column(db.String(20), nullable=False, default="email")
    photo = db.Column(db.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"))  # data URL ≤ 400 Ko
    provider_photo = db.Column(db.String(600))
    # incrémenté à chaque changement de mot de passe : invalide les autres sessions
    session_version = db.Column(db.Integer, nullable=False, default=0)
    # Dates en UTC (DATETIME sans fuseau) ; le navigateur les affiche dans le fuseau de l'utilisateur
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime)               # dernière connexion réussie
    timezone = db.Column(db.String(64))                  # fuseau IANA, ex. « Africa/Djibouti »
    country = db.Column(db.String(2))                    # pays de résidence, code ISO 3166-1 alpha-2, ex. « DJ »
    email_verified_at = db.Column(db.DateTime)           # NULL : adresse non vérifiée, connexion refusée
    # compte désactivé par un administrateur : connexion refusée, sessions en cours fermées
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())

    role = db.relationship("Role", lazy="joined")
    identities = db.relationship("Identity", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)

    @property
    def is_admin(self):
        return self.role is not None and self.role.code == ADMIN

    @property
    def permission_codes(self):
        return sorted(p.code for p in self.role.permissions) if self.role else []

    def has_permission(self, code):
        return self.role is not None and any(p.code == code for p in self.role.permissions)

    def to_json(self):
        """Format attendu par js/auth.js (role = libellé), complété par les permissions."""
        return {
            "id": self.id, "name": self.name, "email": self.email, "role": self.role.label if self.role else None,
            "permissions": self.permission_codes, "provider": self.provider,
            "photo": self.photo or self.provider_photo or "", "created": to_ms(self.created_at),
            "lastLogin": to_ms(self.last_login_at), "timezone": self.timezone, "country": self.country,
            "emailVerified": self.email_verified_at is not None, "active": bool(self.is_active),
            "has_password": bool(self.pass_hash),
            "googleLinked": any(i.provider == "google" for i in self.identities),
        }


class Identity(db.Model):
    __tablename__ = "identities"

    provider = db.Column(db.String(20), primary_key=True)
    subject = db.Column(db.String(255), primary_key=True)
    user_id = db.Column(db.String(32), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    user = db.relationship("User", back_populates="identities")
