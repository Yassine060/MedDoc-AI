"""Worker de la file de tâches MedDoc AI (extraction OCR / génération PDF).

Le worker tourne aussi automatiquement dans le processus API (lifespan).
Ce CLI permet de lancer un worker dédié, ou de vider la file une fois :

    python -m scripts.tasks --une-fois
    python -m scripts.tasks            # boucle jusqu'à Ctrl+C
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.tasks import traiter_tous  # noqa: E402

from app.database import SessionLocal, init_db  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Worker de tâches MedDoc AI")
    parser.add_argument("--une-fois", action="store_true",
                        help="Traite les tâches dues puis quitte")
    parser.add_argument("--intervalle", type=float, default=1.0)
    args = parser.parse_args()
    init_db()
    if args.une_fois:
        db = SessionLocal()
        try:
            n = traiter_tous(db, limite=100)
        finally:
            db.close()
        print(f"{n} tâche(s) traitée(s).")
        return 0
    print("Worker de tâches démarré (Ctrl+C pour arrêter).")
    try:
        while True:
            db = SessionLocal()
            try:
                traitee = traiter_tous(db, limite=20) > 0
            finally:
                db.close()
            time.sleep(0.05 if traitee else args.intervalle)
    except KeyboardInterrupt:
        print("Worker arrêté.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
