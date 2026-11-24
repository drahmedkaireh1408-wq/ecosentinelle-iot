"""Rôles et permissions de l'application, notifications, résumés horaires, archives, localisation des stations.

Révision : 0002
Précédente : 0001
Créée le : 2026-11-09

- roles / permissions / role_permissions : rôles « admin » (Administrateur) et « user » (Utilisateur)
- users.role (texte) remplacé par users.role_id (clé étrangère vers roles)
- devices.location ; tables notifications, hourly_summaries, measure_archives
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}
DT_MS = sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql")
BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

# Données de référence (copie figée : la migration ne dépend pas du code de l'application)
PERMISSIONS = [
    (1, "users.manage", "Gérer les utilisateurs et leurs rôles"),
    (2, "stations.manage", "Ajouter, modifier et supprimer des stations"),
    (3, "sensors.manage", "Gérer les capteurs"),
    (4, "thresholds.manage", "Configurer les seuils des alertes"),
    (5, "alerts.manage", "Gérer les alertes"),
    (6, "settings.manage", "Gérer les paramètres autorisés de l'application"),
    (7, "dashboard.view", "Consulter le tableau de bord"),
    (8, "measures.view", "Visualiser les mesures environnementales"),
    (9, "history.view", "Consulter les graphiques et les historiques"),
    (10, "notifications.view", "Recevoir et consulter les notifications"),
    (11, "profile.edit", "Modifier les informations autorisées de son propre profil"),
]
ROLES = [(1, "admin", "Administrateur"), (2, "user", "Utilisateur")]
ROLE_PERMISSIONS = [(1, p[0]) for p in PERMISSIONS] + [(2, pid) for pid in (7, 8, 9, 10, 11)]


def upgrade():
    roles = op.create_table(
        "roles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("label", sa.String(40), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_roles"),
        sa.UniqueConstraint("code", name="uq_roles_code"),
        **MYSQL,
    )
    permissions = op.create_table(
        "permissions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_permissions"),
        sa.UniqueConstraint("code", name="uq_permissions_code"),
        **MYSQL,
    )
    role_permissions = op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.Integer(), nullable=False),
        sa.Column("permission_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], name="fk_role_permissions_role_id_roles", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.id"],
                                name="fk_role_permissions_permission_id_permissions", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("role_id", "permission_id", name="pk_role_permissions"),
        **MYSQL,
    )
    op.bulk_insert(roles, [{"id": i, "code": c, "label": lb} for i, c, lb in ROLES])
    op.bulk_insert(permissions, [{"id": i, "code": c, "description": d} for i, c, d in PERMISSIONS])
    op.bulk_insert(role_permissions, [{"role_id": r, "permission_id": p} for r, p in ROLE_PERMISSIONS])

    # users.role (texte) -> users.role_id (clé étrangère). Les comptes éventuels gardent leur rôle.
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("role_id", sa.Integer(), nullable=True))
    op.execute("UPDATE users SET role_id = CASE WHEN role = 'Administrateur' THEN 1 ELSE 2 END")
    with op.batch_alter_table("users") as b:
        b.alter_column("role_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_users_role_id_roles", "roles", ["role_id"], ["id"])
        b.create_index("ix_users_role_id", ["role_id"])
        b.drop_column("role")

    with op.batch_alter_table("devices") as b:
        b.add_column(sa.Column("location", sa.String(120), nullable=True))

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.String(32), nullable=False),
        sa.Column("alert_id", sa.Integer(), nullable=False),
        sa.Column("created_at", DT_MS, nullable=False),
        sa.Column("read_at", DT_MS, nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_notifications_user_id_users", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["alert_id"], ["alerts.id"], name="fk_notifications_alert_id_alerts", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
        sa.UniqueConstraint("user_id", "alert_id", name="uq_notifications_user_alert"),
        **MYSQL,
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_alert_id", "notifications", ["alert_id"])

    op.create_table(
        "hourly_summaries",
        sa.Column("id", BIG_ID, autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(32), nullable=False),
        sa.Column("hour_start", sa.DateTime(), nullable=False),
        sa.Column("metric", sa.String(10), nullable=False),
        sa.Column("avg_value", sa.Float(), nullable=False),
        sa.Column("min_value", sa.Float(), nullable=False),
        sa.Column("max_value", sa.Float(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_hourly_summaries_device_id_devices", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_hourly_summaries"),
        sa.UniqueConstraint("device_id", "hour_start", "metric", name="uq_hourly_summaries_slot"),
        **MYSQL,
    )
    op.create_index("ix_hourly_summaries_hour_start", "hourly_summaries", ["hour_start"])

    op.create_table(
        "measure_archives",
        sa.Column("id", BIG_ID, autoincrement=False, nullable=False),
        sa.Column("device_id", sa.String(32), nullable=False),
        sa.Column("recorded_at", DT_MS, nullable=False),
        sa.Column("received_at", DT_MS, nullable=False),
        sa.Column("temp", sa.Float(), nullable=True),
        sa.Column("hum", sa.Float(), nullable=True),
        sa.Column("aqi", sa.Float(), nullable=True),
        sa.Column("press", sa.Float(), nullable=True),
        sa.Column("wind", sa.Float(), nullable=True),
        sa.Column("dir", sa.SmallInteger(), nullable=True),
        sa.Column("rain", sa.Float(), nullable=True),
        sa.Column("archived_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_measure_archives_device_id_devices"),
        sa.PrimaryKeyConstraint("id", name="pk_measure_archives"),
        **MYSQL,
    )
    op.create_index("ix_measure_archives_device_id", "measure_archives", ["device_id"])
    op.create_index("ix_measure_archives_recorded_at", "measure_archives", ["recorded_at"])


def downgrade():
    op.drop_index("ix_measure_archives_recorded_at", table_name="measure_archives")
    op.drop_index("ix_measure_archives_device_id", table_name="measure_archives")
    op.drop_table("measure_archives")
    op.drop_index("ix_hourly_summaries_hour_start", table_name="hourly_summaries")
    op.drop_table("hourly_summaries")
    op.drop_index("ix_notifications_alert_id", table_name="notifications")
    op.drop_index("ix_notifications_user_id", table_name="notifications")
    op.drop_table("notifications")
    with op.batch_alter_table("devices") as b:
        b.drop_column("location")
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("role", sa.String(20), nullable=False, server_default="Utilisateur"))
    op.execute("UPDATE users SET role = CASE WHEN role_id = 1 THEN 'Administrateur' ELSE 'Utilisateur' END")
    with op.batch_alter_table("users") as b:
        b.drop_index("ix_users_role_id")
        b.drop_constraint("fk_users_role_id_roles", type_="foreignkey")
        b.drop_column("role_id")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
    op.drop_table("roles")
