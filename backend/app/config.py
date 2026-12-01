"""Configuration par environnement (development, testing, production).

Les valeurs viennent des variables d'environnement (fichier .env chargé par create_app).
"""
import os
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote_plus

from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool

# Wampserver configure MyISAM par défaut, qui n'applique pas les clés étrangères : InnoDB imposé par session
MYSQL_SESSION = {"connect_args": {"init_command": "SET SESSION default_storage_engine=InnoDB"}}

BACKEND_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BACKEND_DIR / "instance"


def _env(name, default=None):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _bool(name, default=False):
    return str(_env(name, default)).strip().lower() in ("1", "true", "yes", "on")


def database_url():
    """URL SQLAlchemy de la base MySQL, ou None si elle n'est pas encore configurée."""
    explicit = _env("DATABASE_URL")
    if explicit:
        return explicit
    name = _env("DB_NAME")
    if not name:
        return None
    user, pw = quote_plus(_env("DB_USER", "root")), quote_plus(_env("DB_PASSWORD", ""))
    host, port = _env("DB_HOST", "127.0.0.1"), _env("DB_PORT", "3306")
    return f"mysql+pymysql://{user}:{pw}@{host}:{port}/{name}?charset=utf8mb4"


def dev_secret_key():
    """Clé de développement persistante, hors du dossier public (backend/instance, ignoré par Git)."""
    INSTANCE_DIR.mkdir(exist_ok=True)
    f = INSTANCE_DIR / ".secret_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        try:
            f.chmod(0o600)
        except OSError:
            pass
    return f.read_text().strip()


class Config:
    def __init__(self):
        url = database_url()
        self.DB_CONFIGURED = url is not None
        # Si la base n'est pas configurée, l'URL n'est jamais utilisée : une garde renvoie 503 avant toute requête.
        self.SQLALCHEMY_DATABASE_URI = url or "mysql+pymysql://non-configure@127.0.0.1/non_configure"
        self.SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280,
                                          **(MYSQL_SESSION if self.SQLALCHEMY_DATABASE_URI.startswith("mysql") else {})}
        self.SQLALCHEMY_TRACK_MODIFICATIONS = False

        self.BASE_URL = _env("BASE_URL", "http://localhost:5000").rstrip("/")
        self.IS_HTTPS = self.BASE_URL.startswith("https://")
        self.SECRET_KEY = _env("SECRET_KEY")
        self.SESSION_COOKIE_NAME = "ecosentinelle_session"
        self.SESSION_COOKIE_HTTPONLY = True
        self.SESSION_COOKIE_SECURE = self.IS_HTTPS
        self.SESSION_COOKIE_SAMESITE = "Lax"  # requis pour le retour des fournisseurs OAuth
        self.SESSION_REMEMBER = 30 * 24 * 3600  # « Rester connecté »
        self.SESSION_DEFAULT = 12 * 3600       # session de navigateur, plafonnée côté serveur
        self.PERMANENT_SESSION_LIFETIME = timedelta(seconds=self.SESSION_REMEMBER)
        self.MAX_CONTENT_LENGTH = 1024 * 1024

        self.FRONTEND_DIR = Path(_env("FRONTEND_DIR", BACKEND_DIR.parent)).resolve()
        self.SENSOR_ONLINE_MAX_AGE = int(_env("SENSOR_ONLINE_MAX_AGE", 120))
        self.SCHEDULER_ENABLED = _bool("SCHEDULER_ENABLED", False)
        self.OFFLINE_CHECK_INTERVAL = int(_env("OFFLINE_CHECK_INTERVAL", 60))
        self.ARCHIVE_AFTER_DAYS = int(_env("ARCHIVE_AFTER_DAYS", 0))  # 0 = archivage désactivé
        # Fuseau d'affichage côté serveur (e-mails, planification). Les instants restent stockés en UTC.
        self.APP_TIMEZONE = _env("APP_TIMEZONE", "Africa/Djibouti")
        self.LOG_DIR = Path(_env("LOG_DIR", INSTANCE_DIR / "logs"))

        # E-mails (SMTP Gmail : port 587 + STARTTLS). Aucun envoi n'est simulé : sans identifiants, erreur 503.
        self.SMTP_HOST = _env("SMTP_HOST", "smtp.gmail.com")
        self.SMTP_PORT = int(_env("SMTP_PORT", 587))
        self.SMTP_USERNAME = _env("SMTP_USERNAME")
        self.SMTP_PASSWORD = _env("SMTP_PASSWORD")
        self.MAIL_FROM = _env("MAIL_FROM")
        self.SMTP_TIMEOUT = int(_env("SMTP_TIMEOUT", 20))
        # « resend » : envoi par l'API HTTPS de Resend (serveur sans SMTP sortant) ; toute autre valeur : SMTP (PC local)
        self.MAIL_PROVIDER = (_env("MAIL_PROVIDER", "smtp") or "smtp").strip().lower()
        self.RESEND_API_KEY = _env("RESEND_API_KEY")
        self.RESET_TOKEN_MINUTES = 15          # lien de réinitialisation : 15 minutes, usage unique
        self.VERIFY_TOKEN_HOURS = 24           # ancien lien de vérification (encore accepté jusqu'à expiration)
        self.VERIFY_CODE_MINUTES = 5           # code de vérification à 6 chiffres : 5 minutes
        self.LOGIN_CODE_MINUTES = 5            # code 2FA de connexion à 6 chiffres : 5 minutes

        # Google OAuth 2.0 / OpenID Connect (Authorization Code Flow). Jamais exposés au frontend ni journalisés.
        # Sans identifiants, la connexion Google est simplement indisponible (aucune simulation).
        # Interrupteur de réactivation : tant qu'il est faux (défaut), les routes /auth/google/* répondent 404 et
        # aucun client OAuth n'est enregistré, même si des identifiants sont présents dans .env.
        self.GOOGLE_OAUTH_ENABLED = _bool("GOOGLE_OAUTH_ENABLED", False)
        self.GOOGLE_CLIENT_ID = _env("GOOGLE_CLIENT_ID")
        self.GOOGLE_CLIENT_SECRET = _env("GOOGLE_CLIENT_SECRET")
        # URI de retour déclarée dans Google Cloud ; par défaut <BASE_URL>/auth/google/callback
        self.GOOGLE_REDIRECT_URI = _env("GOOGLE_REDIRECT_URI") or f"{self.BASE_URL}/auth/google/callback"
        self.HOST = _env("HOST", "127.0.0.1")
        self.PORT = int(_env("PORT", 5000))


