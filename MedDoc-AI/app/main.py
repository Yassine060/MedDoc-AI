"""MedDoc AI — API FastAPI + front statique.

Numérisation intelligente des documents médicaux : import, extraction
OCR/NLP FR/AR, validation humaine en vue scindée (paraphe champ par champ),
recherche plein texte, journal d'audit Correction_Logs, export JSON SIH.
"""
import hashlib
import io
import json
import logging
import re
import secrets
import zipfile
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from . import config as config_module
from .audit import (
    ajouter_entree,
    ip_depuis_requete,
    reseeller_chaine,
    verifier_chaine_audit,
)
from .clinique import (
    COUVERTURES,
    PRIORITE_RANG,
    SERVICES,
    SOURCES,
    TYPES_DOCUMENT,
    age_attente,
    alertes_critiques,
    normaliser_cin,
    normaliser_telephone_maroc,
    valider_choix,
)
from .config import (
    COOKIE_SECURE,
    DEFAULT_SECRET_KEY,
    IS_PRODUCTION,
    LOGIN_LOCKOUT_MINUTES,
    LOGIN_MAX_FAILURES,
    MAX_BATCH_FILES,
    MAX_UPLOAD_BYTES,
    PDF_DIR,
    SECRET_KEY,
    TOKEN_COOKIE,
    TOKEN_TTL_HOURS,
    UPLOAD_DIR,
)
from .crypto import ErreurChiffrement, ecrire_fichier, lire_fichier
from .database import engine, get_db, init_db
from .models import (
    AuditLog,
    BackgroundJob,
    Cabinet,
    CorrectionLog,
    Document,
    ExtractedField,
    GeneratedPdf,
    Patient,
    User,
)
from .recherche import (
    indexer_document,
    rechercher_ids,
    supprimer_index_document,
)
from .scheduler import arreter_planificateur, demarrer_planificateur
from .security import (
    create_token,
    current_user,
    hash_password,
    require_admin,
    validate_password_policy,
    verify_password,
)
from .tasks import (
    arreter_worker,
    demarrer_worker,
    enqueue_job,
    job_out,
)
from .traitements import (
    appliquer_analyse,
    cabinet_out,
    champs_valides_pdf,
    extraire_et_analyser,
    generer_et_stocker_pdf,
)

logger = logging.getLogger("meddoc")
if IS_PRODUCTION and SECRET_KEY == DEFAULT_SECRET_KEY:
    logger.warning(
        "ATTENTION PRODUCTION : SECRET_KEY est encore la valeur par défaut. "
        "Définissez une vraie clé secrète avant d'accueillir des données patients."
    )
if IS_PRODUCTION and not config_module.ENCRYPTION_KEY:
    logger.warning(
        "ATTENTION PRODUCTION : MEDDOC_ENCRYPTION_KEY n'est pas définie ; "
        "les originaux et PDF sont stockés en clair sur le disque."
    )

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if config_module.TASK_WORKER:
        demarrer_worker()
    if config_module.BACKUP_AUTO:
        demarrer_planificateur()
    try:
        yield
    finally:
        arreter_worker()
        arreter_planificateur()


app = FastAPI(title="MedDoc AI", version="1.2.0-clinique", lifespan=lifespan)
init_db()


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if config_module.FORCE_HTTPS and request.url.path != "/api/health":
        proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        if proto.split(",")[0].strip().lower() != "https":
            return RedirectResponse(str(request.url.replace(scheme="https")), status_code=307)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(self), microphone=(), geolocation=()"
    )
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; "
        "frame-src 'self' blob:; connect-src 'self'; object-src 'none'; "
        "base-uri 'self'; form-action 'self'",
    )
    if IS_PRODUCTION:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response

ALLOWED = {
    ".pdf": ("application/pdf", b"%PDF"),
    ".png": ("image/png", b"\x89PNG"),
    ".jpg": ("image/jpeg", b"\xff\xd8"),
    ".jpeg": ("image/jpeg", b"\xff\xd8"),
    ".jfif": ("image/jpeg", b"\xff\xd8"),
    ".webp": ("image/webp", b"RIFF"),
    ".bmp": ("image/bmp", b"BM"),
    ".tif": ("image/tiff", None),
    ".tiff": ("image/tiff", None),
    ".txt": ("text/plain; charset=utf-8", None),
    ".svg": ("image/svg+xml", None),
}
FORMATS_ACCEPTES = "PDF, JPG, JPEG, JFIF, PNG, WebP, BMP, TIFF ou TXT"


def _signature_valide(extension: str, content: bytes) -> bool:
    """Contrôle de signature adapté aux formats à en-tête variable."""
    if extension == ".webp":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    if extension in (".tif", ".tiff"):
        return content[:4] in (b"II*\x00", b"MM\x00*")
    signature = ALLOWED[extension][1]
    return signature is None or content.startswith(signature)


# ---------------------------------------------------------------- schémas
class LoginIn(BaseModel):
    email: str
    password: str


class RegisterIn(BaseModel):
    nom_complet: str
    email: str
    password: str
    role: str = "secretaire"


class PasswordChangeIn(BaseModel):
    ancien_mot_de_passe: str
    nouveau_mot_de_passe: str


class PasswordResetIn(BaseModel):
    nouveau_mot_de_passe: str


class PatientIn(BaseModel):
    nom: str
    prenom: str = ""
    date_naissance: str | None = None
    telephone: str | None = None
    cin: str | None = None
    ville: str | None = None
    couverture: str | None = None
    num_affiliation: str | None = None
    confirmer_doublon: bool = False


class FieldValidateIn(BaseModel):
    id: int
    valeur_validee: str
    paraphe: bool = False


class ValidateIn(BaseModel):
    confirmation: bool = False
    champs: list[FieldValidateIn] = []


class PdfIn(BaseModel):
    paraphe: list[str] = Field(default_factory=list)
    differe: bool = False


class CabinetIn(BaseModel):
    nom: str
    adresse: str = ""
    telephone: str = ""
    email: str | None = None
    specialite: str = ""


class UserPatchIn(BaseModel):
    role: str | None = None
    actif: bool | None = None
    telephone: str | None = None
    specialite: str | None = None
    cabinet_id: int | None = None


# ---------------------------------------------------------------- sérialisation
def user_out(u: User) -> dict:
    return {"id": u.id, "nom_complet": u.nom_complet, "email": u.email,
            "role": u.role, "actif": bool(u.actif),
            "telephone": u.telephone, "specialite": u.specialite,
            "cabinet_id": u.cabinet_id}


def patient_out(p: Patient) -> dict:
    return {"id": p.id, "num_dossier": p.num_dossier, "nom": p.nom, "prenom": p.prenom,
            "date_naissance": p.date_naissance, "telephone": p.telephone,
            "cin": p.cin, "ville": p.ville, "couverture": p.couverture,
            "num_affiliation": p.num_affiliation,
            "nb_documents": len(p.documents)}


