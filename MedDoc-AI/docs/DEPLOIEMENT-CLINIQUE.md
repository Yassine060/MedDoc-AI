# Déploiement MedDoc AI dans une clinique au Maroc

Guide pratique et réaliste pour installer MedDoc AI sur le réseau local
d'une clinique, sans dépendre d'un hébergement étranger. À adapter avec
le responsable informatique de la clinique avant la mise en service.

## 1. Architecture recommandée

- **Un serveur local dédié** (mini-PC ou serveur de la clinique) sur le
  réseau interne, avec une adresse IP fixe, par exemple `192.168.1.50`.
- Les postes du secrétariat, des médecins et des services accèdent à
  `https://meddoc.clinique.local` (ou l'adresse IP) depuis le navigateur.
  Aucun logiciel à installer sur les postes.
- **Base de données** : SQLite suffit pour une petite structure avec un
  seul serveur. Pour plusieurs services et un volume important, passer à
  PostgreSQL (`requirements-postgres.txt` + `DATABASE_URL` au format
  `postgresql+psycopg2://utilisateur:motdepasse@serveur:5432/meddoc`).
  Les migrations sont gérées par Alembic (`python -m alembic upgrade head`,
  également appliqué automatiquement au démarrage).
- **Fichiers originaux** : dossier `data/uploads` sur le serveur, jamais
  sur un poste utilisateur. Prévoir l'espace disque selon le volume de
  scans (un PDF de bilan fait souvent 200 Ko à 2 Mo).
- **PDF générés** : dossier `data/pdfs`, conservés et tracés en base.
- **Chiffrement au repos** : snippets `data/uploads`, `data/pdfs` et les
  sauvegardes sont chiffrés si `MEDDOC_ENCRYPTION_KEY` (clé Fernet) est
  définie ; activer en plus le chiffrement du disque (BitLocker/LUKS) pour
  la base SQLite/PostgreSQL et ses journaux. Conserver la clé hors du
  serveur (coffre de la clinique) : sans elle, les fichiers chiffrés sont
  irrécupérables.
- Onduleur (UPS) recommandé pour le serveur, comme pour tout équipement
  qui stocke des dossiers patients.

## 2. Installation (serveur Windows)

```powershell
cd C:\MedDoc-AI
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m alembic upgrade head
# Générer une clé de chiffrement au repos à conserver hors du serveur :
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
$env:MEDDOC_ENV = "production"
$env:SECRET_KEY = "remplacer-par-une-longue-cle-aleatoire-de-32-octets-minimum"
$env:MEDDOC_ENCRYPTION_KEY = "<cle-fernet-generee>"
$env:MEDDOC_FORCE_HTTPS = "true"
python -m scripts.seed
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Le serveur écoute uniquement sur `127.0.0.1:8000` : le reverse proxy HTTPS
(Caddy/Nginx) est le seul point d'entrée. En production, placer ces
variables dans un fichier d'environnement protégé (droits admin
uniquement), par exemple `C:\MedDoc-AI\.env` chargé par le service.

Points obligatoires avant les vraies données :

1. Définir un vrai `SECRET_KEY` (l'application affiche un avertissement
   clair si la valeur par défaut est encore utilisée en production) et
   une `MEDDOC_ENCRYPTION_KEY` (sinon les fichiers restent en clair et un
   avertissement est journalisé).
2. Changer les mots de passe des comptes de démonstration, ou les
   désactiver après création des comptes nominatifs du personnel.
3. Créer **un compte par personne** (jamais de compte partagé) avec le
   bon rôle : secrétaire, médecin, admin.
4. Renseigner l'identité du cabinet et du médecin (imprimée sur les PDF) :
   `PUT /api/cabinet` en admin, et `PATCH /api/admin/users/{id}` avec
   `telephone` / `specialite` (ou `/docs`).
5. Vérifier l'heure du serveur : le journal d'audit et les paraphes sont
   horodatés.

Sous Linux, les mêmes étapes avec `python3 -m venv .venv`, puis les unités
`deploy/meddoc.service` (redémarrage automatique), `deploy/meddoc-backup.service`
et `deploy/meddoc-backup.timer` (sauvegarde quotidienne), avec
`EnvironmentFile=/etc/meddoc/meddoc.env` (droits `640`, propriétaire
`root:meddoc`).

## 3. HTTPS sur le réseau local

Le cookie de session est marqué `Secure` en production : il faut donc du
HTTPS, même en local. Options réalistes :

- **Reverse proxy** Caddy ou Nginx devant Uvicorn, avec un certificat
  interne (autorité de certification de la clinique) déployé sur les postes.
  Modèles prêts à adapter : `deploy/Caddyfile` (TLS automatique Let's
  Encrypt) et `deploy/nginx-meddoc.conf`.
- Activer `MEDDOC_FORCE_HTTPS=true` : toute requête HTTP est redirigée en
  HTTPS (307) en tenant compte de `X-Forwarded-Proto` ; en production,
  l'en-tête HSTS est envoyé.
- À défaut, un certificat auto-signé accepté manuellement sur chaque
  poste — acceptable en démarrage, à remplacer ensuite.
- Ne pas exposer le serveur directement sur Internet. Si un accès distant
  est indispensable (médecin d'astreinte), passer par le VPN de la
  clinique, jamais par une simple ouverture de port.

## 4. Sauvegardes

```powershell
python -m scripts.backup --output D:\Sauvegardes\MedDoc --chiffrer --garder 14
```

L'archive horodatée contient `meddoc.db` (copie cohérente, intégrité
SQLite contrôlée), `uploads/`, `pdfs/` et `MANIFESTE.json` (empreintes
SHA-256). `--chiffrer` (ou `MEDDOC_BACKUP_CHIFFRER=true`) produit une
archive `.zip.enc` chiffrée (clé `MEDDOC_BACKUP_KEY`, à défaut
`MEDDOC_ENCRYPTION_KEY`) ; `--garder N` applique la rotation (0 = illimité).

- Planifier la sauvegarde **chaque nuit**, vers un disque différent de
  celui du serveur :
  - Windows : `.\scripts\planifier_sauvegarde.ps1 -Heure "02:00" -Dossier "D:\Sauvegardes\MedDoc"`
    (crée la tâche planifiée `MedDoc-AI-Sauvegarde`, exécutée avec les
    variables d'environnement du service) ;
  - Linux : `deploy/meddoc-backup.service` + `deploy/meddoc-backup.timer`
    (`systemctl enable --now meddoc-backup.timer`) ;
  - ou dans l'application : `MEDDOC_BACKUP_AUTO=02:00` (planificateur
    interne, heure locale du serveur, `MEDDOC_BACKUP_KEEP=14`).
- Copier régulièrement une sauvegarde **hors site** (disque chiffré
  conservé par la direction, ou stockage cloud validé par la clinique
  après avis conformité — voir `CONFORMITE-MAROC.md`).
- Conserver la clé de chiffrement et la **tête de chaîne d'audit**
  (sortie de `python -m scripts.verifier_audit`) hors du serveur, pour
  détecter une altération ou un effacement du journal.
- **Tester la restauration** chaque trimestre sur un poste de test :
  déchiffrer avec
  `python -m scripts.backup --output D:\Restauration --dechiffrer <archive.zip.enc>`,
  décompresser, remettre `meddoc.db` dans `data/`, `uploads/` dans
  `data/uploads/` et `pdfs/` dans `data/pdfs/`, relancer, se connecter,
  ouvrir un document. Une sauvegarde jamais restaurée n'est pas une
  sauvegarde.
- PostgreSQL : `pg_dump` planifié en plus des fichiers (l'archive
  `scripts/backup.py` couvre alors `uploads/` et `pdfs/` et le signale
  dans le manifeste).

## 4 bis. Journal d'audit infalsifiable et file de tâches

- Chaque entrée d'audit est scellée par SHA-256 dans une chaîne
  (`hash_precedent` → `hash_courant`). Toute modification ou suppression
  d'une entrée est détectée :
  - `python -m scripts.verifier_audit` (code de sortie 1 si altération) ;
  - `GET /api/admin/audit-logs/verification` (admin).
  Les entrées antérieures à la mise à jour sont scellées automatiquement
  par la migration Alembic `0002_durcissement`.
- Les tâches OCR et génération PDF différées (`differe=1` / `true`) sont
  stockées dans `background_jobs` et reprises après redémarrage. Worker
  intégré par défaut (`MEDDOC_TASK_WORKER=1`) ; pour un worker séparé :
  `MEDDOC_TASK_WORKER=0` sur l'API et `python -m scripts.tasks` en service
  dédié (`--une-fois` pour vider la file). Suivi : `GET /api/jobs`.

## 5. Rôles et organisation du travail

| Rôle | Usage terrain |
|---|---|
| Secrétaire | Accueil, création patient (CIN, téléphone, couverture), import des scans, assignation au médecin |
| Médecin | File de validation par priorité, paraphe champ par champ, rectifications |
| Admin | Comptes et rôles, journal d'accès, réinitialisation de mot de passe, statistiques |

- La file de travail trie par priorité (Critique, Urgente, Normale) puis
  ancienneté, avec l'âge d'attente affiché : c'est l'écran du matin du
  médecin et du secrétariat.
- Les alertes « valeur hors plage critique » servent uniquement à relire
  l'original en priorité. Ce n'est pas un diagnostic et cela ne remplace
  pas le jugement du professionnel.

## 6. Formation du personnel (30 à 45 minutes)

1. Secrétariat : créer un patient sans doublon (CIN), importer en lot,
   choisir service + priorité + médecin assigné.
2. Médecins : file prioritaire, vue scindée, paraphe, rectification,
   confirmation, export JSON/dossier patient.
3. Admin : comptes, désactivation immédiate d'un départ, journal d'accès,
   sauvegarde et restauration.
4. Règles simples à afficher : compte personnel, mot de passe non partagé,
   verrouillage du poste en quittant la pièce, aucun dossier patient sur
   clé USB personnelle.

## 7. En cas de panne

- **Le serveur ne répond plus** : vérifier alimentation/onduleur, puis
  redémarrer le service Uvicorn ; les données restent dans `data/`.
- **Base ou disque endommagé** : restaurer la dernière sauvegarde testée
  (procédure ci-dessus), puis réimporter les documents du jour si besoin.
- **Un compte est verrouillé** (échecs de connexion) : attendre le délai
  ou demander à l'admin de réinitialiser le mot de passe.
- **Un employé quitte la clinique** : l'admin désactive son compte le jour
  même ; ses sessions sont révoquées immédiatement.
- Garder une procédure papier dégradée : les originaux papier restent la
  référence tant que la clinique n'a pas validé un autre archivage.

## 8. Limites à annoncer honnêtement au client

- Extraction par heuristiques + OCR RapidOCR : aide à la saisie, jamais
  une lecture garantie. La validation humaine est obligatoire et c'est un
  argument de vente, pas une faiblesse cachée.
- Le chiffrement au repos des fichiers dépend de la confidentialité de
  `MEDDOC_ENCRYPTION_KEY` / `MEDDOC_BACKUP_KEY` ; la base elle-même doit
  être protégée par le chiffrement du disque et des droits d'accès stricts.
- Pas de diagnostic, pas de prescription, pas de facturation, pas de
  rendez-vous dans cette version : c'est une GED clinique avec validation.
- L'export JSON SIH est un point de départ d'interopérabilité, pas une
  intégration HL7/FHIR certifiée.
