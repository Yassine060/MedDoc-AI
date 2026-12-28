# Conformité Maroc — checklist avant vente à une clinique

> Document de travail honnête, **pas un avis juridique**. Avant de vendre
> ou de déployer MedDoc AI avec de vraies données patients, faire valider
> ces points par un juriste ou un délégué à la protection des données
> (DPO) au Maroc, avec la direction de la clinique.

## Cadre à connaître

- **Loi n° 09-08** relative à la protection des personnes physiques à
  l'égard du traitement des données à caractère personnel, et la **CNDP**
  (Commission Nationale de contrôle de la protection des Données à
  caractère Personnel) : les données de santé sont des données sensibles,
  leur traitement suppose en principe une autorisation préalable et des
  mesures de sécurité adaptées. Vérifier avec le juriste/DPO quelles
  formalités s'appliquent exactement à la clinique (responsable du
  traitement) et au fournisseur du logiciel (sous-traitant).
- Les règles professionnelles et d'archivage du dossier médical
  applicables à l'établissement : durées de conservation, accès du
  patient à son dossier, secret médical. À confirmer avec la clinique.

## Checklist produit et organisation

### Finalité et minimisation
- [ ] Finalité écrite : numériser, structurer et retrouver les documents
      du dossier patient. Pas d'autre usage sans base légale.
- [ ] Ne collecter que le nécessaire : CIN, téléphone, couverture et
      numéro d'affiliation seulement si la clinique s'en sert réellement.
- [ ] Aucune donnée patient réelle dans les démonstrations commerciales :
      les données du seed sont fictives et signalées comme telles.

### Information et droits du patient
- [ ] Information du patient (affiche à l'accueil / mention dans le
      dossier) : existence du traitement informatisé, finalité, droits
      d'accès et de rectification, contact de la clinique.
- [ ] Procédure interne pour répondre à une demande d'accès ou de
      rectification (export du dossier patient en ZIP disponible dans
      l'application).
- [ ] Consentement ou autre base légale : à déterminer avec le juriste
      selon le contexte de soins.

### Sécurité technique (déjà dans le produit)
- [ ] Comptes nominatifs par personne, rôles secrétaire/médecin/admin.
- [ ] Mots de passe hachés (bcrypt), politique de mot de passe,
      verrouillage après échecs répétés, sessions JWT expirantes et
      révocables immédiatement (désactivation, changement de mot de passe).
- [ ] Journal d'accès scellé par chaîne de hachage SHA-256 (infalsifiable,
      vérifiable via `python -m scripts.verifier_audit` ou
      `GET /api/admin/audit-logs/verification`) : connexions, consultations,
      téléchargements d'originaux/PDF, exports, validations, actions admin.
      Conserver la tête de chaîne hors serveur.
- [ ] Originaux et PDF générés stockés hors dossier public, servis
      uniquement après authentification ; empreinte SHA-256 anti-doublon ;
      **chiffrés au repos** (`MEDDOC_ENCRYPTION_KEY`) et disque chiffré
      (BitLocker/LUKS).
- [ ] HTTPS sur le réseau local (`deploy/Caddyfile` ou nginx +
      `MEDDOC_FORCE_HTTPS=true`), `SECRET_KEY` propre à la clinique,
      serveur non exposé directement sur Internet.
- [ ] Sauvegardes planifiées (Planificateur Windows / systemd timer /
      `MEDDOC_BACKUP_AUTO`), **chiffrées** (`--chiffrer`), avec rotation
      (`--garder`), copie hors site et restauration testée ; clé de
      chiffrement conservée hors serveur.
- [ ] Identité du cabinet et du médecin (téléphone, spécialité) renseignée
      dans l'application pour les fiches PDF ; file de tâches OCR/PDF
      persistante (reprise après redémarrage) et suivi `GET /api/jobs`.

### Hébergement et sous-traitance
- [ ] Hébergement par défaut **sur le serveur local de la clinique** :
      les données de santé ne quittent pas l'établissement.
- [ ] Tout hébergement cloud ou accès distant du fournisseur pour
      maintenance doit être écrit au contrat, avec l'accord de la
      clinique et l'avis du juriste/DPO (localisation des données,
      accès, journalisation).
- [ ] Contrat de sous-traitance : confidentialité, sécurité, sauvegarde,
      réversibilité (la clinique peut récupérer base + originaux + exports
      à tout moment), sort des données en fin de contrat.

### Conservation et fin de vie des données
- [ ] Durées de conservation définies **avec la clinique** selon ses
      obligations d'archivage médical ; l'application ne supprime jamais
      un document validé (traçabilité), donc prévoir la procédure
      d'archivage/purge encadrée hors application si nécessaire.
- [ ] Procédure en cas d'incident (perte, vol, accès non autorisé) :
      qui prévenir dans la clinique, dans quel délai, et quelles
      notifications sont requises — à fixer avec le juriste/DPO.

## Limites à écrire noir sur blanc dans l'offre commerciale

- MedDoc AI est un outil de **GED clinique et d'aide à la saisie** :
  extraction automatique relue et validée par un professionnel.
- Ce n'est **pas un dispositif de diagnostic**, ni un système d'aide à la
  décision clinique validé. Les alertes de valeurs hors plage sont des
  aides à la relecture, sans interprétation médicale.
- L'OCR peut se tromper (c'est pour cela que le paraphe champ par champ
  et le journal de rectification existent).
- Aucune conformité réglementaire ne doit être promise au client avant
  l'avis écrit du juriste/DPO et, le cas échéant, les formalités CNDP.

## Questions à trancher avec le juriste/DPO avant la première vente

1. Qui est responsable du traitement et qui est sous-traitant ?
2. Quelles formalités CNDP pour la clinique et pour le fournisseur ?
3. Quelle information/consentement du patient dans ce contexte de soins ?
4. Quelles durées de conservation du dossier numérisé et des journaux ?
5. L'hébergement local suffit-il, ou un hébergement externe est-il
   envisageable et à quelles conditions ?
6. Quelles clauses de sécurité et de réversibilité mettre au contrat ?
