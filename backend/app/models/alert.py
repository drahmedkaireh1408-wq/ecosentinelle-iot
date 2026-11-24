"""Alertes produites par le serveur (dépassements de seuils, modules hors ligne) et seuils globaux."""
from ..extensions import db
from ..utils.timeutil import to_ms, utcnow
from .measure import DateTimeMs

# Niveaux de la page « Alertes » (js/data.js) et du centre météo (js/notify.js)
LEVELS = ("info", "warning", "critical", "vigilance", "danger")
# 'sensor' = alerte issue d'une vraie mesure (badge « Capteur » du frontend)
SOURCES = ("sensor", "measured", "forecast")

# Seuils par défaut : temp / hum / aqi = mêmes valeurs que js/data.js (tempMax 35, humMin 30, aqiMax 100) ;
# vent, pluie (mm par mesure) et pression : valeurs prudentes, modifiables par l'administrateur.
DEFAULT_THRESHOLDS = {"temp": (None, 35.0), "hum": (30.0, None), "aqi": (None, 100.0),
                      "wind": (None, 50.0), "rain": (None, 5.0), "press": (990.0, 1030.0)}
# Cycle de vie d'un incident : active -> acknowledged (pris en charge) -> resolved (terminé)
STATUSES = ("active", "acknowledged", "resolved")
OPEN_STATUSES = ("active", "acknowledged")
# Envoi par e-mail (tâche planifiée « alert-emails ») : pending -> sent | failed ; skipped = non concerné
EMAIL_STATES = ("pending", "sent", "failed", "skipped")


class Alert(db.Model):
    __tablename__ = "alerts"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    type = db.Column(db.String(20), nullable=False)    # temp | hum | aqi | sensor
    level = db.Column(db.String(12), nullable=False)
    source = db.Column(db.String(12), nullable=False, default="sensor")
    metric = db.Column(db.String(10))
    device_id = db.Column(db.String(32), db.ForeignKey("devices.id", ondelete="SET NULL"))
    value = db.Column(db.Float)
    threshold = db.Column(db.Float)
    message_key = db.Column(db.String(60))   # clé i18n du frontend (ex. « alert.tempHigh »)
    title = db.Column(db.String(200), nullable=False)  # texte français de repli
    created_at = db.Column(DateTimeMs, nullable=False, default=utcnow, index=True)
    status = db.Column(db.String(12), nullable=False, default="active", server_default="active", index=True)
    acknowledged_at = db.Column(db.DateTime)
    acknowledged_by = db.Column(db.String(32), db.ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at = db.Column(db.DateTime)
    email_state = db.Column(db.String(10), nullable=False, default="skipped", server_default="skipped", index=True)
    email_attempts = db.Column(db.SmallInteger, nullable=False, default=0, server_default="0")

    notifications = db.relationship("Notification", back_populates="alert", cascade="all, delete-orphan")

    def to_json(self):
        """Format lu par js/api.js (getAlerts) et js/dashboard.js (alertText)."""
        out = {"id": f"s{self.id}", "type": self.type, "level": self.level, "source": self.source,
               "metric": self.metric, "title": self.title, "t": to_ms(self.created_at),
               "status": self.status, "ackAt": to_ms(self.acknowledged_at), "resolvedAt": to_ms(self.resolved_at),
               "device": self.device_id}
        if self.message_key:
            out["key"] = self.message_key
            if self.metric and self.value is not None:
                out["vars"] = {"m": self.metric, "v": self.value}
        return out


class Threshold(db.Model):
    __tablename__ = "thresholds"

    metric = db.Column(db.String(10), primary_key=True)
    min_value = db.Column(db.Float)
    max_value = db.Column(db.Float)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
