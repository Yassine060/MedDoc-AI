"""Extraction OCR/NLP multilingue (FR/AR/EN, ES basique).

Moteur principal : RapidOCR (ONNX), installé par pip avec le projet, donc
aucun Tesseract système à installer sous Windows. Deux passes sont fusionnées :
modèle latin/multilingue par défaut + modèle arabe PP-OCRv5 (téléchargé une
fois, environ 8 Mo, idéalement pendant la première installation).
PDF natif : texte via pypdf. PDF scanné : images embarquées OCRisées.
Aucun échec d'extraction ne doit faire planter l'upload, et aucune confiance
n'est inventée : champ non lu = confiance 0.
"""
import json
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
import unicodedata
from datetime import date
from pathlib import Path

MOIS = {
    "janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11,
    "decembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "octubre": 10, "noviembre": 11,
    "diciembre": 12,
}

# catégorie -> (motif, poids). Le titre/premières lignes pèsent double.
CATEGORIES = [
    ("Imagerie", [
        (r"\bmri\b|\birm\b|magnetic resonance", 5), (r"x-?ray|radiograph|radiolog", 5),
        (r"echocardiogram|echo\s*cardiogram|echographie|ultrasound|doppler", 5),
        (r"mammographie|radiographie|tomodensitométrie|scintigraphie", 5),
        (r"medical imaging|diagnostic imaging|imagerie|scanner|\bct scan\b", 4),
    ]),
    ("Bilan biologique", [
        (r"complete blood count|blood\s*tests?|haematology|hematology", 5),
        (r"bilan biologique|laboratoire|analyses? (?:de|du) laboratoire|تحاليل", 5),
        (r"résultats? d'analyses?|laboratory results?|lab results?", 5),
        (r"\bhgb\b|\bwbc\b|\bplt\b|hemoglobin|haemoglobin|hémoglobine", 3),
    ]),
    ("Compte rendu opératoire", [
        (r"operative report|operation notes|pre-?operative|post-?operative", 5),
        (r"compte rendu opératoire|protocole opératoire", 5),
    ]),
    ("Lettre de sortie", [
        (r"hoja de egreso|discharge summary|lettre de sortie|compte rendu d'hospitalisation", 5),
    ]),
    ("Fiche d'urgence", [
        (r"emergency (?:department|triage)|triage format|fiche d'urgence|urgences", 6),
        (r"\btriage\b|\bemergency\b", 3),
    ]),
    ("Dossier de suivi", [
        (r"maternal client record", 6), (r"prenatal care", 5),
        (r"labour care guide|labor care|active first stage|partograph|opd card", 6),
        (r"dossier de suivi|carnet de santé|fiche de suivi", 4),
    ]),
    ("Questionnaire médical", [
        (r"medical history|medication history|questionnaire|antécédents", 6),
    ]),
    ("Ordonnance", [
        (r"\bordonnance\b|prescription médicale|وصفة طبية", 5),
        (r"^\s*prescription\s*$", 3),
        (r"posologie|comprimés?|gélules?|à prendre|matin et soir", 3),
    ]),
    ("Facture médicale", [
        (r"\bfacture\b|\binvoice\b|فاتورة", 6),
        (r"total (?:ttc|à payer)|montant (?:total|à payer)|\btva\b|amount due", 4),
        (r"reçu de paiement|payment receipt|bon de commande", 4),
    ]),
    ("Lettre de liaison", [
        (r"lettre de liaison|referral letter|lettre d'adressage|demande d'avis", 6),
    ]),
    ("Certificat médical", [
        (r"certificat médical|medical certificate|شهادة طبية", 5),
        (r"arrêt de travail|aptitude|inaptitude|repos médical", 4),
    ]),
    ("Compte rendu", [
        (r"compte rendu|consultation|medical record|clinical report|تقرير طبي", 3),
    ]),
]

CONSTANTES = [
    ("glycemie_jeun", "Glycémie à jeun",
     r"(?:glyc[ée]mie(?:\s+à\s+jeun)?|glucose(?:\s+fasting)?|fasting glucose)\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(g/l|mg/dl)?", "g/L", 0.70, 1.10),
    ("hemoglobine", "Hémoglobine",
     r"(?:h[ée]moglobine|haemoglobin|hemoglobin|\bhgb\b|\bhb\b)\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(g/dl)?", "g/dL", 13.0, 17.0),
    ("hba1c", "HbA1c", r"hba1c\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(%)?", "%", 4.0, 6.0),
    ("plaquettes", "Plaquettes",
     r"(?:plaquettes|platelets|\bplt\b)\s*[:=]?\s*(\d{2,4})\s*(×10| x10)?", "×10³/µL", 150.0, 400.0),
    ("potassium", "Potassium",
     r"potassium\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(mmol/l)?", "mmol/L", 3.5, 5.0),
    ("creatinine", "Créatinine",
     r"(?:cr[ée]atinine|creatinine)\s*[:=]?\s*(\d+[.,]\d+|\d+)\s*(mg/l|mg/dl)?", "mg/L", 7.0, 13.0),
    ("tension", "Tension artérielle",
     r"(?:tension|\bta\b|blood pressure|\bbp\b)\s*[:=]?\s*(\d{2,3}\s*/\s*\d{2,3})\s*(mmhg)?", "mmHg", None, None),
]