def field_out(f: ExtractedField) -> dict:
    return {
        "id": f.id, "nom_champ": f.nom_champ, "libelle": f.libelle,
        "valeur_ia": f.valeur_ia, "valeur_validee": f.valeur_validee,
        "score_confiance": f.score_confiance, "ordre": f.ordre, "unite": f.unite,
        "reference_min": f.reference_min, "reference_max": f.reference_max,
        "zone": json.loads(f.zone_json) if getattr(f, "zone_json", None) else None,
        "paraphe_at": f.paraphe_at.isoformat() if f.paraphe_at else None,
        "paraphe_by": f.paraphe_by,
    }


def log_out(log: CorrectionLog) -> dict:
    return {
        "id": log.id, "document_id": log.document_id, "nom_champ": log.nom_champ,
        "ancienne_valeur": log.ancienne_valeur, "nouvelle_valeur": log.nouvelle_valeur,
        "action": log.action,
        "auteur": log.auteur.nom_complet if log.auteur else None,
        "created_at": log.created_at.isoformat() if log.created_at else None,
    }


def document_out(d: Document, detail: bool = False) -> dict:
    out = {
        "id": d.id, "code": d.code, "titre": d.titre, "categorie": d.categorie,
        "langue": d.langue, "statut": d.statut,
        "fichier_nom_original": d.fichier_nom_original, "mime_type": d.mime_type,
        "taille_octets": d.taille_octets, "date_document": d.date_document,
        "confiance_globale": d.confiance_globale, "resume": d.resume,
        "note_extraction": d.note_extraction,
        "patient": patient_out(d.patient) if d.patient else None,
        "service": d.service, "type_document": d.type_document,
        "priorite": d.priorite, "source": d.source, "sha256": d.sha256,
        "assigned_to": d.assigned_to,
        "assigne_a": d.assignee.nom_complet if d.assignee else None,
        "attente": age_attente(d.created_at, d.statut),
        "alertes_critiques": alertes_critiques(d.fields),
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "validated_at": d.validated_at.isoformat() if d.validated_at else None,
        "nb_champs": len(d.fields),
        "nb_paraphes": sum(1 for f in d.fields if f.paraphe_at),
    }
    if detail:
        out["texte_brut_ocr"] = d.texte_brut_ocr
        out["champs"] = [field_out(f) for f in d.fields]
        out["journal"] = [log_out(log) for log in d.logs]
    return out


def _set_cookie(response: JSONResponse, user: User):
    response.set_cookie(
        TOKEN_COOKIE, create_token(user), httponly=True, samesite="lax",
        secure=COOKIE_SECURE, max_age=TOKEN_TTL_HOURS * 3600, path="/",
    )


def audit(db: Session, user: User | None, action: str, detail: str = "",
          document_id: int | None = None, patient_id: int | None = None,
          request: Request | None = None, commit: bool = True):
    """Journal d'accès scellé : qui a consulté/exporté/validé quoi, et quand."""
    return ajouter_entree(
        db, user_id=user.id if user else None, action=action, detail=detail,
        document_id=document_id, patient_id=patient_id,
        adresse_ip=ip_depuis_requete(request), commit=commit,
    )


def audit_out(entry: AuditLog) -> dict:
    return {
        "id": entry.id, "action": entry.action, "detail": entry.detail,
        "utilisateur": entry.user.nom_complet if entry.user else None,
        "email": entry.user.email if entry.user else None,
        "document_id": entry.document_id,
        "document_code": entry.document.code if entry.document else None,
        "patient_id": entry.patient_id,
        "adresse_ip": entry.adresse_ip,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
        "hash_precedent": entry.hash_precedent,
        "hash_courant": entry.hash_courant,
    }


# ---------------------------------------------------------------- santé
@app.get("/api/health")
def health():
    return {
        "status": "ok", "service": "MedDoc AI", "version": "1.2.0-clinique",
        "environnement": "production" if IS_PRODUCTION else "development",
        "secret_key_par_defaut": SECRET_KEY == DEFAULT_SECRET_KEY,
        "chiffrement_actif": bool(config_module.ENCRYPTION_KEY),
        "force_https": bool(config_module.FORCE_HTTPS),
        "base": engine.dialect.name,
        "moteur_recherche": "sqlite-fts5" if engine.dialect.name == "sqlite"
                            else ("postgresql-tsvector" if engine.dialect.name == "postgresql"
                                  else "like"),
        "file_taches": bool(config_module.TASK_WORKER),
        "sauvegarde_planifiee": config_module.BACKUP_AUTO or None,
        "services": SERVICES, "couvertures": COUVERTURES,
        "types_document": TYPES_DOCUMENT, "sources": SOURCES,
    }


