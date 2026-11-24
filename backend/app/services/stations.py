"""Stations (modules ESP32) et capteurs : gestion par l'administrateur."""
import re

from sqlalchemy import exists, select

from ..extensions import db
from ..models.device import METRICS, Device, Sensor
from ..models.measure import Measure
from ..models.summary import MeasureArchive
from ..security.devices import generate_device_key, hash_device_key
from ..utils.errors import ApiError
from ..utils.timeutil import to_ms

ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,32}$")


def _text(d, key, maxlen, required=False):
    v = re.sub(r"\s+", " ", str(d.get(key) or "")).strip()
    if (required and not v) or len(v) > maxlen or re.search(r"[\x00-\x1f<>]", v):
        raise ApiError(f"Champ « {key} » invalide.", field=key)
    return v or None


def sensor_json(s):
    return {"id": s.id, "stationId": s.device_id, "metric": s.metric, "model": s.model, "name": s.name}


def to_json(d):
    return {"id": d.id, "name": d.name, "location": d.location, "lastSeen": to_ms(d.last_seen),
            "sensors": [sensor_json(s) for s in d.sensors]}


def list_stations():
    return db.session.execute(select(Device).order_by(Device.id)).scalars().all()


def _get(device_id):
    d = db.session.get(Device, device_id)
    if not d:
        raise ApiError("Station introuvable.", 404)
    return d


def create(d):
    device_id = str(d.get("id") or "").strip()
    if not ID_RE.match(device_id):
        raise ApiError("Identifiant invalide (2 à 32 caractères : lettres, chiffres, - et _).", field="id")
    if db.session.get(Device, device_id):
        raise ApiError("Cette station existe déjà.", 409, "id")
    key = generate_device_key()
    device = Device(id=device_id, name=_text(d, "name", 80, True), location=_text(d, "location", 120),
                    key_hash=hash_device_key(key))
    db.session.add(device)
    db.session.commit()
    return device, key


def update(device_id, d):
    device = _get(device_id)
    if "name" in d:
        device.name = _text(d, "name", 80, True)
    if "location" in d:
        device.location = _text(d, "location", 120)
    db.session.commit()
    return device


def delete(device_id):
    """Refusée si la station a des mesures : aucune donnée n'est supprimée par cette action."""
    device = _get(device_id)
    has_data = db.session.scalar(select(exists().where(Measure.device_id == device_id))) or \
        db.session.scalar(select(exists().where(MeasureArchive.device_id == device_id)))
    if has_data:
        raise ApiError("Cette station possède des mesures : suppression refusée pour ne perdre aucune donnée.", 409)
    db.session.delete(device)
    db.session.commit()


def _sensor_fields(d, partial=False):
    out = {}
    if not partial or "metric" in d:
        if d.get("metric") not in METRICS:
            raise ApiError(f"Grandeur inconnue (valeurs : {', '.join(METRICS)}).", field="metric")
        out["metric"] = d["metric"]
    if not partial or "model" in d:
        out["model"] = _text(d, "model", 40, True)
    if not partial or "name" in d:
        out["name"] = _text(d, "name", 80, True)
    return out


def add_sensor(device_id, d):
    device = _get(device_id)
    fields = _sensor_fields(d)
    if any(s.metric == fields["metric"] for s in device.sensors):
        raise ApiError("Cette station a déjà un capteur pour cette grandeur.", 409, "metric")
    s = Sensor(device_id=device.id, **fields)
    db.session.add(s)
    db.session.commit()
    return s


def update_sensor(sensor_id, d):
    s = db.session.get(Sensor, sensor_id)
    if not s:
        raise ApiError("Capteur introuvable.", 404)
    for k, v in _sensor_fields(d, partial=True).items():
        setattr(s, k, v)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise ApiError("Cette station a déjà un capteur pour cette grandeur.", 409, "metric")
    return s


def delete_sensor(sensor_id):
    """Les mesures sont rattachées à la station, pas au capteur : elles sont conservées."""
    s = db.session.get(Sensor, sensor_id)
    if not s:
        raise ApiError("Capteur introuvable.", 404)
    db.session.delete(s)
    db.session.commit()
