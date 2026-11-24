"""Notifications par utilisateur (état lu / non lu)."""
from sqlalchemy import func, select, update

from ..extensions import db
from ..models.notification import Notification
from ..models.role import Permission, Role, role_permissions
from ..models.user import User
from ..utils.errors import ApiError
from ..utils.timeutil import utcnow


def fan_out(alert):
    """Crée une notification de l'alerte pour chaque utilisateur autorisé à recevoir les notifications."""
    q = (select(User.id).join(Role, User.role_id == Role.id)
         .join(role_permissions, role_permissions.c.role_id == Role.id)
         .join(Permission, Permission.id == role_permissions.c.permission_id)
         .where(Permission.code == "notifications.view"))
    for uid in db.session.execute(q).scalars():
        db.session.add(Notification(user_id=uid, alert=alert))


def list_for(user, limit=100):
    return db.session.execute(select(Notification).where(Notification.user_id == user.id)
                              .order_by(Notification.created_at.desc(), Notification.id.desc())
                              .limit(limit)).scalars().all()


def unread_count(user):
    return db.session.scalar(select(func.count()).select_from(Notification)
                             .where(Notification.user_id == user.id, Notification.read_at.is_(None)))


def mark_read(user, nid):
    n = db.session.get(Notification, nid)
    if not n or n.user_id != user.id:  # jamais la notification d'un autre utilisateur
        raise ApiError("Notification introuvable.", 404)
    if n.read_at is None:
        n.read_at = utcnow()
        db.session.commit()


def mark_all_read(user):
    db.session.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
                       .values(read_at=utcnow()))
    db.session.commit()
