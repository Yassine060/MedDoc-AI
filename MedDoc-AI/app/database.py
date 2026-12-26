"""Connexion SQLAlchemy : SQLite par défaut, PostgreSQL via DATABASE_URL.

init_db() crée les tables manquantes et ajoute en douceur les colonnes
terrain aux bases créées par une version précédente (pas de perte de
données, pas d'outil de migration externe à installer dans la clinique).
"""
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DATA_DIR, DATABASE_URL, UPLOAD_DIR

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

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
]


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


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
        ):
            try:
                connexion.execute(text(requete))
            except Exception:
                # Une ancienne base avec des CIN en double ne doit pas empêcher
                # le démarrage : l'unicité reste contrôlée côté API.
                pass


def init_db():
    from . import models  # noqa: F401  (enregistre les tables)

    Base.metadata.create_all(bind=engine)
    _migrer_colonnes()
