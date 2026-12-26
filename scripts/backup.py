"""Sauvegarde horodatée MedDoc AI : base SQLite + fichiers originaux.

Usage :
    python -m scripts.backup
    python -m scripts.backup --output D:\\Sauvegardes\\MedDoc

Produit une archive ZIP contenant :
- meddoc.db (copie cohérente via l'API de sauvegarde SQLite),
- uploads/ (tous les fichiers originaux stockés),
- MANIFESTE.json (date, nombre de fichiers, empreintes SHA-256, intégrité).

Pour PostgreSQL, sauvegardez la base avec pg_dump (voir
docs/DEPLOIEMENT-CLINIQUE.md) ; ce script couvre alors les uploads et le
manifeste, et le signale clairement.
"""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import DATA_DIR, DATABASE_URL, UPLOAD_DIR  # noqa: E402


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for bloc in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(bloc)
    return digest.hexdigest()


def _chemin_sqlite() -> Path | None:
    if not DATABASE_URL.startswith("sqlite:///"):
        return None
    return Path(DATABASE_URL.removeprefix("sqlite:///"))


def creer_sauvegarde(dossier_sortie: Path) -> Path:
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive_path = dossier_sortie / f"meddoc-sauvegarde-{horodatage}.zip"
    manifeste = {
        "application": "MedDoc AI",
        "creee_le": datetime.now().isoformat(timespec="seconds"),
        "base": None,
        "fichiers": [],
        "note": "Données de santé : stocker cette archive chiffrée ou sur un "
                "support à accès restreint, jamais sur une clé partagée.",
    }

    chemin_db = _chemin_sqlite()
    copie_db = None
    if chemin_db is not None and chemin_db.is_file():
        copie_db = dossier_sortie / f".meddoc-{horodatage}.db"
        source = sqlite3.connect(f"file:{chemin_db}?mode=ro", uri=True)
        try:
            destination = sqlite3.connect(str(copie_db))
            try:
                source.backup(destination)
                controle = destination.execute("PRAGMA integrity_check").fetchone()
            finally:
                destination.close()
        finally:
            source.close()
        manifeste["base"] = {
            "type": "sqlite", "fichier": "meddoc.db",
            "integrite": controle[0] if controle else "inconnue",
            "sha256": _sha256(copie_db),
        }
        if manifeste["base"]["integrite"] != "ok":
            copie_db.unlink(missing_ok=True)
            raise RuntimeError(
                "Intégrité SQLite non confirmée : sauvegarde interrompue, "
                "vérifiez la base avant de continuer."
            )
    elif chemin_db is None:
        manifeste["base"] = {
            "type": "postgresql",
            "note": "Base PostgreSQL : la sauvegarder séparément avec pg_dump.",
        }
    else:
        manifeste["base"] = {"type": "sqlite", "note": "Base introuvable au moment du backup."}

    uploads = []
    if UPLOAD_DIR.is_dir():
        uploads = sorted(p for p in UPLOAD_DIR.rglob("*") if p.is_file())
    for chemin in uploads:
        manifeste["fichiers"].append({
            "chemin": f"uploads/{chemin.relative_to(UPLOAD_DIR).as_posix()}",
            "taille_octets": chemin.stat().st_size,
            "sha256": _sha256(chemin),
        })

    try:
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
            if copie_db is not None:
                archive.write(copie_db, arcname="meddoc.db")
            for chemin in uploads:
                archive.write(
                    chemin,
                    arcname=f"uploads/{chemin.relative_to(UPLOAD_DIR).as_posix()}",
                )
            archive.writestr(
                "MANIFESTE.json",
                json.dumps(manifeste, ensure_ascii=False, indent=2),
            )
    finally:
        if copie_db is not None:
            copie_db.unlink(missing_ok=True)

    # Vérification basique : archive lisible et manifeste présent.
    with zipfile.ZipFile(archive_path) as archive:
        mauvais = archive.testzip()
        noms = archive.namelist()
    if mauvais is not None or "MANIFESTE.json" not in noms:
        raise RuntimeError("Archive de sauvegarde illisible après création.")
    return archive_path


def main():
    parser = argparse.ArgumentParser(description="Sauvegarde MedDoc AI")
    parser.add_argument(
        "--output",
        default=os.environ.get("MEDDOC_BACKUP_DIR", str(DATA_DIR / "backups")),
        help="Dossier de destination (défaut : data/backups)",
    )
    args = parser.parse_args()
    archive = creer_sauvegarde(Path(args.output))
    print(f"Sauvegarde créée : {archive} ({archive.stat().st_size} octets)")
    print("Vérifiez régulièrement la restauration sur un poste de test.")


if __name__ == "__main__":
    main()
