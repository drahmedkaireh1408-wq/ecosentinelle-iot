"""Code de vérification à 6 chiffres : compteur d'essais par code.

Révision : 0006
Précédente : 0005
Créée le : 2026-11-14

- auth_tokens.attempts (entier, 0 par défaut) : nombre d'essais erronés ; au 5e, le code est annulé.
Les codes eux-mêmes ne sont jamais stockés : seule leur empreinte HMAC-SHA256 l'est (colonne token_hash existante).
Aucune ligne existante n'est modifiée ; users.is_active et users.email_verified_at restent inchangés.
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("auth_tokens") as b:
        b.add_column(sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    with op.batch_alter_table("auth_tokens") as b:
        b.drop_column("attempts")
