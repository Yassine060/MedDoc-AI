"""Durcissement : cabinets, audit scellé, file de tâches, PDF stockés, plein texte.

Revision ID: 0002_durcissement
Revises: 0001_initial
Create Date: 2026-12-28
"""
import hashlib
import json
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = "0002_durcissement"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

GENESE = "0" * 64


def _iso(valeur) -> str:
    if valeur is None:
        return ""
    if isinstance(valeur, str):
        return valeur
    if valeur.tzinfo is not None:
        valeur = valeur.astimezone(timezone.utc).replace(tzinfo=None)
    return valeur.isoformat(timespec="microseconds")


def _hash_entree(row, hash_precedent: str) -> str:
    charge = json.dumps(
        [
            hash_precedent, row.id, _iso(row.created_at), row.user_id, row.action,
            row.document_id, row.patient_id, row.detail, row.adresse_ip,
        ],
        ensure_ascii=False, separators=(",", ":"),
    )
    return hashlib.sha256(charge.encode("utf-8")).hexdigest()


def upgrade() -> None:
    op.create_table(
        "cabinets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nom", sa.String(length=160), nullable=False),
        sa.Column("adresse", sa.String(length=255), nullable=False),
        sa.Column("telephone", sa.String(length=40), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=True),
        sa.Column("specialite", sa.String(length=120), nullable=False),
        sa.Column("actif", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )

    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("cabinet_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("telephone", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("specialite", sa.String(length=120), nullable=True))
        batch.create_foreign_key(
            "fk_users_cabinet_id", "cabinets", ["cabinet_id"], ["id"]
        )
        batch.create_index("ix_users_cabinet_id", ["cabinet_id"])

    with op.batch_alter_table("audit_logs") as batch:
        batch.add_column(sa.Column("hash_precedent", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("hash_courant", sa.String(length=64), nullable=True))
        batch.create_index("ix_audit_logs_hash_courant", ["hash_courant"])

    op.create_table(
        "background_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=40), nullable=False),
        sa.Column("statut", sa.String(length=20), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("resultat_json", sa.Text(), nullable=True),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("cree_par", sa.Integer(), nullable=True),
        sa.Column("tentatives", sa.Integer(), nullable=False),
        sa.Column("max_tentatives", sa.Integer(), nullable=False),
        sa.Column("derniere_erreur", sa.Text(), nullable=True),
        sa.Column("planifie_at", sa.DateTime(), nullable=True),
        sa.Column("debut_at", sa.DateTime(), nullable=True),
        sa.Column("fin_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["cree_par"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_background_jobs_type", "background_jobs", ["type"])
    op.create_index("ix_background_jobs_statut", "background_jobs", ["statut"])
    op.create_index("ix_background_jobs_document_id", "background_jobs", ["document_id"])
    op.create_index("ix_background_jobs_planifie_at", "background_jobs", ["planifie_at"])

    op.create_table(
        "generated_pdfs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("fichier_stocke", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("taille_octets", sa.Integer(), nullable=False),
        sa.Column("nb_champs", sa.Integer(), nullable=False),
        sa.Column("genere_par", sa.Integer(), nullable=True),
        sa.Column("genere_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["genere_par"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_generated_pdfs_document_id", "generated_pdfs", ["document_id"])

    # Scellement de la chaîne d'audit pour les entrées existantes.
    bind = op.get_bind()
    audit = sa.Table("audit_logs", sa.MetaData(), autoload_with=bind)
    lignes = bind.execute(
        sa.select(
            audit.c.id, audit.c.created_at, audit.c.user_id, audit.c.action,
            audit.c.document_id, audit.c.patient_id, audit.c.detail,
            audit.c.adresse_ip, audit.c.hash_courant,
        ).order_by(audit.c.id.asc())
    ).all()
    precedent = GENESE
    for row in lignes:
        if row.hash_courant:
            precedent = row.hash_courant
            continue
        courant = _hash_entree(row, precedent)
        bind.execute(
            sa.text(
                "UPDATE audit_logs SET hash_precedent = :p, hash_courant = :c WHERE id = :i"
            ),
            {"p": precedent, "c": courant, "i": row.id},
        )
        precedent = courant

    # Index de recherche plein texte selon le SGBD.
    nom_dialecte = bind.dialect.name
    if nom_dialecte == "sqlite":
        bind.execute(sa.text(
            "CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5("
            "doc_id UNINDEXED, code, titre, resume, texte, patient, champs, "
            "tokenize='unicode61 remove_diacritics 2')"
        ))
    elif nom_dialecte == "postgresql":
        bind.execute(sa.text(
            "CREATE INDEX IF NOT EXISTS ix_documents_recherche_tsv ON documents USING GIN "
            "(to_tsvector('simple', translate(lower(coalesce(code::text,'') || ' ' || "
            "coalesce(titre::text,'') || ' ' || coalesce(resume::text,'') || ' ' || "
            "coalesce(texte_brut_ocr::text,'')), "
            "'àâäéèêëîïôöùûüç', 'aaaeeeeiioouuuc')))"
        ))


def downgrade() -> None:
    bind = op.get_bind()
    nom_dialecte = bind.dialect.name
    if nom_dialecte == "sqlite":
        bind.execute(sa.text("DROP TABLE IF EXISTS documents_fts"))
    elif nom_dialecte == "postgresql":
        bind.execute(sa.text("DROP INDEX IF EXISTS ix_documents_recherche_tsv"))

    op.drop_index("ix_generated_pdfs_document_id", table_name="generated_pdfs")
    op.drop_table("generated_pdfs")
    op.drop_index("ix_background_jobs_planifie_at", table_name="background_jobs")
    op.drop_index("ix_background_jobs_document_id", table_name="background_jobs")
    op.drop_index("ix_background_jobs_statut", table_name="background_jobs")
    op.drop_index("ix_background_jobs_type", table_name="background_jobs")
    op.drop_table("background_jobs")

    with op.batch_alter_table("audit_logs") as batch:
        batch.drop_index("ix_audit_logs_hash_courant")
        batch.drop_column("hash_courant")
        batch.drop_column("hash_precedent")

    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_cabinet_id")
        batch.drop_constraint("fk_users_cabinet_id", type_="foreignkey")
        batch.drop_column("specialite")
        batch.drop_column("telephone")
        batch.drop_column("cabinet_id")

    op.drop_table("cabinets")
