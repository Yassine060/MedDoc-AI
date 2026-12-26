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
  PostgreSQL (`requirements-postgres.txt` + `DATABASE_URL`).
- **Fichiers originaux** : dossier `data/uploads` sur le serveur, jamais
  sur un poste utilisateur. Prévoir l'espace disque selon le volume de
  scans (un PDF de bilan fait souvent 200 Ko à 2 Mo).
- Onduleur (UPS) recommandé pour le serveur, comme pour tout équipement
  qui stocke des dossiers patients.

## 2. Installation (serveur Windows)

```powershell
cd C:\MedDoc-AI
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:MEDDOC_ENV = "production"
$env:SECRET_KEY = "remplacer-par-une-longue-cle-aleatoire"
python -m scripts.seed
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Points obligatoires avant les vraies données :

1. Définir un vrai `SECRET_KEY` (l'application affiche un avertissement
   clair si la valeur par défaut est encore utilisée en production).
2. Changer les mots de passe des comptes de démonstration, ou les
   désactiver après création des comptes nominatifs du personnel.
3. Créer **un compte par personne** (jamais de compte partagé) avec le
   bon rôle : secrétaire, médecin, admin.
4. Vérifier l'heure du serveur : le journal d'audit et les paraphes sont
   horodatés.

Sous Linux, les mêmes étapes avec `python3 -m venv .venv` et un service
systemd pour redémarrer automatiquement après une coupure.

## 3. HTTPS sur le réseau local

Le cookie de session est marqué `Secure` en production : il faut donc du
HTTPS, même en local. Options réalistes :

- **Reverse proxy** Caddy ou Nginx devant Uvicorn, avec un certificat
  interne (autorité de certification de la clinique) déployé sur les postes.
- À défaut, un certificat auto-signé accepté manuellement sur chaque
  poste — acceptable en démarrage, à remplacer ensuite.
- Ne pas exposer le serveur directement sur Internet. Si un accès distant
  est indispensable (médecin d'astreinte), passer par le VPN de la
  clinique, jamais par une simple ouverture de port.

## 4. Sauvegardes

```powershell
python -m scripts.backup --output D:\Sauvegardes\MedDoc
```

- Planifier la sauvegarde **chaque nuit** (Planificateur de tâches
  Windows ou cron Linux), vers un disque différent de celui du serveur.
- Copier régulièrement une sauvegarde **hors site** (disque chiffré
  conservé par la direction, ou stockage cloud validé par la clinique
  après avis conformité — voir `CONFORMITE-MAROC.md`).
- Conserver par exemple 14 sauvegardes quotidiennes + 4 hebdomadaires.
- **Tester la restauration** chaque trimestre sur un poste de test :
  décompresser l'archive, remettre `meddoc.db` dans `data/`, le dossier
  `uploads/` dans `data/uploads/`, relancer, se connecter, ouvrir un
  document. Une sauvegarde jamais restaurée n'est pas une sauvegarde.
- PostgreSQL : `pg_dump` planifié en plus des uploads.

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

- Extraction par heuristiques + OCR Tesseract : aide à la saisie, jamais
  une lecture garantie. La validation humaine est obligatoire et c'est un
  argument de vente, pas une faiblesse cachée.
- Pas de diagnostic, pas de prescription, pas de facturation, pas de
  rendez-vous dans cette version : c'est une GED clinique avec validation.
- L'export JSON SIH est un point de départ d'interopérabilité, pas une
  intégration HL7/FHIR certifiée.
