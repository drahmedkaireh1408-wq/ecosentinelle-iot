"""Limitation de fréquence PERSISTANTE (table rate_limit_hits) : partagée entre tous les processus / serveurs
qui utilisent la même base, et conservée après un redémarrage. Aucune clé n'est stockée en clair (HMAC-SHA256).

Chaque écriture est validée immédiatement (commit) : les appels se font en début de requête, avant toute
modification métier, pour qu'une tentative refusée soit comptée même si la requête échoue ensuite."""
import hashlib
import hmac
import math
from datetime import timedelta

from flask import current_app
from sqlalchemy import delete, func, select

from ..extensions import db
from ..models.ratelimit import RateLimitHit
from ..utils.timeutil import utcnow


class DbLimiter:
    def __init__(self, bucket, max_fails=5, window=15 * 60):
        self.bucket, self.max_fails, self.window = bucket, max_fails, window

    def _hash(self, key):
        secret = current_app.config["SECRET_KEY"].encode("utf-8")
        return hmac.new(secret, f"{self.bucket}|{key!r}".encode("utf-8"), hashlib.sha256).hexdigest()

    def _since(self):
        return utcnow() - timedelta(seconds=self.window)

    def _hits(self, key):
        return select(RateLimitHit.created_at).where(RateLimitHit.bucket == self.bucket,
                                                     RateLimitHit.key_hash == self._hash(key),
                                                     RateLimitHit.created_at > self._since())

    def count(self, key):
        return db.session.execute(select(func.count()).select_from(self._hits(key).subquery())).scalar_one()

    def is_locked(self, key):
        return self.count(key) >= self.max_fails

    def retry_after(self, key):
        """Secondes avant qu'une nouvelle tentative soit acceptée (0 si elle l'est déjà)."""
        hits = db.session.execute(self._hits(key).order_by(RateLimitHit.created_at.desc())).scalars().all()
        if len(hits) < self.max_fails:
            return 0
        oldest_blocking = hits[self.max_fails - 1]
        return max(1, math.ceil((oldest_blocking + timedelta(seconds=self.window) - utcnow()).total_seconds()))

    def record_fail(self, key):
        db.session.execute(delete(RateLimitHit).where(RateLimitHit.bucket == self.bucket,
                                                      RateLimitHit.created_at <= self._since()))  # purge
        db.session.add(RateLimitHit(bucket=self.bucket, key_hash=self._hash(key), created_at=utcnow()))
        db.session.commit()

    def refund(self, key):
        """Annule UNE tentative (la plus récente) : échec d'envoi dû au serveur, pas à l'utilisateur."""
        h = self._hash(key)
        row = db.session.execute(select(RateLimitHit).where(RateLimitHit.bucket == self.bucket, RateLimitHit.key_hash == h)
                                 .order_by(RateLimitHit.created_at.desc()).limit(1)).scalar_one_or_none()
        if row is not None:
            db.session.delete(row)
            db.session.commit()

    def reset(self, key):
        db.session.execute(delete(RateLimitHit).where(RateLimitHit.bucket == self.bucket,
                                                      RateLimitHit.key_hash == self._hash(key)))
        db.session.commit()

    def clear(self):
        """Vide ce compteur (tests et administration)."""
        db.session.execute(delete(RateLimitHit).where(RateLimitHit.bucket == self.bucket))
        db.session.commit()


RateLimiter = LoginLimiter = DbLimiter  # anciens noms conservés

login_limiter = DbLimiter("login", max_fails=5, window=15 * 60)                 # 5 mots de passe faux / 15 min (IP + e-mail)
# Demandes envoyant un e-mail ou testant un jeton : limitées par adresse et par IP
mail_by_email = DbLimiter("mail_email", max_fails=3, window=15 * 60)            # 3 e-mails / 15 min pour une même adresse
mail_by_ip = DbLimiter("mail_ip", max_fails=10, window=60 * 60)                 # 10 e-mails / heure pour une même IP
token_by_ip = DbLimiter("token_ip", max_fails=20, window=15 * 60)               # 20 essais de jeton / 15 min pour une même IP
# Code de vérification de l'inscription
code_cooldown = DbLimiter("verify_cooldown", max_fails=1, window=60)            # 1 envoi par minute pour une même adresse
code_by_email = DbLimiter("verify_try", max_fails=10, window=15 * 60)           # 10 essais / 15 min pour une même adresse
code_send_by_email = DbLimiter("verify_send", max_fails=3, window=15 * 60)      # 3 envois / 15 min pour une même adresse
# Code 2FA de connexion (clé : identifiant du compte)
login2fa_cooldown = DbLimiter("l2fa_cooldown", max_fails=1, window=60)          # 60 s entre deux envois
login2fa_send = DbLimiter("l2fa_send", max_fails=5, window=15 * 60)             # 5 envois / 15 min par compte
login2fa_try = DbLimiter("l2fa_try", max_fails=10, window=15 * 60)              # 10 essais / 15 min par compte (tous codes)

ALL = (login_limiter, mail_by_email, mail_by_ip, token_by_ip, code_cooldown, code_by_email, code_send_by_email,
       login2fa_cooldown, login2fa_send, login2fa_try)