_ENGINES = {}
_LOCK = threading.Lock()


def _sans_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", _sans_accents(s or "").lower()).strip()


def _engine(kind: str):
    with _LOCK:
        if kind not in _ENGINES:
            from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

            if kind == "arabic":
                _ENGINES[kind] = RapidOCR(params={
                    "Rec.lang_type": LangRec.ARABIC,
                    "Rec.model_type": ModelType.MOBILE,
                    "Rec.ocr_version": OCRVersion.PPOCRV5,
                })
            else:
                _ENGINES[kind] = RapidOCR()
        return _ENGINES[kind]


def _preparer_image(path: Path, frame: int = 0, rotation: int = 0) -> tuple[Path, tuple[int, int], bool]:
    """Orientation EXIF, taille OCR raisonnable, contraste/netteté doux.

    Retourne (chemin temporaire, taille, à supprimer). En cas d'échec PIL,
    on OCRise l'original tel quel.
    """
    try:
        from PIL import Image, ImageFilter, ImageOps

        with Image.open(path) as im:
            if frame:
                im.seek(frame)
            im = ImageOps.exif_transpose(im)
            if rotation:
                im = im.transpose({90: Image.ROTATE_90, 180: Image.ROTATE_180,
                                   270: Image.ROTATE_270}[rotation])
            if im.mode in ("RGBA", "LA", "P"):
                fond = Image.new("RGB", im.size, "white")
                rgba = im.convert("RGBA")
                fond.paste(rgba, mask=rgba.split()[-1])
                im = fond
            else:
                im = im.convert("RGB")
            longest = max(im.size)
            if longest > 2400:
                im.thumbnail((2400, 2400), Image.LANCZOS)
            elif longest < 1600:
                scale = 2000 / longest
                im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
            im = ImageOps.autocontrast(im, cutoff=0.5)
            im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=110, threshold=3))
            size = im.size
            tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            tmp.close()
            im.save(tmp.name)
            return Path(tmp.name), size, True
    except Exception:
        return path, (0, 0), False


def _lignes_resultat(result, size) -> list[dict]:
    lines = []
    if result is None or not getattr(result, "txts", None):
        return lines
    width, height = size
    for box, text, score in zip(result.boxes, result.txts, result.scores):
        text = re.sub(r"\s+", " ", str(text)).strip()
        if not text:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        zone = None
        if width and height:
            zone = {
                "x": round(100 * min(xs) / width, 2), "y": round(100 * min(ys) / height, 2),
                "w": round(100 * (max(xs) - min(xs)) / width, 2),
                "h": round(100 * (max(ys) - min(ys)) / height, 2),
            }
        lines.append({"text": text, "score": float(score), "zone": zone})
    return lines


def _chevauche(a: dict, b: dict) -> bool:
    za, zb = a.get("zone"), b.get("zone")
    if not za or not zb:
        return _norm(a["text"]) == _norm(b["text"])
    ax2, ay2 = za["x"] + za["w"], za["y"] + za["h"]
    bx2, by2 = zb["x"] + zb["w"], zb["y"] + zb["h"]
    ix = max(0.0, min(ax2, bx2) - max(za["x"], zb["x"]))
    iy = max(0.0, min(ay2, by2) - max(za["y"], zb["y"]))
    inter = ix * iy
    union = za["w"] * za["h"] + zb["w"] * zb["h"] - inter
    return union > 0 and inter / union > 0.35


def _fusionner(base: list[dict], arabe: list[dict]) -> list[dict]:
    merged = list(base)
    for line in arabe:
        has_arabic = bool(re.search(r"[\u0600-\u06FF]", line["text"]))
        idx = next((i for i, old in enumerate(merged) if _chevauche(old, line)), None)
        if idx is None:
            if has_arabic and line["score"] >= 0.55:
                merged.append(line)
        elif has_arabic and not re.search(r"[\u0600-\u06FF]", merged[idx]["text"]):
            merged[idx] = line
    merged.sort(key=lambda l: ((l["zone"] or {}).get("y", 0), (l["zone"] or {}).get("x", 0)))
    return merged


def _qualite_ocr(lines: list[dict]) -> float:
    score = 0.0
    for line in lines:
        texte = line["text"]
        utiles = sum(c.isalnum() for c in texte)
        score += utiles * max(line.get("score") or 0, 0.05)
    return score


