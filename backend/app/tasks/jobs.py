"""Tâches automatiques. Chaque tâche s'exécute dans un contexte d'application et valide ses propres transactions.

Fiabilité :
- run_job() pose un verrou nommé MySQL (GET_LOCK) : une même tâche ne tourne jamais deux fois en parallèle,
  même avec plusieurs processus (serveur web + « flask tasks run-scheduler », plusieurs workers gunicorn…).
- Chaque exécution est tracée dans task_runs (running -> ok | error ; « interrupted » si le processus a été arrêté).
- Archivage par lots : copie -> vérification champ par champ -> suppression, dans UNE transaction par lot.
  Une interruption laisse la base cohérente ; l'exécution suivante reprend là où elle s'était arrêtée.
"""
import logging
import math
import threading
from contextlib import contextmanager
from datetime import timedelta

from flask import current_app
from sqlalchemy import and_, delete, exists, func, insert, literal, select, text, update

from ..extensions import db
from ..models.alert import Alert
from ..models.device import METRICS, Device
from ..models.measure import DateTimeMs, Measure
from ..models.summary import HourlySummary, MeasureArchive, TaskRun
from ..services import alerts
from ..utils.logs import redact
from ..utils.timeutil import utcnow

log = logging.getLogger("app.tasks")
ARCHIVE_BATCH = 5000
COPY_COLS = ("id", "device_id", "client_id", "recorded_at", "received_at", *METRICS)
EMAIL_MAX_ATTEMPTS = 5
EMAIL_MAX_AGE = timedelta(hours=24)   # une alerte plus ancienne n'est plus envoyée (ex. serveur arrêté longtemps)
_LOCAL_LOCKS = {}


class ArchiveVerificationError(RuntimeError):
    """Les lignes copiées ne correspondent pas aux originales : rien n'est supprimé."""


def _floor_hour(dt):
    return dt.replace(minute=0, second=0, microsecond=0)


# ---------------------------------------------------------------- verrou et journal d'exécution
@contextmanager
def job_lock(name):
    """Verrou exclusif non bloquant. MySQL : GET_LOCK (libéré automatiquement si le processus meurt)."""
    got, conn = False, None
    if db.engine.dialect.name == "mysql":
        conn = db.engine.connect()
        try:
            got = conn.execute(text("SELECT GET_LOCK(:n, 0)"), {"n": f"ecosentinelle:{name}"}).scalar() == 1
            yield got
        finally:
            if got:
                conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": f"ecosentinelle:{name}"})
            conn.close()
    else:  # SQLite (tests) : verrou du processus
        lk = _LOCAL_LOCKS.setdefault(name, threading.Lock())
        got = lk.acquire(blocking=False)
        try:
            yield got
        finally:
            if got:
                lk.release()


def run_job(name, **kwargs):
    """Exécute une tâche de JOBS sous verrou, avec trace dans task_runs. Retourne le nombre d'éléments traités,
    ou None si la tâche tournait déjà ailleurs."""
    fn = JOBS[name]
    with job_lock(name) as got:
        if not got:
            log.info("Tâche %s déjà en cours dans un autre processus : exécution ignorée.", name)
            return None
        # verrou obtenu : toute exécution « running » de cette tâche a forcément été interrompue
        db.session.execute(update(TaskRun).where(TaskRun.name == name, TaskRun.status == "running")
                           .values(status="interrupted", finished_at=utcnow()))
        run = TaskRun(name=name, status="running", started_at=utcnow())
        db.session.add(run)
        db.session.commit()
        run_id = run.id
        try:
            n = fn(**kwargs)
        except Exception as e:
            db.session.rollback()
            r = db.session.get(TaskRun, run_id)
            r.status, r.finished_at = "error", utcnow()
            r.detail = redact(f"{type(e).__name__}: {e}")[:255]
            db.session.commit()
            log.exception("Tâche %s en échec", name)
            raise
        r = db.session.get(TaskRun, run_id)
        r.status, r.finished_at, r.items = "ok", utcnow(), n
        db.session.commit()
        if n:
            log.info("Tâche %s terminée : %s élément(s).", name, n)
        return n


