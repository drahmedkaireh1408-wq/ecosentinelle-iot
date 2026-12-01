"""Journalisation : fichier tournant dans backend/instance/logs (hors du dossier public) et masquage des secrets.

Filet de sécurité : même si une exception ou un message contenait une valeur secrète de la configuration
(mot de passe SMTP ou MySQL, SECRET_KEY, secret OAuth), elle est remplacée par « *** » avant d'être écrite.
"""
import logging
import re
from logging.handlers import RotatingFileHandler

SECRET_KEYS = ("SMTP_PASSWORD", "RESEND_API_KEY", "SECRET_KEY", "DB_PASSWORD", "GOOGLE_CLIENT_SECRET")
_secrets = set()
# « password=… », « key: … » éventuels dans un message (ex. URL de base de données)
_PATTERN = re.compile(r"(?i)((?:password|passwd|pwd|secret|x-device-key)\s*[=:]\s*)([^\s,;&'\"]+)")
_URL_PW = re.compile(r"(://[^:/@\s]+:)([^@\s]+)(@)")


def register_secrets(cfg):
    import os
    for k in SECRET_KEYS:
        v = cfg.get(k) or os.environ.get(k)
        if isinstance(v, str) and len(v) >= 6:
            _secrets.add(v)


def redact(text):
    s = str(text)
    for v in _secrets:
        if v in s:
            s = s.replace(v, "***")
    s = _URL_PW.sub(r"\1***\3", s)
    return _PATTERN.sub(r"\1***", s)


class RedactFilter(logging.Filter):
    def filter(self, record):
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = redact(msg)
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if clean != msg:
            record.msg, record.args = clean, None
        return True


def setup_logging(app):
    import sys
    register_secrets(app.config)
    root = logging.getLogger()
    # tests : jamais d'écriture dans le journal de production (certains tests créent l'application en mode développement)
    if app.config.get("TESTING") or "pytest" in sys.modules:
        for h in root.handlers:
            if not any(isinstance(f, RedactFilter) for f in h.filters):
                h.addFilter(RedactFilter())
        return
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        try:
            app.config["LOG_DIR"].mkdir(parents=True, exist_ok=True)
            fh = RotatingFileHandler(app.config["LOG_DIR"] / "ecosentinelle.log", maxBytes=5 * 1024 * 1024,
                                     backupCount=5, encoding="utf-8")
            fh.setLevel(logging.INFO)
            fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s"))
            root.addHandler(fh)
        except OSError as e:
            app.logger.warning("Journal fichier indisponible (%s) : journalisation console uniquement.", e.__class__.__name__)
    for h in root.handlers:
        if not any(isinstance(f, RedactFilter) for f in h.filters):
            h.addFilter(RedactFilter())
