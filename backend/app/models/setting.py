"""Paramètres de l'application modifiables par un administrateur (permission settings.manage)."""
from ..extensions import db
from ..utils.timeutil import to_ms, utcnow


class AppSetting(db.Model):
    __tablename__ = "app_settings"

    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.String(255), nullable=False)          # valeur encodée en JSON
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(32), db.ForeignKey("users.id", ondelete="SET NULL"))

    def meta(self):
        return {"updatedAt": to_ms(self.updated_at), "updatedBy": self.updated_by}
