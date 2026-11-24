"""Erreurs d'API et gestionnaires : réponses JSON, jamais de détail technique côté client."""
from flask import current_app, jsonify, request
from sqlalchemy.exc import OperationalError


class ApiError(Exception):
    def __init__(self, msg, status=400, field=None, code=None):
        super().__init__(msg)
        self.msg, self.status, self.field, self.code = msg, status, field, code


def register_error_handlers(app):
    from ..services.mail import MailNotConfigured, MailSendError

    @app.errorhandler(ApiError)
    def on_api_error(e):
        body = {"error": e.msg, "field": e.field}
        if e.code:
            body["code"] = e.code
        return jsonify(body), e.status

    @app.errorhandler(MailNotConfigured)
    def on_mail_not_configured(e):
        # noms des variables manquantes seulement (jamais leurs valeurs)
        return jsonify(error="L'envoi d'e-mails n'est pas configuré sur le serveur. Contactez l'administrateur.",
                       code="smtp_not_configured", missing=e.missing), 503

    @app.errorhandler(MailSendError)
    def on_mail_failed(e):
        return jsonify(error="Le serveur d'e-mails a refusé l'envoi. Réessayez plus tard.", code="smtp_failed"), 502

    @app.errorhandler(OperationalError)
    def on_db_unavailable(e):
        current_app.logger.error("Base de données indisponible : %s", e.__class__.__name__)
        return jsonify(error="Base de données indisponible. Réessayez plus tard."), 503

    @app.errorhandler(404)
    def on_404(e):
        return (jsonify(error="Introuvable."), 404) if request.path.startswith("/api/") else ("Introuvable.", 404)

    @app.errorhandler(405)
    def on_405(e):
        return jsonify(error="Méthode non autorisée."), 405

    @app.errorhandler(Exception)
    def on_error(e):
        if hasattr(e, "code") and isinstance(e.code, int) and e.code < 500:
            return jsonify(error="Requête invalide."), e.code
        current_app.logger.exception("Erreur interne")
        return jsonify(error="Erreur du serveur. Réessayez plus tard."), 500
