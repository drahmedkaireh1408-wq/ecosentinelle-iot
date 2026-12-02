"""Mesures : réception depuis les ESP32, mesures actuelles, historique agrégé."""
import math
import re
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.device import METRIC_LIMITS as LIMITS
from ..models.device import METRICS, Sensor
from ..models.measure import Measure
from ..models.summary import HourlySummary
from ..utils.errors import ApiError
from ..utils.timeutil import from_ms, to_ms, utcnow
from . import alerts
# Périodes de js/api.js : (durée en s, pas d'agrégation en s)
RANGES = {"1h": (3600, 60), "6h": (6 * 3600, 300), "24h": (24 * 3600, 900), "7j": (7 * 24 * 3600, 3600),
          "30j": (30 * 24 * 3600, 6 * 3600)}  # 30j : période « 30 derniers jours » de dashboard.js
MAX_FUTURE = timedelta(minutes=5)   # tolérance d'horloge du module
MAX_PAST = timedelta(days=7)        # mesures mises en mémoire par un module resté hors ligne
MID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")  # identifiant unique de mesure fourni par le module (ex. UUID)
HOUR = timedelta(hours=1)


def _number(v, metric):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ApiError(f"Valeur invalide pour « {metric} ».", field=metric)
    lo, hi = LIMITS[metric]
    if not lo <= v <= hi:
        raise ApiError(f"Valeur hors plage pour « {metric} » ({lo} à {hi}).", field=metric)
    return float(v)


def parse_measure(d):
    values = {m: _number(d[m], m) for m in METRICS if d.get(m) is not None}
    if not values:
        raise ApiError("Aucune mesure fournie.")
    if "dir" in values:
        values["dir"] = int(round(values["dir"])) % 360
    now = utcnow()
    if d.get("t") is None:
        recorded = now
    else:
        if isinstance(d["t"], bool) or not isinstance(d["t"], (int, float)):
            raise ApiError("Horodatage invalide.", field="t")
        recorded = from_ms(d["t"])
        if not now - MAX_PAST <= recorded <= now + MAX_FUTURE:
            raise ApiError("Horodatage hors plage.", field="t")
    return values, recorded


