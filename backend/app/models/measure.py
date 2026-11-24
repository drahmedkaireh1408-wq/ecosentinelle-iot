"""Mesures envoyées par les modules ESP32."""
from sqlalchemy.dialects import mysql

from ..extensions import db
from ..utils.timeutil import to_ms, utcnow

# DATETIME(3) en MySQL : millisecondes conservées
DateTimeMs = db.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql")
BigId = db.BigInteger().with_variant(db.Integer(), "sqlite")  # auto-incrément aussi en SQLite (tests)


class Measure(db.Model):
    __tablename__ = "measures"
    __table_args__ = (db.Index("ix_measures_device_time", "device_id", "recorded_at"),
                      # identifiant unique fourni par le module (« mid ») : un renvoi après coupure n'est jamais doublé
                      db.UniqueConstraint("device_id", "client_id", name="uq_measures_device_client"))

    id = db.Column(BigId, primary_key=True, autoincrement=True)
    device_id = db.Column(db.String(32), db.ForeignKey("devices.id"), nullable=False)
    client_id = db.Column(db.String(64))  # facultatif (anciens modules) : NULL autorisé plusieurs fois
    recorded_at = db.Column(DateTimeMs, nullable=False, index=True)  # instant de la mesure
    received_at = db.Column(DateTimeMs, nullable=False, default=utcnow)
    temp = db.Column(db.Float)    # °C
    hum = db.Column(db.Float)     # %
    aqi = db.Column(db.Float)     # indice MQ-135
    press = db.Column(db.Float)   # hPa
    wind = db.Column(db.Float)    # km/h
    dir = db.Column(db.SmallInteger)  # degrés 0-359
    rain = db.Column(db.Float)    # mm

    def to_json(self):
        return {"t": to_ms(self.recorded_at), "temp": self.temp, "hum": self.hum, "aqi": self.aqi,
                "press": self.press, "wind": self.wind, "dir": self.dir, "rain": self.rain}
