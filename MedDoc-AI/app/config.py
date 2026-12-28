"""Configuration MedDoc AI (variables d'environnement, voir .env.example)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("MEDDOC_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = Path(os.environ.get("MEDDOC_UPLOAD_DIR", DATA_DIR / "uploads"))
PDF_DIR = Path(os.environ.get("MEDDOC_PDF_DIR", DATA_DIR / "pdfs"))
BACKUP_DIR = Path(os.environ.get("MEDDOC_BACKUP_DIR", DATA_DIR / "backups"))
DATABASE_URL = os.environ.get(
    "DATABASE_URL", f"sqlite:///{(DATA_DIR / 'meddoc.db').as_posix()}"
)
DEFAULT_SECRET_KEY = "dev-secret-a-changer-en-production"
SECRET_KEY = os.environ.get("SECRET_KEY", DEFAULT_SECRET_KEY)
ENVIRONMENT = os.environ.get("MEDDOC_ENV", "development").strip().lower()
IS_PRODUCTION = ENVIRONMENT in {"production", "prod"}
TOKEN_COOKIE = "meddoc_token"
TOKEN_TTL_HOURS = int(os.environ.get("TOKEN_TTL_HOURS", "12"))
COOKIE_SECURE = os.environ.get("MEDDOC_COOKIE_SECURE", "").strip().lower() in {
    "1", "true", "yes", "oui",
} or IS_PRODUCTION
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 Mo (scans TIFF/PDF multipages)
MAX_BATCH_FILES = int(os.environ.get("MEDDOC_MAX_BATCH_FILES", "20"))
LOGIN_MAX_FAILURES = int(os.environ.get("MEDDOC_LOGIN_MAX_FAILURES", "5"))
LOGIN_LOCKOUT_MINUTES = int(os.environ.get("MEDDOC_LOGIN_LOCKOUT_MINUTES", "15"))
PASSWORD_MIN_LENGTH = int(os.environ.get("MEDDOC_PASSWORD_MIN_LENGTH", "10"))

# Identité du cabinet imprimée sur les fiches PDF validées (en-tête / pied de page).
# Valeurs de repli si la table cabinets n'est pas encore renseignée.
CABINET_NOM = os.environ.get("MEDDOC_CABINET_NOM", "Cabinet Médical MedDoc")
CABINET_ADRESSE = os.environ.get(
    "MEDDOC_CABINET_ADRESSE", "12, Avenue Hassan II, Casablanca, Maroc"
)
CABINET_TELEPHONE = os.environ.get("MEDDOC_CABINET_TELEPHONE", "+212 5 22 00 00 00")

# --- Durcissement exploitation -------------------------------------------------
# Chiffrement au repos des fichiers (originaux + PDF générés + sauvegardes).
# Clé Fernet base64 (32 octets) : python -c "from cryptography.fernet import Fernet;
# print(Fernet.generate_key().decode())". Sans clé, les fichiers sont stockés en clair
# (mode développement uniquement).
ENCRYPTION_KEY = os.environ.get("MEDDOC_ENCRYPTION_KEY", "").strip()
BACKUP_KEY = os.environ.get("MEDDOC_BACKUP_KEY", "").strip()
BACKUP_CHIFFRER = os.environ.get("MEDDOC_BACKUP_CHIFFRER", "").strip().lower() in {
    "1", "true", "yes", "oui",
}
BACKUP_KEEP = int(os.environ.get("MEDDOC_BACKUP_KEEP", "14"))
# Heure locale quotidienne de sauvegarde automatique dans l'application (HH:MM).
# Vide = planificateur interne désactivé (utiliser cron / Planificateur Windows).
BACKUP_AUTO = os.environ.get("MEDDOC_BACKUP_AUTO", "").strip()
# Forcer la redirection HTTP -> HTTPS (quand un reverse proxy TLS est devant).
FORCE_HTTPS = os.environ.get("MEDDOC_FORCE_HTTPS", "").strip().lower() in {
    "1", "true", "yes", "oui",
}
# File de tâches persistante (OCR/PDF différés) : worker dans le processus API.
TASK_WORKER = os.environ.get("MEDDOC_TASK_WORKER", "1").strip().lower() not in {
    "0", "false", "non", "no",
}
TASK_POLL_SECONDS = float(os.environ.get("MEDDOC_TASK_POLL_SECONDS", "1.0"))
TASK_MAX_ATTEMPTS = int(os.environ.get("MEDDOC_TASK_MAX_ATTEMPTS", "3"))
