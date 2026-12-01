# SIDJILY

Application de bureau en français pour organiser des recherches sur le portail CNRC/Sidjilcom. Elle fournit une base SQLite, un gestionnaire de tâches persistant et une première intégration de session Sidjilcom manuelle.

La session utilise Playwright/Chromium dans un profil SIDJILY séparé. **L'utilisateur saisit ses identifiants lui-même dans le navigateur visible.** SIDJILY ne lit pas les mots de passe, ne récupère pas le profil Chrome personnel et ne contourne ni authentification, ni CAPTCHA, ni protection anti-bot. Une recherche réelle n'est lancée qu'après récapitulatif et confirmation explicite. Les lignes de résultats sont ensuite collectées (pages suivantes comprises), les fiches entreprise peuvent être lues, et le tout s'exporte en CSV.

## Installation (setup)

`SIDJILY-Setup-<version>.exe` installe SIDJILY sur n'importe quel PC Windows 64 bits, **Chromium inclus**
(aucun Python ni Playwright nécessaire), sans droits administrateur, dans `%LOCALAPPDATA%\Programs\SIDJILY`,
avec un raccourci dans le menu Démarrer (et sur le Bureau si coché) et une désinstallation dans
« Applications installées ». Les recherches et la connexion Sidjilcom (`%LOCALAPPDATA%\SIDJILY`) sont
conservées à la désinstallation. Pour reconstruire le setup (exe + Chromium + Inno Setup 6) :

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_setup.ps1 -OutputDir "D:\Code\Sidjily Installable"
```

## Démarrage rapide (ce PC)

Double-cliquez sur **SIDJILY** (raccourci à la racine du dossier) ou sur `dist\SIDJILY\SIDJILY.exe`.
L'exe utilise le Chromium installé par Playwright sur ce PC et les mêmes données que
`python -m sidjily.main` (`%LOCALAPPDATA%\SIDJILY`). Pour le reconstruire après une mise à jour du code :

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1
```

`SIDJILY.exe --verifier-chromium` vérifie que l'exe lance Chromium (résultat dans
`%LOCALAPPDATA%\SIDJILY\logs\verification-chromium.txt`).

**Utilisation.** « Se connecter » ouvre Chromium : connectez-vous vous-même à Sidjilcom. Ensuite Chromium
travaille hors de l'écran (menu **Paramètres › Afficher Chromium pendant les recherches** pour le voir) et
revient à l'écran si le portail redemande la connexion. Les listes du portail sont lues automatiquement.
Saisissez Personne morale/physique, Activité et Commune/Wilaya sur la page principale (« Critères avancés… »
pour les autres critères), puis « Lancer la recherche » : la barre de progression suit la recherche, les
pages, puis la lecture de chaque fiche. « Exporter Excel » produit un classeur `.xlsx` (Téléphone et Email
en couleur). Menus : Fichier (Nouvelle recherche, Exporter, Quitter), Édition (Renommer, Supprimer).

## Prérequis

- Python 3.10 ou supérieur, avec Tkinter
- Chromium géré par Playwright

## Installation et démarrage

Depuis la racine du dépôt :

```bash
python -m pip install -e .
python -m playwright install chromium
sidjily
```

Ou sans installation du paquet :

```bash
python -m pip install 'playwright>=1.48,<2'
python -m playwright install chromium
PYTHONPATH=src python -m sidjily.main
```

Sous Windows PowerShell, pour le lancement sans installation :

```powershell
python -m pip install 'playwright>=1.48,<2'
python -m playwright install chromium
$env:PYTHONPATH = "src"
python -m sidjily.main
```

Sur Linux, installez également le paquet système Tkinter (`python3-tk`) si nécessaire. Playwright peut indiquer des dépendances système manquantes selon la distribution.

## Connexion manuelle

Dans la zone **Connexion Sidjilcom**, sélectionnez **Ouvrir Sidjilcom**. Une fenêtre Chromium visible s'ouvre sur le portail officiel; SIDJILY vérifie ensuite automatiquement l'accès en ouvrant la route « Trouver une entreprise » (sans remplir ni soumettre le formulaire). Si Sidjilcom demande une connexion, saisissez vous-même vos identifiants; l'application ne lit pas les valeurs des champs d'identifiants. Après authentification, le retour à la route protégée permet au statut de passer automatiquement à « Connecté ». Le contexte persistant dédié est enregistré dans le répertoire de données utilisateur :

- Windows : `%LOCALAPPDATA%\SIDJILY\browser_profile`
- Linux : `$XDG_DATA_HOME/SIDJILY/browser_profile` ou `~/.local/share/SIDJILY/browser_profile`

La session demeure locale. **Ne partagez pas ce dossier** : il contient l'état d'authentification du navigateur. Le bouton **Déconnecter** ferme le navigateur et conserve ce profil pour le prochain lancement; il n'effectue pas de déconnexion du portail. Une reconnexion exigée par Sidjilcom est signalée à l'écran. Un fichier marqueur vide, sans identifiant ni jeton, permet de reconnaître après redémarrage qu'une connexion avait déjà réussi.

