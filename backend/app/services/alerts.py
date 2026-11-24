"""Alertes serveur : dépassements de seuils, modules hors ligne, seuils, cycle de vie des incidents.

Un INCIDENT = une alerte ouverte (active ou acquittée) par module, grandeur et sens (ex. pression basse) :
- tant qu'il est ouvert, les mesures suivantes hors seuil ne créent ni nouvelle alerte, ni notification, ni e-mail ;
- aggravation (Attention -> Critique) : nouvelle alerte critique, la précédente est close (resolved) ;
- retour à la normale de la grandeur : l'incident est résolu automatiquement ;
- nouveau dépassement moins de « alert_repeat_minutes » après la résolution : l'incident est rouvert
  (pas de nouvelle notification : évite les rafales quand une valeur oscille autour du seuil).
"""
import math
from datetime import timedelta

from sqlalchemy import select

from ..extensions import db
from ..models.alert import DEFAULT_THRESHOLDS, OPEN_STATUSES, Alert, Threshold
from ..models.device import METRIC_LIMITS
from ..utils.errors import ApiError
from ..utils.timeutil import utcnow
from . import notifications

# Sens de chaque seuil utilisé par les règles : grandeur -> bornes surveillées
THRESHOLD_FIELDS = {"temp": ("max",), "hum": ("min",), "aqi": ("max",), "wind": ("max",), "rain": ("max",),
                    "press": ("min", "max")}
LEVEL_RANK = {"info": 0, "warning": 1, "critical": 2}


def thresholds():
    """Seuils en base, complétés par les valeurs par défaut."""
    out = dict(DEFAULT_THRESHOLDS)
    for t in db.session.execute(select(Threshold)).scalars():
        if t.metric in out:
            d_min, d_max = DEFAULT_THRESHOLDS[t.metric]
            out[t.metric] = (t.min_value if t.min_value is not None else d_min,
                             t.max_value if t.max_value is not None else d_max)
    return out


def thresholds_json():
    """{"temp": {"max": 35}, "hum": {"min": 30}, …, "press": {"min": 990, "max": 1030}}"""
    th = thresholds()
    return {m: {side: th[m][0 if side == "min" else 1] for side in sides} for m, sides in THRESHOLD_FIELDS.items()}


def set_thresholds(d):
    """Corps : {"temp": {"max": 35}, "press": {"min": 985}, …} (champs facultatifs)."""
    current = thresholds()
    changes = {}
    for metric, sides in THRESHOLD_FIELDS.items():
        if metric not in d:
            continue
        if not isinstance(d[metric], dict) or not any(s in d[metric] for s in sides):
            raise ApiError(f"Seuil invalide pour « {metric} ».", field=metric)
        lo, hi = METRIC_LIMITS[metric]
        new_min, new_max = current[metric]
        for side in sides:
            if side not in d[metric]:
                continue
            v = d[metric][side]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
                raise ApiError(f"Seuil invalide pour « {metric} » ({lo} à {hi}).", field=metric)
            if side == "min":
                new_min = float(v)
            else:
                new_max = float(v)
        if new_min is not None and new_max is not None and new_min >= new_max:
            raise ApiError(f"Pour « {metric} », le minimum doit être inférieur au maximum.", field=metric)
        changes[metric] = (new_min, new_max)
    for metric, (new_min, new_max) in changes.items():
        row = db.session.get(Threshold, metric)
        if row is None:
            row = Threshold(metric=metric)
            db.session.add(row)
        row.min_value, row.max_value = new_min, new_max
    db.session.commit()
    return thresholds_json()


def _level(metric, side, value, limit):
    """Critique si dépassement marqué : température +5 °C, humidité −10 %, AQI et vent ×1,5, pluie ×2,
    pression ±10 hPa. Sinon « Attention »."""
    if metric == "temp":
        crit = value > limit + 5
    elif metric == "hum":
        crit = value < limit - 10
    elif metric in ("aqi", "wind"):
        crit = value > limit * 1.5
    elif metric == "rain":
        crit = value > limit * 2
    else:  # press
        crit = value < limit - 10 if side == "min" else value > limit + 10
    return "critical" if crit else "warning"


def breaches(measure, th=None):
    """[(grandeur, valeur, seuil, niveau, sens)] pour chaque seuil dépassé par la mesure."""
    th = th or thresholds()
    out = []
    for metric, sides in THRESHOLD_FIELDS.items():
        value = getattr(measure, metric, None)
        if value is None:
            continue
        t_min, t_max = th[metric]
        for side in sides:
            limit = t_min if side == "min" else t_max
            if limit is None:
                continue
            if (side == "min" and value < limit) or (side == "max" and value > limit):
                out.append((metric, value, limit, _level(metric, side, value, limit), side))
    return out


