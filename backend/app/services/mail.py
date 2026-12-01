"""Envoi RÉEL d'e-mails, par SMTP (Gmail : smtp.gmail.com, port 587, STARTTLS) ou par l'API HTTPS de Resend.

- MAIL_PROVIDER=resend : POST https://api.resend.com/emails (Authorization: Bearer RESEND_API_KEY), utile sur un
  serveur dont les ports SMTP sortants sont bloqués. Toute autre valeur (défaut) : SMTP, comme sur le PC local.
- Identifiants lus uniquement dans backend/.env : SMTP_USERNAME, SMTP_PASSWORD (mot de passe d'application Google),
  ou RESEND_API_KEY ; MAIL_FROM dans les deux cas.
- Rien n'est simulé : sans identifiants -> MailNotConfigured (HTTP 503) ; refus du serveur -> MailSendError (HTTP 502).
- Un envoi n'est considéré comme réussi que si le serveur (SMTP ou Resend) a accepté le message.
"""
import html
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import requests
from flask import current_app

REQUIRED = ("SMTP_USERNAME", "SMTP_PASSWORD", "MAIL_FROM")
REQUIRED_RESEND = ("RESEND_API_KEY", "MAIL_FROM")
RESEND_URL = "https://api.resend.com/emails"


def uses_resend(cfg=None):
    cfg = cfg or current_app.config
    return (cfg.get("MAIL_PROVIDER") or "smtp").strip().lower() == "resend"


class MailNotConfigured(Exception):
    def __init__(self, missing):
        super().__init__("SMTP non configuré : " + ", ".join(missing))
        self.missing = list(missing)


class MailSendError(Exception):
    """transient=True : panne côté serveur/SMTP (connexion coupée, authentification…), pas la faute de l'utilisateur ;
    le compteur anti-abus de la demande peut alors être remboursé. Un destinataire refusé reste compté."""

    def __init__(self, message="", transient=False):
        super().__init__(message)
        self.transient = transient


def missing_settings(cfg=None):
    cfg = cfg or current_app.config
    return [k for k in (REQUIRED_RESEND if uses_resend(cfg) else REQUIRED) if not cfg.get(k)]


def is_configured():
    return not missing_settings()


def require_configured():
    """À appeler AVANT toute écriture qui dépend d'un envoi (ex. création de compte)."""
    missing = missing_settings()
    if missing:
        raise MailNotConfigured(missing)


def _authenticate(s, user, password):
    """smtplib.login() essaie toutes les méthodes annoncées : après le refus 535 de AUTH PLAIN, Gmail coupe la
    connexion pendant l'essai AUTH LOGIN, et seul « SMTPServerDisconnected » remonte (cause réelle masquée, nouvelle
    tentative inutile). Avec PLAIN disponible, une seule méthode est donc utilisée : le refus remonte tel quel."""
    methods = ((getattr(s, "esmtp_features", None) or {}).get("auth") or "").upper().split()
    if "PLAIN" in methods:
        s.user, s.password = user, password
        s.auth("PLAIN", s.auth_plain)  # SMTPAuthenticationError (code 535) si l'identifiant est refusé
    else:
        s.login(user, password)


def smtp_send(cfg, msg):
    """Connexion SMTP chiffrée par STARTTLS (certificat vérifié), authentification, envoi."""
    context = ssl.create_default_context()
    with smtplib.SMTP(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=cfg["SMTP_TIMEOUT"]) as s:
        s.ehlo()
        s.starttls(context=context)
        s.ehlo()
        _authenticate(s, cfg["SMTP_USERNAME"], cfg["SMTP_PASSWORD"])
        refused = s.send_message(msg)
    if refused:  # destinataire refusé par le serveur
        raise MailSendError("destinataire refusé")


