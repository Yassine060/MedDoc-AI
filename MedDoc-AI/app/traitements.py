"""Traitements métier partagés : extraction OCR, PDF clinique, cabinet.

Utilisés à la fois par les routes synchrones (app.main) et par la file de
tâches persistante (app.tasks) pour garantir un comportement identique.
"""
import hashlib
import json
import secrets
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from . import config
from .audit import ajouter_entree, ip_depuis_requete
from .crypto import ecrire_fichier, lire_fichier
from .extraction import analyze, extract_document
from .models import Cabinet, Document, ExtractedField, GeneratedPdf, User
from .pdf_fiche import generer_pdf_fiche
from .recherche import indexer_document


# ---------------------------------------------------------------- extraction
def appliquer_analyse(
    db: Session, document: Document, extraction: dict, analysis: dict,
    categorie_forcee: str | None = None, date_document: str | None = None,
) -> None:
    """Applique le résultat d'extraction à un document et recrée ses champs."""
    document.titre = analysis["titre"]
    document.categorie = categorie_forcee or analysis["categorie"]
    document.langue = analysis["langue"]
    document.statut = "EXTRAIT_IA"
    document.texte_brut_ocr = extraction["text"]
    document.resume = analysis["resume"]
    document.date_document = (date_document or "").strip() or analysis["date_document"]
    document.confiance_globale = analysis["confiance_globale"]
    document.note_extraction = extraction["note"]
    document.type_document = document.categorie
    for ancien in list(document.fields):
        db.delete(ancien)
    db.flush()
    for index, champ in enumerate(analysis["fields"], start=1):
        db.add(ExtractedField(
            document_id=document.id, ordre=index,
            nom_champ=champ["nom_champ"], libelle=champ["libelle"],
            valeur_ia=champ["valeur_ia"], valeur_validee=champ["valeur_ia"],
            score_confiance=champ["score_confiance"],
            unite=champ.get("unite"),
            reference_min=champ.get("reference_min"),
            reference_max=champ.get("reference_max"),
            zone_json=json.dumps(champ["zone"]) if champ.get("zone") else None,
        ))
    db.flush()
    db.expire(document, ["fields"])
    indexer_document(db, document)


def extraire_et_analyser(contenu: bytes, extension: str, nom_original: str) -> tuple[dict, dict]:
    """Extrait le texte et analyse un contenu binaire déjà en mémoire.

    Le fichier stocké peut être chiffré : l'OCR/lecture travaille toujours sur
    une copie temporaire en clair, supprimée aussitôt.
    """
    with tempfile.NamedTemporaryFile(suffix=extension, delete=False) as tmp:
        tmp.write(contenu)
        tmp_path = Path(tmp.name)
    try:
        extraction = extract_document(tmp_path, extension)
    finally:
        tmp_path.unlink(missing_ok=True)
    analysis = analyze(extraction["text"], nom_original, extraction["lines"])
    return extraction, analysis


def executer_extraction(db: Session, payload: dict) -> dict:
    """Tâche de fond : (ré)extrait un document importé en différé."""
    document_id = int(payload["document_id"])
    document = db.get(Document, document_id)
    if document is None:
        raise ValueError(f"Document {document_id} introuvable pour l'extraction")
    chemin = config.UPLOAD_DIR / Path(document.fichier_stocke).name
    if not chemin.is_file():
        raise FileNotFoundError(f"Fichier original absent du stockage : {document.fichier_stocke}")
    extension = Path(document.fichier_stocke).suffix.lower() or Path(
        document.fichier_nom_original or ""
    ).suffix.lower()
    contenu = lire_fichier(chemin)  # déchiffre si nécessaire
    extraction, analysis = extraire_et_analyser(contenu, extension, document.fichier_nom_original)
    appliquer_analyse(
        db, document, extraction, analysis,
        categorie_forcee=payload.get("type_document"),
        date_document=payload.get("date_document"),
    )
    ajouter_entree(
        db, user_id=payload.get("user_id"), action="EXTRACTION_DIFFEREE",
        detail=f"{document.code} extrait par la file de tâches "
               f"({len(analysis['fields'])} champs)",
        document_id=document.id, patient_id=document.patient_id,
    )
    db.refresh(document)
    return {
        "document_id": document.id, "code": document.code, "statut": document.statut,
        "nb_champs": len(document.fields), "confiance_globale": document.confiance_globale,
    }


# ---------------------------------------------------------------- cabinet / PDF
def cabinet_out(cabinet: Cabinet | None) -> dict | None:
    if cabinet is None:
        return None
    return {
        "id": cabinet.id, "nom": cabinet.nom, "adresse": cabinet.adresse,
        "telephone": cabinet.telephone, "email": cabinet.email,
        "specialite": cabinet.specialite, "actif": bool(cabinet.actif),
    }


