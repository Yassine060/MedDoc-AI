"""File de tâches persistante (table background_jobs) + worker en processus.

Aucune dépendance externe (pas de Redis/Celery) : les tâches sont stockées en
base, reprises après redémarrage, avec nombre de tentatives, backoff simple
et message d'erreur. Le worker tourne dans un thread du processus API
(démarré par le lifespan FastAPI) ; ``python -m scripts.tasks`` permet aussi
de lancer un worker dédié. Les tests pilotent la file via ``traiter_tous``.
"""
import json
import logging
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from . import config
from .models import BackgroundJob

logger = logging.getLogger("meddoc")

EN_ATTENTE = "EN_ATTENTE"
EN_COURS = "EN_COURS"
TERMINE = "TERMINE"
ECHEC = "ECHEC"

_worker: "TaskWorker | None" = None


def _utc_naif() -> datetime:
    """Horodatage UTC naïf, comparable en SQLite comme en PostgreSQL."""
    return datetime.now(UTC).replace(tzinfo=None)


def job_out(job: BackgroundJob) -> dict:
    def _charge(valeur):
        if not valeur:
            return None
        try:
            return json.loads(valeur)
        except (TypeError, ValueError):
            return None

    return {
        "id": job.id, "type": job.type, "statut": job.statut,
        "document_id": job.document_id, "cree_par": job.cree_par,
        "tentatives": job.tentatives, "max_tentatives": job.max_tentatives,
        "derniere_erreur": job.derniere_erreur,
        "resultat": _charge(job.resultat_json),
        "planifie_at": job.planifie_at.isoformat() if job.planifie_at else None,
        "debut_at": job.debut_at.isoformat() if job.debut_at else None,
        "fin_at": job.fin_at.isoformat() if job.fin_at else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
    }


def enqueue_job(
    db: Session, type_job: str, payload: dict, document_id: int | None = None,
    user_id: int | None = None, max_tentatives: int | None = None, commit: bool = True,
) -> BackgroundJob:
    maintenant = _utc_naif()
    job = BackgroundJob(
        type=type_job, statut=EN_ATTENTE,
        payload_json=json.dumps(payload or {}, ensure_ascii=False),
        document_id=document_id, cree_par=user_id,
        tentatives=0,
        max_tentatives=max_tentatives or config.TASK_MAX_ATTEMPTS,
        planifie_at=maintenant,
    )
    db.add(job)
    if commit:
        db.commit()
        db.refresh(job)
    else:
        db.flush()
    return job


def _executer(db: Session, job: BackgroundJob) -> dict:
    payload = json.loads(job.payload_json or "{}")
    if job.type == "EXTRACTION":
        from .traitements import executer_extraction

        return executer_extraction(db, payload)
    if job.type == "GENERATION_PDF":
        from .traitements import executer_generation_pdf

        return executer_generation_pdf(db, payload)
    raise ValueError(f"Type de tâche inconnu : {job.type}")


def traiter_prochain(db: Session) -> BackgroundJob | None:
    """Prend la prochaine tâche due, l'exécute et met à jour son statut."""
    maintenant = _utc_naif()
    job = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.statut == EN_ATTENTE,
                BackgroundJob.planifie_at <= maintenant)
        .order_by(BackgroundJob.id.asc())
        .first()
    )
    if job is None:
        return None
    job_id = job.id
    job.statut = EN_COURS
    job.tentatives = int(job.tentatives or 0) + 1
    job.debut_at = maintenant
    job.derniere_erreur = None
    db.commit()
    try:
        resultat = _executer(db, job)
        job = db.get(BackgroundJob, job_id)
        job.statut = TERMINE
        job.resultat_json = json.dumps(resultat or {}, ensure_ascii=False)
        job.fin_at = _utc_naif()
        db.commit()
    except Exception as exc:  # la tâche échoue proprement, jamais le worker
        db.rollback()
        logger.exception("Échec de la tâche #%s (%s)", job_id, type(exc).__name__)
        job = db.get(BackgroundJob, job_id)
        if job is None:
            return None
        job.derniere_erreur = f"{type(exc).__name__}: {exc}"[:1000]
        if int(job.tentatives or 0) >= int(job.max_tentatives or 1):
            job.statut = ECHEC
            job.fin_at = _utc_naif()
        else:
            job.statut = EN_ATTENTE
            job.planifie_at = _utc_naif() + timedelta(seconds=30 * int(job.tentatives or 1))
        db.commit()
    return job


def traiter_tous(db: Session, limite: int = 20) -> int:
    """Traite les tâches dues (utile pour les tests et le CLI --une-fois)."""
    traitees = 0
    while traitees < limite:
        job = traiter_prochain(db)
        if job is None:
            break
        traitees += 1
    return traitees


class TaskWorker(threading.Thread):
    def __init__(self, intervalle: float = 1.0):
        super().__init__(name="meddoc-tasks", daemon=True)
        self.intervalle = max(0.1, intervalle)
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def run(self):  # pragma: no cover - thread de fond
        from .database import SessionLocal

        while not self._stop_event.is_set():
            traitee = False
            try:
                db = SessionLocal()
                try:
                    traitee = traiter_tous(db, limite=10) > 0
                finally:
                    db.close()
            except Exception:
                logger.exception("Erreur du worker de tâches")
            self._stop_event.wait(0.05 if traitee else self.intervalle)


def demarrer_worker() -> TaskWorker | None:
    global _worker
    if _worker is not None and _worker.is_alive():
        return _worker
    _worker = TaskWorker(config.TASK_POLL_SECONDS)
    _worker.start()
    logger.info("Worker de tâches démarré (intervalle %.1f s)", config.TASK_POLL_SECONDS)
    return _worker


def arreter_worker(timeout: float = 5.0) -> None:
    global _worker
    if _worker is not None:
        _worker.stop()
        _worker.join(timeout=timeout)
        _worker = None
