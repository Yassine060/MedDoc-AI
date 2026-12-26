"""Règles terrain pour une clinique au Maroc.

Ce module ne contient aucun diagnostic : les alertes signalent uniquement
une valeur extraite située hors d'une plage critique configurable, afin
qu'un professionnel la revérifie sur le document original.
"""
import re
from datetime import datetime, timezone

SERVICES = [
    "Laboratoire", "Cardiologie", "Radiologie/Imagerie", "Urgences",
    "Consultation", "Chirurgie", "Maternité", "Autre",
]
PRIORITES = ["Normale", "Urgente", "Critique"]
PRIORITE_RANG = {"Critique": 0, "Urgente": 1, "Normale": 2}
SOURCES = ["Scan", "Import fichier", "Photo mobile"]
COUVERTURES = ["CNSS", "CNOPS", "AMO", "Mutuelle privée", "Sans couverture", "Autre"]
TYPES_DOCUMENT = ["Bilan biologique", "Ordonnance", "Compte rendu", "Compte rendu opératoire", "Certificat médical", "Imagerie", "Lettre de sortie", "Fiche d'urgence", "Dossier de suivi", "Questionnaire médical", "Lettre de liaison", "Facture médicale", "Autre"]

# Seuils d'alerte de relecture (pas des seuils de diagnostic). Ils sont
# volontairement prudents et doivent être validés par la clinique utilisatrice.
PLAGES_CRITIQUES = {
    "glycemie_jeun": ("Glycémie à jeun", 0.50, 2.50, "g/L"),
    "hemoglobine": ("Hémoglobine", 7.0, 20.0, "g/dL"),
    "hba1c": ("HbA1c", None, 10.0, "%"),
    "plaquettes": ("Plaquettes", 50.0, 1000.0, "×10³/µL"),
    "potassium": ("Potassium", 2.8, 6.0, "mmol/L"),
    "creatinine": ("Créatinine", None, 30.0, "mg/L"),
}


def normaliser_cin(valeur: str | None) -> str | None:
    """Normalise une CIN marocaine sans imposer un format régional unique."""
    if valeur is None:
        return None
    cin = re.sub(r"[\s\-.]", "", str(valeur)).upper()
    if not cin:
        return None
    if not re.fullmatch(r"[A-Z]{1,3}\d{4,10}", cin):
        raise ValueError(
            "CIN invalide : format attendu du type AB123456 "
            "(lettres puis chiffres, espaces acceptés)."
        )
    return cin


def normaliser_telephone_maroc(valeur: str | None) -> str | None:
    """Normalise 06/07…, +212… ou 00212… vers +2126/+2127/+2125…"""
    if valeur is None:
        return None
    brut = re.sub(r"[\s.\-()]", "", str(valeur).strip())
    if not brut:
        return None
    if brut.startswith("00212"):
        brut = "+212" + brut[5:]
    elif brut.startswith("212") and len(brut) == 12:
        brut = "+" + brut
    elif brut.startswith("0") and len(brut) == 10:
        brut = "+212" + brut[1:]
    if not re.fullmatch(r"\+212[5-7]\d{8}", brut):
        raise ValueError(
            "Téléphone marocain invalide : utilisez par exemple "
            "06 12 34 56 78 ou +212 6 12 34 56 78."
        )
    return brut


def valider_choix(valeur: str | None, choix: list[str], libelle: str,
                  defaut: str) -> str:
    valeur = (valeur or defaut).strip()
    if valeur not in choix:
        raise ValueError(f"{libelle} invalide : choix possibles : {', '.join(choix)}.")
    return valeur


def _nombre(valeur: str) -> float | None:
    match = re.search(r"\d+(?:[.,]\d+)?", str(valeur or ""))
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", "."))
    except ValueError:
        return None


def alertes_critiques(champs) -> list[dict]:
    """Retourne les valeurs à relire en priorité, sans interprétation clinique."""
    alertes = []
    for champ in champs or []:
        nom = getattr(champ, "nom_champ", None) or champ.get("nom_champ", "")
        libelle = getattr(champ, "libelle", None) or champ.get("libelle", nom)
        valeur = (
            getattr(champ, "valeur_validee", None)
            or (champ.get("valeur_validee") if isinstance(champ, dict) else "")
            or getattr(champ, "valeur_ia", "")
            or (champ.get("valeur_ia") if isinstance(champ, dict) else "")
        )
        if nom == "tension":
            match = re.search(r"(\d{2,3})\s*/\s*(\d{2,3})", str(valeur))
            if match:
                systolique, diastolique = int(match.group(1)), int(match.group(2))
                if systolique >= 180 or diastolique >= 110 or systolique <= 80:
                    alertes.append({
                        "nom_champ": nom, "libelle": libelle, "valeur": valeur,
                        "message": "Valeur hors plage critique définie — à revérifier sur l'original",
                    })
            continue
        regle = PLAGES_CRITIQUES.get(nom)
        if not regle:
            continue
        _, minimum, maximum, _unite = regle
        nombre = _nombre(valeur)
        if nombre is None:
            continue
        if (minimum is not None and nombre <= minimum) or (
            maximum is not None and nombre >= maximum
        ):
            alertes.append({
                "nom_champ": nom, "libelle": libelle, "valeur": valeur,
                "message": "Valeur hors plage critique définie — à revérifier sur l'original",
            })
    return alertes


def age_attente(created_at, statut: str) -> dict:
    if not created_at or statut == "VALIDE":
        return {"secondes": 0, "libelle": ""}
    debut = created_at
    if debut.tzinfo is None:
        debut = debut.replace(tzinfo=timezone.utc)
    secondes = max(0, int((datetime.now(timezone.utc) - debut).total_seconds()))
    if secondes < 3600:
        minutes = max(1, secondes // 60)
        libelle = f"en attente depuis {minutes} min"
    elif secondes < 86400:
        heures = max(1, secondes // 3600)
        libelle = f"en attente depuis {heures} h"
    else:
        jours = secondes // 86400
        libelle = f"en attente depuis {jours} j"
    return {"secondes": secondes, "libelle": libelle}
