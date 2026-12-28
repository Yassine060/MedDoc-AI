# MedDoc AI — Numérisation intelligente des documents médicaux

Plateforme web d'extraction automatique (OCR/NLP FR/AR/EN), de
structuration SQL et de **validation humaine obligatoire en Vue Scindée**
(paraphe champ par champ) des documents médicaux papier et scannés.
Projet construit de zéro à partir du Livrable 2 (charte graphique officielle,
6 maquettes Figma, diagramme UML à 5 tables, user stories US-01 à US-08),
puis durci pour un usage terrain réel dans une clinique au Maroc.

**Données structurées. Décisions humaines.**

> Outil de GED clinique et d'aide à la saisie. Ce n'est pas un dispositif
> de diagnostic : l'extraction est toujours relue et validée par un
> professionnel, et les alertes de valeurs critiques sont des aides à la
> relecture de l'original, sans interprétation médicale.

## Contributeurs

| Contributeur | GitHub | Contribution |
|---|---|---|
| Yassine Rtaili | [@Yassine060](https://github.com/Yassine060) | Conception et développement du projet |
| Mouhssine Tassa | [@MouhssineTassa](https://github.com/MouhssineTassa) | Développement frontend : tableau de bord, vue scindée, export PDF |

## Démarrage rapide — Windows (PowerShell)

Prérequis : Python 3.11 ou plus récent installé (cocher « Add Python to PATH »).

**Le plus simple : double-cliquer sur `LANCER.bat`** dans le dossier du
projet. Il crée l'environnement Python si besoin, installe les
dépendances, prépare les données de démonstration et démarre le serveur.
Laisser la fenêtre ouverte pendant l'utilisation, puis ouvrir
<http://127.0.0.1:8000>. Pour arrêter : Ctrl+C dans la fenêtre.

Ou manuellement, une commande à la fois :

```powershell
cd MedDoc-AI
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m scripts.seed
uvicorn app.main:app --reload --port 8000
```

Puis ouvrir dans le navigateur : <http://127.0.0.1:8000>

Si PowerShell bloque l'activation du venv, lancer une fois :
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, puis réactiver.
Sans activation, on peut aussi utiliser directement :
`.venv\Scripts\python.exe -m scripts.seed` et
`.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000`.

## Démarrage — Linux / macOS

```bash
cd MedDoc-AI
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.seed
uvicorn app.main:app --reload --port 8000
```

## Comptes de démonstration (créés par le seed)

| Rôle | Email | Mot de passe |
|---|---|---|
| Médecin | `medecin@meddoc.local` | `MedDoc2026!` |
| Secrétaire | `secretaire@meddoc.local` | `MedDoc2026!` |
| Admin SIH | `admin@meddoc.local` | `MedDoc2026!` |

**Changez ces mots de passe** avant tout usage réel (menu « Mon mot de
passe », ou réinitialisation par l'admin), et définissez un vrai
`SECRET_KEY` avec `MEDDOC_ENV=production` (voir `.env.example` ; un
avertissement clair s'affiche si la clé par défaut est encore utilisée en
production). Le seed est idempotent : le relancer ne duplique ni comptes,
ni patients, ni documents. Toutes les données de démonstration sont
fictives (noms, CIN, téléphones, affiliations inventés).

## Ce qui est stocké, et où

- **Base SQL** : SQLite par défaut dans `data/meddoc.db` (zéro installation).
  Pour PostgreSQL : installer `requirements-postgres.txt` et définir
  `DATABASE_URL=postgresql+psycopg2://utilisateur:motdepasse@localhost:5432/meddoc`.
  Le schéma est géré par **Alembic** (`python -m alembic upgrade head`) et
  mis à niveau automatiquement au démarrage (`init_db()`).
- **Fichiers originaux** : `data/uploads/`, sous nom aléatoire, hors dossier
  statique ; ils ne sont servis que par `GET /api/documents/{id}/file`
  après authentification JWT. Empreinte SHA-256 stockée pour chaque fichier.
  **Chiffrés au repos** (Fernet/AES) si `MEDDOC_ENCRYPTION_KEY` est définie.
- **PDF générés** : `data/pdfs/`, conservés et tracés dans `generated_pdfs`,
  chiffrés au repos avec la même clé ; téléchargement via
  `GET /api/documents/{id}/pdf`.
- **Sauvegardes** : `data/backups/` par défaut (ou `--output`), archives ZIP
  ou `.zip.enc` chiffrées, rotation configurable (`--garder`).
- **Tables** : les 5 du Livrable 2 — `users`, `patients`, `documents`,
  `extracted_fields` (avec `paraphe_at` / `paraphe_by`), `correction_logs` —
  plus `audit_logs` (journal d'accès **scellé par chaîne de hachage SHA-256**),
  `cabinets` (identité cabinet/médecin imprimée sur les PDF),
  `generated_pdfs` (PDF stockés) et `background_jobs` (file de tâches
  persistante OCR/PDF).
- **Recherche plein texte** : FTS5 sur SQLite (`documents_fts`, accents
  retirés) et index GIN `tsvector` sur PostgreSQL, avec repli `LIKE`.
- **Chiffrement du disque** : pour la base elle-même et les métadonnées,
  activer le chiffrement du volume du serveur (BitLocker sur Windows,
  LUKS sur Linux) en complément du chiffrement des fichiers.

Tout ce qui est stocké s'affiche : dashboard (KPI calculés depuis la base),
file de travail clinique, dossiers patients et historique, recherche plein
texte, Vue Scindée avec l'original, journaux d'audit et d'accès, exports.

## Fonctionnalités

| Domaine | Détail |
|---|---|
| Auth & RBAC | Inscription (secrétaire/médecin), JWT cookie httpOnly, bcrypt, 3 rôles, politique de mot de passe, verrouillage temporaire après échecs, session configurable, désactivation effective immédiatement (sessions révoquées), en-têtes de sécurité HTTP |
| Patient Maroc | CIN unique (doublon refusé, dossier existant proposé), téléphone marocain normalisé `+212`, ville, couverture CNSS / CNOPS / AMO / mutuelle privée / sans couverture, numéro d'affiliation, avertissement même nom + même date de naissance, recherche par CIN/téléphone/dossier, export dossier complet ZIP |
| File clinique | Service (Laboratoire, Cardiologie, Radiologie/Imagerie, Urgences, Consultation, Chirurgie, Maternité, Autre), type de document, priorité Normale/Urgente/Critique, assignation médecin/secrétaire, source Scan/Import fichier/Photo mobile, tri priorité puis ancienneté, âge d'attente, compteurs par priorité et service |
| Alertes relecture | Constante hors plage critique définie (glycémie, hémoglobine, HbA1c, plaquettes, potassium, créatinine, tension) signalée au dashboard et sur la fiche, à revérifier sur l'original — jamais un diagnostic |
| Import en lot | Plusieurs fichiers en glisser-déposer ou sélection multiple, photo mobile acceptée, résultat par fichier (importé/doublon/erreur), SHA-256 anti-doublon même patient, progression |
| Extraction | PDF texte via pypdf, PDF scanné/mixte et images JPG/JPEG/JFIF/PNG/WebP/BMP/TIFF (multi-pages) via RapidOCR intégré (pip, aucun Tesseract système), TXT UTF-8/UTF-16/Windows-1252 ; orientation EXIF et rotations 90/180/270 si lecture faible, contraste/netteté doux ; heuristiques génériques FR/AR/EN (ordonnance, bilan, imagerie, certificat, sortie, facture, liaison…) langue/date/catégorie/patient/âge/service/diagnostic/médicaments/montant/constantes/résumé, confiance 0 si non lu, type inconnu = « Autre » honnête |
| Vue Scindée (US-04) | Barre verticale des patients (recherche par nom/prénom ou ID document + liste déroulante), original + calques OCR cliquables, fiche éditable avec valeur brute IA barrée en cas de correction, jauges cliniques, paraphe champ par champ, confirmation obligatoire, journal Correction_Logs séparé, export PDF professionnel de la fiche validée (champs validés uniquement, en-tête médecin/cabinet, paraphe) |
| Recherche | Plein texte FR/AR/EN via **FTS5** (SQLite, préfixes, accents retirés) ou **tsvector/GIN** (PostgreSQL) sur texte OCR, résumé, champs, patient, dossier, CIN, téléphone, service ; requêtes spéciales échappées ; filtres statut/langue/service/priorité/assigné ; pagination optionnelle (`page`, `par_page`) |
| Audit & export | Journal des rectifications, journal d'accès admin (connexions, consultations, téléchargements, exports, validations) **scellé par chaîne SHA-256** vérifiable (`GET /api/admin/audit-logs/verification`, `python -m scripts.verifier_audit`), suppression d'un validé interdite, export JSON SIH, export dossier patient ZIP |
| Cabinet & PDF | Table `cabinets` + profil médecin (téléphone, spécialité) éditables via `GET/PUT /api/cabinet` et `PATCH /api/admin/users/{id}` ; en-tête PDF issu de la base (repli variables d'environnement) ; PDF généré conservé et chiffré au repos (`POST`/`GET /api/documents/{id}/pdf`) |
| File de tâches | Extraction OCR et génération PDF différées (`differe=1/true`) stockées en base (`background_jobs`), worker intégré à l'API ou dédié (`python -m scripts.tasks`), reprise après redémarrage, tentatives avec backoff, suivi via `GET /api/jobs` |
| Statistiques | Documents par service et statut, périodes 7/30 jours, temps moyen import → validation, taux de rectification (agrégats SQL), utilisateurs actifs |
| Sauvegarde | `scripts/backup.py` : archive horodatée base SQLite + originaux + PDF générés, intégrité vérifiée, manifeste SHA-256, **chiffrement Fernet** (`--chiffrer`), rotation (`--garder N`), sauvegarde quotidienne planifiée (Planificateur Windows, systemd timer, cron ou `MEDDOC_BACKUP_AUTO=HH:MM`) |
| Durcissement | Chiffrement au repos des originaux/PDF/sauvegardes, redirection HTTPS forcée (`MEDDOC_FORCE_HTTPS`), en-têtes HSTS/CSP, migrations Alembic, CI GitHub Actions SQLite + PostgreSQL, modèles de reverse proxy Caddy/Nginx et services systemd (`deploy/`) |

## API REST

- `POST /api/auth/login` · `POST /api/auth/register` · `POST /api/auth/logout`
  · `GET /api/auth/me` · `POST /api/auth/change-password`
- `GET/POST /api/patients?q=&page=&par_page=` · `GET/PATCH /api/patients/{id}`
  · `GET /api/patients/{id}/export` (ZIP) · `GET /api/users/assignables`
- `GET /api/cabinet` · `PUT /api/cabinet` (admin : nom, adresse, téléphone, email, spécialité)
- `POST /api/documents/upload` (`differe=1` : OCR en file de tâches, statut `IMPORTE`)
  · `POST /api/documents/upload-batch`
  · `GET /api/documents/search?q=&statut=&langue=&categorie=&service=&priorite=&assigned_to=&tri=file&page=&par_page=`
- `GET /api/documents/{id}` · `GET /api/documents/{id}/file`
- `PUT /api/documents/{id}/validate` · `DELETE /api/documents/{id}`
  · `GET /api/documents/{id}/export`
  · `POST /api/documents/{id}/pdf` (`differe=true` : 202 + tâche ; sinon renvoie les octets PDF)
  · `GET /api/documents/{id}/pdf` (dernier PDF stocké, déchiffré)
- `GET /api/jobs?document_id=&statut=` · `GET /api/jobs/{id}`
- `GET /api/stats` · `GET/PATCH /api/admin/users`
  · `POST /api/admin/users/{id}/reset-password`
  · `GET /api/admin/logs?page=&par_page=` · `GET /api/admin/audit-logs?action=&page=&par_page=`
  · `GET /api/admin/audit-logs/verification` · `GET /api/health`

Documentation interactive automatique : <http://127.0.0.1:8000/docs>

## Sauvegarde et restauration

```powershell
# Générer une clé de chiffrement (une seule fois, à conserver en lieu sûr)
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
$env:MEDDOC_ENCRYPTION_KEY = "<clé Fernet>"

python -m scripts.backup --output D:\Sauvegardes\MedDoc --chiffrer --garder 14
python -m scripts.backup --output D:\Restauration --dechiffrer D:\Sauvegardes\MedDoc\meddoc-sauvegarde-AAAAMMJJ-HHMMSS-ffffff.zip.enc
```

Archive horodatée contenant `meddoc.db` (copie cohérente, intégrité
`PRAGMA integrity_check` vérifiée), `uploads/`, `pdfs/` et `MANIFESTE.json`
(empreintes SHA-256). Avec `--chiffrer` (ou `MEDDOC_BACKUP_CHIFFRER=1`),
l'archive est chiffrée (Fernet, clé `MEDDOC_BACKUP_KEY` ou à défaut
`MEDDOC_ENCRYPTION_KEY`) et écrite en `.zip.enc`. `--garder N` ne conserve
que les N archives les plus récentes (0 = illimité).

Planification : `scripts/planifier_sauvegarde.ps1` (Planificateur de tâches
Windows), `deploy/meddoc-backup.service` + `.timer` (systemd), cron, ou
`MEDDOC_BACKUP_AUTO=HH:MM` pour la sauvegarde quotidienne intégrée à
l'application. Restauration : arrêter l'application, déchiffrer l'archive,
décompresser, remettre `meddoc.db` dans `data/`, `uploads/` dans
`data/uploads/` et `pdfs/` dans `data/pdfs/`, relancer, se connecter et
ouvrir un document. Copier une sauvegarde hors site et tester la
restauration chaque trimestre. PostgreSQL : `pg_dump` planifié en plus
des fichiers (l'archive de `scripts/backup.py` couvre alors les fichiers
et le manifeste, et le signale).

## Exploitation sécurisée (HTTPS, chiffrement, audit)

- **HTTPS** : `deploy/Caddyfile` (TLS automatique) ou
  `deploy/nginx-meddoc.conf` devant Uvicorn sur `127.0.0.1:8000`. Définir
  `MEDDOC_FORCE_HTTPS=true` pour rediriger HTTP → HTTPS (307) derrière le
  proxy ; HSTS est ajouté en `MEDDOC_ENV=production`.
- **Chiffrement au repos** : `MEDDOC_ENCRYPTION_KEY` (clé Fernet base64)
  chiffre les originaux, les PDF générés et (via `--chiffrer`/`BACKUP_KEY`)
  les sauvegardes. Sans clé, les fichiers sont stockés en clair (mode
  développement, avertissement en production). Sauvegarder la clé hors du
  serveur : sans elle, les fichiers `.zip.enc` et les fichiers chiffrés
  sont irrécupérables. Pour la base elle-même, activer le chiffrement du
  disque (BitLocker/LUKS).
- **Journal d'audit infalsifiable** : chaque entrée est enchaînée par
  SHA-256 (`hash_precedent` → `hash_courant`). Vérification :
  `python -m scripts.verifier_audit` (code de sortie 1 si altération) ou
  `GET /api/admin/audit-logs/verification`. Conserver la « tête de chaîne »
  hors serveur pour détecter un effacement complet. Les entrées antérieures
  sont scellées automatiquement à la migration.
- **File de tâches** : worker intégré (`MEDDOC_TASK_WORKER=1`, par défaut)
  ou dédié (`python -m scripts.tasks`, `--une-fois` pour vider la file).
  `POST /api/documents/upload` avec `differe=1` et `POST .../pdf` avec
  `differe=true` répondent sans bloquer l'utilisateur.

## Migrations de base (Alembic)

```powershell
python -m alembic upgrade head      # appliquer les migrations
python -m alembic downgrade -1      # revenir à la révision précédente
python -m alembic current           # révision courante
```

Au démarrage, `init_db()` applique automatiquement `upgrade head` si la base
est gérée par Alembic ; une base neuve ou antérieure est créée/migrée en
douceur puis estampillée à la révision de tête (`0002_durcissement`).

## Vente et déploiement en clinique au Maroc

- `docs/DEPLOIEMENT-CLINIQUE.md` : serveur local dédié, réseau de la
  clinique, HTTPS via reverse proxy, PostgreSQL, sauvegardes planifiées,
  comptes et rôles, formation du personnel, procédure en cas de panne.
- `docs/CONFORMITE-MAROC.md` : checklist loi 09-08 / CNDP, information du
  patient, minimisation, conservation à définir avec la clinique, accès
  nominatifs, traçabilité, hébergement des données de santé, limites de
  l'outil, points à faire valider par un juriste/DPO avant vente.

## Structure du projet

```text
MedDoc-AI/
  app/
    main.py          # API FastAPI complète + service du front
    clinique.py      # référentiels Maroc : services, priorités, couvertures,
                     # validation CIN/téléphone, plages critiques de relecture
    config.py        # variables d'environnement (chiffrement, HTTPS, tâches, backups)
    database.py      # SQLAlchemy (SQLite / PostgreSQL) + Alembic + migration douce
    models.py        # tables du Livrable 2 + audit scellé + cabinets, PDF, tâches
    security.py      # bcrypt + JWT + RBAC + politique de mot de passe
    crypto.py        # chiffrement au repos Fernet des fichiers (originaux/PDF/backups)
    audit.py         # chaîne de hachage SHA-256 du journal d'audit
    recherche.py     # plein texte FTS5 (SQLite) / tsvector-GIN (PostgreSQL)
    tasks.py         # file de tâches persistante + worker intégré
    traitements.py   # extraction OCR / génération PDF partagées (sync & tâches)
    scheduler.py     # sauvegarde quotidienne intégrée (MEDDOC_BACKUP_AUTO)
    extraction.py    # OCR RapidOCR + heuristiques FR/AR/EN
    pdf_fiche.py     # PDF professionnel des fiches cliniques validées
    static/
      index.html     # coque du front
      css/app.css    # charte officielle (navy/émeraude/turquoise) + print
      js/app.js      # écrans : auth, dashboard/file clinique, patients,
                     # import en lot, vue scindée/paraphe, recherche, admin
  migrations/        # migrations Alembic (0001_initial, 0002_durcissement)
  alembic.ini
  scripts/seed.py    # comptes + cabinet + patients + documents fictifs (idempotent)
  scripts/backup.py  # sauvegarde horodatée vérifiée, chiffrée, rotation
  scripts/tasks.py   # worker de tâches en ligne de commande
  scripts/verifier_audit.py  # vérification de la chaîne d'audit (CLI)
  scripts/planifier_sauvegarde.ps1  # tâche planifiée Windows quotidienne
  deploy/            # Caddyfile, nginx, services/timer systemd
  docs/              # déploiement clinique + conformité Maroc
  tests/             # tests API, clinique, durcissement, migrations (pytest)
  data/              # base SQLite + uploads + pdfs + backups (créés au lancement)
  Dockerfile / docker-compose.yml
  requirements.txt / requirements-dev.txt / requirements-postgres.txt
```

## Tests et CI

```powershell
pip install -r requirements-dev.txt
python -m alembic upgrade head
python -m pytest tests -q
```

La CI GitHub Actions (`.github/workflows/ci.yml`) exécute les migrations
`upgrade head` / `downgrade base` / `upgrade head` et toute la suite sur
**SQLite** (FTS5, chiffrement) puis sur **PostgreSQL 16** (`tsvector`/GIN,
migrations réversibles). En local, pour tester PostgreSQL :
`pip install -r requirements-postgres.txt` puis définir
`DATABASE_URL=postgresql+psycopg2://meddoc:motdepasse@localhost:5432/meddoc_test`
avant de lancer `pytest`.

## Docker

```bash
docker compose up --build
```

L'image installe les dépendances Python (dont RapidOCR), applique les
migrations Alembic, lance le seed puis l'API sur le port 8000 ; les données
(bases, uploads, PDF, sauvegardes) persistent dans le volume `meddoc_data`.
En production, définir `SECRET_KEY`, `MEDDOC_ENV=production`,
`MEDDOC_ENCRYPTION_KEY` et placer un reverse proxy HTTPS devant (voir
`docs/DEPLOIEMENT-CLINIQUE.md`).

## Limites honnêtes

- L'extraction repose sur des heuristiques (regex, mots-clés) : suffisante
  pour démontrer la chaîne complète, remplaçable par un modèle NLP/LLM sans
  changer l'API. Elle ne remplace jamais la validation humaine.
- OCR des images et PDF scannés : **RapidOCR** est installé par pip avec le
  projet (environ 120 Mo téléchargés à la première installation, modèle
  arabe d'environ 8 Mo inclus dans cette préparation). Aucun Tesseract
  système n'est requis sous Windows. L'imprimé français/arabe/anglais est
  bien lu ; le manuscrit, les formulaires denses et les photos floues ou
  de travers restent faibles et doivent être complétés à la main.
- Les zones de la Vue Scindée sont les coordonnées réelles des lignes OCR
  quand elles existent ; aucune zone n'est inventée. Un champ non lu
  affiche « Non lu par l'OCR » avec une confiance de 0, pas un faux
  pourcentage.
- Recherche plein texte : FTS5 sur SQLite (préfixes, accents retirés) et
  index GIN `tsvector` sur PostgreSQL (même normalisation des accents) ;
  repli `LIKE` si le moteur plein texte est indisponible. La recherche par
  sous-chaîne à l'intérieur d'un mot n'est pas prise en charge (préfixes
  uniquement).
- Les alertes de valeurs critiques sont des aides à la relecture, pas un
  diagnostic ni une aide à la décision clinique validée.
- Pas de rendez-vous, facturation ni intégration HL7/FHIR complète :
  l'export JSON SIH est un point de départ d'interopérabilité.
- Aucune conformité réglementaire n'est promise : la checklist Maroc doit
  être validée par un juriste/DPO avant déploiement avec de vraies données.
