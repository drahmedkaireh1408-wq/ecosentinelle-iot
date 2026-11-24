"""Mesures : lecture par le dashboard (session) et réception depuis les modules ESP32 (clé du module)."""
from flask import Blueprint, jsonify, request

from ..security.devices import authenticate_device
from ..security.sessions import require_permission
from ..services import measures as measure_service
from ..utils.validation import json_body

bp = Blueprint("measures", __name__, url_prefix="/api")


@bp.get("/current")
def current():
    require_permission("measures.view")
    return jsonify(measure_service.current())


@bp.get("/history")
def history():
    require_permission("history.view")
    return jsonify(measure_service.history(request.args.get("range", "24h")))


@bp.post("/measures")
def ingest():
    """Appelé par un module : en-têtes X-Device-Id / X-Device-Key, corps JSON {mid?, t?, temp?, hum?, aqi?, ...}.
    201 : mesure enregistrée. 200 + duplicate : mesure déjà reçue (même « mid »), rien n'est ajouté."""
    device = authenticate_device(request)
    mid, duplicate = measure_service.ingest(device, json_body(request))
    if duplicate:
        return jsonify(ok=True, id=mid, duplicate=True), 200
    return jsonify(ok=True, id=mid), 201
