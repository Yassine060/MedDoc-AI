"""Schéma initial MedDoc AI (état de la base avant durcissement).

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nom_complet", sa.String(length=160), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=False),
        sa.Column("password_hash", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("actif", sa.Integer(), nullable=False),
        sa.Column("failed_login_attempts", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(), nullable=True),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "patients",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("num_dossier", sa.String(length=30), nullable=False),
        sa.Column("nom", sa.String(length=120), nullable=False),
        sa.Column("prenom", sa.String(length=120), nullable=False),
        sa.Column("date_naissance", sa.String(length=20), nullable=True),
        sa.Column("telephone", sa.String(length=40), nullable=True),
        sa.Column("cin", sa.String(length=30), nullable=True),
        sa.Column("ville", sa.String(length=100), nullable=True),
        sa.Column("couverture", sa.String(length=60), nullable=True),
        sa.Column("num_affiliation", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_patients_num_dossier", "patients", ["num_dossier"], unique=True)
    op.create_index("ix_patients_cin", "patients", ["cin"], unique=True)
    op.create_index("ix_patients_num_affiliation", "patients", ["num_affiliation"])
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_patients_cin ON patients (cin)")

    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("patient_id", sa.Integer(), nullable=True),
        sa.Column("uploaded_by", sa.Integer(), nullable=True),
        sa.Column("fichier_nom_original", sa.String(length=255), nullable=False),
        sa.Column("fichier_stocke", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("taille_octets", sa.Integer(), nullable=False),
        sa.Column("titre", sa.String(length=255), nullable=False),
        sa.Column("categorie", sa.String(length=80), nullable=False),
        sa.Column("langue", sa.String(length=10), nullable=False),
        sa.Column("statut", sa.String(length=20), nullable=False),
        sa.Column("texte_brut_ocr", sa.Text(), nullable=False),
        sa.Column("resume", sa.Text(), nullable=False),
        sa.Column("date_document", sa.String(length=20), nullable=True),
        sa.Column("confiance_globale", sa.Float(), nullable=False),
        sa.Column("note_extraction", sa.String(length=255), nullable=False),
        sa.Column("validated_by", sa.Integer(), nullable=True),
        sa.Column("validated_at", sa.DateTime(), nullable=True),
        sa.Column("service", sa.String(length=80), nullable=False),
        sa.Column("type_document", sa.String(length=80), nullable=False),
        sa.Column("priorite", sa.String(length=20), nullable=False),
        sa.Column("assigned_to", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["validated_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["assigned_to"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_code", "documents", ["code"], unique=True)
    op.create_index("ix_documents_service", "documents", ["service"])
    op.create_index("ix_documents_priorite", "documents", ["priorite"])
    op.create_index("ix_documents_assigned_to", "documents", ["assigned_to"])
    op.create_index("ix_documents_sha256", "documents", ["sha256"])

    op.create_table(
        "extracted_fields",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("nom_champ", sa.String(length=80), nullable=False),
        sa.Column("libelle", sa.String(length=160), nullable=False),
        sa.Column("valeur_ia", sa.Text(), nullable=False),
        sa.Column("valeur_validee", sa.Text(), nullable=False),
        sa.Column("score_confiance", sa.Float(), nullable=False),
        sa.Column("ordre", sa.Integer(), nullable=False),
        sa.Column("unite", sa.String(length=30), nullable=True),
        sa.Column("reference_min", sa.Float(), nullable=True),
        sa.Column("reference_max", sa.Float(), nullable=True),
        sa.Column("zone_json", sa.Text(), nullable=True),
        sa.Column("paraphe_at", sa.DateTime(), nullable=True),
        sa.Column("paraphe_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["paraphe_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "correction_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("field_id", sa.Integer(), nullable=True),
        sa.Column("auteur_id", sa.Integer(), nullable=True),
        sa.Column("nom_champ", sa.String(length=80), nullable=False),
        sa.Column("ancienne_valeur", sa.Text(), nullable=False),
        sa.Column("nouvelle_valeur", sa.Text(), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["field_id"], ["extracted_fields.id"]),
        sa.ForeignKeyConstraint(["auteur_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=60), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("patient_id", sa.Integer(), nullable=True),
        sa.Column("detail", sa.String(length=500), nullable=False),
        sa.Column("adresse_ip", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_document_id", "audit_logs", ["document_id"])
    op.create_index("ix_audit_logs_patient_id", "audit_logs", ["patient_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("correction_logs")
    op.drop_table("extracted_fields")
    op.drop_table("documents")
    op.drop_table("patients")
    op.drop_table("users")
