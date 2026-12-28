"""Recherche plein texte : FTS5 (SQLite), tsvector/GIN (PostgreSQL), repli LIKE.

- SQLite : table virtuelle ``documents_fts`` (tokenizer unicode61, accents
  retirés, préfixes) synchronisée à chaque import / validation / modification.
- PostgreSQL : index GIN sur ``to_tsvector('simple', ...)`` + ``to_tsquery``
  avec préfixes. Aucune extension externe requise (config ``simple``).
- Autre base / erreur : ``rechercher_ids`` retourne None et l'appelant retombe
  sur les conditions ``LIKE`` d'origine.
"""
import logging
import re

from sqlalchemy import Text, cast, func, text

from .models import Document

logger = logging.getLogger("meddoc")

_CREATION_FTS5 = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5("
    "doc_id UNINDEXED, code, titre, resume, texte, patient, champs, "
    "tokenize='unicode61 remove_diacritics 2')"
)

# Normalisation des accents français sans extension PostgreSQL (unaccent
# n'est pas toujours disponible) : même comportement que FTS5 remove_diacritics.
_ACCENTS_SOURCE = "àâäéèêëîïôöùûüç"
_ACCENTS_CIBLE = "aaaeeeeiioouuuc"
_ACCENTS = str.maketrans(_ACCENTS_SOURCE, _ACCENTS_CIBLE)

_EXPRESSION_TSV_SQL = (
    "to_tsvector('simple', translate(lower(coalesce(code::text,'') || ' ' || "
    "coalesce(titre::text,'') || ' ' || coalesce(resume::text,'') || ' ' || "
    "coalesce(texte_brut_ocr::text,'')), "
    f"'{_ACCENTS_SOURCE}', '{_ACCENTS_CIBLE}'))"
)

_CREATION_GIN = (
    "CREATE INDEX IF NOT EXISTS ix_documents_recherche_tsv ON documents USING GIN "
    f"({_EXPRESSION_TSV_SQL})"
)


def dialecte(db) -> str:
    return db.get_bind().dialect.name


def _tokens(terme: str) -> list[str]:
    return re.findall(r"\w+", terme or "", flags=re.UNICODE)


def creer_index_recherche(db) -> None:
    """Crée le support de recherche plein texte s'il n'existe pas (idempotent)."""
    nom = dialecte(db)
    try:
        if nom == "sqlite":
            db.execute(text(_CREATION_FTS5))
            db.commit()
        elif nom == "postgresql":
            db.execute(text(_CREATION_GIN))
            db.commit()
    except Exception as exc:  # pragma: no cover - dépend de la version du SGBD
        db.rollback()
        logger.warning("Index de recherche plein texte indisponible : %s", exc)


def moteur_recherche(db) -> str:
    nom = dialecte(db)
    if nom == "sqlite":
        try:
            existe = db.execute(
                text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents_fts'")
            ).first()
            return "sqlite-fts5" if existe else "like"
        except Exception:
            return "like"
    if nom == "postgresql":
        return "postgresql-tsvector"
    return "like"


def indexer_document(db, document) -> None:
    """(Ré)indexe un document dans FTS5 (SQLite) ; sans effet sur PostgreSQL."""
    if dialecte(db) != "sqlite":
        return
    try:
        db.execute(text("DELETE FROM documents_fts WHERE doc_id = :doc_id"),
                   {"doc_id": str(document.id)})
        patient = document.patient
        patient_txt = " ".join(filter(None, [
            patient.nom, patient.prenom, patient.num_dossier, patient.cin,
            patient.telephone, patient.num_affiliation,
        ])) if patient else ""
        champs_txt = " ".join(
            " ".join(filter(None, [f.libelle, f.valeur_ia, f.valeur_validee]))
            for f in document.fields
        )
        db.execute(
            text(
                "INSERT INTO documents_fts (doc_id, code, titre, resume, texte, patient, champs) "
                "VALUES (:doc_id, :code, :titre, :resume, :texte, :patient, :champs)"
            ),
            {
                "doc_id": str(document.id),
                "code": document.code or "",
                "titre": document.titre or "",
                "resume": document.resume or "",
                "texte": document.texte_brut_ocr or "",
                "patient": patient_txt,
                "champs": champs_txt,
            },
        )
    except Exception as exc:  # pragma: no cover - repli LIKE silencieux
        logger.warning("Indexation FTS5 impossible pour le document %s : %s",
                       getattr(document, "id", "?"), exc)


def supprimer_index_document(db, document_id: int) -> None:
    if dialecte(db) != "sqlite":
        return
    try:
        db.execute(text("DELETE FROM documents_fts WHERE doc_id = :doc_id"),
                   {"doc_id": str(document_id)})
    except Exception as exc:  # pragma: no cover
        logger.warning("Suppression FTS5 impossible pour le document %s : %s", document_id, exc)


def reconstruire_index(db) -> None:
    """Reconstruit complètement l'index FTS5 SQLite (idempotent)."""
    if dialecte(db) != "sqlite":
        return
    try:
        db.execute(text(_CREATION_FTS5))
        db.execute(text("DELETE FROM documents_fts"))
        for document in db.query(Document).all():
            indexer_document(db, document)
        db.commit()
    except Exception as exc:  # pragma: no cover
        db.rollback()
        logger.warning("Reconstruction de l'index FTS5 impossible : %s", exc)


def _expression_tsv():
    def texte(colonne):
        return func.coalesce(cast(colonne, Text), "")

    contenu = (
        texte(Document.code) + " " + texte(Document.titre) + " "
        + texte(Document.resume) + " " + texte(Document.texte_brut_ocr)
    )
    return func.translate(func.lower(contenu), _ACCENTS_SOURCE, _ACCENTS_CIBLE)


def rechercher_ids(db, terme: str) -> list[int] | None:
    """Renvoie les ids de documents correspondant au plein texte, ou None."""
    tokens = _tokens(terme)
    if not tokens:
        return None
    nom = dialecte(db)
    if nom == "sqlite":
        requete = " AND ".join('"' + t.replace('"', '""') + '"*' for t in tokens)
        try:
            lignes = db.execute(
                text("SELECT doc_id FROM documents_fts WHERE documents_fts MATCH :q"),
                {"q": requete},
            ).fetchall()
            return [int(ligne[0]) for ligne in lignes]
        except Exception as exc:
            logger.warning("Recherche FTS5 indisponible, repli LIKE : %s", exc)
            return None
    if nom == "postgresql":
        requete = " & ".join(
            f"{t.lower().translate(_ACCENTS)}:*" for t in tokens
        )
        try:
            lignes = (
                db.query(Document.id)
                .filter(func.to_tsvector("simple", _expression_tsv())
                        .op("@@")(func.to_tsquery("simple", requete)))
                .all()
            )
            return [ligne[0] for ligne in lignes]
        except Exception as exc:
            logger.warning("Recherche tsvector indisponible, repli LIKE : %s", exc)
            db.rollback()
            return None
    return None
