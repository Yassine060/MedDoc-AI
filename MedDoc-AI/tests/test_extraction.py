"""Régressions extraction issues des tests réels du 26/12/2026.

Données 100 % fictives. Ces tests ne demandent pas le moteur OCR : ils
vérifient l'analyse des lignes OCR et l'honnêteté des confiances.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.extraction import analyze  # noqa: E402
from app.main import ALLOWED  # noqa: E402


def lignes(*textes, score=0.97):
    return [{"text": t, "score": score,
             "zone": {"x": 5, "y": 5 + i * 5, "w": 40, "h": 3}}
            for i, t in enumerate(textes)]


def champs(analysis):
    return {f["nom_champ"]: f for f in analysis["fields"]}


def test_jfif_accepte_comme_jpeg():
    assert ALLOWED[".jfif"][0] == "image/jpeg"


def test_ocr_vide_confiance_zero_pas_de_faux_pourcentages():
    a = analyze("", "scan.jfif", [])
    c = champs(a)
    assert a["categorie"] == "Non déterminée"
    assert a["confiance_globale"] == 0
    assert all(f["score_confiance"] == 0 for f in a["fields"])
    assert c["patient"]["valeur_ia"] == "À compléter"
    assert c["patient"]["zone"] is None


def test_document_anglais_imagerie():
    ls = lignes(
        "Example University Hospital",
        "MEDICAL IMAGING REPORT",
        "NAME", "DOE, JANE A",
        "AGE/SEX", "70Y 6M/F",
        "EXAM DATE", "3/28/2026",
        "PROCEDURE: BRAIN WITH CONTRAST",
        "CLINICAL INDICATION: follow-up",
    )
    a = analyze("\n".join(l["text"] for l in ls), "irm.jfif", ls)
    c = champs(a)
    assert a["langue"] == "EN"
    assert a["categorie"] == "Imagerie"
    assert c["patient"]["valeur_ia"] == "Doe, Jane A"
    assert c["date_document"]["valeur_ia"] == "28/03/2026"
    assert c["age_sexe"]["valeur_ia"] == "70 ans / Femme"
    assert c["patient"]["zone"] is not None


def test_document_espagnol_sortie():
    ls = lignes(
        "Hoja de Egreso", "FECHA:", "13/09/26",
        "NOMBRE COMPLETO DEL PACIENTE:", "EJEMPLO PRUEBA MARIA",
        "EDAD:", "26 AÑOS", "DIAGNÓSTICOS", "Control programado",
    )
    a = analyze("\n".join(l["text"] for l in ls), "sortie.jfif", ls)
    c = champs(a)
    assert a["langue"] == "ES"
    assert a["categorie"] == "Lettre de sortie"
    assert c["date_document"]["valeur_ia"] == "13/09/2026"
    assert c["age_sexe"]["valeur_ia"] == "26 ans"


def test_plages_de_valeurs_ne_sont_pas_des_dates():
    ls = lignes("Emergency Triage Format", "Temp 35.1-37", "Pain 1-3/10")
    a = analyze("\n".join(l["text"] for l in ls), "triage.jfif", ls)
    assert champs(a)["date_document"]["valeur_ia"] == "À compléter"
    assert champs(a)["date_document"]["score_confiance"] == 0


def test_patient_dans_une_phrase_rejete():
    ls = lignes("OPERATIVE REPORT",
                "The patient is a 61-year-old male with nausea.")
    a = analyze("\n".join(l["text"] for l in ls), "op.jfif", ls)
    assert champs(a)["patient"]["valeur_ia"] == "À compléter"
    assert champs(a)["age_sexe"]["valeur_ia"] == "61 ans / Homme"


def test_questionnaire_pas_imagerie():
    ls = lignes("MEDICATIONS", "Medication History",
                "MEDICAL HISTORY", "Have you ever had an X-Ray?")
    a = analyze("\n".join(l["text"] for l in ls), "quest.jfif", ls)
    assert a["categorie"] == "Questionnaire médical"


def test_resume_tire_du_contenu_reel():
    ls = lignes("OPERATIVE REPORT", "POSTOPERATIVE DIAGNOSIS: Example hernia.",
                "PROCEDURE PERFORMED: Example repair.")
    a = analyze("\n".join(l["text"] for l in ls), "op.jfif", ls)
    assert "Example hernia" in a["resume"]
    assert "extraction vide" not in a["resume"]


def test_formats_image_generalises():
    from app.main import _signature_valide
    assert ALLOWED[".webp"][0] == "image/webp"
    assert ALLOWED[".bmp"][0] == "image/bmp"
    assert ALLOWED[".tiff"][0] == "image/tiff"
    assert _signature_valide(".webp", b"RIFF\x00\x00\x00\x00WEBP")
    assert not _signature_valide(".webp", b"RIFF\x00\x00\x00\x00WAVE")
    assert _signature_valide(".tif", b"II*\x00")
    assert _signature_valide(".tiff", b"MM\x00*")
    assert not _signature_valide(".tiff", b"%PDF")


def test_facture_medicale_hors_echantillon():
    ls = lignes("Clinique Exemple", "FACTURE", "Bénéficiaire : Exemple Test",
                "Date d'émission : 04/02/2026", "Total TTC : 450,00 DH")
    a = analyze("\n".join(l["text"] for l in ls), "facture.png", ls)
    c = champs(a)
    assert a["categorie"] == "Facture médicale"
    assert c["patient"]["valeur_ia"] == "Exemple Test"
    assert c["date_document"]["valeur_ia"] == "04/02/2026"
    assert "450,00" in c["montant_total"]["valeur_ia"]


def test_ordonnance_francaise_hors_echantillon():
    ls = lignes("ORDONNANCE", "Nom du patient : Exemple Test",
                "Date : 05/02/2026", "Médicaments : Paracétamol 500 mg",
                "Posologie : 1 comprimé matin et soir")
    a = analyze("\n".join(l["text"] for l in ls), "ordo.webp", ls)
    c = champs(a)
    assert a["categorie"] == "Ordonnance"
    assert c["patient"]["valeur_ia"] == "Exemple Test"
    assert "Paracétamol" in c["medicaments"]["valeur_ia"]


def test_certificat_et_document_inconnu_honnete():
    ls = lignes("CERTIFICAT MÉDICAL", "Nom du patient : Exemple Test",
                "Date : 06/02/2026", "Arrêt de travail : 3 jours")
    a = analyze("\n".join(l["text"] for l in ls), "cert.tiff", ls)
    assert a["categorie"] == "Certificat médical"
    ls = lignes("Note libre sans type identifiable", "Quelques mots seulement")
    a = analyze("\n".join(l["text"] for l in ls), "inconnu.bmp", ls)
    assert a["categorie"] == "Autre"
    assert champs(a)["patient"]["score_confiance"] == 0
