"""Paramètres de l'application (permission settings.manage)."""
from flask import Blueprint, jsonify, request

from ..security.sessions import require_permission
from ..services import app_settings
from ..utils.validation import json_body

bp = Blueprint("settings", __name__, url_prefix="/api/settings")


@bp.get("")
def get_settings():
    require_permission("settings.manage")
    return jsonify(app_settings.all_settings())


@bp.put("")
def put_settings():
    me = require_permission("settings.manage")
    return jsonify(app_settings.update(json_body(request), me))