Les recherches et les journaux restent dans `sidjily.sqlite3` et `logs/` sous le même répertoire de données. Aucun mot de passe Sidjilcom n'est enregistré dans SQLite ou les journaux.

Après ouverture du navigateur, utilisez **Diagnostiquer la page**, **Analyser personnes physiques / morales**, **Accueil Sidjilcom**, **Tableau de bord** et **Trouver une entreprise** pour valider la navigation. Le diagnostic inclut les métadonnées structurelles des champs, sélecteurs CSS possibles, contraintes `required`/`readonly`, formulaires/portlet, boutons et composants dynamiques; l'analyse des modes sélectionne uniquement les deux liens de type de personne et compare leurs formulaires. Ces diagnostics n'activent pas le bouton de recherche. Les routes et limites effectivement observées sont décrites dans [docs/sidjilcom-navigation.md](docs/sidjilcom-navigation.md).

### Diagnostic réel du formulaire personne morale (Tâche 13)

Le bouton **Diagnostiquer le formulaire réel** capture, sur demande explicite, la structure de la page déjà ouverte sans naviguer, remplir, sélectionner une suggestion ni soumettre. Il compare les captures successives et fournit un rapport copiable/sauvegardable sans valeurs de champs, données d'entreprise, cookies, jetons, réponses réseau ou endpoint/API direct. Mode d'emploi PC et limites : [docs/diagnostic-formulaire-reel.md](docs/diagnostic-formulaire-reel.md).

## Recherche réelle, collecte, fiches et export

Dans le préparateur, **Lancer la recherche** est distinct de **Enregistrer le brouillon**. Toute combinaison de critères est acceptée dès qu'au moins un critère est renseigné et que chaque champ utilisé a été confirmé sur le portail. Le récapitulatif exact est présenté dans une confirmation Oui/Non; Annuler ou répondre Non ne déclenche aucune soumission.

Après confirmation, SIDJILY vérifie le mode, le portlet et formulaire parent, chaque contrôle par son suffixe DOM, les valeurs relues dans le DOM, les champs obligatoires, puis l'unique bouton **Rechercher**. Pour une autocomplétion, une seule suggestion correspondant exactement au code saisi est acceptée. Toute absence, ambiguïté, valeur différente, navigation inattendue ou problème de session arrête le parcours avant le clic.

**Listes déroulantes.** Les options (forme juridique, secteur d'activité, conformité RC, état commerçant, qualité, composants du numéro d'inscription) ne sont pas codées en dur : connectez-vous, ouvrez **Trouver une entreprise**, puis cliquez **Capturer les listes du portail**. SIDJILY lit le type et les options de chaque contrôle pour les deux modes, sans rien saisir ni soumettre, les enregistre dans SQLite et les active dans le préparateur. Un champ reste grisé tant que le portail ne l'a pas montré comme liste avec options (ou comme champ texte pour les composants non confirmés). Recapturez si le portail change ses listes.

**Collecte.** Après la soumission, les lignes du tableau de résultats sont enregistrées, puis SIDJILY parcourt automatiquement les pages suivantes (50 pages au maximum) dans le navigateur, sans relancer la recherche. Les numéros (RC, NIF), téléphones et e-mails affichés sont conservés tels quels.

**Fiches entreprise.** Par défaut (case « Lire automatiquement toutes les fiches après la recherche », cochée), SIDJILY ouvre à la suite de la collecte la fiche de chaque commerçant, par lots de 50, jusqu'au dernier : menu « Details », puis chaque onglet — Société (NIF, NIS, capital, adresses, téléphone, e-mail… préfixés par leur section), Activité Exercée, Associés Physiques et Modifications. Les tableaux des onglets donnent une colonne par en-tête (« Associes Physiques — Nom /Prénom », « Activité Exercée — Code Activité »…), les lignes étant jointes par « | » dans le même ordre d'une colonne à l'autre. Comptez environ 3 à 4 secondes par fiche. La lecture s'arrête si la session expire : reconnectez-vous puis utilisez « Lire les fiches manquantes » dans **Résultats et fiches**, qui permet aussi une lecture manuelle si la case est décochée.

**Export.** **Exporter Excel** produit un classeur `.xlsx` : Nom commercial, Raison sociale (ou Nom/Prénom), Commune/Wilaya, Téléphone, Email, Adresse, Forme et régime juridiques, Capital, Associés, Activités, NIF, NIS, puis tous les autres champs lus; en-tête figé et filtrable.

