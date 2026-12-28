"""Configuration pytest partagée : base temporaire, chiffrement, worker coupé.

Respecte DATABASE_URL / MEDDOC_DATA_DIR / MEDDOC_ENCRYPTION_KEY s'ils sont déjà
définis dans l'environnement (ex. CI PostgreSQL) ; sinon crée une base SQLite
temporaire, un dossier de données temporaire et une clé Fernet de test.
"""
import os
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

if "MEDDOC_DATA_DIR" not in os.environ:
    os.environ["MEDDOC_DATA_DIR"] = tempfile.mkdtemp(prefix="meddoc-test-")
_DATA = Path(os.environ["MEDDOC_DATA_DIR"])
os.environ.setdefault("MEDDOC_UPLOAD_DIR", str(_DATA / "uploads"))
os.environ.setdefault("MEDDOC_PDF_DIR", str(_DATA / "pdfs"))
os.environ.setdefault("MEDDOC_BACKUP_DIR", str(_DATA / "backups"))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(_DATA / 'test.db').as_posix()}")
if not os.environ.get("SECRET_KEY"):
    os.environ["SECRET_KEY"] = "test-secret-key-32-octets-minimum!!"
if not os.environ.get("MEDDOC_ENCRYPTION_KEY"):
    os.environ["MEDDOC_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["MEDDOC_ENV"] = "test"
# Pas de worker ni de planificateur en arrière-plan pendant les tests :
# les tests pilotent la file de tâches explicitement (app.tasks.traiter_tous).
os.environ["MEDDOC_TASK_WORKER"] = "0"
os.environ.pop("MEDDOC_BACKUP_CHIFFRER", None)
os.environ.pop("MEDDOC_BACKUP_AUTO", None)
os.environ.pop("MEDDOC_FORCE_HTTPS", None)
