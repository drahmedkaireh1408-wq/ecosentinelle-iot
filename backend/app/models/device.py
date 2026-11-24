"""Modules ESP32 et capteurs qu'ils portent (DHT22, MQ-135, BMP280…)."""
from ..extensions import db
from ..utils.timeutil import utcnow

# Grandeurs connues du frontend (js/data.js, js/env-data.js)
METRICS = ("temp", "hum", "aqi", "press", "wind", "dir", "rain")
# Plages physiquement plausibles (capteurs du projet : DHT22, MQ-135, BMP280)
METRIC_LIMITS = {"temp": (-40, 85), "hum": (0, 100), "aqi": (0, 5000), "press": (300, 1100),
                 "wind": (0, 250), "dir": (0, 360), "rain": (0, 500)}


class Device(db.Model):
    __tablename__ = "devices"

    id = db.Column(db.String(32), primary_key=True)  # ex. « ESP32-01 »
    name = db.Column(db.String(80), nullable=False)
    location = db.Column(db.String(120))                   # ex. « Campus Balbala, Djibouti »
    key_hash = db.Column(db.String(64), nullable=False)  # SHA-256 de la clé du module, jamais la clé elle-même
    last_seen = db.Column(db.DateTime)                     # dernière mesure reçue (communication réelle)
    offline_since = db.Column(db.DateTime)                 # positionné par la tâche de détection hors ligne
    signal = db.Column(db.SmallInteger)                    # Wi-Fi en %, transmis par le module
    battery = db.Column(db.SmallInteger)                   # batterie en %, transmise par le module
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    sensors = db.relationship("Sensor", back_populates="device", cascade="all, delete-orphan", passive_deletes=True)


class Sensor(db.Model):
    __tablename__ = "sensors"
    __table_args__ = (db.UniqueConstraint("device_id", "metric", name="uq_sensors_device_metric"),)

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    device_id = db.Column(db.String(32), db.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    metric = db.Column(db.String(10), nullable=False)  # une valeur de METRICS
    model = db.Column(db.String(40), nullable=False)   # ex. « DHT22 »
    name = db.Column(db.String(80), nullable=False)

    device = db.relationship("Device", back_populates="sensors")
