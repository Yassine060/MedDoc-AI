"""Tests terrain clinique Maroc : CIN/téléphone/doublons, file prioritaire,
alertes critiques, import en lot, verrouillage, audit d'accès, export
dossier patient, sauvegarde. Partage la base temporaire de test_api.py
quand les deux fichiers tournent ensemble."""
import io
import os
import sqlite3
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from scripts.seed import main as seed_main  # noqa: E402

seed_main()
client = TestClient(app)
SUFFIXE = f"{uuid.uuid4().int % 1000000:06d}"  # chiffres : CIN de test valide


def login(email="medecin@meddoc.local", password="MedDoc2026!"):
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res


def _patient(cin, nom="Terrain", prenom="Test", naissance="03/04/1995", **extra):
    payload = {
        "nom": nom, "prenom": prenom, "date_naissance": naissance,
        "cin": cin, "telephone": "06 12 34 56 78", "ville": "Casablanca",
        "couverture": "CNSS", "num_affiliation": f"CNSS-{SUFFIXE}",
    }
    payload.update(extra)
    return client.post("/api/patients", json=payload)


def test_patient_marocain_cin_telephone_couverture():
    login()
    cin = f"ZZ{SUFFIXE}1"
    res = _patient(cin)
    assert res.status_code == 201, res.text
    patient = res.json()["patient"]
    assert patient["cin"] == cin
    assert patient["telephone"] == "+212612345678"  # normalisé
    assert patient["ville"] == "Casablanca"
    assert patient["couverture"] == "CNSS"
    # Recherche par CIN et par téléphone
    par_cin = client.get("/api/patients", params={"q": cin}).json()["patients"]
    assert [p["id"] for p in par_cin] == [patient["id"]]
    par_tel = client.get("/api/patients", params={"q": "0612345678"}).json()["patients"]
    assert patient["id"] in [p["id"] for p in par_tel]


def test_cin_doublon_refusee_et_telephone_invalide():
    login()
    cin = f"ZZ{SUFFIXE}2"
    assert _patient(cin, nom="Doublon", prenom="Un").status_code == 201
    res = _patient(cin, nom="Doublon", prenom="Deux", naissance="01/01/2000")
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert detail["code"] == "CIN_DOUBLON"
    assert detail["patient"]["cin"] == cin
    res = _patient(f"ZZ{SUFFIXE}3", telephone="12345")
    assert res.status_code == 400
    assert "Téléphone marocain invalide" in res.json()["detail"]
    res = _patient("cin invalide !!")
    assert res.status_code == 400
    assert "CIN invalide" in res.json()["detail"]


def test_doublon_possible_nom_naissance_confirmation():
    login()
    nom = f"Homonyme{SUFFIXE}"
    assert _patient(f"ZZ{SUFFIXE}4", nom=nom).status_code == 201
    res = _patient(f"ZZ{SUFFIXE}5", nom=nom)
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "DOUBLON_POSSIBLE"
    assert res.json()["detail"]["confirmation_requise"] is True
    res = _patient(f"ZZ{SUFFIXE}5", nom=nom, confirmer_doublon=True)
    assert res.status_code == 201


def _upload(patient_id, contenu, nom="bilan.txt", **meta):
    data = {"patient_id": str(patient_id), "service": "Laboratoire",
            "priorite": "Normale", "source": "Scan"}
    data.update(meta)
    return client.post(
        "/api/documents/upload",
        files={"file": (nom, contenu, "text/plain")}, data=data,
    )


def test_doublon_fichier_sha256_meme_patient():
    login()
    patient = _patient(f"ZZ{SUFFIXE}6", nom="Fichier", prenom="Double").json()["patient"]
    contenu = f"Bilan\nPatient : Double Fichier\nGlycémie à jeun : 1,10 g/L\n{SUFFIXE}\n".encode()
    premier = _upload(patient["id"], contenu)
    assert premier.status_code == 201, premier.text
    assert premier.json()["document"]["sha256"]
    second = _upload(patient["id"], contenu)
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert detail["code"] == "FICHIER_DOUBLON"
    assert detail["document"]["code"] == premier.json()["document"]["code"]


def test_file_prioritaire_tri_et_filtres():
    login()
    patient = _patient(f"ZZ{SUFFIXE}7", nom="File", prenom="Triage").json()["patient"]
    for priorite in ("Normale", "Critique", "Urgente"):
        contenu = f"Compte rendu {priorite} {SUFFIXE} {uuid.uuid4()}\n".encode()
        res = _upload(patient["id"], contenu, priorite=priorite, service="Urgences")
        assert res.status_code == 201, res.text
    docs = client.get(
        "/api/documents/search",
        params={"q": SUFFIXE, "service": "Urgences", "statut": "EXTRAIT_IA"},
    ).json()["documents"]
    priorites = [d["priorite"] for d in docs if d["patient"]["id"] == patient["id"]]
    assert priorites[:3] == ["Critique", "Urgente", "Normale"]
    assert all(d["attente"]["libelle"].startswith("en attente depuis") for d in docs)
    critiques = client.get(
        "/api/documents/search", params={"priorite": "Critique"}
    ).json()["documents"]
    assert critiques and all(d["priorite"] == "Critique" for d in critiques)


def test_alerte_critique_sans_diagnostic():
    login()
    stats = client.get("/api/stats").json()
    assert stats["nb_alertes_critiques"] >= 1  # DOC-2049 glycémie 3,10 du seed
    assert "pas un diagnostic" in stats["note_alertes"]
    assert stats["par_priorite"]["Critique"] >= 1
    assert "Urgences" in stats["par_service"]
    assert stats["periodes"]["7_jours"]["importes"] >= 1
    assert "taux_rectification" in stats
    doc = client.get("/api/documents/search", params={"q": "DOC-2049"}).json()["documents"][0]
    assert doc["alertes_critiques"]
    assert doc["alertes_critiques"][0]["nom_champ"] == "glycemie_jeun"