def resend_send(cfg, msg):
    """Envoi par l'API HTTPS de Resend (certificat vérifié par requests). Le message déjà construit fournit les champs.
    Coupure réseau -> ConnectionError (une nouvelle tentative, comme en SMTP) ; réponse non 2xx -> MailSendError."""
    payload = {
        "from": cfg["MAIL_FROM"],
        "to": [msg["To"]],
        "subject": msg["Subject"],
        "html": msg.get_body(("html",)).get_content(),
        "text": msg.get_body(("plain",)).get_content(),
    }
    if msg["Bcc"]:
        payload["bcc"] = [a.strip() for a in msg["Bcc"].split(",") if a.strip()]
    try:
        r = requests.post(RESEND_URL, json=payload, timeout=cfg.get("SMTP_TIMEOUT", 20),
                          headers={"Authorization": f"Bearer {cfg['RESEND_API_KEY']}"})
    except (requests.ConnectionError, requests.Timeout) as e:
        raise ConnectionError(f"Resend injoignable ({e.__class__.__name__})") from None
    if 200 <= r.status_code < 300:
        return
    if r.status_code in (401, 403):
        current_app.logger.error("Resend : clé refusée (HTTP %s). Vérifiez RESEND_API_KEY et le domaine de MAIL_FROM.",
                                 r.status_code)
        raise MailSendError("clé Resend refusée", transient=True)
    if r.status_code == 429 or r.status_code >= 500:
        current_app.logger.error("Resend : service indisponible (HTTP %s).", r.status_code)
        raise MailSendError(f"Resend HTTP {r.status_code}", transient=True)
    # 400 / 422 : requête refusée (adresse invalide, expéditeur non vérifié…) ; le message d'erreur ne contient pas la clé
    try:
        detail = (r.json() or {}).get("message", "")
    except ValueError:
        detail = ""
    current_app.logger.error("Resend : envoi refusé (HTTP %s) %s", r.status_code, str(detail)[:200])
    raise MailSendError(f"Resend HTTP {r.status_code}")


def send(to, subject, text, html_body, bcc=None):
    """bcc : destinataires en copie cachée (smtplib retire l'en-tête Bcc avant l'envoi : aucune adresse divulguée)."""
    require_configured()
    cfg = current_app.config
    msg = EmailMessage()
    msg["From"] = cfg["MAIL_FROM"]
    msg["To"] = to
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=cfg["MAIL_FROM"].split("@")[-1].strip("> "))
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    provider = "Resend" if uses_resend(cfg) else "SMTP"
    default_sender = resend_send if provider == "Resend" else smtp_send
    sender = current_app.extensions.get("mail_sender", default_sender)  # remplaçable uniquement par les tests
    try:
        try:
            sender(cfg, msg)
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, ConnectionError, TimeoutError) as e:
            # Gmail coupe parfois la connexion (« Connection unexpectedly closed ») : une seule nouvelle tentative
            current_app.logger.warning("%s : connexion coupée (%s), nouvelle tentative.", provider, e.__class__.__name__)
            sender(cfg, msg)
    except MailSendError:
        raise
    except smtplib.SMTPAuthenticationError as e:
        current_app.logger.error("SMTP : authentification refusée (code %s). Vérifiez SMTP_USERNAME et le mot de "
                                 "passe d'application dans .env.", e.smtp_code)
        raise MailSendError("authentification SMTP refusée", transient=True)
    except smtplib.SMTPRecipientsRefused:
        current_app.logger.error("SMTP : destinataire refusé.")
        raise MailSendError("destinataire refusé")
    except (smtplib.SMTPException, OSError) as e:
        current_app.logger.error("%s : échec de l'envoi (%s).", provider, e.__class__.__name__)
        raise MailSendError(e.__class__.__name__, transient=True)
    current_app.logger.info("E-mail « %s » accepté par %s.", subject, "Resend" if provider == "Resend" else "le serveur SMTP")


# ---------------------------------------------------------------- modèles de messages (fr / en)
def _lang(lang):
    return "en" if lang == "en" else "fr"


def _html(title, intro, link=None, button=None, outro="", code=None):
    btn = (f'<p style="margin:28px 0"><a href="{html.escape(link)}" style="background:#047857;color:#fff;'
           f'padding:12px 22px;border-radius:10px;text-decoration:none;font-weight:600">{html.escape(button)}</a></p>'
           f'<p style="font-size:12px;color:#64748b;word-break:break-all">{html.escape(link)}</p>') if link else ""
    return (f'<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;color:#0f172a">'
            f'<h2 style="color:#047857">ÉcoSentinelle IoT</h2><h3>{html.escape(title)}</h3>'
            f'<p>{html.escape(intro)}</p>'
            + (f'<p style="font-size:32px;font-weight:700;letter-spacing:8px;margin:24px 0;color:#047857">{html.escape(code)}</p>' if code else "")
            + f'{btn}<p style="color:#64748b;font-size:13px">{html.escape(outro)}</p></div>')


