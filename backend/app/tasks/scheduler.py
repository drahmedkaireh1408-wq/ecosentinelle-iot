"""Planificateur (APScheduler), indépendant de toute connexion utilisateur.

Démarrage : par wsgi.py quand le serveur web est lancé (SCHEDULER_ENABLED=true), ou dans un processus dédié avec
« flask --app wsgi tasks run-scheduler ». Plusieurs planificateurs peuvent coexister sans risque : chaque tâche
prend un verrou MySQL (jobs.run_job), une seule exécution a lieu à la fois.

Des INTERVALLES sont utilisés plutôt que des heures fixes : sur un poste qui n'est pas allumé la nuit, une tâche
« à 3 h 30 » ne s'exécuterait jamais. Les tâches de fond rattrapent leur retard à chaque passage.
"""
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler

from .jobs import run_job


def _wrap(app, name):
    def run():
        with app.app_context():
            try:
                run_job(name)
            except Exception:
                pass  # déjà journalisé et tracé dans task_runs par run_job
    run.__name__ = f"job_{name}"
    return run


def configure(scheduler, app):
    soon = lambda s: datetime.now(scheduler.timezone) + timedelta(seconds=s)  # noqa: E731
    common = {"max_instances": 1, "coalesce": True, "replace_existing": True, "misfire_grace_time": 3600}
    scheduler.add_job(_wrap(app, "check-offline"), "interval", seconds=app.config["OFFLINE_CHECK_INTERVAL"],
                      id="check-offline", **common)
    scheduler.add_job(_wrap(app, "alert-emails"), "interval", seconds=60, next_run_time=soon(20),
                      id="alert-emails", **common)
    # résumés de l'heure écoulée (minute 5) + rattrapage quotidien (premier passage 2 min après le démarrage)
    scheduler.add_job(_wrap(app, "hourly-summaries"), "cron", minute=5, id="hourly-summaries", **common)
    scheduler.add_job(_wrap(app, "summaries-catchup"), "interval", hours=24, next_run_time=soon(120),
                      id="summaries-catchup", **common)
    if app.config["ARCHIVE_AFTER_DAYS"] > 0:
        scheduler.add_job(_wrap(app, "archive"), "interval", hours=6, next_run_time=soon(300),
                          id="archive", **common)
    return scheduler


def init_scheduler(app):
    if not app.config["SCHEDULER_ENABLED"] or app.config.get("TESTING") or not app.config["DB_CONFIGURED"]:
        return None
    if app.extensions.get("scheduler"):
        return app.extensions["scheduler"]
    scheduler = configure(BackgroundScheduler(timezone=app.config["APP_TIMEZONE"]), app)
    scheduler.start()
    app.extensions["scheduler"] = scheduler
    app.logger.info("Planificateur démarré : %s.", ", ".join(j.id for j in scheduler.get_jobs()))
    return scheduler


def run_blocking(app):
    configure(BlockingScheduler(timezone=app.config["APP_TIMEZONE"]), app).start()
