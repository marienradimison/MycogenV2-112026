# Registre des modifications — MYCOGEN LIMS

Toutes les modifications notables de l'application sont consignées ici, de la plus récente à la plus ancienne.
Catégories : **Corrigé** (bugs), **Sécurité**, **Ajouté**, **Modifié**.

---

## 2026-11-25 — Biobanque : boîtes normalisées et QR codes, inventaires, traçabilité, rapports

Migration : `biobank.0004_inventaires_tracabilite` (reprend les boîtes existantes : année de création,
étagère / rack au format E03 / R01). Après mise à jour : `migrate` puis `init_mycogen` (permission de validation
des inventaires pour les rôles SL et MB).

### Ajouté

- **Localisation en chemin** : `MYCO-2209/E03/R01/SCH-2026-01/B07` (congélateur / étagère / rack / boîte / position),
  affichée dans les listes, fiches et mouvements.
- **Aliquots** : champ « solution de conservation » ; code = n° de l'échantillon source (26-4244, puis 26-4244-2…) ;
  projet et étiquette / ID externe (identifiant externe saisi à l'enregistrement) remplis automatiquement depuis l'échantillon source ou l'aliquot parent.
- **Boîtes** : type d'aliquot, nom automatique `ABR-AAAA-NN` (numérotation par type, remise à 01 chaque année,
  n° ou nom modifiable) ; fiche avec chemin, capacité / occupées / libres, étiquette 80 × 45 mm avec QR code,
  affichage du QR code, déplacement tracé de la boîte, historique.
- **Inventaires** : sessions par congélateur, étagère, rack ou boîte ; scan des QR de boîtes et des codes
  d'aliquots ; constats (conforme, manquant, non enregistré, mal positionné, étiquette / QR non conforme) ;
  soumission et validation par un responsable, avec correction optionnelle des positions ; liste des anomalies.
- **Traçabilité** : dossier d'un aliquot, d'un échantillon ou d'une boîte (localisations successives, opérations,
  quantités, cycles de congélation, filiation, inventaires, audit), journal filtrable des opérations, audit.
- **Rapports** : effectifs (type, année, projet, espèce, statut), occupation des congélateurs et des boîtes,
  capacités disponibles, entrées / sorties sur une période, inventaires et non-conformités ; exports Excel, CSV, PDF.
  *Fichiers : `apps/biobank/models.py`, `apps/biobank/views.py`, `apps/biobank/reports.py`, `templates/biobank/`*

### Modifié

- Titre de la liste « Biobanque » → **« Aliquots & Souches »**.
- Mouvements : localisation avant / après enregistrée ; le changement d'emplacement indique la boîte et la position
  de destination et met à jour l'aliquot.
- Moteur CRUD : les boutons « Nouveau » / « Modifier » ne s'affichent plus pour une vue désactivée ; liste avec
  filtre de base (`queryset`) ; l'opérateur courant est proposé par défaut.
  *Fichiers : `apps/core/crud.py`, `apps/core/templatetags/lims.py`*

---

## 2026-12-23 — N° d'échantillon « année-numéro » ; données classées par année

Migration : `core.0034_sample_code_annee` (renomme les n° existants « 26-0246 » → « 2026-0246 » et les codes
d'aliquots qui en dérivent « 26-0246-2 » → « 2026-0246-2 » ; réversible). Après mise à jour : **sauvegarde**, puis
`migrate`. Les étiquettes déjà imprimées au format court restent lisibles (voir ci-dessous).

### Ajouté

- **Filtre « Année »** sur toutes les listes liées aux échantillons (échantillons, résultats, cultures, incubations
  QFT, aliquots, WGS…) : année du n° d'échantillon ; l'export CSV suit le filtre (fichier `…_2026.csv`).
  Non-conformités : année de constat. *Fichiers : `apps/core/crud.py`, `templates/generic/list.html`*
- **Validation** : filtre Année (onglets, compteurs, export `validation_global_2026_….csv`).
- **Tableau de bord** : sélecteur d'année des indicateurs annuels (échantillons, Xpert, microscopies de l'année).

### Modifié

- **N° d'échantillon** : format `2026-0001` (année sur 4 chiffres) au lieu de `26-0001` ; numérotation reprise à
  0001 chaque année. Un n° court saisi à l'enregistrement, dans l'import Excel, la plaque QFT, les messages
  d'automates, la recherche ou les inventaires de la biobanque est reconnu et converti (26-0246 → 2026-0246 ;
  aliquot 26-0246-2 → 2026-0246-2). Reprise de l'ancien LIMS : n° convertis au nouveau format.
  *Fichiers : `apps/core/models.py`, `apps/core/register.py`, `apps/core/migrations/0034_sample_code_annee.py`*
- **Compte rendu de résultats** : encadré **ÉCHANTILLON à gauche**, **PATIENT à droite**.
  *Fichier : `templates/documents/result_report.html`*

---

## 2026-12-23 — Matériels : import / export Excel ; import d'échantillons ; forme « TB latente » ; QuantiFERON : incubation

Migrations : `quality.0008_equipment_responsible_name`, `core.0033_alter_sample_tb_site`,
`diagnostic.0023_qftincubation`. Après mise à jour : `migrate` puis `init_mycogen` (droits sur les incubations
QuantiFERON).

### Ajouté

