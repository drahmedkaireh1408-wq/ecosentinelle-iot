"""Point d'entrée.
- Développement : python wsgi.py   (ou : flask --app wsgi run)
- Production (Hetzner) : gunicorn -w 2 -b 127.0.0.1:5000 wsgi:app   (derrière un proxy HTTPS)
"""
import os
import socket
import sys

from app import create_app
from app.tasks.scheduler import init_scheduler

app = create_app()
# Planificateur (SCHEDULER_ENABLED=true) : seulement quand ce module SERT l'application (python wsgi.py ou gunicorn),
# jamais pour une commande « flask --app wsgi … » qui importe aussi ce fichier.
# waitress : « waitress-serve(.exe) » ou « python -m waitress » (argv[0] = …/waitress/__main__.py).
_launcher = sys.argv[0].replace("\\", "/").lower()
if "gunicorn" in os.path.basename(_launcher) or "waitress" in _launcher:
    init_scheduler(app)


def port_in_use(host, port):
    """Sous Windows, le serveur de développement peut s'attacher à un port déjà pris : les requêtes partent alors
    vers l'ancien serveur. On vérifie donc avant de démarrer.
    Une adresse d'écoute « toutes interfaces » (0.0.0.0, ::, vide) n'est pas joignable en tant que destination
    (Windows : erreur 10049) : on teste alors la boucle locale, sinon la garde ne détecterait jamais rien."""
    wildcard = host in ("", "0.0.0.0", "::", "*")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1" if wildcard else host, port)) == 0:
            return True
    # Windows : SO_REUSEADDR (utilisé par le serveur de développement) laisse plusieurs serveurs se lier au même
    # port. Une liaison EXCLUSIVE échoue au contraire si quiconque l'occupe déjà, quelle que soit l'interface.
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("0.0.0.0" if wildcard else host, port))
            except OSError:
                return True
    return False


if __name__ == "__main__":
    host, port = app.config["HOST"], app.config["PORT"]  # PORT et HOST : backend/.env
    if port_in_use(host, port):
        sys.exit(f"Le port {port} est déjà utilisé par un autre serveur (sans doute une ancienne instance de Flask).\n"
                 f"Arrêtez-la (Ctrl+C dans son terminal) puis relancez « python wsgi.py ».")
    init_scheduler(app)
    app.run(host=host, port=port, debug=False)
