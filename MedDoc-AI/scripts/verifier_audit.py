"""Vérifie l'intégrité de la chaîne de hachage du journal d'audit.

Usage :
    python -m scripts.verifier_audit

Code de sortie 0 si la chaîne est intègre, 1 si une altération est détectée.
Conservez la tête de chaîne (hash affiché) hors du serveur pour détecter un
effacement complet du journal.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.audit import verifier_chaine_audit  # noqa: E402

from app.database import SessionLocal, init_db  # noqa: E402


def main() -> int:
    init_db()
    db = SessionLocal()
    try:
        resultat = verifier_chaine_audit(db)
    finally:
        db.close()
    print(f"Entrées vérifiées : {resultat['total']}")
    print(f"Tête de chaîne    : {resultat['tete']}")
    print(f"Résultat          : {'INTÈGRE' if resultat['valide'] else 'ALTÉRÉE'}")
    print(resultat["message"])
    return 0 if resultat["valide"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
