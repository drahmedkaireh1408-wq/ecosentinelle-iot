"""Limitation de fréquence persistante (2FA de connexion, envois d'e-mails, essais de codes).

Révision : 0007
Précédente : 0006
Créée le : 2026-11-14

- Nouvelle table rate_limit_hits : une ligne par tentative (compteur, empreinte HMAC de la clé, date).
  Les compteurs sont ainsi partagés entre processus et conservés après un redémarrage du serveur.
Aucune table existante n'est modifiée ; aucune ligne n'est supprimée.
Les codes 2FA de connexion utilisent la table auth_tokens existante (purpose = 'login_2fa').
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "rate_limit_hits",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("bucket", sa.String(length=32), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_rate_limit_hits_lookup", "rate_limit_hits", ["bucket", "key_hash", "created_at"])
    op.create_index("ix_rate_limit_hits_purge", "rate_limit_hits", ["bucket", "created_at"])


def downgrade():
    op.drop_index("ix_rate_limit_hits_purge", table_name="rate_limit_hits")
    op.drop_index("ix_rate_limit_hits_lookup", table_name="rate_limit_hits")
    op.drop_table("rate_limit_hits")
