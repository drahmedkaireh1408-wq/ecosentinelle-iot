"""Notifications : une ligne par utilisateur et par alerte, avec l'état lu / non lu."""
from ..extensions import db
from ..utils.timeutil import to_ms, utcnow
from .measure import DateTimeMs


class Notification(db.Model):
    __tablename__ = "notifications"
    __table_args__ = (db.UniqueConstraint("user_id", "alert_id", name="uq_notifications_user_alert"),)

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.String(32), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    alert_id = db.Column(db.Integer, db.ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(DateTimeMs, nullable=False, default=utcnow)
    read_at = db.Column(DateTimeMs)

    alert = db.relationship("Alert", lazy="joined", back_populates="notifications")

    def to_json(self):
        return {"id": self.id, "read": self.read_at is not None, "readAt": to_ms(self.read_at),
                "t": to_ms(self.created_at), "alert": self.alert.to_json()}
