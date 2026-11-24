"""Utilisateurs : dernière connexion (UTC) et fuseau horaire.

Révision : 0003
Précédente : 0002
Créée le : 2026-11-09

Ajout de deux colonnes FACULTATIVES à « users » : aucune ligne existante n'est modifiée ni supprimée
(les comptes existants auront last_login_at et timezone vides jusqu'à leur prochaine connexion).
users.created_at existe déjà (0001) et reste inchangé.
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("last_login_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("timezone", sa.String(64), nullable=True))


def downgrade():
    with op.batch_alter_table("users") as b:
        b.drop_column("timezone")
        b.drop_column("last_login_at")