def _percent(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100 else None


def _existing(device, mid):
    return db.session.execute(select(Measure.id).where(Measure.device_id == device.id,
                                                       Measure.client_id == mid)).scalar()


def ingest(device, d):
    """Enregistre une mesure. Retourne (id, doublon). Avec « mid », un renvoi de la même mesure (file d'attente
    du module après une coupure réseau) ne crée aucune ligne : l'id existant est renvoyé."""
    mid = d.get("mid")
    if mid is not None and (not isinstance(mid, str) or not MID_RE.match(mid)):
        raise ApiError("Identifiant de mesure invalide (8 à 64 caractères : lettres, chiffres, - et _).", field="mid")
    if mid is not None:
        found = _existing(device, mid)
        if found:
            device.last_seen = utcnow()  # le module communique : il est en ligne
            db.session.commit()
            return found, True
    values, recorded = parse_measure(d)
    m = Measure(device_id=device.id, recorded_at=recorded, client_id=mid, **values)
    db.session.add(m)
    device.last_seen = utcnow()  # communication réelle confirmée
    device.signal, device.battery = _percent(d.get("signal")), _percent(d.get("battery"))
    if device.offline_since is not None:
        device.offline_since = None
        alerts.device_back(device)
    alerts.check_measure(m)
    try:
        db.session.commit()
    except IntegrityError:          # même mesure reçue deux fois en parallèle : la contrainte unique tranche
        db.session.rollback()
        found = _existing(device, mid) if mid is not None else None
        if found:
            return found, True
        raise
    return m.id, False


RAIN_RATE_WINDOW = timedelta(minutes=10)  # fenêtre de calcul de l'intensité de pluie


def rain_summary(now=None):
    """Précipitations RÉELLEMENT enregistrées (colonne measures.rain = mm tombés pendant l'intervalle de la mesure,
    1 min pour le simulateur). Chaque ligne est comptée une seule fois : un renvoi après coupure (même « mid »)
    n'a jamais créé de seconde ligne (contrainte uq_measures_device_client).
    - rain : cumul des 60 dernières minutes (mm), 0.0 si les mesures de l'heure sont toutes sèches ;
    - rainRate : intensité (mm/h) = cumul des 10 dernières minutes × 6 ;
    - None (jamais 0 inventé) si aucune mesure de pluie n'a été reçue sur la fenêtre."""
    now = now or utcnow()
    rows = db.session.execute(select(Measure.recorded_at, Measure.rain)
                              .where(Measure.rain.isnot(None), Measure.recorded_at > now - HOUR,
                                     Measure.recorded_at <= now + MAX_FUTURE)).all()
    hour = [v for _, v in rows]
    recent = [v for t, v in rows if t > now - RAIN_RATE_WINDOW]
    return {"rain": round(sum(hour), 2) if hour else None,
            "rainRate": round(sum(recent) * (HOUR / RAIN_RATE_WINDOW), 2) if recent else None}


def current():
    """Dernière valeur connue de chaque grandeur, et date de dernière communication de chaque capteur.
    Précipitations : « rain » = cumul de la dernière heure, « rainInterval » = valeur de la dernière mesure."""
    out = {"t": None, **{m: None for m in METRICS}, "sensors": {}}
    latest = None
    for metric in METRICS:
        col = getattr(Measure, metric)
        row = db.session.execute(select(Measure.recorded_at, col).where(col.isnot(None))
                                 .order_by(Measure.recorded_at.desc()).limit(1)).first()
        if row:
            out[metric] = row[1]
            latest = row[0] if latest is None or row[0] > latest else latest
    out["rainInterval"] = out["rain"]
    out.update(rain_summary())
    out["t"] = to_ms(latest)
    for s in db.session.execute(select(Sensor)).scalars():
        out["sensors"][s.metric] = {"lastSeen": to_ms(s.device.last_seen), "device": s.device_id, "model": s.model}
    return out


def _circular_mean(degrees):
    x = sum(math.cos(math.radians(d)) for d in degrees)
    y = sum(math.sin(math.radians(d)) for d in degrees)
    return int(round(math.degrees(math.atan2(y, x)))) % 360


def _acc_add(buckets, key, metric, value, n):
    """Accumule n mesures de moyenne « value » ; direction : somme vectorielle (moyenne circulaire)."""
    a = buckets.setdefault(key, {}).setdefault(metric, [0, 0.0, 0.0, 0.0])  # n, somme, cos, sin
    a[0] += n
    if metric == "dir":
        a[2] += n * math.cos(math.radians(value))
        a[3] += n * math.sin(math.radians(value))
    else:
        a[1] += n * value


def _acc_points(buckets, step):
    out = []
    for key in sorted(buckets):
        p = {"t": key * step * 1000}
        for m in METRICS:
            a = buckets[key].get(m)
            if not a or not a[0]:
                p[m] = None
            elif m == "dir":
                p[m] = int(round(math.degrees(math.atan2(a[3], a[2])))) % 360
            elif m == "rain":  # précipitations : cumul (mm) sur l'intervalle, pas une moyenne
                p[m] = round(a[1], 2)
            else:
                p[m] = round(a[1] / a[0], 2)
        out.append(p)
    return out


def history(range_key):
    """Moyennes par intervalle (pas fixe selon la période) ; précipitations : somme (mm) sur l'intervalle.
    Aucun intervalle vide n'est comblé.
    1 h, 6 h, 24 h : mesures brutes. 7 j, 30 j : résumés horaires (table hourly_summaries, conservés après
    l'archivage des mesures) + mesures brutes des heures pas encore résumées."""
    if range_key not in RANGES:
        raise ApiError("Période inconnue.", field="range")
    duration, step = RANGES[range_key]
    since = utcnow() - timedelta(seconds=duration)
    buckets = {}
    bucket = lambda dt: to_ms(dt) // (step * 1000)  # noqa: E731
    raw_from = {}                                      # module -> début des mesures brutes à lire
    if step >= 3600:
        since = since.replace(minute=0, second=0, microsecond=0)
        for s in db.session.execute(select(HourlySummary).where(HourlySummary.hour_start >= since)).scalars():
            _acc_add(buckets, bucket(s.hour_start), s.metric, s.avg_value, s.sample_count)
            nxt = s.hour_start + HOUR
            if raw_from.get(s.device_id) is None or nxt > raw_from[s.device_id]:
                raw_from[s.device_id] = nxt
    cond = Measure.recorded_at >= since
    if raw_from:  # heures déjà résumées exclues (aucun double comptage)
        cond = or_(*[(Measure.device_id == dev) & (Measure.recorded_at >= start) for dev, start in raw_from.items()],
                   (Measure.recorded_at >= since) & Measure.device_id.notin_(list(raw_from)))
    for r in db.session.execute(select(Measure).where(cond)).scalars():
        for m in METRICS:
            v = getattr(r, m)
            if v is not None:
                _acc_add(buckets, bucket(r.recorded_at), m, v, 1)
    return _acc_points(buckets, step)
