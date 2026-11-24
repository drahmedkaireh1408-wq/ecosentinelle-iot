"""Commandes d'administration : flask --app wsgi <groupe> <commande>.
Elles agissent sur la base configurée : à n'utiliser qu'après la mise en place de MySQL."""
import re

import click
from flask import current_app
from flask.cli import AppGroup
from sqlalchemy import func, select
from werkzeug.security import generate_password_hash

from .extensions import db
from .models.device import METRICS, Device, Sensor
from .models.role import ADMIN
from .security.devices import generate_device_key, hash_device_key
from .services import roles
from .services import users as user_service
from .services import mail
from .utils.errors import ApiError
from .utils.timeutil import utcnow
from .utils.validation import clean_email, clean_name
from .tasks.jobs import JOBS
from .tasks.jobs import run_job as run_job_locked
from .tasks.scheduler import run_blocking

devices_cli = AppGroup("devices", help="Modules ESP32.")
tasks_cli = AppGroup("tasks", help="Tâches automatiques.")
admin_cli = AppGroup("admin", help="Comptes administrateurs de l'application (pas les comptes MySQL).")


def _admin_password():
    """Saisie masquée et confirmée ; jamais en argument (historique du terminal) ni en clair en base."""
    pw = click.prompt("Mot de passe administrateur (saisie masquée, 12 caractères minimum)",
                      hide_input=True, confirmation_prompt="Confirmez le mot de passe")
    if not 12 <= len(pw) <= 128:
        raise click.ClickException("Le mot de passe doit contenir entre 12 et 128 caractères.")
    if not (re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw)):
        raise click.ClickException("Le mot de passe doit mélanger minuscules, majuscules et chiffres.")
    return pw


@admin_cli.command("create")
@click.option("--email", required=True, help="Adresse e-mail du compte administrateur.")
@click.option("--name", required=True, help="Nom complet.")
def create_admin(email, name):
    """Crée un compte administrateur ; le mot de passe est demandé de façon masquée."""
    try:
        email, name = clean_email(email), clean_name(name)
    except ApiError as e:
        raise click.ClickException(e.msg)
    if user_service.by_email(email):
        raise click.ClickException("Un compte existe déjà avec cette adresse e-mail (voir « flask admin promote »).")
    pw = _admin_password()
    user = user_service.create_user(name, email, generate_password_hash(pw), "email", role=roles.get_role(ADMIN))
    user.email_verified_at = utcnow()  # compte créé par l'opérateur du serveur lui-même
    db.session.commit()
    click.echo(f"Compte administrateur créé : {user.email} (seul le hachage du mot de passe est enregistré).")


@admin_cli.command("promote")
@click.option("--email", required=True)
def promote_admin(email):
    """Donne le rôle administrateur à un compte existant."""
    user = user_service.by_email(email.strip().lower())
    if not user:
        raise click.ClickException("Compte introuvable.")
    user.role = roles.get_role(ADMIN)
    db.session.commit()
    click.echo(f"{user.email} est maintenant administrateur.")


@admin_cli.command("list")
def list_admins():
    for u in user_service.list_users():
        if u.is_admin:
            click.echo(f"{u.email}\t{u.name}")


@devices_cli.command("add")
@click.argument("device_id")
@click.option("--name", required=True, help="Nom du module, ex. « Station Balbala ».")
@click.option("--sensor", "sensors", multiple=True, help="grandeur:modèle:nom, ex. temp:DHT22:Capteur température")
def add_device(device_id, name, sensors):
    """Enregistre un module et affiche sa clé (une seule fois)."""
    if db.session.get(Device, device_id):
        raise click.ClickException("Ce module existe déjà.")
    key = generate_device_key()
    device = Device(id=device_id, name=name, key_hash=hash_device_key(key))
    for spec in sensors:
        metric, model, sname = (spec.split(":", 2) + ["", ""])[:3]
        if metric not in METRICS or not model:
            raise click.ClickException(f"Capteur invalide : {spec} (grandeurs : {', '.join(METRICS)})")
        device.sensors.append(Sensor(metric=metric, model=model, name=sname or f"Capteur {metric}"))
    db.session.add(device)
    db.session.commit()
    click.echo(f"Module {device_id} enregistré. Clé à programmer dans l'ESP32 (non récupérable) :\n{key}")


@devices_cli.command("list")
def list_devices():
    for d in db.session.execute(select(Device).order_by(Device.id)).scalars():
        click.echo(f"{d.id}\t{d.name}\tdernière mesure : {d.last_seen or 'jamais'}\t"
                   f"capteurs : {', '.join(s.metric for s in d.sensors) or 'aucun'}")


