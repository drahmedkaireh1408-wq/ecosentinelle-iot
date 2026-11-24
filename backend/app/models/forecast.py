"""Prévisions servies par GET /api/forecast. Le modèle qui les calcule n'est pas encore défini dans le projet :
ces tables accueilleront ses résultats."""
from ..extensions import db
from ..utils.timeutil import to_ms, utcnow
from .measure import DateTimeMs

HORIZONS = ("1h", "6h", "24h", "3j", "7j")  # mêmes valeurs que js/api.js


class ForecastRun(db.Model):
    __tablename__ = "forecast_runs"
    __table_args__ = (db.Index("ix_forecast_runs_horizon_time", "horizon", "generated_at"),)

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    horizon = db.Column(db.String(4), nullable=False)
    model = db.Column(db.String(60))
    generated_at = db.Column(DateTimeMs, nullable=False, default=utcnow)

    points = db.relationship("ForecastPoint", back_populates="run", cascade="all, delete-orphan",
                             passive_deletes=True, order_by="ForecastPoint.target_at")


class ForecastPoint(db.Model):
    __tablename__ = "forecast_points"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    run_id = db.Column(db.Integer, db.ForeignKey("forecast_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    target_at = db.Column(DateTimeMs, nullable=False)
    temp = db.Column(db.Float)
    hum = db.Column(db.Float)
    aqi = db.Column(db.Float)
    wind = db.Column(db.Float)
    dir = db.Column(db.SmallInteger)
    rain = db.Column(db.Float)

    run = db.relationship("ForecastRun", back_populates="points")

    def to_json(self):
        return {"t": to_ms(self.target_at), "temp": self.temp, "hum": self.hum, "aqi": self.aqi,
                "wind": self.wind, "dir": self.dir, "rain": self.rain}
