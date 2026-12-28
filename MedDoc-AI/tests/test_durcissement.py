"""Tests des priorités de durcissement : cabinet/médecin + PDF stocké chiffré,
file de tâches différée, recherche plein texte, pagination, audit scellé,
sauvegarde chiffrée/rotation, redirection HTTPS."""
import io
import json
import sys
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

import pytest  # noqa: E402
from app.audit import verifier_chaine_audit  # noqa: E402
from app.crypto import MAGIC, ErreurChiffrement, lire_fichier  # noqa: E402
from app.tasks import traiter_tous  # noqa: E402
from cryptography.fernet import Fernet  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app import config as config_module  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AuditLog, BackgroundJob, Document, GeneratedPdf  # noqa: E402
from scripts import backup as backup_module  # noqa: E402
from scripts.seed import main as seed_main  # noqa: E402

seed_main()
client = TestClient(app)


def login(email="medecin@meddoc.local", password="MedDoc2026!"):
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res


def _patient_id():
    return client.get("/api/patients").json()["patients"][0]["id"]


def _valider_document(jeton: str) -> dict:
    """Importe un bilan TXT puis le valide (tous les champs paraphés)."""
    login()
    contenu = (
        "Bilan biologique\nPatient : Amine Bennani\nDate : 12/12/2026\n"
        "Glycémie à jeun : 1,45 g/L\nHémoglobine : 12,1 g/dL\n"
        f"Référence prélèvement : {jeton}\n"
    ).encode()
    res = client.post(
        "/api/documents/upload",
        files={"file": ("bilan-durcissement.txt", contenu, "text/plain")},
        data={"patient_id": str(_patient_id())},
    )
    assert res.status_code == 201, res.text
    doc = res.json()["document"]
    detail = client.get(f"/api/documents/{doc['id']}").json()["document"]
    payload = [
        {"id": c["id"], "valeur_validee": c["valeur_validee"], "paraphe": True}
        for c in detail["champs"]
    ]
    res = client.put(f"/api/documents/{doc['id']}/validate",
                     json={"confirmation": True, "champs": payload})
    assert res.status_code == 200, res.text
    return res.json()["document"]


def test_health_durcissement():
    data = client.get("/api/health").json()
    assert data["chiffrement_actif"] is True
    assert data["file_taches"] is False
    if data["base"] == "sqlite":
        assert data["moteur_recherche"] == "sqlite-fts5"
    else:
        assert data["base"] == "postgresql"
        assert data["moteur_recherche"] == "postgresql-tsvector"


def test_upload_differe_file_de_taches_et_chiffrement():
    login()
    jeton = f"REF{uuid.uuid4().hex[:10]}"
    contenu = (
        "Bilan biologique\nPatient : Amine Bennani\nDate : 12/12/2026\n"
        "Glycémie à jeun : 1,30 g/L\nHémoglobine : 12,6 g/dL\n"
        f"Référence prélèvement : {jeton}\n"
    ).encode()
    res = client.post(
        "/api/documents/upload",
        files={"file": ("bilan-differe.txt", contenu, "text/plain")},
        data={"patient_id": str(_patient_id()), "differe": "1"},
    )
    assert res.status_code == 201, res.text
    data = res.json()
    doc = data["document"]
    assert doc["statut"] == "IMPORTE"
    assert doc["champs"] == []
    job = data["job"]
    assert job["type"] == "EXTRACTION" and job["statut"] == "EN_ATTENTE"
    # Fichier stocké chiffré au repos, lisible seulement via l'API/la clé.
    with SessionLocal() as db:
        document = db.get(Document, doc["id"])
        chemin = config_module.UPLOAD_DIR / document.fichier_stocke
    brut = chemin.read_bytes()
    assert brut.startswith(MAGIC)
    assert b"Glyc" not in brut
    assert lire_fichier(chemin) == contenu
    # La tâche est en attente : le worker ne l'a pas encore traitée.
    assert client.get("/api/jobs", params={"document_id": doc["id"]}).json()["total"] == 1
    with SessionLocal() as db:
        assert traiter_tous(db) >= 1
    detail = client.get(f"/api/documents/{doc['id']}").json()["document"]
    assert detail["statut"] == "EXTRAIT_IA"
    assert any(c["nom_champ"] == "glycemie_jeun" for c in detail["champs"])
    job_apres = client.get(f"/api/jobs/{job['id']}").json()["job"]
    assert job_apres["statut"] == "TERMINE"
    assert job_apres["tentatives"] == 1
    assert job_apres["resultat"]["document_id"] == doc["id"]
    # Indexé en plein texte après extraction : jeton unique retrouvé.
    trouves = client.get("/api/documents/search", params={"q": jeton}).json()["documents"]
    assert any(d["id"] == doc["id"] for d in trouves)
    # L'original est servi déchiffré.
    original = client.get(f"/api/documents/{doc['id']}/file")
    assert original.status_code == 200
    assert b"Glyc" in original.content


