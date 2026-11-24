"""Capteurs : état de connexion calculé sur la dernière communication réelle."""
from datetime import timedelta

from sqlalchemy import select

from ..extensions import db
from ..models.device import Sensor
from ..utils.timeutil import to_ms, utcnow


def status(device, max_age):
    """'online' si une mesure a été reçue il y a moins de max_age secondes ; 'unavailable' si jamais."""
    if device.last_seen is None:
        return "unavailable"
    return "online" if utcnow() - device.last_seen < timedelta(seconds=max_age) else "offline"


def list_sensors(max_age):
    out = []
    for s in db.session.execute(select(Sensor).order_by(Sensor.device_id, Sensor.id)).scalars():
        d = s.device
        st = status(d, max_age)
        out.append({
            "id": d.id, "name": s.name, "model": f"ESP32 · {s.model}", "metric": s.metric,
            # signal et batterie ne sont transmis que s'ils viennent d'une communication en cours
            "signal": d.signal if st == "online" else None, "battery": d.battery if st == "online" else None,
            "lastSeen": to_ms(d.last_seen), "status": st,
        })
    return out