def infos_pdf_pour(db: Session, medecin: User | None, utilisateur: User | None = None) -> tuple[dict, dict]:
    """Coordonnées médecin + cabinet pour le PDF (base, puis variables d'env)."""
    medecin = medecin or utilisateur
    cabinet = None
    if medecin is not None and medecin.cabinet_id:
        cabinet = db.get(Cabinet, medecin.cabinet_id)
    if cabinet is None:
        cabinet = db.query(Cabinet).order_by(Cabinet.id).first()
    infos_cabinet = {
        "nom": (cabinet.nom if cabinet and cabinet.nom else "") or config.CABINET_NOM,
        "adresse": ((cabinet.adresse if cabinet and cabinet.adresse else "")
                    or config.CABINET_ADRESSE),
        "telephone": ((cabinet.telephone if cabinet and cabinet.telephone else "")
                      or config.CABINET_TELEPHONE),
        "email": cabinet.email if cabinet else None,
    }
    specialite = (
        (medecin.specialite if medecin else "")
        or (cabinet.specialite if cabinet else "")
        or "Médecin"
    )
    infos_medecin = {
        "nom": medecin.nom_complet if medecin else "Médecin validateur",
        "specialite": specialite,
        "telephone": (medecin.telephone if medecin and medecin.telephone else "")
                     or infos_cabinet["telephone"],
        "email": medecin.email if medecin else None,
    }
    return infos_medecin, infos_cabinet


def champs_valides_pdf(document: Document) -> list[ExtractedField]:
    return [
        f for f in document.fields
        if f.paraphe_at is not None and (f.valeur_validee or "").strip()
    ]


def generer_et_stocker_pdf(
    db: Session, document: Document, paraphe: list[str] | None, user: User,
    request=None, commit: bool = True,
) -> tuple[GeneratedPdf, bytes]:
    """Génère le PDF, le chiffre au repos et enregistre Generated_Pdfs + audit."""
    if document.statut != "VALIDE":
        raise ValueError("PDF disponible uniquement après la validation du document")
    champs_valides = champs_valides_pdf(document)
    if not champs_valides:
        raise ValueError("Aucun champ validé à imprimer")
    medecin = db.get(User, document.validated_by) if document.validated_by else None
    if medecin is None:
        medecin = user
    infos_medecin, infos_cabinet = infos_pdf_pour(db, medecin, user)
    contenu = generer_pdf_fiche(
        document, infos_medecin["nom"], champs_valides,
        cabinet=infos_cabinet, signature=paraphe or [], medecin=infos_medecin,
    )
    empreinte = hashlib.sha256(contenu).hexdigest()
    nom_stocke = f"{document.code}-{empreinte[:12]}-{secrets.token_hex(4)}.pdf"
    config.PDF_DIR.mkdir(parents=True, exist_ok=True)
    ecrire_fichier(config.PDF_DIR / nom_stocke, contenu)
    pdf = GeneratedPdf(
        document_id=document.id, fichier_stocke=nom_stocke, sha256=empreinte,
        taille_octets=len(contenu), nb_champs=len(champs_valides),
        genere_par=user.id if user else None,
    )
    db.add(pdf)
    db.flush()
    ajouter_entree(
        db, user_id=user.id if user else None, action="EXPORT_PDF",
        detail=f"Fiche PDF {document.code} (stockée {nom_stocke})",
        document_id=document.id, patient_id=document.patient_id,
        adresse_ip=ip_depuis_requete(request), commit=False,
    )
    if commit:
        db.commit()
        db.refresh(pdf)
    return pdf, contenu


def executer_generation_pdf(db: Session, payload: dict) -> dict:
    """Tâche de fond : génère et stocke le PDF d'une fiche validée."""
    document = db.get(Document, int(payload["document_id"]))
    if document is None:
        raise ValueError(f"Document {payload.get('document_id')} introuvable")
    user = db.get(User, int(payload["user_id"])) if payload.get("user_id") else None
    if user is None:
        user = db.get(User, document.validated_by) if document.validated_by else None
    if user is None:
        raise ValueError("Utilisateur introuvable pour la génération du PDF")
    pdf, _contenu = generer_et_stocker_pdf(
        db, document, payload.get("paraphe") or [], user, request=None, commit=True,
    )
    return {
        "pdf_id": pdf.id, "document_id": document.id, "sha256": pdf.sha256,
        "taille_octets": pdf.taille_octets, "fichier_stocke": pdf.fichier_stocke,
    }
