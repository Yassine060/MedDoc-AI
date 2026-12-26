"""Configuration MedDoc AI (variables d'environnement, voir .env.example)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("MEDDOC_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = Path(os.environ.get("MEDDOC_UPLOAD_DIR", DATA_DIR / "uploads"))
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
