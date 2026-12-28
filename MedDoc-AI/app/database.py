"""Connexion SQLAlchemy : SQLite par défaut, PostgreSQL via DATABASE_URL.

Migrations : Alembic (``alembic upgrade head``). Au démarrage, ``init_db()``
- si la base est gérée par Alembic (table ``alembic_version``) : applique
  ``upgrade head`` ;
- sinon (base neuve ou créée par une ancienne version sans Alembic) : crée
  les tables manquantes, applique la migration douce des colonnes terrain,
  scelle la chaîne d'audit, crée l'index de recherche puis estampille la
  révision Alembic de tête.
"""
import logging
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import BASE_DIR, DATA_DIR, DATABASE_URL, PDF_DIR, UPLOAD_DIR

logger = logging.getLogger("meddoc")

for _dossier in (DATA_DIR, UPLOAD_DIR, PDF_DIR):
    _dossier.mkdir(parents=True, exist_ok=True)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

# Colonnes ajoutées après la première version : (table, colonne, définition SQL)
_COLONNES_AJOUTEES = [
    ("users", "failed_login_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "locked_until", "TIMESTAMP"),
    ("users", "last_login_at", "TIMESTAMP"),
    ("users", "token_version", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "cabinet_id", "INTEGER"),
    ("users", "telephone", "VARCHAR(40)"),
    ("users", "specialite", "VARCHAR(120)"),
    ("patients", "cin", "VARCHAR(30)"),
    ("patients", "ville", "VARCHAR(100)"),
    ("patients", "couverture", "VARCHAR(60)"),
    ("patients", "num_affiliation", "VARCHAR(80)"),
    ("documents", "service", "VARCHAR(80) NOT NULL DEFAULT 'Autre'"),
    ("documents", "type_document", "VARCHAR(80) NOT NULL DEFAULT 'Autre'"),
    ("documents", "priorite", "VARCHAR(20) NOT NULL DEFAULT 'Normale'"),
    ("documents", "assigned_to", "INTEGER"),
    ("documents", "source", "VARCHAR(40) NOT NULL DEFAULT 'Import fichier'"),
    ("documents", "sha256", "VARCHAR(64)"),
    ("extracted_fields", "zone_json", "TEXT"),
    ("audit_logs", "hash_precedent", "VARCHAR(64)"),
    ("audit_logs", "hash_courant", "VARCHAR(64)"),
]


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def config_alembic():
    from alembic.config import Config

    cfg = Config(str(Path(BASE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(BASE_DIR) / "migrations"))
    cfg.attributes["sqlalchemy_url"] = DATABASE_URL
    return cfg


def _migrer_colonnes():
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as connexion:
        for table, colonne, definition in _COLONNES_AJOUTEES:
            if table not in tables:
                continue
            existantes = {c["name"] for c in inspector.get_columns(table)}
            if colonne not in existantes:
                connexion.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN {colonne} {definition}")
                )
        # Unicité CIN et index de recherche, compatibles SQLite/PostgreSQL.
        for requete in (
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_patients_cin ON patients (cin)",
            "CREATE INDEX IF NOT EXISTS ix_documents_sha256 ON documents (sha256)",
            "CREATE INDEX IF NOT EXISTS ix_documents_priorite ON documents (priorite)",
            "CREATE INDEX IF NOT EXISTS ix_documents_service ON documents (service)",
            "CREATE INDEX IF NOT EXISTS ix_audit_logs_hash_courant ON audit_logs (hash_courant)",
        ):
            try:
                connexion.execute(text(requete))
            except Exception:
                # Une ancienne base avec des CIN en double ne doit pas empêcher
                # le démarrage : l'unicité reste contrôlée côté API.
                pass


def _creer_index_recherche():
    from .recherche import creer_index_recherche

    db = SessionLocal()
    try:
        creer_index_recherche(db)
    finally:
        db.close()


def _synchroniser_recherche():
    from .recherche import reconstruire_index

    db = SessionLocal()
    try:
        reconstruire_index(db)
    except Exception as exc:  # pragma: no cover
        logger.warning("Synchronisation de l'index de recherche impossible : %s", exc)
    finally:
        db.close()


def _sceller_audit():
    from .audit import sceller_entrees_existantes

    db = SessionLocal()
    try:
        sceller_entrees_existantes(db)
    except Exception as exc:  # pragma: no cover
        logger.warning("Scellement de l'audit existant impossible : %s", exc)
    finally:
        db.close()


def init_db():
    from . import models  # noqa: F401  (enregistre les tables)

    tables = set(inspect(engine).get_table_names())
    if "alembic_version" in tables:
        try:
            from alembic import command

            command.upgrade(config_alembic(), "head")
            _creer_index_recherche()
        except Exception as exc:
            logger.error("Migration Alembic impossible (%s) : migration douce de secours", exc)
            Base.metadata.create_all(bind=engine)
            _migrer_colonnes()
            _creer_index_recherche()
            _sceller_audit()
    else:
        # Base neuve ou antérieure à Alembic : schéma complet + migration douce,
        # puis estampillage de la révision de tête.
        Base.metadata.create_all(bind=engine)
        _migrer_colonnes()
        _creer_index_recherche()
        _sceller_audit()
        try:
            from alembic import command

            command.stamp(config_alembic(), "head")
        except Exception as exc:
            logger.warning("Estampillage Alembic impossible : %s", exc)
    _synchroniser_recherche()
