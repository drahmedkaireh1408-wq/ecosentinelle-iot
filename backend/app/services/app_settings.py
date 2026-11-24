"""Paramètres de l'application : liste fermée de clés, valeurs validées, repli sur la configuration (.env).
Chaque paramètre pilote un comportement déjà présent dans le code (aucune option sans effet)."""
import json

from flask import current_app

from ..extensions import db
from ..models.setting import AppSetting
from ..utils.errors import ApiError


def _int(lo, hi):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise ValueError(f"entier entre {lo} et {hi}")
        return v
    return check


def _bool(v):
    if not isinstance(v, bool):
        raise ValueError("vrai ou faux")
    return v


def _choice(*allowed):
    def check(v):
        if v not in allowed:
            raise ValueError(" | ".join(allowed))
        return v
    return check


# clé -> (validation, valeur par défaut, description)
SPECS = {
    "allow_registration": (_bool, lambda cfg: True, "Autoriser la création de compte depuis la page de connexion"),
    "sensor_online_max_age": (_int(30, 3600), lambda cfg: cfg["SENSOR_ONLINE_MAX_AGE"],
                              "Délai (s) sans mesure après lequel un capteur est « Hors ligne »"),
    "alert_repeat_minutes": (_int(1, 1440), lambda cfg: 10, "Délai (min) avant de répéter une même alerte"),
    # niveau minimal des alertes envoyées par e-mail aux administrateurs (off = aucun e-mail)
    "alert_email_level": (_choice("off", "warning", "critical"), lambda cfg: "critical",
                          "Alertes envoyées par e-mail aux administrateurs (off | warning | critical)"),
}


def get(key):
    row = db.session.get(AppSetting, key)
    if row is not None:
        try:
            return SPECS[key][0](json.loads(row.value))
        except (ValueError, TypeError, json.JSONDecodeError):
            current_app.logger.warning("Paramètre %s invalide en base : valeur par défaut utilisée.", key)
    return SPECS[key][1](current_app.config)


def all_settings():
    return {k: {"value": get(k), "default": spec[1](current_app.config), "description": spec[2],
                **(db.session.get(AppSetting, k).meta() if db.session.get(AppSetting, k) else {"updatedAt": None, "updatedBy": None})}
            for k, spec in SPECS.items()}


def update(patch, user):
    if not isinstance(patch, dict) or not patch:
        raise ApiError("Aucun paramètre fourni.")
    clean = {}
    for k, v in patch.items():
        if k not in SPECS:
            raise ApiError(f"Paramètre inconnu : {k}.", field=k)
        try:
            clean[k] = SPECS[k][0](v)
        except ValueError as e:
            raise ApiError(f"Valeur invalide pour « {k} » ({e}).", field=k)
    for k, v in clean.items():
        row = db.session.get(AppSetting, k) or AppSetting(key=k)
        row.value, row.updated_by = json.dumps(v), user.id
        db.session.add(row)
    db.session.commit()
    return all_settings()