- **SGQ / Matériels : import et export Excel** (bouton « Importer / exporter (Excel) » de la liste des matériels),
  au format du modèle `materiel_tidy.xlsx` (19 colonnes, en-têtes du modèle ou en clair). Aperçu ligne par ligne
  (ajout, mise à jour, inchangé, erreur) avant confirmation. Réimporter le fichier met la liste à jour : matériel
  reconnu par son n° OPTIM, à défaut son n° de série, à défaut sa désignation et sa salle ; les matériels absents du
  fichier sont conservés. Export de la liste actuelle (réimportable) et du modèle vide. Référent sans compte MYCOGEN :
  nom conservé (nouveau champ « référent (sans compte) »). *Fichiers : `apps/quality/equipment_io.py`,
  `templates/quality/equipment_import.html`*
- **Import d'échantillons (Excel / CSV)** — bouton « Importer (Excel) » de la liste des échantillons, aux colonnes
  de l'export (modèles `echantillons.xlsx` et `echantillons-res.xlsx` avec résultats). Aperçu ligne par ligne puis
  confirmation ; lignes en erreur ignorées. Échantillon reconnu par son n° (mise à jour des seules cellules
  renseignées) ou créé avec son patient (retrouvé par identifiant externe + nom, à défaut nom + date de naissance).
  Résultats (GNX-RIF/XDR, FLUO-AUR, ZN, cultures LJ/MGIT, DST, NPOC, LAM, QFT) enregistrés au statut « Saisi » ; un
  résultat validé n'est jamais modifié ; WGS non importé. L'export réimporté ne change rien.
  *Fichiers : `apps/core/sample_import.py`, `apps/core/tabular.py` (lecture commune avec l'import des matériels),
  `templates/core/sample_import.html`*
- **QuantiFERON : incubation (avant l'ELISA)** — Runs ELISA → « Incubations (avant ELISA) » : échantillon, date et
  heure d'incubation et de sortie, opérateur, lot et date d'expiration des tubes Nil, TB1, TB2 et Mitogène (repris de
  la dernière incubation). Durée calculée ; alerte si elle sort de 16–24 h ou si un tube est périmé.
  *Fichiers : `apps/diagnostic/models.py`, `apps/diagnostic/qft_views.py`*

### Modifié

- **Enregistrement d'un échantillon — Forme** : —, Pulmonaire, Extra-pulmonaire, **TB latente** ; Suivi performance :
  ligne « TB latente » dans les prélèvements reçus.

---

## 2026-12-22 — Culture MGIT : unités de croissance (GU) ; enregistrement : analyses déjà faites ; GeneXpert « bas »

Migrations : `core.0032_sample_prior_analyses`, `diagnostic.0022_culture_growth_units_alter_genexperttest_mtb_result`. Après mise à jour : `migrate`.

### Ajouté

- **Culture MGIT : unités de croissance (GU)**, de 0 à 999, dans la section « Résultat » du formulaire (MGIT
  seulement). Reprises automatiquement des messages de l'automate MGIT 960 quand il les envoie ; affichées sur le
  compte rendu (colonne « Cotation / colonies / GU ») et exportées (colonne « GU Cult-MGIT »).
  *Fichiers : `apps/diagnostic/models.py`, `apps/diagnostic/views.py`, `apps/instruments/handlers.py`*
- **Enregistrement d'un échantillon : « Analyses déjà faites »**, entre « Projet de recherche » et « Analyses
  demandées » : analyses faites par la structure de provenance.
  - **FLUO-AUR** : date de réalisation, résultat (0, Rare — avec le nombre exact de BAAR, de 1 à 29 —, 1+, 2+, 3+),
    résultat qualitatif (NEG / POS, proposé d'après le résultat et contrôlé).
  - **GNX-RIF** : date de réalisation, résultat (non détecté, détecté trace / très bas / bas / moyen / élevé / très
    élevé, erreur, invalide), résistance à la RIF (non détectée, détectée, indéterminée), demandée si le MTB est
    détecté.

  Visibles sur la fiche de l'échantillon, dans le récapitulatif et dans l'export (colonne « Analyses déjà faites »).
  *Fichiers : `apps/core/models.py`, `apps/core/register.py`, `templates/core/register.html`*

### Modifié

- **GeneXpert** : les niveaux « faible » et « très faible » deviennent « **bas** » et « **très bas** » (saisie, fiches,
  compte rendu ; export : « BAS », « TRES BAS »). Les résultats existants ne changent pas, seul le libellé change.

---

## 2026-12-21 — Non-conformités : formulaire MYC-FIC 001/02 et fiche PDF

Migrations : `quality.0006_formulaire_non_conformite`, `quality.0007_non_conformites_sources`. Après mise à jour :
`migrate`.

### Ajouté

- **Fiche de non-conformité** téléchargeable en PDF (ou imprimable) pour chaque déclaration, au format du formulaire
  MYC-FIC 001/02. *Fichiers : `templates/documents/nonconformity_sheet.html`, `apps/quality/views.py`*
- **Validation du superviseur** : bouton « Valider et signer » (SL, RQ/CQ, CDS) sur une fiche clôturée ou non retenue ;
  toute modification ultérieure annule la validation.

### Modifié

- **Formulaire** : rubriques du formulaire officiel — processus ou structure concerné, source (13 choix, « Autres » à
  préciser), description, cause, risque (Grave / Moyen / Faible), action immédiate (Non / Oui, laquelle, par qui,
  quand), actions correctives et préventives, délai, responsable ; puis, pour la qualité, vérification (action,
  responsable, résultat, date) et statut.
  L'objet n'est plus demandé ; échantillon, matériel, lot et pièce jointe restent facultatifs.
- **Compte rendu des résultats** : logo de l'Institut Pasteur agrandi, à la même taille que sur la fiche QuantiFERON.
  *Fichier : `static/css/print.css`*
- **Déclarations existantes** conservées : gravité critique / majeure / mineure → Grave / Moyen / Faible ; locaux,
  hygiène et sécurité → Bâtiments et sécurité ; documentation → Formulaire ; résultat → Autres ; commentaire de
  clôture → action vérifiée. *Fichiers : `apps/quality/models.py`, `templates/quality/nonconformity_*.html`*

---

## 2026-12-18 — Signature apposée sur le nom ; MycoLearn : quiz et classements

Migration : `research.0010_quiz_mycolearn`. Après mise à jour : `migrate` puis `init_mycogen` (droit de passer les
quiz pour tous les rôles).

### Ajouté

- **MycoLearn → Quiz et classements** (bouton sur la médiathèque) :
  - *Création* (SL, RSR, RQ/CQ, CDS) : titre, domaine, niveau, consignes, support à consulter avant, durée limite,
    seuil de réussite, nombre de tentatives (0 = illimitées), ordre aléatoire des questions, correction montrée
    ou non, dates d'ouverture et de clôture, publication. Questions : énoncé, image facultative, réponses une par
    ligne (bonnes réponses précédées de « * », plusieurs « * » = choix multiples), points, explication.
  - *Passage* (tous les utilisateurs) : chronomètre avec envoi automatique à la fin du temps, correction en tout ou
    rien par question, score, réussite, correction détaillée et explications.
  - *Classements* : par quiz (meilleure participation de chacun, départagée par la durée, médailles), classement
    général (somme des meilleurs scores) ; export CSV des résultats d'un quiz pour les gestionnaires.
  *Fichiers : `apps/research/models.py` (Quiz, QuizQuestion, QuizAttempt), `apps/research/quiz.py`,
  `templates/research/quiz_*.html`, `_leaderboard.html`*

### Modifié

- **Signature** : apposée **sur le nom** du titulaire (superposition centrée) et non plus en dessous — compte rendu,
  fiche paillasse, fiche QuantiFERON, aperçu d'un résultat et approbation des documents qualité. Taille maximale
  doublée (80 px de haut sur le compte rendu et la fiche paillasse, 24 mm sur la fiche QuantiFERON).
  *Fichiers : `templates/documents/_validation.html`, `qft_sheet.html`, `static/css/print.css`, `mycogen.css`*

---

## 2026-12-14 — Fiche de résultats QuantiFERON : plus de mention « Résultat non validé »

Pas de migration.

### Modifié

- **Fiche de résultats QuantiFERON** : un résultat non encore validé n'affiche plus l'encadré « Résultat non
  validé » ; un résultat validé garde « Validé par … le … » et la signature du validateur.
  *Fichier : `templates/documents/qft_sheet.html`*

### Corrigé

- **Fiche de résultats QuantiFERON** : la fiche d'un résultat sans opérateur renseigné ne provoque plus d'erreur.

---

## 2026-12-14 — Échantillons : colonne « Patient », volume, précision ; SGQ : non-conformités

Migration : `quality.0005_non_conformites`. Après mise à jour : `migrate` puis `init_mycogen` (droit de signaler
une non-conformité pour tous les rôles).

### Ajouté

- **SGQ → Non-conformités** : tout utilisateur signale une non-conformité (n° automatique `NC-26-0001`, date de
  constat, catégorie — échantillon, matériel, procédure, réactif / consommable, locaux, hygiène et sécurité,
  documentation, résultat, informatique, autre —, gravité mineure / majeure / critique, objet, description,
  échantillon, matériel ou réactif / lot concernés, action immédiate, pièce jointe, signalée par). Traitement par
  SL, RQ/CQ et CDS : statut (Signalée → En traitement → Clôturée / Non retenue), responsable, analyse des causes,
  action corrective / préventive (obligatoire pour clôturer), échéance, date de clôture (automatique), vérification
  de l'efficacité. Bouton « Non-conformité » sur la fiche d'un échantillon (échantillon pré-rempli).
  *Fichiers : `apps/quality/models.py` (NonConformity), `apps/quality/views.py`, `apps/core/menu.py`,
  `init_mycogen.py`, `templates/core/sample_detail.html`*
- **Enregistrement** : champ **Volume (mL)** sur la même ligne que « Aspect » (repris à la modification et dans
  l'export CSV).

### Modifié

- **Enregistrement** : « Précision » réservée à la nature du prélèvement de type **« Autres »** (affichée et
  obligatoire pour ce type ; toujours affichée si elle est déjà renseignée, les anciennes saisies sont conservées).
  *Fichiers : `apps/core/register.py`, `templates/core/register.html`*

### Corrigé

- **Liste des échantillons** : la colonne « Patient » en double (nom suivi de l'identifiant externe entre
  parenthèses) est retirée ; restent « Patient » (nom) et « Identifiant externe ». Le filtre « tous les échantillons
  de ce patient » depuis une fiche patient est inchangé.
  *Fichiers : `apps/core/crud.py`*

---

## 2026-12-11 — Nouvelle analyse : Test LAM

Migrations : `core.0031_test_lam` (famille « Test LAM » et code `LAM` dans la bibliothèque, proposé à
l'enregistrement), `diagnostic.0021_test_lam`. Après mise à jour : `migrate` puis `init_mycogen`
(permissions du nouveau test pour les rôles).

### Ajouté

- **Test LAM** (test rapide, lecture 20 minutes après le dépôt) : Analyses TB → Test LAM. Saisie : échantillon,
  date d'analyse, contrôle (Valide / Invalide), résultat (Négatif / Positif / Invalide), date de rendu, réalisé par,
  commentaire. Un contrôle invalide impose le résultat « Invalide ».
- Intégré partout : analyses demandées à l'enregistrement, fiche de l'échantillon, Validation (onglet « Test LAM »),
  tableau de bord (résultats à valider), fiche paillasse (section 4B, en couleur), compte rendu, export CSV des
  échantillons (Date LAM, LAM, Contrôle LAM, Date rendu LAM). Permissions : celles des autres analyses TB.
  *Fichiers : `apps/diagnostic/models.py` (LAMTest), `apps/diagnostic/views.py` (LAMForm, Crud), `apps/core/*`
  (analyses, menu, validation, export, documents), `templates/documents/bench_sheet.html`, `result_report.html`*

---

## 2026-12-10 — Fiche paillasse : résultats en couleur (positif / négatif / invalide, résistant / sensible)

Pas de migration.

### Modifié

- **Fiche paillasse** : résultats positifs en rouge, négatifs en vert (mêmes couleurs que le compte rendu) —
  microscopie (résultat et quantification), GeneXpert MTB/RIF (détection MTB, résistance RIF), GeneXpert XDR
  (détection MTB), culture, NPOC, QuantiFERON ; résultats invalides, indéterminés, en erreur ou contaminés en bleu.
- Antibiogramme et GeneXpert XDR : case cochée en rouge pour **Résistant**, en vert pour **Sensible**, en bleu pour
  Indéterminé. Le compte rendu garde ses couleurs.
  *Fichiers : `templates/documents/bench_sheet.html`, `apps/core/templatetags/lims.py` (filtre res_color),
  `static/css/print.css`*

---

## 2026-12-09 — Fiche paillasse : microscopie qualitative et quantification ; tri par N° d'échantillon ; culture LJ

Migration : `diagnostic.0020_culture_lot_ensemence_identification` (champs « Lot LJ » et « Ensemencé par »,
résultat d'identification « Invalide », libellé CMTB).

### Modifié

- **Fiche paillasse** : « Résultat microscopie » qualitatif (Positif / Négatif, ou Non interprétable) ;
  « Quantification BAAR » quantitative (0, nombre exact pour les rares BAAR, 1+, 2+, 3+) ; « Date Manipulation » retirée.
  *Fichiers : `apps/diagnostic/models.py` (Microscopy.qualitative / quantification), `templates/documents/bench_sheet.html`*
- **Tri des tables** : échantillons, résultats d'analyse et Validation triés par N° d'échantillon (année puis numéro),
  les plus récents en haut ; cultures LJ / MGIT (liste et onglets Culture de la Validation) : les plus anciens en premier.
  *Fichiers : `apps/core/models.py` (sample_code_order, sample_code_key), `apps/core/crud.py`, `apps/core/validation.py`*
- **Fiche de lecture étuve** (MYC-FIC-008) : uniquement les sorties positives (CMTB et non CMTB) et négatives de la lecture.
  *Fichiers : `apps/diagnostic/lj.py`, `templates/diagnostic/lj_reading.html`*
- **Formulaire de culture LJ** : section 1 « Lot LJ » et « Ensemencé par » (utilisateur courant par défaut, aussi
  saisis à la mise en étuve) ; section 2 « Cotation » et « Nombre de colonies » pour une culture positive ;
  section 3 « Résultat » d'identification (Positif / Négatif / Invalide, aussi pour MGIT). Lot et cotation absents en MGIT.
- **Identification** : « Complexe M. tuberculosis » devient « CMTB ».
  *Fichiers : `apps/diagnostic/models.py`, `apps/diagnostic/views.py`, `templates/diagnostic/culture_form.html`,
  `templates/diagnostic/lj_inoculation.html`, `apps/core/result_view.py`*

---

## 2026-12-01 — Formulaire de résultat de culture (LJ et MGIT) en sections

Migration : `diagnostic.0019_delai_positivite_lj` (délai de positivité recalculé d'après la date de positivité).

### Modifié

- **Saisie d'un résultat de culture** (LJ et MGIT), en sections :
  1. *Culture* : échantillon, milieu, décontamination, date d'ensemencement, nombre de tubes (2 LJ / 1 MGIT par
     défaut), étuve ;
  2. *Résultat* : date de sortie, résultat, durée d'incubation (calculée) ; si positif : date de positivité
     (obligatoire) et délai de positivité (calculé) ;
  3. *Identification* : méthode (« Test SD (MPT64) » par défaut), date d'identification, identification ;
  4. *Rendu* : date de rendu, réalisé par ; puis commentaires.
- Cotation LJ, nombre de colonies, test SD et confirmation ZN ne sont plus dans ce formulaire (ils restent saisis
  par la lecture d'étuve LJ et conservés).
- **Délai de positivité** (LJ comme MGIT) = date de positivité − date d'ensemencement.

---

## 2026-12-01 — Enregistrement (sexe, région, forme) ; date de rendu des résultats

Migrations : `core.0030_forme_date_rendu` (forme des échantillons existants déduite du type de prélèvement),
`diagnostic.0018_forme_date_rendu`, `research.0009_forme_date_rendu`.

### Modifié

- **Enregistrement d'un échantillon** : « Sexe » obligatoire ; « Région » remplie automatiquement d'après la
  provenance / CDT (toujours modifiable) ; nouveau champ obligatoire **« Forme »** (Pulmonaire / Extra-pulmonaire),
  à côté du type de prélèvement, proposé d'après celui-ci et modifiable. Le Suivi performance (SGQ) et l'export
  utilisent la forme saisie. Aide de l'identifiant externe corrigée (plus d'attribution automatique).

### Ajouté

- **Date de rendu** dans le formulaire de saisie de chaque résultat (GeneXpert, NPOC, microscopie, cultures,
  antibiogramme, QuantiFERON, PCR, LPA) et à la création d'un run ELISA. Vide : date de la validation (renseignée
  automatiquement à la validation). La date de rendu affichée (Validation, aperçu des résultats, filtre « Rendu du /
  au ») est la date saisie si elle existe.

---

## 2026-12-01 — Annulation de validation ; plusieurs études par échantillon

Migration : `core.0029_validation_annulable_etudes` (l'étude actuelle de chaque échantillon devient sa première étude).

### Ajouté

- **Annuler une validation** : bouton « Annuler la validation » sur la fiche d'un résultat validé (rôles SL, MB, CDS),
  motif obligatoire. Le résultat redevient « Saisi » (validateur, date et commentaire effacés), sort du compte rendu
  jusqu'à sa revalidation ; le statut de l'échantillon est recalculé ; l'annulation, le motif et l'ancienne
  validation sont tracés dans le journal d'activité (action « Annulation de validation »).
- **Plusieurs études par échantillon** : cases à cocher à l'enregistrement (études du projet choisi). La première
  cochée est l'étude principale (elle détermine la saisie du cas). Liste des échantillons, fiche, export CSV,
  compte rendu, retraitement LJ et run ELISA affichent toutes les études (« A + B »).

---

## 2026-12-01 — Fiche QuantiFERON : logo de l'Unité des Mycobactéries désactivé

- Logo de l'Unité des Mycobactéries retiré de la fiche de résultats en attente de validation hiérarchique (la place à
  droite reste réservée ; l'image reste dans `static/img/MycobacteriaUnit.png` ; ligne à réactiver indiquée en
  commentaire dans `templates/documents/qft_sheet.html`).

---

## 2026-12-01 — Fiche QuantiFERON : identifiant et logos ; expiration du kit

Migration : `diagnostic.0017_kit_expiry`.

### Modifié

- **Fiche « Résultats QuantiFERON®-TB Gold Plus »** : identifiant présenté « Nom et prénoms | N° échantillon |
  Identifiant externe » ; logo de l'Institut Pasteur de Madagascar à gauche (agrandi), logo de l'Unité des
  Mycobactéries à droite (`static/img/MycobacteriaUnit.png`).
- Fiche QuantiFERON : marges de page et espacements resserrés (contenu inchangé) pour tenir sur une page A4 en
  PDF, y compris un résultat validé avec signature, notes # et ¶ et un nom long.

### Ajouté

- **Run ELISA** : date d'expiration du kit (saisie, fiche du run, alerte si le kit est périmé à la date du test) ;
  elle n'apparaît pas sur la fiche de résultats.

---

## 2026-11-30 — Validation, documents qualité, run ELISA, culture MGIT

Migrations : `diagnostic.0015_run_elisa_mgit` (recalcule le délai de positivité des MGIT positives d'après la date de
pousse), `diagnostic.0016_run_elisa_standards`, `quality.0004_document_statut_valide`.

### Modifié

- **Validation** : bouton « Valider la sélection » en haut, à côté de l'export CSV ; filtre « Rendu du / au » sur la
  **date de rendu** (validation, sinon date du résultat).
- **Documents qualité** : nouveau statut « Validé » (approbation signée toujours possible).
- **QuantiFERON** : « Plaques QuantiFERON (ELISA) » devient **« Run ELISA »** ; saisie groupée des résultats en
  **IU/mL** (Nil, TB1, TB2, Mitogène) en plus des DO brutes, différences et interprétation calculées.
- **Culture MGIT** : formulaire sans tubes / cotation LJ / nombre de colonies, « Date de sortie culture », durée
  d'incubation et délai de positivité (date de pousse − ensemencement) calculés.

### Ajouté

- **Nouveau run ELISA en une page**, sur le modèle « Fiche résultat QuantiFERON®-TB Gold Plus » : informations du
  test, standards saisis en DO moyenne / %CV / résultat QC (ou pente et interception manuelles), courbe et validité
  calculées en direct, blocs patients (n° d'échantillon avec nom / projet / prescripteur affichés, 4 DO, résultat
  immédiat) ; « Générer / Imprimer la fiche » enregistre et ouvre les fiches. Les DO des standards en double restent
  acceptées pour les runs existants. *Fichiers : `templates/diagnostic/qft_run_new.html`, `apps/diagnostic/qft.py`*
- **Culture MGIT → Sortie culture** : sortie groupée des cultures en cours (positive avec date de pousse, négative
  à partir de 42 jours, contaminée), recherche et filtres. *Fichiers : `apps/diagnostic/mgit.py`,
  `templates/diagnostic/mgit_exit.html`*

---

## 2026-11-28 — Retours terrain

Migration : `core.0028_patient_tb_history_unknown`.

### Corrigé

- **Lecture d'étuve : enregistrement impossible** (erreur 400 `TooManyFieldsSent`) quand l'étuve contient plusieurs
  centaines de cultures : limite Django relevée (`DATA_UPLOAD_MAX_NUMBER_FIELDS`) et champs vides non envoyés.
- **Identifiant externe** : plus de code automatique (PTaa-nnnnn) quand il n'est pas saisi ; commande
  `clear_auto_patient_codes` (simulation, puis `--apply`) pour effacer les codes déjà générés.
- **GNX-RIF** : seule la résistance RIF est saisie et affichée (antibiotiques XDR réservés au GNX-XDR).
- **Validation** : seules les analyses dont le résultat est saisi sont listées et validables (une culture en étuve
  n'apparaît plus) ; compteur « en attente de validation » du tableau de bord aligné.

### Modifié

- Enregistrement : antécédent TB « Inconnu » par défaut (nouveau choix ; « Autre / inconnu » devient « Autre ») ;
  case « Consentement pour la recherche » retirée.
- Culture LJ (ensemencement) : décontamination NALC-NaOH par défaut.
- Lecture d'étuve : recherche d'un échantillon (n°, patient, identifiant externe), filtres par mois et par date
  d'ensemencement ; boutons « >90 jours » et « semaine | >90 jours » ; « Ouvrir toutes les fiches » devient
  « Fermer toutes les fiches » une fois ouvertes.

---

## 2026-11-27 — Bouton « Préc. » logique ; sondages et challenges à la une

Migration : `feed.0004_highlight_post_kind`.

### Corrigé

- **Préc.** suivait l'historique réel du navigateur : après une suppression, il pouvait ramener vers l'élément
  supprimé (page d'erreur). Il ramène désormais à la **page parente logique**, calculée côté serveur : fiche → liste,
  modification → fiche, création → liste, enfant → parent (entrée → cahier, résultat QFT → plaque, résultat PCR /
  librairie → run, cas → projet, support → collection), sous-module → module (SGQ, Recherche, Biobanque),
  Surveillance → Matériels, plan de masse → Accès aux salles, « À la une » → tableau de bord. Un `?next=` interne
  reste prioritaire. *Fichiers : `static/js/nav.js`, `templates/generic/_back.html`, `apps/core/crud.py` (`parent`)*

### Ajouté

- **« À la une » interactive** : un sondage ou un challenge mis à la une s'affiche avec ses choix (vote, résultats)
  ou son champ de réponse (indice, gagnants) ; si la publication est supprimée, le contenu reste avec une mention.

---

## 2026-11-27 — Tableau de bord : « À la une »

Migration : `feed.0003_a_la_une`. Après mise à jour : `migrate` puis `init_mycogen` (permission `feed.manage_highlight`
pour SL, RQ/CQ et CDS).

### Modifié

- L'organigramme du tableau de bord est remplacé par la carte **« À la une »** (titre, texte, image agrandissable,
  lien « En savoir plus »).

### Ajouté

- Bouton étoile sur les publications de Chaud Chaud Chaud!!! : « Mettre à la une » (copie modifiable du texte et de
  la photo, conservée si la publication est supprimée) ; badge « À la une » sur la publication concernée.
- Page « À la une » : modifier le contenu à tout moment, en rédiger un nouveau, historique (remettre à la une,
  retirer, supprimer). Lien limité aux pages MYCOGEN (/…) et aux adresses http(s).
  *Fichiers : `apps/feed/models.py` (Highlight), `apps/feed/views.py`, `templates/feed/highlight_form.html`,
  `templates/core/dashboard.html`*

---

## 2026-11-27 — MycoLearn : lecteurs intégrés pour tous les formats

Migration : `research.0008_lecteurs_integres`. Serveur : installer LibreOffice (voir MISE_EN_PRODUCTION.md, § 2.4).

### Ajouté

- Lecture dans MYCOGEN, sans ouvrir d'autre application : **Word** (.docx, docx-preview), **Excel / tableur / CSV**
  (SheetJS, un onglet par feuille), **Markdown** (marked + DOMPurify : scripts retirés), **HTML** (cadre isolé,
  en-tête `Content-Security-Policy: sandbox` sans `allow-same-origin`), **texte**, **PowerPoint** et anciens formats
  Office (conversion PDF par LibreOffice, mise en cache dans `media/mycolearn/apercus/`), **liens web** dans la page ;
  bouton plein écran, zoom des images.
- Types de support « Document (Word, texte) », « Tableur (Excel, CSV) », « Page web (HTML, Markdown) », déduits du
  fichier (sauf « Tutoriel »).
- Bouton « Télécharger » à la place de « Ouvrir le fichier » (le support se lit dans la page).

*Fichiers : `apps/research/viewers.py`, `apps/research/mycolearn.py`, `templates/research/learning_detail.html`*

---

## 2026-11-27 — MycoLearn : médiathèque

Migration : `research.0007_mediatheque`. Après mise à jour : `migrate` puis `init_mycogen` (consultation des
collections pour tous les rôles).

### Ajouté

- **Accueil de la médiathèque** : à la une, « Continuer », « Ma liste », nouveautés, plus consultés, collections,
  rangées par domaine ; recherche et filtres (domaine, type, niveau, langue, mot-clé, tri).
- **Lecteur** : vidéo / audio avec reprise de lecture (position enregistrée), YouTube / Vimeo intégrés avec
  miniature, PDF, images ; favoris (« Ma liste »), « terminé », compteur de consultations, supports liés.
- **Collections / parcours** (`LearningCollection`, `CollectionItem`) avec progression personnelle et enchaînement
  automatique des supports.
- Supports : type **Audio / podcast**, langue, mots-clés, « à la une » ; suivi personnel `LearningActivity`.
- **Lecture en continu** des fichiers audio / vidéo : réponses partielles HTTP 206 (`Range`), nécessaires à
  l'avance rapide et à la reprise. *Fichier : `apps/core/views.py`*

*Fichiers : `apps/research/mycolearn.py`, `templates/research/mycolearn.html`, `learning_detail.html`,
`collection_detail.html`, `_media_card.html`*

---

## 2026-11-27 — Générateur de fiches QuantiFERON, aperçu des résultats

Migration : `diagnostic.0014_qft_runs`.

### Ajouté

- **QuantiFERON-TB → Plaques ELISA** (`QFTRun`) : DO des standards en double, courbe standard (régression ln-ln
  sur S1–S3), contrôle qualité selon la notice QFT-Plus ; saisie groupée des DO brutes des échantillons ; calcul des
  UI/mL et de l'interprétation ; recalcul des résultats non validés si un standard est corrigé.
  *Fichiers : `apps/diagnostic/qft.py`, `apps/diagnostic/qft_views.py`, `templates/diagnostic/qft_run.html`*
- **Fiche « Résultats QuantiFERON®-TB Gold Plus »** par échantillon ou pour toute la plaque (HTML / PDF), avec
  la signature du validateur. *Fichier : `templates/documents/qft_sheet.html`*
- **Aperçu commun des résultats** (`templates/generic/result_detail.html`, `apps/core/result_view.py`) : bandeau
  échantillon / date / méthode / résultat, informations générales et patient, validation biologique signée,
  métadonnées, frise de traçabilité.

### Corrigé

- En-tête d'un résultat validé sans validateur (reprise de l'ancien LIMS) : « par None » n'est plus affiché.
- SGQ → Accès aux salles : le lien « Surveillance » (propre aux matériels) a été retiré.

---

## 2026-11-26 — Autorisations par rôle (permissions.xlsx)

Migration : `core.0027_validation_view_permission`. Après mise à jour : `migrate` puis **`init_mycogen`**
(qui réapplique les droits de tous les rôles).

### Modifié

- **Rôles** redéfinis par une matrice module × rôle conforme au fichier `permissions.xlsx`
  (`MATRIX` dans `apps/core/management/commands/init_mycogen.py`) ; les droits d'un rôle sont l'union des lignes
  où il figure. L'administrateur (superutilisateur) garde tous les droits.
- **Validation** : nouvelle permission `core.view_validation` (consulter et exporter la table) distincte de
  `core.validate_results` (valider) ; sans droit de valider, la page s'affiche sans cases ni bouton et refuse les
  envois.

### Ajouté

- Rôles **CDS — Chef de Service** et **STG — Stagiaire** (bibliothèque de codes, catégorie Rôle).
- Tests de la matrice des autorisations (`apps/core/test_permissions.py`).

### Ajusté (même jour)

- **MycoLearn** : consultation pour tous ; ajout, modification et suppression des contenus réservés à SL, RSR,
  RQ/CQ et CDS.
- **Documents qualité (SOP, manuels…)** : consultables par tous les rôles (menu SGQ réduit à « DQ — Documents
  qualité » pour les rôles sans autre accès SGQ) ; rédaction et approbation restent à SL, RQ/CQ et CDS.
- **AL** : consultation et saisie des températures d'étuve, par l'entrée « Températures des étuves » du module
  Analyses TB (affichée aux rôles qui n'ont pas accès à la Culture LJ) ; les onglets de la Culture LJ
  inaccessibles sont masqués.

---

## 2026-11-19 — Signatures, SGQ réorganisé, cahiers de laboratoire et MycoLearn

Migrations : `core.0026_user_signature`, `quality.0003_quality_documents`, `research.0006_notebooks_mycolearn`.
Après mise à jour : `migrate` puis `init_mycogen` (nouvelles permissions des rôles).

### Ajouté

- **Signature des utilisateurs** : image et mention dans la fiche utilisateur (Administration), avec aperçu.
  Apposée dans le bloc du validateur du compte rendu et de la fiche paillasse dès la validation, et sur les
  documents qualité approuvés ; la page Validation montre la signature de l'utilisateur connecté.
  *Fichiers : `apps/core/models.py`, `apps/core/admin.py`, `apps/core/signature.py`, `templates/documents/_validation.html`*
- **SGQ → DQ — Documents qualité** : manuels qualité, procédures, SOP, manuels clients, formulaires, communiqués…
  Versions par référence, approbation signée (permission `quality.approve_qualitydocument`, rôles MB et RQ/CQ)
  qui met le document en vigueur et archive la version précédente.
  *Fichiers : `apps/quality/models.py`, `apps/quality/views.py`, `templates/quality/document_detail.html`*
- **Recherche → Cahiers de laboratoire** : registre des cahiers et entrées datées (contenu, pièces jointes).
- **Recherche → MycoLearn** : galerie de supports d'apprentissage par domaine (7 domaines créés par défaut),
  lecture des vidéos, images et PDF dans la page.
  *Fichiers : `apps/research/models.py`, `apps/research/views.py`, `templates/research/mycolearn.html`*

### Modifié

- Module **Qualité** renommé **SGQ**, en quatre sous-modules : Suivi performance, Matériels (dont la
  surveillance), Accès aux salles (dont les salles et le plan de masse, retirés du menu Administration),
  DQ — Documents qualité.
- Recherche : sous-modules **Analyses génomiques** et **Pipelines** retirés du menu (données et URL conservées).
- Fichiers téléversés : vidéos (MP4, WebM, Ogg, MOV) lues dans le navigateur ; PDF affichables dans les pages
  MYCOGEN (`X-Frame-Options: SAMEORIGIN` pour les fichiers seulement).
- Formulaires : le rédacteur ou le titulaire est pré-rempli avec l'utilisateur connecté.

---

## 2026-11-16 — Revue de code et correction de bugs

Revue complète du code serveur : moteur CRUD, enregistrement, validation, statut des échantillons, culture LJ,
automates, stock, fil d'actualité et comptes. Aucune migration de base de données n'est nécessaire.

### Corrigé — logique métier

- **Statut des échantillons et résultats « Annulé »** : un échantillon dont un résultat était annulé restait
  bloqué en « En attente de validation ». Les résultats annulés ne comptent plus ni dans le statut de
  l'échantillon ni dans l'état des analyses.
  *Fichiers : `apps/core/status.py`, `apps/core/analyses.py`*
- **Validation unitaire d'un résultat** : le bouton « Valider » acceptait un résultat annulé ou déjà validé
  (le nom du validateur et la date étaient alors écrasés). Seuls les résultats au statut « Saisi » peuvent
  désormais être validés ; sinon un avertissement s'affiche.
  *Fichier : `apps/core/crud.py`*
- **N° d'échantillon en double (saisies simultanées)** : si deux postes enregistraient le même n° au même
  moment, le second obtenait une erreur 500. Le formulaire signale maintenant que le n° vient d'être attribué
  et propose le prochain n° libre.
  *Fichier : `apps/core/register.py`*
- **Codes générés automatiquement (dont l'identifiant patient)** : deux enregistrements simultanés pouvaient
  recevoir le même code (le verrou existant ne portait que sur les lignes déjà présentes). Sous PostgreSQL,
  un verrou consultatif par table et par préfixe, libéré à la fin de la transaction, sérialise désormais
  l'attribution.
  *Fichier : `apps/core/models.py`*
- **Stock — ajustement négatif** : un ajustement d'inventaire négatif pouvait faire passer un lot sous zéro.
  Il est maintenant contrôlé comme une sortie.
  *Fichier : `apps/stock/models.py`*
- **Stock — modification d'un mouvement** : changer le lot d'un mouvement existant faussait le calcul du stock
  disponible. L'ancien mouvement n'est plus pris en compte s'il portait sur un autre lot.
  *Fichier : `apps/stock/models.py`*
- **Retraitement LJ** : deux envois simultanés du formulaire d'ensemencement pouvaient créer deux
  retraitements pour la même culture contaminée. La culture est désormais verrouillée pendant l'opération.
  *Fichier : `apps/diagnostic/lj.py`*

### Corrigé — erreurs 500 sur des paramètres invalides

Une valeur incorrecte dans l'adresse ou un formulaire (par exemple `?project=abc`) provoquait une erreur
serveur. Ces valeurs sont maintenant ignorées ou refusées proprement :

- filtres des listes (tous les modules gérés par le moteur CRUD) — `apps/core/crud.py` ;
- `?patient=` sur la page « Enregistrer » et `?pk=` de la recherche de patient — `apps/core/register.py` ;
- `?projet=` du module Validation — `apps/core/validation.py` ;
- `?instrument=` de la liste des messages automates — `apps/instruments/views.py` ;
- choix d'option d'un sondage — `apps/feed/views.py` ;
- échantillons, cultures et étuve envoyés à l'ensemencement et à la lecture LJ (l'étuve doit en outre être
  une étuve en service) — `apps/diagnostic/lj.py`.

### Sécurité

- **Redirections vers un site externe** : les paramètres de retour `next` (création d'un objet, validation,
  bascule du thème) acceptaient une adresse comme `//site-externe.com`. Ils sont limités au site lui-même
  (nouvelle fonction `safe_next`).
  *Fichiers : `apps/core/crud.py`, `apps/core/account.py`*
- **Fichiers téléversés** : un fichier HTML (par exemple un rapport bioinformatique) s'ouvrait dans le
  navigateur et pouvait exécuter du code dans la session de l'utilisateur. Seuls les images et les PDF
  s'affichent désormais ; tout autre fichier est téléchargé (en-tête `X-Content-Type-Options: nosniff`).
  *Fichier : `apps/core/views.py`*
- **Page Support** : les statuts envoyés pour les demandes de réinitialisation et les rapports de bug sont
  contrôlés par rapport à la liste autorisée.
  *Fichier : `apps/core/account.py`*
- **Relevés de température** : un envoi sans le droit d'ajout est refusé explicitement (accès interdit) au
  lieu d'être ignoré sans message.
  *Fichier : `apps/diagnostic/lj.py`*

### Ajouté

- Tests de non-régression `RobustnessTests` (`apps/core/tests.py`) : paramètres invalides, redirection
  externe refusée, résultat annulé, téléchargement des fichiers HTML. Suite complète : 85 tests, tous réussis
  (SQLite).

### Points connus, non modifiés

- **TTP des cultures MGIT** : le délai de positivité envoyé par l'automate est remplacé par le calcul
  « date du résultat − date d'ensemencement ». Comportement voulu (couvert par un test existant), conservé.
- Le verrou PostgreSQL d'attribution des codes n'a été vérifié que sous SQLite (où il est inactif) ; à
  contrôler sur le serveur de production.

---

## 2026-11-16 — Module SGQ (Qualité)

### Ajouté
- Statistiques et indicateurs de performance du laboratoire (module Qualité).

## 2026-11-13 — Déploiement serveur

### Ajouté
- Déploiement sur serveur Windows 11 + WSL2 (Ubuntu 24.04, PostgreSQL 17) : services systemd, sauvegardes.

## 2026-11-12 — Version de mise en production

### Ajouté
- Première version mise en production de MYCOGEN LIMS.

## 2026-11-03 — Création du projet

### Ajouté
- Commit initial.
