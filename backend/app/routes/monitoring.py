"""Consultation : alertes, notifications, capteurs, stations, seuils, prévisions."""
from flask import Blueprint, jsonify, request

from ..security.sessions import require_permission
from ..services import alerts as alert_service
from ..services import app_settings
from ..services import forecast as forecast_service
from ..services import notifications as notification_service
from ..services import sensors as sensor_service
from ..services import stations as station_service

bp = Blueprint("monitoring", __name__, url_prefix="/api")


@bp.get("/alerts")
def alerts():
    require_permission("notifications.view")
    status = request.args.get("status")
    if status not in (None, "open", "active", "acknowledged", "resolved"):
        status = None
    return jsonify([a.to_json() for a in alert_service.list_alerts(status=status)])


@bp.get("/notifications")
def notifications():
    u = require_permission("notifications.view")
    items = notification_service.list_for(u)
    return jsonify(notifications=[n.to_json() for n in items], unread=notification_service.unread_count(u))


@bp.post("/notifications/<int:nid>/read")
def notification_read(nid):
    u = require_permission("notifications.view")
    notification_service.mark_read(u, nid)
    return jsonify(ok=True, unread=notification_service.unread_count(u))


@bp.post("/notifications/read-all")
def notifications_read_all():
    u = require_permission("notifications.view")
    notification_service.mark_all_read(u)
    return jsonify(ok=True, unread=0)


@bp.get("/sensors")
def sensors():
    require_permission("measures.view")
    return jsonify(sensor_service.list_sensors(app_settings.get("sensor_online_max_age")))


@bp.get("/stations")
def stations():
    require_permission("measures.view")
    return jsonify([station_service.to_json(d) for d in station_service.list_stations()])


@bp.get("/thresholds")
def thresholds():
    require_permission("measures.view")
    return jsonify(alert_service.thresholds_json())


@bp.get("/forecast")
def forecast():
    require_permission("measures.view")
    return jsonify(forecast_service.latest(request.args.get("horizon", "24h")))
