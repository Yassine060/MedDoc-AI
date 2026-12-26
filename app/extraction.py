"""Extraction OCR/NLP par heuristiques FR/AR.

- TXT : lecture directe.
- PDF natif : texte via pypdf.
- Image ou PDF scanné : Tesseract (fra+ara) si le binaire est présent,
  sinon dégradation propre : texte vide, champs à compléter, confiance basse.
Aucun échec d'extraction ne doit faire planter l'upload.
"""
import re
import shutil
import subprocess
from pathlib import Path

MOIS_FR = {
    "janvier": "01", "février": "02", "fevrier": "02", "mars": "03", "avril": "04",
    "mai": "05", "juin": "06", "juillet": "07", "août": "08", "aout": "08",
    "septembre": "09", "octobre": "10", "novembre": "11", "décembre": "12",
    "decembre": "12",
}

CATEGORIES = [
    ("Ordonnance", ["ordonnance", "prescription", "وصفة"]),
    ("Bilan biologique", ["bilan", "glycémie", "glycemie", "hémoglobine", "hemoglobine",
                          "laboratoire", "analyses", "تحاليل"]),
    ("Certificat médical", ["certificat", "شهادة طبية", "repos"]),
    ("Compte rendu", ["compte rendu", "cardiologie", "consultation", "تقرير"]),
    ("Imagerie", ["imagerie", "scanner", "irm", "radiographie", "échographie"]),
]

# nom_champ, libellé, motif, unité, référence min, référence max
CONSTANTES = [
    ("glycemie_jeun", "Glycémie à jeun",
     r"glyc[ée]mie(?:\s+à\s+jeun)?\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(g/l)?", "g/L", 0.70, 1.10),
    ("hemoglobine", "Hémoglobine",
     r"(?:h[ée]moglobine|\bhb\b)\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(g/dl)?", "g/dL", 13.0, 17.0),
    ("hba1c", "HbA1c", r"hba1c\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(%)?", "%", 4.0, 6.0),
    ("plaquettes", "Plaquettes",
     r"plaquettes\s*[:=]?\s*(\d+)\s*(×10| x10)?", "×10³/µL", 150.0, 400.0),
    ("potassium", "Potassium",
     r"potassium\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(mmol/l)?", "mmol/L", 3.5, 5.0),
    ("creatinine", "Créatinine",
     r"cr[ée]atinine\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(mg/l)?", "mg/L", 7.0, 13.0),
    ("tension", "Tension artérielle",
     r"(?:tension|\bta\b)\s*[:=]?\s*(\d{2,3}\s*/\s*\d{2,3})\s*(mmhg)?", "mmHg", None, None),
]


def _tesseract_text(path: Path) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        return ""
    try:
        result = subprocess.run(
            [exe, str(path), "stdout", "-l", "fra+ara"],
            capture_output=True, text=True, timeout=60,
        )
        return result.stdout or ""
    except Exception:
        return ""


def extract_text(path: Path, extension: str) -> tuple[str, str]:
    """Retourne (texte, note). Ne lève jamais d'exception."""
    extension = extension.lower()
    try:
        if extension == ".txt":
            return path.read_text(encoding="utf-8", errors="replace"), "Texte lu directement"
        if extension == ".pdf":
            try:
                from pypdf import PdfReader

                reader = PdfReader(str(path))
                text = "\n".join((page.extract_text() or "") for page in reader.pages)
                if text.strip():
                    return text, "Texte natif PDF (pypdf)"
            except Exception:
                pass
            text = _tesseract_text(path)
            if text.strip():
                return text, "OCR Tesseract fra+ara"
            return "", "PDF scanné sans texte natif : installer Tesseract pour l'OCR, champs à compléter"
        # Images
        text = _tesseract_text(path)
        if text.strip():
            return text, "OCR Tesseract fra+ara"
        return "", "OCR image indisponible (Tesseract absent) : champs à compléter manuellement"
    except Exception:
        return "", "Extraction impossible : champs à compléter manuellement"


