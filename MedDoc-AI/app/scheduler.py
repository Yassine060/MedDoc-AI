"""Sauvegarde quotidienne planifiée dans l'application (optionnelle).

Activée par ``MEDDOC_BACKUP_AUTO=HH:MM`` (heure locale du serveur). Un thread
daemon vérifie l'heure et lance une sauvegarde chiffrée (si une clé est
configurée) avec rotation des archives. En production, on peut préférer cron
ou le Planificateur de tâches Windows (voir deploy/ et docs/).
"""
import logging
import threading
from datetime import datetime
from pathlib import Path

from . import config

logger = logging.getLogger("meddoc")

_stop = threading.Event()
_thread: threading.Thread | None = None


def parse_heure(valeur: str | None) -> tuple[int, int] | None:
    if not valeur:
        return None
    try:
        heures, minutes = str(valeur).strip().split(":")
        h, m = int(heures), int(minutes)
    except (ValueError, AttributeError):
        return None
    if 0 <= h <= 23 and 0 <= m <= 59:
        return h, m
    return None


def executer_sauvegarde_planifiee() -> Path:
    """Lance une sauvegarde (chiffrée si une clé est disponible) avec rotation."""
    from scripts.backup import creer_sauvegarde

    cle = (config.BACKUP_KEY or config.ENCRYPTION_KEY or "").strip() or None
    archivage = creer_sauvegarde(
        Path(config.BACKUP_DIR), keep=config.BACKUP_KEEP,
        chiffrer=bool(cle), cle=cle,
    )
    logger.info("Sauvegarde planifiée créée : %s", archivage)
    return archivage


def _boucle(heure: tuple[int, int]) -> None:
    derniere_journee = None
    while not _stop.wait(20):
        maintenant = datetime.now()
        if derniere_journee == maintenant.date():
            continue
        if (maintenant.hour, maintenant.minute) >= heure:
            derniere_journee = maintenant.date()
            try:
                executer_sauvegarde_planifiee()
            except Exception:
                logger.exception("Échec de la sauvegarde planifiée")


def demarrer_planificateur() -> threading.Thread | None:
    global _thread
    heure = parse_heure(config.BACKUP_AUTO)
    if heure is None:
        if config.BACKUP_AUTO:
            logger.warning("MEDDOC_BACKUP_AUTO invalide (%r) : format attendu HH:MM",
                           config.BACKUP_AUTO)
        return None
    if _thread is not None and _thread.is_alive():
        return _thread
    _stop.clear()
    _thread = threading.Thread(target=_boucle, args=(heure,), name="meddoc-backup", daemon=True)
    _thread.start()
    logger.info("Sauvegarde automatique quotidienne prévue à %02d:%02d", heure[0], heure[1])
    return _thread


def arreter_planificateur() -> None:
    global _thread
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=2)
        _thread = None
