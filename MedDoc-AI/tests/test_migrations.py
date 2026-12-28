"""Tests Alembic : base neuve, montée depuis une base 0001 peuplée, retour arrière."""
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from app.audit import verifier_chaine_audit  # noqa: E402
from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.models import AuditLog  # noqa: E402


def _config(url: str) -> Config:
    cfg = Config()  # configuration programmatique, sans fichier alembic.ini
    cfg.set_main_option("script_location", str(RACINE / "migrations"))
    cfg.attributes["sqlalchemy_url"] = url
    return cfg


def _url(tmp_path: Path, nom: str) -> str:
    return f"sqlite:///{(tmp_path / nom).as_posix()}"


def test_upgrade_head_base_neuve(tmp_path):
    url = _url(tmp_path, "neuve.db")
    command.upgrade(_config(url), "head")
    engine = create_engine(url)
    try:
        inspecteur = inspect(engine)
        tables = set(inspecteur.get_table_names())
        assert {
            "users", "patients", "documents", "extracted_fields", "correction_logs",
            "audit_logs", "cabinets", "generated_pdfs", "background_jobs",
            "documents_fts", "alembic_version",
        } <= tables
        colonnes_users = {c["name"] for c in inspecteur.get_columns("users")}
        assert {"cabinet_id", "telephone", "specialite"} <= colonnes_users
        colonnes_audit = {c["name"] for c in inspecteur.get_columns("audit_logs")}
        assert {"hash_precedent", "hash_courant"} <= colonnes_audit
        colonnes_jobs = {c["name"] for c in inspecteur.get_columns("background_jobs")}
        assert {"type", "statut", "payload_json", "tentatives", "max_tentatives"} <= colonnes_jobs
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0002_durcissement"
    finally:
        engine.dispose()


def test_upgrade_depuis_0001_scelle_audit_existant(tmp_path):
    url = _url(tmp_path, "ancienne.db")
    cfg = _config(url)
    command.upgrade(cfg, "0001_initial")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, nom_complet, email, password_hash, role, actif, "
            "failed_login_attempts, token_version, created_at) VALUES "
            "(1, 'Dr Ancien', 'ancien@meddoc.local', 'x', 'medecin', 1, 0, 0, "
            "'2026-01-01 08:00:00.000000')"
        ))
        conn.execute(text(
            "INSERT INTO audit_logs (id, user_id, action, document_id, patient_id, detail, "
            "adresse_ip, created_at) VALUES "
            "(1, 1, 'CONNEXION', NULL, NULL, 'Connexion ancienne', '127.0.0.1', "
            "'2026-01-01 08:00:01.500000'),"
            "(2, 1, 'IMPORT', NULL, NULL, 'Import ancien', '127.0.0.1', "
            "'2026-01-01 08:00:02.000000')"
        ))
    engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        inspecteur = inspect(engine)
        tables = set(inspecteur.get_table_names())
        assert {"cabinets", "generated_pdfs", "background_jobs", "documents_fts"} <= tables
        assert "cabinet_id" in {c["name"] for c in inspecteur.get_columns("users")}
        Session = sessionmaker(bind=engine)
        with Session() as db:
            entrees = db.query(AuditLog).order_by(AuditLog.id).all()
            assert len(entrees) == 2
            assert all(e.hash_courant and e.hash_precedent for e in entrees)
            assert entrees[0].hash_precedent == "0" * 64
            assert entrees[1].hash_precedent == entrees[0].hash_courant
            resultat = verifier_chaine_audit(db)
            assert resultat["valide"] is True
            assert resultat["total"] == 2
    finally:
        engine.dispose()

    # Retour arrière complet puis remontée : la migration est réversible.
    command.downgrade(cfg, "base")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "cabinets" not in tables
        assert "users" not in tables
        assert "audit_logs" not in tables
    finally:
        engine.dispose()
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"cabinets", "background_jobs", "generated_pdfs", "documents_fts"} <= tables
    finally:
        engine.dispose()


def test_downgrade_durcissement_conserve_les_tables_initiales(tmp_path):
    url = _url(tmp_path, "partielle.db")
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0001_initial")
    engine = create_engine(url)
    try:
        inspecteur = inspect(engine)
        tables = set(inspecteur.get_table_names())
        assert "users" in tables and "audit_logs" in tables
        assert "cabinets" not in tables
        assert "background_jobs" not in tables
        assert "generated_pdfs" not in tables
        assert "documents_fts" not in tables
        colonnes_users = {c["name"] for c in inspecteur.get_columns("users")}
        assert "cabinet_id" not in colonnes_users
        colonnes_audit = {c["name"] for c in inspecteur.get_columns("audit_logs")}
        assert "hash_courant" not in colonnes_audit
    finally:
        engine.dispose()
