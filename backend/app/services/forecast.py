"""Prévisions : lecture du dernier calcul enregistré pour un horizon.
Aucune prévision n'est inventée : sans calcul enregistré, la liste de points est vide."""
from sqlalchemy import select

from ..extensions import db
from ..models.forecast import HORIZONS, ForecastRun
from ..utils.errors import ApiError
from ..utils.timeutil import to_ms


def latest(horizon):
    if horizon not in HORIZONS:
        raise ApiError("Horizon inconnu.", field="horizon")
    run = db.session.execute(select(ForecastRun).where(ForecastRun.horizon == horizon)
                             .order_by(ForecastRun.generated_at.desc()).limit(1)).scalar_one_or_none()
    if not run:
        return {"horizon": horizon, "generatedAt": None, "model": None, "points": []}
    return {"horizon": horizon, "generatedAt": to_ms(run.generated_at), "model": run.model,
            "points": [p.to_json() for p in run.points]}