def _zone_rotation_inverse(zone, rotation: int):
    if not zone or not rotation:
        return zone
    x, y, w, h = zone["x"] / 100, zone["y"] / 100, zone["w"] / 100, zone["h"] / 100
    if rotation == 90:
        x, y, w, h = 1 - (y + h), x, h, w
    elif rotation == 270:
        x, y, w, h = y, 1 - (x + w), h, w
    elif rotation == 180:
        x, y = 1 - (x + w), 1 - (y + h)
    return {"x": round(100 * x, 2), "y": round(100 * y, 2),
            "w": round(100 * w, 2), "h": round(100 * h, 2)}


def _ocr_frame(path: Path, frame: int = 0) -> tuple[list[dict], str]:
    def passe(rotation: int):
        prepared, size, cleanup = _preparer_image(path, frame, rotation)
        try:
            lines = _lignes_resultat(_engine("default")(str(prepared)), size)
            note = "OCR RapidOCR (latin/multilingue)"
            try:
                arabic = _lignes_resultat(_engine("arabic")(str(prepared)), size)
                merged = _fusionner(lines, arabic)
                if any(re.search(r"[\u0600-\u06FF]", l["text"]) for l in merged):
                    note = "OCR RapidOCR (latin/multilingue + arabe)"
                lines = merged
            except Exception:
                note += " ; modèle arabe indisponible (premier téléchargement impossible ?), relancer LANCER.bat connecté à Internet"
            for line in lines:
                line["zone"] = _zone_rotation_inverse(line.get("zone"), rotation)
            return lines, note
        finally:
            if cleanup:
                prepared.unlink(missing_ok=True)

    lines, note = passe(0)
    caracteres = sum(len(l["text"]) for l in lines)
    moyenne = (sum(l["score"] for l in lines) / len(lines)) if lines else 0
    # Photo de téléphone couchée/retournée : si la lecture droite est faible,
    # essayer les 3 autres orientations et garder la meilleure lecture réelle.
    if len(lines) < 3 or moyenne < 0.78 or (caracteres < 80 and moyenne < 0.90):
        meilleure = (_qualite_ocr(lines), lines, note)
        for rotation in (90, 180, 270):
            try:
                cand, cand_note = passe(rotation)
            except Exception:
                continue
            qualite = _qualite_ocr(cand)
            if qualite > meilleure[0] * 1.25:
                meilleure = (qualite, cand, cand_note + f" ; orientation corrigée ({rotation}°)")
        lines, note = meilleure[1], meilleure[2]
    return lines, note


def _ocr_image(path: Path) -> tuple[list[dict], str]:
    pages = 1
    try:
        from PIL import Image
        with Image.open(path) as im:
            pages = min(getattr(im, "n_frames", 1) or 1, 10)
    except Exception:
        pages = 1
    if pages <= 1:
        return _ocr_frame(path, 0)
    toutes, notes = [], []
    for frame in range(pages):
        lines, note = _ocr_frame(path, frame)
        for line in lines:
            line["zone"] = None  # aperçu = page 1, pas de zone fiable multi-pages
        toutes.extend(lines)
        notes.append(note)
    return toutes, f"OCR RapidOCR multi-pages ({pages} pages) ; " + notes[0]


def _tesseract_fallback(path: Path) -> list[dict]:
    exe = shutil.which("tesseract")
    if not exe:
        return []
    for langs in ("fra+ara+eng", "eng"):
        try:
            r = subprocess.run([exe, str(path), "stdout", "-l", langs],
                               capture_output=True, text=True, timeout=60)
            if r.stdout.strip():
                return [{"text": t.strip(), "score": 0.0, "zone": None}
                        for t in r.stdout.splitlines() if t.strip()]
        except Exception:
            continue
    return []


