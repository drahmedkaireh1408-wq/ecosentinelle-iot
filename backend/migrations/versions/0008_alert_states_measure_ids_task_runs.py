"""Finalisation : cycle de vie des alertes, identifiant unique des mesures, journal des tâches planifiées.

Révision : 0008
Précédente : 0007
Créée le : 2026-11-24

Migration NON DESTRUCTIVE (ajouts uniquement, aucune ligne supprimée) :
- alerts : status (active | acknowledged | resolved), acknowledged_at, acknowledged_by (-> users, SET NULL),
  resolved_at, email_state (pending | sent | failed | skipped), email_attempts.
  Alertes existantes : les événements « info » (ex. « Module reconnecté ») deviennent « resolved » ; les autres
  restent « active » et seront résolues automatiquement au retour à la normale. Aucune n'est envoyée par e-mail.
- measures.client_id + contrainte unique (device_id, client_id) : un module qui renvoie une mesure après une coupure
  réseau ne crée pas de doublon. NULL reste autorisé (modules qui n'envoient pas d'identifiant).
- measure_archives.client_id : l'identifiant est conservé à l'archivage.
- task_runs : journal des exécutions (début, fin, statut, nombre d'éléments) pour le suivi et la reprise.
Les tables hourly_summaries (résumés horaires) et measure_archives (archives) existantes sont réutilisées.
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}
BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade():
    with op.batch_alter_table("alerts") as b:
        b.add_column(sa.Column("status", sa.String(12), nullable=False, server_default="active"))
        b.add_column(sa.Column("acknowledged_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("acknowledged_by", sa.String(32), nullable=True))
        b.add_column(sa.Column("resolved_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("email_state", sa.String(10), nullable=False, server_default="skipped"))
        b.add_column(sa.Column("email_attempts", sa.SmallInteger(), nullable=False, server_default="0"))
        b.create_foreign_key("fk_alerts_acknowledged_by_users", "users", ["acknowledged_by"], ["id"], ondelete="SET NULL")
        b.create_index("ix_alerts_status", ["status"])
        b.create_index("ix_alerts_email_state", ["email_state"])
    op.execute("UPDATE alerts SET status = 'resolved', resolved_at = created_at WHERE level = 'info'")

    with op.batch_alter_table("measures") as b:
        b.add_column(sa.Column("client_id", sa.String(64), nullable=True))
        b.create_unique_constraint("uq_measures_device_client", ["device_id", "client_id"])
    with op.batch_alter_table("measure_archives") as b:
        b.add_column(sa.Column("client_id", sa.String(64), nullable=True))

    op.create_table(
        "task_runs",
        sa.Column("id", BigId, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("items", sa.Integer(), nullable=True),
        sa.Column("detail", sa.String(255), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_task_runs"),
        **MYSQL,
    )
    op.create_index("ix_task_runs_name_started", "task_runs", ["name", "started_at"])


def downgrade():
    op.drop_index("ix_task_runs_name_started", table_name="task_runs")
    op.drop_table("task_runs")
    with op.batch_alter_table("measure_archives") as b:
        b.drop_column("client_id")
    with op.batch_alter_table("measures") as b:
        b.drop_constraint("uq_measures_device_client", type_="unique")
        b.drop_column("client_id")
    with op.batch_alter_table("alerts") as b:
        b.drop_index("ix_alerts_email_state")
        b.drop_index("ix_alerts_status")
        b.drop_constraint("fk_alerts_acknowledged_by_users", type_="foreignkey")
        for c in ("email_attempts", "email_state", "resolved_at", "acknowledged_by", "acknowledged_at", "status"):
            b.drop_column(c)