# ---------------------------------------------------------------- modules hors ligne
def check_offline_devices():
    """Signale une seule fois chaque module resté muet plus de sensor_online_max_age secondes.
    La réception d'une nouvelle mesure le remet en ligne (alerte « reconnecté », voir services.measures)."""
    from ..services import app_settings  # délai réglable par l'administrateur
    max_age = app_settings.get("sensor_online_max_age")
    now = utcnow()
    stale = db.session.execute(select(Device).where(
        Device.last_seen.isnot(None), Device.offline_since.is_(None),
        Device.last_seen < now - timedelta(seconds=max_age))).scalars().all()
    for d in stale:
        d.offline_since = now
        alerts.device_offline(d, max_age)
    db.session.commit()
    return len(stale)


# ---------------------------------------------------------------- résumés horaires
def _circular(values):
    x = sum(math.cos(math.radians(v)) for v in values)
    y = sum(math.sin(math.radians(v)) for v in values)
    return float(int(round(math.degrees(math.atan2(y, x)))) % 360)


def compute_hourly_summaries(hours_back=48, start=None, end=None):
    """(Re)calcule moyenne / min / max / nombre de mesures par module, heure et grandeur pour les heures TERMINÉES.
    Recalculer une heure remplace son résumé (contrainte unique : jamais de doublon). Direction du vent :
    moyenne circulaire (350° et 10° donnent 0°, pas 180°). Traitement par journées pour limiter la mémoire."""
    end = _floor_hour(end or utcnow())                               # heure en cours exclue
    start = _floor_hour(start or end - timedelta(hours=hours_back))
    cols = [Measure.device_id, Measure.recorded_at, *[getattr(Measure, m) for m in METRICS]]
    total, now = 0, utcnow()
    chunk = start
    while chunk < end:
        stop = min(chunk + timedelta(days=1), end)
        acc = {}
        for row in db.session.execute(select(*cols).where(Measure.recorded_at >= chunk, Measure.recorded_at < stop)):
            hour = _floor_hour(row.recorded_at)
            for metric in METRICS:
                v = getattr(row, metric)
                if v is not None:
                    acc.setdefault((row.device_id, hour, metric), []).append(v)
        existing = {(s.device_id, s.hour_start, s.metric): s for s in db.session.execute(
            select(HourlySummary).where(HourlySummary.hour_start >= chunk, HourlySummary.hour_start < stop)).scalars()}
        for key, vals in acc.items():
            row = existing.get(key)
            if row is None:
                row = HourlySummary(device_id=key[0], hour_start=key[1], metric=key[2])
                db.session.add(row)
            avg = _circular(vals) if key[2] == "dir" else sum(vals) / len(vals)
            row.avg_value, row.min_value, row.max_value = avg, min(vals), max(vals)
            row.sample_count, row.computed_at = len(vals), now
        db.session.commit()
        total += len(acc)
        chunk = stop
    return total


def catch_up_summaries():
    """Rattrapage quotidien : résumés des heures manquées (serveur arrêté, mesures renvoyées en retard)."""
    days = max(current_app.config["ARCHIVE_AFTER_DAYS"], 30) + 1
    return compute_hourly_summaries(hours_back=24 * days)


# ---------------------------------------------------------------- archivage et restauration
def _same_row(src, dst, cols):
    return and_(*[dst.c[c].is_not_distinct_from(src.c[c]) for c in cols])


def archive_old_measures():
    """Déplace les mesures plus anciennes que ARCHIVE_AFTER_DAYS jours vers measure_archives.
    Ordre garanti pour chaque lot : résumés horaires calculés -> copie (sans doublon) -> vérification -> suppression.
    Désactivée si ARCHIVE_AFTER_DAYS = 0 (valeur par défaut)."""
    days = current_app.config["ARCHIVE_AFTER_DAYS"]
    if days <= 0:
        return 0
    cutoff = _floor_hour(utcnow() - timedelta(days=days))           # heures entières seulement
    oldest = db.session.scalar(select(func.min(Measure.recorded_at)).where(Measure.recorded_at < cutoff))
    if oldest is None:
        return 0
    compute_hourly_summaries(start=oldest, end=cutoff)               # statistiques conservées avant le déplacement
    M, A = Measure.__table__, MeasureArchive.__table__
    moved = 0
    while True:
        ids = db.session.execute(select(M.c.id).where(M.c.recorded_at < cutoff)
                                 .order_by(M.c.id).limit(ARCHIVE_BATCH)).scalars().all()
        if not ids:
            break
        try:
            db.session.execute(insert(A).from_select(
                [*COPY_COLS, "archived_at"],
                select(*[M.c[c] for c in COPY_COLS], literal(utcnow(), DateTimeMs))
                .where(M.c.id.in_(ids), ~exists().where(A.c.id == M.c.id))))
            same = db.session.scalar(select(func.count()).select_from(M.join(A, A.c.id == M.c.id))
                                     .where(M.c.id.in_(ids), _same_row(M, A, COPY_COLS[1:])))
            if same != len(ids):
                raise ArchiveVerificationError(f"{len(ids) - same} mesure(s) du lot ne correspondent pas à leur archive")
            db.session.execute(delete(M).where(M.c.id.in_(ids)))
            db.session.commit()
        except Exception:
            db.session.rollback()                                    # lot annulé : aucune mesure supprimée
            raise
        moved += len(ids)
        log.info("Archivage : %d mesure(s) déplacée(s) (total %d).", len(ids), moved)
    return moved


