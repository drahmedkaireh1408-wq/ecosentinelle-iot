"""Authentification des modules ESP32 : en-têtes X-Device-Id et X-Device-Key.
Seule l'empreinte SHA-256 de la clé est stockée en base."""
import hashlib
import hmac
import secrets

from ..extensions import db
from ..models.device import Device
from ..utils.errors import ApiError


def generate_device_key():
    return secrets.token_urlsafe(32)


def hash_device_key(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def authenticate_device(request):
    device_id = (request.headers.get("X-Device-Id") or "").strip()[:32]
    key = request.headers.get("X-Device-Key") or ""
    device = db.session.get(Device, device_id) if device_id else None
    # empreinte toujours comparée : même durée que le module existe ou non
    expected = device.key_hash if device else hash_device_key(secrets.token_hex(16))
    if not key or not hmac.compare_digest(hash_device_key(key), expected) or not device:
        raise ApiError("Module non autorisé.", 401)
    return device