def extract_document(path: Path, extension: str) -> dict:
    """Retourne texte, note, lignes OCR (score + zone réelle) et statut."""
    extension = extension.lower()
    try:
        if extension == ".txt":
            brut = path.read_bytes()
            if brut.startswith((b"\xff\xfe", b"\xfe\xff")) or brut.count(b"\x00") > len(brut) // 8:
                text = brut.decode("utf-16", errors="replace")
            else:
                try:
                    text = brut.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = brut.decode("cp1252", errors="replace")
            lines = [{"text": t.strip(), "score": 1.0, "zone": None}
                     for t in text.splitlines() if t.strip()]
            return {"text": text, "note": "Texte lu directement", "lines": lines,
                    "ocr_ok": bool(text.strip())}
        if extension == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
            if len(text.strip()) >= 80:
                lines = [{"text": t.strip(), "score": 1.0, "zone": None}
                         for t in text.splitlines() if t.strip()]
                return {"text": text, "note": "Texte natif PDF (pypdf)", "lines": lines,
                        "ocr_ok": True}
            # PDF scanné : OCR des images embarquées, page par page.
            all_lines = []
            for page in reader.pages:
                for image in getattr(page, "images", []):
                    tmp = tempfile.NamedTemporaryFile(
                        suffix=Path(image.name).suffix or ".png", delete=False)
                    tmp.write(image.data)
                    tmp.close()
                    try:
                        page_lines, _ = _ocr_image(Path(tmp.name))
                        for line in page_lines:
                            line["zone"] = None  # pas de localisation fiable dans l'iframe PDF
                        all_lines.extend(page_lines)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
            if all_lines:
                prefixe = [t.strip() for t in text.splitlines() if t.strip()]
                lignes = [{"text": t, "score": 1.0, "zone": None} for t in prefixe]
                lignes.extend(all_lines)
                return {"text": "\n".join(l["text"] for l in lignes),
                        "note": "PDF scanné/mixte : OCR RapidOCR des images embarquées",
                        "lines": lignes, "ocr_ok": True}
            if text.strip():
                lines = [{"text": t.strip(), "score": 1.0, "zone": None}
                         for t in text.splitlines() if t.strip()]
                return {"text": text, "note": "Texte natif PDF court (pypdf)",
                        "lines": lines, "ocr_ok": True}
            return {"text": "", "lines": [], "ocr_ok": False,
                    "note": "PDF sans texte natif et sans image OCRisable : compléter les champs depuis l'original, ou réimporter un scan plus net."}
        # Images (jpg, jpeg, jfif, png, webp, bmp, tiff…)
        try:
            lines, note = _ocr_image(path)
        except ImportError:
            lines = _tesseract_fallback(path)
            note = ("OCR Tesseract (secours)" if lines else
                    "Moteur OCR non installé : fermez l'application, relancez LANCER.bat connecté à Internet pour terminer l'installation, puis réimportez le document.")
            return {"text": "\n".join(l["text"] for l in lines), "note": note,
                    "lines": lines, "ocr_ok": bool(lines)}
        if lines:
            return {"text": "\n".join(l["text"] for l in lines), "note": note,
                    "lines": lines, "ocr_ok": True}
        return {"text": "", "lines": [], "ocr_ok": False,
                "note": "OCR terminé sans texte lisible : image trop floue, trop sombre ou manuscrit difficile. Réimportez une photo plus nette et droite, ou complétez les champs manuellement."}
    except Exception:
        return {"text": "", "lines": [], "ocr_ok": False,
                "note": "Extraction impossible sur ce fichier : complétez les champs depuis l'original ou réimportez un scan plus net."}


def extract_text(path: Path, extension: str) -> tuple[str, str]:
    result = extract_document(path, extension)
    return result["text"], result["note"]


# ------------------------------------------------------------------ analyse
def _detect_langue(text: str) -> str:
    arabic = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-zÀ-ÿ]", text))
    if arabic > 20 and latin > 20:
        return "FR_AR"
    if arabic > latin and arabic > 10:
        return "AR"
    low = " " + _norm(text) + " "
    scores = {
        "FR": sum(low.count(w) for w in (" le ", " la ", " patient ", " date ", " ordonnance ", " glycémie ", " compte rendu ")),
        "EN": sum(low.count(w) for w in (" the ", " patient ", " report ", " diagnosis ", " hospital ", " name ", " chief ", " medications ", " operative ", " blood ", " findings ", " complete ", " count ", " collect ", " physician ", " record ", " chief complaint ", " prescription ", " tablet ", " morning ", " evening ", " laboratory ", " results ")),
        "ES": sum(low.count(w) for w in (" fecha ", " paciente ", " hospital ", " servicio ", " diagnostico ", " nombre ")),
    }
    best = max(scores, key=scores.get)
    return best if scores[best] else "FR"


def _detect_categorie(lines: list[dict], filename: str) -> tuple[str, float]:
    if not lines:
        return "Non déterminée", 0.0
    scores = {}
    seen = set()
    for idx, line in enumerate(lines):
        weight = 2.0 if idx < 8 else 1.0 if idx < 60 else 0.35
        text = _norm(line["text"])
        for name, patterns in CATEGORIES:
            for pattern, points in patterns:
                if (name, pattern) in seen:
                    continue
                if re.search(_sans_accents(pattern), text):
                    seen.add((name, pattern))
                    scores[name] = scores.get(name, 0) + points * weight * max(line["score"], 0.5)
    if not scores:
        return "Autre", 35.0
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best, score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0
    confidence = min(96.0, 62 + score * 2.2 + max(0, score - second) * 1.5)
    return best, round(confidence, 1)


_LABELS_STOP = (
    "patient name", "name of client", "card no", "age", "sex", "gender", "address",
    "date", "time", "hospital", "department", "service", "diagnosis", "medications",
    "chief complaint", "vital", "history", "allergy", "nombre", "edad", "fecha",
    "servicio", "diagnostico", "nom du patient", "date de naissance", "dob",
    "report produced by", "sample date", "report date", "hospital no", "lab ref",
    "post operative orders", "pre-operative orders", "operation notes", "result",
    "last name", "given name", "name of spouse", "name of client",
)


