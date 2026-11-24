"""Limitation de fréquence persistante (partagée entre processus et conservée après un redémarrage).
Une ligne par tentative ; la clé (adresse IP, e-mail, identifiant…) n'est jamais stockée en clair : seule son
empreinte HMAC-SHA256 l'est. Les lignes plus anciennes que la fenêtre de leur compteur sont purgées au fil de l'eau."""
from ..extensions import db
from ..utils.timeutil import utcnow


class RateLimitHit(db.Model):
    __tablename__ = "rate_limit_hits"
    __table_args__ = (db.Index("ix_rate_limit_hits_lookup", "bucket", "key_hash", "created_at"),
                      db.Index("ix_rate_limit_hits_purge", "bucket", "created_at"))

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    bucket = db.Column(db.String(32), nullable=False)        # nom du compteur (ex. login_2fa_send)
    key_hash = db.Column(db.String(64), nullable=False)      # HMAC-SHA256 de la clé
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