def _detect_langue(text: str) -> str:
    arabic = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-zÀ-ÿ]", text))
    if arabic > 20 and latin > 20:
        return "FR_AR"
    if arabic > latin:
        return "AR"
    return "FR"


def _detect_categorie(text: str, filename: str) -> tuple[str, float]:
    haystack = (text + " " + filename).lower()
    for name, keywords in CATEGORIES:
        if any(k in haystack for k in keywords):
            return name, 92.0
    return "Autre", 55.0


def _detect_date(text: str) -> tuple[str, float]:
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", text)
    if m:
        return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}", 95.0
    m = re.search(r"\b(\d{1,2})\s+([A-Za-zÀ-ÿ]+)\s+(\d{4})\b", text)
    if m and m.group(2).lower() in MOIS_FR:
        return f"{int(m.group(1)):02d}/{MOIS_FR[m.group(2).lower()]}/{m.group(3)}", 90.0
    return "", 35.0


def _detect_patient(text: str) -> tuple[str, float]:
    patterns = [
        r"[Pp]atient\s*[:\-]\s*([A-ZÀ-Þ][\wÀ-ÿ' -]{2,40})",
        r"\b(?:Mme|M\.|Mr)\s+([A-ZÀ-Þ][\wÀ-ÿ' -]{2,40})",
        r"\b([A-ZÀ-Þ]{2,}(?:\s+[A-ZÀ-Þ][a-zà-ÿ]+)+)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            name = re.sub(r"\s+", " ", m.group(1)).strip(" -")
            name = re.split(r"\b(?:né|née|DOS|Prélèvement|Date)\b", name)[0].strip()
            if len(name) >= 3:
                return name.title() if name.isupper() else name, 88.0
    return "", 35.0


def _resume(text: str, categorie: str) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return f"{categorie} à vérifier : extraction vide, compléter les champs depuis l'original."
    sentences = re.split(r"(?<=[.!؟])\s+", clean)
    summary = " ".join(sentences[:2]).strip()
    return summary[:280]


def analyze(text: str, filename: str) -> dict:
    """Produit langue, catégorie, date, résumé et champs structurés."""
    langue = _detect_langue(text)
    categorie, cat_conf = _detect_categorie(text, filename)
    date_doc, date_conf = _detect_date(text)
    patient, patient_conf = _detect_patient(text)
    has_text = bool(text.strip())

    fields = [
        {
            "nom_champ": "patient", "libelle": "Patient",
            "valeur_ia": patient or "À compléter",
            "score_confiance": patient_conf if has_text else 30.0,
        },
        {
            "nom_champ": "date_document", "libelle": "Date du document",
            "valeur_ia": date_doc or "À compléter",
            "score_confiance": date_conf if has_text else 30.0,
        },
        {
            "nom_champ": "categorie", "libelle": "Catégorie",
            "valeur_ia": categorie, "score_confiance": cat_conf,
        },
    ]

    lowered = text.lower()
    for nom, libelle, pattern, unite, ref_min, ref_max in CONSTANTES:
        m = re.search(pattern, lowered)
        if m:
            raw = m.group(1).replace(" ", "")
            valeur = raw if "/" in raw else raw.replace(".", ",")
            fields.append({
                "nom_champ": nom, "libelle": libelle,
                "valeur_ia": f"{valeur} {unite}".strip(),
                "score_confiance": 86.0, "unite": unite,
                "reference_min": ref_min, "reference_max": ref_max,
            })

    resume = _resume(text, categorie)
    fields.append({
        "nom_champ": "resume", "libelle": "Résumé",
        "valeur_ia": resume, "score_confiance": 80.0 if has_text else 40.0,
    })

    confiance = round(sum(f["score_confiance"] for f in fields) / len(fields), 1) if fields else 0.0
    titre = f"{categorie}" + (f" — {patient}" if patient else "")
    return {
        "langue": langue, "categorie": categorie, "date_document": date_doc or None,
        "resume": resume, "titre": titre, "confiance_globale": confiance,
        "fields": fields,
    }
