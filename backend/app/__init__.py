"""ÉcoSentinelle IoT – Backend Flask (fabrique d'application)."""
import logging
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")  # avant la lecture de la configuration

from flask import Flask  # noqa: E402

from .config import get_config  # noqa: E402
from .extensions import db, migrate, oauth  # noqa: E402


def create_app(config_name=None):
    app = Flask(__name__, static_folder=None)
    app.config.from_object(get_config(config_name))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")

    db.init_app(app)
    migrate.init_app(app, db, directory=str(Path(__file__).resolve().parent.parent / "migrations"))
    oauth.init_app(app)
    from . import models  # noqa: F401  (enregistre les tables auprès de SQLAlchemy / Alembic)

    from .cli import register_cli
    from .routes import register_blueprints
    from .routes.frontend import PROTECTED
    from .security.csrf import init_csrf
    from .security.headers import init_headers
    from .utils.errors import register_error_handlers
    from .utils.logs import setup_logging

    setup_logging(app)
    init_csrf(app)
    register_blueprints(app)
    init_headers(app, PROTECTED)
    register_error_handlers(app)
    register_cli(app)
    # Le planificateur n'est PAS démarré ici (sinon chaque commande « flask … » le lancerait aussi) :
    # wsgi.py le démarre quand le serveur web est lancé, ou « flask tasks run-scheduler » dans un processus dédié.

    if not app.config["DB_CONFIGURED"]:
        app.logger.warning("Base de données non configurée (DB_NAME ou DATABASE_URL absent) : "
                           "les routes de données répondront 503.")
    return app