@tasks_cli.command("run")
@click.argument("job", type=click.Choice(sorted(JOBS)))
def run_job(job):
    """Exécute une tâche une fois (sous verrou : jamais en même temps que le planificateur)."""
    n = run_job_locked(job)
    click.echo(f"{job} : déjà en cours ailleurs, rien n'a été fait." if n is None else f"{job} : {n} élément(s) traité(s).")


@tasks_cli.command("status")
@click.option("--limit", default=15, show_default=True)
def tasks_status(limit):
    """Dernières exécutions des tâches planifiées (table task_runs) et volumes des tables d'archivage."""
    from .models import HourlySummary, Measure, MeasureArchive, TaskRun
    for r in db.session.execute(select(TaskRun).order_by(TaskRun.id.desc()).limit(limit)).scalars():
        click.echo(f"{r.started_at:%Y-%m-%d %H:%M:%S} UTC  {r.name:<18} {r.status:<11} "
                   f"{'' if r.items is None else r.items:>6}  {r.detail or ''}")
    count = lambda m: db.session.scalar(select(func.count()).select_from(m))  # noqa: E731
    click.echo(f"measures : {count(Measure)} | measure_archives : {count(MeasureArchive)} | "
               f"hourly_summaries : {count(HourlySummary)} | conservation : "
               f"{current_app.config['ARCHIVE_AFTER_DAYS'] or 'désactivée'} jour(s)")


@tasks_cli.command("restore-archives")
@click.option("--from", "start", required=True, type=click.DateTime(["%Y-%m-%d", "%Y-%m-%d %H:%M"]),
              help="Début (UTC), inclus.")
@click.option("--to", "end", required=True, type=click.DateTime(["%Y-%m-%d", "%Y-%m-%d %H:%M"]), help="Fin (UTC), exclue.")
@click.option("--device", default=None, help="Limiter à un module (ex. VM-UBUNTU-01).")
@click.option("--dry-run", is_flag=True, help="Compter seulement, sans rien modifier.")
def restore_archives_cmd(start, end, device, dry_run):
    """Replace des mesures archivées dans la table measures (mêmes identifiants, lots vérifiés)."""
    from .tasks.jobs import job_lock, restore_archives
    if end <= start:
        raise click.ClickException("--to doit être postérieur à --from.")
    with job_lock("archive") as got:      # jamais pendant un archivage
        if not got:
            raise click.ClickException("Un archivage est en cours : réessayez dans quelques minutes.")
        n = restore_archives(start, end, device, dry_run)
    click.echo(f"{n} mesure(s) {'restaurable(s)' if dry_run else 'restaurée(s)'} entre {start} et {end} (UTC).")
    if n and not dry_run and current_app.config["ARCHIVE_AFTER_DAYS"]:
        click.echo(f"Attention : les mesures de plus de {current_app.config['ARCHIVE_AFTER_DAYS']} jours seront de "
                   "nouveau archivées au prochain passage (augmentez ARCHIVE_AFTER_DAYS pour les garder).")


@tasks_cli.command("run-scheduler")
def run_scheduler():
    """Lance le planificateur au premier plan (processus dédié en production)."""
    click.echo("Planificateur démarré (Ctrl+C pour arrêter).")
    run_blocking(current_app._get_current_object())


mail_cli = AppGroup("mail", help="E-mails (SMTP).")


@mail_cli.command("test")
@click.option("--to", "to", required=True, help="Adresse qui doit recevoir l'e-mail de test.")
def mail_test(to):
    """Envoie un VRAI e-mail de test et affiche la réponse du serveur SMTP (aucun mot de passe affiché)."""
    try:
        to = clean_email(to)
    except ApiError as e:
        raise click.ClickException(e.msg)
    cfg = current_app.config
    missing = mail.missing_settings()
    if missing:
        raise click.ClickException("SMTP non configuré : renseignez dans backend/.env " + ", ".join(missing))
    click.echo(f"Connexion à {cfg['SMTP_HOST']}:{cfg['SMTP_PORT']} (STARTTLS) en tant que {cfg['SMTP_USERNAME']}…")
    try:
        mail.send_test(to)
    except mail.MailSendError as e:
        raise click.ClickException(f"Échec : le serveur SMTP a refusé l'envoi ({e}). Voir le journal ci-dessus.")
    click.echo(f"Le serveur SMTP a accepté l'e-mail pour {to}. Vérifiez la boîte de réception (et les spams).")


def register_cli(app):
    app.cli.add_command(devices_cli)
    app.cli.add_command(tasks_cli)
    app.cli.add_command(admin_cli)
    app.cli.add_command(mail_cli)