def test_echec_tache_est_trace_puis_retentee():
    """Une tâche en erreur n'empêche pas le worker et est retentée avec backoff."""
    login()
    jeton = uuid.uuid4().hex[:10]
    contenu = f"Bilan\nPatient : Amine Bennani\nGlycémie à jeun : 1,10 g/L\n{jeton}\n".encode()
    res = client.post(
        "/api/documents/upload",
        files={"file": ("bilan-echec.txt", contenu, "text/plain")},
        data={"patient_id": str(_patient_id()), "differe": "1"},
    )
    assert res.status_code == 201, res.text
    doc = res.json()["document"]
    job_id = res.json()["job"]["id"]
    # On supprime volontairement le fichier stocké pour provoquer l'échec.
    with SessionLocal() as db:
        document = db.get(Document, doc["id"])
        chemin = config_module.UPLOAD_DIR / document.fichier_stocke
    sauvegarde = chemin.read_bytes()
    chemin.unlink()
    try:
        with SessionLocal() as db:
            traiter_tous(db)
        job = client.get(f"/api/jobs/{job_id}").json()["job"]
        assert job["statut"] == "EN_ATTENTE"  # retentée plus tard (backoff)
        assert job["tentatives"] == 1
        assert "introuvable" in job["derniere_erreur"] or "absent" in job["derniere_erreur"]
        chemin.write_bytes(sauvegarde)
        # Rendre la tâche immédiatement due pour le second essai.
        with SessionLocal() as db:
            objet = db.get(BackgroundJob, job_id)
            objet.planifie_at = datetime.now(UTC).replace(tzinfo=None)
            db.commit()
            assert traiter_tous(db) >= 1
        job = client.get(f"/api/jobs/{job_id}").json()["job"]
        assert job["statut"] == "TERMINE"
        assert job["tentatives"] == 2
    finally:
        if not chemin.exists():
            chemin.write_bytes(sauvegarde)


