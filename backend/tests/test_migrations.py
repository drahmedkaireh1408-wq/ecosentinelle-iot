"""Les migrations 0001 + 0002 doivent produire exactement le schéma des modèles.
Elles sont appliquées ici sur une base SQLite EN MÉMOIRE uniquement (jamais sur MySQL)."""
import importlib.util
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

from app.extensions import db

VERSIONS = Path(__file__).resolve().parent.parent / "migrations" / "versions"
TABLES = {"users", "identities", "devices", "sensors", "measures", "alerts", "thresholds", "forecast_runs",
          "forecast_points", "roles", "permissions", "role_permissions", "notifications", "hourly_summaries",
          "measure_archives", "auth_tokens", "app_settings", "rate_limit_hits", "task_runs"}


def _load(name):
    spec = importlib.util.spec_from_file_location(name, next(VERSIONS.glob(name + "_*.py")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migrations_match_models_and_seed_roles(app):
    m1, m2, m3, m4, m5 = _load("0001"), _load("0002"), _load("0003"), _load("0004"), _load("0005")
    m6, m7, m8, m9 = _load("0006"), _load("0007"), _load("0008"), _load("0009")
    assert m9.down_revision == m8.revision
    assert m8.down_revision == m7.revision and m7.down_revision == m6.revision
    assert m2.down_revision == m1.revision and m3.down_revision == m2.revision and m4.down_revision == m3.revision
    assert m5.down_revision == m4.revision and m6.down_revision == m5.revision
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            m1.upgrade()
            # un compte créé avant 0002 doit garder son rôle
            conn.execute(text("INSERT INTO users (id, name, email, role, provider, session_version, created_at) "
                              "VALUES ('u1', 'Ancien Admin', 'a@test.dj', 'Administrateur', 'email', 0, '2026-01-01')"))
            m2.upgrade()
            m3.upgrade()
            m4.upgrade()
            m5.upgrade()
            # un jeton créé avant 0006 doit être conservé (attempts = 0)
            conn.execute(text("INSERT INTO auth_tokens (user_id, purpose, token_hash, created_at, expires_at) "
                              "VALUES ('u1', 'verify_email', 'h1', '2026-01-01', '2026-01-02')"))
            m6.upgrade()
            m7.upgrade()
            # données existantes avant 0008 : une mesure, une alerte de seuil et un événement « info »
            conn.execute(text("INSERT INTO devices (id, name, key_hash, created_at) VALUES ('D1', 'S', 'h', '2026-01-01')"))
            conn.execute(text("INSERT INTO measures (device_id, recorded_at, received_at, temp) "
                              "VALUES ('D1', '2026-01-01', '2026-01-01', 25)"))
            conn.execute(text("INSERT INTO alerts (type, level, source, title, created_at) VALUES "
                              "('temp', 'warning', 'sensor', 'T', '2026-01-01'), ('sensor', 'info', 'sensor', 'R', '2026-01-02')"))
            m8.upgrade()
            m9.upgrade()
        assert conn.execute(text("SELECT country FROM users WHERE id='u1'")).scalar() is None
        rows = conn.execute(text("SELECT level, status, resolved_at, email_state FROM alerts ORDER BY id")).all()
        assert [(r[0], r[1], r[2] is not None, r[3]) for r in rows] == [("warning", "active", False, "skipped"),
                                                                        ("info", "resolved", True, "skipped")]
        assert conn.execute(text("SELECT temp, client_id FROM measures")).one() == (25, None)
        assert conn.execute(text("SELECT attempts FROM auth_tokens WHERE token_hash='h1'")).scalar() == 0
        # 0005 : le compte existant (ici administrateur) reste actif et administrateur
        assert conn.execute(text("SELECT is_active FROM users WHERE id='u1'")).scalar() in (1, True)
        # le compte existant est conservé : created_at intact, nouvelles colonnes vides,
        # et il est marqué vérifié par 0004 (il peut toujours se connecter)
        row = conn.execute(text("SELECT created_at, last_login_at, timezone, email_verified_at FROM users WHERE id='u1'")).one()
        assert str(row[0]).startswith("2026-01-01") and row[1] is None and row[2] is None and row[3] == row[0]
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), db.metadata)
        assert diff == [], diff
        assert set(inspect(conn).get_table_names()) == TABLES
        assert conn.execute(text("SELECT r.code FROM users u JOIN roles r ON r.id = u.role_id")).scalar() == "admin"
        counts = dict(conn.execute(text("SELECT r.code, COUNT(*) FROM role_permissions rp JOIN roles r "
                                        "ON r.id = rp.role_id GROUP BY r.code")).all())
        assert counts == {"admin": 11, "user": 5}
        with Operations.context(ctx):
            m9.downgrade()
            assert conn.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1   # aucune ligne supprimée
            m8.downgrade()
            assert conn.execute(text("SELECT COUNT(*) FROM measures")).scalar() == 1   # aucune ligne supprimée
            assert conn.execute(text("SELECT COUNT(*) FROM alerts")).scalar() == 2
            conn.execute(text("DELETE FROM alerts")); conn.execute(text("DELETE FROM measures"))
            conn.execute(text("DELETE FROM devices"))
            m7.downgrade()
            m6.downgrade()
            assert conn.execute(text("SELECT COUNT(*) FROM auth_tokens")).scalar() == 1   # aucune ligne supprimée
            m5.downgrade()
            m4.downgrade()
            m3.downgrade()
            m2.downgrade()
            assert conn.execute(text("SELECT role FROM users")).scalar() == "Administrateur"
            m1.downgrade()
        assert inspect(conn).get_table_names() == []
