"""Émission et vérification des jetons d'e-mail (empreinte SHA-256 en base, usage unique, expiration)."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from flask import current_app
from sqlalchemy import select, update

from ..extensions import db
from ..models.token import AuthToken
from ..utils.errors import ApiError
from ..utils.timeutil import utcnow


def _hash(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue(user, purpose, ttl):
    """Crée un jeton (256 bits aléatoires) et invalide les précédents non utilisés du même type.
    Retourne le jeton en clair : il n'est jamais enregistré, seulement placé dans le lien de l'e-mail."""
    now = utcnow()
    db.session.execute(update(AuthToken).where(AuthToken.user_id == user.id, AuthToken.purpose == purpose,
                                               AuthToken.used_at.is_(None)).values(used_at=now))
    raw = secrets.token_urlsafe(32)
    db.session.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=_hash(raw), created_at=now, expires_at=now + ttl))
    db.session.flush()
    return raw


def _find(raw, purpose):
    if not isinstance(raw, str) or not 20 <= len(raw) <= 200:
        return None
    return db.session.execute(select(AuthToken).where(AuthToken.token_hash == _hash(raw),
                                                      AuthToken.purpose == purpose)).scalar_one_or_none()


def check(raw, purpose):
    """Jeton valide (non utilisé, non expiré) ou ApiError 400 avec un code explicite."""
    tok = _find(raw, purpose)
    if tok is None or tok.used_at is not None:
        raise ApiError("Ce lien n'est pas valide ou a déjà été utilisé.", 400, code="token_invalid")
    if tok.expires_at <= utcnow():
        raise ApiError("Ce lien a expiré. Faites une nouvelle demande.", 400, code="token_expired")
    return tok


def consume(raw, purpose):
    tok = check(raw, purpose)
    tok.used_at = utcnow()
    return tok


def minutes(m):
    return timedelta(minutes=m)


# ---------------------------------------------------------------- codes à 6 chiffres
MAX_CODE_ATTEMPTS = 5


def _code_hmac(user_id, created_at, code):
    """Empreinte d'un code : HMAC-SHA256 avec la clé secrète du serveur (un code à 6 chiffres hashé sans clé
    se retrouverait en essayant le million de valeurs possibles)."""
    key = current_app.config["SECRET_KEY"].encode("utf-8")
    msg = f"{user_id}|{created_at.isoformat()}|{code}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def issue_code(user, purpose, ttl):
    """Code aléatoire sécurisé (secrets) de 6 chiffres ; les codes précédents non utilisés sont invalidés.
    Retourne le code en clair : il n'est jamais enregistré ni journalisé, seulement envoyé par e-mail."""
    return issue_code_with_id(user, purpose, ttl)[0]


def issue_code_with_id(user, purpose, ttl):
    """Comme issue_code, retourne aussi l'identifiant du jeton (lié à la session pour la 2FA)."""
    now = utcnow().replace(microsecond=0)  # DATETIME MySQL à la seconde : l'empreinte doit pouvoir être recalculée
    db.session.execute(update(AuthToken).where(AuthToken.user_id == user.id, AuthToken.purpose == purpose,
                                               AuthToken.used_at.is_(None)).values(used_at=now))
    code = f"{secrets.randbelow(1_000_000):06d}"
    tok = AuthToken(user_id=user.id, purpose=purpose, token_hash=_code_hmac(user.id, now, code),
                    created_at=now, expires_at=now + ttl, attempts=0)
    db.session.add(tok)
    db.session.flush()
    return code, tok.id


def invalidate(user, purpose):
    """Annule les jetons / codes non utilisés d'un type (ex. code jamais reçu suite à un échec SMTP)."""
    db.session.execute(update(AuthToken).where(AuthToken.user_id == user.id, AuthToken.purpose == purpose,
                                               AuthToken.used_at.is_(None)).values(used_at=utcnow()))


def verify_code(user, purpose, code, token_id=None):
    """Code correct, non expiré, non utilisé : jeton consommé. Sinon ApiError (le compteur d'essais est validé).
    token_id : identifiant du code attendu par CE navigateur (2FA) ; un autre code du même compte est refusé.
    Les mises à jour sont conditionnelles (« used_at IS NULL ») : deux requêtes simultanées avec le même code
    ne peuvent pas réussir toutes les deux (pas de rejeu)."""
    tok = None
    if user is not None:
        tok = db.session.execute(select(AuthToken).where(AuthToken.user_id == user.id, AuthToken.purpose == purpose,
                                                         AuthToken.used_at.is_(None))
                                 .order_by(AuthToken.id.desc()).limit(1)).scalar_one_or_none()
    if tok is None or (token_id is not None and tok.id != token_id):
        raise ApiError("Code incorrect ou déjà utilisé. Demandez un nouveau code.", 400, code="code_invalid")
    if tok.expires_at <= utcnow():
        raise ApiError("Ce code a expiré. Demandez un nouveau code.", 400, code="code_expired")
    good = isinstance(code, str) and len(code) == 6 and code.isdigit() and \
        hmac.compare_digest(_code_hmac(tok.user_id, tok.created_at, code), tok.token_hash)
    live = (AuthToken.id == tok.id, AuthToken.used_at.is_(None))
    if not good:
        db.session.execute(update(AuthToken).where(*live).values(attempts=AuthToken.attempts + 1))
        db.session.refresh(tok)
        if tok.attempts >= MAX_CODE_ATTEMPTS:
            # trop d'essais : ce code est définitivement invalidé
            db.session.execute(update(AuthToken).where(*live).values(used_at=utcnow()))
            db.session.commit()
            raise ApiError("Trop d'essais incorrects : ce code est annulé. Demandez un nouveau code.", 400,
                           code="code_locked")
        db.session.commit()
        raise ApiError("Code incorrect.", 400, code="code_invalid")
    if db.session.execute(update(AuthToken).where(*live).values(used_at=utcnow())).rowcount != 1:
        db.session.rollback()  # consommé entre-temps par une autre requête
        raise ApiError("Code incorrect ou déjà utilisé. Demandez un nouveau code.", 400, code="code_invalid")
    db.session.refresh(tok)
    return tok