def test_cabinet_medecin_et_pdf_stocke_chiffre():
    login()
    avant = client.get("/api/cabinet").json()
    assert avant["cabinet"]["nom"]
    medecin_avant = next(
        m for m in avant["medecins"] if m["email"] == "medecin@meddoc.local"
    )
    assert client.put("/api/cabinet", json={"nom": "Interdit"}).status_code == 403

    login("admin@meddoc.local")
    res = client.put("/api/cabinet", json={
        "nom": "Cabinet Atlas Santé", "adresse": "10 rue des Tests, Rabat",
        "telephone": "+212522112233", "email": "contact@atlas.local",
        "specialite": "Médecine interne",
    })
    assert res.status_code == 200, res.text
    utilisateurs = client.get("/api/admin/users").json()["users"]
    medecin = next(u for u in utilisateurs if u["email"] == "medecin@meddoc.local")
    res = client.patch(f"/api/admin/users/{medecin['id']}", json={
        "telephone": "+212600112233", "specialite": "Cardiologie",
    })
    assert res.status_code == 200, res.text
    assert res.json()["user"]["specialite"] == "Cardiologie"
    assert res.json()["user"]["telephone"] == "+212600112233"

    login()  # médecin
    vu = client.get("/api/cabinet").json()
    assert vu["cabinet"]["nom"] == "Cabinet Atlas Santé"
    med = next(m for m in vu["medecins"] if m["email"] == "medecin@meddoc.local")
    assert med["specialite"] == "Cardiologie"
    assert med["telephone"] == "+212600112233"

    doc = _valider_document(uuid.uuid4().hex[:10])
    res = client.post(f"/api/documents/{doc['id']}/pdf",
                      json={"paraphe": ["Dr Yassine Rtaili"]})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/pdf"
    contenu_pdf = res.content
    assert contenu_pdf.startswith(b"%PDF")
    texte = " ".join(
        "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(contenu_pdf)).pages).split()
    )
    assert "Rtaili" in texte
    assert "Cardiologie" in texte
    assert "+212600112233" in texte
    assert "Cabinet Atlas" in texte

    # PDF stocké chiffré au repos, empreinte cohérente.
    with SessionLocal() as db:
        pdf = (
            db.query(GeneratedPdf).filter(GeneratedPdf.document_id == doc["id"])
            .order_by(GeneratedPdf.id.desc()).first()
        )
        assert pdf is not None
        assert pdf.taille_octets == len(contenu_pdf)
        chemin = config_module.PDF_DIR / pdf.fichier_stocke
    brut = chemin.read_bytes()
    assert brut.startswith(MAGIC)
    assert not brut.startswith(b"%PDF")
    assert lire_fichier(chemin) == contenu_pdf

    # GET renvoie le dernier PDF stocké (déchiffré).
    res_get = client.get(f"/api/documents/{doc['id']}/pdf")
    assert res_get.status_code == 200
    assert res_get.content == contenu_pdf

    # Génération différée : 202 + tâche, puis récupération via GET.
    res = client.post(f"/api/documents/{doc['id']}/pdf",
                      json={"paraphe": [], "differe": True})
    assert res.status_code == 202, res.text
    job = res.json()["job"]
    assert job["type"] == "GENERATION_PDF" and job["statut"] == "EN_ATTENTE"
    with SessionLocal() as db:
        assert traiter_tous(db) >= 1
    job_apres = client.get(f"/api/jobs/{job['id']}").json()["job"]
    assert job_apres["statut"] == "TERMINE"
    assert job_apres["resultat"]["pdf_id"]
    with SessionLocal() as db:
        nb_pdfs = db.query(GeneratedPdf).filter(
            GeneratedPdf.document_id == doc["id"]
        ).count()
    assert nb_pdfs == 2
    assert client.get(f"/api/documents/{doc['id']}/pdf").status_code == 200

    # Remise en état pour les autres tests.
    login("admin@meddoc.local")
    client.put("/api/cabinet", json={
        "nom": avant["cabinet"]["nom"], "adresse": avant["cabinet"]["adresse"],
        "telephone": avant["cabinet"]["telephone"], "email": avant["cabinet"].get("email"),
        "specialite": avant["cabinet"]["specialite"],
    })
    client.patch(f"/api/admin/users/{medecin['id']}", json={
        "telephone": medecin_avant.get("telephone"),
        "specialite": medecin_avant.get("specialite"),
    })
    login()


def test_recherche_plein_texte_et_caracteres_speciaux():
    login()
    res = client.get("/api/documents/search", params={"q": "glycemie"})
    assert res.status_code == 200
    codes = [d["code"] for d in res.json()["documents"]]
    assert "DOC-2048" in codes  # sans accent : FTS5/tsvector retirent les diacritiques
    for terme in ['"', "*", "glycémie (à jeun)", "a-b:c*", "Sara's bilan",
                  '"; DROP TABLE documents_fts; --']:
        rep = client.get("/api/documents/search", params={"q": terme})
        assert rep.status_code == 200, (terme, rep.text)


def test_pagination_documents_patients_admin():
    login()
    complet = client.get("/api/documents/search", params={"tri": "recent"}).json()
    total = complet["total"]
    assert total >= 3
    assert len(complet["documents"]) == total  # par défaut : tout (compatibilité)
    page1 = client.get("/api/documents/search",
                       params={"tri": "recent", "page": 1, "par_page": 2}).json()
    page2 = client.get("/api/documents/search",
                       params={"tri": "recent", "page": 2, "par_page": 2}).json()
    assert page1["total"] == total
    assert page1["par_page"] == 2
    assert page1["pages"] == (total + 1) // 2
    assert len(page1["documents"]) == 2
    assert len(page2["documents"]) >= 1
    ids1 = {d["id"] for d in page1["documents"]}
    ids2 = {d["id"] for d in page2["documents"]}
    assert ids1.isdisjoint(ids2)

    tous_patients = client.get("/api/patients").json()
    assert len(tous_patients["patients"]) == tous_patients["total"]
    p1 = client.get("/api/patients", params={"page": 1, "par_page": 2}).json()
    assert len(p1["patients"]) == 2
    assert p1["total"] == tous_patients["total"]
    assert p1["pages"] == (tous_patients["total"] + 1) // 2

    login("admin@meddoc.local")
    logs = client.get("/api/admin/audit-logs", params={"page": 1, "par_page": 2}).json()
    assert len(logs["logs"]) == 2
    assert logs["total"] >= 2
    assert logs["pages"] == (logs["total"] + 1) // 2
    corr = client.get("/api/admin/logs", params={"page": 1, "par_page": 1}).json()
    assert len(corr["logs"]) <= 1
    assert corr["total"] >= len(corr["logs"])
    login()


