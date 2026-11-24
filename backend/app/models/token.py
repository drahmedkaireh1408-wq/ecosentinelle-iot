"""Jetons envoyés par e-mail (vérification de l'adresse, réinitialisation du mot de passe).
Seule l'empreinte SHA-256 du jeton est stockée : le jeton lui-même n'existe que dans le lien de l'e-mail."""
from ..extensions import db
from ..utils.timeutil import utcnow

VERIFY_EMAIL = "verify_email"      # ancien lien de vérification (accepté jusqu'à son expiration)
VERIFY_CODE = "verify_code"        # code à 6 chiffres envoyé à l'inscription (5 minutes)
LOGIN_2FA = "login_2fa"            # code à 6 chiffres envoyé à chaque connexion (2FA, 5 minutes) — distinct du précédent
RESET_PASSWORD = "reset_password"


class AuthToken(db.Model):
    __tablename__ = "auth_tokens"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.String(32), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = db.Column(db.String(20), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)   # SHA-256 hexadécimal
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)                                     # usage unique
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")  # essais erronés (codes)

    user = db.relationship("User")