MESSAGES = {  # (grandeur, sens) -> clé i18n du frontend + texte français de repli
    ("temp", "max"): ("alert.tempHigh", lambda v: f"Température élevée : {v:.1f} °C"),
    ("hum", "min"): ("alert.humLow", lambda v: f"Humidité basse : {v:.0f} %"),
    ("aqi", "max"): ("alert.aqiHigh", lambda v: f"Qualité de l’air dégradée : AQI {v:.0f}"),
    ("wind", "max"): ("alert.windHigh", lambda v: f"Vent fort : {v:.1f} km/h"),
    ("rain", "max"): ("alert.rainHigh", lambda v: f"Fortes précipitations : {v:.1f} mm"),
    ("press", "min"): ("alert.pressLow", lambda v: f"Pression basse : {v:.1f} hPa"),
    ("press", "max"): ("alert.pressHigh", lambda v: f"Pression élevée : {v:.1f} hPa"),
}


def _email_state(level):
    from . import app_settings
    wanted = app_settings.get("alert_email_level")
    return "pending" if wanted != "off" and LEVEL_RANK.get(level, 0) >= LEVEL_RANK[wanted] else "skipped"


def _add(alert, notify=True):
    db.session.add(alert)
    if notify:
        notifications.fan_out(alert)
    return alert


def _resolve(alert, now):
    alert.status, alert.resolved_at = "resolved", now


def check_measure(measure):
    """Ouvre, aggrave, rouvre ou résout les incidents de seuil d'une nouvelle mesure (sans valider la transaction)."""
    from . import app_settings
    now = utcnow()
    open_ = {}
    for a in db.session.execute(select(Alert).where(
            Alert.device_id == measure.device_id, Alert.source == "sensor", Alert.type != "sensor",
            Alert.status.in_(OPEN_STATUSES)).order_by(Alert.created_at, Alert.id)).scalars():
        if a.message_key in open_:      # doublons antérieurs à la gestion des incidents : seul le plus récent reste
            _resolve(open_[a.message_key], now)
        open_[a.message_key] = a
    created, seen = [], set()
    for metric, value, limit, level, side in breaches(measure):
        key, title = MESSAGES[(metric, side)]
        seen.add(key)
        cur = open_.get(key)
        if cur is not None:
            if LEVEL_RANK[level] <= LEVEL_RANK[cur.level]:
                continue                                        # même incident : rien de nouveau
            _resolve(cur, now)                                  # aggravation : remplacée par l'alerte critique
        else:
            window = timedelta(minutes=app_settings.get("alert_repeat_minutes"))
            recent = db.session.execute(select(Alert).where(
                Alert.device_id == measure.device_id, Alert.message_key == key, Alert.level == level,
                Alert.status == "resolved", Alert.resolved_at >= now - window)
                .order_by(Alert.resolved_at.desc()).limit(1)).scalar_one_or_none()
            if recent is not None:                              # oscillation autour du seuil : incident rouvert
                recent.status, recent.resolved_at, recent.value = "active", None, value
                continue
        created.append(_add(Alert(type=metric, level=level, source="sensor", metric=metric,
                                  device_id=measure.device_id, value=value, threshold=limit, message_key=key,
                                  title=title(value), status="active", email_state=_email_state(level))))
    for key, a in open_.items():                               # retour à la normale -> incident résolu
        if key not in seen and a.status != "resolved" and a.metric and getattr(measure, a.metric, None) is not None:
            _resolve(a, now)
    return created


def device_offline(device, max_age):
    _add(Alert(type="sensor", level="warning", source="sensor", device_id=device.id, status="active",
               email_state=_email_state("warning"),
               title=f"Module {device.id} hors ligne : aucune mesure depuis plus de {max_age // 60} min"))


def device_back(device):
    now = utcnow()
    for a in db.session.execute(select(Alert).where(Alert.device_id == device.id, Alert.type == "sensor",
                                                    Alert.status.in_(OPEN_STATUSES))).scalars():
        _resolve(a, now)                                        # l'incident « hors ligne » est terminé
    _add(Alert(type="sensor", level="info", source="sensor", device_id=device.id, status="resolved",
               resolved_at=now, title=f"Module {device.id} reconnecté"))


def list_alerts(limit=100, status=None):
    q = select(Alert)
    if status == "open":
        q = q.where(Alert.status.in_(OPEN_STATUSES))
    elif status:
        q = q.where(Alert.status == status)
    return db.session.execute(q.order_by(Alert.created_at.desc(), Alert.id.desc()).limit(limit)).scalars().all()


def _get(alert_id):
    a = db.session.get(Alert, alert_id)
    if not a:
        raise ApiError("Alerte introuvable.", 404)
    return a


def acknowledge(alert_id, user):
    """Prise en charge par un administrateur : l'incident reste ouvert (pas de nouvelle alerte tant qu'il dure)."""
    a = _get(alert_id)
    if a.status != "active":
        raise ApiError("Seule une alerte active peut être acquittée.", 409, code="alert_state")
    a.status, a.acknowledged_at, a.acknowledged_by = "acknowledged", utcnow(), user.id
    db.session.commit()
    return a


def resolve(alert_id, user):
    a = _get(alert_id)
    if a.status == "resolved":
        raise ApiError("Cette alerte est déjà résolue.", 409, code="alert_state")
    if a.acknowledged_by is None:
        a.acknowledged_at, a.acknowledged_by = utcnow(), user.id
    _resolve(a, utcnow())
    db.session.commit()
    return a


def delete_alert(alert_id):
    a = _get(alert_id)
    db.session.delete(a)  # ses notifications sont supprimées en cascade
    db.session.commit()
