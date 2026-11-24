"""Gestion réservée à l'administrateur : stations, capteurs, seuils, alertes."""
from flask import Blueprint, jsonify, request

from ..security.sessions import require_permission
from ..services import alerts as alert_service
from ..services import stations as station_service
from ..utils.validation import json_body

bp = Blueprint("admin", __name__, url_prefix="/api")


@bp.post("/stations")
def create_station():
    require_permission("stations.manage")
    device, key = station_service.create(json_body(request))
    # la clé du module n'est renvoyée qu'une seule fois (seule son empreinte est stockée)
    return jsonify(station=station_service.to_json(device), deviceKey=key), 201


@bp.patch("/stations/<device_id>")
def update_station(device_id):
    require_permission("stations.manage")
    return jsonify(station=station_service.to_json(station_service.update(device_id, json_body(request))))


@bp.delete("/stations/<device_id>")
def delete_station(device_id):
    require_permission("stations.manage")
    station_service.delete(device_id)
    return jsonify(ok=True)


@bp.post("/stations/<device_id>/sensors")
def add_sensor(device_id):
    require_permission("sensors.manage")
    return jsonify(sensor=station_service.sensor_json(station_service.add_sensor(device_id, json_body(request)))), 201


@bp.patch("/sensors/<int:sensor_id>")
def update_sensor(sensor_id):
    require_permission("sensors.manage")
    return jsonify(sensor=station_service.sensor_json(station_service.update_sensor(sensor_id, json_body(request))))


@bp.delete("/sensors/<int:sensor_id>")
def delete_sensor(sensor_id):
    require_permission("sensors.manage")
    station_service.delete_sensor(sensor_id)
    return jsonify(ok=True)


@bp.put("/thresholds")
def set_thresholds():
    require_permission("thresholds.manage")
    return jsonify(alert_service.set_thresholds(json_body(request)))


@bp.post("/alerts/<int:alert_id>/ack")
def acknowledge_alert(alert_id):
    u = require_permission("alerts.manage")
    return jsonify(alert=alert_service.acknowledge(alert_id, u).to_json())


@bp.post("/alerts/<int:alert_id>/resolve")
def resolve_alert(alert_id):
    u = require_permission("alerts.manage")
    return jsonify(alert=alert_service.resolve(alert_id, u).to_json())


@bp.delete("/alerts/<int:alert_id>")
def delete_alert(alert_id):
    require_permission("alerts.manage")
    alert_service.delete_alert(alert_id)
    return jsonify(ok=True)
