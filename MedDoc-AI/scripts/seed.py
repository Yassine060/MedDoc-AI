"""Données de démonstration MedDoc AI (idempotent).

Crée les 3 comptes démo, les patients et documents des maquettes Figma
(DOC-2048 bilan Amine Bennani, DOC-2047 compte rendu arabe, DOC-2046
ordonnance), avec champs, confiances, journal et scans SVG générés dans
data/uploads. Relancer le script ne duplique rien.

Lancement : python -m scripts.seed
"""
import hashlib
import html
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.audit import ajouter_entree  # noqa: E402
from app.crypto import ecrire_fichier, lire_fichier  # noqa: E402
from app.recherche import reconstruire_index  # noqa: E402

from app.config import (  # noqa: E402
    CABINET_ADRESSE,
    CABINET_NOM,
    CABINET_TELEPHONE,
    UPLOAD_DIR,
)
from app.database import SessionLocal, init_db  # noqa: E402
from app.models import (  # noqa: E402
    AuditLog,
    Cabinet,
    CorrectionLog,
    Document,
    ExtractedField,
    Patient,
    User,
)
from app.security import hash_password  # noqa: E402

DEMO_PASSWORD = os.environ.get("MEDDOC_DEMO_PASSWORD", "MedDoc2026!")

USERS = [
    ("Dr Yassine Rtaili", "medecin@meddoc.local", "medecin"),
    ("Secrétariat Médical", "secretaire@meddoc.local", "secretaire"),
    ("Admin SIH", "admin@meddoc.local", "admin"),
]

# Données 100 % fictives de démonstration (CIN et téléphones inventés).
PATIENTS = [
    ("DOS-8821", "Bennani", "Amine", "14/05/1982", "BK482913", "+212612345678",
     "Casablanca", "CNSS", "CNSS-8841207"),
    ("DOS-8819", "Idrissi", "Fatima Zahra", "02/09/1975", "A739201", "+212661234567",
     "Rabat", "CNOPS", "CNOPS-552901"),
    ("DOS-8804", "Tazi", "Karim", "21/01/1968", "BE918273", "+212673456789",
     "Marrakech", "AMO", "AMO-77120934"),
    ("DOS-8830", "El Amrani", "Salma", "30/06/1991", "CD615284", "+212690112233",
     "Agadir", "Mutuelle privée", "MUT-2026-418"),
]


