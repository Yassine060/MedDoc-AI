"""Journal d'audit scellé par chaîne de hachage SHA-256.

Chaque entrée contient l'empreinte de l'entrée précédente (``hash_precedent``)
et sa propre empreinte (``hash_courant``) calculée sur ses champs + l'empreinte
précédente. Toute modification, suppression ou réordonnancement d'une entrée
casse la chaîne et est détecté par ``verifier_chaine_audit``.

Les entrées antérieures à la mise en place du scellement sont scellées une
fois par ``sceller_entrees_existantes`` (migration douce / Alembic).
"""
import hashlib
import json
import threading
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from .models import AuditLog

GENESE = "0" * 64
_LOCK = threading.RLock()


def _iso(valeur: datetime | None) -> str:
    """Sérialisation stable UTC sans fuseau (identique avant/après relecture SQL)."""
    if valeur is None:
        return ""
    if valeur.tzinfo is not None:
        valeur = valeur.astimezone(UTC).replace(tzinfo=None)
    return valeur.isoformat(timespec="microseconds")


def calculer_hash(entree: AuditLog, hash_precedent: str) -> str:
    charge = json.dumps(
        [
            hash_precedent,
            entree.id,
            _iso(entree.created_at),
            entree.user_id,
            entree.action,
            entree.document_id,
            entree.patient_id,
            entree.detail,
            entree.adresse_ip,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(charge.encode("utf-8")).hexdigest()


def ip_depuis_requete(request) -> str | None:
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip() or None
    return request.client.host if request.client else None


def ajouter_entree(
    db: Session, *, user_id: int | None, action: str, detail: str = "",
    document_id: int | None = None, patient_id: int | None = None,
    adresse_ip: str | None = None, commit: bool = True,
) -> AuditLog:
    """Ajoute une entrée d'audit scellée à la chaîne (sérialisé par verrou)."""
    with _LOCK:
        precedent = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
        hash_precedent = precedent.hash_courant if precedent and precedent.hash_courant else GENESE
        entree = AuditLog(
            user_id=user_id, action=action, detail=(detail or "")[:500],
            document_id=document_id, patient_id=patient_id, adresse_ip=adresse_ip,
            created_at=datetime.now(UTC).replace(tzinfo=None),
            hash_precedent=hash_precedent,
        )
        db.add(entree)
        db.flush()  # obtient l'id pour le calcul de l'empreinte
        entree.hash_courant = calculer_hash(entree, hash_precedent)
        if commit:
            db.commit()
        return entree


def sceller_entrees_existantes(db: Session) -> int:
    """Scelle les entrées legacy (hash NULL) sans toucher aux entrées déjà scellées."""
    with _LOCK:
        modifiees = 0
        precedent = GENESE
        entrees = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
        for entree in entrees:
            if not entree.hash_courant:
                entree.hash_precedent = precedent
                entree.hash_courant = calculer_hash(entree, precedent)
                modifiees += 1
            precedent = entree.hash_courant
        if modifiees:
            db.commit()
        return modifiees


def reseeller_chaine(db: Session) -> int:
    """Recalcule la chaîne après une modification légitime de références.

    Utilisé uniquement lors de la suppression d'un brouillon : les entrées
    d'audit qui le référençaient sont détachées (document_id = NULL) tout en
    conservant leur détail (code du document supprimé), puis la chaîne est
    recalculée pour rester vérifiable. L'entrée SUPPRESSION_BROUILLON est
    ajoutée ensuite par l'appelant.
    """
    with _LOCK:
        precedent = GENESE
        entrees = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
        for entree in entrees:
            entree.hash_precedent = precedent
            entree.hash_courant = calculer_hash(entree, precedent)
            precedent = entree.hash_courant
        db.flush()
        return len(entrees)


def verifier_chaine_audit(db: Session) -> dict:
    """Vérifie l'intégrité complète de la chaîne d'audit."""
    entrees = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
    precedent = GENESE
    for entree in entrees:
        attendu = calculer_hash(entree, precedent)
        if entree.hash_precedent != precedent or entree.hash_courant != attendu:
            return {
                "valide": False,
                "total": len(entrees),
                "premier_invalide": entree.id,
                "message": f"Chaîne d'audit rompue à l'entrée #{entree.id} : "
                           "donnée modifiée, supprimée ou insérée hors chaîne.",
                "tete": precedent,
                "verifie_le": datetime.now(UTC).isoformat(),
            }
        precedent = entree.hash_courant
    return {
        "valide": True,
        "total": len(entrees),
        "premier_invalide": None,
        "message": "Chaîne d'audit intègre (aucune altération détectée).",
        "tete": precedent,
        "verifie_le": datetime.now(UTC).isoformat(),
    }
