"""Mots de passe bcrypt + session JWT en cookie httpOnly + RBAC."""
import re
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .config import PASSWORD_MIN_LENGTH, SECRET_KEY, TOKEN_COOKIE, TOKEN_TTL_HOURS
from .database import get_db
from .models import User


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def validate_password_policy(password: str) -> None:
    """Politique vendable en clinique : longueur + variété, message FR clair."""
    problemes = []
    if len(password or "") < PASSWORD_MIN_LENGTH:
        problemes.append(f"au moins {PASSWORD_MIN_LENGTH} caractères")
    if not re.search(r"[a-zà-ÿ]", password or ""):
        problemes.append("une lettre minuscule")
    if not re.search(r"[A-ZÀ-Þ]", password or ""):
        problemes.append("une lettre majuscule")
    if not re.search(r"\d", password or ""):
        problemes.append("un chiffre")
    if not re.search(r"[^A-Za-zÀ-ÿ0-9]", password or ""):
        problemes.append("un caractère spécial (!, @, #, …)")
    if problemes:
        raise HTTPException(
            status_code=400,
            detail="Mot de passe trop faible : il faut " + ", ".join(problemes) + ".",
        )


def create_token(user: User) -> str:
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "tv": int(user.token_version or 0),
        "exp": datetime.now(timezone.utc) + timedelta(hours=TOKEN_TTL_HOURS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(TOKEN_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Session absente ou expirée")
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = int(payload["sub"])
        token_version = int(payload.get("tv", 0))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Session invalide ou expirée")
    user = db.get(User, user_id)
    if user is None or not user.actif:
        raise HTTPException(status_code=401, detail="Compte introuvable ou désactivé")
    if int(user.token_version or 0) != token_version:
        # Désactivation, changement ou réinitialisation de mot de passe :
        # les anciennes sessions sont révoquées immédiatement.
        raise HTTPException(status_code=401, detail="Session révoquée, reconnectez-vous")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Réservé au rôle admin (RBAC)")
    return user
