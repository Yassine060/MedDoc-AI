"""Chiffrement au repos des fichiers patients (Fernet / AES-128-CBC + HMAC).

Les fichiers chiffrés commencent par un en-tête magique ``MEDDOC-ENC1`` : les
anciens fichiers en clair restent lisibles tels quels, et un fichier chiffré ne
peut jamais être confondu avec un fichier clair. Sans clé configurée, les
fichiers sont écrits en clair (mode développement).
"""
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from . import config

MAGIC = b"MEDDOC-ENC1\n"
GENESE = "0" * 64


class ErreurChiffrement(RuntimeError):
    """Clé absente ou invalide, ou fichier chiffré altéré."""


def _cle(cle: str | None) -> bytes | None:
    valeur = (cle if cle is not None else config.ENCRYPTION_KEY or "").strip()
    if not valeur:
        return None
    try:
        Fernet(valeur.encode("ascii"))
    except Exception as exc:  # clé mal formée : erreur explicite au démarrage
        raise ErreurChiffrement(
            "MEDDOC_ENCRYPTION_KEY invalide : fournissez une clé Fernet base64 "
            "(python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\")."
        ) from exc
    return valeur.encode("ascii")


def chiffrement_actif() -> bool:
    return bool((config.ENCRYPTION_KEY or "").strip())


def est_chiffre(donnees: bytes) -> bool:
    return donnees.startswith(MAGIC)


def chiffrer(donnees: bytes, cle: str | None = None) -> bytes:
    """Chiffre si une clé est disponible, sinon retourne les octets tels quels."""
    cle_octets = _cle(cle)
    if cle_octets is None:
        return donnees
    return MAGIC + Fernet(cle_octets).encrypt(donnees)


def dechiffrer(donnees: bytes, cle: str | None = None) -> bytes:
    """Déchiffre un contenu marqué ``MEDDOC-ENC1`` ; laisse le clair intact."""
    if not est_chiffre(donnees):
        return donnees
    cle_octets = _cle(cle)
    if cle_octets is None:
        raise ErreurChiffrement(
            "Fichier chiffré mais MEDDOC_ENCRYPTION_KEY n'est pas configurée sur ce serveur."
        )
    try:
        return Fernet(cle_octets).decrypt(donnees[len(MAGIC):])
    except InvalidToken as exc:
        raise ErreurChiffrement(
            "Impossible de déchiffrer le fichier : clé de chiffrement incorrecte ou fichier altéré."
        ) from exc


def ecrire_fichier(path: Path, donnees: bytes, cle: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(chiffrer(donnees, cle=cle))


def lire_fichier(path: Path, cle: str | None = None) -> bytes:
    return dechiffrer(path.read_bytes(), cle=cle)
