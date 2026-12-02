"""Utilisateurs : pays de résidence.

Révision : 0009
Précédente : 0008
Créée le : 2026-11-27

Ajout d'une colonne FACULTATIVE « users.country » (code ISO 3166-1 alpha-2, ex. « DJ »).
Aucune ligne existante n'est modifiée ni supprimée : les comptes existants ont country vide
jusqu'à ce que l'utilisateur choisisse son pays dans Paramètres → Mon profil.
Le fuseau horaire reste dans users.timezone (0003).
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("country", sa.String(2), nullable=True))


def downgrade():
    # DROP COLUMN direct (MySQL, SQLite >= 3.35) : pas de recréation de la table « users », donc aucune
    # suppression en cascade des lignes liées (jetons, identités…)
    op.drop_column("users", "country")