def _valeur_propre(value: str) -> str:
    value = re.sub(r"\s+", " ", value or "").strip(" :;|-_")
    value = re.split(r"\b(?:age|sex|gender|edad|dob|date|card no|hospital no|accession)\b",
                     value, flags=re.I)[0].strip(" :;|-_")
    return value


def _est_libelle(value: str) -> bool:
    low = _norm(value)
    return (not low or len(low) < 3 or low in _LABELS_STOP
            or any(low.startswith(s + " ") for s in _LABELS_STOP
                   if s not in ("hospital", "department", "service", "date", "name"))
            or bool(re.fullmatch(r"[\d\s/.:-]+", low)))


def _candidats_libelle(lines, labels, max_len=90, factor=0.9):
    """Valeur après l'étiquette, sur la même ligne, à droite ou juste dessous."""
    for i, line in enumerate(lines):
        text = line["text"]
        low = _norm(text)
        for label in labels:
            lab = _norm(label)
            pos = low.find(lab)
            if pos < 0:
                continue
            before = low[:pos].strip("0123456789. )(-")
            after = low[pos + len(lab):].lstrip()
            if before and not after.startswith(":"):
                continue
            rest = _valeur_propre(text[pos + len(label):].lstrip(" :;-"))
            if rest and not _est_libelle(rest) and len(rest) <= max_len:
                yield rest, line, factor
            # Formulaires : valeur à droite sur la même ligne visuelle, ou
            # juste en dessous de l'étiquette (coordonnées OCR réelles).
            zone = line.get("zone")
            if zone:
                candidats = []
                for nxt in lines:
                    z = nxt.get("zone")
                    if not z or nxt is line:
                        continue
                    cand = _valeur_propre(nxt["text"])
                    if not cand or _est_libelle(cand) or len(cand) > max_len:
                        continue
                    chevauche_y = min(zone["y"] + zone["h"], z["y"] + z["h"]) - max(zone["y"], z["y"])
                    if z["x"] >= zone["x"] + zone["w"] * 0.5 and chevauche_y > 0:
                        candidats.append((z["x"] - (zone["x"] + zone["w"]), nxt))
                    elif zone["y"] + zone["h"] - 1 <= z["y"] <= zone["y"] + zone["h"] + 9 \
                            and z["x"] < zone["x"] + zone["w"] + 20 and z["x"] + z["w"] > zone["x"] - 5:
                        candidats.append((20 + (z["y"] - zone["y"]) + abs(z["x"] - zone["x"]) / 10, nxt))
                candidats.sort(key=lambda item: item[0])
                for _, nxt in candidats[:5]:
                    yield _valeur_propre(nxt["text"]), nxt, factor * 0.92
            # Sans coordonnées (PDF texte) : lignes suivantes.
            for nxt in lines[i + 1:i + 4]:
                cand = _valeur_propre(nxt["text"])
                if cand and not _est_libelle(cand) and len(cand) <= max_len:
                    yield cand, nxt, factor * 0.92


def _chercher_libelle(lines, labels, max_len=90, factor=0.9):
    for candidat in _candidats_libelle(lines, labels, max_len, factor):
        return candidat
    return "", None, 0.0


def _nom_plausible(value: str) -> bool:
    if not value or len(value.split()) < 2 or len(value) > 60:
        return False
    if re.search(r"hospital|clinic|laboratory|department|spouse|physician|doctor|report|produced|radiograph|signature|section|review|system|history|notes|expediente|street|address|client|blood|pressure|vital|pulse|weight|height|\bis\b|\bwas\b|\bthe\b|\(|\)|\d", value, re.I):
        return False
    words = [w.strip(",") for w in value.split()]
    return all(w[:1].isupper() or w.isupper() for w in words) and sum(len(w) > 1 for w in words) >= 2


def _detect_patient(lines, text):
    for value, line, _ in _candidats_libelle(lines, [
        "nombre completo del paciente", "nombre completodel paciente", "nom complet du patient", "nom du patient",
        "patient name", "name of client", "nom et prénom", "nom et prenom",
        "bénéficiaire", "beneficiaire", "assuré", "assure", "patient", "اسم المريض", "الاسم الكامل",
    ]):
        if _nom_plausible(value):
            return value.title() if value.isupper() else value, line, 0.95
    # « NAME : XXX » seulement si la valeur ressemble à un nom (2+ mots).
    for value, line, _ in _candidats_libelle(lines, ["name"]):
        if _nom_plausible(value):
            return value.title() if value.isupper() else value, line, 0.8
    m = re.search(r"\b(?:Mme|M\.|Mr|Mrs|Ms)\s+([A-ZÀ-Þ][\wÀ-ÿ' -]{3,40})", text)
    if m:
        return _valeur_propre(m.group(1)), None, 0.7
    return "", None, 0.0


