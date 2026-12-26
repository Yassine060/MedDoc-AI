"""Modèle de données : 5 tables du Livrable 2 + paraphe + audit d'accès.

Users, Patients, Documents, Extracted_Fields, Correction_Logs, Audit_Logs.
Les colonnes terrain (CIN, couverture, service, priorité…) sont ajoutées
aux bases existantes par la migration douce de app.database.init_db().
"""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from .database import Base


def _now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    nom_complet = Column(String(160), nullable=False)
    email = Column(String(200), unique=True, nullable=False, index=True)
    password_hash = Column(String(200), nullable=False)
    role = Column(String(20), nullable=False, default="secretaire")  # secretaire|medecin|admin
    actif = Column(Integer, nullable=False, default=1)
    failed_login_attempts = Column(Integer, nullable=False, default=0)
    locked_until = Column(DateTime, nullable=True)
    last_login_at = Column(DateTime, nullable=True)
    token_version = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=_now)

    documents = relationship("Document", back_populates="uploader", foreign_keys="Document.uploaded_by")


class Patient(Base):
    __tablename__ = "patients"

    id = Column(Integer, primary_key=True)
    num_dossier = Column(String(30), unique=True, nullable=False, index=True)
    nom = Column(String(120), nullable=False)
    prenom = Column(String(120), nullable=False, default="")
    date_naissance = Column(String(20), nullable=True)
    telephone = Column(String(40), nullable=True)
    cin = Column(String(30), unique=True, nullable=True, index=True)
    ville = Column(String(100), nullable=True)
    couverture = Column(String(60), nullable=True)  # CNSS|CNOPS|AMO|...
    num_affiliation = Column(String(80), nullable=True, index=True)
    created_at = Column(DateTime, default=_now)

    documents = relationship("Document", back_populates="patient")


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False, index=True)  # DOC-2048
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=True)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    fichier_nom_original = Column(String(255), nullable=False)
    fichier_stocke = Column(String(255), nullable=False)  # nom aléatoire dans data/uploads
    mime_type = Column(String(100), nullable=False, default="application/octet-stream")
    taille_octets = Column(Integer, nullable=False, default=0)
    titre = Column(String(255), nullable=False, default="")
    categorie = Column(String(80), nullable=False, default="Autre")
    langue = Column(String(10), nullable=False, default="FR")  # FR|AR|FR_AR
    statut = Column(String(20), nullable=False, default="EXTRAIT_IA")  # IMPORTE|EXTRAIT_IA|VALIDE
    texte_brut_ocr = Column(Text, nullable=False, default="")
    resume = Column(Text, nullable=False, default="")
    date_document = Column(String(20), nullable=True)
    confiance_globale = Column(Float, nullable=False, default=0.0)
    note_extraction = Column(String(255), nullable=False, default="")
    validated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    validated_at = Column(DateTime, nullable=True)
    service = Column(String(80), nullable=False, default="Autre", index=True)
    type_document = Column(String(80), nullable=False, default="Autre")
    priorite = Column(String(20), nullable=False, default="Normale", index=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    source = Column(String(40), nullable=False, default="Import fichier")
    sha256 = Column(String(64), nullable=True, index=True)
    created_at = Column(DateTime, default=_now)

    patient = relationship("Patient", back_populates="documents")
    uploader = relationship("User", back_populates="documents", foreign_keys=[uploaded_by])
    assignee = relationship("User", foreign_keys=[assigned_to])
    fields = relationship(
        "ExtractedField", back_populates="document", cascade="all, delete-orphan",
        order_by="ExtractedField.ordre",
    )
    logs = relationship(
        "CorrectionLog", back_populates="document", cascade="all, delete-orphan",
        order_by="CorrectionLog.id",
    )


class ExtractedField(Base):
    __tablename__ = "extracted_fields"

    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=False)
    nom_champ = Column(String(80), nullable=False)
    libelle = Column(String(160), nullable=False)
    valeur_ia = Column(Text, nullable=False, default="")
    valeur_validee = Column(Text, nullable=False, default="")
    score_confiance = Column(Float, nullable=False, default=0.0)
    ordre = Column(Integer, nullable=False, default=0)
    unite = Column(String(30), nullable=True)
    reference_min = Column(Float, nullable=True)
    reference_max = Column(Float, nullable=True)
    zone_json = Column(Text, nullable=True)  # zone OCR réelle {x,y,w,h} en %
    paraphe_at = Column(DateTime, nullable=True)
    paraphe_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    document = relationship("Document", back_populates="fields")


class CorrectionLog(Base):
    __tablename__ = "correction_logs"

    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=False)
    field_id = Column(Integer, ForeignKey("extracted_fields.id"), nullable=True)
    auteur_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    nom_champ = Column(String(80), nullable=False, default="")
    ancienne_valeur = Column(Text, nullable=False, default="")
    nouvelle_valeur = Column(Text, nullable=False, default="")
    action = Column(String(40), nullable=False, default="RECTIFICATION")
    created_at = Column(DateTime, default=_now)

    document = relationship("Document", back_populates="logs")
    auteur = relationship("User", foreign_keys=[auteur_id])


class AuditLog(Base):
    """Journal d'accès et d'actions sensibles (traçabilité clinique)."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    action = Column(String(60), nullable=False, index=True)
    # CONNEXION, CONNEXION_ECHEC, CONSULTATION, TELECHARGEMENT, EXPORT,
    # VALIDATION, IMPORT, ADMIN, MOT_DE_PASSE...
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=True, index=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=True, index=True)
    detail = Column(String(500), nullable=False, default="")
    adresse_ip = Column(String(80), nullable=True)
    created_at = Column(DateTime, default=_now, index=True)

    user = relationship("User", foreign_keys=[user_id])
    document = relationship("Document", foreign_keys=[document_id])
    patient = relationship("Patient", foreign_keys=[patient_id])
