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
  `DATABASE_URL=postgresql+psycopg://utilisateur:motdepasse@localhost:5432/meddoc`.
- **Fichiers originaux** : `data/uploads/`, sous nom aléatoire, hors dossier
  statique ; ils ne sont servis que par `GET /api/documents/{id}/file`
  après authentification JWT. Empreinte SHA-256 stockée pour chaque fichier.
- **Tables** : les 5 du Livrable 2 — `users`, `patients`, `documents`,
  `extracted_fields` (avec `paraphe_at` / `paraphe_by`), `correction_logs` —
  plus `audit_logs` (journal d'accès).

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
| Recherche | Plein texte FR/AR sur texte OCR, résumé, champs, patient, dossier, CIN, téléphone, service ; filtres statut/langue/service/priorité/assigné |
| Audit & export | Journal immuable des rectifications, journal d'accès admin (connexions, consultations, téléchargements, exports, validations), suppression d'un validé interdite, export JSON SIH, export dossier patient ZIP |
| Statistiques | Documents par service et statut, périodes 7/30 jours, temps moyen import → validation, taux de rectification, utilisateurs actifs |
| Sauvegarde | `scripts/backup.py` : archive horodatée base + originaux, intégrité SQLite vérifiée, manifeste SHA-256 |

## API REST

- `POST /api/auth/login` · `POST /api/auth/register` · `POST /api/auth/logout`
  · `GET /api/auth/me` · `POST /api/auth/change-password`
- `GET/POST /api/patients?q=` · `GET/PATCH /api/patients/{id}`
  · `GET /api/patients/{id}/export` (ZIP) · `GET /api/users/assignables`
- `POST /api/documents/upload` · `POST /api/documents/upload-batch`
  · `GET /api/documents/search?q=&statut=&langue=&categorie=&service=&priorite=&assigned_to=&tri=file`
- `GET /api/documents/{id}` · `GET /api/documents/{id}/file`
- `PUT /api/documents/{id}/validate` · `DELETE /api/documents/{id}`
  · `GET /api/documents/{id}/export` · `POST /api/documents/{id}/pdf`
- `GET /api/stats` · `GET/PATCH /api/admin/users`
  · `POST /api/admin/users/{id}/reset-password`
  · `GET /api/admin/logs` · `GET /api/admin/audit-logs` · `GET /api/health`

Documentation interactive automatique : <http://127.0.0.1:8000/docs>

## Sauvegarde et restauration

```powershell
python -m scripts.backup --output D:\Sauvegardes\MedDoc
```

Archive `meddoc-sauvegarde-AAAAMMJJ-HHMMSS.zip` contenant `meddoc.db`,
`uploads/` et `MANIFESTE.json` (empreintes SHA-256), intégrité vérifiée
avant et après copie. Restauration : arrêter l'application, décompresser
l'archive, remettre `meddoc.db` dans `data/` et `uploads/` dans
`data/uploads/`, relancer, se connecter et ouvrir un document. Planifier
la sauvegarde chaque nuit (Planificateur de tâches / cron), copier une
sauvegarde hors site, et tester la restauration chaque trimestre.
PostgreSQL : `pg_dump` planifié en plus des uploads.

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
    config.py        # variables d'environnement
    database.py      # SQLAlchemy (SQLite / PostgreSQL) + migration douce
    models.py        # 5 tables du Livrable 2 + paraphe + audit_logs
    security.py      # bcrypt + JWT + RBAC + politique de mot de passe
    extraction.py    # OCR RapidOCR + heuristiques FR/AR/EN
    pdf_fiche.py     # PDF professionnel des fiches cliniques validées
    static/
      index.html     # coque du front
      css/app.css    # charte officielle (navy/émeraude/turquoise) + print
      js/app.js      # écrans : auth, dashboard/file clinique, patients,
                     # import en lot, vue scindée/paraphe, recherche, admin
  scripts/seed.py    # comptes + patients + documents fictifs (idempotent)
  scripts/backup.py  # sauvegarde horodatée vérifiée
  docs/              # déploiement clinique + conformité Maroc
  tests/             # tests API + tests terrain clinique (pytest)
  data/              # base SQLite + uploads (créés au lancement)
  Dockerfile / docker-compose.yml
  requirements.txt / requirements-dev.txt / requirements-postgres.txt
```

## Tests

```powershell
pip install -r requirements-dev.txt
python -m pytest tests -q
```

## Docker

```bash
docker compose up --build
```

L'image installe les dépendances Python (dont RapidOCR), lance le seed puis l'API sur
le port 8000 ; les données persistent dans le volume `meddoc_data`.
En production, définir `SECRET_KEY` et `MEDDOC_ENV=production` et placer
un reverse proxy HTTPS devant (voir `docs/DEPLOIEMENT-CLINIQUE.md`).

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
- Recherche plein texte en `LIKE` insensible à la casse ; en production
  PostgreSQL, passer à un index GIN/`tsvector`.
- Les alertes de valeurs critiques sont des aides à la relecture, pas un
  diagnostic ni une aide à la décision clinique validée.
- Pas de rendez-vous, facturation ni intégration HL7/FHIR complète :
  l'export JSON SIH est un point de départ d'interopérabilité.
- Aucune conformité réglementaire n'est promise : la checklist Maroc doit
  être validée par un juriste/DPO avant déploiement avec de vraies données.