Une seule recherche peut être en cours à la fois, et une recherche donnée n'est jamais relancée : chaque nouveau lancement crée une nouvelle recherche dans l'historique. Si l'étape d'une recherche est `result_unknown`, la soumission a pu avoir lieu; vérifiez dans Chromium avant d'en lancer une autre identique. Sélectionnez la recherche et utilisez **Diagnostiquer le résultat (lecture seule)** uniquement si la page Sidjilcom est encore affichée; ce diagnostic n'envoie pas de recherche et son rapport s'ajoute à la fiche. Un échec démontré avant le clic devient `failed_before_submission` et n'est pas relancé automatiquement; un résultat non observable après le clic devient `result_unknown` et ne doit jamais être soumis de nouveau.

**Validé sur le portail réel (27/11/2026)** : capture des listes, recherche personne morale (activité + commune/wilaya), pagination, lecture de fiches et export CSV. Particularités du portail prises en compte : les cartes « Personnes physiques / morales » disparaissent une fois un formulaire affiché (SIDJILY rouvre la page), l'autocomplétion s'initialise après l'affichage du formulaire, la réponse à « Rechercher » arrive en AJAX après 10 à 20 s, et la fiche n'a pas d'URL : l'entrée « Details » du menu ouvre un nouvel onglet, lu puis refermé (le lien est conservé sous la forme `sidjilcom-fiche:get_detailpm:<identifiant>`). Les champs de fiche sont préfixés par leur section (« Siége Social — Adresse », « Local commercial — Adresse »…). **Au-delà de 300 résultats, le portail refuse d'afficher la liste** (« Résultat de la Recherche Trop Grand ! Veuillez Affiner Votre Recherche ») : SIDJILY relance alors automatiquement la même recherche avec le filtre « Période d'inscription Du / Au », du 1er janvier 1990 à aujourd'hui, de la période la plus récente à la plus ancienne et sans chevauchement : fenêtres de 10 ans, puis — uniquement pour celles encore refusées — 5 ans, 2 ans, 1 an et 6 mois. Toutes les pages de chaque fenêtre sont collectées et le rapport détaille chaque période (lignes, découpée, ou ignorée si elle reste trop grande sur 6 mois). Chaque fenêtre est une soumission réelle sur le portail. Les inscriptions antérieures à 1990 ne sont pas parcourues. « Conformité RC » et « État commerçant » sont des boutons radio : chaque nouvelle recherche coche par défaut « Oui » et « Actif » (modifiable). Une recherche « Personne physique » sur une activité d'importation (code commençant par 4, libellé « IMPORTATION » ou secteur Importation) est refusée avant soumission : la législation algérienne interdit l'importation aux personnes physiques. Ne partagez jamais votre profil navigateur, cookies, mots de passe ni jetons.

## Configuration navigateur

La configuration `SessionConfig` accepte l'URL officielle, le chemin du profil, le mode d'affichage et les temporisations. Les valeurs par défaut sont le portail officiel, le profil privé de SIDJILY et `headless=False` (navigateur visible).

Variables d'environnement facultatives :

- `SIDJILY_BROWSER_HEADLESS=true|false`
- `SIDJILY_BROWSER_PROFILE=/chemin/vers/un/profil-dedie` (hors du dépôt et différent d'un profil Chrome/Chromium personnel)
- `SIDJILY_SIDJILCOM_URL=https://sidjilcom.cnrc.dz/` (hôte HTTPS officiel seulement)

## Tests et vérification

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
python -m compileall -q src tests
```

Les tests de session injectent un navigateur simulé et n'ont besoin ni d'un compte Sidjilcom, ni d'un navigateur Playwright installé; ils n'envoient pas de requête au portail.

`tests/test_e2e_mock_portal.py` pilote en plus le vrai Chromium contre une réplique locale du portail (`tests/mock_portal.py`, données fictives servies sous l'hôte officiel sans réseau) : connexion, capture des listes, recherche avec deux autocomplétions et une liste, pagination, fiches, nouvelle recherche. Ces tests sont ignorés si Chromium n'est pas disponible (`SIDJILY_SKIP_E2E=1` pour les désactiver, `SIDJILY_TEST_CHROMIUM=<chemin>` pour indiquer un Chromium). La réplique suit la structure relevée, pas le portail réel : un écart du vrai site reste possible.

## Périmètre actuel

- Interface française : tâches locales et état de connexion Sidjilcom.
- SQLite versionnée, journalisation et reprise des tâches interrompues (socle précédent).
- Session persistante manuelle dans un profil Chromium SIDJILY dédié, avec détection prudente de connexion et d'expiration.
- Navigation de validation vers l'accueil, le tableau de bord et « Trouver une entreprise »; diagnostic des libellés visibles sans leurs valeurs.
- Recherche réelle sur confirmation avec tout critère confirmé; listes déroulantes capturées depuis le portail.
- Collecte des résultats paginés, lecture des fiches entreprise et export CSV.

Voir [docs/architecture.md](docs/architecture.md) et [docs/sidjilcom-navigation.md](docs/sidjilcom-navigation.md) pour les responsabilités, les routes relevées et les limites de validation.