class DevelopmentConfig(Config):
    def __init__(self):
        super().__init__()
        self.DEBUG = False  # le débogueur Werkzeug exécute du code à distance : jamais activé par défaut
        self.SECRET_KEY = self.SECRET_KEY or dev_secret_key()


class TestingConfig(Config):
    def __init__(self):
        super().__init__()
        self.TESTING = True
        self.DB_CONFIGURED = True
        test_url = _env("TEST_DATABASE_URL")
        if test_url:
            # Les tests créent puis suppriment toutes les tables : jamais sur la base de l'application.
            name = make_url(test_url).database or ""
            if not name.endswith("_test") or name == _env("DB_NAME"):
                raise RuntimeError("TEST_DATABASE_URL doit viser une base dédiée dont le nom finit par « _test ».")
            self.SQLALCHEMY_DATABASE_URI = test_url
            self.SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True,
                                              **(MYSQL_SESSION if test_url.startswith("mysql") else {})}
        else:
            self.SQLALCHEMY_DATABASE_URI = "sqlite://"  # base en mémoire, détruite à la fin de chaque test
            self.SQLALCHEMY_ENGINE_OPTIONS = {"poolclass": StaticPool, "connect_args": {"check_same_thread": False}}
        self.SECRET_KEY = "cle-de-test"
        self.SCHEDULER_ENABLED = False
        self.ARCHIVE_AFTER_DAYS = 0          # indépendant du .env local : chaque test l'active explicitement


class ProductionConfig(Config):
    def __init__(self):
        super().__init__()
        if not self.SECRET_KEY:
            raise RuntimeError("SECRET_KEY est obligatoire en production.")
        self.SESSION_COOKIE_SECURE = True


CONFIGS = {"development": DevelopmentConfig, "testing": TestingConfig, "production": ProductionConfig}


def get_config(name=None):
    name = name or _env("FLASK_ENV_NAME", "development")
    if name not in CONFIGS:
        raise RuntimeError(f"Environnement inconnu : {name}")
    return CONFIGS[name]()
