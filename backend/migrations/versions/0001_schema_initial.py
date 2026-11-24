"""Schéma initial : utilisateurs, identités OAuth, modules ESP32, capteurs, mesures, alertes, seuils, prévisions.

Révision : 0001
Précédente : aucune
Créée le : 2026-11-09

NON EXÉCUTÉE. À appliquer après accord, une fois la base MySQL créée : flask --app wsgi db upgrade
Aperçu du SQL sans connexion : flask --app wsgi db upgrade --sql
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}
DT_MS = sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql")
BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.String(32), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("pass_hash", sa.String(255), nullable=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("photo", sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"), nullable=True),
        sa.Column("provider_photo", sa.String(600), nullable=True),
        sa.Column("session_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        **MYSQL,
    )
    op.create_table(
        "identities",
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("user_id", sa.String(32), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_identities_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("provider", "subject", name="pk_identities"),
        **MYSQL,
    )
    op.create_index("ix_identities_user_id", "identities", ["user_id"])

    op.create_table(
        "devices",
        sa.Column("id", sa.String(32), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("last_seen", sa.DateTime(), nullable=True),
        sa.Column("offline_since", sa.DateTime(), nullable=True),
        sa.Column("signal", sa.SmallInteger(), nullable=True),
        sa.Column("battery", sa.SmallInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_devices"),
        **MYSQL,
    )
    op.create_table(
        "sensors",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(32), nullable=False),
        sa.Column("metric", sa.String(10), nullable=False),
        sa.Column("model", sa.String(40), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_sensors_device_id_devices", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_sensors"),
        sa.UniqueConstraint("device_id", "metric", name="uq_sensors_device_metric"),
        **MYSQL,
    )
    op.create_table(
        "measures",
        sa.Column("id", BIG_ID, autoincrement=True, nullable=False),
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
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_measures_device_id_devices"),
        sa.PrimaryKeyConstraint("id", name="pk_measures"),
        **MYSQL,
    )
    op.create_index("ix_measures_recorded_at", "measures", ["recorded_at"])
    op.create_index("ix_measures_device_time", "measures", ["device_id", "recorded_at"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("level", sa.String(12), nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        sa.Column("metric", sa.String(10), nullable=True),
        sa.Column("device_id", sa.String(32), nullable=True),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("message_key", sa.String(60), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("created_at", DT_MS, nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_alerts_device_id_devices", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_alerts"),
        **MYSQL,
    )
    op.create_index("ix_alerts_created_at", "alerts", ["created_at"])

    op.create_table(
        "thresholds",
        sa.Column("metric", sa.String(10), nullable=False),
        sa.Column("min_value", sa.Float(), nullable=True),
        sa.Column("max_value", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("metric", name="pk_thresholds"),
        **MYSQL,
    )

    op.create_table(
        "forecast_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("horizon", sa.String(4), nullable=False),
        sa.Column("model", sa.String(60), nullable=True),
        sa.Column("generated_at", DT_MS, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_forecast_runs"),
        **MYSQL,
    )
    op.create_index("ix_forecast_runs_horizon_time", "forecast_runs", ["horizon", "generated_at"])
    op.create_table(
        "forecast_points",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("target_at", DT_MS, nullable=False),
        sa.Column("temp", sa.Float(), nullable=True),
        sa.Column("hum", sa.Float(), nullable=True),
        sa.Column("aqi", sa.Float(), nullable=True),
        sa.Column("wind", sa.Float(), nullable=True),
        sa.Column("dir", sa.SmallInteger(), nullable=True),
        sa.Column("rain", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["forecast_runs.id"], name="fk_forecast_points_run_id_forecast_runs", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_forecast_points"),
        **MYSQL,
    )
    op.create_index("ix_forecast_points_run_id", "forecast_points", ["run_id"])


def downgrade():
    op.drop_index("ix_forecast_points_run_id", table_name="forecast_points")
    op.drop_table("forecast_points")
    op.drop_index("ix_forecast_runs_horizon_time", table_name="forecast_runs")
    op.drop_table("forecast_runs")
    op.drop_table("thresholds")
    op.drop_index("ix_alerts_created_at", table_name="alerts")
    op.drop_table("alerts")
    op.drop_index("ix_measures_device_time", table_name="measures")
    op.drop_index("ix_measures_recorded_at", table_name="measures")
    op.drop_table("measures")
    op.drop_table("sensors")
    op.drop_table("devices")
    op.drop_index("ix_identities_user_id", table_name="identities")
    op.drop_table("identities")
    op.drop_table("users")