def restore_archives(start, end, device_id=None, dry_run=False):
    """Replace des mesures archivées dans « measures » (mêmes identifiants), par lots vérifiés.
    Retourne le nombre de mesures restaurées (ou restaurables si dry_run)."""
    M, A = Measure.__table__, MeasureArchive.__table__
    cond = [A.c.recorded_at >= start, A.c.recorded_at < end]
    if device_id:
        cond.append(A.c.device_id == device_id)
    if dry_run:
        return db.session.scalar(select(func.count()).select_from(A).where(*cond))
    restored = 0
    while True:
        ids = db.session.execute(select(A.c.id).where(*cond).order_by(A.c.id).limit(ARCHIVE_BATCH)).scalars().all()
        if not ids:
            break
        try:
            db.session.execute(insert(M).from_select(
                list(COPY_COLS), select(*[A.c[c] for c in COPY_COLS])
                .where(A.c.id.in_(ids), ~exists().where(M.c.id == A.c.id))))
            same = db.session.scalar(select(func.count()).select_from(A.join(M, M.c.id == A.c.id))
                                     .where(A.c.id.in_(ids), _same_row(A, M, COPY_COLS[1:])))
            if same != len(ids):
                raise ArchiveVerificationError(f"{len(ids) - same} archive(s) du lot ne correspondent pas")
            db.session.execute(delete(A).where(A.c.id.in_(ids)))
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        restored += len(ids)
    return restored


# ---------------------------------------------------------------- e-mails d'alerte
def _alert_recipients():
    from ..models.user import User
    users = db.session.execute(select(User).where(User.is_active.is_(True), User.email_verified_at.isnot(None))).scalars()
    return sorted({u.email for u in users if u.has_permission("alerts.manage")})


def send_alert_emails(limit=20):
    """Envoie les alertes en attente (email_state = pending) aux administrateurs, une seule fois par alerte.
    Échec temporaire : nouvel essai à l'exécution suivante (au plus EMAIL_MAX_ATTEMPTS fois)."""
    from ..services import mail
    pending = db.session.execute(select(Alert).where(Alert.email_state == "pending")
                                 .order_by(Alert.id).limit(limit)).scalars().all()
    if not pending:
        return 0
    if not mail.is_configured():
        log.warning("Alertes en attente d'envoi : SMTP non configuré (%s).", ", ".join(mail.missing_settings()))
        return 0
    recipients, now, sent = _alert_recipients(), utcnow(), 0
    for a in pending:
        if not recipients or a.created_at < now - EMAIL_MAX_AGE:
            a.email_state = "skipped"
        else:
            try:
                mail.send_alert(a, recipients)
                a.email_state, sent = "sent", sent + 1
            except mail.MailSendError as e:
                a.email_attempts += 1
                if not e.transient or a.email_attempts >= EMAIL_MAX_ATTEMPTS:
                    a.email_state = "failed"
                    log.error("Alerte %s : envoi par e-mail abandonné après %d essai(s).", a.id, a.email_attempts)
        db.session.commit()
    return sent


JOBS = {"check-offline": check_offline_devices, "hourly-summaries": compute_hourly_summaries,
        "summaries-catchup": catch_up_summaries, "archive": archive_old_measures, "alert-emails": send_alert_emails}