# ---------------------------------------------------------------- auth
@app.post("/api/auth/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    now = datetime.now(UTC)
    if user is not None and user.locked_until is not None:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=UTC)
        if locked_until > now:
            minutes = max(1, int((locked_until - now).total_seconds() // 60) + 1)
            audit(db, user, "CONNEXION_REFUSEE_VERROUILLEE",
                  f"Tentative pendant le verrouillage ({minutes} min restantes)",
                  request=request)
            raise HTTPException(
                status_code=423,
                detail=f"Compte temporairement verrouillé après trop d'échecs. "
                       f"Réessayez dans {minutes} minute(s) ou contactez l'administrateur.",
            )
    if user is None or not verify_password(payload.password, user.password_hash):
        if user is not None:
            user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1
            if user.failed_login_attempts >= LOGIN_MAX_FAILURES:
                user.locked_until = now + timedelta(minutes=LOGIN_LOCKOUT_MINUTES)
                user.failed_login_attempts = 0
                db.commit()
                audit(db, user, "COMPTE_VERROUILLE",
                      f"{LOGIN_MAX_FAILURES} échecs de connexion", request=request)
                raise HTTPException(
                    status_code=423,
                    detail=f"Compte verrouillé {LOGIN_LOCKOUT_MINUTES} minutes après "
                           f"{LOGIN_MAX_FAILURES} échecs de connexion.",
                )
            db.commit()
            audit(db, user, "CONNEXION_ECHEC", "Mot de passe incorrect", request=request)
        raise HTTPException(status_code=401, detail="Email ou mot de passe incorrect")
    if not user.actif:
        audit(db, user, "CONNEXION_REFUSEE_DESACTIVE", "Compte désactivé", request=request)
        raise HTTPException(status_code=403, detail="Compte désactivé par l'administrateur")
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    db.commit()
    audit(db, user, "CONNEXION", f"Connexion {user.role}", request=request)
    response = JSONResponse({"user": user_out(user)})
    _set_cookie(response, user)
    return response


@app.post("/api/auth/register")
def register(payload: RegisterIn, request: Request, db: Session = Depends(get_db)):
    if payload.role not in ("secretaire", "medecin"):
        raise HTTPException(
            status_code=400,
            detail="Inscription publique : rôles secretaire ou medecin seulement (RBAC)",
        )
    validate_password_policy(payload.password)
    email = payload.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=400, detail="Adresse email invalide")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="Un compte existe déjà avec cet email")
    user = User(
        nom_complet=payload.nom_complet.strip(), email=email,
        password_hash=hash_password(payload.password), role=payload.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    audit(db, user, "INSCRIPTION", f"Création de compte {user.role}", request=request)
    response = JSONResponse({"user": user_out(user)}, status_code=201)
    _set_cookie(response, user)
    return response


@app.post("/api/auth/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    # Journalise si la session est encore lisible, sans bloquer la déconnexion.
    try:
        user = current_user(request, db)
        audit(db, user, "DECONNEXION", "Déconnexion volontaire", request=request)
    except HTTPException:
        pass
    response = JSONResponse({"ok": True})
    response.delete_cookie(TOKEN_COOKIE, path="/")
    return response


@app.post("/api/auth/change-password")
def change_password(payload: PasswordChangeIn, request: Request,
                    db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    if not verify_password(payload.ancien_mot_de_passe, user.password_hash):
        audit(db, user, "MOT_DE_PASSE_ECHEC", "Ancien mot de passe incorrect",
              request=request)
        raise HTTPException(status_code=400, detail="Ancien mot de passe incorrect")
    validate_password_policy(payload.nouveau_mot_de_passe)
    if payload.nouveau_mot_de_passe == payload.ancien_mot_de_passe:
        raise HTTPException(
            status_code=400, detail="Le nouveau mot de passe doit être différent de l'ancien"
        )
    user.password_hash = hash_password(payload.nouveau_mot_de_passe)
    user.token_version = int(user.token_version or 0) + 1  # révoque les autres sessions
    db.commit()
    audit(db, user, "MOT_DE_PASSE_CHANGE", "Changement par l'utilisateur", request=request)
    response = JSONResponse({"ok": True, "user": user_out(user)})
    _set_cookie(response, user)  # nouvelle session pour ce poste uniquement
    return response


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"user": user_out(user)}


# ---------------------------------------------------------------- cabinet
@app.get("/api/cabinet")
def get_cabinet(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Cabinet et médecins rattachés (coordonnées utilisées sur les fiches PDF)."""
    cabinet = db.get(Cabinet, user.cabinet_id) if user.cabinet_id else None
    if cabinet is None:
        cabinet = db.query(Cabinet).order_by(Cabinet.id).first()
    medecins = []
    if cabinet is not None:
        medecins = [
            {"id": m.id, "nom_complet": m.nom_complet, "email": m.email,
             "specialite": m.specialite, "telephone": m.telephone}
            for m in db.query(User).filter(User.role == "medecin", User.actif == 1)
            .order_by(User.nom_complet).all()
        ]
    return {"cabinet": cabinet_out(cabinet), "medecins": medecins}


@app.put("/api/cabinet")
def put_cabinet(payload: CabinetIn, request: Request, db: Session = Depends(get_db),
                admin: User = Depends(require_admin)):
    nom = payload.nom.strip()
    if not nom:
        raise HTTPException(status_code=400, detail="Le nom du cabinet est obligatoire")
    valeurs = {
        "nom": nom,
        "adresse": (payload.adresse or "").strip(),
        "telephone": (payload.telephone or "").strip(),
        "email": (payload.email or "").strip() or None,
        "specialite": (payload.specialite or "").strip(),
    }
    cabinet = db.query(Cabinet).order_by(Cabinet.id).first()
    if cabinet is None:
        cabinet = Cabinet(**valeurs, actif=1)
        db.add(cabinet)
    else:
        for cle, valeur in valeurs.items():
            setattr(cabinet, cle, valeur)
    db.commit()
    db.refresh(cabinet)
    audit(db, admin, "CABINET_MODIFIE", f"Cabinet {cabinet.nom}", request=request)
    return {"cabinet": cabinet_out(cabinet)}


# ---------------------------------------------------------------- patients
def _patient_valide(payload: PatientIn) -> dict:
    try:
        cin = normaliser_cin(payload.cin)
        telephone = normaliser_telephone_maroc(payload.telephone)
        couverture = (
            valider_choix(payload.couverture, COUVERTURES, "Organisme de couverture", "Autre")
            if payload.couverture else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not payload.nom.strip():
        raise HTTPException(status_code=400, detail="Le nom du patient est obligatoire")
    return {
        "nom": payload.nom.strip(), "prenom": payload.prenom.strip(),
        "date_naissance": (payload.date_naissance or "").strip() or None,
        "telephone": telephone, "cin": cin,
        "ville": (payload.ville or "").strip() or None,
        "couverture": couverture,
        "num_affiliation": (payload.num_affiliation or "").strip() or None,
    }


@app.get("/api/patients")
def list_patients(q: str = "", page: int = 1, par_page: int = 0,
                  db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    query = db.query(Patient)
    if q.strip():
        terme = q.strip()
        like = f"%{terme}%"
        chiffres = re.sub(r"\D", "", terme)
        conditions = [
            Patient.nom.ilike(like), Patient.prenom.ilike(like),
            Patient.num_dossier.ilike(like), Patient.cin.ilike(like),
            Patient.telephone.ilike(like), Patient.ville.ilike(like),
            Patient.num_affiliation.ilike(like),
        ]
        if chiffres:
            conditions.append(Patient.telephone.ilike(f"%{chiffres[-9:]}%"))
            conditions.append(Patient.cin.ilike(f"%{chiffres}%"))
        query = query.filter(or_(*conditions))
    patients = query.order_by(Patient.nom, Patient.prenom).all()
    total = len(patients)
    page = max(1, page)
    par_page = max(0, min(par_page, 500))
    if par_page:
        patients = patients[(page - 1) * par_page: page * par_page]
    return {
        "patients": [patient_out(p) for p in patients], "total": total,
        "page": page, "par_page": par_page or total,
        "pages": (total + par_page - 1) // par_page if par_page and total else (1 if total else 0),
    }


@app.post("/api/patients", status_code=201)
def create_patient(payload: PatientIn, request: Request,
                   db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    valeurs = _patient_valide(payload)
    if valeurs["cin"]:
        existant = db.query(Patient).filter(Patient.cin == valeurs["cin"]).first()
        if existant is not None:
            raise HTTPException(status_code=409, detail={
                "code": "CIN_DOUBLON",
                "message": f"CIN déjà enregistrée pour {existant.prenom} {existant.nom} "
                           f"({existant.num_dossier}). Ouvrez ce dossier au lieu d'en créer un autre.",
                "patient": patient_out(existant),
            })
    if not payload.confirmer_doublon and valeurs["date_naissance"]:
        semblable = (
            db.query(Patient)
            .filter(func.lower(Patient.nom) == valeurs["nom"].lower(),
                    func.lower(Patient.prenom) == valeurs["prenom"].lower(),
                    Patient.date_naissance == valeurs["date_naissance"])
            .first()
        )
        if semblable is not None:
            raise HTTPException(status_code=409, detail={
                "code": "DOUBLON_POSSIBLE",
                "message": f"Un patient {semblable.prenom} {semblable.nom} né le "
                           f"{semblable.date_naissance} existe déjà ({semblable.num_dossier}). "
                           "Confirmez explicitement s'il s'agit bien d'une autre personne.",
                "patient": patient_out(semblable),
                "confirmation_requise": True,
            })
    count = db.query(Patient).count()
    while True:
        count += 1
        num = f"PAT-{datetime.now().year}-{count:04d}"
        if not db.query(Patient).filter(Patient.num_dossier == num).first():
            break
    patient = Patient(num_dossier=num, **valeurs)
    db.add(patient)
    db.commit()
    db.refresh(patient)
    audit(db, user, "PATIENT_CREE", f"Dossier {patient.num_dossier}",
          patient_id=patient.id, request=request)
    return {"patient": patient_out(patient)}


@app.get("/api/patients/{patient_id}")
def get_patient(patient_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient introuvable")
    audit(db, user, "CONSULTATION_PATIENT", f"Dossier {patient.num_dossier}",
          patient_id=patient.id, request=request)
    docs = sorted(
        patient.documents,
        key=lambda d: (d.statut == "VALIDE", PRIORITE_RANG.get(d.priorite, 2), d.id),
    )
    return {"patient": patient_out(patient),
            "documents": [document_out(d) for d in docs]}


@app.patch("/api/patients/{patient_id}")
def patch_patient(patient_id: int, payload: PatientIn, request: Request,
                  db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient introuvable")
    valeurs = _patient_valide(payload)
    if valeurs["cin"]:
        autre = (
            db.query(Patient)
            .filter(Patient.cin == valeurs["cin"], Patient.id != patient.id)
            .first()
        )
        if autre is not None:
            raise HTTPException(status_code=409, detail={
                "code": "CIN_DOUBLON",
                "message": f"CIN déjà enregistrée pour {autre.prenom} {autre.nom} "
                           f"({autre.num_dossier}).",
                "patient": patient_out(autre),
            })
    for cle, valeur in valeurs.items():
        setattr(patient, cle, valeur)
    db.flush()
    for document in patient.documents:  # le nom/prénom/CIN indexés en FTS changent
        indexer_document(db, document)
    db.commit()
    db.refresh(patient)
    audit(db, user, "PATIENT_MODIFIE", f"Dossier {patient.num_dossier}",
          patient_id=patient.id, request=request)
    return {"patient": patient_out(patient)}


@app.get("/api/patients/{patient_id}/export")
def export_patient(patient_id: int, request: Request,
                   db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    """Dossier patient complet : fiche JSON + originaux, en ZIP."""
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient introuvable")
    tampon = io.BytesIO()
    fiche = {
        "systeme": "MedDoc AI — Export dossier patient",
        "exporte_le": datetime.now(UTC).isoformat(),
        "exporte_par": user.nom_complet,
        "patient": patient_out(patient),
        "documents": [document_out(d, detail=True) for d in patient.documents],
        "note": "Données de santé : conserver et transmettre selon les règles "
                "de la clinique (loi 09-08, accès nominatifs).",
    }
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "fiche-patient.json",
            json.dumps(fiche, ensure_ascii=False, indent=2),
        )
        for document in patient.documents:
            chemin = UPLOAD_DIR / Path(document.fichier_stocke).name
            if chemin.is_file():
                nom = f"{document.code}-{Path(document.fichier_nom_original).name}"
                try:
                    contenu = lire_fichier(chemin)
                except ErreurChiffrement as exc:
                    raise HTTPException(status_code=500, detail=str(exc)) from exc
                archive.writestr(f"originaux/{nom}", contenu)
    audit(db, user, "EXPORT_DOSSIER_PATIENT",
          f"Dossier {patient.num_dossier} ({len(patient.documents)} documents)",
          patient_id=patient.id, request=request)
    return Response(
        content=tampon.getvalue(), media_type="application/zip",
        headers={"Content-Disposition":
                 f'attachment; filename="dossier-{patient.num_dossier}.zip"'},
    )


@app.get("/api/users/assignables")
def assignables(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Utilisateurs actifs pouvant recevoir un document à valider."""
    users = (
        db.query(User).filter(User.actif == 1)
        .order_by(User.role, User.nom_complet).all()
    )
    return {"users": [
        {"id": u.id, "nom_complet": u.nom_complet, "role": u.role} for u in users
    ]}


# ---------------------------------------------------------------- documents
def _valider_metadonnees(service, priorite, source, type_document):
    try:
        return (
            valider_choix(service, SERVICES, "Service", "Autre"),
            valider_choix(priorite, list(PRIORITE_RANG), "Priorité", "Normale"),
            valider_choix(source, SOURCES, "Source", "Import fichier"),
            valider_choix(type_document, TYPES_DOCUMENT, "Type de document", "Autre")
            if type_document else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _attribuer_code(db: Session, document: Document) -> None:
    """Code lisible unique (DOC-xxxx), sans collision avec les documents de démo."""
    db.flush()
    numero = 2045 + document.id
    while db.query(Document).filter(
        Document.code == f"DOC-{numero}", Document.id != document.id
    ).first():
        numero += 1
    document.code = f"DOC-{numero}"


async def _stocker_document(file: UploadFile, patient, user: User, db: Session,
                            service: str, priorite: str, source: str,
                            type_document: str | None, assigned_to: int | None,
                            date_document: str | None, differe: bool = False,
                            ) -> tuple[Document, BackgroundJob | None]:
    """Valide, stocke et extrait un fichier. Lève HTTPException si refusé.

    ``differe=True`` : le fichier est stocké chiffré et une tâche EXTRACTION est
    mise en file (document au statut IMPORTE) ; le worker complète les champs.
    """
    original = Path(file.filename or "document").name
    extension = Path(original).suffix.lower()
    if extension not in ALLOWED or extension == ".svg":
        raise HTTPException(
            status_code=400,
            detail=f"{original} : format refusé, {FORMATS_ACCEPTES} seulement",
        )
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413, detail=f"{original} : fichier trop lourd, 25 Mo maximum"
        )
    if not content:
        raise HTTPException(status_code=400, detail=f"{original} : fichier vide")
    mime = ALLOWED[extension][0]
    if not _signature_valide(extension, content):
        raise HTTPException(
            status_code=400,
            detail=f"{original} : signature binaire invalide pour cette extension",
        )
    empreinte = hashlib.sha256(content).hexdigest()
    if patient is not None:
        doublon = (
            db.query(Document)
            .filter(Document.patient_id == patient.id, Document.sha256 == empreinte)
            .first()
        )
        if doublon is not None:
            raise HTTPException(status_code=409, detail={
                "code": "FICHIER_DOUBLON",
                "message": f"Ce fichier exact est déjà stocké pour ce patient : "
                           f"{doublon.code} ({doublon.fichier_nom_original}, "
                           f"statut {doublon.statut}). Import annulé pour éviter le doublon.",
                "document": document_out(doublon),
                "sha256": empreinte,
            })

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stored_name = f"{secrets.token_hex(16)}{extension}"
    stored_path = UPLOAD_DIR / stored_name
    ecrire_fichier(stored_path, content)  # chiffré si MEDDOC_ENCRYPTION_KEY est définie
    try:
        document = Document(
            code=f"DOC-TEMP-{secrets.token_hex(4)}",
            patient_id=patient.id if patient else None,
            uploaded_by=user.id,
            fichier_nom_original=original, fichier_stocke=stored_name,
            mime_type=mime, taille_octets=len(content),
            titre="", categorie=type_document or "Autre", langue="FR",
            statut="IMPORTE", texte_brut_ocr="", resume="",
            date_document=(date_document or "").strip() or None,
            confiance_globale=0.0,
            note_extraction="Extraction OCR en file d'attente" if differe else "",
            service=service, type_document=type_document or "Autre",
            priorite=priorite, assigned_to=assigned_to, source=source,
            sha256=empreinte,
        )
        db.add(document)
        db.flush()
        _attribuer_code(db, document)
        if differe:
            job = enqueue_job(
                db, "EXTRACTION",
                {"document_id": document.id, "type_document": type_document,
                 "date_document": date_document, "user_id": user.id},
                document_id=document.id, user_id=user.id, commit=False,
            )
            db.commit()
            db.refresh(document)
            db.refresh(job)
            return document, job
        # Le fichier stocké est chiffré : extraction sur le contenu en clair.
        extraction, analysis = extraire_et_analyser(content, extension, original)
        appliquer_analyse(db, document, extraction, analysis,
                          categorie_forcee=type_document, date_document=date_document)
        db.commit()
    except Exception:
        db.rollback()
        stored_path.unlink(missing_ok=True)
        raise
    db.refresh(document)
    return document, None


def _patient_et_assigne(db: Session, patient_id, assigned_to):
    patient = None
    if patient_id:
        patient = db.get(Patient, patient_id)
        if patient is None:
            raise HTTPException(status_code=404, detail="Patient introuvable")
    if assigned_to:
        assigne = db.get(User, assigned_to)
        if assigne is None or not assigne.actif:
            raise HTTPException(
                status_code=400, detail="Utilisateur assigné introuvable ou désactivé"
            )
    return patient


@app.post("/api/documents/upload", status_code=201)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    patient_id: int | None = Form(default=None),
    service: str = Form(default="Autre"),
    priorite: str = Form(default="Normale"),
    source: str = Form(default="Import fichier"),
    type_document: str | None = Form(default=None),
    assigned_to: int | None = Form(default=None),
    date_document: str | None = Form(default=None),
    differe: bool = Form(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Import d'un document. ``differe=1`` : OCR mis en file de tâches (statut IMPORTE)."""
    service, priorite, source, type_document = _valider_metadonnees(
        service, priorite, source, type_document
    )
    patient = _patient_et_assigne(db, patient_id, assigned_to)
    document, job = await _stocker_document(
        file, patient, user, db, service, priorite, source, type_document,
        assigned_to, date_document, differe=differe,
    )
    audit(db, user, "IMPORT",
          f"{document.code} • {service} • priorité {priorite} • {source}"
          + (" • extraction différée" if job else ""),
          document_id=document.id, patient_id=document.patient_id, request=request)
    resultat = {"document": document_out(document, detail=True)}
    if job is not None:
        resultat["job"] = job_out(job)
    return resultat


@app.post("/api/documents/upload-batch")
async def upload_batch(
    request: Request,
    files: list[UploadFile] = File(...),
    patient_id: int | None = Form(default=None),
    service: str = Form(default="Autre"),
    priorite: str = Form(default="Normale"),
    source: str = Form(default="Import fichier"),
    type_document: str | None = Form(default=None),
    assigned_to: int | None = Form(default=None),
    date_document: str | None = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Import en lot : un résultat par fichier, jamais d'échec global silencieux."""
    if not files:
        raise HTTPException(status_code=400, detail="Aucun fichier sélectionné")
    if len(files) > MAX_BATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Trop de fichiers : {MAX_BATCH_FILES} maximum par lot",
        )
    service, priorite, source, type_document = _valider_metadonnees(
        service, priorite, source, type_document
    )
    patient = _patient_et_assigne(db, patient_id, assigned_to)
    resultats = []
    for file in files:
        nom = Path(file.filename or "document").name
        try:
            document, _job = await _stocker_document(
                file, patient, user, db, service, priorite, source,
                type_document, assigned_to, date_document,
            )
            audit(db, user, "IMPORT_LOT",
                  f"{document.code} • {service} • priorité {priorite}",
                  document_id=document.id, patient_id=document.patient_id,
                  request=request)
            resultats.append({
                "fichier": nom, "statut": "importe",
                "document": document_out(document),
            })
        except HTTPException as exc:
            detail = exc.detail
            resultats.append({
                "fichier": nom,
                "statut": "doublon" if exc.status_code == 409 else "erreur",
                "code_http": exc.status_code,
                "message": detail.get("message") if isinstance(detail, dict) else detail,
                "document_existant": detail.get("document") if isinstance(detail, dict) else None,
            })
    return {
        "resultats": resultats,
        "importes": sum(1 for r in resultats if r["statut"] == "importe"),
        "doublons": sum(1 for r in resultats if r["statut"] == "doublon"),
        "erreurs": sum(1 for r in resultats if r["statut"] == "erreur"),
    }


@app.get("/api/documents/search")
def search_documents(q: str = "", statut: str = "", langue: str = "",
                     categorie: str = "", service: str = "", priorite: str = "",
                     assigned_to: int | None = None, tri: str = "file",
                     page: int = 1, par_page: int = 0,
                     db: Session = Depends(get_db),
                     user: User = Depends(current_user)):
    query = db.query(Document).outerjoin(Patient).outerjoin(ExtractedField)
    if q.strip():
        terme = q.strip()
        like = f"%{terme}%"
        chiffres = re.sub(r"\D", "", terme)
        # Identification structurée (code, patient, CIN, téléphone, affiliation).
        conditions = [
            Document.code.ilike(like),
            Document.categorie.ilike(like),
            Document.service.ilike(like),
            Document.fichier_nom_original.ilike(like),
            Patient.nom.ilike(like),
            Patient.prenom.ilike(like),
            Patient.num_dossier.ilike(like),
            Patient.cin.ilike(like),
            Patient.telephone.ilike(like),
            Patient.num_affiliation.ilike(like),
        ]
        if chiffres:
            conditions.append(Patient.telephone.ilike(f"%{chiffres[-9:]}%"))
        # Plein texte : FTS5 (SQLite) ou tsvector/GIN (PostgreSQL).
        ids_fts = rechercher_ids(db, terme)
        if ids_fts is not None:
            if ids_fts:
                conditions.append(Document.id.in_(ids_fts))
        else:
            # Repli LIKE si le moteur plein texte n'est pas disponible.
            conditions += [
                Document.texte_brut_ocr.ilike(like),
                Document.resume.ilike(like),
                Document.titre.ilike(like),
                ExtractedField.valeur_ia.ilike(like),
                ExtractedField.valeur_validee.ilike(like),
            ]
        query = query.filter(or_(*conditions))
    if statut:
        query = query.filter(Document.statut == statut)
    if langue:
        query = query.filter(Document.langue == langue)
    if categorie:
        query = query.filter(Document.categorie == categorie)
    if service:
        query = query.filter(Document.service == service)
    if priorite:
        query = query.filter(Document.priorite == priorite)
    if assigned_to is not None:
        query = query.filter(Document.assigned_to == assigned_to)
    documents = query.distinct().all()
    if tri == "recent":
        documents.sort(key=lambda d: d.id, reverse=True)
    else:
        # File de travail clinique : en attente d'abord, priorité, puis ancienneté.
        documents.sort(key=lambda d: (
            d.statut == "VALIDE",
            PRIORITE_RANG.get(d.priorite, 2),
            d.created_at or datetime.max.replace(tzinfo=UTC),
            d.id,
        ))
    total = len(documents)
    page = max(1, page)
    par_page = max(0, min(par_page, 500))
    if par_page:
        documents = documents[(page - 1) * par_page: page * par_page]
    return {
        "documents": [document_out(d) for d in documents], "total": total,
        "page": page, "par_page": par_page or total,
        "pages": (total + par_page - 1) // par_page if par_page and total else (1 if total else 0),
    }


def _get_document(db: Session, document_id: int) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document introuvable")
    return document


@app.get("/api/documents/{document_id}")
def get_document(document_id: int, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    document = _get_document(db, document_id)
    audit(db, user, "CONSULTATION", f"Ouverture {document.code}",
          document_id=document.id, patient_id=document.patient_id, request=request)
    return {"document": document_out(document, detail=True)}


@app.get("/api/documents/{document_id}/file")
def document_file(document_id: int, request: Request, preview: int = 0,
                  db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    document = _get_document(db, document_id)
    path = UPLOAD_DIR / Path(document.fichier_stocke).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Fichier original absent du stockage")
    audit(db, user, "APERCU_ORIGINAL" if preview else "TELECHARGEMENT_ORIGINAL",
          f"Original {document.code}",
          document_id=document.id, patient_id=document.patient_id, request=request)
    try:
        contenu = lire_fichier(path)  # déchiffre au repos si nécessaire
    except ErreurChiffrement as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if preview and document.mime_type in ("image/tiff", "image/bmp"):
        try:
            from PIL import Image, ImageOps
            buffer = io.BytesIO()
            with Image.open(io.BytesIO(contenu)) as image:
                ImageOps.exif_transpose(image).convert("RGB").save(buffer, "PNG")
            return Response(buffer.getvalue(), media_type="image/png")
        except Exception:
            pass  # repli honnête : servir l'original tel quel
    nom = Path(document.fichier_nom_original).name.replace('"', "")
    disposition = "inline" if preview else "attachment"
    return Response(content=contenu, media_type=document.mime_type, headers={
        "Content-Disposition": f'{disposition}; filename="{nom}"',
    })


@app.put("/api/documents/{document_id}/validate")
def validate_document(document_id: int, payload: ValidateIn, request: Request,
                      db: Session = Depends(get_db),
                      user: User = Depends(current_user)):
    document = _get_document(db, document_id)
    if document.statut == "VALIDE":
        raise HTTPException(status_code=409, detail="Document déjà validé (VALIDÉ SQL)")
    if not payload.confirmation:
        raise HTTPException(
            status_code=400,
            detail="Confirmation humaine obligatoire : cochez la case de vérification",
        )
    submitted = {c.id: c for c in payload.champs}
    now = datetime.now(UTC)
    for champ in document.fields:
        entry = submitted.get(champ.id)
        if entry is None or not entry.paraphe:
            raise HTTPException(
                status_code=400,
                detail=f"Champ non paraphé : {champ.libelle} — paraphe obligatoire avant SQL",
            )
        if not entry.valeur_validee.strip():
            raise HTTPException(
                status_code=400, detail=f"Valeur validée vide : {champ.libelle}"
            )
    for champ in document.fields:
        entry = submitted[champ.id]
        new_value = entry.valeur_validee.strip()
        if new_value != champ.valeur_ia:
            db.add(CorrectionLog(
                document_id=document.id, field_id=champ.id, auteur_id=user.id,
                nom_champ=champ.nom_champ, ancienne_valeur=champ.valeur_ia,
                nouvelle_valeur=new_value, action="RECTIFICATION",
            ))
        champ.valeur_validee = new_value
        champ.paraphe_at = now
        champ.paraphe_by = user.id
    document.statut = "VALIDE"
    document.validated_by = user.id
    document.validated_at = now
    db.add(CorrectionLog(
        document_id=document.id, auteur_id=user.id, nom_champ="statut",
        ancienne_valeur="EXTRAIT_IA", nouvelle_valeur="VALIDÉ SQL",
        action="VALIDATION",
    ))
    db.flush()
    indexer_document(db, document)  # valeurs validées indexées pour la recherche
    db.commit()
    db.refresh(document)
    audit(db, user, "VALIDATION", f"{document.code} VALIDÉ SQL",
          document_id=document.id, patient_id=document.patient_id, request=request)
    return {"document": document_out(document, detail=True)}


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    document = _get_document(db, document_id)
    if document.statut == "VALIDE":
        raise HTTPException(
            status_code=403,
            detail="Suppression interdite : document validé, traçabilité médico-légale",
        )
    if user.role != "admin" and document.uploaded_by not in (None, user.id):
        raise HTTPException(status_code=403, detail="Seul l'auteur ou un admin peut supprimer ce brouillon")
    path = UPLOAD_DIR / Path(document.fichier_stocke).name
    code, patient_id = document.code, document.patient_id
    fichiers_pdf = [PDF_DIR / Path(p.fichier_stocke).name for p in document.pdfs]
    # Détache les références d'audit/tâches (FK PostgreSQL) tout en gardant
    # l'historique ; le détail des entrées d'audit conserve le code supprimé.
    db.query(AuditLog).filter(AuditLog.document_id == document.id).update(
        {AuditLog.document_id: None}, synchronize_session=False
    )
    reseeller_chaine(db)  # la chaîne d'audit reste valide après détachement
    db.query(BackgroundJob).filter(BackgroundJob.document_id == document.id).update(
        {BackgroundJob.document_id: None}, synchronize_session=False
    )
    supprimer_index_document(db, document.id)
    db.delete(document)
    db.commit()
    audit(db, user, "SUPPRESSION_BROUILLON", f"Brouillon {code} supprimé",
          patient_id=patient_id, request=request)
    for fichier in [path, *fichiers_pdf]:
        try:
            fichier.unlink(missing_ok=True)
        except OSError:
            pass
    return {"ok": True}


@app.post("/api/documents/{document_id}/pdf")
def pdf_document(document_id: int, payload: PdfIn, request: Request,
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    """PDF professionnel (champs validés/paraphés) ; stocké chiffré au repos.

    Par défaut renvoie les octets du PDF (compatibilité front). Avec
    ``differe=true``, une tâche GENERATION_PDF est mise en file et la route
    répond 202 ; le PDF se récupère ensuite via GET /api/documents/{id}/pdf.
    """
    document = _get_document(db, document_id)
    if document.statut != "VALIDE":
        raise HTTPException(
            status_code=400,
            detail="PDF disponible uniquement après la validation du document",
        )
    champs_valides = champs_valides_pdf(document)
    if not champs_valides:
        raise HTTPException(status_code=400, detail="Aucun champ validé à imprimer")
    if payload.differe:
        job = enqueue_job(
            db, "GENERATION_PDF",
            {"document_id": document.id, "paraphe": payload.paraphe, "user_id": user.id},
            document_id=document.id, user_id=user.id,
        )
        return JSONResponse({"job": job_out(job)}, status_code=202)
    try:
        _pdf, contenu = generer_et_stocker_pdf(
            db, document, payload.paraphe, user, request=request,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(content=contenu, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{document.code}-fiche-clinique.pdf"'
    })


@app.get("/api/documents/{document_id}/pdf")
def telecharger_pdf(document_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    """Renvoie le dernier PDF généré et stocké pour ce document."""
    document = _get_document(db, document_id)
    pdf = (
        db.query(GeneratedPdf).filter(GeneratedPdf.document_id == document.id)
        .order_by(GeneratedPdf.id.desc()).first()
    )
    if pdf is None:
        raise HTTPException(status_code=404, detail="Aucun PDF généré pour ce document")
    chemin = PDF_DIR / Path(pdf.fichier_stocke).name
    if not chemin.is_file():
        raise HTTPException(status_code=404, detail="PDF stocké absent du disque")
    try:
        contenu = lire_fichier(chemin)
    except ErreurChiffrement as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    audit(db, user, "TELECHARGEMENT_PDF", f"Fiche PDF {document.code}",
          document_id=document.id, patient_id=document.patient_id, request=request)
    return Response(content=contenu, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{document.code}-fiche-clinique.pdf"'
    })


@app.get("/api/documents/{document_id}/export")
def export_document(document_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    document = _get_document(db, document_id)
    payload = {
        "resourceType": "DocumentReference",
        "systeme": "MedDoc AI — Export JSON SIH (HL7/FHIR)",
        "code": document.code, "titre": document.titre,
        "categorie": document.categorie, "langue": document.langue,
        "statut": document.statut, "date_document": document.date_document,
        "patient": patient_out(document.patient) if document.patient else None,
        "confiance_globale": document.confiance_globale,
        "resume": document.resume,
        "champs": [field_out(f) for f in document.fields],
        "journal_correction_logs": [log_out(log) for log in document.logs],
    }
    audit(db, user, "EXPORT_JSON", f"Export SIH {document.code}",
          document_id=document.id, patient_id=document.patient_id, request=request)
    return JSONResponse(payload, headers={
        "Content-Disposition": f'attachment; filename="{document.code}-export-sih.json"'
    })


# ---------------------------------------------------------------- stats
@app.get("/api/stats")
def stats(db: Session = Depends(get_db), user: User = Depends(current_user)):
    documents = db.query(Document).all()
    total = len(documents)
    valides = [d for d in documents if d.statut == "VALIDE"]
    attente = [d for d in documents if d.statut != "VALIDE"]
    docs_arabes = sum(1 for d in documents if d.langue in ("AR", "FR_AR"))
    precision = (
        round(sum(d.confiance_globale for d in documents) / total, 1) if total else 0.0
    )
    now = datetime.now(UTC)
    today = now.date()

    def _aware(value):
        if value is None:
            return None
        return value if value.tzinfo else value.replace(tzinfo=UTC)

    valides_aujourdhui = sum(
        1 for d in valides if d.validated_at and _aware(d.validated_at).date() == today
    )
    docs_aujourdhui = [
        d for d in documents if _aware(d.created_at) and _aware(d.created_at).date() == today
    ]
    controles_aujourdhui = sum(1 for d in docs_aujourdhui if d.statut == "VALIDE")
    par_priorite = {p: sum(1 for d in attente if d.priorite == p)
                    for p in ("Critique", "Urgente", "Normale")}
    par_service = {}
    for d in attente:
        par_service[d.service or "Autre"] = par_service.get(d.service or "Autre", 0) + 1

    # Scans par jour (7 derniers jours, jours sans scan inclus à 0) pour la courbe.
    scans_par_jour = []
    for decalage in range(6, -1, -1):
        jour = today - timedelta(days=decalage)
        scans_par_jour.append({
            "date": jour.isoformat(),
            "label": jour.strftime("%d/%m"),
            "count": sum(
                1 for d in documents
                if _aware(d.created_at) and _aware(d.created_at).date() == jour
            ),
        })

    # Histogramme par type : priorités + services demandés (tous documents).
    histo_priorite = {p: sum(1 for d in documents if d.priorite == p)
                      for p in ("Critique", "Urgente", "Normale")}
    histo_service = {}
    for d in documents:
        cle = d.service or "Autre"
        histo_service[cle] = histo_service.get(cle, 0) + 1
    histogramme_types = {
        **histo_priorite,
        "Laboratoire": histo_service.get("Laboratoire", 0),
        "Consultation": histo_service.get("Consultation", 0),
        "Urgences": histo_service.get("Urgences", 0),
    }
    par_statut = {}
    for d in documents:
        par_statut[d.statut] = par_statut.get(d.statut, 0) + 1

    def _periode(jours):
        seuil = now - timedelta(days=jours)
        recents = [d for d in documents if _aware(d.created_at) and _aware(d.created_at) >= seuil]
        return {
            "importes": len(recents),
            "valides": sum(1 for d in recents if d.statut == "VALIDE"),
            "en_attente": sum(1 for d in recents if d.statut != "VALIDE"),
        }

    durees = []
    for d in valides:
        if d.created_at and d.validated_at:
            durees.append((_aware(d.validated_at) - _aware(d.created_at)).total_seconds())
    temps_moyen_heures = round(sum(durees) / len(durees) / 3600, 2) if durees else None

    # Agrégats SQL : on ne charge plus tous les champs en mémoire.
    total_champs = db.query(func.count(ExtractedField.id)).scalar() or 0
    nb_champs_valides = (
        db.query(func.count(ExtractedField.id))
        .filter(ExtractedField.paraphe_at.isnot(None)).scalar() or 0
    )
    nb_rectifies = (
        db.query(func.count(ExtractedField.id))
        .filter(ExtractedField.paraphe_at.isnot(None),
                ExtractedField.valeur_validee != ExtractedField.valeur_ia)
        .scalar() or 0
    )
    taux_rectification = (
        round(100 * nb_rectifies / nb_champs_valides, 1) if nb_champs_valides else 0.0
    )
    alertes = []
    for d in attente:
        for alerte in alertes_critiques(d.fields):
            alertes.append({"document_id": d.id, "code": d.code,
                            "priorite": d.priorite, "service": d.service, **alerte})
    alertes.sort(key=lambda a: PRIORITE_RANG.get(a["priorite"], 2))

    return {
        "total_documents": total, "fiches_validees": len(valides),
        "en_attente": len(attente), "docs_arabes": docs_arabes,
        "precision_moyenne": precision,
        "patients": db.query(Patient).count(),
        "quota_jour": {
            "scannes": len(docs_aujourdhui),
            "controles": controles_aujourdhui,
            "en_attente": len(docs_aujourdhui) - controles_aujourdhui,
            "valides": valides_aujourdhui,
        },
        "scans_par_jour": scans_par_jour,
        "histogramme_types": histogramme_types,
        "champs": {
            "total": total_champs,
            "ia_vrais": nb_champs_valides - nb_rectifies,
            "ia_faux": nb_rectifies,
        },
        "par_priorite": par_priorite,
        "par_service": par_service,
        "par_statut": par_statut,
        "periodes": {"7_jours": _periode(7), "30_jours": _periode(30)},
        "temps_moyen_validation_heures": temps_moyen_heures,
        "taux_rectification": taux_rectification,
        "champs_rectifies": nb_rectifies,
        "champs_valides": nb_champs_valides,
        "utilisateurs_actifs": db.query(User).filter(User.actif == 1).count(),
        "alertes_critiques": alertes[:20],
        "nb_alertes_critiques": len(alertes),
        "note_alertes": "Valeurs hors plage critique définie, à revérifier sur "
                        "l'original. Ce n'est pas un diagnostic.",
    }


# ---------------------------------------------------------------- admin
@app.get("/api/admin/users")
def admin_users(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return {"users": [user_out(u) for u in db.query(User).order_by(User.id).all()]}


@app.patch("/api/admin/users/{user_id}")
def admin_patch_user(user_id: int, payload: UserPatchIn, request: Request,
                     db: Session = Depends(get_db),
                     admin: User = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")
    changements = []
    if payload.role is not None:
        if payload.role not in ("secretaire", "medecin", "admin"):
            raise HTTPException(status_code=400, detail="Rôle invalide")
        if payload.role != user.role:
            changements.append(f"rôle {user.role} -> {payload.role}")
            user.role = payload.role
            user.token_version = int(user.token_version or 0) + 1
    if payload.actif is not None:
        if user.id == admin.id and not payload.actif:
            raise HTTPException(status_code=400, detail="Impossible de désactiver son propre compte admin")
        nouvel_etat = 1 if payload.actif else 0
        if nouvel_etat != user.actif:
            changements.append("réactivation" if nouvel_etat else "désactivation immédiate")
            user.actif = nouvel_etat
            # Révocation immédiate de toutes les sessions existantes.
            user.token_version = int(user.token_version or 0) + 1
            if nouvel_etat:
                user.locked_until = None
                user.failed_login_attempts = 0
    fournis = payload.model_fields_set
    if "telephone" in fournis:
        valeur = (payload.telephone or "").strip() or None
        if valeur != user.telephone:
            changements.append("téléphone")
            user.telephone = valeur
    if "specialite" in fournis:
        valeur = (payload.specialite or "").strip() or None
        if valeur != user.specialite:
            changements.append("spécialité")
            user.specialite = valeur
    if "cabinet_id" in fournis:
        if payload.cabinet_id is not None and db.get(Cabinet, payload.cabinet_id) is None:
            raise HTTPException(status_code=400, detail="Cabinet introuvable")
        if payload.cabinet_id != user.cabinet_id:
            changements.append("cabinet")
            user.cabinet_id = payload.cabinet_id
    db.commit()
    db.refresh(user)
    if changements:
        audit(db, admin, "ADMIN_UTILISATEUR",
              f"{user.email} : {', '.join(changements)}", request=request)
    return {"user": user_out(user)}


@app.post("/api/admin/users/{user_id}/reset-password")
def admin_reset_password(user_id: int, payload: PasswordResetIn, request: Request,
                         db: Session = Depends(get_db),
                         admin: User = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")
    validate_password_policy(payload.nouveau_mot_de_passe)
    user.password_hash = hash_password(payload.nouveau_mot_de_passe)
    user.token_version = int(user.token_version or 0) + 1
    user.locked_until = None
    user.failed_login_attempts = 0
    db.commit()
    audit(db, admin, "ADMIN_RESET_MOT_DE_PASSE",
          f"Réinitialisation pour {user.email}", request=request)
    return {"ok": True, "user": user_out(user)}


@app.get("/api/admin/logs")
def admin_logs(page: int = 1, par_page: int = 0, db: Session = Depends(get_db),
               admin: User = Depends(require_admin)):
    query = db.query(CorrectionLog).order_by(CorrectionLog.id.desc())
    total = query.count()
    page = max(1, page)
    par_page = max(0, min(par_page, 500))
    if par_page:
        logs = query.offset((page - 1) * par_page).limit(par_page).all()
    else:
        logs = query.limit(200).all()
    out = []
    for log in logs:
        entry = log_out(log)
        entry["document_code"] = log.document.code if log.document else None
        out.append(entry)
    return {
        "logs": out, "total": total, "page": page,
        "par_page": par_page or len(out),
        "pages": (total + par_page - 1) // par_page if par_page and total else (1 if total else 0),
    }


@app.get("/api/admin/audit-logs")
def admin_audit_logs(action: str = "", limite: int = 200, page: int = 1,
                     par_page: int = 0, db: Session = Depends(get_db),
                     admin: User = Depends(require_admin)):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    total = query.count()
    page = max(1, page)
    par_page = max(0, min(par_page, 500))
    if par_page:
        entries = (
            query.order_by(AuditLog.id.desc())
            .offset((page - 1) * par_page).limit(par_page).all()
        )
    else:
        entries = query.order_by(AuditLog.id.desc()).limit(min(max(limite, 1), 500)).all()
    return {
        "logs": [audit_out(e) for e in entries], "total": total, "page": page,
        "par_page": par_page or len(entries),
        "pages": (total + par_page - 1) // par_page if par_page and total else (1 if total else 0),
    }


@app.get("/api/admin/audit-logs/verification")
def admin_audit_verification(request: Request, db: Session = Depends(get_db),
                             admin: User = Depends(require_admin)):
    """Vérifie l'intégrité de la chaîne de hachage du journal d'audit."""
    resultat = verifier_chaine_audit(db)
    audit(db, admin, "VERIFICATION_AUDIT",
          "Chaîne intègre" if resultat["valide"]
          else f"Chaîne rompue à l'entrée #{resultat['premier_invalide']}",
          request=request)
    return resultat


# ---------------------------------------------------------------- file de tâches
@app.get("/api/jobs")
def list_jobs(document_id: int | None = None, statut: str = "", limite: int = 50,
              db: Session = Depends(get_db), user: User = Depends(current_user)):
    query = db.query(BackgroundJob)
    if document_id is not None:
        query = query.filter(BackgroundJob.document_id == document_id)
    if statut:
        query = query.filter(BackgroundJob.statut == statut)
    jobs = (
        query.order_by(BackgroundJob.id.desc())
        .limit(min(max(limite, 1), 200)).all()
    )
    return {"jobs": [job_out(j) for j in jobs], "total": len(jobs)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db),
            user: User = Depends(current_user)):
    job = db.get(BackgroundJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Tâche introuvable")
    return {"job": job_out(job)}


# ---------------------------------------------------------------- front
@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.exception_handler(404)
async def not_found(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Ressource introuvable"}, status_code=404)
    return FileResponse(STATIC_DIR / "index.html")
