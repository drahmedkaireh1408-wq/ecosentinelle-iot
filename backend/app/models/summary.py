"""Résumés horaires (calculés par une tâche automatique) et archives des mesures anciennes."""
from ..extensions import db
from ..utils.timeutil import utcnow
from .measure import BigId, DateTimeMs


class HourlySummary(db.Model):
    __tablename__ = "hourly_summaries"
    __table_args__ = (db.UniqueConstraint("device_id", "hour_start", "metric", name="uq_hourly_summaries_slot"),)

    id = db.Column(BigId, primary_key=True, autoincrement=True)
    device_id = db.Column(db.String(32), db.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    hour_start = db.Column(db.DateTime, nullable=False, index=True)  # début de l'heure, UTC
    metric = db.Column(db.String(10), nullable=False)
    avg_value = db.Column(db.Float, nullable=False)
    min_value = db.Column(db.Float, nullable=False)
    max_value = db.Column(db.Float, nullable=False)
    sample_count = db.Column(db.Integer, nullable=False)
    computed_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class MeasureArchive(db.Model):
    """Mesures brutes déplacées depuis « measures » après ARCHIVE_AFTER_DAYS jours (tâche « archive »).
    L'identifiant d'origine est conservé : aucune mesure n'est perdue, et un nouvel essai ne crée aucun doublon."""
    __tablename__ = "measure_archives"

    id = db.Column(BigId, primary_key=True, autoincrement=False)
    device_id = db.Column(db.String(32), db.ForeignKey("devices.id"), nullable=False, index=True)
    client_id = db.Column(db.String(64))
    recorded_at = db.Column(DateTimeMs, nullable=False, index=True)
    received_at = db.Column(DateTimeMs, nullable=False)
    temp = db.Column(db.Float)
    hum = db.Column(db.Float)
    aqi = db.Column(db.Float)
    press = db.Column(db.Float)
    wind = db.Column(db.Float)
    dir = db.Column(db.SmallInteger)
    rain = db.Column(db.Float)
    archived_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class TaskRun(db.Model):
    """Journal des tâches planifiées : début, fin, résultat. Une ligne « running » sans fin = exécution interrompue."""
    __tablename__ = "task_runs"
    __table_args__ = (db.Index("ix_task_runs_name_started", "name", "started_at"),)

    id = db.Column(BigId, primary_key=True, autoincrement=True)
    name = db.Column(db.String(40), nullable=False)
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.String(10), nullable=False, default="running")  # running | ok | error
    items = db.Column(db.Integer)
    detail = db.Column(db.String(255))