def scan_svg(title: str, subtitle: str, lines: list[str], rtl_lines: list[str] | None = None) -> str:
    y = 210
    body = []
    for line in lines:
        body.append(
            f'<text x="70" y="{y}" font-family="Inter, Arial" font-size="25" fill="#1E293B">'
            f"{html.escape(line)}</text>"
        )
        y += 46
    for line in rtl_lines or []:
        body.append(
            f'<text x="930" y="{y}" text-anchor="end" direction="rtl" '
            f'font-family="Inter, Arial" font-size="27" fill="#1E293B">{html.escape(line)}</text>'
        )
        y += 52
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1300" viewBox="0 0 1000 1300">
<rect width="1000" height="1300" fill="#FFFDF9"/>
<rect x="0" y="0" width="1000" height="14" fill="#0F6C4C"/>
<text x="500" y="90" text-anchor="middle" font-family="Montserrat, Arial" font-size="30" font-weight="800" fill="#0F2D4A">{html.escape(title)}</text>
<text x="500" y="138" text-anchor="middle" font-family="Inter, Arial" font-size="24" fill="#64748B">{html.escape(subtitle)}</text>
<line x1="70" y1="168" x2="930" y2="168" stroke="#0F2D4A" stroke-width="3"/>
{''.join(body)}
<rect x="620" y="1140" width="310" height="92" rx="12" fill="none" stroke="#0F6C4C" stroke-width="2"/>
<text x="775" y="1180" text-anchor="middle" font-family="Montserrat, Arial" font-size="21" font-weight="700" fill="#0F6C4C">VALIDATION HUMAINE</text>
<text x="775" y="1212" text-anchor="middle" font-family="Inter, Arial" font-size="19" fill="#64748B">MedDoc AI • Human-in-the-Loop</text>
</svg>"""


DOCUMENTS = [
    {
        "code": "DOC-2048", "patient": "DOS-8821", "statut": "EXTRAIT_IA",
        "titre": "Bilan Hématologique & Glycémie", "categorie": "Bilan biologique",
        "langue": "FR_AR", "date_document": "05/11/2026", "confiance": 94.0,
        "fichier": "scan_bilan_2048.svg", "service": "Laboratoire",
        "priorite": "Urgente", "source": "Scan", "assigne": "medecin",
        "resume": "Légère hyperglycémie à jeun nécessitant un suivi médical.",
        "texte": "Laboratoire d'Analyses Médicales Casablanca. Patient BENNANI Amine DOS-8821 "
                 "né le 14/05/1982. Prélèvement 05/11/2026. Glycémie à jeun 1,26 g/L. "
                 "Hémoglobine 14,2 g/dL. HbA1c 6,4 %. Plaquettes 245. "
                 "Observation arabe : ارتفاع طفيف في نسبة السكر في الدم يستوجب المراقبة الطبية",
        "scan": ("LABORATOIRE D'ANALYSES MÉDICALES CASABLANCA", "مختبر التحاليل الطبية",
                 ["BENNANI Amine — DOS-8821 — Né le 14/05/1982",
                  "Prélèvement : 05/11/2026 — Prescripteur : Dr Y. Rtaili",
                  "Glycémie à jeun : 1,26 g/L   (référence 0,70 – 1,10)",
                  "Hémoglobine : 14,2 g/dL   (référence 13,0 – 17,0)",
                  "HbA1c : 6,4 %   (référence 4,0 – 6,0)",
                  "Plaquettes : 245 ×10³/µL   (référence 150 – 400)"],
                 ["خلاصة التحليل الطبي",
                  "ارتفاع طفيف في نسبة السكر في الدم يستوجب المراقبة الطبية"]),
        "fields": [
            ("patient", "Identité patient", "Amine Bennani • DOS-8821", "Amine Bennani • DOS-8821", 99, None, None, None),
            ("glycemie_jeun", "Glycémie à jeun", "1,86 g/L", "1,26 g/L", 78, "g/L", 0.70, 1.10),
            ("hemoglobine", "Hémoglobine", "14,2 g/dL", "14,2 g/dL", 98, "g/dL", 13.0, 17.0),
            ("hba1c", "HbA1c", "6,4 %", "6,4 %", 97, "%", 4.0, 6.0),
            ("plaquettes", "Plaquettes", "245 ×10³/µL", "245 ×10³/µL", 98, "×10³/µL", 150.0, 400.0),
            ("observation_ar", "Observation arabe RTL",
             "ارتفاع طفيف في نسبة السكر في الدم يستوجب المراقبة الطبية",
             "ارتفاع طفيف في نسبة السكر في الدم يستوجب المراقبة الطبية", 96, None, None, None),
        ],
        "logs": [("glycemie_jeun", "1,86 g/L", "1,26 g/L", "RECTIFICATION")],
    },
    {
        "code": "DOC-2047", "patient": "DOS-8819", "statut": "VALIDE",
        "titre": "Compte Rendu Cardiologie • تقرير الفحص القلبي", "categorie": "Compte rendu",
        "langue": "AR", "date_document": "04/11/2026", "confiance": 96.0,
        "fichier": "scan_cardio_2047.svg", "service": "Cardiologie",
        "priorite": "Normale", "source": "Import fichier", "assigne": "medecin",
        "resume": "Tension artérielle 120/80 mmHg, état normal, contrôle dans 6 mois.",
        "texte": "Compte rendu cardiologie Fatima Zahra Idrissi DOS-8819. Tension 120/80 mmHg. "
                 "تقرير الفحص القلبي : الحالة مستقرة",
        "scan": ("COMPTE RENDU CARDIOLOGIE", "تقرير الفحص القلبي",
                 ["Fatima Zahra Idrissi — DOS-8819",
                  "Tension artérielle : 120/80 mmHg (Normal)",
                  "ECG : rythme sinusal régulier",
                  "Contrôle recommandé dans 6 mois"],
                 ["الحالة مستقرة، المراقبة بعد ستة أشهر"]),
        "fields": [
            ("patient", "Identité patient", "Fatima Zahra Idrissi • DOS-8819",
             "Fatima Zahra Idrissi • DOS-8819", 98, None, None, None),
            ("tension", "Tension artérielle", "120/80 mmHg", "120/80 mmHg", 97, "mmHg", None, None),
            ("observation_ar", "Observation arabe RTL", "الحالة مستقرة، المراقبة بعد ستة أشهر",
             "الحالة مستقرة، المراقبة بعد ستة أشهر", 95, None, None, None),
        ],
        "logs": [("statut", "EXTRAIT_IA", "VALIDÉ SQL", "VALIDATION")],
    },
    {
        "code": "DOC-2046", "patient": "DOS-8804", "statut": "EXTRAIT_IA",
        "titre": "Ordonnance & Suivi Diabétologie", "categorie": "Ordonnance",
        "langue": "FR", "date_document": "03/11/2026", "confiance": 91.0,
        "fichier": "scan_ordonnance_2046.svg", "service": "Consultation",
        "priorite": "Normale", "source": "Photo mobile", "assigne": "secretaire",
        "resume": "Suivi diabétologique, HbA1c 6,5 %, renouvellement du traitement.",
        "texte": "Ordonnance Karim Tazi DOS-8804. HbA1c 6,5 %. Metformine 850 mg matin et soir. "
                 "Glycémie à jeun 1,32 g/L.",
        "scan": ("ORDONNANCE — SUIVI DIABÉTOLOGIE", "Cabinet médical, Casablanca",
                 ["Karim Tazi — DOS-8804",
                  "HbA1c : 6,5 %   (référence 4,0 – 6,0)",
                  "Glycémie à jeun : 1,32 g/L",
                  "Metformine 850 mg — 1 cp matin et soir, 30 jours"],
                 []),
        "fields": [
            ("patient", "Identité patient", "Karim Tazi • DOS-8804", "Karim Tazi • DOS-8804", 97, None, None, None),
            ("hba1c", "HbA1c", "6,5 %", "6,5 %", 94, "%", 4.0, 6.0),
            ("glycemie_jeun", "Glycémie à jeun", "1,32 g/L", "1,32 g/L", 89, "g/L", 0.70, 1.10),
            ("traitement", "Traitement", "Metformine 850 mg matin et soir",
             "Metformine 850 mg matin et soir", 88, None, None, None),
        ],
        "logs": [],
    },
    {
        "code": "DOC-2049", "patient": "DOS-8830", "statut": "EXTRAIT_IA",
        "titre": "Bilan Urgences — Glycémie élevée à revérifier",
        "categorie": "Bilan biologique", "langue": "FR",
        "date_document": "05/11/2026", "confiance": 88.0,
        "fichier": "scan_urgences_2049.svg", "service": "Urgences",
        "priorite": "Critique", "source": "Photo mobile", "assigne": "medecin",
        "resume": "Valeur de glycémie hors plage critique définie : relecture "
                  "prioritaire de l'original par le professionnel (pas un diagnostic).",
        "texte": "Urgences. Patiente Salma El Amrani DOS-8830. "
                 "Glycémie à jeun 3,10 g/L. Potassium 4,6 mmol/L. Tension 150/95 mmHg.",
        "scan": ("SERVICE DES URGENCES — AGADIR", "Bilan de démonstration fictif",
                 ["Salma El Amrani — DOS-8830 — Née le 30/06/1991",
                  "Glycémie à jeun : 3,10 g/L   (référence 0,70 – 1,10)",
                  "Potassium : 4,6 mmol/L   (référence 3,5 – 5,0)",
                  "Tension artérielle : 150/95 mmHg",
                  "Priorité Critique — validation humaine en attente"],
                 []),
        "fields": [
            ("patient", "Identité patient", "Salma El Amrani • DOS-8830",
             "Salma El Amrani • DOS-8830", 97, None, None, None),
            ("glycemie_jeun", "Glycémie à jeun", "3,10 g/L", "3,10 g/L", 84, "g/L", 0.70, 1.10),
            ("potassium", "Potassium", "4,6 mmol/L", "4,6 mmol/L", 92, "mmol/L", 3.5, 5.0),
            ("tension", "Tension artérielle", "150/95 mmHg", "150/95 mmHg", 90, "mmHg", None, None),
        ],
        "logs": [],
    },
]


def main():
    init_db()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    db = SessionLocal()
    try:
        cabinet = db.query(Cabinet).order_by(Cabinet.id).first()
        if cabinet is None:
            cabinet = Cabinet(
                nom=CABINET_NOM, adresse=CABINET_ADRESSE, telephone=CABINET_TELEPHONE,
                specialite="Médecine générale", actif=1,
            )
            db.add(cabinet)
            db.flush()
        users = {}
        for nom, email, role in USERS:
            user = db.query(User).filter(User.email == email).first()
            if user is None:
                user = User(nom_complet=nom, email=email, role=role,
                            password_hash=hash_password(DEMO_PASSWORD))
                db.add(user)
                db.flush()
            # Rattache les comptes existants au cabinet et renseigne le médecin.
            if not user.cabinet_id:
                user.cabinet_id = cabinet.id
            if role == "medecin" and not user.specialite:
                user.specialite = "Médecine générale"
            users[role] = user

        patients = {}
        for (num, nom, prenom, naissance, cin, telephone, ville,
             couverture, affiliation) in PATIENTS:
            patient = db.query(Patient).filter(Patient.num_dossier == num).first()
            if patient is None:
                patient = Patient(num_dossier=num, nom=nom, prenom=prenom,
                                  date_naissance=naissance)
                db.add(patient)
                db.flush()
            # Enrichit aussi les bases créées par la première version.
            patient.cin = patient.cin or cin
            patient.telephone = patient.telephone or telephone
            patient.ville = patient.ville or ville
            patient.couverture = patient.couverture or couverture
            patient.num_affiliation = patient.num_affiliation or affiliation
            patients[num] = patient

        medecin = users["medecin"]
        for spec in DOCUMENTS:
            existant = db.query(Document).filter(Document.code == spec["code"]).first()
            if existant is not None:
                existant.service = spec.get("service", existant.service or "Autre")
                existant.type_document = spec["categorie"]
                existant.priorite = spec.get("priorite", existant.priorite or "Normale")
                existant.source = spec.get("source", existant.source or "Import fichier")
                if not existant.assigned_to:
                    existant.assigned_to = users[spec.get("assigne", "medecin")].id
                if not existant.sha256:
                    chemin = UPLOAD_DIR / existant.fichier_stocke
                    if chemin.is_file():
                        existant.sha256 = hashlib.sha256(lire_fichier(chemin)).hexdigest()
                continue
            title, subtitle, lines, rtl = spec["scan"]
            svg = scan_svg(title, subtitle, lines, rtl)
            stored = f"demo-{spec['code'].lower()}.svg"
            ecrire_fichier(UPLOAD_DIR / stored, svg.encode("utf-8"))  # chiffré au repos
            document = Document(
                service=spec.get("service", "Autre"),
                type_document=spec["categorie"],
                priorite=spec.get("priorite", "Normale"),
                assigned_to=users[spec.get("assigne", "medecin")].id,
                source=spec.get("source", "Import fichier"),
                sha256=hashlib.sha256(svg.encode("utf-8")).hexdigest(),
                code=spec["code"], patient_id=patients[spec["patient"]].id,
                uploaded_by=users["secretaire"].id,
                fichier_nom_original=spec["fichier"], fichier_stocke=stored,
                mime_type="image/svg+xml", taille_octets=len(svg.encode("utf-8")),
                titre=spec["titre"], categorie=spec["categorie"], langue=spec["langue"],
                statut=spec["statut"], texte_brut_ocr=spec["texte"],
                resume=spec["resume"], date_document=spec["date_document"],
                confiance_globale=spec["confiance"],
                note_extraction="Document de démonstration (seed)",
                validated_by=medecin.id if spec["statut"] == "VALIDE" else None,
                validated_at=datetime.now(UTC) if spec["statut"] == "VALIDE" else None,
            )
            db.add(document)
            db.flush()
            field_by_name = {}
            for index, (nom, libelle, valeur_ia, valeur_validee, conf, unite, rmin, rmax) in enumerate(
                spec["fields"], start=1
            ):
                field = ExtractedField(
                    document_id=document.id, ordre=index, nom_champ=nom, libelle=libelle,
                    valeur_ia=valeur_ia, valeur_validee=valeur_validee,
                    score_confiance=float(conf), unite=unite,
                    reference_min=rmin, reference_max=rmax,
                    paraphe_at=datetime.now(UTC) if spec["statut"] == "VALIDE" else None,
                    paraphe_by=medecin.id if spec["statut"] == "VALIDE" else None,
                )
                db.add(field)
                db.flush()
                field_by_name[nom] = field
            for nom, ancienne, nouvelle, action in spec["logs"]:
                db.add(CorrectionLog(
                    document_id=document.id,
                    field_id=field_by_name[nom].id if nom in field_by_name else None,
                    auteur_id=medecin.id, nom_champ=nom,
                    ancienne_valeur=ancienne, nouvelle_valeur=nouvelle, action=action,
                ))
        if db.query(AuditLog).count() == 0:
            doc2048 = db.query(Document).filter(Document.code == "DOC-2048").first()
            # Passe par la chaîne de hachage d'audit (entrées scellées).
            for user_id, action, detail in (
                (users["secretaire"].id, "IMPORT",
                 "DOC-2048 • Laboratoire • priorité Urgente • Scan (démo)"),
                (medecin.id, "CONSULTATION", "Ouverture DOC-2048 (démo)"),
                (users["admin"].id, "CONNEXION", "Connexion admin (démo)"),
            ):
                ajouter_entree(
                    db, user_id=user_id, action=action, detail=detail,
                    document_id=doc2048.id if doc2048 else None,
                    patient_id=patients["DOS-8821"].id if doc2048 else None,
                    commit=False,
                )
        db.commit()
        reconstruire_index(db)  # index FTS5 SQLite à jour
        print("Seed terminé.")
        print("Comptes démo (mot de passe : MedDoc2026! — à changer) :")
        for _, email, role in USERS:
            print(f"  {role:11s} {email}")
        print(f"Documents en base : {db.query(Document).count()}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
