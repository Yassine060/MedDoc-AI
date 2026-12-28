"""Sauvegarde horodatée MedDoc AI : base SQLite + originaux + PDF générés.

Usage :
    python -m scripts.backup
    python -m scripts.backup --output D:\\Sauvegardes\\MedDoc --chiffrer --garder 14

Produit une archive ZIP contenant :
- meddoc.db (copie cohérente via l'API de sauvegarde SQLite),
- uploads/ (tous les fichiers originaux stockés),
- pdfs/ (PDF de fiches cliniques générés),
- MANIFESTE.json (date, nombre de fichiers, empreintes SHA-256, intégrité).

Avec ``--chiffrer`` (ou MEDDOC_BACKUP_CHIFFRER=1), l'archive entière est
chiffrée avec Fernet (clé MEDDOC_BACKUP_KEY, à défaut MEDDOC_ENCRYPTION_KEY)
et écrite sous ``.zip.enc``, préfixée par l'en-tête magique MedDoc.

Pour PostgreSQL, sauvegardez la base avec pg_dump (voir
docs/DEPLOIEMENT-CLINIQUE.md) ; ce script couvre alors les fichiers et le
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

from app import crypto  # noqa: E402
from app.config import (  # noqa: E402
    BACKUP_CHIFFRER,
    BACKUP_KEEP,
    BACKUP_KEY,
    DATA_DIR,
    DATABASE_URL,
    ENCRYPTION_KEY,
    PDF_DIR,
    UPLOAD_DIR,
)

MOTIF_ARCHIVE = "meddoc-sauvegarde-*"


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


def cle_sauvegarde(cle: str | None = None) -> str | None:
    return (cle if cle is not None else (BACKUP_KEY or ENCRYPTION_KEY or "")).strip() or None


def appliquer_rotation(dossier_sortie: Path, keep: int | None) -> list[Path]:
    """Ne conserve que les ``keep`` archives les plus récentes (nom horodaté)."""
    if not keep or keep <= 0:
        return []
    archives = sorted(dossier_sortie.glob(MOTIF_ARCHIVE), key=lambda p: p.name)
    supprimees = []
    for ancienne in archives[:-keep]:
        try:
            ancienne.unlink()
            supprimees.append(ancienne)
        except OSError:
            pass
    return supprimees


def creer_sauvegarde(dossier_sortie: Path, keep: int | None = None,
                     chiffrer: bool = False, cle: str | None = None) -> Path:
    dossier_sortie = Path(dossier_sortie)
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    horodatage = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    suffixe = ".zip.enc" if chiffrer else ".zip"
    archive_path = dossier_sortie / f"meddoc-sauvegarde-{horodatage}{suffixe}"
    manifeste = {
        "application": "MedDoc AI",
        "creee_le": datetime.now().isoformat(timespec="seconds"),
        "chiffree": bool(chiffrer),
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

    fichiers = []
    for prefixe, dossier in (("uploads", UPLOAD_DIR), ("pdfs", PDF_DIR)):
        if dossier.is_dir():
            fichiers += [
                (prefixe, chemin, dossier)
                for chemin in sorted(p for p in dossier.rglob("*") if p.is_file())
            ]
    for prefixe, chemin, dossier in fichiers:
        manifeste["fichiers"].append({
            "chemin": f"{prefixe}/{chemin.relative_to(dossier).as_posix()}",
            "taille_octets": chemin.stat().st_size,
            "sha256": _sha256(chemin),
        })

    try:
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
            if copie_db is not None:
                archive.write(copie_db, arcname="meddoc.db")
            for prefixe, chemin, dossier in fichiers:
                archive.write(
                    chemin,
                    arcname=f"{prefixe}/{chemin.relative_to(dossier).as_posix()}",
                )
            archive.writestr(
                "MANIFESTE.json",
                json.dumps(manifeste, ensure_ascii=False, indent=2),
            )
        # Vérification basique : archive lisible et manifeste présent.
        with zipfile.ZipFile(archive_path) as archive:
            mauvais = archive.testzip()
            noms = archive.namelist()
        if mauvais is not None or "MANIFESTE.json" not in noms:
            raise RuntimeError("Archive de sauvegarde illisible après création.")
        if chiffrer:
            cle_effective = cle_sauvegarde(cle)
            if not cle_effective:
                raise RuntimeError(
                    "Chiffrement demandé mais aucune clé : définissez "
                    "MEDDOC_BACKUP_KEY ou MEDDOC_ENCRYPTION_KEY."
                )
            contenu = archive_path.read_bytes()
            contenu_chiffre = crypto.chiffrer(contenu, cle=cle_effective)
            archive_path.write_bytes(contenu_chiffre)
    except Exception:
        archive_path.unlink(missing_ok=True)
        raise
    finally:
        if copie_db is not None:
            copie_db.unlink(missing_ok=True)

    appliquer_rotation(dossier_sortie, keep)
    return archive_path


def dechiffrer_sauvegarde(archive: Path, destination: Path | None = None,
                          cle: str | None = None) -> bytes:
    """Déchiffre une archive .zip.enc et la retourne (et l'écrit si destination)."""
    archive = Path(archive)
    contenu = crypto.dechiffrer(archive.read_bytes(), cle=cle_sauvegarde(cle))
    if destination is not None:
        destination = Path(destination)
        if destination.is_dir():
            nom = archive.name[:-4] if archive.name.endswith(".enc") else archive.name + ".zip"
            destination = destination / nom
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(contenu)
    return contenu


def main():
    parser = argparse.ArgumentParser(description="Sauvegarde MedDoc AI")
    parser.add_argument(
        "--output",
        default=os.environ.get("MEDDOC_BACKUP_DIR", str(DATA_DIR / "backups")),
        help="Dossier de destination (défaut : data/backups)",
    )
    parser.add_argument(
        "--garder", type=int, default=BACKUP_KEEP,
        help=f"Nombre d'archives conservées (rotation, défaut {BACKUP_KEEP} ; 0 = illimité)",
    )
    parser.add_argument(
        "--chiffrer", action="store_true", default=BACKUP_CHIFFRER,
        help="Chiffrer l'archive (Fernet) avec MEDDOC_BACKUP_KEY ou MEDDOC_ENCRYPTION_KEY",
    )
    parser.add_argument(
        "--dechiffrer", metavar="ARCHIVE.enc", default=None,
        help="Déchiffre une sauvegarde .zip.enc vers --output (au lieu d'en créer une)",
    )
    args = parser.parse_args()
    if args.dechiffrer:
        sortie = Path(args.output)
        destination = sortie if sortie.suffix == ".zip" else sortie / (
            Path(args.dechiffrer).name[:-4] if Path(args.dechiffrer).name.endswith(".enc")
            else Path(args.dechiffrer).name + ".zip"
        )
        dechiffrer_sauvegarde(Path(args.dechiffrer), destination=destination)
        print(f"Sauvegarde déchiffrée : {destination}")
        return
    archive = creer_sauvegarde(
        Path(args.output), keep=args.garder, chiffrer=args.chiffrer,
    )
    print(f"Sauvegarde créée : {archive} ({archive.stat().st_size} octets)")
    print("Vérifiez régulièrement la restauration sur un poste de test.")


if __name__ == "__main__":
    main()