def test_audit_chaine_infalsifiable():
    login("admin@meddoc.local")
    res = client.get("/api/admin/audit-logs/verification")
    assert res.status_code == 200
    data = res.json()
    assert data["valide"] is True
    assert data["total"] >= 1
    assert data["premier_invalide"] is None

    # Altération directe d'une entrée en base : détectée par la vérification.
    db = SessionLocal()
    try:
        entree = db.query(AuditLog).order_by(AuditLog.id.asc()).first()
        original = entree.detail
        entree.detail = original + " (falsifié)"
        db.flush()
        altere = verifier_chaine_audit(db)
        assert altere["valide"] is False
        assert altere["premier_invalide"] == entree.id
        db.rollback()
        db.expire_all()
        assert verifier_chaine_audit(db)["valide"] is True
    finally:
        db.close()
    login()


def test_suppression_brouillon_conserve_chaine_audit_valide():
    login()
    jeton = uuid.uuid4().hex[:10]
    contenu = f"Brouillon\nPatient : Amine Bennani\n{jeton}\n".encode()
    res = client.post(
        "/api/documents/upload",
        files={"file": ("brouillon-a-supprimer.txt", contenu, "text/plain")},
        data={"patient_id": str(_patient_id())},
    )
    assert res.status_code == 201, res.text
    doc_id = res.json()["document"]["id"]
    assert client.delete(f"/api/documents/{doc_id}").status_code == 200
    with SessionLocal() as db:
        assert db.query(Document).filter(Document.id == doc_id).first() is None
        assert verifier_chaine_audit(db)["valide"] is True
        restantes = db.query(AuditLog).filter(
            AuditLog.action == "SUPPRESSION_BROUILLON"
        ).all()
        assert restantes


def test_sauvegarde_chiffree_et_rotation(tmp_path):
    archives = [
        backup_module.creer_sauvegarde(tmp_path, keep=2, chiffrer=True)
        for _ in range(3)
    ]
    assert len({a.name for a in archives}) == 3
    restantes = sorted(tmp_path.glob("meddoc-sauvegarde-*"))
    assert len(restantes) == 2
    derniere = restantes[-1]
    assert derniere.name.endswith(".zip.enc")
    brut = derniere.read_bytes()
    assert brut.startswith(MAGIC)
    assert not brut.startswith(b"PK")
    with pytest.raises(ErreurChiffrement):
        backup_module.dechiffrer_sauvegarde(
            derniere, cle=Fernet.generate_key().decode()
        )
    contenu = backup_module.dechiffrer_sauvegarde(derniere)
    with zipfile.ZipFile(io.BytesIO(contenu)) as archive:
        assert archive.testzip() is None
        noms = archive.namelist()
        assert "MANIFESTE.json" in noms
        manifeste = json.loads(archive.read("MANIFESTE.json"))
        assert manifeste["chiffree"] is True


def test_redirection_https_forcee(monkeypatch):
    monkeypatch.setattr(config_module, "FORCE_HTTPS", True)
    assert client.get("/api/health").status_code == 200
    res = client.get("/", follow_redirects=False)
    assert res.status_code == 307
    assert res.headers["location"].startswith("https://")
    res = client.get("/", headers={"x-forwarded-proto": "https"},
                     follow_redirects=False)
    assert res.status_code == 200


def test_planificateur_heure():
    from app import scheduler

    assert scheduler.parse_heure("02:30") == (2, 30)
    assert scheduler.parse_heure("25:00") is None
    assert scheduler.parse_heure("") is None
    assert scheduler.parse_heure("pas-une-heure") is None