def test_import_en_lot_resultats_par_fichier():
    login()
    patient = _patient(f"ZZ{SUFFIXE}8", nom="Lot", prenom="Import").json()["patient"]
    contenu = f"Bilan lot {SUFFIXE}\nGlycémie à jeun : 1,20 g/L\n".encode()
    res = client.post(
        "/api/documents/upload-batch",
        files=[
            ("files", ("lot-1.txt", contenu, "text/plain")),
            ("files", ("lot-1-bis.txt", contenu, "text/plain")),
            ("files", ("programme.exe", b"MZ\x90\x00", "application/octet-stream")),
        ],
        data={"patient_id": str(patient["id"]), "service": "Cardiologie",
              "priorite": "Urgente", "source": "Photo mobile"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["importes"] == 1 and data["doublons"] == 1 and data["erreurs"] == 1
    statuts = [r["statut"] for r in data["resultats"]]
    assert statuts == ["importe", "doublon", "erreur"]


def test_politique_mot_de_passe_et_verrouillage():
    email = f"verrou-{SUFFIXE.lower()}@meddoc.local"
    faible = client.post("/api/auth/register", json={
        "nom_complet": "Faible", "email": email,
        "password": "abc", "role": "secretaire",
    })
    assert faible.status_code == 400
    assert "Mot de passe trop faible" in faible.json()["detail"]
    cree = client.post("/api/auth/register", json={
        "nom_complet": "Verrouillage Test", "email": email,
        "password": "Clinique2026!", "role": "secretaire",
    })
    assert cree.status_code == 201, cree.text
    client.post("/api/auth/logout")
    for _ in range(5):
        res = client.post("/api/auth/login",
                          json={"email": email, "password": "Mauvais2026!"})
        assert res.status_code in (401, 423)
    # Même avec le bon mot de passe : verrouillé temporairement.
    res = client.post("/api/auth/login",
                      json={"email": email, "password": "Clinique2026!"})
    assert res.status_code == 423
    login()  # les autres comptes ne sont pas affectés


def test_audit_acces_consultation_export_et_rbac():
    login()
    doc = client.get("/api/documents/search", params={"q": "DOC-2048"}).json()["documents"][0]
    assert client.get(f"/api/documents/{doc['id']}").status_code == 200
    assert client.get(f"/api/documents/{doc['id']}/export").status_code == 200
    # Médecin : journal d'accès refusé (RBAC inchangé)
    assert client.get("/api/admin/audit-logs").status_code == 403
    login("admin@meddoc.local")
    logs = client.get("/api/admin/audit-logs").json()["logs"]
    actions = {log["action"] for log in logs}
    assert "CONSULTATION" in actions
    assert "EXPORT_JSON" in actions
    assert "CONNEXION" in actions
    login()


def test_export_dossier_patient_zip():
    login()
    patient = client.get("/api/patients", params={"q": "DOS-8821"}).json()["patients"][0]
    res = client.get(f"/api/patients/{patient['id']}/export")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(res.content)) as archive:
        noms = archive.namelist()
        assert "fiche-patient.json" in noms
        assert any(n.startswith("originaux/DOC-2048") for n in noms)
        fiche = archive.read("fiche-patient.json").decode("utf-8")
        assert "DOS-8821" in fiche


def test_changement_mot_de_passe_revoque_sessions():
    email = f"changement-{SUFFIXE.lower()}@meddoc.local"
    cree = client.post("/api/auth/register", json={
        "nom_complet": "Changement Test", "email": email,
        "password": "Clinique2026!", "role": "medecin",
    })
    assert cree.status_code == 201
    ancien_cookie = client.cookies.get("meddoc_token")
    res = client.post("/api/auth/change-password", json={
        "ancien_mot_de_passe": "Clinique2026!",
        "nouveau_mot_de_passe": "Nouveau2026!",
    })
    assert res.status_code == 200, res.text
    # L'ancien jeton est révoqué, la nouvelle session fonctionne.
    client.cookies.set("meddoc_token", ancien_cookie)
    assert client.get("/api/auth/me").status_code == 401
    login(email, "Nouveau2026!")
    login()


def test_sauvegarde_archive_lisible(tmp_path):
    sortie = tmp_path / "sauvegardes"
    env = dict(os.environ)
    env.pop("MEDDOC_BACKUP_CHIFFRER", None)
    # La sauvegarde SQLite est testée même quand la suite tourne sur PostgreSQL.
    source_db = tmp_path / "source.db"
    with sqlite3.connect(source_db) as conn:
        conn.execute("CREATE TABLE temoin (x INTEGER)")
        conn.execute("INSERT INTO temoin VALUES (1)")
    env["DATABASE_URL"] = f"sqlite:///{source_db.as_posix()}"
    racine = Path(__file__).resolve().parent.parent
    res = subprocess.run(
        [sys.executable, "-m", "scripts.backup", "--output", str(sortie)],
        cwd=racine, env=env, capture_output=True, text=True, timeout=120,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    archives = list(sortie.glob("meddoc-sauvegarde-*.zip"))
    assert len(archives) == 1
    with zipfile.ZipFile(archives[0]) as archive:
        assert archive.testzip() is None
        noms = archive.namelist()
        assert "MANIFESTE.json" in noms
        assert "meddoc.db" in noms
        assert any(n.startswith("uploads/") for n in noms)