def send_verification(user, link, lang="fr"):
    hours = current_app.config["VERIFY_TOKEN_HOURS"]
    if _lang(lang) == "en":
        subject, title = "Confirm your email address", f"Hello {user.name},"
        intro = "Please confirm your email address to activate your ÉcoSentinelle IoT account."
        button, outro = "Confirm my address", f"This link is valid for {hours} hours. If you did not create an account, ignore this email."
    else:
        subject, title = "Confirmez votre adresse e-mail", f"Bonjour {user.name},"
        intro = "Confirmez votre adresse e-mail pour activer votre compte ÉcoSentinelle IoT."
        button, outro = "Confirmer mon adresse", f"Ce lien est valable {hours} heures. Si vous n'avez pas créé de compte, ignorez cet e-mail."
    send(user.email, subject, f"{title}\n\n{intro}\n\n{link}\n\n{outro}", _html(title, intro, link, button, outro))


def send_code(user, code, lang="fr"):
    """Code de vérification à 6 chiffres (le code n'apparaît que dans le message, jamais dans les journaux)."""
    minutes = current_app.config["VERIFY_CODE_MINUTES"]
    if _lang(lang) == "en":
        # le sujet ne contient pas le code : il est journalisé (« E-mail … accepté ») et affiché dans les notifications
        subject, title = "Your ÉcoSentinelle IoT verification code", f"Hello {user.name},"
        intro = f"Your verification code is {code}. Enter it on the sign-in page to confirm your email address."
        outro = f"This code expires in {minutes} minutes and can be used once. If you did not create an account, ignore this email."
    else:
        subject, title = "Votre code de vérification ÉcoSentinelle IoT", f"Bonjour {user.name},"
        intro = f"Votre code de vérification est {code}. Saisissez-le sur la page de connexion pour confirmer votre adresse e-mail."
        outro = f"Ce code expire dans {minutes} minutes et ne peut servir qu'une fois. Si vous n'avez pas créé de compte, ignorez cet e-mail."
    send(user.email, subject, f"{title}\n\n{intro}\n\n{code}\n\n{outro}", _html(title, intro, outro=outro, code=code))


def send_login_code(user, code, lang="fr"):
    """Code 2FA de connexion (sujet sans le code : le sujet est journalisé)."""
    minutes = current_app.config["LOGIN_CODE_MINUTES"]
    if _lang(lang) == "en":
        subject, title = "Your ÉcoSentinelle IoT sign-in code", f"Hello {user.name},"
        intro = f"A sign-in to your account was requested. Your sign-in code is {code}."
        outro = (f"This code expires in {minutes} minutes and can be used once. If you did not try to sign in, "
                 "someone knows your password: change it right away.")
    else:
        subject, title = "Votre code de connexion ÉcoSentinelle IoT", f"Bonjour {user.name},"
        intro = f"Une connexion à votre compte a été demandée. Votre code de connexion est {code}."
        outro = (f"Ce code expire dans {minutes} minutes et ne peut servir qu'une fois. Si vous n'avez pas tenté de vous "
                 "connecter, quelqu'un connaît votre mot de passe : changez-le sans attendre.")
    send(user.email, subject, f"{title}\n\n{intro}\n\n{code}\n\n{outro}", _html(title, intro, outro=outro, code=code))


def send_account_exists(user, lang="fr"):
    """Inscription tentée avec une adresse déjà enregistrée : seul le propriétaire de l'adresse est informé."""
    if _lang(lang) == "en":
        subject, title = "Sign-up attempt with your address", f"Hello {user.name},"
        intro = "Someone tried to create an ÉcoSentinelle IoT account with your email address, which already has an account."
        outro = "If it was you, simply sign in (or use “Forgot password?”). Otherwise, you can ignore this email."
    else:
        subject, title = "Tentative d'inscription avec votre adresse", f"Bonjour {user.name},"
        intro = "Quelqu'un a tenté de créer un compte ÉcoSentinelle IoT avec votre adresse e-mail, qui possède déjà un compte."
        outro = "Si c'était vous, connectez-vous simplement (ou utilisez « Mot de passe oublié ? »). Sinon, ignorez cet e-mail."
    send(user.email, subject, f"{title}\n\n{intro}\n\n{outro}", _html(title, intro, outro=outro))


