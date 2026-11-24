"""RBAC : activation / désactivation des comptes et paramètres de l'application.

Révision : 0005
Précédente : 0004
Créée le : 2026-11-14

- users.is_active : tous les comptes EXISTANTS restent actifs (valeur par défaut TRUE) ; aucun n'est modifié autrement.
- app_settings : paramètres modifiables par un administrateur (permission settings.manage, déjà en base depuis 0002).
Les tables roles / permissions / role_permissions sont réutilisées telles quelles : rien n'y est ajouté ni retiré.
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def upgrade():
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(50), nullable=False),
        sa.Column("value", sa.String(255), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(32), nullable=True),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name="fk_app_settings_updated_by_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("key", name="pk_app_settings"),
        **MYSQL,
    )


def downgrade():
    op.drop_table("app_settings")
    with op.batch_alter_table("users") as b:
        b.drop_column("is_active")