def _dates_candidates(text: str, context: str = ""):
    found = []
    us_style = bool(re.search(r"\b\d{1,2}/(1[3-9]|2\d|3[01])/\d{2,4}\b", text + " " + context))
    for m in re.finditer(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text):
        found.append((m.start(), int(m.group(3)), int(m.group(2)), int(m.group(1))))
    for m in re.finditer(r"(?<![\d.-])(\d{1,2})([/.])(\d{1,2})\2(\d{4}|\d{2})(?![\d.-])", text):
        a, b, y = int(m.group(1)), int(m.group(3)), int(m.group(4))
        if y < 100:
            y += 2000
        day, month = (b, a) if (us_style or b > 12) and a <= 12 else (a, b)
        found.append((m.start(), day, month, y))
    for m in re.finditer(r"\b(\d{1,2})\s+([A-Za-zÀ-ÿ]+)\s+(\d{4})\b", text):
        month = MOIS.get(_norm(m.group(2)))
        if month:
            found.append((m.start(), int(m.group(1)), month, int(m.group(3))))
    for m in re.finditer(r"\b([A-Za-zÀ-ÿ]+)\s+(\d{1,2}),?\s+(\d{4})\b", text):
        month = MOIS.get(_norm(m.group(1)))
        if month:
            found.append((m.start(), int(m.group(2)), month, int(m.group(3))))
    valid = []
    for pos, day, month, year in found:
        try:
            d = date(year, month, day)
        except ValueError:
            continue
        if 1900 <= year <= 2100:
            valid.append((pos, d))
    return valid


def _detect_date(lines, text):
    priority = ("date d'émission", "date de facture", "date de consultation",
                "date d'examen", "date du document", "report date", "exam date",
                "result date", "sample date", "collect date", "invoice date",
                "fecha de egreso", "fecha", "date", "تاريخ")
    for label in priority:
        for i, line in enumerate(lines):
            low = _norm(line["text"])
            if _norm(label) in low and "dob" not in low and "naissance" not in low and "birth" not in low:
                for cand in lines[i:i + 4]:
                    dates = _dates_candidates(cand["text"], text)
                    if dates:
                        return dates[0][1].strftime("%d/%m/%Y"), cand, 0.95
    dates = _dates_candidates(text)
    if dates:
        # Éviter une date de naissance isolée quand d'autres dates existent.
        return dates[0][1].strftime("%d/%m/%Y"), None, 0.75
    return "", None, 0.0