def send_reset(user, link, lang="fr"):
    minutes = current_app.config["RESET_TOKEN_MINUTES"]
    if _lang(lang) == "en":
        subject, title = "Reset your password", f"Hello {user.name},"
        intro = "A password reset was requested for your ÉcoSentinelle IoT account."
        button = "Choose a new password"
        outro = f"This link can be used once and expires in {minutes} minutes. If you did not request it, ignore this email: your password is unchanged."
    else:
        subject, title = "Réinitialisation de votre mot de passe", f"Bonjour {user.name},"
        intro = "Une réinitialisation du mot de passe a été demandée pour votre compte ÉcoSentinelle IoT."
        button = "Choisir un nouveau mot de passe"
        outro = f"Ce lien ne peut servir qu'une fois et expire dans {minutes} minutes. Si vous n'êtes pas à l'origine de cette demande, ignorez cet e-mail : votre mot de passe reste inchangé."
    send(user.email, subject, f"{title}\n\n{intro}\n\n{link}\n\n{outro}", _html(title, intro, link, button, outro))


def send_password_changed(user, lang="fr"):
    if _lang(lang) == "en":
        subject, title = "Your password was changed", f"Hello {user.name},"
        intro = "The password of your ÉcoSentinelle IoT account has just been changed. All other sessions were signed out."
        outro = "If you did not make this change, reset your password immediately and contact the administrator."
    else:
        subject, title = "Votre mot de passe a été modifié", f"Bonjour {user.name},"
        intro = "Le mot de passe de votre compte ÉcoSentinelle IoT vient d'être modifié. Toutes les autres sessions ont été déconnectées."
        outro = "Si vous n'êtes pas à l'origine de ce changement, réinitialisez immédiatement votre mot de passe et contactez l'administrateur."
    send(user.email, subject, f"{title}\n\n{intro}\n\n{outro}", _html(title, intro, outro=outro))


UNITS = {"temp": "°C", "hum": "%", "aqi": "", "wind": "km/h", "rain": "mm", "press": "hPa", "dir": "°"}
LEVEL_FR = {"info": "Information", "warning": "Attention", "critical": "Critique"}


def local_time(dt):
    """Instant UTC (naïf) affiché dans le fuseau de l'application (APP_TIMEZONE, Africa/Djibouti par défaut)."""
    from datetime import timezone
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(current_app.config.get("APP_TIMEZONE", "Africa/Djibouti"))
    return dt.replace(tzinfo=timezone.utc).astimezone(zone).strftime("%d/%m/%Y %H:%M:%S") + f" ({zone.key})"


def send_alert(alert, recipients):
    """Alerte environnementale envoyée en une fois aux administrateurs (copie cachée)."""
    level = LEVEL_FR.get(alert.level, alert.level)
    subject = f"[ÉcoSentinelle IoT] {level} : {alert.title}"
    when = local_time(alert.created_at)
    lines = [f"Niveau : {level}", f"Module : {alert.device_id or '—'}", f"Date : {when}"]
    if alert.metric and alert.value is not None:
        unit = UNITS.get(alert.metric, "")
        lines.append(f"Valeur mesurée : {alert.value:g} {unit}".rstrip())
        if alert.threshold is not None:
            lines.append(f"Seuil configuré : {alert.threshold:g} {unit}".rstrip())
    link = f"{current_app.config['BASE_URL']}/dashboard.html#alerts"
    intro = " — ".join(lines)
    outro = ("Une seule notification est envoyée par incident : vous serez de nouveau prévenu seulement si la situation "
             "s'aggrave ou si un nouvel incident survient. Acquittez l'alerte depuis le tableau de bord.")
    send(current_app.config["MAIL_FROM"], subject, f"{alert.title}\n\n" + "\n".join(lines) + f"\n\n{link}\n\n{outro}",
         _html(alert.title, intro, link, "Ouvrir les alertes", outro), bcc=recipients)


def send_test(to):
    send(to, "Test d'envoi ÉcoSentinelle IoT",
         "Cet e-mail confirme que l'envoi SMTP d'ÉcoSentinelle IoT fonctionne.",
         _html("Test d'envoi", "Cet e-mail confirme que l'envoi SMTP d'ÉcoSentinelle IoT fonctionne."))
