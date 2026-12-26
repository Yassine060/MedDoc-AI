"""Tests API MedDoc AI : auth, RBAC, patients, upload/extraction/recherche,
validation avec paraphes + journal, refus de revalidation et de suppression
d'un document validé. Base et uploads temporaires, seed de démonstration."""
import os
import sys
import tempfile
import uuid
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="meddoc-test-")
os.environ["MEDDOC_DATA_DIR"] = TMP
os.environ["MEDDOC_UPLOAD_DIR"] = str(Path(TMP) / "uploads")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP) / 'test.db'}"
os.environ["SECRET_KEY"] = "test-secret"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from scripts.seed import main as seed_main  # noqa: E402

seed_main()
client = TestClient(app)


def login(email="medecin@meddoc.local", password="MedDoc2026!"):
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res


def test_health_and_index():
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/").status_code == 200


def test_login_me_and_wrong_password():
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401
    bad = client.post("/api/auth/login",
                      json={"email": "medecin@meddoc.local", "password": "mauvais"})
    assert bad.status_code == 401
    login()
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "medecin"


def test_rbac_admin_refuse_au_medecin():
    login()
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/admin/logs").status_code == 403
    login("admin@meddoc.local")
    assert client.get("/api/admin/users").status_code == 200
    assert client.get("/api/admin/logs").status_code == 200
    login()


def test_register_admin_refuse():
    res = client.post("/api/auth/register", json={
        "nom_complet": "Test", "email": "test-admin@meddoc.local",
        "password": "MotDePasse123", "role": "admin",
    })
    assert res.status_code == 400


def test_seed_documents_affiches():
    login()
    res = client.get("/api/documents/search", params={"q": "glycémie"})
    assert res.status_code == 200
    codes = [d["code"] for d in res.json()["documents"]]
    assert "DOC-2048" in codes
    stats = client.get("/api/stats").json()
    assert stats["total_documents"] >= 3
    assert stats["en_attente"] >= 1


def test_creation_patient():
    login()
    res = client.post("/api/patients", json={
        "nom": "Testeur", "prenom": "Sara", "date_naissance": "01/02/1990",
    })
    assert res.status_code == 201
    patient = res.json()["patient"]
    assert patient["num_dossier"].startswith("PAT-")
    detail = client.get(f"/api/patients/{patient['id']}")
    assert detail.status_code == 200
    assert detail.json()["documents"] == []


def _upload_txt():
    login()
    patients = client.get("/api/patients").json()["patients"]
    patient_id = patients[0]["id"]
    # Contenu unique à chaque appel : le même fichier réimporté pour le même
    # patient est désormais refusé comme doublon (SHA-256).
    contenu = (
        "Bilan biologique\nPatient : Sara Testeur\nDate : 12/12/2026\n"
        "Glycémie à jeun : 1,45 g/L\nHémoglobine : 12,1 g/dL\n"
        f"Référence prélèvement : {uuid.uuid4()}\n"
    ).encode("utf-8")
    res = client.post(
        "/api/documents/upload",
        files={"file": ("bilan-test.txt", contenu, "text/plain")},
        data={"patient_id": str(patient_id)},
    )
    assert res.status_code == 201, res.text
    doc = res.json()["document"]
    assert doc["statut"] == "EXTRAIT_IA"
    noms = {c["nom_champ"]: c for c in doc["champs"]}
    assert "glycemie_jeun" in noms
    assert "1,45" in noms["glycemie_jeun"]["valeur_ia"]
    found = client.get("/api/documents/search", params={"q": "Sara Testeur"})
    assert doc["code"] in [d["code"] for d in found.json()["documents"]]
    original = client.get(f"/api/documents/{doc['id']}/file")
    assert original.status_code == 200
    assert b"Glyc" in original.content
    return doc


def test_upload_txt_extraction_et_recherche():
    doc = _upload_txt()
    assert doc["code"].startswith("DOC-")


def test_validation_paraphes_journal_et_refus():
    login()
    doc = _upload_txt()
    detail = client.get(f"/api/documents/{doc['id']}").json()["document"]
    champs = detail["champs"]

    # Sans paraphes : refus
    res = client.put(f"/api/documents/{doc['id']}/validate", json={
        "confirmation": True,
        "champs": [{"id": c["id"], "valeur_validee": c["valeur_validee"], "paraphe": False}
                   for c in champs],
    })
    assert res.status_code == 400

    # Avec paraphes + une rectification : journal créé, statut VALIDE
    payload_champs = []
    for c in champs:
        valeur = "1,40 g/L" if c["nom_champ"] == "glycemie_jeun" else c["valeur_validee"]
        payload_champs.append({"id": c["id"], "valeur_validee": valeur, "paraphe": True})
    res = client.put(f"/api/documents/{doc['id']}/validate",
                     json={"confirmation": True, "champs": payload_champs})
    assert res.status_code == 200, res.text
    validated = res.json()["document"]
    assert validated["statut"] == "VALIDE"
    assert all(c["paraphe_at"] for c in validated["champs"])
    rectifs = [log for log in validated["journal"] if log["action"] == "RECTIFICATION"]
    assert any(log["nom_champ"] == "glycemie_jeun" for log in rectifs)

    # Revalidation refusée
    res = client.put(f"/api/documents/{doc['id']}/validate",
                     json={"confirmation": True, "champs": payload_champs})
    assert res.status_code == 409

    # Suppression d'un validé refusée
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 403

    # Export JSON SIH
    export = client.get(f"/api/documents/{doc['id']}/export")
    assert export.status_code == 200
    assert export.json()["code"] == doc["code"]


def test_upload_format_refuse():
    login()
    res = client.post(
        "/api/documents/upload",
        files={"file": ("programme.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert res.status_code == 400