def _detect_age_sexe(lines, text):
    patterns = [
        r"(\d{1,3})\s*(?:y|years?|ans|anos|año)s?\s*(?:\d{1,2}\s*m)?\s*[/ ]\s*([mfh])\b",
        r"(\d{1,3})[- ]year[- ]old\s+(male|female|man|woman)",
        r"\b(?:age|âge|edad)\b\s*[:=]?\s*(\d{1,3})\s*(?:ans|years?|anos)?",
        r"(\d{1,3})\s*(?:ans|años|anos)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.I)
        if m:
            age = m.group(1)
            sex = ""
            if m.lastindex and m.lastindex >= 2 and m.group(2):
                raw = m.group(2).lower()
                sex = "Femme" if raw in ("f", "female", "woman") else "Homme"
            value = f"{age} ans" + (f" / {sex}" if sex else "")
            line = next((l for l in lines if age in l["text"]), None)
            return value, line, 0.9
    return "", None, 0.0


def _section(lines, labels, max_lines=4, max_len=320):
    for i, line in enumerate(lines):
        low = _norm(line["text"])
        for label in labels:
            lab = _norm(label)
            pos = low.find(lab)
            if pos >= 0 and (not low[:pos].strip("0123456789. )(-") or low[pos + len(lab):].lstrip().startswith(":") or not low[pos + len(lab):].strip()):
                rest = _valeur_propre(line["text"][low.find(_norm(label)) + len(label):])
                parts = [rest] if rest and not _est_libelle(rest) else []
                for nxt in lines[i + 1:i + 1 + max_lines]:
                    cand = nxt["text"].strip()
                    if _est_libelle(cand) and len(cand) < 35:
                        break
                    parts.append(cand)
                    if sum(len(p) for p in parts) > max_len:
                        break
                value = re.sub(r"\s+", " ", " ".join(parts)).strip()[:max_len]
                if len(value) >= 4:
                    value_line = line if rest else (lines[i + 1] if i + 1 < len(lines) else line)
                    return value, value_line, 0.88
    return "", None, 0.0


def _confiance(line, factor: float) -> float:
    if not line:
        return round(70 * factor, 1) if factor else 0.0
    score = line.get("score") or 0
    if score <= 0:
        return round(55 * factor, 1)
    return round(min(98.0, score * 100 * factor), 1)


def _champ(nom, libelle, valeur, line, factor, **extra):
    champ = {
        "nom_champ": nom, "libelle": libelle,
        "valeur_ia": valeur or "À compléter",
        "score_confiance": _confiance(line, factor) if valeur else 0.0,
        "zone": (line or {}).get("zone") if valeur else None,
    }
    champ.update(extra)
    return champ


def analyze(text: str, filename: str, ocr_lines: list[dict] | None = None) -> dict:
    lines = ocr_lines or [{"text": t.strip(), "score": 1.0, "zone": None}
                          for t in text.splitlines() if t.strip()]
    if filename.lower().endswith(".pdf"):
        lines = [dict(line, zone=None) for line in lines]
    has_text = bool(text.strip()) and bool(lines)
    langue = _detect_langue(text) if has_text else "FR"
    categorie, cat_conf = _detect_categorie(lines, filename) if has_text else ("Non déterminée", 0.0)
    patient, patient_line, patient_factor = _detect_patient(lines, text) if has_text else ("", None, 0)
    date_doc, date_line, date_factor = _detect_date(lines, text) if has_text else ("", None, 0)

    fields = [
        _champ("patient", "Patient", patient, patient_line, patient_factor),
        _champ("date_document", "Date du document", date_doc, date_line, date_factor),
        {"nom_champ": "categorie", "libelle": "Catégorie",
         "valeur_ia": categorie, "score_confiance": cat_conf, "zone": None},
    ]

    if has_text:
        age, age_line, age_factor = _detect_age_sexe(lines, text)
        if age:
            fields.append(_champ("age_sexe", "Âge / sexe", age, age_line, age_factor))

        etab, etab_line, etab_factor = _chercher_libelle(lines, [
            "hospital name", "unidad medica", "établissement", "etablissement"])
        if not etab:
            for line in lines[:6]:
                if re.search(r"hospital|clinic|centre|center|laboratory|laboratoire|clinique",
                             line["text"], re.I) and len(line["text"]) > 8 \
                        and not re.search(r"report|record|format|department|clinical:|pre-hospital|origin of|results?|bilan|facture|ordonnance|certificat", line["text"], re.I):
                    etab, etab_line, etab_factor = line["text"], line, 0.75
                    break
        if etab:
            fields.append(_champ("etablissement", "Établissement", etab, etab_line, etab_factor))

        service, service_line, service_factor = _chercher_libelle(lines, [
            "department", "servicio", "service", "département"])
        if service and not _est_libelle(service) and _norm(service) not in ("record", "of health", "tipo de ingreso"):
            fields.append(_champ("service_doc", "Service", re.sub(r"^OF\s+", "", service, flags=re.I), service_line, service_factor))

        medecin, med_line, med_factor = _chercher_libelle(lines, [
            "requesting physician", "er physician", "consultant", "surgeon",
            "interpreted by", "physician", "médecin", "medecin", "docteur", "الطبيب"])
        if medecin and (_nom_plausible(medecin) or re.match(r"(?:dr\.?|docteur)\s+[A-ZÀ-Þ]", medecin)):
            fields.append(_champ("medecin", "Médecin", medecin, med_line, med_factor))

        diagnostic, diag_line, diag_factor = _section(lines, [
            "postoperative diagnoses", "postoperative diagnosis", "diagnósticos",
            "diagnosticos", "diagnosis", "diagnostic", "diagnostic principal",
            "chief complaint", "clinical indication", "impression", "conclusion",
            "echo findings", "findings", "التشخيص"])
        if diagnostic and re.search(r"^(?:/|and\b|.*\b(?:section|report|transfer to|within the last|medication/treatment|non trauma|living children|abortions)\b)", diagnostic, re.I):
            diagnostic, diag_line, diag_factor = _section(lines, [
                "clinical indication", "impression", "conclusion", "findings", "echo findings"])
        if diagnostic and not re.search(r"^(?:/|and\b|.*\b(?:section|transfer to|within the last|medication/treatment|non trauma|living children|abortions)\b)", diagnostic, re.I):
            fields.append(_champ("diagnostic", "Diagnostic / motif", diagnostic, diag_line, diag_factor))

        procedure, proc_line, proc_factor = _section(lines, [
            "procedure performed", "operative procedure", "procedure", "technique",
            "examen réalisé", "acte réalisé"], max_lines=3)
        if procedure and _norm(procedure) != _norm(diagnostic):
            fields.append(_champ("acte_examen", "Acte / examen", procedure, proc_line, proc_factor))

        medicaments, meds_line, meds_factor = _section(lines, [
            "medications", "medication/treatment", "traitement prescrit",
            "médicaments", "medicaments", "الأدوية"], max_lines=6)
        if medicaments and categorie in ("Ordonnance", "Autre", "Compte rendu"):
            fields.append(_champ("medicaments", "Médicaments", medicaments, meds_line, meds_factor))

        if categorie == "Facture médicale":
            m = re.search(r"(?:total\s*(?:ttc|à payer)?|montant\s*(?:total|à payer)?|amount due|net à payer)\s*[:=]?\s*([\d\s]+[.,]\d{2}|\d+)\s*(dh|mad|dirhams?|€|eur)?",
                          "\n".join(l["text"] for l in lines), re.I)
            if m:
                line = next((l for l in lines if m.group(1).strip() in l["text"]), None)
                fields.append(_champ("montant_total", "Montant total",
                                     (m.group(1).strip() + " " + (m.group(2) or "")).strip(),
                                     line, 0.9))
        lowered = _sans_accents("\n".join(l["text"] for l in lines).lower())
        for nom, libelle, pattern, unite, ref_min, ref_max in CONSTANTES:
            # Tableau de bilan : étiquette seule (HGB, PLT…), valeur dans
            # une cellule voisine, parfois avant l'étiquette dans l'ordre OCR.
            etiquettes = {"hemoglobine": ("hgb", "hb", "hemoglobin", "haemoglobin"),
                          "plaquettes": ("plt", "platelets", "plaquettes")}
            if nom in etiquettes:
                trouve = None
                for line in lines:
                    if _norm(line["text"]) not in etiquettes[nom] or not line.get("zone"):
                        continue
                    z = line["zone"]
                    for cand in lines:
                        cz = cand.get("zone")
                        if not cz or cand is line:
                            continue
                        if not re.fullmatch(r"\d+[.,]\d+|\d+", cand["text"].strip()):
                            continue
                        nombre = float(cand["text"].replace(",", "."))
                        bornes = (5, 22) if nom == "hemoglobine" else (5, 1500)
                        if not (bornes[0] <= nombre <= bornes[1]):
                            continue
                        dy = abs((cz["y"] + cz["h"] / 2) - (z["y"] + z["h"] / 2))
                        dx = abs(cz["x"] - z["x"])
                        if dy <= 6 and dx <= 70:
                            score = dy * 3 + dx / 10
                            if trouve is None or score < trouve[0]:
                                trouve = (score, cand)
                if trouve:
                    cand = trouve[1]
                    fields.append(_champ(nom, libelle, cand["text"].replace(".", ","),
                                         cand, 0.92))
                    continue
            m = None
            for cand in re.finditer(_sans_accents(pattern), lowered):
                try:
                    nombre = float(cand.group(1).replace(",", ".").split("/")[0])
                except ValueError:
                    continue
                bornes = {"glycemie_jeun": (0.2, 6), "hemoglobine": (5, 22),
                          "hba1c": (3, 20), "plaquettes": (5, 1500),
                          "potassium": (1.5, 9), "creatinine": (2, 200),
                          "tension": (50, 300)}
                lo, hi = bornes.get(nom, (0, 1e9))
                if lo <= nombre <= hi:
                    m = cand
                    break
            if m:
                raw = m.group(1).replace(" ", "")
                valeur = raw if "/" in raw else raw.replace(".", ",")
                line = next((l for l in lines if m.group(1).split("/")[0] in l["text"]), None)
                unite_lue = (m.group(2) or "").strip() if m.lastindex and m.lastindex >= 2 else ""
                fields.append(_champ(
                    nom, libelle, f"{valeur} {unite_lue}".strip(), line, 0.92,
                    unite=unite_lue or None,
                    reference_min=ref_min if unite_lue.lower() == unite.lower() else None,
                    reference_max=ref_max if unite_lue.lower() == unite.lower() else None))

    # Résumé utile tiré des champs réels, jamais un message d'erreur déguisé.
    if not has_text:
        resume = "Extraction OCR impossible ou vide : compléter les champs depuis l'original."
        resume_conf = 0.0
    else:
        morceaux = [categorie]
        for nom in ("diagnostic", "acte_examen", "medicaments", "service_doc"):
            champ = next((f for f in fields if f["nom_champ"] == nom), None)
            if champ and champ["valeur_ia"] != "À compléter":
                morceaux.append(champ["valeur_ia"])
        if len(morceaux) == 1:
            propres = [l["text"] for l in lines if len(l["text"]) > 25 and not re.fullmatch(r"[-_=\s]+", l["text"]) and not re.search(r"\b(?:date|name|nombre|fecha|republic|department of health)\b", l["text"], re.I)][:2]
            morceaux.extend(propres)
        resume = " — ".join(morceaux)[:340]
        scores = [l["score"] for l in lines if l.get("score")]
        resume_conf = round(min(92.0, (statistics.mean(scores) * 100 if scores else 60) * 0.92), 1)
        if categorie == "Autre":
            resume_conf = min(resume_conf, 55.0)
    fields.append({"nom_champ": "resume", "libelle": "Résumé", "valeur_ia": resume,
                   "score_confiance": resume_conf, "zone": None})

    confiance = round(sum(f["score_confiance"] for f in fields) / len(fields), 1) if fields else 0.0
    titre = categorie + (f" — {patient}" if patient else "")
    return {
        "langue": langue, "categorie": categorie, "date_document": date_doc or None,
        "resume": resume, "titre": titre, "confiance_globale": confiance,
        "fields": fields,
    }
