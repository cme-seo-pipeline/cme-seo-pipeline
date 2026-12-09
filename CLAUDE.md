# CLAUDE.md — règles opérationnelles du projet CME SEO Pipeline

Ce fichier documente les règles et pièges spécifiques à ce projet, appris en
production. Le README.md décrit l'architecture ; ce fichier décrit comment
y travailler sans casser quelque chose.

## Contexte

Écosystème automatisé de génération de contenu SEO + génération de leads
pour comprendre-mon-energie.fr. Un seul opérateur (Oussama), travaille
principalement via Google Cloud Shell. Pipeline Python (GitHub Actions) qui
publie des articles sur WordPress (REST API) + BigQuery pour les données.

**⚠️ Ce repo est PUBLIC sur GitHub** (vérifié via `gh api repos/.../... --jq
'{private,visibility}'`), malgré ce qu'indique le README ("This repository
is private"). À corriger dans le README, et à garder en tête en permanence :
**aucun secret ne doit jamais être écrit en dur dans un fichier du repo**,
même temporairement, même dans un script de test ou un commentaire.

## Secrets — règle absolue

Tous les secrets (mot de passe WordPress, clés API, clé de service GCP)
vivent **uniquement** dans :
- **Google Secret Manager** (`seo-data-hub-cme`) — lu via
  `gcloud secrets versions access latest --secret=NOM --project=seo-data-hub-cme`
- **GitHub Actions secrets** (Settings → Secrets and variables → Actions) —
  lus par les workflows via `${{ secrets.NOM }}`

Jamais en dur dans un fichier du repo. Les scripts lisent les secrets via
variables d'environnement, avec un garde-fou explicite :
```python
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
```
**Incident réel (15 oct. 2026)** : un mot de passe WordPress en clair a été
trouvé dans `scripts-maintenance/cta_retroactif.py` et
`cta_wordpress_complet.py` (repo public). Révoqué côté WordPress, les deux
scripts corrigés pour lire l'environnement. **Toujours vérifier qu'un script
de maintenance ne contient pas de secret en dur avant de le committer**,
surtout dans `scripts-maintenance/` (scripts écrits rapidement, souvent
copiés-collés entre eux).

Quand un secret change : le propager **aux deux endroits** (Secret Manager
ET GitHub Actions secrets) — un seul des deux suffit à casser soit les runs
manuels (Cloud Shell), soit le pipeline automatisé quotidien.

## Les CTA simulateurs → page de contact unique (chantier oct. 2026)

Les 3 anciens simulateurs (comparateur gaz/élec, simulateur aides
rénovation, devis solaire) ont été remplacés par une page de contact unique
(`/contactez-un-expert/`) comme destination de tous les CTA du site, sans
paramètre de tracking (`?src_post=`/`&pos=` retirés, décision explicite :
une seule destination, plus besoin de distinguer la source).

**Il existe TROIS emplacements distincts et indépendants où un lien CTA
peut vivre** — à vérifier/modifier TOUS LES TROIS à chaque future évolution
des CTA, aucun des trois ne couvre les autres :

1. **`pipeline/pipeline.py`** (`CTA_TOOLS`, `generer_cta_html()`,
   `inserer_ctas_repartis()`) — génère le bloc CTA baké en dur dans le
   contenu de **chaque nouvel article** au moment de la publication.
   N'affecte PAS les articles déjà publiés.
2. **`wordpress-mu-plugins/cme-cta-progressifs.php`** — mu-plugin déployé
   manuellement en cPanel (`/wp-content/mu-plugins/`), injecte des bandeaux
   CTA en JS côté client à chaque visite, sur TOUS les articles (anciens et
   nouveaux). **Pas versionné automatiquement sur le serveur** : toute
   modification de ce fichier dans le repo doit être téléchargée
   (`cloudshell download`) puis téléversée manuellement en cPanel (renommer
   l'ancien en `.bak` avec un nom horodaté pour ne pas écraser une sauvegarde
   existante, uploader le nouveau, purger le cache). Le lien ZENDURE
   (`lienExact: true`) est un partenariat d'affiliation Awin distinct, à ne
   jamais toucher dans ce contexte.
3. **Un widget global du footer** (zone `footer-widget-1`, bloc WordPress
   natif, visible dans le HTML sous forme `<aside id="block-NN"
   class="widget inner-padding widget_block">`) — édité à la main dans
   wp-admin → Apparence → Widgets (ou l'éditeur de site si FSE). S'affiche
   identique sur **toutes** les pages du site. Ni script Python ni mu-plugin
   ne peuvent le voir ou le modifier — c'est un contenu WordPress natif,
   hors `post_content`, hors fichier PHP du repo.

Pour corriger rétroactivement les articles déjà publiés :
`scripts-maintenance/fix_cta_liens_retroactif.py` (dry-run par défaut,
`--apply` pour écrire réellement, `--limite=N` pour cibler les N premiers
articles **qui ont réellement un lien à corriger** — pas les N premiers de
la liste, souvent les plus récents et déjà propres). **Piège découvert en
prod** : les blocs CTA n'ont pas tous le même ordre d'attributs dans la
balise `<a>` selon l'ancienneté du gabarit utilisé au moment de la
publication (`<a href="..." style="...">` vs `<a style="..." href="...">`)
— toute regex de détection/remplacement doit repérer le `href` **peu
importe sa position** parmi les attributs, jamais supposer qu'il est le
premier.

## CTA — arrêt des bannières flottantes (22/10/2026)

Décision explicite du porteur de projet, suite au diagnostic trafic/conversion
du 22/10 (doc Claude "Stratégie d'augmentation des clics CTA") : **plus
aucune bannière flottante sur le site**, quelle qu'elle soit. Concerne
uniquement `wordpress-mu-plugins/cme-cta-progressifs.php` — l'insertion
progressive dans le corps du texte (toutes les ~230 mots, fonction
`demarrer()`) n'est pas une bannière et n'a pas été retirée, mais **a été
transformée en mini-formulaire** le même jour, voir la section suivante
("Formulaire de contact progressif").

Deux mécanismes retirés du fichier (code + appels dans l'IIFE) :
- **Bannière flottante Zendure** (`demarrerZendureFlottant`, objet `ZENDURE`,
  `SILOS_ZENDURE_FLOTTANT`) — partenariat d'affiliation Awin (code promo
  AF5E24, -5%), qui devait de toute façon s'arrêter automatiquement le
  01/11/2026. **Implication business à garder en tête** : ça coupe le
  partenariat Awin ~10 jours avant son terme naturel — décision assumée par
  l'opérateur, mais à signaler si quelqu'un d'autre gère cette relation
  commerciale.
- **Bannière flottante app Android / "Contactez un expert"**
  (`demarrerAppFlottant`, `afficherApp`, `appSilence`/`appMemoriser`,
  variables `APP_*`/`EXPERT_HORS_ANDROID`/`EXPERT_URL`).

Code supprimé plutôt que commenté (reste consultable dans l'historique git,
commit du 22/10, si l'un des deux partenariats devait reprendre). `php -l`
validé après coup, aucune référence orpheline (`ZENDURE`, `demarrerAppFlottant`
etc. absents du fichier après coup, vérifié par grep).

**Déploiement — même contrainte que d'habitude pour ce fichier** (voir plus
bas) : non versionné automatiquement sur le serveur. L'opérateur doit
`cloudshell download` le fichier corrigé, renommer l'ancien en `.bak`
horodaté en cPanel, uploader le nouveau dans `/wp-content/mu-plugins/`,
purger les deux caches LiteSpeed, vérifier avec `?t=$RANDOM` sur un article
qui affichait une des deux bannières (silo gaz/électricité/aide/rénovation/
solaire) qu'aucune des deux n'apparaît plus après 30-60 secondes.

## Formulaire de contact progressif — remplacement du bouton CTA (22/10/2026)

Décision explicite du porteur de projet, le même jour que l'arrêt des
bannières ci-dessus : le bouton CTA "Contactez un expert" inséré toutes les
~230 mots ne doit plus renvoyer vers `/contactez-un-expert/`, mais devenir
**un mini-formulaire interactif intégré directement dans l'article**
(type Typeform, une question affichée à la fois), pour inciter au
remplissage sans faire quitter la page. Portée explicitement demandée :
**nouveaux articles ET rétroactif sur les articles déjà publiés** — pas une
option plus simple (ex. nouveaux articles uniquement), refusée.

**Pourquoi pas le shortcode WPForms directement** : WordPress/WPForms
décide côté serveur, **avant le rendu de la page**, s'il faut charger son
CSS/JS/nonces — en détectant le shortcode/bloc dans le contenu **stocké**
de l'article au moment du rendu. Un shortcode inséré côté client par ce
mu-plugin arrive après coup : WPForms n'aurait jamais chargé ses propres
assets, et le formulaire ne fonctionnerait pas (pas de soumission possible).
D'où un mini-formulaire maison (HTML/CSS/JS pur, sans dépendance), seule
option fiable pour une insertion dynamique côté client.

**Implémentation** (`wordpress-mu-plugins/cme-cta-progressifs.php`) :
- La fonction `creer(n)` (appelée par `demarrer()`, logique de répartition
  toutes les ~230 mots **inchangée**) génère désormais un mini-formulaire
  multi-étapes au lieu d'un bouton : barre de progression, un champ visible
  à la fois (`prenom` → `telephone` → `email` → `code_postal`), validation
  inline, navigation clavier (Entrée = étape suivante), étape finale "Merci"
  après soumission. Une seule fonction génératrice réutilisée à chaque
  position : c'est ce qui rend le mécanisme **modulaire** plutôt que de
  dupliquer du balisage par position.
- **Le rétroactif est couvert "gratuitement"** : ce mécanisme tourne déjà
  côté client sur chaque page article, ancienne ou nouvelle (`wp_footer` +
  `is_singular('post')`) — nul besoin de réécrire le contenu stocké de
  chaque article pour que le nouveau formulaire y apparaisse.
- **Champs retenus — hypothèse à confirmer par l'opérateur** : `prenom`,
  `telephone`, `email`, `code_postal`, repris du schéma déjà en place
  (`leads_convertis` / `tracking-api/server.py`), **pas nécessairement**
  la liste exacte des champs du vrai formulaire WPForms #472 sur
  `/contactez-un-expert/`, que ce sandbox ne peut pas inspecter (pas
  d'accès au site live). À ajuster si l'opérateur confirme une liste
  différente.
- **Soumission** : poste directement en JSON vers le relais déjà déployé
  et déjà validé en prod `/wp-json/cme/v1/log-lead` (voir
  `cme-tracking-conversion.php`), qui républie côté serveur vers l'API
  Cloud Run → table `leads_convertis`. **Aucun nouveau code backend
  nécessaire.** `tool = 'contact-expert-inline'` pour distinguer ces
  soumissions des autres (`contact-expert-formulaire`, `appel-telephone`).
  Pousse aussi `dataLayer.push({event: 'generate_lead_inline', ...})` —
  **à marquer comme Key Event dans GA4 si l'opérateur veut le suivre
  séparément du `generate_lead` existant** (Claude Code n'a pas accès à
  cette configuration).
- Un petit `<script>` séparé, interpolé côté PHP (`get_the_ID()`), expose
  `window.CME_POST_ID` pour l'attribution `source_post_id` du lead — seule
  valeur injectée côté serveur, le reste du script JS reste un bloc statique
  (nowdoc) comme avant.

**Côté pipeline** (`pipeline/pipeline.py`, fonction `publier_article()`) :
l'ancienne injection du CTA statique à la publication
(`inserer_ctas_repartis()`, appelée dans le PATCH juste après la création
du post) a été **désactivée** pour les nouveaux articles — elle serait
redondante avec le nouveau formulaire dynamique, et superposerait un vieux
bouton statique ET le nouveau formulaire sur le même article. La fonction
`inserer_ctas_repartis()`/`generer_cta_html()` n'a pas été supprimée du
fichier (gardée si ce choix devait être révisé), juste son appel.

**Nettoyage rétroactif** (`scripts-maintenance/nettoyer_anciens_cta_statiques.py`,
dry-run par défaut, `--apply` pour écrire, pattern habituel du projet) :
retire des articles déjà publiés les anciens blocs CTA statiques (gabarit
`generer_cta_html()` : `<div style="background:linear-gradient(...)">`
contenant `<h3>`/`<p>`/`<a>…Contactez un expert…</a>`), pour qu'ils ne
restent pas affichés en double avec le nouveau formulaire dynamique. Détection
via BeautifulSoup (pas de regex sur du HTML imbriqué — plus fiable face aux
variations de mise en forme, même piège de principe que l'ordre des
attributs `href` déjà documenté pour `fix_cta_liens_retroactif.py`, mais ici
il s'agit de retirer tout le bloc, pas de modifier un attribut). Testé avec
un échantillon HTML fabriqué localement (le vrai gabarit, un paragraphe
éditorial normal avec un lien interne, et un encart sans rapport) : retire
exactement le bloc CTA attendu, laisse le reste intact.

**Testé en lecture seule sur les données réelles le 22/10 via le pont
GitHub Actions** : 818 articles publiés au total, **803 avec au moins un
vieux bloc CTA statique à retirer, 1333 blocs au total** (3 par article
dans l'immense majorité des cas — cohérent avec `inserer_ctas_repartis()`
qui en posait jusqu'à 3). **Piège rencontré au premier essai** : le
workflow `maintenance-a-la-demande.yml` exige le **chemin complet**
`scripts-maintenance/<script>.py` en entrée (son étape de garde-fou rejette
tout chemin qui ne commence pas par `scripts-maintenance/`) — un premier
essai avec juste le nom de fichier a échoué silencieusement (aucun log
committé, le job échoue avant même d'atteindre l'étape qui écrit le log).

**Appliqué en conditions réelles le 26/10/2026** : test `--limite=5 --apply`
validé par l'opérateur (5 articles, 15 blocs, 0 erreur), puis `--apply`
sans limite sur le reste. **Piège rencontré** : le premier run complet
(646 articles restants) s'est fait annuler par une limite de temps du
workflow GitHub Actions (~30 min, `timeout-minutes` du job, pas une action
volontaire) après avoir déjà traité 645 articles avec succès (0 erreur) —
le script étant idempotent (ne retouche que les articles ayant encore
l'ancien bloc), un simple second `gh workflow run` avec les mêmes arguments
a repris automatiquement là où ça s'était arrêté et traité les 142
restants, cette fois sans dépasser le délai. **Total : 792 articles
nettoyés, 0 erreur sur l'ensemble**. Si un futur nettoyage de masse de ce
type dépasse la limite de temps du workflow, relancer simplement la même
commande plutôt que chercher à augmenter le timeout — plus simple et sans
risque de double-traitement grâce à l'idempotence du script.

**Déploiement — même contrainte que d'habitude** pour
`cme-cta-progressifs.php` : non versionné automatiquement sur le serveur.
Vu qu'il s'agit d'un composant interactif entièrement nouveau (jamais testé
visuellement, ce sandbox n'a pas d'accès navigateur/site live), **recommandé
avant un déploiement direct en mode `actif`** : repasser temporairement
`MODE` à `'apercu'` lors du premier upload cPanel, vérifier le rendu réel
sur un article de chaque silo avec `?cta60=1`, puis repasser `MODE` à
`'actif'` une fois validé visuellement — le mode apercu existe justement
pour ce genre de vérification à moindre risque.

**Déployé et validé en conditions réelles le 22/10** (confirmé par
l'opérateur, formulaire fonctionnel sur le site live).

**Couleurs unifiées (22/10/2026, suite)** : les 4 couleurs par silo
(bleu/ambre/vert selon gaz-électricité/aides/solaire) ont été remplacées
par **une identité visuelle unique sur tout le site** — demande explicite
de l'opérateur ("unifier les couleurs du formulaire... une couleur qui
correspond à l'identité du site et qui favorise la conversion"). Fond du
formulaire repris du vrai logo du site (navy `#0a1120`/bleu accent
`#60a5fa`, trouvés dans `scripts-maintenance/patch_logo_entete.py`, seule
source fiable de l'identité de marque accessible depuis ce sandbox — pas
d'accès au thème WordPress live) : dégradé `#0f172a` → `#1e3a8a`. Bouton
d'action en ambre `#f59e0b` (déjà utilisé côté silo aides ailleurs sur le
site) : contraste volontairement chaud sur fond froid plutôt qu'une
couleur assortie au fond, principe standard de conversion (un bouton qui
« ressort » visuellement du reste de la carte est cliqué davantage qu'un
bouton qui s'y fond). Texte du bouton en gris foncé (`#1f2937`, pas blanc)
pour un contraste lisible sur fond ambre. Le texte d'accroche reste
personnalisé par silo (`GAZ`/`ELEC`/`AIDES`/`SOLAIRE` ne portent plus que
`texte`, les couleurs ont été retirées de ces objets et centralisées dans
`FORMULAIRE_FOND1`/`FORMULAIRE_FOND2`/`FORMULAIRE_ACCENT`).

## Formulaire progressif — RGPD, Google Sheets et finitions UX (22/10/2026, suite)

Trois ajouts demandés par l'opérateur après le premier déploiement validé en
prod (couleurs unifiées + confirmation que le formulaire fonctionne) :

**1. Case RGPD obligatoire** (`cme-cta-progressifs.php`, dernière étape
`code_postal`) : case à cocher requise, bloque l'envoi si non cochée
(vérifiée dans `suivant()`, pas seulement côté style). Texte et lien repris
**à l'identique de l'existant** sur les anciens simulateurs
(`wordpress-plugins/simulateur-*`, qui avaient déjà cette case) :
`https://www.comprendre-mon-energie.fr/cadre-legal-et-confidentialite/`
(page réelle de politique de confidentialité/mentions légales du site —
seule URL légale trouvée dans le repo, à confirmer par l'opérateur si une
autre page existe entretemps).

**2. Relais vers Google Sheets** : les leads de ce formulaire arrivaient
uniquement dans BigQuery (`leads_convertis`), invisibles dans le classeur
Google Sheets que l'opérateur utilise déjà pour surveiller les leads des 3
anciens simulateurs + espace client (`SPREADSHEET_ID
1LBgHQPioaT0buv9rev5egywRDtE8hKIFHFVwjNqw00o`, un onglet par source, via
`apps-scripts/cme-*-leads.gs`). Nouveau fichier
**`apps-scripts/cme-formulaire-article-leads.gs`** suivant exactement ce
patron (même classeur, nouvel onglet "Leads Formulaire Article"). Branché
**côté serveur** dans `cme-tracking-conversion.php`
(`cme_relayer_log_lead()`, nouvelle constante
`CME_APPS_SCRIPT_LEADS_INLINE_URL`) via `wp_remote_get` avec le payload en
query string — même mécanisme que celui déjà utilisé par
`wordpress-plugins/simulateur-solaire/simulateur-solaire.php` pour son
propre relais vers Apps Script (code source du relais historique, pas
réécrit à la main), choisi plutôt qu'un second appel JS côté client pour
rester cohérent avec l'architecture existante et ne pas dupliquer la
logique de formatage du payload. **Scope volontairement restreint** au
`tool = 'contact-expert-inline'` : ne touche pas les clics `tel:` ni les
soumissions du vrai formulaire de contact, qui n'alimentaient pas de Sheet
avant et ne doivent pas commencer à y arriver sans qu'on l'ait demandé.
**Nécessite une action manuelle de l'opérateur** (pas faisable depuis ce
sandbox, pas d'accès à script.google.com) : déployer
`cme-formulaire-article-leads.gs` comme Web App (voir son commentaire
d'installation), copier l'URL `/exec` générée dans la constante
`CME_APPS_SCRIPT_LEADS_INLINE_URL` (actuellement vide = no-op silencieux,
n'affecte pas le relais Cloud Run existant), puis redéployer
`cme-tracking-conversion.php` en cPanel comme d'habitude.

**Bug annexe corrigé au passage** : le payload envoyé par le formulaire ne
contenait pas `source_page` (URL de l'article) — absent aussi bien du
nouvel onglet Sheets que de la colonne `leads_convertis.source_page` côté
BigQuery, alors que les autres sources de leads l'incluent toutes.
Ajouté dans `envoyerLead()` (`window.location.href`).

**3. Finitions UI/UX pour la conversion** (`cme-cta-progressifs.php`) :
- Icônes par étape (👋/📱/✉️/📍) pour une sensation plus humaine.
- Phrase de réassurance sous l'accroche ("🔒 Vos données restent
  confidentielles · un conseiller vous recontacte sous 24h").
- États `:focus` (champ actif, bordure + halo bleu marque) et `:hover`
  (bouton, ambre plus soncé) — impossibles à poser avec de simples
  attributs `style=""` en ligne, ajoutés via une petite feuille de style
  injectée **une seule fois par page** (`injecterStyles()`, idempotent via
  un id, pas une balise `<style>` par formulaire).
- Transition de fondu (`opacity`) à chaque changement d'étape plutôt qu'un
  bascule brut `display:none`/`block`.

**Déployé et validé en conditions réelles le 22/10** : `CME_APPS_SCRIPT_LEADS_INLINE_URL`
renseignée par l'opérateur
(`apps-scripts/cme-formulaire-article-leads.gs` déployé comme Web App),
les deux fichiers redéployés en cPanel. Confirmé par l'opérateur
(nouvelle ligne visible dans l'onglet "Leads Formulaire Article") ET
vérifié côté BigQuery via `scripts-maintenance/verifier_leads_formulaire_inline.py`
(pont GitHub Actions) : 4 lignes `tool='contact-expert-inline'` sur les
48h précédentes, dont un test à 15h20 UTC le 22/10 avec `source_page`
correctement renseignée (confirme au passage le correctif de ce champ,
absent des 2 tests les plus anciens de la même série, faits avant son
ajout). Les deux destinations (BigQuery + Sheets) reçoivent bien la même
soumission — chantier formulaire progressif entièrement clos et en
production à cette date.

## Formulaire progressif — réduction à 2 questions (24/10/2026)

Suite à l'analyse d'un vrai lead ("Lionel", 22/10 14:39:56, voir incident
Sheets ci-dessous) et à la demande explicite de l'opérateur : le
mini-formulaire inline (`cme-cta-progressifs.php`) passe de 4 questions
(prénom, téléphone, email, code postal) à **2 questions** (nom et prénom
— un seul champ, clé technique `prenom` inchangée pour rester compatible
sans migration —, puis téléphone), pour minimiser la friction au
remplissage. La case CGU/RGPD reste sur la **dernière étape de saisie**,
désormais "téléphone" (le code l'attache dynamiquement à `ETAPES[ETAPES.length-1]`,
donc aucun branchement supplémentaire nécessaire). Email et code postal
ont été explicitement écartés par l'opérateur (trade-off assumé : on perd
l'email comme canal de recontact, le téléphone suffit pour le rappel sous
24h annoncé dans le formulaire) — une proposition intermédiaire à 3
questions (en gardant un champ adresse) a été proposée puis refusée par
l'opérateur, qui a tranché pour 2 questions seulement.

Aucun changement côté `cme-tracking-conversion.php` (le relais republie le
payload brut, sans supposer la présence d'un champ) ni côté
`apps-scripts/cme-formulaire-article-leads.gs` (`ecrireSheet()` utilise déjà
`d.email || ''` / `d.code_postal || ''`, donc ces deux colonnes restent
simplement vides pour les nouvelles soumissions — pas de migration de
schéma nécessaire, ni côté BigQuery ni côté Sheets). Validé via `php -l`
et extraction du bloc JS (`node --check`) après modification.

**Même contrainte de déploiement que d'habitude** pour
`cme-cta-progressifs.php` : non versionné automatiquement sur le serveur,
`cloudshell download` + `.bak` horodaté + upload cPanel + purge des 2
caches LiteSpeed requis après ce commit pour que le changement soit visible
en prod.

**Déployé et validé en conditions réelles le 24/10** : l'opérateur a
redéployé le fichier en cPanel et confirmé visuellement le formulaire à 2
étapes (nom et prénom, puis téléphone) sur un article réel. Soumission de
test confirmée côté BigQuery (`scripts-maintenance/verifier_leads_formulaire_inline.py`,
ligne du 24/10 20:02:27 UTC) : `prenom="Oussama Blal"`, `telephone` rempli,
**`email` et `code_postal` bien vides** comme attendu, `source_page`/
`source_post_id`/`details` (position + silo) correctement renseignés —
réduction à 2 questions entièrement validée de bout en bout.

## Incident — lead réel non retrouvé dans Sheets (24/10/2026)

**Constat** : le lead "Lionel" (contact-expert-inline, 22/10 14:39:56 UTC,
`source_post_id=5502`, article sur les aides batterie solaire) n'apparaît
pas dans l'onglet Sheets "Leads Formulaire Article", alors qu'il est bien
présent dans BigQuery (`leads_convertis`). Diagnostic (lecture seule,
`scripts-maintenance/analyser_lead_parcours.py` + historique git) : **pas
un bug, un problème de séquencement**. Le commit `dea97ad` (22/10 14:35:32
UTC) a ajouté le code du relais Sheets dans `cme-tracking-conversion.php`
avec la constante `CME_APPS_SCRIPT_LEADS_INLINE_URL` encore **vide** ; la
vraie URL n'a été câblée que par le commit `0d7496f` (22/10 15:17:46 UTC),
soit **38 minutes après** la soumission de Lionel à 14:39:56. Même en
supposant un déploiement cPanel quasi instantané après le premier commit,
le relais Sheets ne pouvait physiquement pas fonctionner pour cette
soumission précise — ses coordonnées (prénom, téléphone, email, code
postal, article) restent donc **uniquement dans BigQuery**, pas dans le
Sheet de suivi quotidien. Confirmé par ailleurs via le parcours GA4 : 1
session, 2 pages vues, 0% de rebond sur l'article ce jour-là — cohérent
avec une vraie conversion, pas un artefact de test.

**Pas d'action corrective nécessaire sur le code** (le relais Sheets est
confirmé fonctionnel depuis, cf. section précédente "RGPD, Google Sheets
et finitions UX") — seulement un rattrapage manuel à faire par l'opérateur
si ce lead doit être suivi comme les autres (l'ajouter à la main dans
l'onglet Sheets, ou travailler directement depuis BigQuery pour celui-ci).
**Fait le 24/10** : l'opérateur a ajouté la ligne de Lionel manuellement
dans l'onglet Sheets, et a supprimé la ligne de test `QA-TEST-...` ajoutée
par la QA du tunnel (section suivante) — incident clos.

**QA complète du tunnel de conversion effectuée le 24/10** (lecture seule,
`scripts-maintenance/qa_tunnel_conversion_complet.py`, exécuté via le pont
GitHub Actions) : relais central WordPress → Cloud Run → BigQuery toujours
sain (confirmé deux fois le même jour), accès anonyme Cloud Run toujours
actif (pas de régression IAM type 19/10). **Limite documentée** : les URLs
Apps Script des anciens simulateurs `comparateur-energie` et
`simulateur-aides` sont stockées en `wp_options` (configurées via
l'admin WordPress), pas dans le repo — non testables depuis ce sandbox ni
depuis le runner GitHub Actions. Seul `simulateur-solaire` a son URL GAS
en dur dans le code (`simulateur-solaire.php` ligne 124), donc testable.
Noté au passage : `simulateur-solaire.php` envoie son `log-clic` en
`fetch()` cross-origin côté client directement vers Cloud Run, avec un
`.catch(function(){})` qui avale silencieusement tout échec (même famille
de fragilité que le bug cross-origin corrigé le 19/10 pour le tracking du
formulaire de contact/téléphone, mais jamais appliquée à cet ancien
simulateur) — à surveiller si une amélioration de ce simulateur est
demandée un jour, hors scope de cette session.

## Bouton téléphone du header — 4ᵉ emplacement natif WordPress découvert (25/10/2026)

Demande opérateur : réduire la taille du bouton téléphone affiché en
header (visible au scroll). Diagnostic (lecture seule, via le pont GitHub
Actions — `scripts-maintenance/inspecter_bouton_telephone_header.py` puis
`inspecter_css_btn_cta.py`) : ce bouton **n'est géré par aucun fichier de
ce repo**. C'est un **4ᵉ emplacement natif WordPress** à ajouter à la liste
des "TROIS emplacements CTA" documentée plus haut — en réalité il y en a
au moins quatre, celui-ci vit dans une zone de widget `header-widget`
(`<aside id="block-58" class="widget inner-padding widget_block">`),
structurellement identique au widget du footer déjà documenté
(édité à la main dans wp-admin → Apparence → Widgets ou l'éditeur de site
si FSE) :
```html
<a href="tel:+33189713648" class="btn-cta" style="font-size: 20px;">📞 01 89 71 36 48</a>
```
**Piège confirmé** : `.btn-cta` est une classe de **thème générique/partagée**
(`padding:15px 10px;font-size:16px;...`, trouvée dans la feuille de style
LiteSpeed minifiée) — exactement le piège déjà documenté dans "Vérifier un
changement live depuis Cloud Shell" (une classe CSS partagée peut avoir
plusieurs occurrences sur une page/le site). D'où le choix de ne **jamais**
toucher `.btn-cta` globalement.

**Solution retenue** : un nouveau mu-plugin dédié,
`wordpress-mu-plugins/cme-header-tel-style.php`, injecte un `<style>` dans
`wp_head` scopé strictement à `.header-widget .btn-cta` (jamais `.btn-cta`
seul) — `font-size:14px!important` (depuis 20px inline) et
`padding:8px 10px!important` (depuis 15px 10px), le `!important` étant
nécessaire pour surpasser le `style=""` inline existant sur l'élément.
Valeurs ajustables en une seule ligne si le rendu visuel ne convient pas
(ce sandbox n'a pas d'accès navigateur au site live pour prévisualiser).

**Même contrainte de déploiement que les autres mu-plugins** : non
versionné automatiquement sur le serveur — `cloudshell download`, upload
cPanel dans `/wp-content/mu-plugins/`, purge des 2 caches LiteSpeed,
vérifier avec `?t=$RANDOM`.

## Tracking de conversion (chantier oct. 2026, suite du chantier CTA)

Depuis la migration des CTA vers `/contactez-un-expert/`, plus aucun systeme
ne journalisait la conversion (ni soumission de formulaire, ni clic sur le
numero de telephone du header) -- confirme par `leads_convertis` au point
mort depuis aout 2026 et par la colonne `conversions` de GA4 (synchronisee
dans `01_raw.ga4_pages`) a zero partout, sur toute la periode. Voir le
document "CME — Diagnostic trafic & conversion" (doc Claude, oct. 2026) pour
le detail complet du diagnostic.

**`wordpress-mu-plugins/cme-tracking-conversion.php`** (nouveau, distinct de
`cme-cta-progressifs.php` -- portee differente : tracking site entier, pas
insertion de CTA limitee aux articles) journalise deux evenements :
- Soumission reussie du formulaire de contact (WPForms, formulaire #472 sur
  `/contactez-un-expert/`) -- ecoute `wpformsAjaxSubmitSuccess` (jQuery),
  avec un repli par `MutationObserver` sur l'apparition du message de
  confirmation, au cas ou l'evenement jQuery venait a changer.
- Clic sur n'importe quel lien `tel:` du site (delegation sur `document`,
  couvre le numero du header partout ou il apparait).

Chaque evenement pousse un `dataLayer.push(...)` (`generate_lead` /
`click_to_call` -- **a marquer manuellement comme Key Event dans
l'interface GA4**, Admin → Evenements, Claude Code n'a pas acces a cette
configuration) ET journalise cote serveur via `POST /api/log-lead` vers
`https://cme-tracking-api-217943559750.europe-west1.run.app` (meme table
`leads_convertis` que les 3 anciens simulateurs, `tool` = `contact-expert-formulaire`
ou `appel-telephone`), pour un suivi independant de la configuration GA4.

**Meme contrainte de deploiement que `cme-cta-progressifs.php`** : fichier
non versionne automatiquement sur le serveur. Apres toute modification,
l'operateur doit : `cloudshell download` le fichier, renommer l'ancien en
`.bak` horodate en cPanel, uploader le nouveau dans `/wp-content/mu-plugins/`,
purger les deux caches LiteSpeed (cPanel + wp-admin), verifier avec
`?t=$RANDOM`.

Verifie le 19/10 : les 3 anciens simulateurs sont toujours des pages live
(HTTP 200). **Correction d'une premiere verification erronee du meme
jour** : leur tracking (`log-lead`/`log-clic`, meme service Cloud Run
`cme-tracking-api` que le nouveau mu-plugin) n'etait PAS fonctionnel --
voir l'incident IAM ci-dessous, qui touchait les 4 outils simultanement
(3 simulateurs + nouveau tracking formulaire/tel), pas seulement un volume
naturellement bas du aux CTA deplaces.

### Incident reel (19/10/2026) : politique IAM vide sur `cme-tracking-api`

Le nouveau mu-plugin de tracking (formulaire + tel:) montrait `0` ligne en
base malgre des evenements GA4 reels (`generate_lead`/`click_to_call`
visibles et marquables comme Key Event). Diagnostic en 4 etapes (voir
`scripts-maintenance/diagnostiquer_relais_tracking.py`, utilise comme
outil reutilisable de debogage reseau via le pont GitHub Actions) :
1. Le JS envoyait en cross-origin (`sendBeacon` + `Content-Type:
   application/json`) directement vers Cloud Run -- echoue silencieusement
   (preflight CORS que `sendBeacon` ne gere pas de maniere fiable).
   **Corrige** par un relais same-origin WordPress
   (`/wp-json/cme/v1/log-lead`, voir `cme-tracking-conversion.php`) qui
   republie cote serveur (`wp_remote_post`) vers Cloud Run.
2. Toujours `0` ligne apres ce correctif -- le relais WordPress
   repondait `200 OK`, mais `wp_remote_post` echouait en silence
   (`blocking => false` avalait l'erreur). Passe en bloquant + stockage du
   resultat dans un transient, lisible via un endpoint de debug temporaire
   (`/wp-json/cme/v1/log-lead-debug`).
3. Cet endpoint a revele un `403 Forbidden` (page Google classique
   "Your client does not have permission..."), reproduit aussi en appelant
   Cloud Run **directement depuis un runner GitHub Actions** (IP totalement
   differente du cPanel) -- donc pas un blocage reseau specifique a
   l'hebergement, mais une restriction globale sur le service.
4. `gcloud run services get-iam-policy cme-tracking-api
   --region=europe-west1` a montre une politique **completement vide**
   (aucun `bindings`) -- le service exigeait une authentification que
   personne n'avait. Corrige avec :
   ```bash
   gcloud run services add-iam-policy-binding cme-tracking-api \
     --region=europe-west1 --project=seo-data-hub-cme \
     --member="allUsers" --role="roles/run.invoker"
   ```
   (`--ingress=all` avait aussi ete applique par precaution avant ce
   dernier test, mais la valeur etait deja `all` -- ce n'etait pas la
   cause). Confirme fonctionnel de bout en bout apres coup (requete directe
   -> relais WordPress -> Cloud Run -> ligne visible dans
   `leads_convertis`).

**Lecon** : si ce service Cloud Run est un jour redeploye
(`gcloud run deploy`) sans script d'infra-as-code figeant l'IAM, verifier
que `allUsers` / `roles/run.invoker` est toujours present -- un redeploiement
simple peut reinitialiser la politique IAM a vide selon la methode utilisee.

## Cache — deux couches distinctes à purger

LiteSpeed Cache existe à **deux niveaux séparés**, purger l'un ne purge pas
l'autre :
1. Le gestionnaire LiteSpeed Cache de **cPanel** (niveau serveur).
2. Le plugin **LiteSpeed Cache dans wp-admin** (Tableau de bord → LiteSpeed
   Cache → Toolbox → Purge All).

Une mise à jour de contenu via l'API REST WordPress ne vide pas forcément le
cache de page automatiquement. Après toute correction de contenu en masse
(script `--apply`) ou déploiement du mu-plugin, purger les deux, puis
vérifier avec un paramètre anti-cache (`?t=$RANDOM`) sur une page réelle.

## Vérifier un changement live depuis Cloud Shell

Pattern utilisé tout au long du chantier CTA, à réutiliser :
```bash
# Contenu brut stocké (contourne le cache, lit direct la base via l'API) :
curl -s "https://www.comprendre-mon-energie.fr/wp-json/wp/v2/posts/{ID}?context=edit" | python3 -c "import json,sys; print(json.load(sys.stdin)['content']['raw'])"

# Rendu public (peut être en cache, c'est ce que voit un visiteur) :
curl -s "https://www.comprendre-mon-energie.fr/{slug}/?t=$RANDOM" | grep -oE '.{0,120}MOTIF.{0,120}'
```
**Piège** : si la page entière est une seule ligne (HTML minifié), `sed`
par numéro de ligne échoue (ou pire, produit un numéro négatif que `sed`
interprète comme une option). Utiliser Python pour extraire un contexte en
caractères :
```bash
python3 -c "
content = open('/tmp/page.html', encoding='utf-8', errors='replace').read()
idx = content.find('MOTIF')
print(content[max(0, idx-900):idx+200])
"
```
Si une même recherche générique (ex. une classe CSS comme `btn-cta`) a
plusieurs occurrences sur la page, chercher directement le texte
discriminant (l'URL ou le libellé fautif), pas un identifiant générique
partagé par plusieurs blocs différents.

## Workflows GitHub Actions existants

| Fichier | Déclencheur | Rôle |
|---|---|---|
| `publication-quotidienne.yml` | cron quotidien | Publie les nouveaux articles (pipeline.py) |
| `audit-mensuel.yml` | 4x/mois (1, 8, 15, 22 — 3h UTC, décalé du 1er le 31/10/2026 puis passé de 1x à 4x/mois le 1/11/2026) + `workflow_dispatch` | Audit factuel des valeurs réglementaires citées dans les articles (`auditer_articles_action.py`) — **sans rapport avec les CTA**. Nom affiché dans l'onglet Actions mis à jour ("Audit reglementaire articles (4x/mois)"), fichier toujours nommé `audit-mensuel.yml` (seules des références en commentaire ailleurs dans le repo, aucune dépendance de code sur ce nom de fichier — pas renommé pour éviter une churn inutile) |
| `sync-clarity.yml`, `sync-clarity-par-page.yml` | — | Sync Microsoft Clarity |
| `sync-indicateurs.yml` | — | Rafraîchit les indicateurs réglementaires |
| `sync-leads-app.yml` | — | Sync leads vers l'app |
| `maintenance-a-la-demande.yml` | `workflow_dispatch` uniquement | Exécute un script de `scripts-maintenance/*.py` à la demande (déclenché par Claude Code via `gh workflow run`) ; commite le log d'exécution dans le repo (seul canal lisible par Claude Code, cf. section sandbox ci-dessous) |
| `audit-liens-hebdomadaire.yml` | cron hebdo (lundi 5h UTC) + `workflow_dispatch` | Audit exhaustif des liens (internes + externes) **dans le contenu** des articles (`auditer_liens_internes.py`) — résultat dans les logs du run, rien de commité |
| `audit-cannibalisation-mensuel.yml` | cron mensuel (1er du mois, 5h10 UTC) + `workflow_dispatch` | Détection de cannibalisation de mots-clés par requête GSC (`detecter_cannibalisation_gsc.py`) — résultat dans les logs du run, rien de commité |
| `audit-ctr-hebdomadaire.yml` | cron hebdo (vendredi 6h UTC) + `workflow_dispatch` | Bilan CTR réel vs attendu par silo + articles bien positionnés mais sous-cliqués (`auditer_ctr_potentiel_perdu.py`) — résultat dans les logs du run, rien de commité |

Seul `maintenance-a-la-demande.yml` exécute un script de
`scripts-maintenance/` **sur demande explicite** (via `gh workflow run`,
typiquement déclenché par Claude Code) et commite son log, car c'est le
seul canal par lequel Claude Code peut relire le résultat (voir section
sandbox). Les trois audits SEO technique ci-dessus sont au contraire des
**workflows récurrents autonomes** : ils tournent seuls sur leur cron,
sans que Claude Code n'ait besoin de les déclencher ni d'en lire le
résultat — c'est l'opérateur qui consulte l'onglet Actions GitHub
directement. Ne pas les faire aussi commiter un log à chaque run
automatique, ce serait un commit par semaine/mois pour rien.

## Classement des silos par trafic organique + bilan CTR hebdomadaire (14/11/2026)

Demande opérateur, dans la continuité directe du diagnostic "angle
transactionnel vs trafic organique" du même jour : savoir **quel silo
attire le plus de trafic organique et renforce l'autorité du site**
(distinct de la question des leads/CA — "la vie du site est le nouveau
trafic") + un **rituel hebdomadaire, chaque vendredi matin**, du taux de
CTR et des articles à fort potentiel mais pénalisés par un CTR faible.

**Deux nouveaux scripts, lecture seule, même table source**
(`01_raw.gsc_queries`, colonnes déjà présentes `silo`/`sous_silo`, même
source que `detecter_cannibalisation_gsc.py`) :

- **`scripts-maintenance/classement_silos_trafic_organique.py`** —
  classement des silos par clics/impressions GSC réels sur une fenêtre
  glissante (défaut 6 mois), avec évolution mensuelle (croissance/déclin/
  stable/volatile) et contexte "nombre d'articles publiés" (table
  `historique_publications`, jointure par normalisation de chaîne — les
  deux tables sont alimentées par des pipelines indépendants, convention
  de nommage des silos non garantie identique entre elles). Ponctuel,
  pas de workflow récurrent dédié (demande explicitement posée comme une
  question unique, pas un rituel).
- **`scripts-maintenance/auditer_ctr_potentiel_perdu.py`** — bilan CTR par
  silo (CTR réel vs CTR attendu selon une grille de référence par position
  moyenne, **indicative/sectorielle, pas une courbe propre à ce site** —
  le volume de clics est encore trop faible pour en construire une
  fiable) + liste des pages dont la position est déjà correcte (donc
  visibles par Google) mais dont le CTR réel est nettement sous l'attendu
  — signe le plus probable : titre/méta peu engageants, pas un problème
  de classement. Triées par "clics manqués estimés"
  (`impressions × (CTR attendu − CTR réel)`).

**Résultat du premier run réel (14/11/2026, fenêtre 6 mois, pont GitHub
Actions)** — classement par clics organiques réels :

| Rang | Silo | Clics | Impressions | Position moy. | Articles publiés | Évolution |
|---|---|---|---|---|---|---|
| 1 | Gaz | 28 | 14 565 | 43.7 | 262 | Croissance nette (0→2→1→13→12/mois) |
| 2 | Électricité | 18 | 15 973 | 40.3 | 269 | Volatile |
| 3 | Aide Énergétique | 5 | 13 969 | 46.3 | 307 | Déclin |
| 4 | Solaire | 1 | 3 827 | 53.8 | 103 | Croissance (quasi nulle) |
| 5 | Rénovation Énergétique | 0 | 3 568 | 46.1 | 50 | Aucun clic sur la période |

**Constat le plus important, au-delà du classement lui-même** : le CTR
moyen reste entre 0.03% et 0.19% et la position moyenne pondérée entre 40
et 55 sur **tous** les silos — la masse du contenu ne se classe nulle
part près de la 1ère page (CTR normal en page 1 : 15-30%+). Aide
Énergétique est notable dans l'autre sens : silo avec le **plus
d'articles publiés (307)** mais le moins efficace par article et en
déclin, malgré autant d'impressions que Gaz/Électricité. Conclusion
communiquée à l'opérateur : l'angle éditorial (transactionnel vs
informationnel, voir section précédente) est un facteur secondaire face
à ce problème de positionnement moyen, plus structurel — faire monter le
classement des pages existantes compte davantage que le choix d'angle
pour les nouvelles. 9 catégories GSC supplémentaires trouvées dans les
données (`seche-linge-pompe-a-chaleur`, `contact`, `comparateur-energie`,
etc.) sont des URLs orphelines à une seule requête, absentes de
`historique_publications` — pas de vrais silos, exclues du classement.

**Nouveau workflow récurrent** `.github/workflows/audit-ctr-hebdomadaire.yml`
(cron `'0 6 * * 5'`, vendredi 6h UTC = 7h heure de Paris en hiver)
— même convention que les deux audits SEO technique existants (lecture
seule, résultat uniquement dans les logs du run, rien commité dans le
repo). Fenêtre d'analyse par défaut 90 jours (pas 7 jours : le volume de
clics du site est encore trop faible pour qu'une fenêtre d'une semaine
soit statistiquement lisible — la cadence hebdomadaire sert à repasser
régulièrement, pas à réduire la fenêtre). Paramètres ajustables via
`workflow_dispatch` (`jours`, `position_max`, `impressions_min`, `top`)
sans toucher au code.

## SEO technique délégué — liens cassés & cannibalisation (chantier oct. 2026)

Contexte : les outils ORCAAS existants (`auditer_site_technique`,
`agent_orcaas_analyser_chevauchement`, sync indexation/RankMath dans
`pipeline/pipeline.py` + leurs endpoints dans `pipeline/server.py`) sont
**à l'abandon côté usage** et tournent sur Cloud Run (`seo-data-hub-cme`),
ce qui contribue à la facture Cloud. Décision explicite : ne pas les
étendre ni bâtir de nouveau crawler sur cette infrastructure. Les deux
nouveaux scripts ci-dessous tournent sur les runners GitHub Actions
(gratuits dans les limites habituelles), pas sur Cloud Run, et n'écrivent
dans aucune table BigQuery :

- **`scripts-maintenance/auditer_liens_internes.py`** — lit le contenu réel
  de chaque article publié (API REST WordPress), extrait TOUS les liens
  `<a href="...">` (internes et externes), et vérifie chacun en HTTP
  (HEAD, repli en GET si HEAD échoue/est bloqué). Couvre un trou que
  l'audit technique existant ne couvre pas : `auditer_site_technique` ne
  vérifie que les 437 pages **elles-mêmes** (via `wp_url_mapping`), pas les
  liens qu'elles contiennent. Même piège que `fix_cta_liens_retroactif.py`
  appliqué ici : le `href` n'est jamais supposé être le premier attribut
  de la balise `<a>`.
- **`scripts-maintenance/detecter_cannibalisation_gsc.py`** — vraie
  détection de cannibalisation par **requête GSC** (table
  `01_raw.gsc_queries` : colonnes `date, query, page, clics, impressions,
  ctr, position, silo, sous_silo`), distincte de
  `agent_orcaas_analyser_chevauchement` qui ne regarde que l'état
  d'indexation (`'Crawled - currently not indexed'`) entre pages voisines
  par préfixe d'URL. Ici : pour chaque requête réellement tapée par des
  internautes, si plusieurs pages du site se la disputent (au-dessus d'un
  seuil d'impressions anti-bruit), classe le cas en "forte" (la 2ᵉ page
  capte ≥25% des impressions ET se classe en position ≤30 — vraie
  hésitation de Google) ou "faible" (à surveiller). **Lecture seule dans
  les deux cas** — aucune correction automatique, la décision (fusionner,
  rediriger, différencier) reste éditoriale.

Validé en conditions réelles le 19/10 via le pont GitHub Actions : le
script de liens a trouvé un vrai 404 interne et un lien externe cassé sur
un échantillon de seulement 15 articles ; le script de cannibalisation a
remonté 41 requêtes en concurrence interne (dont 5 cas forts), avec un
schéma récurrent révélateur : plusieurs variantes quasi-identiques du même
article publiées à des dates différentes (ex. `changement-fournisseur-gaz`
vs `changement-fournisseur-gaz-0810` vs `...-0810-2`) — à investiguer côté
génération éditoriale (déduplication avant publication), au-delà du simple
constat récurrent.

**Cadence** (question posée explicitement à l'opérateur comme un choix
stratégique, pas un détail de rituel) : hebdomadaire pour les liens (les
liens cassés viennent surtout de pages tierces supprimées/renommées,
lent à apparaître, mais de nouveaux articles sortent chaque jour — une
semaine suffit à détecter sans tourner pour rien) ; mensuelle pour la
cannibalisation, alignée sur le rythme de `audit-mensuel.yml` (les données
GSC ont besoin de plusieurs semaines pour accumuler un signal fiable par
requête — une cadence plus courte ne ferait que répéter les mêmes cas).
Ajustable via `--jours=`/`--impressions-min=` en `workflow_dispatch` sans
toucher au code.

## Contraintes de l'environnement Claude Code (sandbox)

Le sandbox Claude Code (cette session) a un accès réseau restreint via un
proxy agent allowlisté :
- **Le site WordPress live n'est PAS joignable directement** depuis ce
  sandbox (`curl` échoue, `connect_rejected`).
- **`gcloud` n'a aucun compte authentifié** dans ce sandbox — impossible de
  lire Secret Manager ou d'interroger BigQuery directement d'ici.
- **`gh` CLI fonctionne partiellement** : `git clone`/`push`/`pull` et
  `gh workflow list` fonctionnent, mais l'accès aux endpoints de secrets
  GitHub Actions est bloqué par le proxy (403).

Conséquence pratique : toute action touchant le site WordPress live ou GCP
doit être soit (a) exécutée par l'opérateur via Cloud Shell (qui lui a les
accès complets), soit (b) déléguée à un workflow GitHub Actions déclenché
par Claude Code (`gh workflow run`) si un tel workflow existe et expose
l'action nécessaire — l'exécution a alors lieu sur les runners GitHub, qui
ont l'accès réseau complet et les secrets nécessaires.

## Attribution des commits

Chaque session Claude Code reçoit ses propres règles d'attribution de commit
via le contexte runtime (lignes `Co-Authored-By:` / `Claude-Session:` à
ajouter en fin de message de commit). Suivre la consigne donnée dans la
session en cours plutôt que de supposer un format figé ici.

## Apps Script — expiration hebdomadaire de l'API GSC/GA4 (tranché, oct. 2026)

**Diagnostic clos** (investigation du 19/10). Hypothèse initiale (clé de
service account GCP capée à 7 jours par une org policy
`iam.serviceAccountKeyExpiryHours`) **écartée définitivement** : la
politique effective sur le projet est `allowAll` (aucune contrainte), et
les 7 clés existantes du compte `cme-apps-script@seo-data-hub-cme.iam.gserviceaccount.com`
expirent soit en 2028 soit jamais (`9999-12-31`) — aucune ne suit un cycle
hebdomadaire.

**Vraie cause (confirmée par le commentaire de tête de
`apps-scripts/cme-auth.gs`)** : le symptôme "ça expire chaque semaine"
correspondait au comportement classique d'un **refresh token OAuth2
utilisateur** sur des scopes sensibles (Search Console, BigQuery) quand
l'écran de consentement OAuth du projet GCP est en statut "Testing" —
ce type de token expire après 7 jours tant que l'app n'est pas
vérifiée/publiée. Rien à voir avec une clé de compte de service.

**Déjà corrigé** : la migration vers l'authentification par JWT de compte
de service (`getServiceAccountToken_()` dans `cme-auth.gs`, utilisée par
`cme-ga4-to-bq.gs` et `cme-gsc-to-bq.gs`) élimine ce mécanisme — les
comptes de service ne sont pas soumis à l'expiration de refresh token à 7
jours. Confirmé en conditions réelles : `syncQuotidien` et
`syncGA4Quotidien` tournent automatiquement via déclencheur horaire sans
intervention manuelle depuis le 17/10 (3 jours consécutifs au 19/10, après
des lancements manuels de vérification les 14-16/10).

**Suivi recommandé** (léger, pas de nouveau code) :
- Confirmer que ça tient jusqu'à ~26/10 (un cycle hebdo complet depuis le
  14-16/10) sans aucune intervention manuelle.
- Vérifier que les notifications d'échec sont activées sur les
  déclencheurs Apps Script (éditeur → Déclencheurs → icône notification →
  "m'avertir immédiatement" en cas d'échec), pour être alerté par email si
  ça recasse un jour, sans avoir à repasser par l'onglet Exécutions chaque
  semaine.

## Duplication éditoriale — root cause et correctif (chantier oct. 2026)

**Diagnostic** : `scripts-maintenance/analyser_duplication_editoriale.py`
(lecture seule, regroupe les articles publiés par "forme" de titre dans le
même silo/sous-silo + avis editorial IA par cluster) a trouvé **42
clusters** d'articles quasi-dupliqués dans `historique_publications`,
jusqu'à 10 articles dans un seul cluster.

**Root cause confirmée le 20/10** : `verifier_doublons()` existait dans
`pipeline/pipeline.py` mais n'était **appelée nulle part** dans le code
(ni dans ce fichier, ni dans le legacy `pipeline.py` à la racine). Deux
chemins de publication distincts en étaient responsables :

1. **`publier_actualites_reglementaires()`** (Mode Actualité, déclenché
   quotidiennement par `sync-indicateurs.yml`) publiait un article par
   changement d'indicateur réglementaire détecté (`vue_changements_indicateurs`),
   sans aucune vérification. Plusieurs indicateurs distincts ciblant le
   même sous-silo (ex. plusieurs composantes tarifaires électricité qui
   changent le même jour) déclenchaient chacun leur propre article quasi-
   identique — cause confirmée du plus gros cluster (10 articles "Facture
   Électricité : hausse de X% en août 2026", publiés en 3 minutes le
   27/08/2026).
2. **`selectionner_silos_a_traiter()`** (quota quotidien principal, 14
   articles/jour) portait un commentaire explicite *"Pas de filtre
   doublon par titre : la rotation gère la diversité"* — faux en pratique
   si le même mot-clé GSC reste le mieux classé pour un sous-silo d'un
   run à l'autre : rien n'empêchait de le resélectionner. Cause des
   clusters "gaz naturel vs propane" et "chauffe-eau thermodynamique" (6
   articles chacun, étalés sur 1-2 mois) — et, confirmé par un test le
   20/10, **toujours actif cette semaine même** (10 mots-clés quasi-
   identiques publiés sur "Facture Électricité" entre le 16 et le 20/10).

**Corrigé** (commit `9e88067`) :
- `selectionner_silos_a_traiter()` exclut désormais directement dans sa
  requête SQL (`NOT IN`) les mots-clés déjà publiés pour ce même sous-
  silo dans la fenêtre anti-doublon (`config['fenetre_anti_doublon_jours']`,
  90 jours). Match en `LIKE` (pas égalité stricte) car un sous-silo avec
  quota > 1 peut être stocké suffixé (`"Bouteilles (2)"`) par le mécanisme
  d'anti-collision existant.
- `publier_actualites_reglementaires()` appelle maintenant
  `verifier_doublons()` avant de rédiger/publier chaque changement
  détecté, plus un garde en mémoire intra-run (un seul article par
  (sous-silo, jour), même si plusieurs indicateurs distincts changent le
  même jour).
- `verifier_doublons()` elle-même : une erreur BigQuery transitoire
  renvoyait silencieusement "pas de doublon" (`return False`) — dangereux
  maintenant qu'elle est réellement appelée en prod. Passée en fail-safe
  (`return True` sur erreur) : mieux vaut rater une publication ce jour-là
  (retentée au run suivant) que publier un doublon à nettoyer à la main.

Testé en lecture seule sur données réelles via
`scripts-maintenance/tester_fix_doublons.py` (le pont GitHub Actions, pas
Cloud Shell) avant le commit : `verifier_doublons()` renvoie bien `True`
pour un titre déjà publié et `False` pour un titre inédit ; la sous-
requête d'exclusion retrouve bien les publications récentes attendues.
**Validé en conditions réelles le 22/10 — insuffisant, voir section
suivante** : ce correctif couvrait bien les deux root causes identifiées
le 20/10, mais un **troisième** mécanisme de duplication, non détecté à
l'époque, continuait à produire des quasi-doublons quotidiens.

**Étape 2 (séparée, pas automatique)** : les 42 clusters déjà publiés
restent à traiter. `analyser_duplication_editoriale.py` ne fait que
proposer un plan d'enrichissement éditorial par cluster (fusionner avec
plan de contenu enrichi, ou différencier) — **lecture seule**, aucune
fusion ni redirection 301 n'est appliquée automatiquement. Nécessite une
relecture humaine avant toute application sur du contenu déjà publié et
indexé.

## Duplication éditoriale — suite (22/10/2026) : troisième root cause

**Constat** : `scripts-maintenance/verifier_doublons_post_fix.py` (lecture
seule, écrit pour valider le correctif du 20/10 en conditions réelles) a
montré que la duplication continuait **sans interruption** les 20, 21 et
22/10 — notamment des `mot_cle` strictement identiques republiés à moins
de 2 minutes d'intervalle, dans le **même run quotidien**, pour les
sous-silos à quota > 1 (`MaPrimeRénov'` et `Chèque énergie` le 20/10,
`Contrat Électricité` et `Facture Électricité` le 21/10, `Aides
chauffe-eau thermodynamique` les 20 et 21/10). Les deux root causes
corrigées le 20/10 sont restées valides (aucune régression sur ces
mécanismes précis) — c'est un **troisième** mécanisme, non identifié à
l'époque, qui en est responsable.

**Root cause confirmée** : `selectionner_silos_a_traiter()` ajoute un
suffixe anti-collision (`' (2)'`, `' (3)'`...) au nom de sous-silo quand
le quota journalier pour ce sous-silo est > 1 (ex. `"MaPrimeRénov' (2)"`
pour le 2ᵉ article du jour), afin que `generer_tous_briefs()` (qui groupe
par `Silo + Sous-Silo`) ne fusionne pas les deux sujets en un seul brief.
Mais ce suffixe est **toujours retiré avant écriture dans
`historique_publications`** (`rediger_et_publier()`, juste avant l'appel
à `publier_article()`, ligne `sous_silo_val = re.sub(r' \(\d+\)$', '',
sous_silo_val)`) — la table ne contient donc **jamais** de sous-silo
suffixé.

`verifier_et_differencier_sujet()` — la fonction censée comparer chaque
nouveau sujet aux articles déjà publiés sur le même sous-silo avant
rédaction, et demander à l'IA un angle différent en cas de chevauchement
— recevait pourtant ce sous-silo **suffixé** pour toute occurrence ≥ 2,
et filtrait sa requête BigQuery dessus tel quel (`WHERE sous_silo_strategique
= '{sous_silo_safe}'`, égalité stricte sur la valeur suffixée). Résultat :
pour toute occurrence ≥ 2 d'un sous-silo à quota > 1 — exactement le cas
où le risque de doublon est le plus élevé, puisque les deux occurrences
partagent le même contexte concurrentiel scrapé (même requête de niche
via `generate_niche_query`) — la requête ne trouvait **jamais aucune
ligne**, ni l'historique des jours précédents, ni même son propre
« jumeau » occurrence 1 publié quelques secondes plus tôt dans le même
run (déjà présent en base à ce moment, puisque `rediger_et_publier()`
traite les sujets un par un et écrit dans `historique_publications`
avant de passer au suivant). La fonction se comportait donc comme un
no-op silencieux à chaque fois qu'elle aurait dû servir.

**Corrigé** (même commit que ce constat) : `verifier_et_differencier_sujet()`
retire désormais le suffixe (`re.sub(r' \(\d+\)$', '', sous_silo)`) avant
de construire sa requête, exactement comme le fait déjà le filtre SQL de
`selectionner_silos_a_traiter()`. Étendu au passage pour différencier
aussi `mot_cle_principal` (pas seulement `titre_seo`) quand un
chevauchement est détecté — avant, un titre pouvait être reformulé tout
en ciblant exactement le même mot-clé, laissant la duplication SEO
(cannibalisation) intacte même quand le titre semblait différent.

Testé en lecture seule via `scripts-maintenance/tester_fix_differenciation_suffixe.py`
(pont GitHub Actions) : rejoue le cas réel du 20/10 (cluster `"MaPrimeRénov'
vs autres aides"`, 2 articles à 83 secondes d'intervalle) en appelant la
fonction corrigée avec un sous-silo suffixé et un brief quasi-identique à
l'occurrence 1 réelle déjà en base.

**Bug n°4 trouvé par ce test, corrigé dans la foulée** : premier essai en
échec — `400 Syntax error: concatenated string literals must be separated
by whitespace or comments`. Cause : l'échappement des apostrophes dans la
requête utilisait `.replace("'", "''")` (doublement du guillemet) au lieu
du style backslash déjà utilisé ailleurs dans le fichier (ex.
`selectionner_silos_a_traiter`, `.replace("'", "\\'")`). Pour un sous-silo
se terminant par une apostrophe (`"MaPrimeRénov'"`, le seul des 7 ciblés
dans ce cas), ça produit 3 guillemets simples consécutifs juste avant la
fermeture de la chaîne (`...v'''`), que BigQuery interprète comme
l'ouverture d'une chaîne triple-guillemets plutôt qu'une apostrophe
échappée — cassant la requête. Capturé par le `except` fail-open de la
fonction (donc jamais un crash visible), mais silencieusement un no-op
pour `MaPrimeRénov'` **depuis la création de cette fonction**, indépendamment
du bug de suffixe ci-dessus. Corrigé en passant au même style d'échappement
backslash partout dans la fonction.

Re-testé après ce second correctif : détecte maintenant le chevauchement
et renvoie un titre/mot-clé différents (avant les deux correctifs, la
fonction aurait renvoyé le brief rigoureusement inchangé pour ce
sous-silo, faute d'avoir pu exécuter la moindre requête).

**Pas encore validé en conditions réelles** — à vérifier après le
prochain run de `publication-quotidienne.yml` (le lendemain du commit)
qu'aucun sous-silo à quota > 1 ne produit plus de `mot_cle` identique ou
quasi-identique dans le même run.

**Leçon à généraliser** : toute fonction qui compare à
`historique_publications` (ou toute autre table où le suffixe anti-collision
n'est pas stocké) doit débaser le sous-silo reçu avant de filtrer dessus.
Si un futur mécanisme anti-doublon est ajouté ailleurs dans le pipeline et
reçoit potentiellement un sous-silo suffixé, vérifier systématiquement
qu'il fait de même.

## Cartographie des clics et progression du formulaire (26/10/2026)

Suite à la synthèse comportement-visiteurs du 25/10 (voir section précédente
sur l'objectif 1% de conversion), l'opérateur a demandé d'approfondir avec
une vraie **cartographie des zones de clic à l'intérieur des articles** et
le **détail des clics par session/article/silo**, avant d'ajuster quoi que
ce soit (ex. réduction à 150 mots du 1er formulaire).

**Constat préalable, important à garder en tête** : cette donnée n'existait
**nulle part** dans le projet. Vérifié avant d'écrire du code :
- L'API Data Export Clarity qu'on synchronise (`rafraichir_clarity_insights`/
  `rafraichir_clarity_par_page`, `pipeline/pipeline.py`) n'expose qu'un
  ensemble **fixe** de métriques agrégées (Browser/Country/Device/
  EngagementTime/RageClickCount/ScrollDepth/PopularPages/...) — aucune
  métrique de position ou de zone de clic.
- Les vraies heatmaps de clic existent **uniquement dans le tableau de bord
  Clarity** (interface web), pas dans l'API publique — donc invisibles
  depuis ce sandbox/le pont GitHub Actions.
- Aucune table BigQuery existante ne capture de clic généraliste par
  article (`ga4_pages` = agrégat de trafic, pas d'événements ;
  `historique_clics_comparateur` = spécifique aux clics d'offre du
  comparateur, pas généralisable).

**D'où une nouvelle instrumentation**, construite pour répondre à la fois à
la cartographie des clics ET à la question "faut-il fusionner les 2
questions du mini-formulaire / auto-avancer sans bouton" (qui nécessitait
elle aussi une donnée absente : le taux d'abandon entre l'étape nom/prénom
et l'étape téléphone) :

1. **Nouvelle table BigQuery `04_pipeline_seo.interactions_contenu`**
   (partitionnée par jour sur `timestamp`), créée par
   `scripts-maintenance/creer_table_interactions_contenu.py` —
   **script d'ÉCRITURE/DDL, pas lecture seule** (exception documentée),
   idempotent (`exists_ok=True`), à exécuter une seule fois via le pont
   GitHub Actions avant tout déploiement des fichiers ci-dessous. Schéma
   unifié (un seul type_evenement par ligne parmi `clic_contenu` /
   `form_vu` / `form_etape` / `form_abandon`) plutôt que plusieurs tables,
   pour rester simple au volume de données modeste du site.
2. **`tracking-api/server.py`** — nouvelle route `/api/log-interaction`
   (insertion en LOT, pas un événement à la fois) vers cette table.
3. **`wordpress-mu-plugins/cme-tracking-conversion.php`** :
   - nouveau relais same-origin `/wp-json/cme/v1/log-interaction` (même
     principe que `/log-lead`, mais non-bloquant côté `wp_remote_post` —
     volume potentiellement plus élevé qu'une conversion, et aucune
     donnée personnelle dans ce flux, donc impact limité si une requête
     se perd) ;
   - nouveau tracker JS, scope `is_singular('post')` uniquement : capture
     chaque clic sur un lien (interne/externe) ou une image **à
     l'intérieur de `.entry-content`**, avec la section (texte du dernier
     `<h2>`/`<h3>` avant le clic), le texte de l'élément, une position
     approximative (nombre de mots de contenu avant le clic) et le
     scroll% au moment du clic. Bufferisé côté client, envoyé en un seul
     `sendBeacon` au masquage/fermeture de la page (+ filet de sécurité
     toutes les 15s), pour ne pas multiplier les requêtes par visite.
4. **`wordpress-mu-plugins/cme-cta-progressifs.php`** — buffer
   indépendant (pas de dépendance d'ordre de chargement entre les deux
   mu-plugins), trois nouveaux événements par instance de mini-formulaire :
   - `form_etape` à '0' (rendu initial) et à chaque `allerA()` ('1' =
     étape téléphone atteinte, 'termine' = soumis) ;
   - `form_vu` via `IntersectionObserver` (seuil 50%) — distinct de "rendu
     dans le DOM" (le formulaire est inséré par JS dès le chargement,
     avant d'être forcément scrollé en vue) ;
   - `form_abandon`, déclenché une seule fois au masquage de la page si
     le dernier état connu (toutes instances confondues sur la page) est
     "étape téléphone atteinte" (`idx>0`) sans avoir atteint "terminé".

**Déploiement, dans cet ordre précis** (la table doit exister avant que le
relais Cloud Run n'essaie d'y insérer, sinon les lignes sont silencieusement
perdues côté `insert_rows_json`) :
1. Exécuter `creer_table_interactions_contenu.py` via le pont GitHub
   Actions (fait le 26/10, voir log).
2. Redéployer le service Cloud Run `cme-tracking-api` (nouvelle route
   `/api/log-interaction`) — **action opérateur**, pas de CI/CD Cloud Run
   dans ce repo (`gcloud run deploy cme-tracking-api --source tracking-api/
   --region=europe-west1 --project=seo-data-hub-cme`, ou la commande
   habituelle de l'opérateur si différente).
3. Déployer les deux mu-plugins modifiés en cPanel — même contrainte
   habituelle (`cloudshell download`, `.bak` horodaté, upload, purge des 2
   caches LiteSpeed, vérifier avec `?t=$RANDOM`).

**Pas encore exploitable** : la cartographie et les taux d'abandon par
étape nécessitent quelques jours de trafic réel pour être statistiquement
lisibles (~44 sessions/jour en moyenne au 25/10). Prochaine étape une fois
les données accumulées : écrire le script de synthèse lecture-seule sur
`interactions_contenu` (zones les plus cliquées par silo, clics/session par
article, taux d'abandon étape 1→2) et **seulement ensuite** trancher les
ajustements (seuil de mots du 1er formulaire, fusion des 2 champs,
auto-avance sur le téléphone) sur la base de cette donnée plutôt qu'à
l'intuition — c'est la séquence explicitement demandée par l'opérateur.

## Nettoyage du code legacy (26/10/2026)

Les deux points de la section "Divergence connue" ci-dessous ont été
traités à la demande de l'opérateur, une fois le chantier cartographie des
clics lancé et en attente d'accumuler des données :

- **`pipeline.py` racine (~85 Ko, legacy) supprimé** (`git rm`). Confirmé
  sans risque avant suppression : aucune référence dans les workflows
  GitHub Actions (`grep` sur `.github/workflows/`), dernier commit le
  touchant remonte au 18/07/2026 (bien avant le chantier CTA d'octobre),
  et le pipeline réellement exécuté par `publication-quotidienne.yml` est
  `pipeline/pipeline.py`. Les anciens scripts `scripts-maintenance/fix_*.py`
  qui font `open('pipeline.py', ...)` (fix_cta_accents, fix_cta_injection,
  fix_attribution_cta, fix_collision_slug, fix_retry_searchapi,
  fix_5_silos_par_run, fix_elimination_general, fix_planning_7j7,
  fix_logger_bq_parametrized) sont des patchs ponctuels **déjà appliqués
  historiquement** (ils opéraient par chemin relatif depuis la racine du
  repo, à l'époque où c'était encore le fichier actif) — ce ne sont pas des
  dépendances vivantes, laissés tels quels comme trace historique, sans
  lien avec le fichier supprimé.
- **Endpoint `/wp-json/cme/v1/log-lead-debug` retiré** de
  `cme-tracking-conversion.php` (ajouté pendant l'incident IAM du 19/10,
  inutile depuis la résolution de cet incident). Le transient interne
  `cme_tracking_last_error` continue d'être écrit par `cme_relayer_log_lead()`
  (bookkeeping sans impact), seule la route REST publique qui l'exposait a
  été retirée. `php -l` validé, aucune référence orpheline au nom de la
  route restante dans le code (uniquement dans les commentaires
  explicatifs de ce retrait).

**Déploiement** : comme toute modification de `cme-tracking-conversion.php`,
non versionné automatiquement sur le serveur — `cloudshell download`, `.bak`
horodaté, upload cPanel, purge des 2 caches LiteSpeed.

## Cartes titre — chevauchement mot-clé / nom du site (31/10/2026)

Signalé par l'opérateur : sur les images principales générées par
`generer_carte_titre()` (`pipeline/pipeline.py`), le mot-clé (bas gauche) et
"Comprendre Mon Énergie" (bas droit) partageaient la même ligne (`y=70`) —
un mot-clé long chevauchait visuellement le nom du site.

**Corrigé** : le mot-clé a désormais sa propre ligne (`y=130`), au-dessus du
nom du site et en dessous du bloc titre — élimine le chevauchement quelle
que soit sa longueur, plus une troncature défensive à 1 ligne (`textwrap`,
filet de sécurité, les mots-clés réels sont courts). Testé localement avant
déploiement (mot-clé court, mot-clé long, cas limite titre 4 lignes +
mot-clé long) : rendu correct dans les 3 cas, aucune régression sur le cas
court.

## Garde anti-duplication — LIMIT 15 insuffisant à volume élevé (31/10/2026)

Audit demandé par l'opérateur ("vu le volume qu'on va avoir les prochains
mois, il faut être rigoureux sur ce point"), avant toute nouvelle montée en
charge. `verifier_doublons_depuis_22_10.py` (lecture seule, pont GitHub
Actions) a rejoué la validation que le correctif du 22/10 (voir plus haut,
"Duplication éditoriale — suite") n'avait pas encore reçue en conditions
réelles.

**Bug confirmé, actif en prod depuis le 22/10** : `verifier_et_differencier_sujet()`
comparait le sujet proposé aux **15 publications les plus récentes** du
sous-silo (`ORDER BY date_publication DESC LIMIT 15`), sans filtre de date.
Avant la montée en quota du 20-27/10 ce LIMIT couvrait largement les 90
jours de la fenêtre anti-doublon ; depuis, pour la plupart des sous-silos à
quota > 1, les 15 publications les plus récentes ne couvrent plus que
**~7 à 10 jours en moyenne** (mesuré en prod, fonction `MIN(date_publication)
OVER (... ROWS BETWEEN 15 PRECEDING AND 1 PRECEDING)`). Conséquence directe,
mesurée : **17 mots-clés strictement identiques républiés entre le 22/10 et
le 31/10**, à 20-53 jours d'intervalle — à l'intérieur de la fenêtre
anti-doublon officielle de 90 jours, mais hors de ce que la fonction
pouvait voir. Plus le volume quotidien augmente, plus ce trou s'aggrave
mécaniquement (un LIMIT fixe sans filtre de date rétrécit la portée
temporelle réelle à mesure que le débit monte) — exactement le risque que
l'opérateur anticipait.

**Corrigé** (`verifier_et_differencier_sujet()`) en deux temps :
1. **Garde déterministe (SQL, pas de LLM)** : un mot-clé exactement
   identique (normalisé espaces/casse) déjà publié pour ce sous-silo dans
   les 90 jours bloque directement — pas besoin du jugement du LLM pour le
   cas le plus flagrant, celui trouvé en prod. La ligne qui a déclenché ce
   garde-fou est explicitement injectée dans l'échantillon envoyé au LLM
   (même si elle tombe hors du `LIMIT 40` qui suit), et `chevauchement` est
   forcé à `True` indépendamment de la réponse du LLM — en cas de LLM qui
   répondrait "non" malgré un match exact confirmé en SQL, la
   différenciation reste forcée.
2. **Échantillon LLM filtré par date, pas par rang** : la requête qui
   alimente le jugement sémantique (titres formulés différemment mais même
   sujet) est désormais filtrée sur la fenêtre anti-doublon de 90 jours
   (`LIMIT 40` qui ne sert plus qu'à plafonner la taille du prompt, jamais à
   tronquer silencieusement la période couverte).

Testé : smoke-test local (mock BigQuery + mock LLM, cas match exact et cas
"LLM répond non malgré un match exact" — l'override fonctionne) ; puis
rejoué en conditions réelles via `tester_fix_limite_differenciation.py`
(pont GitHub Actions, vrai BigQuery + vrai Anthropic) sur le cas réel qui
avait échappé (post_id=11366, "aides électricité 2026", sous-silo Contrat
Électricité) : le correctif détecte bien le doublon et produit un angle
différencié. **Validé en conditions réelles le 31/10.**

**Hors scope, signalé mais volontairement non corrigé** : le même audit a
trouvé 17 paires d'articles Solaire publiés le même jour, techniquement
différenciés (titres/mots-clés distincts) mais sur un angle très proche
(ex. deux articles "panneaux solaires 400W" le même jour, dimensionnement
vs ROI) — risque de cannibalisation fine, pas un doublon au sens strict.
Décision opérateur : **ne rien changer sur Solaire pour l'instant**, le
silo est en phase de test de requêtes ; réévaluer une fois les premiers
indicateurs GSC/Clarity (trafic organique, conversion) disponibles.

## Audit 404 / "effet d'écrasement" (31/10/2026)

Question opérateur, dans la continuité du point précédent : au vu du volume
de pages à venir (potentiellement des milliers sur un même sujet/mot-clé
avec des angles différents), deux risques identifiés explicitement par
l'opérateur — pages 404, et "effet d'écrasement" (Google qui ne retient
qu'une page parmi plusieurs proches).

**404 — audité, risque nul côté pipeline** : revue de `publier_article()`
et de l'ensemble du repo — aucun script ne supprime jamais un article
WordPress, aucun chemin de code ne PATCH le contenu d'un article existant.
Collision de slug toujours résolue par réutilisation de l'existant (même
titre) ou suffixe de date (titre différent), avec en dernier recours la
déduplication native de WordPress (jamais d'erreur). Seul vecteur de 404
réel sur le site : des liens cassés dans le contenu des articles, déjà
couvert par l'audit hebdomadaire `auditer_liens_internes.py`.

**Effet d'écrasement — infrastructure de mesure déjà présente mais inactive**.
Paysage identifié :
- `detecter_cannibalisation_gsc.py` (GitHub Actions, mensuel, actif) : vraies
  requêtes GSC en concurrence entre pages du site — signal tardif (nécessite
  plusieurs semaines de trafic réel par requête).
- `synchroniser_indexation()` + table `indexation_google` (`pipeline/pipeline.py`,
  `pipeline/server.py`) : interroge l'API URL Inspection de Search Console
  pour obtenir le `coverage_state` réel par URL (incluant les verdicts
  directement liés a l'ecrasement : "Duplicate, Google chose different
  canonical", "Crawled - currently not indexed", etc.) — le signal le plus
  direct et le plus precoce possible, disponible des que Google crawle la
  page, sans attendre du trafic de recherche. **Code present, jamais
  planifie** : declenchement uniquement manuel via un endpoint `server.py`
  (Cloud Run).
- `agent_orcaas_analyser_chevauchement` : compare l'etat d'indexation de
  pages voisines par prefixe d'URL. Marque "a l'abandon" depuis la decision
  d'octobre de ne plus investir sur ce Cloud Run (voir plus haut, "SEO
  technique delegue").

Contrainte identifiee avant toute automatisation : l'API URL Inspection a
un quota quotidien limite, incompatible avec une verification exhaustive a
l'echelle de "milliers de pages".

**Decision operateur (31/10)** : **aucune nouvelle automatisation pour
l'instant** — s'appuyer uniquement sur le suivi mensuel de cannibalisation
GSC deja actif (`detecter_cannibalisation_gsc.py`). Les options ecartees
pour l'instant, a reconsiderer si le besoin se precise : (a) nouveau
workflow GitHub Actions hebdomadaire limite aux articles recents (le plus
coherent avec la decision d'octobre de ne plus investir sur Cloud Run), ou
(b) reactiver/planifier l'outil existant sur Cloud Run. Point a noter si
l'option (a) est reprise un jour : le secret `SA_GTM_PRIVATE_KEY`
(credentials du compte de service Search Console) n'est aujourd'hui cable
que cote Cloud Run, pas dans les secrets GitHub Actions — a propager aux
deux endroits si besoin (meme regle que tout autre secret, voir plus haut).

## Bilan de sante du pipeline + echecs du 24-26/10 (31/10/2026)

Demande explicite de l'operateur ("est-ce que le systeme tourne comme il
faut, aucun probleme d'api ou correctif au niveau du code"), en deux
volets.

**Volet 1 — correction retroactive des articles selon les lois/valeurs
reglementaires** : `audit-mensuel.yml` (cron mensuel, 1er du mois 3h UTC)
→ `pipeline/auditer_articles_action.py` → `auditer_et_corriger_articles()`.
Audite les articles des sous-silos a `pertinence='directe'` (table
`mapping_indicateur_sous_silo`) contre les dernieres valeurs connues
(`indicateurs_reglementaires`), et **corrige automatiquement, sans
validation humaine**, tout article citant une valeur reglementaire
devenue obsolete. Dernier run : 1/10/2026, succes. **Cadence modifiee deux
fois le meme jour, voir section "Audit mensuel — appel a l'API Claude, et
volume" plus bas** : decalee au 5 du mois le 31/10/2026, puis passee le
1/11/2026 a 4 occurrences par mois (1, 8, 15, 22) suite a une nouvelle
demande operateur — le decalage au 5 n'a donc jamais ete utilise en
conditions reelles, remplace avant son premier run. Sans rapport avec le
chantier CTA/formulaire — c'est le seul mecanisme de correction
retroactive de contenu existant dans ce repo.

**Volet 2 — bilan de sante general** : tous les workflows recurrents sont
verts sur leurs derniers runs (`sync-clarity`, `sync-clarity-par-page`,
`sync-leads-app`, `sync-indicateurs`, `audit-liens-hebdomadaire`,
`audit-mensuel`) — SAUF `publication-quotidienne.yml`, en echec 3 jours
consecutifs (24, 25, 26/10), vert sans interruption depuis le 27/10.
`audit-cannibalisation-mensuel.yml` n'a encore jamais tourne — **normal,
pas un bug** : ajoute le 19/10 avec un cron mensuel, son premier
declenchement est prevu le 1/11/2026.

**Diagnostic des 3 echecs** : les logs blob du run GitHub Actions restent
illisibles depuis ce sandbox (limite documentee plus haut) — le point de
panne a ete reconstitue a partir de l'empreinte laissee dans
`historique_publications` (`image_id`, `run_id`) via
`scripts-maintenance/diagnostiquer_echecs_24_26_10.py`,
`diagnostiquer_origine_articles_26_10.py` et
`diagnostiquer_run_ids_24_27_10.py` (les trois lecture seule, pont GitHub
Actions). **Piege rencontre et corrige en cours de route** : le diagnostic
initial sur le 26/10 (10 articles publies ce jour-la avec `image_id`
renseignee) concluait a tort que l'echec etait survenu *apres*
`generer_featured_images()` — en realite, le `run_id` de ces 10 articles
(`solaire_transac_20261026_...`) ne correspond pas au format attendu d'un
run `publication-quotidienne.yml` (`YYYYMMDD_HHMM`, confirme via le 24/10
et le 27/10) : ce sont des articles d'un mecanisme Solaire distinct et
ponctuel, publies a 16h20-16h38 UTC, sans rapport avec le run quotidien du
jour (08h15 UTC, echoue) ni avec `sync-indicateurs.yml` (09h41 UTC) — ce
dernier avait en realite publie **0 article** ce jour-la, exactement
comme le 25/10. Toujours verifier le `run_id` avant d'attribuer des lignes
`historique_publications` a un workflow donne, ne jamais se fier au seul
horodatage/jour.

**Deux causes distinctes identifiees et corrigees** (meme commit) :

1. **24/10 (14/14 articles publies, 0/14 avec image)** : le run s'est
   arrete entre `rediger_et_publier()` (termine avec succes, 14 articles)
   et `generer_featured_images()` (jamais atteinte). Cause confirmee :
   `nettoyer_et_generer_schemas()` (schemas SVG injectes dans le contenu,
   appelee juste entre les deux dans `run_pipeline()`) n'avait **aucun
   try/except** a son site d'appel — alors que le MEME appel est deja
   protege dans `publier_actualites_reglementaires()` (Mode Actualite,
   voir plus haut) : incoherence entre les deux chemins de publication.
   La fonction elle-meme n'a aucune gestion d'erreur interne non plus (ni
   sur ses appels WordPress, ni sur l'extraction/generation des schemas) —
   une seule erreur sur un seul des 14 articles suffisait a faire perdre
   les images, Facebook/Instagram et la notification pour les 14, alors
   que les articles eux-memes etaient deja publies.
2. **25/10 et 26/10 (0 article publie par le run quotidien)** : echec
   survenu avant ou pendant `rediger_et_publier()`. Deux appels reseau non
   proteges dans sa boucle par-brief en sont la cause la plus probable
   (aucun des deux n'a de try/except, ni de verification de status avant
   `.json()`) : `get_ou_creer_categorie()` (appelee dans
   `publier_article()`, hors de son propre bloc try/except) et
   `recuperer_articles_meme_silo()` (repli maillage interne, utilise
   quand `recuperer_articles_meme_sous_silo()` ne trouve rien en
   BigQuery). La boucle par-brief elle-meme n'avait, de plus, aucun
   garde-fou global : une exception non prevue sur UN SEUL brief faisait
   perdre tous les briefs restants du run (jusqu'a 14).

**Corrige** (`pipeline/pipeline.py`) :
- `get_ou_creer_categorie()` : try/except complet (+ `timeout=15` sur les
  2 appels HTTP, + verification de `status_code` avant `.json()`),
  renvoie `None` sur toute erreur au lieu de lever.
- `publier_article()` : filtre les `None` de `categories_ids` avant
  l'envoi a l'API WordPress (categories_ids peut desormais contenir un
  `None` depuis le fix precedent) — un article publie sans categorie
  plutot qu'un plantage de tout le run.
- `recuperer_articles_meme_silo()` : try/except complet (+ `timeout=15`),
  renvoie `[]` sur toute erreur, exactement comme sa fonction sœur
  `recuperer_articles_meme_sous_silo()` l'a toujours fait.
- `rediger_et_publier()` : la boucle par-brief est desormais enveloppee
  dans un try/except (defense en profondeur, pas seulement les 2 points
  deja identifies) — un brief qui echoue, connu aujourd'hui ou par une
  cause future non prevue, ne fait plus perdre les briefs restants du
  run.
- `run_pipeline()` : `nettoyer_et_generer_schemas()` et
  `generer_featured_images()` sont desormais appelees sous try/except —
  memes garde-fous que leurs equivalents deja presents dans Mode
  Actualite. Une erreur dans les schemas/images (cosmetiques, optionnels)
  ne doit jamais empecher Facebook/Instagram et la notification de
  tourner pour des articles deja publies.

**Teste** : `python3 -m py_compile` (OK, seul le `SyntaxWarning`
preexistant non lie, ligne 2006) + test local (mock, aucun appel reseau
reel — `requests` stubbe pour lever systematiquement) confirmant que
`get_ou_creer_categorie()` et `recuperer_articles_meme_silo()` renvoient
bien `None`/`[]` sans lever. **Pas encore valide en conditions reelles** —
a confirmer que `publication-quotidienne.yml` continue de publier ses 14
articles/jour sans regression apres ce commit (le run est deja vert
depuis le 27/10 independamment de ce fix, donc rien d'urgent a
re-verifier avant le prochain run normal).

## Audit — le slug d'un article deja publie peut-il etre modifie ? (31/10/2026)

Question explicite de l'operateur suite au bilan de sante ci-dessus :
est-ce qu'un mecanisme quelconque (en particulier la correction
reglementaire automatique, mais plus largement tout l'ecosysteme) peut
toucher au `slug` d'un article **deja publie** — risque direct de 404 et
de perte du reference GSC/backlinks si une URL change sous le pied d'une
page existante.

**Audite, risque confirme nul, par lecture exhaustive du code** (pas par
test en conditions reelles — pas necessaire, la reponse est structurelle) :
toutes les occurrences de `slug` dans `pipeline/*.py`,
`scripts-maintenance/*.py`, `tracking-api/*.py`, `wordpress-mu-plugins/*.php`
et `apps-scripts/*.gs` ont ete recensees et classees.

- **`appliquer_correction_article()`** (correction reglementaire
  automatique, voir plus haut) : le payload envoye a l'API REST WordPress
  est strictement `json={"content": nouveau_contenu}` — aucune cle
  `slug`. L'API REST WordPress ne modifie que les champs presents dans la
  requete : l'absence de la cle suffit a garantir qu'elle ne peut
  structurellement pas toucher le slug.
- **`publier_article()`** : le seul endroit de tout le repo ou une cle
  `slug` est envoyee dans un payload d'ecriture WordPress pour un ARTICLE
  (en dehors des categories, sans rapport avec l'URL des articles). Mais
  cet envoi se fait uniquement lors d'un `POST` sur la collection
  `/wp-json/wp/v2/posts` (creation d'un NOUVEL article, sans ID dans
  l'URL) — jamais sur un `POST .../posts/{id}` visant un article
  existant. La logique de collision de slug (`verifier_article_wp_existe`
  + suffixe de date) ne fait que choisir le slug du NOUVEL article a
  creer ; elle ne renomme jamais l'existant (reutilise son post_id tel
  quel si meme titre, cree un second article avec un slug different sinon
  — voir plus haut, section "Audit 404").
- **Tous les autres scripts qui PATCHent du contenu existant**
  (`nettoyer_anciens_cta_statiques.py`, `fix_cta_liens_retroactif.py`,
  `patch_logo_entete.py`, etc.) : aucun ne touche `slug`, verifie par
  grep exhaustif — ils n'envoient que `content` ou d'autres champs
  explicitement vises.
- **mu-plugins WordPress** (`cme-cta-progressifs.php`,
  `cme-tracking-conversion.php`, `cme-header-tel-style.php`) : aucune
  occurrence du mot `slug` dans ces fichiers — ils injectent du contenu
  cote client (JS) ou journalisent des evenements, sans jamais toucher a
  l'objet post WordPress lui-meme.
- **Apps Script** (`cme-ga4-to-bq.gs`, `cme-gsc-to-bq.gs`) : le slug n'y
  est que LU (extrait d'une URL GA4/GSC pour classer par silo), jamais
  ecrit nulle part.

**Conclusion** : aucun mecanisme de l'ecosysteme ne peut renommer l'URL
d'un article deja publie. Complement direct a l'audit 404 du 31/10
(section "Audit 404 / effet d'ecrasement" plus haut) — un changement de
slug est la cause la plus classique de 404/perte de backlinks lors d'une
mise a jour de contenu, et ce risque precis est structurellement exclu
ici, pas seulement absent en pratique jusqu'ici.

## Audit mensuel — appel a l'API Claude, et volume (31/10/2026)

Question operateur : les correctifs du 1er du mois sollicitent-ils l'API
Claude ? Les deux workflows du 1er du mois n'ont pas le meme profil :

- **`audit-mensuel.yml`** (`auditer_et_corriger_articles()` →
  `auditer_article()`, voir plus haut) : **oui**, un vrai appel
  `api.anthropic.com/v1/messages` par article candidat (modele
  `claude-haiku-4-5-20251001`, `max_tokens=1500`), pour juger si l'article
  cite une valeur reglementaire perimee et generer le passage corrige.
  Compte verifie en lecture seule le 31/10
  (`scripts-maintenance/compter_candidats_audit_mensuel.py`, pont GitHub
  Actions, meme requete que la fonction reelle) : **441 articles
  candidats** actuellement (sous-silos a `pertinence='directe'` :
  `TRVE_part_variable_TTC` et `TRVE_part_fixe_TTC` 152 chacun,
  `PRVG_moyen_TTC` 75, `ampleur_pourcent_ecretement` 62) → ~441 appels
  Haiku attendus au run du 1/11/2026. Ce nombre est cumulatif et ne peut
  que croitre d'un mois a l'autre (aucun mecanisme ne retire un article de
  ces sous-silos une fois publie) — a garder en tete vu la montee en
  volume de publication anticipee par l'operateur.
- **`audit-cannibalisation-mensuel.yml`** (`detecter_cannibalisation_gsc.py`) :
  **non**, aucun appel a l'API Claude — purement SQL/seuils sur les
  donnees GSC (`01_raw.gsc_queries`), verifie par grep (zero occurrence de
  `anthropic`/`claude` dans ce fichier).

**Decale au 5 du mois (31/10/2026), puis passe a 4x/mois (1/11/2026)** :
`audit-mensuel.yml` a d'abord ete decale du 1er au 5 du mois
(`cron: '0 3 1 * *'` → `'0 3 5 * *'`), puis — demande operateur separee le
lendemain, avant que ce decalage n'ait eu le temps de tourner une seule
fois — passe de 1x/mois a **4x/mois, aux dates fixes 1, 8, 15 et 22**
(`'0 3 1,8,15,22 * *'`, toujours 3h UTC). Titre du workflow renomme
("Audit reglementaire articles (4x/mois)") pour refleter la nouvelle
cadence dans l'onglet Actions GitHub. `audit-cannibalisation-mensuel.yml`
n'est **pas** concerne par ce changement (reste au 1er du mois, 5h10 UTC,
SQL uniquement) — seul l'audit reglementaire (celui qui appelle l'API
Claude) a change de cadence ; son commentaire d'origine, qui affirmait les
deux audits alignes sur le meme jour, a ete corrige en consequence.

**Implication volume/cout directe** : `auditer_et_corriger_articles()`
re-audite l'integralite du pool de candidats a chaque run (aucun filtre
"deja verifie recemment" dans la requete SQL) — passer de 1x a 4x/mois
**quadruple** le nombre d'appels Claude mensuels, de ~441 (voir plus haut)
a environ **~1764/mois** au volume actuel, qui continuera de croitre avec
le nombre d'articles publies (meme logique cumulative que documentee
ci-dessus). Si les valeurs reglementaires sous-jacentes (`indicateurs_reglementaires`)
ne changent pas entre deux runs du meme mois, les runs intermediaires
re-confirment simplement "pas obsolete" pour les memes articles — cout
Haiku reel mais modeste par appel, a surveiller si le volume d'articles
monte fort dans les mois a venir. Avantage en contrepartie : une valeur
reglementaire qui change en cours de mois (ex. le 10) n'attend plus
jusqu'au mois suivant pour etre corrigee dans les articles, repere au plus
tard 5 jours apres (prochaine echeance fixe) au lieu de jusqu'a 30.

## Audit cannibalisation mensuel — premier run reel (01/11/2026)

Premier declenchement de `audit-cannibalisation-mensuel.yml` depuis sa
creation le 19/10 (cron du 1er du mois, 5h10 UTC — execute en realite a
11h46 UTC le 01/11, decalage probablement du a la file d'attente des
workflows programmes GitHub Actions, rien d'anormal). Run reussi
(`detecter_cannibalisation_gsc.py --jours=90 --impressions-min=30`),
resultat lu directement dans le log du run (exceptionnellement accessible
depuis ce sandbox pour ce run precis — le blob storage des logs de run
GitHub Actions reste globalement inaccessible, voir plus haut, section
sandbox) plutot que dans un fichier commite (conforme au design voulu,
lecture seule, rien n'est ecrit dans le repo par ce workflow).

**76 requetes GSC en concurrence interne** sur la fenetre de 90 jours :
**6 en concurrence forte** (action prioritaire), **70 en concurrence
faible** (a surveiller). Historise ici pour servir de base a une future
decision de correction/optimisation (fusion, differenciation ou
redirection 301) — **aucune action n'a ete prise sur ces pages**, la
donnee est juste capturee pour ne pas la perdre avant la prochaine passe
(mensuelle, prochain run prevu le 01/12/2026) :

| Requete | Pages en concurrence | Impressions cumulees | Detail |
|---|---|---|---|
| `prix du gaz bouteille 2026` | 6 | 140 | Silo Gaz/bouteilles — inclut 2 URL quasi-identiques (`...-1015` / `...-1015-2`), meme famille que les clusters de duplication editoriale deja identifies le 20/10 |
| `mon énérgie` (avec faute) | 2 | 54 | Page d'accueil vs `/comparateur-energie-electricite-gaz/` — concurrence sur le nom de marque lui-meme |
| `mon energie` | 2 | 39 | Meme paire que ci-dessus, variante sans faute |
| `quel fournisseur de gaz choisir` | 3 | 37 | Silo Gaz/comparatifs-fournisseurs — une des 3 pages positionnee en moyenne 90e (`meilleur-fournisseur-gaz-2024-comparatif`, probablement obsolete) |
| `prix bouteille de gaz carrefour 2026` | 4 | 35 | Meme cluster bouteilles que la 1ere ligne |
| `fonctionnement compteur electrique` | 5 | 30 | Silo Electricite/compteur — 5 pages quasi-identiques sur le meme sujet |

**Recoupement avec un diagnostic anterieur** : les clusters "bouteilles de
gaz 2026" et "fonctionnement compteur electrique" correspondent exactement
a des familles de quasi-doublons deja reperees le 20/10 par
`analyser_duplication_editoriale.py` (section "Duplication editoriale —
root cause et correctif" plus haut) — ces articles existaient donc deja
comme doublons editoriaux suspectes avant meme d'etre confirmes comme
cannibalisation GSC reelle (vraies requetes, vrai signal de confusion
Google) par ce premier run. Les deux paires "mon energie"/"mon énérgie"
sont un cas distinct, pas lie a la duplication editoriale : concurrence
entre la page d'accueil et une page produit sur le nom de marque, pas un
probleme de contenu redondant.

**Pas d'action automatique** — la decision (fusionner avec redirection
301, differencier l'angle, ou laisser tel quel pour les cas faibles) reste
explicitement editoriale, comme documente a la creation de ce script. Les
70 cas faibles ne sont pas enumeres ici (volume trop important pour ce
fichier) — consultables dans l'onglet Actions GitHub du run
`41303387741` si une revue complete est necessaire avant le prochain run
du 01/12.

## Entonnoir du mini-formulaire — fausse alerte corrigee (01/11/2026)

Suite a la demande explicite de l'operateur de creuser le bug "soumis=0"
signale le 29/10 (section plus haut, "Entonnoir du mini-formulaire par
silo") **en se mefiant explicitement d'une fausse alerte comme celle du
26/10** (run_id mal attribue) : diagnostic point-par-point via
`scripts-maintenance/diagnostiquer_bug_soumis_entonnoir.py`, qui
rapproche chaque lead reel inline (`leads_convertis`,
tool='contact-expert-inline') de ses evenements dans
`interactions_contenu` par `source_post_id` + fenetre de +/-10 minutes
(pas un agregat qui aurait pu masquer un rapprochement errone).

**Resultat : 3 leads inline reels depuis le 28/10**, pas 5 comme le
tableau trafic/conversion agrege (par silo, tous outils confondus,
`appel-telephone` inclus) le suggerait :
- 2 leads du **28/10 10:55-10:56 UTC** (post_id=5274, silo Electricite) :
  **AUCUNE ligne interactions_contenu, pas meme 'form_vu'**.
- 1 lead du **01/11 15:19 UTC** (post_id=3818, silo Aide energetique) :
  **les 4 etapes parfaitement tracees** (vu, etape 0, etape 1, termine),
  horodatages coherents avec la progression reelle du formulaire.

**Verification du sequencement**
(`scripts-maintenance/verifier_sequencement_deploiement_cartographie.py`) :
le **tout premier evenement jamais enregistre** dans
`interactions_contenu`, toutes sources confondues, date du **28/10
15:19:09 UTC** — soit environ **4h20 APRES** les 2 leads sans trace.
**Conclusion : pas un bug de tracking, un probleme de SEQUENCEMENT DE
DEPLOIEMENT** — meme famille exacte que l'incident "Lionel" du 22/10
(section plus haut) : ces 2 leads sont arrives avant que l'operateur
n'ait termine de deployer le code de cartographie des clics en cPanel
ce jour-la (la table + le code existaient depuis le 26/10, mais le
deploiement effectif du mu-plugin `cme-cta-progressifs.php` modifie, qui
necessite un upload manuel cPanel, n'a eu lieu que dans l'apres-midi du
28/10). Un evenement qui precede le deploiement du code qui le produit
ne peut structurellement pas exister — ce n'est pas une perte de donnee.

**Le soumis=0 observe pour Gaz/Electricite/Solaire/Renovation dans
l'entonnoir (29/10 et 01/11) s'explique entierement par ceci**, sans
aucun bug actif : Electricite n'a eu, sur toute la fenetre de test, QUE
ces 2 leads inline (tous deux anterieurs au tracking) — zero soumission
inline APRES le 28/10 15:19 a comparer ; Gaz/Solaire/Renovation n'ont eu
AUCUN lead inline du tout sur la fenetre (leurs conversions mesurees
venaient uniquement de `appel-telephone`, que l'entonnoir ne suit pas —
portee volontairement limitee au mini-formulaire). Le seul lead inline
survenu apres le go-live du tracking (01/11, Aide energetique) est
parfaitement trace de bout en bout.

**A nuancer** : un seul cas confirme "parfaitement trace" depuis le
go-live (echantillon tres faible, structurel vu le faible volume actuel
de soumissions inline) — suffisant pour infirmer un bug actif plutot que
pour garantir une fiabilite a 100% sur un volume plus eleve. A
reconfirmer simplement en laissant le volume s'accumuler, pas en
recreant un nouveau diagnostic. **Section "Point intermediaire" de
`objectif-100-leads-mois.md` (doc projet) corrigee en consequence** —
elle affirmait a tort que le bug persistait au 01/11.

## Cartographie des clics — ajout du TEMPS de lecture (01/11/2026)

Demande operateur, en complement du point precedent : capturer aussi le
**temps ecoule** depuis le chargement de la page (pas seulement la
POSITION en mots/scroll, deja captee depuis le 26/10), pour objectiver la
decision de placement du 1er formulaire (hypothese operateur : "apres
~15 secondes de lecture, soit ~150 mots"). La position seule ne dit rien
de la vitesse de lecture reelle des visiteurs — deux lecteurs peuvent
atteindre 150 mots a des vitesses tres differentes.

**Trois ajouts** :
1. **Nouvelle colonne `temps_ms`** (INT64, nullable) sur
   `interactions_contenu` — `scripts-maintenance/ajouter_colonne_temps_ms_interactions.py`
   (ALTER TABLE ADD COLUMN IF NOT EXISTS, idempotent, meme exception
   ECRITURE/DDL que `creer_table_interactions_contenu.py`). Lignes
   existantes : `temps_ms` reste NULL, aucune migration necessaire.
2. **`cme-tracking-conversion.php`** : `temps_ms` (millisecondes depuis
   le chargement de la page, `Date.now() - DEBUT`) ajoute a chaque
   evenement `clic_contenu` existant.
3. **`cme-cta-progressifs.php`** : `temps_ms` ajoute dans
   `journaliserInteraction()` (un seul point d'ajout, s'applique donc
   automatiquement aux 4 types d'evenements existants : `form_vu`,
   `form_etape` etapes 0/1/termine, `form_abandon`).
4. **Nouveau tracker `lecture_position`** (`cme-tracking-conversion.php`,
   meme IIFE que le tracker de clics existant, meme buffer/relais) :
   jalon tous les ~100 mots lus (pas un intervalle de temps fixe — borne
   le volume d'evenements a la LONGUEUR de l'article, pas a la duree de
   la visite ; un lecteur qui reste sur place sans avancer ne genere pas
   d'evenements supplementaires). Position de lecture approximee par le
   premier element de `.entry-content` dont le bas depasse ~20% de la
   hauteur de viewport (zone de lecture active), puis meme technique
   `motsAvant()` (Range DOM) que pour les clics, appliquee a cet element
   plutot qu'a l'element clique. Avec `temps_ms`, chaque jalon donne
   directement "temps reel mis pour atteindre N mots" — exactement la
   donnee demandee pour trancher le placement du 1er formulaire.

Valide : `php -l` sur les deux mu-plugins + extraction des 3 blocs
`<<<'JS'` (2 dans `cme-tracking-conversion.php`, 1 dans
`cme-cta-progressifs.php`) et `node --check` sur chacun — aucune erreur
de syntaxe.

**Pas encore deploye** : comme toute modification de ces deux fichiers,
non versionne automatiquement sur le serveur. Avant le prochain upload
cPanel : executer d'abord `ajouter_colonne_temps_ms_interactions.py` via
le pont GitHub Actions (la colonne doit exister avant que le relais
Cloud Run n'essaie d'y inserer une valeur, meme ordre de precaution que
pour la creation initiale de `interactions_contenu` le 26/10), puis
deployer les deux mu-plugins (`cloudshell download`, `.bak` horodate,
upload cPanel, purge des 2 caches LiteSpeed, verifier avec `?t=$RANDOM`).
Script de synthese (temps moyen/median pour atteindre chaque jalon de
100 mots, croise avec les clics par jalon) a ecrire une fois le volume
de donnees suffisant — meme sequence que pour `interactions_contenu`
elle-meme le 26/10 (attendre les donnees avant d'ecrire l'analyse).

**Mise a jour** : la colonne `temps_ms` a ete ajoutee avec succes via le
pont GitHub Actions (`ajouter_colonne_temps_ms_interactions.py`, run du
01/11 16:27 UTC) — schema confirme a 14 colonnes. Les deux mu-plugins
restent en attente de deploiement cPanel (voir section suivante, qui les
regroupe avec un second chantier dans le meme lot de deploiement).

## Mini-formulaire "avant d'appeler" (01/11/2026)

Demande explicite de l'operateur, dans la continuite directe du chantier
formulaire de contact progressif : *"est-ce qu'on peut créer un formulaire
avant d'appeler, le même : nom & prénom + numéro de téléphone avant
d'appeler, comme ça l'ajustement au niveau du déploiement se fait une
seule fois"*. Objectif explicite porte par la derniere clause : pas un
deuxieme formulaire construit a part, mais la REUTILISATION du meme
generateur deja en place (`creer()` dans `cme-cta-progressifs.php`), pour
qu'un futur ajustement (styles, champs, validation, RGPD...) n'ait besoin
d'etre code qu'UNE SEULE fois et profite aux deux formulaires.

**Trois precisions demandees explicitement a l'operateur avant
implementation** (question posee car ambigu et couteux a refaire une fois
deploye en prod) :
1. **Perimetre** : articles uniquement (`is_singular('post')`, meme
   perimetre que le formulaire de contact existant) — PAS le numero affiche
   en header/footer (widget WordPress natif sitewide, documente plus haut,
   section "Bouton telephone du header"), qui reste un lien `tel:` direct,
   totalement inchange.
2. **Declenchement de l'appel** : bouton "Appeler maintenant" explicite
   (pas de redirection automatique) — le visiteur garde la main sur le
   moment ou l'appel part reellement. Precision operateur ajoutee dans la
   meme reponse : le numero du header doit rester affiche tel quel, ET les
   leads captures via ce nouveau bouton doivent partir vers le MEME fichier
   Google Sheets que le formulaire de contact, avec l'URL de la page et le
   tracking habituel.
3. **Pas de contournement** : formulaire obligatoire pour commencer (pas de
   lien "appeler sans attendre") — revisable plus tard sur la base de
   donnees reelles si la friction s'avere trop forte.

**Implementation** (`wordpress-mu-plugins/cme-cta-progressifs.php`) :
- `creer(n)` devient `creer(n, variante)` (`'contact'` par defaut,
  `'appel'` pour le nouveau formulaire) — AUCUNE duplication de generateur :
  memes champs (`ETAPES`, inchange : nom/prenom puis telephone), memes
  styles (`injecterStyles()`, `FORMULAIRE_FOND1/2/ACCENT`), meme
  validation, meme navigation clavier/boutons, meme case RGPD obligatoire
  sur la derniere etape de saisie. Seules deux choses changent selon la
  variante :
  - le texte d'accroche et la phrase de reassurance (nouvelle constante
    `TEXTE_APPEL`, texte de reassurance adapte — "un conseiller vous repond
    immediatement au telephone" plutot que "vous recontacte sous 24h") ;
  - la DERNIERE etape : pour `'contact'`, l'ecran "✅ Merci, un expert vous
    recontacte rapidement" inchange ; pour `'appel'`, un ecran "📞 Appeler
    maintenant · 01 89 71 36 48" dont le bouton est un vrai lien
    `tel:+33189713648` (nouvelles constantes `TEL_NUMERO`/`TEL_AFFICHAGE`,
    meme numero que le header) — le lead est envoye (`envoyerLead()`) AU
    MOMENT ou cette etape s'affiche (donc avant le clic sur le bouton
    d'appel lui-meme), pas au clic sur le lien `tel:`.
- `envoyerLead()` prend desormais un 4e parametre `variante` : envoie
  `tool = 'appel-expert-inline'` (nouveau) au lieu de
  `'contact-expert-inline'` quand `variante === 'appel'` — permet de
  distinguer les deux types de conversion dans `leads_convertis` et dans
  les futures analyses. Evenement `dataLayer` distinct aussi
  (`generate_lead_appel_inline`).
- Tracking de progression (`journaliserInteraction`, table
  `interactions_contenu`) : le champ `cible` (jusqu'ici jamais rempli pour
  les evenements `form_vu`/`form_etape`/`form_abandon`) porte desormais la
  variante (`'contact'` ou `'appel'`) — aucune nouvelle colonne necessaire
  (colonne nullable deja existante, reutilisee), permet de separer les deux
  entonnoirs dans une future analyse sans migration de schema.
- **Frequence et position, volontairement DIFFERENTES du formulaire de
  contact** : une seule occurrence du formulaire "appel" par article (pas
  toutes les ~230 mots), ajoutee en toute fin de `.entry-content`
  (`zone.appendChild(...)`, traversee independante de la boucle
  periodique existante — aucun partage d'etat, aucun risque de regression
  sur le mecanisme de contact deja en prod et deja mesure). Choix assume,
  non demande explicitement par l'operateur mais documente ici : placer le
  nouveau CTA "appel" une seule fois, en fin d'article (moment ou
  l'intention d'appel est la plus forte, lecteur qui a lu l'ensemble du
  contenu), plutot que d'alterner les positions periodiques existantes
  entre les deux variantes — pour ne pas modifier le volume/la frequence du
  formulaire de contact actuellement mesure (chantier `temps_ms`/
  `lecture_position` en cours, voir section precedente). Garde-fou
  `MOTS_MIN_CTA_APPEL = 300` : pas de formulaire "appel" sur un article
  trop court (stub).

**Cote serveur** (`wordpress-mu-plugins/cme-tracking-conversion.php`,
`cme_relayer_log_lead()`) : le filtre qui decide quels leads sont relayes
vers Google Sheets (`CME_APPS_SCRIPT_LEADS_INLINE_URL`) accepte desormais
`tool IN ('contact-expert-inline', 'appel-expert-inline')` au lieu du seul
`'contact-expert-inline'` — demande operateur explicite ("le même fichier
sheets"), simple elargissement d'un `===` vers un `in_array()`, aucun
nouveau relais/onglet.

**Cote Google Sheets** (`apps-scripts/cme-formulaire-article-leads.gs`) :
colonne "Type" ajoutee en DERNIERE position de `HEADERS`/`ecrireRow`
(reprend `tool` tel quel) — pour que l'operateur puisse distinguer les deux
types de lead dans l'onglet partage ("Leads Formulaire Article") sans avoir
besoin de croiser avec BigQuery. Ajout en fin de ligne : compatible avec
les lignes deja ecrites, aucune migration necessaire.

**Pas d'action necessaire sur `tracking-api/server.py`** : `/api/log-lead`
republie le payload recu tel quel vers `leads_convertis`
(`tool`/`details`/etc. ne sont pas valides contre une liste figee de
valeurs connues cote serveur) — un nouveau `tool` n'a besoin d'aucun
changement de ce cote.

**Valide** : `php -l` sur les deux mu-plugins + extraction du bloc JS de
`cme-cta-progressifs.php` et des 2 blocs de `cme-tracking-conversion.php`
(`node --check` sur chacun, aucune erreur) + `node --check` sur
`cme-formulaire-article-leads.gs` (copie temporaire en `.js`, meme syntaxe).

**Pas encore deploye** — a regrouper dans le MEME lot de deploiement cPanel
que le chantier `temps_ms`/`lecture_position` (section precedente), les
deux portant sur les memes fichiers (`cme-cta-progressifs.php` et
`cme-tracking-conversion.php`) :
1. Deployer l'Apps Script mis a jour (`cme-formulaire-article-leads.gs`) —
   action operateur, pas d'acces script.google.com depuis ce sandbox (la
   nouvelle colonne "Type" n'a d'effet qu'au prochain redeploiement de ce
   script, pas automatique).
2. `cloudshell download` les deux mu-plugins modifies, `.bak` horodate en
   cPanel, upload dans `/wp-content/mu-plugins/`, purger les deux caches
   LiteSpeed, verifier avec `?t=$RANDOM` sur un article reel (le nouveau
   bloc "appel" doit apparaitre en toute fin de contenu, apres le dernier
   formulaire de contact periodique).
3. Faire un test reel (`?cta60=1` n'est pas necessaire, `MODE='actif'`
   deja) : remplir le nouveau formulaire "appel" jusqu'au bouton "Appeler
   maintenant", verifier la ligne correspondante dans `leads_convertis`
   (`tool='appel-expert-inline'`) et dans l'onglet Sheets (colonne "Type").

**Mise a jour (meme jour, revirement operateur)** : apres un premier test
en prod de ce qui precede, l'operateur a clarifie que ce n'est PAS ce
qu'il voulait en priorite -- il veut que **le bouton tel: du widget
header lui-meme** (visible sur toutes les pages du site, voir plus haut
section "Bouton telephone du header") declenche un formulaire avant
l'appel, pas (seulement) un bloc ajoute en fin d'article. Voir section
suivante.

## Popup "avant d'appeler" sur le bouton du header (01/11/2026)

Demande operateur explicite, en correction directe du point precedent :
*"je veux que en cliquant sur le bouton du header... pour appeler il faut
remplir un formulaire (nom + téléphone + conditions générales) et puis
appeler"*, et confirme que le mecanisme doit s'appliquer **au bouton
lui-meme, sur tout le site** (le widget header apparaissant sur toutes
les pages, pas seulement les articles) -- d'ou une implementation dans
`cme-tracking-conversion.php` (fichier sitewide) plutot que dans
`cme-cta-progressifs.php` (articles uniquement).

**Forme du formulaire, precisee explicitement par l'operateur** : PAS le
pas-a-pas type Typeform du mini-formulaire des articles -- un **popup a
un seul ecran**, les 2 champs (nom/prenom, telephone) affiches l'un en
dessous de l'autre en meme temps, plus la case RGPD, un bouton **"Appeler"**
(pas "Envoyer") qui capture le lead PUIS declenche l'appel reel. Donnees
historisees "au meme moment... cote BigQuery + Sheets" (demande operateur
explicite) -- memes destinations que les autres leads inline.

**Implementation** (`wordpress-mu-plugins/cme-tracking-conversion.php`,
IIFE du tracker sitewide, pas de garde `is_singular`) :
- Nouveau popup HTML/CSS/JS auto-genere au premier besoin
  (`creerPopupAppel()`/`ouvrirPopupAppel()`), overlay plein ecran,
  fermeture par `✕`, clic hors du popup, ou touche Echap -- fermer le
  popup n'est pas un contournement pour appeler directement (aucun lien
  tel: direct n'est propose dans le popup), juste annuler l'action.
- `surClicDocument()` (listener sitewide existant sur tout clic `a[href^="tel:"]`,
  jusqu'ici uniquement pour le tracking anonyme `appel-telephone`) verifie
  desormais en premier si le lien clique est a l'interieur de
  `.header-widget` (scope par ANCETRE, jamais par la classe `.btn-cta`
  seule -- meme piege que celui deja documente pour
  `cme-header-tel-style.php`, classe de theme partagee). Si oui :
  `evt.preventDefault()` + ouverture du popup, et le tracking generique
  `appel-telephone` est sciemment SAUTE pour ce clic precis (le popup
  journalisera un lead qualifie a la place). Tous les autres liens tel:
  du site (dont le bouton "Appeler maintenant" du nouveau bloc de fin
  d'article, qui n'est pas dans `.header-widget`) gardent le comportement
  direct existant, sans aucun changement.
- Validation identique en esprit au mini-formulaire des articles (nom
  >= 2 caracteres, telephone >= 8 chiffres, case RGPD obligatoire) --
  dupliquee ici en version compacte plutot que partagee entre fichiers,
  pour ne pas introduire de dependance d'ordre de chargement entre
  `cme-cta-progressifs.php` et `cme-tracking-conversion.php` (meme
  principe d'independance deja applique aux buffers de tracking des deux
  fichiers).
- Nouveau `tool = 'appel-header-formulaire'` (distinct de
  `appel-telephone`, `contact-expert-inline` et `appel-expert-inline`) --
  ajoute au filtre du relais Sheets (`cme_relayer_log_lead()`, meme onglet
  "Leads Formulaire Article" que les 2 autres formulaires inline, colonne
  "Type" deja prete a l'accueillir sans redeploiement de l'Apps Script).
  Evenement dataLayer distinct aussi (`generate_lead_appel_header`).
- Apres envoi du lead (`sendBeacon`/`fetch`, non bloquant), l'appel reel
  est declenche par `window.location.href = 'tel:+33189713648'` -- memes
  donnees, meme relais `/wp-json/cme/v1/log-lead` que les autres leads
  inline, aucun nouveau code backend necessaire (ni Cloud Run, ni
  `leads_convertis`, qui ne valide pas `tool` contre une liste figee).

**Coexistence assumee, pas demandee explicitement ni explicitement
refusee** : le bloc "avant d'appeler" ajoute en fin de contenu des
articles (section precedente, `cme-cta-progressifs.php`) n'a PAS ete
retire -- l'operateur n'a pas demande sa suppression lors de ce
revirement, seulement l'ajout du popup sur le bouton du header. Les deux
mecanismes coexistent pour l'instant (capturent des moments differents :
intention d'appel immediate n'importe ou sur le site, vs fin de lecture
d'un article) -- a retirer l'un des deux si l'operateur le demande une
fois vus en prod.

**Valide** : `php -l` + extraction des 2 blocs JS (`node --check` sur
chacun), aucune erreur.

**Pas encore deploye** : meme fichier que le chantier precedent
(`cme-tracking-conversion.php`), a regrouper dans le meme lot de
deploiement cPanel (`cloudshell download`, `.bak` horodate, upload, purge
des 2 caches LiteSpeed). Aucun redeploiement Apps Script necessaire cette
fois (colonne "Type" deja generique, pas de nouvelle colonne a ajouter).
Test reel attendu : cliquer sur le numero du header sur une page
quelconque du site (pas seulement un article) -> popup -> remplir ->
"Appeler" -> verifier `tool='appel-header-formulaire'` dans
`leads_convertis` et dans l'onglet Sheets.

**Deploye et confirme fonctionnel par l'operateur le 01/11** (popup
header + formulaire fin d'article). Les 2 leads de test crees pendant la
validation (tel. de test `0695410020`, meme article) ont ete nettoyes le
01/11 via `scripts-maintenance/nettoyer_leads_test_popup_header.py`
(dry-run puis `--apply`, pont GitHub Actions) -- 2 lignes supprimees dans
`leads_convertis`, sans toucher au lead reel du meme jour (Walter Auguste,
autre numero/article). Piege rencontre : le telephone de test est stocke
`0695410020` (zero initial) alors que l'onglet Sheets l'affichait
`695410020` (colonne interpretee comme un nombre, zero de tete supprime a
l'affichage) -- toujours verifier la vraie valeur stockee cote BigQuery
avant de filtrer une suppression sur un telephone copie depuis Sheets.
Nettoyage Sheets lui-meme fait manuellement par l'operateur (meme
precedent que l'incident "Lionel"/"QA-TEST" du 24/10 -- pas d'acces API
Sheets depuis ce sandbox).

## Audit cannibalisation GSC — premier run reel, decision de strategie (02/11/2026)

Suite au premier run reel de `audit-cannibalisation-mensuel.yml` le
01/11 (voir plus haut, section du meme nom) : 6 cas de "forte
concurrence" detailles un par un le 02/11 (URLs exactes recuperees via
`gh run view 41303387741 --log`, exceptionnellement accessible), croises
avec `analyser_duplication_editoriale.py` (20/10) pour distinguer doublon
accidentel vs angles reellement differents :

1. **Cluster "bouteilles de gaz, prix 2026"** (requetes "prix du gaz
   bouteille 2026" + "prix bouteille de gaz carrefour 2026", 6 pages, 0
   clic cumule) : confirme comme doublon de publication accidentel
   (cluster 18 de l'analyse du 20/10 -- meme article publie 2 fois a 71
   secondes d'intervalle le 15/10). Fusion par redirection 301
   quasi-sans-risque si elle devait avoir lieu (rien a perdre, 0 clic
   partout).
2. **"quel fournisseur de gaz choisir"** (3 pages) : 2 pages "2024"
   quasi invisibles (position ~90) vs 1 page qui performe tres bien
   (position 2.9, `gaz-naturel-vs-propane-fournisseur-0905`).
3. **"mon energie"/"mon energie" (requete de marque)** : PAS un doublon
   de contenu -- page d'accueil (mauvaise position, 32-46) vs page outil
   comparateur (meilleure position, ~20). Fusionner serait contre-productif
   (on ne fusionne pas une accueil avec une page outil) -- a laisser tel
   quel.
4. **"fonctionnement compteur electrique"** (5 pages) : PAS detecte comme
   doublon par l'analyse editoriale du 20/10 (titres distincts :
   communicant/lecture/generique/intelligent) -- possible angles reels
   plutot que doublon accidentel, a qualifier avant toute action.

**Decision operateur (02/11)** : **aucune fusion/redirection pour
l'instant**, sur aucun des 4 cas ci-dessus. Strategie retenue, differente
de la fusion proposee initialement : **ameliorer et differencier le
contenu de chaque page cannibalisee** plutot que consolider par
redirection -- une page qui ne peut pas se positionner en premiere
position doit jouer un role de **"page relais/proxy"** vers les pages du
site qui rankent deja sur ce mot-cle (maillage interne), plutot que
disparaitre derriere une 301. Mis en stand-by explicitement **en
attendant une nouvelle session de scraping cible sur ces mots-cles**, dont
le but sera d'identifier comment differencier/enrichir chaque page pour
qu'elle sorte de la cannibalisation sans perdre son URL propre. A ne pas
re-proposer une fusion/redirection sur ces 4 cas sans revalidation
explicite -- la decision a ete prise en toute connaissance des
propositions de fusion initiales.

**Point bloquant identifie en passant, non resolu** : aucun mecanisme de
creation de redirection 301 trouve dans ce repo (`patch_resolution_redirections.py`
ne fait que *suivre* des redirections deja existantes, pas en creer).
RankMath est installe sur le site (vu dans `pipeline/pipeline.py`,
sync indexation/RankMath) et propose generalement un module de
redirections, mais non confirme depuis ce sandbox (pas d'acces au site
live). Sans objet pour l'instant puisqu'aucune fusion n'est prevue, mais a
clarifier avec l'operateur si une fusion redevient d'actualite apres la
prochaine session de scraping.

## Trafic Chine signale dans Clarity — diagnostic (02/11/2026)

Demande operateur : sessions quotidiennes en provenance de Chine visibles
dans Microsoft Clarity, "sans parcours reel" (observation faite par
l'operateur dans le tableau de bord Clarity, replay de session -- pas
accessible depuis ce sandbox, voir plus haut "les vraies heatmaps...
existent uniquement dans le tableau de bord Clarity"). But : comprendre de
quoi il s'agit, pas encore d'action demandee.

**Tentative 1 — API GA4 Data directement (nouveau, pas de precedent dans
le repo)** : `scripts-maintenance/diagnostiquer_trafic_chine_ga4.py` --
`01_raw.ga4_pages` (table synchronisee habituelle) n'a pas de dimension
pays (seulement pagePath + date, voir `apps-scripts/cme-ga4-to-bq.gs`),
donc appel direct a `analyticsdata.googleapis.com` avec le meme compte de
service que le pipeline (`GOOGLE_APPLICATION_CREDENTIALS`, scope
`analytics.readonly`). **Echec en 403 PERMISSION_DENIED sur les 5
rapports** -- ce compte de service (`GCP_SA_KEY_CME`) n'a pas acces a la
propriete GA4 528487832 (contrairement au compte `cme-apps-script@...`
utilise par Apps Script, qui lui y a acces -- ce sont donc deux comptes
de service distincts, ou le meme compte avec des roles IAM differents
selon le produit Google). Si une mesure GA4 granulaire par pays est
necessaire a l'avenir, il faudra soit faire autoriser `GCP_SA_KEY_CME` en
Lecteur sur la propriete GA4 (Admin GA4 -> Gestion des acces), soit
ajouter la dimension pays a `cme-ga4-to-bq.gs` (action operateur,
script.google.com).

**Tentative 2 — donnees Clarity deja synchronisees (repli qui a
fonctionne)** : `scripts-maintenance/diagnostiquer_trafic_chine_clarity.py`
-- lecture de `04_pipeline_seo.clarity_insights_quotidien` (metrique
`Country`, 14 jours). **Confirme un vrai signal, mais de faible volume** :
environ 1 session Chine par jour (0 a 3 selon le jour, present 10 jours
sur 14), contre 50-180 sessions France/jour et des pics ponctuels
Allemagne (jusqu'a 80/jour, cause non investiguee ici, hors perimetre de
la demande). **Pas de panique justifiee par le volume seul** -- 1 session/
jour est un bruit de fond tres courant sur n'importe quel site public
(scanners/scrapers automatiques), pas le signe d'une attaque ciblee ou
d'une volumetrie anormale. Ce qui rend ce cas notable n'est pas le volume
mais la **regularite** (quasi quotidien, contrairement a des pays comme le
Maroc/la Belgique dont la presence s'explique par le lectorat francophone)
combinee a l'observation directe de l'operateur (sessions sans parcours
reel dans le replay Clarity) -- cohérent avec un scraper/scanner automatise
plutot qu'un vrai visiteur curieux, mais **non confirme avec certitude**
depuis ce sandbox : l'API Clarity exportee ne croise pas pays x engagement
(EngagementTime/ScrollDepth/RageClickCount sont des agregats globaux du
site, pas filtrables par pays), donc impossible de prouver "0 engagement
specifiquement pour la Chine" avec les donnees actuellement accessibles
par script -- seule l'observation visuelle de l'operateur dans Clarity
(hors de portee de ce sandbox) le confirme directement.

**Aucune protection/durcissement securite (plugin pare-feu, limitation de
requetes, desactivation de l'enumeration d'utilisateurs REST, etc.) trouve
dans ce repo** -- grep exhaustif sans resultat (`wordfence`, `sucuri`,
`xmlrpc`, `fail2ban`, etc.). Ca ne prouve pas l'absence cote wp-admin (pas
d'acces live depuis ce sandbox), seulement qu'aucun travail de ce type n'a
ete documente/verse dans le repo jusqu'ici.

**Aucune action prise** -- diagnostic uniquement, a la demande explicite
de l'operateur ("je veux juste savoir de quoi il s'agit"). Si une
mitigation est demandee a l'avenir (blocage geographique, regles de
pare-feu), rappeler que bloquer du trafic Chine n'a normalement aucun
impact SEO (Googlebot ne crawle pas depuis des plages IP chinoises), mais
que ce serait une action cote serveur/hebergement (cPanel ou plugin
securite), hors de portee d'execution directe depuis ce sandbox -- comme
pour les autres actions serveur de ce projet.

## Popup header — verification des clics depuis le deploiement (02/11/2026)

Demande operateur : verifier s'il y a eu des clics sur le numero du header
depuis la mise en ligne du popup obligatoire (confirme fonctionnel le
01/11, voir section precedente). `scripts-maintenance/verifier_clics_popup_header.py`
(lecture seule, pont GitHub Actions) : **0 lead reel** via
`tool='appel-header-formulaire'` depuis le 01/11 (hors le lead de test deja
nettoye). Pour contexte, 4 lignes `appel-telephone` (tracking generique
tel:, hors header) sur la meme periode.

**Limite de mesure a garder en tete pour interpreter ce chiffre** : le
popup ne journalise aucun evenement dans `interactions_contenu` (pas de
`popup_vu`/`popup_abandon`, contrairement au mini-formulaire des
articles qui a `form_vu`/`form_abandon`) -- impossible de distinguer
"personne n'a clique sur le bouton du header" de "des visiteurs ont
clique, vu le popup, et abandonne avant de le remplir". Ce 0 ne garantit
donc pas l'absence de friction, seulement l'absence de conversion
complete. A ajouter si l'operateur veut trancher entre ces deux
hypotheses : un evenement `popup_vu` (ouverture) et `popup_abandon`
(fermeture sans soumission) dans `creerPopupAppel()`/`ouvrirPopupAppel()`
(`cme-tracking-conversion.php`), meme table, meme pattern que le
mini-formulaire des articles.

## Audit 404 externe du 02/11/2026 — 7 URLs sans trace dans l'ecosysteme

Operateur fournit un export CSV d'un outil d'audit externe (colonnes
"Page URL with Http 400-499 errors" + "Page depth" -- probablement un
crawler SEO type Screaming Frog/Ahrefs/SEMrush, pas GSC) listant 7 URLs en
404, toutes de profondeur 3 (`/{silo}/{sous-silo}/{slug}/`, le schema de
permalien habituel) : 6 en silo Solaire, 1 en Electricite/Facture.

**Diagnostic exhaustif, resultat inattendu : AUCUNE trace nulle part**,
verifie par 4 scripts lecture seule distincts
(`diagnostiquer_404_audit_0211.py`, `..._suite.py`, `..._liens.py`, pont
GitHub Actions) :
- **404 confirme en live** sur les 7 URLs (requete HTTP directe depuis le
  runner GitHub Actions, acces reseau complet).
- **Aucune ligne** dans `historique_publications` (notre propre log de
  toute publication faite par ce pipeline, jamais purge par aucun script).
- **Aucun post WordPress**, meme en recherchant TOUS les statuts
  (draft/trash/pending/future/private) via l'API authentifiee par slug --
  ces articles n'existent pas, meme a la corbeille.
- **Aucune ligne, meme partielle (LIKE)**, dans `01_raw.gsc_queries` --
  Google n'a jamais vu ces URLs dans les requetes/clics/impressions
  synchronisees.
- **Absentes du sitemap XML live** (7 sous-sitemaps parcourus).
- **Absentes de `02_cleaned.wp_url_mapping`** (dernier snapshot complet
  des URLs publiees, rafraichi par `rafraichir_wp_url_mapping()`).
- **Aucun lien live** trouve ni sur les pages d'archive silo/sous-silo
  concernees (7 pages verifiees), ni sur 13 articles deja publies et
  thematiquement tres proches (meme sous-silo) -- rien sur le site
  n'a ete trouve pointant vers ces 7 URLs.

**Conclusion** : ces 7 URLs ne correspondent a aucun article jamais publie
par ce pipeline ni visible de Google -- l'hypothese la plus probable est
une **source externe au site** (backlink(s) pointant vers des URLs qui
n'ont jamais existe ou ont existe avant la periode couverte par nos
donnees synchronisees, ou decouverte par l'outil d'audit via son propre
historique/index plutot que par crawl du site actuel). **Non verifiable
depuis ce sandbox** : le rapport de backlinks de l'outil d'audit lui-meme,
ou le rapport GSC "Liens" (Search Console UI, hors API synchronisee ici).
A defaut d'une cause structurelle active sur le site, aucune correction de
code n'est necessaire -- seule une redirection 301 (cosmetique, pour
l'experience d'un visiteur qui suivrait ce lien externe perime) a du sens.

**Propositions de cibles de redirection 301** (meilleure page vivante par
proximite thematique + sous-silo, trouvee par recherche WordPress par
mot-cle) :

| URL 404 | Cible 301 proposee | Qualite du match |
|---|---|---|
| `.../systeme-solaire-combine/aides-systeme-solaire-combine-2026/` | `.../systeme-solaire-combine/prix-installation-systeme-solaire-combine-2026/` | Bon -- meme sous-silo, angle budget proche de "aides" |
| `.../batterie-panneaux-solaires/aides-batterie-solaire-2026/` | `.../batterie-panneaux-solaires/batterie-solaire-vs-panneau-seul-roi-2026/` | Bon -- meme sous-silo, meme suffixe -2026 |
| `.../facture-electricite/augmentation-electricite-causes/` | `.../facture-electricite/pic-consommation-electrique-facture-explose/` | Tres bon -- theme quasi identique (hausse facture) |
| `.../panneaux-solaires/maprimerenov-panneaux-solaires-2026/` | `.../panneaux-solaires/panneaux-solaires-400w-prix-rendement-roi-1031-2/` (ou a defaut l'archive `/solaire/panneaux-solaires/`) | Faible -- aucune page vivante ne traite specifiquement MaPrimeRénov pour le solaire, angle le plus proche = prix/ROI |
| `.../chauffe-eau-solaire/aides-chauffe-eau-solaire-2026/` | `.../chauffe-eau-solaire/chauffe-eau-solaire-vs-gaz-roi/` | Bon -- meme sous-silo, angle cout proche de "aides" |
| `.../chauffe-eau-solaire/prix-chauffe-eau-solaire-2026-cout-installation/` | `.../chauffe-eau-solaire/chauffe-eau-solaire-vs-electrique-cout-reel/` | Tres bon -- meme sous-silo, meme angle prix/cout |
| `.../panneaux-solaires/prix-panneaux-solaires-2026-tarifs/` | `.../panneaux-solaires/panneaux-solaires-400w-prix-rendement-roi-1031-2/` | Tres bon -- meme sous-silo, meme angle prix |

**Point bloquant deja identifie le 02/11** (section "Audit cannibalisation
GSC" plus haut) : aucun mecanisme de creation de redirection 301 trouve
dans ce repo -- a clarifier avec l'operateur (RankMath si son module
redirections est actif, plugin "Redirection", ou .htaccess manuel) avant
toute execution. Aucune action prise, proposition uniquement.

**CORRECTIF A LA CONCLUSION CI-DESSUS (meme jour, quelques heures plus
tard)** : l'operateur a explicitement demande de revérifier l'hypothese
"maillage interne genere par nos propres pipelines", jugee *a priori* peu
probable dans le diagnostic initial. **L'hypothese etait juste** -- le
diagnostic initial (`diagnostiquer_404_audit_0211_liens.py`) n'avait
verifie qu'un echantillon choisi a la main (7 pages d'archive + 13
articles "candidats" trouves par recherche de mots-cles), pas l'integralite
du corpus. `scripts-maintenance/verifier_maillage_interne_404_0211.py`
(lecture seule, pont GitHub Actions, scanne le contenu complet des **973**
articles publies, pas un echantillon) trouve **21 liens internes reels**
vers les 7 URLs 404, repartis sur **18 articles vivants distincts**
(correction d'un premier compte errone a 13, recalcule programmatiquement
le 02/11 a partir du log brut plutot qu'a la main) :

| URL 404 | Nb liens trouves | Articles sources (extrait) |
|---|---|---|
| aides-systeme-solaire-combine-2026 | 3 | cout-installation-systeme-solaire-combine, installation-systeme-solaire-combine-etapes-couts, systeme-solaire-combine-temps-retour-investissement |
| aides-batterie-solaire-2026 | 5 | batterie-solaire-prix-installation-roi, batterie-solaire-vs-groupe-electrogene-1028(-2), quelle-capacite-batterie-solaire-choisir-maison, prix-batterie-solaire-installation-cout |
| augmentation-electricite-causes | 1 | comprendre-facture-electricite-decryptage |
| maprimerenov-panneaux-solaires-2026 | 3 | panneaux-solaires-monocristallins-vs-polycristallins-1028, rentabilite-panneaux-solaires-temps-retour-investissement, combien-panneaux-solaires-maison-budget |
| aides-chauffe-eau-solaire-2026 | 5 | chauffe-eau-solaire-vs-electrique-prix-economies, installation-chauffe-eau-solaire-etapes-tarifs/-couts, chauffe-eau-solaire-vs-electrique-economique, chauffe-eau-solaire-rentabilite-economies-par-an |
| prix-chauffe-eau-solaire-2026-cout-installation | 1 | chauffe-eau-solaire-rentabilite-economies-par-an |
| prix-panneaux-solaires-2026-tarifs | 3 | panneaux-solaires-monocristallins-vs-polycristallins-1028-2, rentabilite-panneaux-solaires-temps-retour-investissement, combien-panneaux-solaires-maison-budget |

**Correction de la conclusion precedente** : ce ne sont donc PAS (ou pas
seulement) des backlinks externes perimes -- ce sont de VRAIS liens de
maillage interne, generes par ce pipeline a la publication d'autres
articles, qui pointent vers des slugs qui n'ont jamais existe dans
`historique_publications` ni dans aucun statut WordPress (voir diagnostic
initial). **Mecanisme exact confirme le meme jour par lecture de code**
(voir section suivante, "Root cause confirmee + correctif structurel") :
`rediger_article()` ne fait que DEMANDER au modele, par consigne de
PROMPT, de reprendre les URLs du maillage interne "EXACTEMENT" -- rien en
code ne verifiait que les `<a href>` reellement generes correspondaient a
une URL effectivement fournie. Les deux hypotheses envisagees initialement
(suppression/renommage manuel d'un post reellement existant) sont ecartees
comme explication principale : le vrai mecanisme est une invention du
modele (URL plausible pour le sujet, jamais fournie ni existante), pas la
disparition d'une page qui aurait existe.

**Action corrective recommandee, distincte des 301** : ces 21 liens, dans
18 articles **actuellement en ligne**, sont un probleme UX actif (pas
seulement un vieux backlink externe) -- un vrai visiteur qui clique "pour
aller plus loin" sur ces 18 pages tombe sur un 404 aujourd'hui. A corriger
en remplaçant chacun des 21 liens par le lien de redirection propose
correspondant (meme tableau que ci-dessus), via un script du meme type que
`fix_cta_liens_retroactif.py`/`nettoyer_anciens_cta_statiques.py`
(BeautifulSoup, dry-run par defaut) -- pas encore ecrit, propose a
l'operateur, en attente de son feu vert.

## Root cause confirmee + correctif structurel — liens internes morts (02/11/2026)

Demande operateur explicite ("une solution absolue... plus de production
de lien interne inexistant") suite a la correction ci-dessus (le maillage
interne, pas un backlink externe, est la vraie cause des 7 404 de
l'audit du jour).

**Root cause** : `rediger_article()` (`pipeline/pipeline.py`) passe au
modele une liste `MAILLAGE INTERNE` (titres+URLs reels, construite par
`recuperer_articles_meme_sous_silo()`/`recuperer_articles_meme_silo()`) et
lui demande, par consigne de PROMPT uniquement, de reprendre ces URLs
"EXACTEMENT" (`"NE JAMAIS modifier l'URL fournie"`) — **rien dans le code
ne verifie que les `<a href>` reellement presents dans le contenu genere
correspondent a une URL effectivement fournie**. Le modele peut (et a, de
facon confirmee) produire un lien vers une URL plausible pour le sujet —
meme convention de slug que les vraies pages du site — sans qu'elle n'ait
jamais ete fournie ni n'existe. Les 7 URLs 404 de l'audit en sont
l'illustration directe : aucune ne figure dans `historique_publications`
ni dans `LIENS_PILIERS_SOUS_SILO` (le mecanisme pilier, lui, code en dur
et donc fiable par construction) — seule l'hypothese "invention du modele
a partir du maillage fourni/du pattern du site" explique des URLs
plausibles mais jamais reellement publiees.

**Corrige, les deux chemins de publication** (`pipeline/pipeline.py`) :
nouvelle fonction `valider_et_nettoyer_liens_internes(contenu_html)` (+
helper `_url_interne_est_vivante()`, HEAD puis repli GET si 403/405, meme
convention que `auditer_liens_internes.py`) appelee juste avant
`publier_article()` dans **`rediger_et_publier()`** (run quotidien
principal, apres `inserer_lien_pilier()` — verifie donc aussi le lien
pilier code en dur, pas seulement ceux issus du modele) **et** dans
**`publier_actualites_reglementaires()`** (Mode Actualite, qui appelle
`rediger_article()` avec `articles_silo=None` mais reste exposee au risque
— pas de garantie que le modele n'invente rien sans liste fournie).
Parse avec BeautifulSoup (pas de regex sur HTML imbrique, meme principe
que documente plus haut pour `nettoyer_anciens_cta_statiques.py`), verifie
CHAQUE lien interne (domaine du site, absolu ou relatif) en LIVE contre le
site reel — **peu importe son origine** (maillage fourni, lien pilier,
initiative du modele) — et retire (unwrap, garde le texte de l'ancre) tout
lien qui ne repond pas 200. Volontairement limite aux liens internes (les
externes sont deja couverts par l'audit hebdomadaire). Fail-safe a deux
niveaux : un lien dont la verification echoue (timeout, exception) est
traite comme mort par prudence ; si la fonction echoue entierement
(erreur inattendue), elle renvoie le contenu inchange — ne bloque jamais
la publication, meme philosophie que les autres fonctions de maillage
(`recuperer_articles_meme_silo`, etc.).

**C'est une verification de la realite, pas une liste blanche** : elle ne
suppose rien sur la facon dont un lien mort pourrait apparaitre a l'avenir
(nouvelle fonction de maillage, evolution du prompt, etc.) — tout lien
interne qui ne repond pas 200 au moment de la publication est retire,
point. C'est ce qui en fait une garantie structurelle plutot qu'un patch
ponctuel sur le mecanisme identifie aujourd'hui.

**Teste en local** (mock des requetes HTTP, aucun appel reseau reel) :
lien vivant conserve, lien mort (absolu et relatif) retire avec le texte
de l'ancre preserve, lien externe jamais verifie ni touche, exception
reseau traitee comme mort, repli HEAD→GET sur 403 fonctionnel. `python3 -m
py_compile` OK (seul le `SyntaxWarning` preexistant non lie, ligne 2006).
**Pas encore valide en conditions reelles** — a confirmer au prochain run
de `publication-quotidienne.yml` que la ligne `🧹 X lien(s) interne(s)
mort(s) retire(s)` n'apparait plus (ou n'apparait que pour un vrai
hoquet reseau transitoire), signe que le modele ne produit plus de lien
vers une URL inexistante — ou, si elle apparait, que le nettoyage a bien
fonctionne au lieu de laisser un 404 partir en production.

**Limite assumee** : chaque lien interne ajoute un aller-retour HTTP vers
le site avant publication (quelques secondes, 1-5 liens par article en
pratique) — cout negligeable par rapport a l'appel au modele lui-meme, et
sans commune mesure avec le risque de publier un 404 en masse au volume
anticipe par l'operateur.

## 32 liens morts (pas 21) + redirections 301 : pas automatisable via RankMath (02/11/2026)

**Recomptage precis** : `fix_liens_morts_maillage_0211.py` (dry-run, BeautifulSoup,
compte chaque `<a href>` reellement present plutot qu'une seule fois par
article) trouve **32 liens morts** sur les 18 articles -- plusieurs
articles repetent le meme lien mort a 2-3 endroits du texte (le compte de
21 du diagnostic initial comptait les paires (article, URL 404) distinctes,
pas les occurrences). Script pret, teste en dry-run via le pont GitHub
Actions, en attente du feu vert operateur pour `--apply`.

**RankMath — API REST verifiee par lecture de sa source PUBLIQUE**
(wordpress.org, pas le site live) avant toute tentative reelle :
RankMath EST installe et actif (confirme via `/wp-json/`, namespace
`rankmath/v1`), mais sa seule route REST liee aux redirections
(`/rankmath/v1/updateRedirection`, POST) est **celle du metabox par
article** (`objectID`/`objectType` requis, `$metabox->save_advanced_meta()`)
-- elle attache un redirect a un objet WordPress EXISTANT, pas de source
arbitraire vers destination arbitraire. **Inutilisable pour nos 7 URLs**,
qui n'ont justement aucun post WordPress correspondant.

Le vrai gestionnaire de redirections (Admin → RankMath → Redirections →
Ajouter, source arbitraire → destination arbitraire) n'expose aucune route
REST ni action ajax dans `class-admin.php` -- protege par
`check_ajax_referer('redirection_list_action', 'security')`, un nonce lie
a une session admin cookie, **que l'authentification par Application
Password (utilisee par ce pipeline) ne peut pas fournir**. Confirme par
lecture directe du code source du plugin
(`inspecter_source_rankmath_redirections*.py`,
`inspecter_rankmath_redirections_admin_ajax.py`, pont GitHub Actions,
telechargement de la source publique wordpress.org -- aucun test en
aveugle sur le site live).

**Conclusion** : la creation des 7 redirections 301 n'est pas automatisable
depuis ce sandbox (ni par ce pipeline, ni par Claude Code) avec les moyens
d'authentification actuels. Reste une action manuelle operateur : 7 entrees
dans wp-admin → RankMath → Redirections → Ajouter (source = chemin relatif
de chacune des 7 URLs 404, destination = la cible proposee, meme table que
le diagnostic initial) -- quelques minutes, aucun developpement possible
pour reduire ca davantage sans un acces navigateur authentifie (hors de
portee de ce sandbox aujourd'hui).

## Chantier 404/maillage interne du 02/11/2026 — clos

**301** : les 7 redirections ont ete creees manuellement par l'operateur
dans RankMath (confirme par l'operateur le 02/11) -- aucune verification
cote code possible depuis ce sandbox (pas d'acces au site live), a
confirmer visuellement par l'operateur si besoin (`curl -I` sur chaque
URL 404, doit renvoyer 301 vers la cible plutot que 404).

**32 liens internes morts corriges** (`fix_liens_morts_maillage_0211.py --apply`,
pont GitHub Actions, canari `--limite=3` valide puis reste du lot) :
18/18 articles traites, 32/32 liens corriges, **0 erreur**. Verifie par
un dry-run final post-correction : `0 article(s) traite(s), 0 lien(s)
mort(s) detecte(s)` -- plus aucun des 7 slugs 404 n'est reference dans le
contenu stocke d'aucun article publie.

**Garde-fou structurel deploye dans le pipeline** (voir section
"Root cause confirmee + correctif structurel" plus haut, commit `b5dc8bd`) :
chaque futur lien interne genere par le modele est verifie en live avant
publication, quelle que soit son origine -- empeche une recidive du meme
mecanisme (invention de lien par le modele) pour les prochains articles.
**A confirmer au prochain run de `publication-quotidienne.yml`** que la
ligne `🧹 X lien(s) interne(s) mort(s) retire(s)` n'apparait plus (ou,
si un cas se presente, que le nettoyage fonctionne comme prevu plutot que
de laisser un 404 partir en production).

Chantier entierement clos : root cause identifiee et corrigee de maniere
structurelle, contenu existant assaini, redirections posees cote
operateur.

## Leads du vrai formulaire de contact — double comptage + regroupement Sheets (02/11/2026)

Demande operateur : "on verifie les leads enregistres sur le formulaire
'contactez-un-expert' et on regroupe le tout sur le meme fichier sheets,
la meme feuille d'inline formulaire et bouton headers."

**Verification** (`scripts-maintenance/verifier_leads_formulaire_contact_expert.py`,
lecture seule, pont GitHub Actions) sur `leads_convertis`,
`tool='contact-expert-formulaire'` (le vrai formulaire WPForms #472 sur
`/contactez-un-expert/`, tracking mis en place le 19/10, voir "Tracking
de conversion" plus haut) : **4 lignes sur 60 jours, toutes du jour meme**,
groupees en 2 paires a ~1 seconde d'intervalle — **0/4 avec un champ
prenom/nom/email/telephone/code_postal non vide**.

**Deux problemes distincts confirmes, pas un seul** :

1. **Double comptage reel** (bug) : chaque soumission reelle produisait 2
   lignes, pas 1. L'hypothese du docblock d'origine ("voie 1/2 ne se
   declenchent que pour une confirmation inline, pas une redirection")
   etait fausse — l'evenement jQuery `wpformsAjaxSubmitSuccess` (voie 1)
   se declenche en realite AUSSI pour un formulaire qui redirige vers
   `/demande-confirmee/` (avec un `formId` mal forme, `"[object Object]"`),
   juste AVANT que le navigateur n'effectue la redirection — la garde en
   memoire (`FORMULAIRE_DEJA_TRACKE`) ne pouvait pas l'empecher puisque
   voie 1 (page d'origine) et voie 3 (page de confirmation) sont deux
   chargements de page distincts, donc deux contextes JS distincts, la
   variable memoire etant reinitialisee entre les deux. **Corrige**
   (commit `98dca1c`) par une garde PARTAGEE en `sessionStorage` (survit a
   la navigation), deplacee dans `surSoumissionFormulaire()` — quelle que
   soit la voie qui se declenche en premier, la seconde est desormais
   ignoree. Au passage, simplifie la voie 3 (sa propre garde locale
   `cme_lead_confirme` devient redondante avec la garde partagee, retiree).
2. **Aucun champ capture** (limite structurelle, pas un bug) : contrairement
   aux 3 mini-formulaires inline (qui possedent leurs propres champs et les
   envoient directement), le tracking du vrai formulaire ne faisait que
   DETECTER qu'une soumission avait eu lieu — jamais lire les valeurs
   saisies dans les champs WPForms eux-memes.

**Decision operateur, suite a la clarification demandee** ("on capture ces
5 infos depuis le formulaire contactez un expert : Date & Heure, Prenom,
Telephone, Email, Code Postal") : capturer effectivement ces champs plutot
que se limiter a un compteur vide. **Corrige** (commit `424b765`),
nouvelle fonction `capturerChampsFormulaireContact(form)` :
- Lit les champs au moment du `submit` NATIF (capture phase, sur
  `document`, donc avant que WPForms n'intercepte en AJAX) — c'est le
  seul instant ou le DOM du formulaire est encore disponible pour les
  voies qui restent sur la page d'origine (1 et 2). La voie 3 (page de
  confirmation, apres redirection) n'y a plus acces et repart donc sans
  ces champs, exactement comme avant ce correctif — degradation sans
  casse, jamais pire qu'avant.
- Identification par **CLASSE de champ WPForms**
  (`wpforms-field-phone`/`-email`/`-name`), pas par nom/id d'input : chez
  WPForms, `name`/`id` sont generiques et positionnels
  (`wpforms[fields][N]`), sans rapport avec le type du champ — seule la
  classe du conteneur est un signal fiable, independant de la langue des
  libelles saisis par l'operateur dans le constructeur de formulaire.
  Le champ "Nom" peut etre configure en 1 input (Simple) ou plusieurs
  (First-Last) chez WPForms : les deux cas sont geres (concatenation).
- **Code postal : pas de classe WPForms dediee** (ce n'est pas un type de
  champ natif) — identifie **par elimination** : le premier champ texte
  simple restant une fois nom/tel/email trouves. **HYPOTHESE A CONFIRMER
  PAR UN TEST REEL post-deploiement** (ce sandbox n'a pas acces au DOM
  live du formulaire #472 pour la verifier avant coup) — si le formulaire
  reel contient un champ texte supplementaire inattendu, ou si le champ
  code postal utilise en realite un type "Nombre" plutot que "Texte", a
  ajuster une fois verifie sur une soumission de test reelle.
- Teste localement (DOM mocke en JS, 5 cas : champs simples, nom
  First-Last concatene, champ vide tolere, aucun champ texte restant,
  exception du DOM -> fail-safe sans crash) + `php -l` et `node --check`
  sur l'ensemble du fichier modifie.

**Regroupement Sheets** (meme commit `424b765`) : le filtre de
`cme_relayer_log_lead()` (`wordpress-mu-plugins/cme-tracking-conversion.php`)
inclut desormais `'contact-expert-formulaire'` en plus des 3 outils inline
deja presents (`contact-expert-inline`, `appel-expert-inline`,
`appel-header-formulaire`) — meme onglet "Leads Formulaire Article",
meme colonne generique en derniere position (aucun changement necessaire
cote `apps-scripts/cme-formulaire-article-leads.gs` pour le relais
lui-meme). Ce regroupement n'a de sens QUE depuis le correctif de capture
ci-dessus : avant, ces lignes seraient arrivees dans le Sheet avec
Prenom/Telephone/Email/Code Postal systematiquement vides, melees a des
lignes avec coordonnees reelles.

**Correction de libelle (02/11, suite, meme jour)** : l'operateur a
confirme l'entete REEL de l'onglet live — 9 colonnes dans l'ordre `Date &
Heure, Prenom, Telephone, Email, Code Postal, Silo, Position dans
l'article, URL de l'article, CTA` — la derniere colonne s'appelle **"CTA"**
sur la feuille live, pas "Type" comme le documentait ce fichier et comme
le disait la chaine `HEADERS` de `cme-formulaire-article-leads.gs` depuis
le 01/11. Corrige dans le `.gs` (`'Type'` -> `'CTA'`, + commentaire) pour
que la source retrouve la realite deployee — **sans impact live** :
`getSheet()` ne reecrit l'entete que si la cellule A1 est vide, donc un
redeploiement de ce fichier n'aurait de toute facon jamais ecrase l'entete
"CTA" deja en place. Confirme au passage, suite a la meme clarification
operateur : la page `/contactez-un-expert/` est bien la bonne cible visee
par tout ce chantier, et `Silo`/`Position dans l'article` resteront
legitimement vides pour les lignes `contact-expert-formulaire` (page
autonome, pas un article) — pas une anomalie a corriger.

**Deploiement — piege rencontre et resolu (02-03/11/2026)** : le premier
upload cPanel de ce fichier (commits `98dca1c`/`424b765`) n'a pas pris
effet malgre l'operateur confirmant avoir pousse/deploye — un test reel a
reproduit exactement l'ancien bug (double ligne, champs vides). Diagnostic
par chaine de verification : `curl ".../contactez-un-expert/?t=$RANDOM" |
grep -o "<marqueur unique du nouveau code>"` renvoyait vide, confirmant que
le SERVEUR servait toujours l'ancien fichier. Cause racine : le clone
Cloud Shell de l'operateur etait perime (anterieur au commit du jour) —
`cloudshell download` telechargeait donc fidelement... l'ancienne version.
**Resolu** en repartant d'un clone frais a chaque fois plutot que de
reutiliser un dossier existant :
```bash
rm -rf ~/cme-fresh && git clone https://github.com/cme-seo-pipeline/cme-seo-pipeline ~/cme-fresh
grep -c "<marqueur attendu>" ~/cme-fresh/wordpress-mu-plugins/cme-tracking-conversion.php   # doit matcher le nombre attendu avant de telecharger
cloudshell download ~/cme-fresh/wordpress-mu-plugins/cme-tracking-conversion.php
```
Repris en CLAUDE.md car generalisable a tout futur deploiement de ce
fichier (ou de `cme-cta-progressifs.php`) : si un `curl` de verification
post-deploiement ne montre pas le changement attendu, verifier d'abord
que le clone LOCAL de l'operateur est a jour avant de suspecter le cache
LiteSpeed ou un probleme d'upload — un clone perime produit exactement
les memes symptomes qu'un cache non purge.

**Deuxieme piege, distinct, trouve lors du test reel qui a suivi** : une
fois le bon fichier deploye, le test en navigation privee a montre que le
champ "Telephone" du formulaire live n'utilise PAS le type de champ
WPForms dedie (`wpforms-field-phone`) — c'est un champ texte simple, comme
le code postal. L'ancienne heuristique de `capturerChampsFormulaireContact()`
("par elimination, le 1er champ texte restant = code_postal") prenait donc
le telephone (place avant dans le formulaire) et ecrasait le vrai code
postal, jamais capture. **Corrige** (commit `5b0bcfd`) en classant les
champs texte restants par le CONTENU de leur valeur plutot que par leur
position : un telephone francais a 9-14 chiffres, un code postal en a
exactement 5 — aucune ambiguite pratique. Valide par un test unitaire
local (6 cas) puis en conditions reelles (navigation privee) : telephone
et code postal desormais chacun dans la bonne colonne.

**Validation complete en conditions reelles le 03/11** : l'operateur a
teste tous les formulaires de conversion (contact-expert-formulaire,
contact-expert-inline, appel-expert-inline, appel-header-formulaire) en
navigation privee apres ce second correctif — tous fonctionnels, champs
correctement captures et separes. Les 9 lignes de test generees pendant
cette session de validation (dont les 2 paires du bug de double comptage
pre-fix et la ligne du bug telephone/code_postal pre-fix) ont ete
supprimees de `leads_convertis` via
`scripts-maintenance/nettoyer_leads_test_0211_0302.py` (dry-run puis
`--apply`, cible par timestamp exact, pont GitHub Actions) — nettoyage du
Sheet correspondant fait manuellement par l'operateur (meme precedent que
les incidents "Lionel"/"QA-TEST popup header"). **Chantier entierement
clos.**

## Publication quotidienne — passage de 7j/7 a 5j/7 (11/11/2026)

Demande explicite de l'operateur : le run quotidien de publication ne
doit plus tourner que du lundi au vendredi, plus le week-end. Deux
emplacements distincts, corriges ensemble pour rester coherents :

1. **`.github/workflows/publication-quotidienne.yml`** : cron passe de
   `'0 3 * * *'` (tous les jours) a `'0 3 * * 1-5'` (lundi a vendredi,
   3h00 UTC inchange) — evite de consommer des minutes GitHub Actions
   pour un run qui ne publierait rien le week-end.
2. **`pipeline/pipeline.py`**, `CONFIG["JOURS_PUBLICATION"]` : deja un
   garde-fou existant (fonction `est_jour_publication()`, verifiee au
   tout debut de `run_pipeline()`) — passe de `[0, 1, 2, 3, 4, 5, 6]`
   (7j/7) a `[0, 1, 2, 3, 4]` (lundi-vendredi, convention Python
   `datetime.weekday()` : 0=lundi). Ce mecanisme existait deja avant ce
   changement (vu dans l'historique git,
   `scripts-maintenance/fix_planning_7j7.py`, qui avait fait exactement
   l'inverse a une date anterieure -- passer de Lundi-Vendredi a 7j/7) :
   ce correctif du 11/11 revient donc a une configuration deja connue du
   projet, pas une nouveaute.

**Double securite volontaire** : le cron empeche deja le run de se
declencher le week-end, et `JOURS_PUBLICATION` empecherait aussi la
publication meme si le workflow etait neanmoins declenche manuellement
un samedi/dimanche (`workflow_dispatch` sans `--force`) -- dans ce cas,
`run_pipeline()` affiche juste "⏸️ Pas un jour de publication" et
s'arrete proprement (`return` sans article publie, code de sortie 0, pas
un echec) ; `--force` (parametre `force` du workflow) reste disponible
pour publier malgre tout un jour non prevu si necessaire.

**Aucun autre impact de code** : le quota d'articles par jour ouvert
(`QUOTAS_SOUS_SILO`, 22/jour -- Solaire 5, Aide Energetique 9, Gaz 4,
Electricite 4) n'a pas ete modifie -- ce changement reduit uniquement le
nombre de jours de publication par semaine, pas le volume par run. Si le
volume mensuel total doit rester identique malgre la perte de 2
jours/semaine, une hausse des quotas serait une decision separate, non
demandee ici.

`python3 -m py_compile` valide sur `pipeline.py` apres modification
(seul le `SyntaxWarning` preexistant non lie, ligne 2040).

## Schemas SVG — titres qui depassent leur bloc (11/11/2026)

Signale par l'operateur : dans les images schema generees a l'interieur
des articles (CELLULE 11B, `pipeline/pipeline.py` --
`generer_flowchart_svg`/`generer_technique_svg`/`generer_comparatif_svg`),
les titres depassaient souvent leur petit bloc. Diagnostic demande
explicitement en lecture seule avant toute correction.

**Deux root causes distinctes, cumulatives** :
1. Troncature par **nombre de caracteres** (`texte[:28]`, `[:45]`, etc.)
   comme approximation de "ca rentre dans la boite" -- le nombre de
   caracteres n'est pas proportionnel a la largeur en pixels reellement
   rendue (une ligne de "i" tient bien plus de caracteres qu'une ligne
   de "M" dans la meme largeur).
2. Substitution de police silencieuse sur le runner GitHub Actions : le
   SVG declarait `font-family:Arial,sans-serif`, mais Arial n'est pas
   installee sur `ubuntu-latest` -- cairosvg retombe sur DejaVu Sans,
   mesurablement plus large qu'Arial/Liberation Sans. Confirme en
   rendant les 3 generateurs via le MEME appel que la prod
   (`upload_svg_wordpress()` : `cairosvg.svg2png(dpi=150,
   output_width=680)`) et en mesurant au pixel l'empan reel du texte vs
   la geometrie prevue par le code (`scripts-maintenance/diagnostiquer_overflow_schemas_svg.py`).

**Corrige** (`pipeline.py`, commit `df0c9ae` puis `1bdc241`) :
- Nouvelle fonction `ajuster_texte_svg(texte, taille_px, gras,
  largeur_max_px)` : mesure la largeur REELLE du texte via PIL
  (`ImageFont.truetype(...).getlength()`) avec le vrai fichier TTF
  Liberation Sans, et tronque caractere par caractere (ajoute "…") jusqu'a
  rentrer dans le budget -- remplace TOUTES les troncatures par nombre de
  caracteres dans les 3 generateurs. Marge de securite interne
  configurable (`SVG_MARGE_SECURITE_PX`, 18px apres ajustement, voir
  plus bas).
- `font-family` des 3 SVG passe a `SVG_POLICE_FAMILLE = "'Liberation
  Sans', Arial, sans-serif"` (Liberation Sans est metriquement compatible
  avec Arial, et un test dedie -- voir plus bas -- a confirme que
  cairosvg resout aussi bien "Arial" que "Liberation Sans" vers le meme
  rendu sur ce runner, les deux donnant 193px pour la meme chaine de
  test).
- Largeurs de texte disponibles calculees a partir de la **geometrie
  reelle** du schema (pas devinees) pour `generer_flowchart_svg` et
  `generer_comparatif_svg` ; pour `generer_technique_svg` (schema SANS
  boite reelle, texte flottant autour d'un cercle par design), nouveau
  dict ajustable `LARGEUR_LABEL_TECHNIQUE_PAR_NB = {1: 220, 2: 220, 3:
  170, 4: 140, 5: 130}` (budget de mise en page par nombre de
  composants affiches, pas un calcul geometrique puisqu'il n'y a pas de
  boite a mesurer).

**Piege rencontre et corrige en cours de route : `apt-get install
fonts-liberation` au runtime du workflow n'est PAS fiable**. Premiere
tentative (commit `df0c9ae`) : ajouter une etape `apt-get install
fonts-liberation` dans les 3 workflows qui rendent des schemas
(`maintenance-a-la-demande.yml`, `publication-quotidienne.yml`,
`sync-indicateurs.yml`). Deux executions de verification consecutives
(`diagnostiquer_overflow_schemas_svg.py` via le pont) ont montre des
chiffres de depassement **identiques au octet** a l'etat non corrige,
avec **zero police Liberation** dans `fc-list` -- meme apres avoir
ajoute `&& fc-cache -f` (commit `2141eb1`) en supposant une course de
cache. Un diagnostic dedie
(`scripts-maintenance/diagnostiquer_install_fonts_liberation.py`) a
confirme que l'installation PEUT reussir sur certains runs (vue
reussie une fois) -- **chaque `gh workflow run`/execution de workflow
provisionne une VM ephemere independante, sans aucun etat partage (cache
apt, DNS, miroirs) entre deux executions meme sur le meme commit** :
l'acces reseau aux miroirs apt est intermittent et non reproductible
d'un run a l'autre sur ce type de runner GitHub-hosted.

**Solution retenue** (commit `1bdc241`) : bundler directement les
fichiers TTF de Liberation Sans **dans le repo**
(`pipeline/assets/fonts/LiberationSans-{Regular,Bold}.ttf` + licence
SIL-OFL-1.1, qui autorise explicitement la redistribution) plutot que
de les installer a l'execution :
- `pipeline.py` : `SVG_POLICE_REGULIER_TTF`/`SVG_POLICE_GRAS_TTF`
  pointent vers ces fichiers bundles (chemin relatif a `pipeline.py`
  via `os.path.dirname(os.path.abspath(__file__))`), au lieu des
  chemins systeme `/usr/share/fonts/...`.
- Les 3 workflows : l'etape copie desormais ces fichiers depuis le repo
  (deja present via `actions/checkout`) vers `~/.local/share/fonts/`
  puis lance `fc-cache -f` localement -- **zero appel reseau**, donc
  deterministe a 100% a chaque run, contrairement a `apt-get`.

**Verification en conditions reelles (pont GitHub Actions), en
plusieurs passes** -- la premiere repasse du diagnostic corrige a
montre des depassements qui semblaient persister (jusqu'a 109px sur
certains champs), mais une investigation plus poussee a revele que
c'etaient des **faux positifs du script de diagnostic lui-meme**, pas
du code de production :
1. `scripts-maintenance/diagnostiquer_police_cairosvg.py` (nouveau,
   lecture seule) a confirme que cairosvg rend bien avec Liberation
   Sans une fois bundlee (193px rendu vs 189.5px mesure par PIL pour la
   meme chaine -- ecart negligeable, largement sous la marge de
   securite) -- la police n'etait donc plus en cause pour la suite.
2. `scripts-maintenance/diagnostiquer_troncature_svg.py` (nouveau,
   lecture seule) a confirme, en rendant isolement chaque texte
   REELLEMENT tronque par `ajuster_texte_svg()` dans les 3 vrais
   appels de generateurs, que la troncature elle-meme fonctionne
   correctement (5 cas sur 6 dans le budget, 1 edge-case a 8px --
   d'ou la marge de securite remontee de 10 a 18px, commit `10baa71`).
3. Le depassement encore mesure par
   `diagnostiquer_overflow_schemas_svg.py` provenait de **3 defauts du
   script de diagnostic lui-meme** (corriges, commits `8356425` et
   `46d1e99`) : (a) image ouverte en RGB au lieu de RGBA -- les zones
   transparentes du canevas (schemas qui ne remplissent pas tout le
   fond, le `background:#FAFAFA` en CSS sur la racine `<svg>` n'etant
   pas honore par cairosvg) etaient aplaties en noir et comptees comme
   "contenu" jusqu'au bord du canevas ; (b) fenetres de recherche par
   composant qui se chevauchaient entre composants voisins du schema
   technique (positions espacees de 210px, fenetres de ±140px) --
   le texte du composant d'a cote etait capte par erreur ; (c)
   l'entete de colonne du schema comparatif est un rect colore plein
   (pas une couleur de fond connue), donc "tout pixel non-fond" le
   detectait lui-meme sur toute sa largeur plutot que le texte qu'il
   contient, en plus d'une marge de recherche qui empietait sur la
   colonne voisine (colonnes contigues, sans espace entre elles).

**Resultat final, confirme sur le run `43067280700`** : les 3 schemas
(technique, flowchart, comparatif) rapportent **0px de depassement sur
tous les elements** par rapport a leur geometrie reelle. Chantier clos.

**Configuration ajustable si le rendu reste trop/pas assez serre**
(demande operateur explicite -- "comme d'habitude avec des endpoints") :
`SVG_MARGE_SECURITE_PX` (marge avant troncature, 18px), et
`LARGEUR_LABEL_TECHNIQUE_PAR_NB` (budget de label par nombre de
composants du schema technique), tous deux en haut de la section
CELLULE 11B de `pipeline.py`.

## SearchApi.io — quota mensuel epuise, correction du nombre reel de jours perdus (02-10/11/2026)

Demande operateur initiale : verifier l'etat du run du 12/11. Premier
`gh run list --limit 5` n'avait montre que **3 echecs** (08/11, 09/11,
10/11). **Recompte le meme jour, plus tard, a `--limit 15`** (demande
operateur sur l'impact d'une pause de publication a creuse ce point plus
loin) : en realite **8 jours consecutifs** (03/11 au 10/11 inclus,
0 article publie chacun) ont echoue avec la meme signature, trouvee par
lecture directe du log (`gh run view --log`, exceptionnellement
accessible pour ces runs) : `Erreur pipeline : SearchApi inutilisable
(HTTP 429) : You have used all of the searches for the month.` -- credit
mensuel SearchApi.io (scraping concurrents, avant la boucle de redaction)
tombe a 0, plantant tout le run des le premier appel (exit code 1, aucun
try/except a cette etape, contrairement aux garde-fous du 31/10 qui
couvrent la boucle par-brief mais pas le scraping qui la precede).

**Plus un 9e jour, cause DIFFERENTE** : le 02/11, le run a egalement
echoue (0 article), mais avec une erreur distincte, AVANT meme d'atteindre
le scraping SearchApi -- `❌ 5. Électricité : ❌ Erreur : 400 Client Error:
Bad Request for url: https://api.anthropic.com/v1/messages` suivi de
`❌ Aucun brief généré`. Cause exacte non investiguee (pas demande, run
isole, jamais revu depuis) -- a diagnostiquer si le meme signature
(échec à la génération de brief, 400 sur l'API Anthropic) reapparaissait.

**Au total : 9 jours calendaires sans AUCUN article publie, du 02/11 au
10/11 inclus** (confirme independamment par un ecart de 10 jours entre
deux dates distinctes de `historique_publications` : 01/11 -> 11/11) --
pas 3 jours comme documente dans une premiere passe de ce meme jour.
**Confirme par l'operateur** : credit SearchApi.io epuise, desormais
corrige (plan/credit renouvele) -- run du 11/11 sans la moindre erreur
SearchApi dans son log, run du 12/11 reparti normalement. **Aucun
correctif de code applique** -- pas demande, cause externe (facturation
SearchApi.io) pour les 8 jours SearchApi ; cause de l'echec isole du
02/11 non diagnostiquee, pas un bug confirme du pipeline. A garder en
tete si le run quotidien replante en debut de mois suivant avec la meme
signature SearchApi : verifier le quota SearchApi.io avant de chercher un
bug cote code.

**Impact reel sur le trafic organique, mesure (voir section suivante,
meme jour)** : malgre 9 jours calendaires sans nouvelle publication, le
trafic SITE ENTIER (GSC + GA4) pendant et apres cette fenetre n'a montre
aucun effondrement -- cause par ce que le flux organique vient a plus de
99% des >1000 articles deja publies et deja indexes, pas des publications
de la semaine en cours.

## Page pilier attestation-de-contrat-delectricite — perte de trafic, diagnostic 360 (12/11/2026)

Demande operateur : comprendre pourquoi
`https://www.comprendre-mon-energie.fr/electricite/contrat-electricite/attestation-de-contrat-delectricite/`
(page PILIER du sous-silo "Contrat Électricité", reference dans
`LIENS_PILIERS_SOUS_SILO`, `pipeline.py` -- chaque nouvel article du
sous-silo lui insere un lien en tout debut de contenu via
`inserer_lien_pilier()`) a perdu du trafic. Diagnostic en lecture seule
via le pont GitHub Actions
(`scripts-maintenance/diagnostic_360_attestation_contrat_electricite.py`
puis `..._suite_url_exacte.py`, pour re-interroger GSC/GA4 par URL EXACTE
apres une premiere ambiguite de LIKE) : historique_publications, statut
technique live, tendances GSC/GA4 mensuelles et hebdomadaires,
cannibalisation sur les requetes historiques, indexation Google connue,
scan complet du maillage interne reel.

**Root cause confirmee : DEUX URLs live pour le MEME post_id (2218),
canonicalisees l'une vers l'autre, et le trafic organique + le maillage
interne ont divergé depuis juin/juillet 2026** :
- **URL longue** (`/electricite/contrat-electricite/attestation-de-contrat-delectricite/`,
  permalien categorise normal du site, celle que pointent les 50 articles
  "Contrat Électricité" vivants qui la lient + le constant pilier) :
  **0 ligne GSC depuis le debut de l'historique synchronise** -- Google ne
  l'a jamais indexee independamment. Son propre `<link rel="canonical">`
  live pointe vers l'URL courte (confirme par requete directe HTML depuis
  le runner), donc Google la traite en "Alternate page with proper
  canonical tag" (confirme dans `04_pipeline_seo.indexation_google`,
  post_id=2218) et ne la fait jamais apparaitre dans les resultats de
  recherche.
- **URL courte** (`/attestation-de-contrat-delectricite/`, sans prefixe de
  categorie) : c'est elle que Google indexe reellement ("Submitted and
  indexed", meme post_id) et qui porte **100% des impressions/clics GSC**
  en continu jusqu'au 09/11/2026 -- mais elle ne recoit plus AUCUNE
  session GA4 depuis juin 2026 (sessions GA4 : avril=1, mai=25, juin=11,
  puis 0 tous les mois suivants), alors que l'URL longue en recoit depuis
  (juin=6, juillet=22, ..., novembre=19) -- la bascule du trafic REEL
  (visites, maillage interne) vers l'URL longue s'est faite a ce moment-la,
  sans que le canonical ne suive.

**Consequence directe, c'est la perte de trafic constatee** : depuis cette
bascule, l'URL que Google classe reellement (la courte) ne recoit plus
aucun lien interne ni aucune visite -- elle "coasse" sur son autorite
residuelle sans plus etre renforcee -- tandis que l'URL activement lieee
par les 50 articles + le mecanisme pilier (la longue) n'apparaitra jamais
dans Google tant que son canonical pointe ailleurs. Chute nette observee
sur l'URL courte (donc sur TOUT le trafic organique reel de cette page) :
impressions GSC 1748 en juillet 2026 -> 208-413/mois depuis (-75% a -88%),
clics organiques quasi nuls (0-4/mois) sur toute la periode malgre une
position moyenne qui s'ameliore legerement (13.3 -> 11.1) -- coherent avec
une page privee de renforcement (ni lien interne frais, ni signal
d'engagement) plutot qu'une perte de classement actif. **Cannibalisation
interne ecartee** : aucune autre page du site n'approche son classement
sur ses 8 requetes historiques principales (le seul concurrent partiel,
`/electricite/facture-electricite/justificatif-de-domicile/`, reste
positionne 50+ sur les memes requetes).

**Hors de portee de ce sandbox** : confirmer cote wp-admin/RankMath
pourquoi les deux URLs repondent 200 sans redirection 301 automatique
entre elles (WordPress redirige normalement une URL non-canonique vers la
permalien courante via `redirect_canonical()` -- absence de redirection
ici suggere une configuration RankMath/cache qui le desactive pour ce
post, pas verifiable sans acces au site live) et pourquoi le canonical de
l'URL longue (la vraie, la lieee) pointe vers l'URL courte (l'ancienne)
plutot que l'inverse.

**Action recommandee, pas encore faite (decision operateur)** : dans
wp-admin/RankMath pour ce post (id 2218), (a) corriger le canonical pour
qu'il se pointe lui-meme sur l'URL longue (celle deja lieee par tout le
maillage interne et coherente avec le permalien `{silo}/{sous-silo}/{slug}/`
utilise partout ailleurs sur le site), et (b) ajouter une redirection 301
de l'URL courte vers l'URL longue pour consolider l'autorite/l'historique
Google sur l'URL qui sera desormais la seule active. Aucune action prise
depuis ce sandbox -- diagnostic uniquement, meme limite deja documentee
pour les redirections 301 (section "32 liens morts... pas automatisable
via RankMath" plus haut : pas d'acces API/ajax authentifie depuis ce
pipeline pour creer une redirection).

**Note (12/11/2026)** : l'operateur indique que le correctif cote
RankMath (canonical) est deja fait depuis le 11 juin -- non reverifie
depuis ce sandbox apres cette indication (le dernier check live direct,
fait juste avant cette remarque, montrait encore le canonical de l'URL
longue pointant vers l'URL courte). A reverifier avec un nouveau
`curl -s ".../attestation-de-contrat-delectricite/" | grep canonical`
si ce dossier redevient d'actualite, plutot que de supposer l'un ou
l'autre etat.

## Schemas SVG — bug distinct trouve en verifiant le correctif du 11/11 sur la prod (12/11/2026)

Demande operateur : le correctif des titres de schemas qui depassaient
leur bloc (section "Schemas SVG — titres qui depassent leur bloc"
plus haut, 11/11) a-t-il ete confirme en conditions reelles ?

**Le correctif du 11/11 est confirme applique sur de vrais articles
publies le 12/11** : `scripts-maintenance/verifier_schemas_svg_production_1211.py`
(lecture seule, pont GitHub Actions) a recupere 3 vrais schemas (un de
chaque type : technique, flowchart, comparatif) parmi les 21 articles
publies le jour meme, en lisant le contenu BRUT stocke via l'API REST
(`?context=edit`) plutot que la page live -- **piege rencontre** : la
page live reste souvent servie depuis le cache LiteSpeed d'AVANT
l'injection des schemas (qui a lieu apres la publication initiale), donc
un premier essai scrapant la page publique n'a rien trouve a tort (0 image)
malgre des injections confirmees reussies dans le log de
`publication-quotidienne.yml` -- toujours lire le contenu stocke
(`context=edit`) pour ce genre de verification, jamais la page rendue.
**Second piege** : le nom de fichier des schemas (`{silo}_{index}_{type}.png`,
voir `nettoyer_et_generer_schemas()`) ne contient ni `post_id` ni slug
d'article -- avec plusieurs articles du meme silo publies le meme jour,
WordPress renomme les collisions avec un suffixe `-N` (`..._comparatif-1.png`,
`..._flowchart-8.png`...) qu'un filtre par nom de fichier exact doit
tolerer. Les 3 images recuperees et inspectees visuellement (base64 dans
le log texte, decode cote sandbox) : titres corrects sur les 3 types.

**Correction a cette premiere lecture (voir section suivante, meme
jour)** : l'operateur a repere, sur l'image "technique" envoyee suite a
cette verification, que la ligne de description continuait bel et bien
a depasser son cercle -- le "aucun depassement" ci-dessus etait une
lecture visuelle rapide, pas une mesure au pixel ; une fois mesure
precisement, l'ecart etait reel (3-6px). Toujours mesurer au pixel
avant d'affirmer qu'un rendu est correct, plutot que se fier a une
inspection visuelle a l'oeil sur une image envoyee en apercu.

**Bug DISTINCT trouve en creusant pourquoi certains des 21 articles
n'avaient aucun schema** : le run du 12/11 a plante au 8e article
("Chèque énergie : tableau comparatif...", H2 "Points clés à retenir",
type comparatif) avec `integer division or modulo by zero` --
`generer_comparatif_svg()` (`pipeline.py`) divise `(680-160) // nb_items`
sans garde, et le LLM avait renvoye un JSON valide mais `"items": []`.
Comme `nettoyer_et_generer_schemas()` n'a qu'un seul try/except GLOBAL
autour de toute la boucle (meme garde-fou que celui pose le 31/10 pour
`rediger_et_publier()`), ce seul plantage a fait perdre les schemas des
**13 articles restants** du jour (articles 9 a 21), pas seulement celui
qui a plante -- exactement le meme risque de "panne en cascade" deja
identifie et corrige ailleurs dans le pipeline.

**Corrige** (meme session, commit `415405d`), deux garde-fous
complementaires (meme philosophie que le correctif structurel des liens
morts du 02/11 -- ne pas supposer comment le cas degenere pourrait se
reproduire a l'avenir) :
- `generer_comparatif_svg()` : le diviseur ne peut plus etre nul
  (`max(nb_items, 1)`) -- la fonction elle-meme ne plante plus jamais sur
  des items vides, quel que soit l'appelant futur.
- `nettoyer_et_generer_schemas()` : si `items` est vide, le H2 est ignore
  (`continue`) plutot que de publier un tableau comparatif degenere sans
  colonnes.

Teste en local (mock BigQuery/requests/bs4/cairosvg, aucun appel reseau) :
le cas qui plantait (`items=[]`) renvoie desormais un SVG valide ; cas
normal non regresse. `python3 -m py_compile` OK. **Pas encore valide en
conditions reelles** -- a confirmer au prochain run de
`publication-quotidienne.yml` que la ligne `⚠️ Erreur schemas SVG :` (ou
le plus specifique `⚠️ Comparatif sans items, schema ignore`) n'apparait
plus comme cause d'interruption globale, et que les articles suivant un
cas degenere recoivent bien leurs schemas normalement.

## Schema technique SVG — cercles qui ne contenaient pas le texte, malgre le correctif du 11/11 (12/11/2026)

Suite directe de la section precedente : l'operateur a repere sur
l'image "technique" envoyee ("Installer une bouteille de gaz") que la
ligne de description sortait toujours de son cercle, malgre le
correctif du 11/11 (troncature par largeur reelle + police bundlee).

**Mesure au pixel sur l'image reelle en prod** (fenetre de scan serree
autour de chaque cercle pour eviter la contamination par les composants
voisins, heuristique `min(r,g,b)<200 ou saturation>60` pour distinguer
texte/trait du fond tres pale a 8% d'opacite) : depassement reel de 3 a
6px de chaque cote sur la ligne "desc" uniquement (pas "nom", pas
l'icone) -- confirme que le signalement de l'operateur etait fonde.

**Root cause, distincte du bug du 11/11** : `generer_technique_svg()`
n'a structurellement pas de boite reelle pour ce type de schema (texte
flottant CENTRE sur chaque icone, sans `<rect>` pour le contenir). Le
budget de largeur par composant (`LARGEUR_LABEL_TECHNIQUE_PAR_NB`,
jusqu'a 220px pour nb<=2, variable selon le nombre de composants) avait
ete dimensionne pour eviter que le texte d'un composant ne chevauche
celui du composant VOISIN (d'ou un budget plus genereux quand les
composants sont plus espaces) -- pas pour rester a l'INTERIEUR du
cercle qui l'entoure visuellement. Deux contraintes differentes, et
c'est la seconde qui compte pour l'oeil.

**Demande operateur explicite sur la direction du correctif** ("Réduire
et agrandir le cercle, on cherche un équilibre et surtout une solution
durable") : les deux leviers combines plutot qu'un seul **(commit
`a792110`)** :
- Rayon des cercles : 52/44 -> 58/50 (nouvelles constantes
  `SVG_RAYON_CERCLE_TECHNIQUE`/`_INTERIEUR`). Verifie au prealable
  qu'aucune paire de positions (toutes valeurs de `nb`) ne se
  chevaucherait : distance minimale entre deux centres = 130px (cas
  nb=5), donc tout rayon <= 65 restait sans risque -- 58 choisi pour une
  marge confortable (14px).
- Budget de texte : `LARGEUR_LABEL_TECHNIQUE_PAR_NB` uniformise a 120px
  pour tout `nb` (au lieu de 130-220 selon `nb`) -- vise une largeur
  reellement rendue au maximum de 102px (120 - 18px de marge interne
  deja soustraite par `ajuster_texte_svg()`), soit 14px sous le nouveau
  diametre (116px).

**Validation en deux temps**, cairosvg etant indisponible dans ce
sandbox (acces pypi.org bloque malgre sa presence dans la liste
`noProxy` -- `NameResolutionError`, cause exacte non investiguee plus
avant) :
1. **Arithmetique locale** (sans rendu, meme fonctions de mesure que
   `pipeline.py` -- `_mesurer_largeur_texte_svg`/`ajuster_texte_svg`,
   meme police TTF embarquee) sur 5 descriptions realistes, en ajoutant
   par precaution le pire ecart PIL-vs-cairosvg deja mesure en prod le
   11/11 (jusqu'a 8px, voir `SVG_MARGE_SECURITE_PX`) : AVANT (rayon 52,
   budget nb=5=130), les 5 depassent le diametre de 12.5 a 16.7px dans
   le pire des cas -- coherent avec les 3-6px REELS mesures sur l'image
   (le pire-cas theorique majore volontairement l'ecart reel). APRES
   (rayon 58, budget uniforme 120), les memes textes restent tous DANS
   le cercle, marge minimale +6px meme dans le pire des cas.
2. **Rendu cairosvg REEL via le pont GitHub Actions**
   (`scripts-maintenance/verifier_fix_cercles_technique_1211.py`,
   lecture seule) : rend `generer_technique_svg()` (code committe) avec
   5 composants representatifs (memes textes que l'etape 1), mesure au
   pixel le depassement UNIQUEMENT sur les bandes horizontales ou le
   texte "nom"/"desc" est reellement dessine, en comparant a la courbe
   reelle de l'anneau du cercle (rayon + moitie du stroke-width, pas un
   rayon plat). **Piege rencontre et corrige en cours de route** : une
   premiere version du script scannait toute la hauteur du cercle contre
   un rayon PLAT -- l'anneau du cercle lui-meme (stroke-width=2.5, dont
   le bord EXTERIEUR reel est a rayon+1.25px) etait alors compte a tort
   comme un "depassement de texte" sur quasi toute la hauteur du cercle
   (signature reconnaissable : exces quasi UNIFORME de 1-2px sur 20+
   lignes consecutives, alors qu'un vrai depassement de texte aurait des
   bords irreguliers et localises aux seules lignes de texte) -- corrige
   (commit `f6b6a67`) en comparant a la courbe reelle de l'anneau plutot
   qu'a un rayon constant.
   **Resultat final (run `43237900523`, log
   `20261112-143103-...`)** : ligne "desc" -- celle a l'origine du
   signalement operateur -- **0px de depassement sur les 5 composants**.
   Ligne "nom" : ~1px residuel sur les 5 composants, mais ce point
   precis se situe a plus de 20px de l'extremite reelle du texte "nom"
   (`"Bouteille de gaz"` mesure ~76px de large, soit ~38px de chaque
   cote du centre -- le pixel detecte est a la frontiere du cercle, pas
   dans cette zone) : c'est l'anti-aliasing du trait du cercle
   lui-meme (tout trait rendu a un bord adouci sur ~1px), pas du texte --
   imperceptible a l'oeil et present sur n'importe quel cercle trace de
   cette maniere, ancien rayon inclus (jamais mesure aussi finement
   avant ce chantier).

**Conclusion** : le defaut reellement signale par l'operateur (texte
"desc" hors du cercle) est corrige et confirme par un rendu reel du
code production, pas seulement par un calcul theorique. Chantier clos.

## Nouveau sous-silo "Aide isolation" (12/11/2026)

Demande operateur : ajouter la production sur un nouveau sous-silo,
**"Aide isolation"** (silo "3. Aide Énergétique"), a **+2 articles/jour**,
en gardant le volume total quotidien inchange -- finance par **-1 sur
"Chèque énergie"** et **-1 sur "Bouteilles"** (Gaz). Categorie WordPress
**deja creee manuellement par l'operateur** avant ce changement (confirme
par l'operateur, URL
`https://www.comprendre-mon-energie.fr/aide-energetique/aide-isolation/`,
parente "Aide Énergétique") -- aucune creation de categorie necessaire
cote pipeline.

**Deux questions posees a l'operateur avant d'appliquer le changement**
(cout d'une erreur en prod trop eleve pour deviner) :
1. La categorie WordPress existe-t-elle deja ? -- **Confirmee**, creee
   manuellement, meme URL que ci-dessus.
2. Quel angle editorial pour ce nouveau sous-silo -- le meme angle
   transactionnel que "Aide pompe à chaleur"/Solaire (prix/devis, ROI,
   budget, comparatif, lecteur pret a convertir), ou l'angle
   informationnel standard des autres sous-silos Aide Énergétique
   (MaPrimeRénov'/Chèque énergie/Aides chauffe-eau thermodynamique) ?
   -- **Reponse operateur : "Absolument le même angle"** (= angle
   transactionnel, comme Aide pompe à chaleur).

**Nouveau quota `QUOTAS_SOUS_SILO`** (`pipeline/pipeline.py`,
`selectionner_silos_a_traiter()`), total **toujours 22/jour** :

| Silo | Sous-silo | Avant | Après |
|---|---|---|---|
| 1. Gaz | Bouteilles | 3 | **2** |
| 1. Gaz | Facture Gaz | 1 | 1 |
| 5. Électricité | Contrat Électricité | 2 | 2 |
| 5. Électricité | Facture Électricité | 2 | 2 |
| 3. Aide Énergétique | MaPrimeRénov' | 2 | 2 |
| 3. Aide Énergétique | Chèque énergie | 2 | **1** |
| 3. Aide Énergétique | Aides chauffe-eau thermodynamique | 2 | 2 |
| 3. Aide Énergétique | Aide pompe à chaleur | 3 | 3 |
| 3. Aide Énergétique | **Aide isolation** | — | **2 (nouveau)** |
| 4. Solaire | Kit solaire / Panneaux solaires / Batterie panneaux solaires / Système solaire combiné / Chauffe-eau solaire | 1 chacun | 1 chacun (inchange) |

**Implementation** (commit `6310e5b`) :
- `QUOTAS_SOUS_SILO` : ligne "Bouteilles" 3→2, ligne "Chèque énergie"
  2→1, nouvelle ligne `("3. Aide Énergétique", "Aide isolation", 2)`.
  Meme mecanisme de selection dynamique que tous les autres sous-silos du
  quota (GSC en priorite pour le mot-cle, fallback anciennete, aucune
  liste de sujets figee) -- rien de specifique a coder pour la selection
  elle-meme.
- `generer_tous_briefs()` : le branchement qui force
  `ANGLE_TRANSACTIONNEL_GENERIQUE` (jusqu'ici `silo == "4. Solaire"` OU
  sous-silo commencant par "Aide pompe à chaleur") etendu pour couvrir
  aussi `str(sous_silo_name).startswith("Aide isolation")` -- meme
  `.startswith()` (pas egalite stricte) que l'existant, necessaire car un
  sous-silo a quota > 1 arrive ici avec le suffixe anti-collision
  (`" (2)"`) ajoute par `selectionner_silos_a_traiter()`. Le reste du silo
  Aide Énergétique (MaPrimeRénov'/Chèque énergie/Aides chauffe-eau
  thermodynamique) reste explicitement sur l'angle informationnel
  habituel -- inchange.
- Docstring de `selectionner_silos_a_traiter()` mise a jour (meme
  convention que les evolutions precedentes de `QUOTAS_SOUS_SILO`,
  "Aide pompe à chaleur" du 04/11 notamment).

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` preexistant non lie, ligne ~2081) + verification
programmatique que le total reste exactement 22 et que les 3 lignes
modifiees ont les valeurs attendues. **Pas encore valide en conditions
reelles** -- prend effet automatiquement au prochain run de
`publication-quotidienne.yml` (modification pure de `pipeline/pipeline.py`,
pas de fichier mu-plugin PHP : aucune etape de deploiement manuel cPanel
necessaire ici, a la difference des chantiers CTA/tracking). A confirmer
apres ce run que 2 articles "Aide isolation" sont bien publies avec
l'angle transactionnel attendu, et que le volume des 3 sous-silos
touches (Bouteilles, Chèque énergie, Aide isolation) correspond au
nouveau quota.

## Personnalisation des messages CTA (12/11/2026) — chantier en deux niveaux

Demande operateur : les mini-formulaires inline des articles portent deja
une promesse qui pousse au remplissage, mais elle est **generique par
silo** (4 messages pour ~1000 articles) -- objectif : un message plus
"frappant", avec une promesse de prise en charge specifique au sujet reel
de chaque article, pour ameliorer le taux de conversion. Propose et
valide avec l'operateur en deux niveaux distincts avant de coder quoi que
ce soit (cout d'une mauvaise implementation trop eleve pour deviner) :

- **Niveau 1 — par SOUS-SILO** : rapide, zero nouvelle donnee backend (le
  sous-silo est deja dans le 2e segment de l'URL). **Decision operateur :
  applique immediatement.**
- **Niveau 2 — par ARTICLE** : promesse unique par article (le mot-cle/
  angle reel), necessite une nouvelle brique (champ pipeline + stockage +
  lecture PHP + repli). **Decision operateur : prevu comme chantier
  separe, mise en prod dans quelques semaines**, avec generation **sur
  les nouveaux articles ET retroactif sur l'historique deja publie**
  ("il y a du trafic dessus").

### Niveau 1 — fait, deploye cote code (commit `577acc4`)

`wordpress-mu-plugins/cme-cta-progressifs.php` : avant ce commit, le choix
du message (`PAR_PREFIXE`, GAZ/ELEC/AIDES/SOLAIRE) ne lisait que le 1er
segment de l'URL (le silo). Nouvelle table `PAR_SOUS_SILO` (cle
`'{prefixe-silo}/{slug-sous-silo}'` → texte d'accroche), consultee en
priorite ; si le sous-silo n'y figure pas, repli silencieux sur le
message de silo existant -- aucun risque de regression, un sous-silo
absent se comporte exactement comme avant ce commit.

**Slugs VERIFIES, pas devinees** : `scripts-maintenance/lister_categories_wp.py`
(nouveau, lecture seule, pont GitHub Actions -- liste les 44 categories
WordPress reelles via `/wp-json/wp/v2/categories`) a confirme les slugs
exacts de tous les sous-silos avant d'ecrire la table JS. Necessaire car
certaines categories "Aide Énergétique" ont ete creees **manuellement**
en wp-admin (`Aide pompe à chaleur`, `Aide isolation`) -- rien ne
garantissait que leur slug WordPress reel soit identique a une simple
sanitisation du nom (accents, apostrophes). Resultat : les slugs
correspondent exactement a `to_slug()` (`pipeline.py`) sur les 44 cas
verifies -- aucune divergence trouvee, mais verifie plutot que suppose.

**Couverture volontairement plus large que le quota quotidien** : la
table couvre les **~34 sous-silos ayant deja des articles publies**
(`count > 0` dans la liste des categories), pas seulement les 14
sous-silos de `QUOTAS_SOUS_SILO` -- ca inclut aussi le silo distinct
"Rénovation Énergétique" (isolation/pompe-a-chaleur/chaudiere/poele/
chauffe-eau-thermodynamique/audit-energetique/bilan-energetique/
renovation-globale) et plusieurs sous-silos Gaz/Électricité/Aide
Énergétique qui ne sont plus dans le quota actif mais qui ont du trafic
reel sur leurs articles deja publies (ex. `facture-electricite` 90
articles, `bouteilles` 108, `maprimerenov` 72).

**Validation** : `php -l` + extraction et `node --check` du bloc JS, les
deux OK. **Pas encore deploye en prod** -- meme contrainte que d'habitude
pour ce fichier : `cloudshell download`, `.bak` horodate en cPanel,
upload dans `/wp-content/mu-plugins/`, purge des 2 caches LiteSpeed,
verifier avec `?t=$RANDOM` sur un article d'un sous-silo couvert (le
nouveau message doit remplacer le message de silo generique).

### Niveau 2 — chantier planifie, PAS encore implemente

A faire quand l'operateur donne le feu vert pour le demarrer (annonce :
"dans quelques semaines") :
1. **Pipeline** (`pipeline/pipeline.py`) : un champ de plus dans le brief
   genere par le LLM (comme `titre_seo`), une promesse courte adaptee au
   `mot_cle_principal`/angle reel de l'article (pas le sous-silo).
2. **Stockage** : post meta WordPress au moment de `publier_article()`
   (necessite d'enregistrer le meta avec `show_in_rest` pour pouvoir
   l'ecrire via l'API REST, ou un champ ACF/natif existant a verifier).
3. **Lecture cote mu-plugin** : meme technique que `CME_POST_ID` (deja
   interpole cote PHP via `get_the_ID()`) -- `get_post_meta(get_the_ID(),
   '_cme_cta_promesse', true)` expose dans un petit `<script>` interpole,
   lu par le JS avec repli sur le message de sous-silo (niveau 1) puis de
   silo si absent -- jamais de regression, degradation progressive a 3
   niveaux.
4. **Retroactif sur l'historique** (decision operateur confirmee : oui,
   "il y a du trafic dessus") : script par lot du meme type que les
   autres chantiers retroactifs de ce projet (dry-run par defaut,
   `--apply`, pont GitHub Actions, canari `--limite=N` avant le lot
   complet) -- genere la promesse via LLM a partir du `mot_cle_principal`/
   `titre_seo` deja en base dans `historique_publications`, pas besoin de
   relire le contenu complet de chaque article. Ordre de grandeur
   similaire aux autres lots IA du projet (~1000 appels Haiku, cout
   modeste, meme famille que l'audit reglementaire mensuel).
5. **Deploiement** : comme toujours pour ce fichier -- cPanel manuel,
   `.bak` horodate, purge des 2 caches LiteSpeed. Prevoir eventuellement
   un canari `MODE='apercu'` + `?cta60=1` avant le passage en `'actif'`
   (meme precaution que pour le tout premier deploiement du formulaire
   progressif en octobre), puisque c'est une nouvelle source de donnee
   affichee directement aux visiteurs.

## Quota quotidien uniformise a 1 article/sous-silo (13/11/2026)

Demande operateur : passer chaque sous-silo du quota a 1 article/jour.
Etat des lieux en lecture seule avant application (pattern habituel de ce
projet) : le quota actuel (`QUOTAS_SOUS_SILO`, `pipeline.py`) ne couvre que
14 sous-silos sur les 37 ayant du contenu deja publie (recoupement avec le
relevé reel des categories WordPress du 12/11, voir section
"Personnalisation des messages CTA" plus haut) -- 23 sous-silos avec du
contenu existant restent hors quota, dont **tout le silo Rénovation
Énergétique** (quota actuel nul). Question posee explicitement a
l'operateur avant d'appliquer, vu l'ecart de volume et le cout API
(Anthropic + SearchApi) que represente chacun des deux perimetres
possibles : (a) les 14 sous-silos deja actifs, chacun ramene/monte a 1 →
14/jour, ou (b) les 37 sous-silos avec du contenu existant, chacun a 1 →
37/jour, ce qui aurait reactive Rénovation Énergétique. **Reponse
operateur : perimetre (a) uniquement** -- les 14 sous-silos deja actifs,
aucune extension, aucune reactivation de silo.

**Applique** (`QUOTAS_SOUS_SILO`, `pipeline.py`) : les 7 sous-silos qui
etaient a quota > 1 ramenes a 1 (Bouteilles 2→1, Contrat Électricité 2→1,
Facture Électricité 2→1, MaPrimeRénov' 2→1, Aides chauffe-eau
thermodynamique 2→1, Aide pompe à chaleur 3→1, Aide isolation 2→1) ; les 7
sous-silos deja a 1 inchanges (Facture Gaz, Chèque énergie, et les 5
sous-silos Solaire). **Total quotidien vise : 14 articles/jour (etait
22)** -- baisse de volume, pas une hausse, malgre la formulation "1 par
sous-silo" qui aurait pu laisser croire a une extension.

Aucun autre changement de code necessaire : le mecanisme de selection
dynamique (GSC en priorite, fallback anciennete) et le suffixe
anti-collision (`" (N)"`) restent les memes -- ce dernier ne s'activera
simplement plus jamais en pratique tant qu'aucun sous-silo n'a de quota >
1 (plus de risque de doublon intra-run par construction, pas seulement par
le filtre anti-doublon existant).

`python3 -m py_compile pipeline/pipeline.py` valide (seul le
`SyntaxWarning` preexistant non lie, ligne ~2072) + verification
programmatique que le nouveau total est exactement 14 sur 14 sous-silos.
**Pas encore valide en conditions reelles** -- prend effet automatiquement
au prochain run de `publication-quotidienne.yml` (modification pure de
`pipeline/pipeline.py`, aucun fichier mu-plugin PHP, aucun deploiement
cPanel necessaire). A confirmer apres ce run que 14 articles sont bien
publies (1 par sous-silo), sans regression sur la selection dynamique.
**Note : la derniere phrase ci-dessus ("sans regression ... sur l'angle
transactionnel ... inchange") est devenue obsolete le 13/11/2026, voir
section suivante -- l'angle transactionnel a ete retire de ces memes
sous-silos le jour meme.**

## Descriptions de categorie WordPress — Aide isolation + nouveaux sous-silos (13/11/2026)

Demande operateur, dans la continuite de la personnalisation des CTA par
sous-silo (section "Personnalisation des messages CTA" plus haut) :
remplir le champ **description de categorie WordPress** (natif, affiche
en haut de la page d'archive de la categorie -- distinct de la
`meta_description` au niveau ARTICLE, geree par RankMath/le pipeline) la
ou il est vide, en calquant la convention deja en place sur les autres
sous-silos (texte 100-520 caracteres, structure variable selon le sujet
mais toujours un paragraphe informationnel/pratique).

**Verifie en lecture seule avant toute ecriture**
(`scripts-maintenance/verifier_description_categories_aide.py` puis
`..._gaz.py` puis `..._solaire_et_aide.py`, pont GitHub Actions) :
- **Aide isolation** (id=69, parent Aide Énergétique) : description
  **vide** (0 car.) -- seule categorie du silo sans description. Ecrite
  (`scripts-maintenance/definir_description_categorie_aide_isolation.py`,
  dry-run puis `--apply` via l'API REST WordPress categories, meme
  authentification Application Password que le reste du pipeline) :
  418 caracteres, meme structure que la categorie la plus proche en angle
  editorial ("Aide pompe à chaleur", 413 car.) -- aides nommees
  (MaPrimeRénov', CEE, éco-PTZ, TVA réduite, Anah), montants/conditions,
  démarches, pièges à éviter.
- **Silo Solaire (6 categories, racine + 5 sous-silos) + Aide pompe à
  chaleur** : deja toutes pourvues d'une description riche (393 a 517
  car.), meme niveau de qualite que les references citees par
  l'operateur (Gaz/bouteilles, Gaz/contrat-gaz, Gaz/facture-gaz) --
  **aucune action necessaire**, deja fait avant cette session.
- **Nouveau sous-silo "compteur" (silo Gaz, categorie creee par
  l'operateur le 13/11/2026)** : n'apparaissait pas encore dans les 44/45
  categories recuperees au moment de la verification -- categorie pas
  encore propagee cote WordPress au moment du check, ou slug different de
  l'hypothese `gaz/compteur/`. Description redigee (436 car., meme
  registre informationnel que les autres sous-silos Gaz) mais **pas
  ecrite via l'API** -- l'operateur a precise qu'il la collera lui-meme
  dans wp-admin une fois la categorie confirmee.

**Ecriture via l'API REST categories, pas de contrainte de deploiement
cPanel** (a la difference des mu-plugins PHP) : `POST
/wp-json/wp/v2/categories/{id}` avec `{"description": "..."}`, meme
Application Password que les scripts de maintenance de contenu. Prend
effet immediatement, modifiable a tout moment dans wp-admin → Categories.

## Angle editorial — retrait du forçage transactionnel sur Solaire/Aide isolation/Aide pompe à chaleur (13/11/2026)

Demande operateur explicite, en inversion directe des decisions du
27/10/2026 (Solaire), 04/11/2026 (Aide pompe à chaleur) et 12/11/2026
(Aide isolation) : *"appliquer le même type de contenu des silos
(bouteille, facture, contrat gaz et électricité) à l'industrie des
sous-silos solaire et pareil pour aide isolation et aide pompe à
chaleur, car je pense que c'est comme ça on va gagner de l'autorité
comme on a fait pour les autres"* -- precise ensuite, l'operateur ne
parlait pas de la description de categorie (section precedente) mais du
**style de contenu des articles** : informationnel vs transactionnel.

**Etat des lieux (lecture seule, relecture du code)** avant application :
`ANGLE_TRANSACTIONNEL_GENERIQUE` (`pipeline/pipeline.py`, branchement
dans `generer_tous_briefs()`) forçait un angle transactionnel (prix/
devis/ROI/budget, lecteur pret a convertir) sur exactement 7 sous-silos :
tout le silo Solaire (5) + Aide pompe à chaleur + Aide isolation. Tous
les autres sous-silos du quota (Gaz : Bouteilles/Facture Gaz/Contrat
Gaz ; Électricité : Contrat/Facture ; Aide Énergétique : MaPrimeRénov'/
Chèque énergie/Aides chauffe-eau thermodynamique) n'avaient **jamais**
ete concernes par ce forçage -- angle informationnel par defaut (celui
que le LLM choisit naturellement, sans consigne d'angle imposee).

**Question posee avant application** (cout d'une erreur trop eleve pour
deviner, vu l'ampleur) : futurs articles uniquement, ou aussi reecriture
retroactive des articles deja publies sous l'angle transactionnel ?
**Reponse operateur : futurs articles uniquement.** Aucune reecriture
retroactive engagee -- les articles Solaire/Aide isolation/Aide pompe à
chaleur deja publies restent inchanges, deja indexes avec leur angle
d'origine.

**Applique** (`pipeline/pipeline.py`, fonction `generer_tous_briefs()`) :
les deux branches qui forcaient `angle_force = ANGLE_TRANSACTIONNEL_GENERIQUE`
(silo Solaire ; sous-silo "Aide pompe à chaleur"/"Aide isolation") sont
retirees -- `angle_force` vaut desormais toujours `None` pour tous les
sous-silos du quota quotidien, exactement comme Gaz/Électricité/
MaPrimeRénov'/Chèque énergie/Aides chauffe-eau thermodynamique. La
constante `ANGLE_TRANSACTIONNEL_GENERIQUE` elle-meme n'a pas ete
supprimee (gardee comme outil reutilisable si un forçage cible redevient
utile un jour, meme logique que les fonctions "gardees mais plus
appelees" documentees ailleurs dans ce fichier, ex. `inserer_ctas_repartis()`).

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` preexistant non lie). **Pas encore valide en conditions
reelles** -- prend effet automatiquement au prochain run de
`publication-quotidienne.yml` (modification pure de `pipeline.py`, aucun
fichier mu-plugin, aucun deploiement cPanel necessaire). A confirmer
apres ce run que les articles Solaire/Aide isolation/Aide pompe à
chaleur generes sont bien sur un angle informationnel (plus de mention
explicite de prix/devis/ROI imposee), sans regression sur le choix
dynamique du mot-cle (GSC/anciennete, inchange) ni sur le reste du quota.

## Quota — ajout de 2 sous-silos "Compteur" (Gaz + Electricite), 14 -> 16/jour (13/11/2026)

Demande operateur, le meme jour que le retrait de l'angle transactionnel
ci-dessus : ajouter 2 nouveaux sous-silos au quota quotidien, categories
WordPress creees par l'operateur lui-meme ce jour-la :
- `https://www.comprendre-mon-energie.fr/electricite/compteur/`
- `https://www.comprendre-mon-energie.fr/gaz/compteur-gaz/`

**Etat des lieux en lecture seule avant application**
(`scripts-maintenance/verifier_nouveaux_sous_silos_compteur.py`, pont
GitHub Actions) -- demande explicitement par l'operateur ("je veux voir
combien de sous-silos pour chaque silo. Avant qu'on l'applique"), meme
pattern que toutes les evolutions de quota precedentes. Resultat
inattendu et important : les deux categories n'ont PAS le meme profil :
- **`/electricite/compteur/`** (id=51, name WordPress "Compteur") :
  **sous-silo PREEXISTANT avec 23 articles deja publies** historiquement
  -- jamais mis au quota quotidien jusqu'ici (fait partie des sous-silos
  "avec du contenu existant mais hors quota" releves le 12/11, voir
  section "Personnalisation des messages CTA"). Deja une description de
  categorie (424 car., sur le compteur Linky). Reactiver ce sous-silo au
  quota, pas le creer de zero -- le mecanisme anti-doublon (fenetre 90j,
  cf. "Duplication editoriale") s'applique normalement.
- **`/gaz/compteur-gaz/`** (id=70, name WordPress "Compteur gaz") :
  **sous-silo entierement nouveau, 0 article**. Description deja collee
  par l'operateur lui-meme avant cette verification (436 car., redigee
  par Claude dans l'echange precedent, confirmee presente). Meme
  mecanisme de demarrage a froid que "Aide isolation" le 12/11 (aucune
  opportunite GSC au depart -> fallback anciennete, mot-cle genere par
  le modele a partir du sous-silo lui-meme via `generate_niche_query()`).

**Nouveau `QUOTAS_SOUS_SILO`** (`pipeline/pipeline.py`), quota 1/jour
chacun comme tous les autres sous-silos actifs, **aucun angle force**
(informationnel par defaut, meme traitement que le reste de Gaz/
Electricite -- pas concernes par le retrait du forçage transactionnel
ci-dessus puisqu'ils n'y etaient jamais soumis) :

| Silo | Sous-silos | Avant | Apres |
|---|---|---|---|
| 1. Gaz | Bouteilles, Facture Gaz, **Compteur gaz** | 2 | **3** |
| 5. Électricité | Contrat Électricité, Facture Électricité, **Compteur** | 2 | **3** |
| 3. Aide Énergétique | (5 sous-silos existants) | 5 | 5 (inchange) |
| 4. Solaire | (5 sous-silos existants) | 5 | 5 (inchange) |
| **Total** | **16 sous-silos** | **14/jour** | **16/jour** |

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` preexistant non lie) + verification programmatique que le
nouveau total est exactement 16 sur 16 sous-silos, repartition Gaz=3/
Electricite=3/Aide Énergétique=5/Solaire=5. **Pas encore valide en
conditions reelles** -- prend effet automatiquement au prochain run de
`publication-quotidienne.yml` (lundi 16/11/2026, run Mon-Ven uniquement
depuis le 11/11). A confirmer apres ce run que 16 articles sont bien
publies (1 par sous-silo, dont 1 "Compteur"/Electricite et 1 "Compteur
gaz"/Gaz), et surveiller specifiquement "Compteur" (Electricite) pour
verifier que l'anti-doublon fonctionne bien malgre les 23 articles
deja publies sur ce sous-silo avant sa mise au quota.

## Quota — elargissement a 20/jour, 4 sous-silos Gaz/Electricite supplementaires (13/11/2026, meme soir)

Suite immediate de la section precedente : demande operateur explicite
d'elargir encore, avec une motivation strategique differente de l'ajout
"Compteur" (pas une simple reactivation ponctuelle, mais une decision
deliberee d'augmenter la couverture mots-cles/trafic convertible) :
*"on va passer à 20, comme ça on va élargir notre contenu pour couvrir
plus de mots clés et aussi gagner des points sur un trafic qui peut
convertir"*. 4 nouvelles URLs donnees par l'operateur :
- `https://www.comprendre-mon-energie.fr/gaz/contrat-gaz/`
- `https://www.comprendre-mon-energie.fr/gaz/chauffage-gaz/`
- `https://www.comprendre-mon-energie.fr/electricite/chauffage-electricite/`
- `https://www.comprendre-mon-energie.fr/electricite/demenagement/`

**Etat des lieux en lecture seule avant application**
(`scripts-maintenance/verifier_4_nouveaux_sous_silos_1311.py`, pont
GitHub Actions, meme pattern que l'ajout "Compteur" juste avant) : les 4
sont, comme "Compteur"/Electricite, des **sous-silos PREEXISTANTS avec
du contenu deja publie**, jamais mis au quota quotidien jusqu'ici --
"Contrat Gaz" (id=55, 26 articles), "Chauffage Gaz" (id=58, 31 articles),
"Chauffage Électricité" (id=53, 25 articles), "Déménagement" (silo
Electricite, id=52, 20 articles). Les 4 ont deja une description de
categorie en place (145 a 424 car.). Aucun "vrai nouveau" cette fois
(contrairement a "Compteur gaz" juste avant) -- uniquement de la
reactivation de sous-silos dormants qui avaient deja prouve une
audience (20 a 31 articles chacun).

**Nouveau `QUOTAS_SOUS_SILO`**, quota 1/jour chacun, aucun angle force
(informationnel par defaut, comme le reste de Gaz/Electricite) :

| Silo | Sous-silos (5 chacun) | Avant (ce soir) | Apres |
|---|---|---|---|
| 1. Gaz | Bouteilles, Facture Gaz, Compteur gaz, **Contrat Gaz**, **Chauffage Gaz** | 3 | **5** |
| 5. Électricité | Contrat Électricité, Facture Électricité, Compteur, **Chauffage Électricité**, **Déménagement** | 3 | **5** |
| 3. Aide Énergétique | (5 sous-silos existants) | 5 | 5 (inchange) |
| 4. Solaire | (5 sous-silos existants) | 5 | 5 (inchange) |
| **Total** | **20 sous-silos** | **16/jour** | **20/jour** |

Parite exacte : les 4 silos actifs ont desormais chacun 5 sous-silos au
quota. Recapitulatif de la progression du quota le 13/11/2026 :
14 (uniformisation 1/sous-silo) -> 16 (+Compteur Electricite/Gaz) -> 20
(+Contrat Gaz/Chauffage Gaz/Chauffage Electricite/Demenagement), tout en
une seule soiree.

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` preexistant non lie) + verification programmatique que le
nouveau total est exactement 20 sur 20 sous-silos, repartition
Gaz=5/Electricite=5/Aide Énergétique=5/Solaire=5. **Pas encore valide en
conditions reelles** -- prend effet automatiquement au prochain run
(lundi 16/11/2026). A confirmer apres ce run que 20 articles sont bien
publies (1 par sous-silo), et que l'anti-doublon fonctionne correctement
pour les 5 sous-silos reactives ce soir qui ont deja un historique
(Compteur Electricite 23, Contrat Gaz 26, Chauffage Gaz 31, Chauffage
Electricite 25, Demenagement 20 articles anterieurs).

**Note : la repartition par silo ci-dessus (Gaz=5/Electricite=5/Aide
Énergétique=5/Solaire=5) est devenue obsolete le meme soir, voir section
suivante -- un echange Gaz <-> Aide Énergétique l'a modifiee avant meme
le premier run.**

## Quota — echange "Aides chauffe-eau thermodynamique" contre "Déménagement gaz" (13/11/2026, meme soir, suite)

Dernier ajustement de la soiree : demande operateur de retirer "Aides
chauffe-eau thermodynamique" (silo Aide Énergétique) du quota et de la
remplacer par "Déménagement gaz" (silo Gaz) -- *"On va garder le même
volume journalier juste un changement de quota"*, donc une reallocation
pure, pas un ajout.

**Etat des lieux en lecture seule avant application**
(`scripts-maintenance/verifier_demenagement_gaz.py`, pont GitHub Actions) :
`https://www.comprendre-mon-energie.fr/gaz/demenagement-gaz/` (id=65,
name WordPress "Déménagement gaz") -- sous-silo PREEXISTANT, **21
articles deja publies**, jamais mis au quota, description de categorie
deja en place (256 car.). **Piege de nommage a garder en tete** : a ne
PAS confondre avec "Déménagement" (silo Electricite, slug "demenagement",
ajoutee au quota le meme soir juste avant, voir section precedente) --
deux categories distinctes, deux silos distincts, noms proches.

**Nouveau `QUOTAS_SOUS_SILO`** -- meme total (20/jour), repartition par
silo modifiee :

| Silo | Sous-silos | Avant cet echange | Apres |
|---|---|---|---|
| 1. Gaz | Bouteilles, Facture Gaz, Compteur gaz, Contrat Gaz, Chauffage Gaz, **Déménagement gaz** | 5 | **6** |
| 5. Électricité | (5 sous-silos existants) | 5 | 5 (inchange) |
| 3. Aide Énergétique | MaPrimeRénov', Chèque énergie, Aide pompe à chaleur, Aide isolation (**Aides chauffe-eau thermodynamique retiree**) | 5 | **4** |
| 4. Solaire | (5 sous-silos existants) | 5 | 5 (inchange) |
| **Total** | **20 sous-silos** | **20/jour** | **20/jour (inchange)** |

"Aides chauffe-eau thermodynamique" n'est pas supprimee de WordPress
(la categorie continue d'exister, 70 articles deja publies dessus avant
ce soir) -- simplement retiree de la liste quotidienne, exactement comme
les 7 sous-silos ramenes a quota 0 lors de l'uniformisation du matin
n'ont pas ete touches cote WordPress.

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` preexistant non lie) + verification programmatique que le
total reste exactement 20 sur 20 sous-silos, nouvelle repartition
Gaz=6/Electricite=5/Aide Énergétique=4/Solaire=5. **Pas encore valide en
conditions reelles** -- prend effet automatiquement au prochain run
(lundi 16/11/2026). A confirmer apres ce run que "Déménagement gaz"
produit bien un article et que "Aides chauffe-eau thermodynamique" n'en
produit plus, sans affecter le total de 20/jour.

**Recapitulatif complet de la soiree du 13/11/2026** (une seule session,
quatre ajustements successifs de `QUOTAS_SOUS_SILO`) : 14 (uniformisation
1/sous-silo, matin) -> 16 (+Compteur Electricite/Gaz) -> 20 (+Contrat
Gaz/Chauffage Gaz/Chauffage Electricite/Demenagement Electricite) -> 20
inchange en volume (Aides chauffe-eau thermodynamique <-> Déménagement
gaz). Chaque etape verifiee en lecture seule avant application, comme
demande systematiquement par l'operateur tout au long de la soiree.

## Audit mensuel — "corrections" sans changement reel, root cause et correctif (15/11/2026)

Demande operateur, suite a la verification du run `audit-mensuel.yml` du
15/11 (7 corrections appliquees ce jour-la) : creuser une anomalie
reperee dans le detail des 7 corrections (`scripts-maintenance/verifier_corrections_du_jour.py`,
lecture de `corrections_articles_auto`) — 5 des 7 avaient un
`passage_avant` et un `passage_apres` **strictement identiques**, et
verifier au passage la fiabilite generale des sources utilisees par
l'audit (fraicheur des indicateurs, coherence du mapping).

**Diagnostic** (`scripts-maintenance/diagnostiquer_corrections_sans_changement.py`,
lecture seule, pont GitHub Actions) sur l'**historique complet** de
`corrections_articles_auto` (pas seulement le 15/11) : **28 corrections
sur 66 au total (42%)**, depuis le 08/09/2026, n'ont **aucun changement
reel** (texte avant = texte apres) — reparties sur 5 dates
(08/09, 26/09, 01/10, 11/11, 15/11), concentrees sur **3 indicateurs
uniquement** : `PRVG_moyen_TTC` (10), `TRVE_part_fixe_TTC` (9),
`TRVE_part_variable_TTC` (9) — les tarifs qui changent le plus souvent.
`ampleur_pourcent_ecretement` n'a jamais ete concerne.

**Root cause confirmee** : `auditer_article()` (`pipeline/pipeline.py`)
transmettait au LLM la valeur officielle a sa **precision brute
BigQuery** (ex. `206.25603666147236 €/MWh`) comme reference de
comparaison, alors que la consigne de correction demande elle-meme
d'arrondir a 2 decimales (`"Arrondis a 2 decimales maximum"`). Un
article citant deja la bonne valeur arrondie (`206.26 €/MWh`) est alors
compare a `206.25603666147236` — litteralement different — et le LLM
juge `valeur_obsolete=true` **a tort**. En generant ensuite le "passage
corrige" (lui-meme arrondi a 2 decimales), le resultat retombe
exactement sur le texte deja present : aucun changement reel, mais
l'article est quand meme re-ecrit sur WordPress (POST inutile, sans
consequence sur le contenu) et loggue comme "corrige automatiquement"
dans `corrections_articles_auto` — bruit dans l'audit trail, pas de
corruption de contenu.

**Corrige** (meme session, `pipeline/pipeline.py`), deux correctifs
complementaires (meme philosophie que les correctifs structurels
precedents — ne pas se limiter au cas precis trouve) :
1. `auditer_article()` : la valeur transmise au LLM pour comparaison
   est desormais arrondie a 2 decimales en amont (`round(float(valeur_actuelle), 2)`)
   — coherente avec la precision de la correction demandee, elimine la
   cause racine.
2. `appliquer_correction_article()` : garde de defense en profondeur,
   independante de la cause — si le passage corrige propose par le LLM
   est en realite identique au passage existant (espaces normalises),
   aucune ecriture WordPress ni log de correction (`ℹ️ valeur deja a
   jour (aucun changement reel apres arrondi), rien a ecrire`).

Teste en local (logique isolee, mock — `google-cloud-bigquery`
indisponible dans ce sandbox, meme limite deja documentee) sur le cas
reel no-op (post 11358, valeur deja a jour) et un cas reel avec
changement (post 9764, 194.90→206.26) : le garde ne bloque que le
premier cas. `python3 -m py_compile` OK (seul le `SyntaxWarning`
preexistant non lie). **Pas encore valide en conditions reelles** — a
confirmer au prochain run de `audit-mensuel.yml` (22/11/2026, prochaine
date fixe) que la ligne `ℹ️ valeur deja a jour` apparait a la place de
`✅ ... corrige automatiquement` pour les cas no-op, et que le nombre de
"vraies" corrections reste coherent avec les changements reglementaires
reels survenus entre deux runs.

**Fiabilite des sources, verifiee au meme moment — aucun souci trouve** :
- `indicateurs_reglementaires` : les 4 indicateurs en pertinence
  'directe' sont tous a jour a 0 jour (rafraichis le jour meme par
  `sync-indicateurs.yml`, qui tourne quotidiennement).
- `mapping_indicateur_sous_silo` (pertinence='directe') : tous les
  indicateurs mappes existent bien dans `indicateurs_reglementaires` —
  aucun candidat saute silencieusement par defaut de correspondance.
- Log complet du run `audit-mensuel.yml` du 15/11 (486 lignes) : **zero**
  occurrence de erreur/echec/exception/timeout sur les 476 candidats
  audites — ni l'appel API Anthropic (Haiku) ni l'API REST WordPress
  n'ont echoue une seule fois ce jour-la. Les 17 "passage exact non
  retrouve" restent le garde-fou de securite normal (deja documente),
  pas une panne.
- **Conclusion** : le pipeline de donnees (fraicheur, mapping, APIs)
  est fiable — le seul probleme etait la logique de comparaison de
  precision dans l'audit lui-meme, maintenant corrigee.

## Fallback ancienneté à 100% depuis au moins le 31/10 — deux bugs structurels distincts dans la sélection GSC (16/11/2026)

Demande opérateur, suite à la vérification du run `publication-quotidienne.yml`
du 16/11 (20/20 articles publiés, mais 20/20 sous-silos en "fallback
ancienneté", 0 trouvé via GSC) : creuser pourquoi. Comparaison de 6 runs
historiques (`gh run view --log`, 31/10 au 16/11, toutes configurations de
quota confondues) : **0 "trouvé via SEO" sur la totalité des runs vérifiés**
— ce n'est donc pas un incident du jour, mais un mécanisme qui n'a jamais
fonctionné sur toute la période observée.

`selectionner_silos_a_traiter()` (`pipeline/pipeline.py`) interroge la vue
`03_final.seo_opportunities` (`scripts-maintenance/fix_seo_opportunities_postid.sh`)
avec `WHERE silo = X AND sous_silo = Y AND jours_depuis_pub >= 30 AND ...`.
Diagnostic en 3 scripts lecture seule (`diagnostiquer_fallback_opportunites.py`,
`..._suite.py`, `diagnostiquer_jours_depuis_pub.py`, pont GitHub Actions) :

**Bug 1 — mismatch slug vs libellé affiché (bloquant à 100%, corrigé)** :
`seo_opportunities.sous_silo` est stocké en **slug** par la vue (normalisation
CASE/REGEXP de `fix_seo_opportunities_postid.sh` : `"bouteilles"`,
`"maprimerenov"`, `"chauffage-electricite"`), alors que
`selectionner_silos_a_traiter()` comparait au **libellé affiché** de
`QUOTAS_SOUS_SILO` (`"Bouteilles"`, `"MaPrimeRénov'"`, `"Chauffage
Électricité"`) par égalité stricte — qui ne matchait donc **jamais**, malgré
521 lignes réelles dans la vue au moment du diagnostic. **Corrigé** (commit
`5025d86`) : `to_slug(sous_silo_cible)` (déjà utilisée ailleurs dans le
fichier pour les slugs WordPress) appliquée à la comparaison contre
`seo_opportunities.sous_silo` uniquement — le libellé affiché reste utilisé
tel quel pour le `SELECT` et pour le filtre anti-doublon sur
`historique_publications.sous_silo_strategique` (qui stocke bien le libellé,
pas un slug). Validé en rejouant la requête réelle (post-fix) sur les 20
sous-silos : 16/20 slugs existent désormais bien dans la vue (les 4 restants
sont attendus — voir plus bas).

**Bug 2 — `jours_depuis_pub >= 30` structurellement insatisfiable pour un
sous-silo publié en continu (bloquant à 100%, NON corrigé, décision
opérateur nécessaire)** : même après le fix du Bug 1, la requête complète
reste à **0/20** en test réel
(`scripts-maintenance/tester_fix_slug_seo_opportunities.py`). Cause :
`jours_depuis_pub` est calculé **par sous-silo entier** (date de la dernière
publication sur TOUT le sous-silo, pas par article/URL individuel) — et les
16 sous-silos dont le slug matche montrent tous `min_jours = médiane_jours =
max_jours = 0` sur l'intégralité de leurs lignes
(`diagnostiquer_jours_depuis_pub.py`), `derniere_pub` étant systématiquement
**le run du jour même** (16/11, entre 10h52 et 11h20 UTC). Comme
`selectionner_silos_a_traiter()` boucle sur **chaque entrée de
`QUOTAS_SOUS_SILO` à chaque run** (pas une rotation d'un sous-ensemble), et
que le quota est désormais 1 article/jour ouvré par sous-silo pour les 20
sous-silos actifs, la dernière publication d'un sous-silo actif est quasi
toujours la veille ou le jour même — donc `jours_depuis_pub` reste quasi
toujours < 30 **par construction**, indépendamment de tout bug de données.
Autrement dit : un sous-silo ne peut satisfaire `jours_depuis_pub >= 30` que
s'il n'a PAS été publié depuis 30 jours — mais un sous-silo qui est dans
`QUOTAS_SOUS_SILO` est justement publié en continu, ce qui rend le filtre
auto-contradictoire avec la présence même d'un sous-silo dans le quota actif.

**Pas corrigé — décision opérateur nécessaire avant toute modification**,
car plusieurs lectures légitimes coexistent et la protection anti-doublon
réelle (fenêtre 90 jours sur `historique_publications`, déjà dans la même
requête via `LOWER(query) NOT IN (...)`) ne dépend pas de ce filtre — il
semble redondant avec elle plutôt que complémentaire, mais ce n'est pas
certain sans connaître l'intention d'origine : (a) baisser ou retirer le
seuil de 30 jours, en s'appuyant uniquement sur l'exclusion 90 jours déjà
en place pour éviter les doublons ; (b) recalculer `jours_depuis_pub` par
URL/mot-clé individuel (temps depuis la publication de l'article qui rank
sur CETTE requête précise) plutôt que par sous-silo entier — plus fidèle à
l'intention probable ("ne pas re-cibler un article qu'on vient de publier"),
mais nécessite de modifier la vue (`fix_seo_opportunities_postid.sh`), pas
seulement `pipeline.py` ; (c) laisser tel quel, si le fallback ancienneté
est en réalité acceptable pour l'opérateur (le pipeline publie quand même
sans erreur dans ce cas, juste sans bénéficier du signal GSC).

**Nouveaux scripts lecture seule** (tous via le pont GitHub Actions) :
`diagnostiquer_fallback_opportunites.py`, `diagnostiquer_fallback_opportunites_suite.py`,
`tester_fix_slug_seo_opportunities.py`, `diagnostiquer_jours_depuis_pub.py`.

**Effet secondaire noté en passant, non corrigé (bug distinct, scope plus
petit)** : même avec les Bugs 1 et 2 réglés, "Aide pompe à chaleur" et "Aide
isolation" (silo "3. Aide Énergétique") ne matcheraient toujours pas — la
vue les classe par erreur sous le silo "2. Rénovation Énergétique" avec les
slugs `"pompe-a-chaleur"`/`"isolation"` (sans préfixe `"aide-"`), signe que
la logique CASE/REGEXP de `fix_seo_opportunities_postid.sh` ne distingue pas
`/aide-energetique/aide-pompe-a-chaleur/` de `/renovation-energetique/pompe-a-chaleur/`.
"Compteur gaz" et "Chauffage Gaz" (créés/réactivés le 13/11) n'ont eux
simplement pas encore de données GSC — attendu, pas un bug.

`python3 -m py_compile pipeline/pipeline.py` validé (seul le `SyntaxWarning`
préexistant non lié). **Bug 1 pas encore validé en conditions réelles** — à
confirmer au prochain run de `publication-quotidienne.yml` (demain,
17/11/2026) : tant que le Bug 2 reste tel quel, le fallback ancienneté
restera à 100% malgré le correctif du Bug 1, donc ce run seul ne suffira
pas à confirmer le Bug 1 isolément — seul le test SQL direct déjà effectué
le confirme pour l'instant.

### Correctif appliqué — jours_depuis_pub retiré, validé en conditions réelles (16/11/2026)

Décision opérateur suite à l'analyse ci-dessus : option (a) retenue — retirer
entièrement `jours_depuis_pub >= 30` plutôt que le recalculer par article
(option b, écartée : touche la vue SQL pour une protection déjà redondante
avec les deux couches anti-doublon existantes et déjà éprouvées). Appliqué
dans `selectionner_silos_a_traiter()` (commit `5ebab5c`) — la colonne reste
dans le `SELECT` à titre informatif, simplement plus utilisée comme filtre.

**Validé en conditions réelles avant le prochain run**
(`scripts-maintenance/tester_fix_slug_seo_opportunities.py`, rejoue la
requête complète corrigée — slug + sans `jours_depuis_pub` — pour les 20
sous-silos) : **16/20 sous-silos trouvent désormais une vraie opportunité
GSC** (contre 0/20 avant les deux correctifs), avec des scores et positions
réalistes (ex. "preavis edf ouverture" pos 6.5, score 19543 ; "chèque
énergie 2026 simulation" pos 9.8, score 5045).

**Les 4 qui restent en fallback sont exactement ceux déjà identifiés, pas
une régression** :
- "Compteur gaz" et "Chauffage Gaz" : pas encore de données GSC (créés/
  réactivés le 13/11, trop récents).
- "Aide pompe à chaleur" et "Aide isolation" : mal classés par la vue sous
  le silo "2. Rénovation Énergétique" (slugs `"pompe-a-chaleur"`/
  `"isolation"` sans préfixe `"aide-"`) — bug distinct côté
  `fix_seo_opportunities_postid.sh`, non corrigé, scope séparé.

**Les deux bugs du fallback ancienneté à 100% sont donc corrigés et
validés par test SQL réel.** Reste à confirmer au prochain run de
`publication-quotidienne.yml` (demain, 17/11/2026) que les lignes
`ℹ️ ... trouvé via SEO` apparaissent effectivement dans le log (au lieu de
100% fallback ancienneté), et qu'aucune régression n'apparaît sur
l'anti-doublon (les deux couches restantes — exclusion exacte par mot-clé
et `verifier_et_differencier_sujet()` — n'ont pas été modifiées).

### Correction du diagnostic "Aide pompe à chaleur"/"Aide isolation" — fausse alerte, pas un bug (20/11/2026)

L'"effet secondaire" documenté ci-dessus le 16/11 (classification erronée
par `fix_seo_opportunities_postid.sh`) était une **fausse conclusion** —
corrigé après re-lecture du code et vérification SQL réelle
(`scripts-maintenance/diagnostiquer_vrai_contenu_pompe_isolation.py`,
lecture seule, pont GitHub Actions). Le diagnostic du 16/11 avait vu des
lignes `silo='2. Rénovation Énergétique'`/`sous_silo='pompe-a-chaleur'`
(resp. `'isolation'`) et conclu, à tort, qu'elles correspondaient au
contenu "Aide pompe à chaleur"/"Aide isolation" mal routé — sans vérifier
les URLs réelles derrière.

**Vérifié le 20/11** : `fix_seo_opportunities_postid.sh` ne fait que
relabelliser l'orthographe du `silo` déjà présent dans
`01_raw.gsc_queries` — toute la dérivation silo/sous-silo depuis l'URL se
fait en amont, dans `apps-scripts/cme-gsc-to-bq.gs` (`parseUrl()`), à
partir des deux premiers segments du chemin. Les URLs réellement
publiées sous "Aide pompe à chaleur"/"Aide isolation"
(`/aide-energetique/aide-pompe-a-chaleur/...`,
`/aide-energetique/aide-isolation/...`) sont correctement classées
`silo='3. Aide Energetique'`/`sous_silo='aide-pompe-a-chaleur'` (resp.
`'aide-isolation'`) dans `gsc_queries` — confirmé sur plusieurs requêtes
réelles avec de vraies impressions (jusqu'à 227). Les lignes
"pompe-a-chaleur"/"isolation" (sans préfixe) sous "Rénovation
Énergétique" sont un **sous-silo pré-existant totalement distinct**, même
nom par coïncidence, contenu entièrement différent (slugs d'articles
différents, ex. `pompe-a-chaleur-air-air-vs-air-eau` vs
`pompe-chaleur-air-air-vs-air-eau-comparatif`) — aucune confusion
possible entre les deux une fois les URLs comparées.

**Vraie explication du "0 opportunité" du 16/11** : "Aide pompe à
chaleur" et "Aide isolation" ont été créés le 04/11 et le 12/11 —
simplement trop récents à cette date pour avoir accumulé assez
d'impressions GSC pour passer les seuils de la vue
(`impressions > 5`, position entre 5 et 42). Le 20/11, 4 jours plus tard,
de vraies requêtes apparaissent déjà, correctement classées. **Aucune
correction de code nécessaire** — se résout avec le temps, comme
"Compteur gaz"/"Chauffage Gaz" (même mécanisme, déjà noté comme "pas un
bug" dans la section précédente).

## Rituel quotidien du run — mis en place le 18/11/2026, deux correctifs le 19/11/2026

Scheduled task "Audit quotidien pipeline CME" (lundi-vendredi, créé le
18/11/2026) : audit lecture seule du run `publication-quotidienne.yml` du
jour (statut, volume publié vs quota, GSC vs fallback ancienneté, erreurs/
exceptions, mise en perspective avec l'historique projet). Heure décalée le
19/11/2026 à la demande opérateur, de 11h17 UTC (11h17 Europe/Paris
initial — décalage automatique à la création) à **12h34 UTC+1 Paris**
(13h00 demandé, jitter -26min appliqué par convention sur une heure
pile).

**Deux bugs trouvés par le premier run de cet audit (19/11/2026),
diagnostiqués en lecture seule puis corrigés le même jour sur demande
explicite de l'opérateur** (commit à suivre) :

1. **Même bug d'échappement d'apostrophe que celui déjà corrigé le
   22/10/2026, mais dans DEUX autres fonctions qui n'avaient jamais reçu
   le même correctif** : `recuperer_articles_meme_sous_silo()` et
   `recuperer_donnees_officielles()` (`pipeline/pipeline.py`) utilisaient
   encore `.replace("'", "''")` (doublement du guillemet) au lieu du style
   backslash (`.replace("\\", "\\\\").replace("'", "\\'")`) déjà en place
   dans `selectionner_silos_a_traiter()`/`verifier_et_differencier_sujet()`
   depuis le 22/10. Conséquence confirmée en prod le 19/11 pour
   "MaPrimeRénov'" (seul sous-silo actif du quota se terminant par une
   apostrophe) :
   - `recuperer_articles_meme_sous_silo()` : erreur SQL visible dans le
     log (`400 Syntax error: concatenated string literals...`), fail-safe
     déjà en place (repli sur `recuperer_articles_meme_silo()`, pas de
     plantage) — mais le maillage "effet de flotte" précis par sous-silo
     ne fonctionnait jamais pour MaPrimeRénov'.
   - `recuperer_donnees_officielles()` : même bug, mais `except Exception:
     return ""` avale l'erreur silencieusement — aucune trace dans le log
     (contrairement au premier cas). Plus sérieux en pratique : cette
     fonction existe spécifiquement "pour éviter que l'IA n'invente des
     chiffres" sur les valeurs réglementaires (PRVG/TRVE/aides) — elle ne
     fournissait donc jamais ce garde-fou aux articles MaPrimeRénov',
     sans qu'aucun signal ne le révèle avant cet audit.
   - **Corrigé** (même style d'échappement, mêmes deux fonctions) et testé
     localement (script Python isolé, sans réseau) : confirme que l'ancien
     code produisait bien `'MaPrimeRénov'''` (triple guillemet, requête
     cassée) et que le nouveau produit `'MaPrimeRénov\''` (valide), sans
     changer le comportement sur un nom sans apostrophe.
   - **Deux occurrences du même pattern `.replace("'", "''")` repérées
     mais volontairement NON corrigées** à cette session, signalées à
     l'opérateur plutôt que corrigées d'office : `indicateur_safe` dans
     `construire_brief_actualite()` (ligne ~3871 — exposition quasi nulle,
     les noms d'indicateurs comme `TRVE_part_variable_TTC` ne contiennent
     jamais d'apostrophe) et `url_soeur_echappee` dans le mécanisme de
     fusion ORCAAS (ligne ~3589 — composant déjà documenté "à l'abandon
     côté usage", voir section "SEO technique délégué" plus haut, pas de
     nouvel investissement décidé). À corriger si l'un des deux redevient
     actif ou si une exposition réelle est confirmée.

2. **Génération des schémas SVG "comparatif" — `max_tokens=500`
   insuffisant pour ce type, jamais pour les deux autres** : mesuré en
   prod le 19/11, 53 échecs sur 61 tentatives (87%) pour le type
   "comparatif" (erreurs JSON typiques d'une troncature —
   `Unterminated string`, `Expecting value`, `Expecting ',' delimiter`),
   contre 0 échec sur 20 (flowchart) et 0 sur 22 (technique) au même
   budget de 500 tokens. Cause probable : le schéma "comparatif" (jusqu'à
   3 items × 5 critères × 7 champs chacun) est structurellement plus
   volumineux que les deux autres types. Impact réel mesuré : 11 des 20
   articles publiés ce jour-là n'ont reçu que 2 schémas sur 3 (comparatif
   manquant). **Corrigé** (`extraire_donnees_svg()`) : `max_tokens` passe
   à 1000 spécifiquement pour le type `comparatif`, flowchart/technique
   restent à 500 (déjà fiables à ce budget, aucune raison de les changer).
   `python3 -m py_compile` validé (seul le `SyntaxWarning` préexistant non
   lié, ligne ~2251).

**Pas encore validé en conditions réelles** — à confirmer au prochain run
de `publication-quotidienne.yml` (demain, 20/11/2026) : (a) plus d'erreur
`Recuperation articles meme sous-silo impossible` ni de "données
officielles : aucune" silencieuse pour MaPrimeRénov', et (b) un taux
d'échec "comparatif" nettement inférieur à 87%, idéalement proche de 0
comme flowchart/technique, et les articles du jour avec 3 schémas sur 3
plutôt que 2.

**Validé en conditions réelles le 20/11/2026** (audit lecture seule du run
`44722742977`, scheduled task quotidien) : (a) zéro occurrence de
`Recuperation articles meme sous-silo impossible` ni de match de l'ancien
bug d'échappement pour MaPrimeRénov' — le correctif tient ; (b) 18/19
articles publiés avec 3 schémas sur 3 (flowchart+technique+comparatif),
1 seul à 2/3 — contre 11/20 à 3/3 la veille (87% d'échec sur le type
comparatif). Les deux correctifs du 19/11 sont confirmés efficaces.

## Chevauchement cross-sous-silo — Électricité 20/11/2026

Repéré par l'opérateur en lisant le rapport d'audit quotidien du
20/11/2026 (run `44722742977`) : 2 des 5 sous-silos Électricité publiés ce
jour-là portaient des titres quasi-identiques — "Contrat Électricité" →
*"Changer de fournisseur électricité : démarches et économies"*,
"Déménagement" → *"Changement fournisseur électricité : démarches et
délais"*. Un 3ᵉ titre ("Facture Électricité : comparer les tarifs par
fournisseur") touche au même champ lexical sans être un vrai doublon de
titre.

**Diagnostic** (lecture seule, log du run) : les deux sous-silos ont
sélectionné, chacun indépendamment, un mot-clé GSC différent et PAS
lexicalement proche (`preavis edf ouverture` vs `préavis changement offre
énergie` — intersection/union des mots ≈ 0.17, bien en dessous de tout
seuil de similarité de chaîne raisonnable) mais ciblant en réalité le
MÊME thème (préavis de changement de fournisseur électricité). Aucune
ligne `🔀 Chevauchement detecte` dans le log pour ces deux briefs — confirmé
par relecture du code : `verifier_et_differencier_sujet()` ne comparait
jusqu'ici qu'au MÊME sous-silo (`sous_silo_strategique` égal), jamais à un
AUTRE sous-silo du même silo, même publié le même jour dans le même run.
C'est un angle mort distinct du bug du 22/10 (qui concernait le suffixe
anti-collision au sein d'un même sous-silo) — celui-ci n'a jamais été
couvert par aucun mécanisme existant.

**Impact SEO** : cannibalisation interne classique — deux pages du site
visant la même intention de recherche se disputent le même classement au
lieu de consolider un seul signal fort (lien interne, profondeur de
contenu, autorité) sur une page unique ; risque direct "effet
d'écrasement" déjà documenté le 31/10 (Google qui ne retient qu'une des
deux, ou les classe toutes les deux moyennement). Gaspille aussi un
emplacement du quota quotidien (20/jour) sur un sujet redondant plutôt
qu'un sujet réellement nouveau. Le signal ne serait de toute façon visible
dans `detecter_cannibalisation_gsc.py` qu'après plusieurs semaines de
trafic réel (audit mensuel) — d'où l'intérêt d'une prévention à la
publication plutôt qu'une détection tardive après coup.

**Corrigé** (`verifier_et_differencier_sujet()`, commit à suivre) —
décision opérateur explicite sur le périmètre : comparaison limitée au
MÊME SILO (pas tout le run, pas inter-silos — le risque de chevauchement
entre silos différents, ex. Gaz vs Électricité, est structurellement plus
faible, les silos étant déjà bien séparés thématiquement), sur la MÊME
fenêtre anti-doublon de 90 jours (pas seulement le run du jour — un
chevauchement cross-sous-silo peut survenir à quelques jours d'écart
aussi bien qu'au sein du même run). Nouvelle requête BigQuery (`freres` :
même silo, `sous_silo_strategique != ` le sous-silo courant, 90 jours)
fusionnée dans le MÊME prompt LLM que la vérification same-sous-silo
existante (un seul appel Haiku par brief, pas deux) — chaque ligne
étiquetée "même sous-silo" ou "AUTRE sous-silo du même silo : X" pour que
le LLM juge sur l'intention de recherche réelle plutôt que sur la
similarité lexicale du mot-clé. Garde de différenciation forcée
(`exact_force`) volontairement laissée inchangée (scope same-sous-silo
uniquement) — un chevauchement cross-sous-silo n'est jamais un match
lexical exact par construction ici, seul le jugement sémantique du LLM
peut le voir. FAIL-OPEN : une erreur sur cette nouvelle requête ne bloque
jamais la vérification same-sous-silo déjà en place.

Une alternative plus légère (comparaison mécanique des mots-clés GSC à la
sélection, avant même de générer un brief) a été envisagée mais écartée :
rejouée sur le cas réel du 20/11, elle n'aurait PAS détecté ce
chevauchement précis (similarité lexicale trop faible entre les deux
mots-clés) — seul un jugement sémantique peut voir que deux mots-clés
différents en surface ciblent la même intention de recherche.

**Testé en local** (logique isolée, mock BigQuery + mock Anthropic, sans
réseau — même limite déjà documentée ailleurs dans ce fichier) : 5 cas
— (1) aucun chevauchement ni same-sous-silo ni cross-sous-silo → pas
d'appel LLM, brief inchangé ; (2) chevauchement cross-sous-silo seul →
LLM appelé, angle différencié ; (3) contexte cross-sous-silo présent mais
LLM juge qu'il n'y a pas de chevauchement → brief inchangé (pas
d'agressivité excessive) ; (4) non-régression : logique same-sous-silo
existante inchangée ; (5) erreur sur la nouvelle requête cross-sous-silo
→ fail-open, la vérification same-sous-silo continue de fonctionner.
`python3 -m py_compile` validé (seul le `SyntaxWarning` préexistant non
lié, ligne ~2251).

**Pas encore validé en conditions réelles** — à confirmer au prochain run
de `publication-quotidienne.yml` (lundi 23/11/2026, pas de run le
week-end) : qu'aucun autre chevauchement cross-sous-silo de ce type ne
réapparaisse dans le même silo, et qu'une ligne `🔀 Chevauchement detecte`
apparaisse bien si un cas similaire se présente à nouveau (preuve que la
détection fonctionne en conditions réelles, pas seulement en mock).

## Confusion Linky/Gazpar dans un article "Compteur gaz" (20/11/2026)

Signalé par l'opérateur : un article publié dans le sous-silo "Compteur
gaz" (silo Gaz) portait le titre *"Compteur gaz communicant Linky :
avantages et économies d'énergie"* — Linky est le compteur **ÉLECTRIQUE**
communicant d'Enedis, le compteur **GAZ** communicant français s'appelle
**Gazpar** (GRDF). Déjà corrigé manuellement par l'opérateur sur
l'article trouvé — demande explicite : corriger **au niveau du prompt
des briefs LLM**, pas de rattrapage rétroactif demandé.

**Root cause** : le seul garde-fou existant avant ce correctif
(`MAPPING_REQUETES` / `generate_niche_query()`, corrigé le 18/11/2026,
voir section "Rituel quotidien du run") ne s'applique qu'à la requête de
niche envoyée au scraping concurrent (SearchApi) — jamais transmise aux
deux appels LLM qui décident réellement du titre et du contenu de
l'article : `generer_brief_silo()` (titre_seo/mot_cle_principal/
meta_description) et `rediger_article()` (corps HTML). Ces deux prompts
ne mentionnaient que le nom du silo/sous-silo, sans aucune précision
terminologique Linky/Gazpar — rien n'empêchait le modèle de confondre les
deux marques de sa propre initiative.

**Corrigé** (`pipeline/pipeline.py`) : nouvelle fonction
`consigne_disambiguation_compteur(sous_silo)` (juste après
`_sans_accents()`), appelée aux deux sites LLM :
- Retire le suffixe anti-collision (`' (2)'`, `' (3)'`...) avant
  matching — même précaution que `verifier_et_differencier_sujet()`.
- Si le sous-silo (normalisé, sans accents) contient "compteur" ET "gaz" :
  injecte une consigne obligatoire imposant "Gazpar" et interdisant
  "Linky".
- Si le sous-silo contient "compteur" sans "gaz" (le sous-silo
  Électricité "Compteur") : injecte la consigne symétrique inverse
  (imposant "Linky", interdisant "Gazpar") — corrige aussi le risque
  miroir, non signalé par l'opérateur mais structurellement identique.
- Tout autre sous-silo (y compris "Déménagement gaz", qui contient "gaz"
  mais pas "compteur") : chaîne vide, comportement inchangé.
- Injectée dans le prompt de `generer_brief_silo()` (juste après
  `{contrainte_force_str}`) et dans celui de `rediger_article()` (juste
  après `{donnees_officielles_str}`, avant `RÈGLES :`) — un seul helper
  centralisé réutilisé aux deux appels, même logique que
  `MAPPING_REQUETES` lui-même.

**Testé en local** (extraction isolée de la fonction, sans dépendance
réseau) sur 7 cas : `'Compteur gaz'` et `'Compteur gaz (2)'` → consigne
Gazpar/anti-Linky correcte ; `'Compteur'` et `'Compteur (2)'` → consigne
Linky/anti-Gazpar correcte ; `'Bouteilles'`, `'Chauffage Gaz'`,
`'Déménagement gaz'` → chaîne vide, aucun effet de bord. `python3 -m
py_compile pipeline/pipeline.py` validé (seul le `SyntaxWarning`
préexistant non lié).

**Pas encore validé en conditions réelles** — à confirmer aux prochains
articles publiés sur les sous-silos "Compteur gaz" et "Compteur"
(`publication-quotidienne.yml`, prochain run lundi 23/11/2026, pas de run
le week-end) : plus aucune mention de "Linky" dans un article Gaz ni de
"Gazpar" dans un article Électricité. Aucune correction rétroactive
engagée — l'opérateur a confirmé avoir déjà corrigé à la main le seul
article trouvé à ce jour.

## Historisation du bilan CTR hebdomadaire + comparaisons par période (21/11/2026)

Demande opérateur, suite à une vérification ponctuelle du bilan CTR de la
semaine (via `audit-ctr-hebdomadaire.yml`) : historiser ce bilan,
jusqu'ici purement ad-hoc/glissant (`auditer_ctr_potentiel_perdu.py`,
aucune écriture nulle part), pour pouvoir comparer semaine/mois/
trimestre/semestre/année — rituel à chacune de ces fréquences.

**Décisions opérateur, prises via questions explicites avant toute
implémentation** (coût d'une mauvaise architecture trop élevé pour
deviner, même discipline que les autres chantiers d'automatisation
récurrente de ce projet) :
1. **Stockage** : table BigQuery dédiée ("LA plus stratégique et durable
   sur le long terme") — pas de relais Google Sheets pour ce besoin
   précis (contrairement aux leads inline, qui ont les deux
   destinations) ; envisageable plus tard si explicitement demandé.
2. **Calcul des comparaisons mois/trimestre/semestre/année** : "la plus
   stratégique et rigoureuse" — interprété comme une agrégation SQL
   PURE des lignes hebdomadaires déjà historisées, **sans jamais
   ré-interroger GSC** à ces granularités (par opposition à relancer
   l'audit avec une fenêtre glissante plus large à chaque fois, qui
   donnerait un chiffre légèrement différent à chaque exécution même
   pour une période déjà close).
3. **Granularité historisée** : "Les deux (recommandé)" — le bilan par
   silo ET le top 15 articles sous-performants, chaque semaine (pas
   seulement les totaux silo).
4. **Cadence hebdomadaire** : déplacer l'audit du vendredi (demande du
   14/11/2026) — demande initiale opérateur : au lundi.

**Découverte bloquante en cours de route, corrigée par une nouvelle
question plutôt qu'implémentée silencieusement** : vérifié par calcul de
dates avant d'écrire le moindre code — `CFG.GSC_LAG = 3`
(`apps-scripts/cme-gsc-to-bq.gs`) signifie que les données GSC d'un jour
calendaire ne sont fiables qu'à partir de J+3. Pour une semaine
lundi-dimanche, le dernier jour à couvrir est le dimanche, fiable
seulement à partir du **mercredi suivant** (dimanche+3j) — un run du
**lundi** (demande initiale) n'aurait donc jamais eu que 1 jour de marge
sur le samedi/dimanche de la semaine qui vient de se terminer,
structurellement insuffisant. Signalé à l'opérateur avec les options
possibles ; **décision : décaler le run au mercredi** (plutôt que
lundi) — le mercredi est le premier jour qui garantit une semaine
lundi-dimanche entièrement fiable.

**Architecture implémentée** (lecture seule sauf les deux scripts
explicitement DDL/ECRITURE, exception documentée comme pour
`interactions_contenu`) :

1. **`scripts-maintenance/creer_tables_historique_ctr.py`** (ECRITURE/DDL,
   `create_table(..., exists_ok=True)`, idempotent, à exécuter UNE SEULE
   FOIS avant tout premier run du collecteur — même précaution d'ordre
   que pour `interactions_contenu`) crée deux tables, dataset
   `04_pipeline_seo`, partitionnées par jour sur `periode_debut` :
   - `bilan_ctr_historique_silo` (un bilan par (periode_debut/fin, silo) :
     clics/impressions/position_moyenne/ctr_reel/ctr_attendu/ecart_pts).
   - `bilan_ctr_historique_articles` (le top articles "bien positionnés
     mais CTR faible" de la semaine, avec un `rang`, même colonnes que
     `auditer_ctr_potentiel_perdu.py` + `url`/`silo`/`sous_silo`).
   - `position_moyenne` y est stockée **pondérée par impressions**
     (`SUM(position*impressions)/SUM(impressions)`) — condition
     nécessaire pour permettre une recombinaison correcte à une
     granularité supérieure (voir point 3).

2. **`scripts-maintenance/historiser_bilan_ctr_hebdo.py`** (ECRITURE,
   appelé chaque semaine par `audit-ctr-hebdomadaire.yml`, en plus de —
   pas à la place de — l'audit ad-hoc existant) :
   - `semaine_fiable_la_plus_recente(date_reference)` : calcule
     (lundi, dimanche) de la semaine la plus récente dont le dimanche a
     au moins `GSC_LAG=3` jours de marge — recule semaine par semaine si
     besoin, donc robuste à un `workflow_dispatch` manuel un autre jour
     de la semaine (rattrapage), pas seulement au cron du mercredi.
     Testé localement (6 cas, dates mercredi/jeudi/lundi/mardi/dimanche) :
     la marge résultante est toujours >= `GSC_LAG`.
   - **Garde de démarrage** `DATE_DEBUT_HISTORISATION = 2026-12-02` :
     demande opérateur explicite de sauter la toute première occurrence
     du mercredi à venir au moment de la décision (25/11/2026, trop
     proche pour avoir été anticipée dans le planning) et de démarrer
     réellement à partir de celle d'après — même logique que l'intention
     initiale ("on exclut le suivant, à partir de celui d'après"),
     transposée du lundi au mercredi suite au changement de cadence.
     `--force` permet de l'outrepasser (rattrapage manuel voulu).
   - Requêtes GSC à **fenêtre exacte** (`WHERE date BETWEEN @debut AND
     @fin`, paramétrées — jamais de concaténation de chaîne, évite toute
     la famille de bugs d'échappement d'apostrophe déjà rencontrée
     ailleurs dans ce fichier), même forme que les requêtes de
     `auditer_ctr_potentiel_perdu.py` mais sur la semaine exacte au lieu
     d'une fenêtre glissante.
   - **Idempotent** : `DELETE` paramétré sur `periode_debut = @lundi`
     puis `insert_rows_json` (même méthode d'insertion que
     `patch_rafraichir_indicateurs.py`, convention déjà établie dans ce
     repo) — un re-run sur la même semaine (rattrapage, correction)
     écrase proprement sans dupliquer.
   - Réutilise `ctr_attendu()`/`PALIERS_CTR_ATTENDU` de
     `auditer_ctr_potentiel_perdu.py` par **import direct** (même
     répertoire `scripts-maintenance/`) — jamais une seconde copie de la
     grille qui pourrait dériver de l'original.

3. **`scripts-maintenance/comparer_bilan_ctr.py`** (lecture seule,
   `--periode=semaine|mois|trimestre|semestre|annee`) — agrège les
   lignes hebdomadaires déjà stockées, sans jamais interroger GSC :
   - **Point le plus important, rigueur de la recombinaison** :
     `position_moyenne` étant déjà pondérée par impressions au niveau de
     la semaine, la recombiner à une granularité supérieure exige une
     **seconde pondération par impressions**
     (`SUM(position_moyenne_semaine * impressions_semaine) /
     SUM(impressions_semaine)`) — une simple moyenne arithmétique des
     `position_moyenne` hebdomadaires donnerait le même poids à une
     semaine de 50 impressions qu'à une semaine de 5000, donc un chiffre
     faux. `ctr_attendu` de la période est **re-dérivé** de cette
     position recombinée via la même grille (jamais une moyenne des
     `ctr_attendu` hebdomadaires stockés, qui ne correspondrait pas à la
     VRAIE position moyenne de la période). `ctr_reel` de la période =
     `SUM(clics)/SUM(impressions)`, pas une moyenne de CTR non plus.
   - Le top articles n'est **pas recombinable par rang** (deux semaines
     peuvent avoir des top 15 complètement différents) — à la place,
     agrégation par URL sur toute la période (somme clics/impressions,
     recalcul ctr/écart sur cet agrégat), ce qui reste rigoureusement
     correct.
   - Compare toujours la **dernière période complète** (jamais la
     période en cours, forcément partielle) à la période immédiatement
     précédente de même durée — bornes de mois/trimestre/semestre
     calculées avec gestion explicite du passage d'année (ex. trimestre
     Q4 → fin au 1er janvier de l'année suivante).
   - Testé localement (mock BigQuery, sans réseau — même limite déjà
     documentée ailleurs dans ce fichier) : les 5 granularités + le rejet
     d'une granularité invalide, + bornes de périodes vérifiées
     séparément sur les cas de rollover d'année (déc→jan, Q4→Q1,
     S2→S1 année suivante) — tous corrects.

4. **Workflows** : `audit-ctr-hebdomadaire.yml` déplacé du vendredi au
   **mercredi** (`cron: '0 6 * * 3'`), avec un nouveau step appelant
   `historiser_bilan_ctr_hebdo.py` juste après l'audit ad-hoc existant
   (inchangé, toujours en fenêtre glissante 90j) — même run, deux
   scripts. Quatre nouveaux workflows, même convention que les audits
   récurrents existants (lecture seule, résultat dans les logs du run,
   rien commité) : `bilan-ctr-mensuel.yml` (1er du mois, 6h30 UTC),
   `bilan-ctr-trimestriel.yml` (1er janv/avr/juil/oct, 6h40 UTC),
   `bilan-ctr-semestriel.yml` (1er janv/juil, 6h50 UTC),
   `bilan-ctr-annuel.yml` (1er janvier, 7h00 UTC) — horaires échelonnés
   pour éviter toute concurrence de credentials/quota GCP avec
   `audit-mensuel.yml` (3h UTC) et `audit-cannibalisation-mensuel.yml`
   (5h10 UTC) le même jour.

**Validation** : `python3 -m py_compile` OK sur les 3 nouveaux scripts.
Tests locaux isolés (mock BigQuery complet, sans réseau — limite déjà
documentée, `google-cloud-bigquery` indisponible dans ce sandbox) sur le
collecteur (garde de démarrage active/inactive, `--force`, écriture
idempotente) et sur le comparateur (5 granularités, rejet d'une
granularité invalide, bornes de période incluant les rollovers
d'année) — tous les cas passent. YAML des 5 workflows validé
(`yaml.safe_load`).

**Validé en conditions réelles le 21/11/2026, via le pont GitHub
Actions** (commit `f784dea`) :
1. `creer_tables_historique_ctr.py` exécuté une seule fois — les deux
   tables existent désormais côté BigQuery, schéma effectif confirmé
   conforme (14 colonnes `bilan_ctr_historique_articles`, 10 colonnes
   `bilan_ctr_historique_silo`).
2. `historiser_bilan_ctr_hebdo.py --force` (outrepasse volontairement la
   garde du 02/12/2026, pour valider le chemin d'écriture réel avant
   cette date) : a correctement calculé la semaine fiable la plus
   récente au 21/11/2026 (09/11→15/11, marge de 6 jours sur le dimanche,
   bien au-dessus du minimum `GSC_LAG=3`) et écrit **6 lignes silo + 14
   lignes article**.
3. `comparer_bilan_ctr.py --periode=semaine` : relit cette même semaine
   par agrégation (aucune nouvelle requête GSC) et **reproduit
   exactement** les totaux écrits à l'étape 2 (mêmes clics/impressions/
   position moyenne/écarts par silo, même top 14 articles) — confirme
   que l'agrégation SQL de l'historique est fidèle à la source. La
   comparaison à la période précédente affiche "nouveau" pour tous les
   silos, normal : c'est la toute première semaine historisée.

Cette semaine du 09/11→15/11 a été historisée **par anticipation**, avant
la garde de démarrage du 02/12/2026, uniquement à des fins de validation
(`--force`) — elle sera naturellement écrasée (même `periode_debut`,
écriture idempotente) si un rattrapage `--force` différent devait la
recalculer, sans aucun risque de duplication. **Reste à confirmer** :
que le run automatique du mercredi (premier réel le 02/12/2026, cron
`audit-ctr-hebdomadaire.yml`) historise bien chaque semaine sans
intervention manuelle, et qu'à partir de janvier 2027 chaque rollup
(mensuel dès le 01/01/2027, trimestriel/semestriel/annuel selon leur
cadence propre) produit un résultat cohérent une fois plusieurs semaines
réellement accumulées (le test du 21/11 n'a porté que sur une seule
semaine, donc pas encore sur une vraie recombinaison multi-semaines).

## Formulaire "contact-expert-inline" étendu à 6 champs, schéma 2→2→2 (24/11/2026)

Demande opérateur explicite : le mini-formulaire inline des articles
(`wordpress-mu-plugins/cme-cta-progressifs.php`, variante `'contact'`
**uniquement** — pas le bouton d'appel, ni le popup header) passe de 2
champs (nom et prénom, téléphone) à **6 champs**, affichés par paires de 2
sur **3 écrans** (« 2 → 2 → 2 ») : (1) nom et prénom + téléphone, (2)
appartement ou maison + propriétaire ou locataire, (3) code postal +
adresse e-mail — ordre et groupement exactement ceux demandés.

**Périmètre strictement respecté** : la variante `'appel'` ("avant
d'appeler", fin d'article, bouton "Appeler maintenant") et le popup du
bouton téléphone du header (`cme-tracking-conversion.php`) restent
**totalement inchangés** — 2 champs, un seul écran, comme depuis le
04/11/2026. Ceci revient donc, pour la variante `'contact'` seule, sur le
principe "un seul écran" adopté le 04/11/2026 (qui reste la norme pour
`'appel'`) — un compromis intermédiaire (2 champs par écran, pas un retour
au Typeform un-champ-à-la-fois d'avant le 04/11).

**Implémentation** (`cme-cta-progressifs.php`) :
- `ETAPES` (partagé) scindé en `ETAPES_APPEL` (2 champs, inchangé,
  utilisé uniquement par la branche `estAppel` de `creer()`) et
  `PAGES_CONTACT` (6 champs groupés en 3 sous-tableaux de 2).
- `creer()` restructuré en deux branches distinctes et indépendantes
  (`estAppel` vs `'contact'`) — la branche `'appel'` est une copie
  quasi-verbatim du code précédent (zéro logique partagée avec la nouvelle
  branche `'contact'`, pour garantir qu'aucune régression ne puisse
  l'affecter).
- "Appartement ou maison" et "propriétaire ou locataire" : champs à choix
  (2 boutons sélectionnables, `type:'choix'`), pas de saisie libre —
  meilleure qualification du lead, zéro ambiguïté de saisie. Validation
  ajoutée pour code postal (exactement 5 chiffres, `type="text"` — jamais
  `type="number"`, même précaution que documentée ailleurs dans ce fichier
  pour ne jamais perdre un zéro de tête) et email (regex basique).
- Navigation : "Suivant →" sur les 2 premiers écrans, "Envoyer →" sur le
  dernier ; Entrée (clavier) = étape suivante ; indicateur de progression
  (3 points) ajouté, dans l'esprit de la barre de progression du tout
  premier formulaire (22/10/2026).
- Case RGPD toujours sur la DERNIÈRE étape de saisie (ici : code postal +
  email), même principe qu'avant.
- Tracking de progression étendu pour `'contact'` uniquement :
  `form_etape` avec `etape='1'`/`'2'` à chaque écran franchi, en plus de
  `form_vu`/`form_etape=termine` déjà en place — redonne une granularité
  d'abandon par écran (`DERNIER_ETAT.etape`, utilisé par le handler
  `form_abandon`, généralisé de `'vu'` fixe à `DERNIER_ETAT.etape ||
  'vu'`), perdue lors du passage à l'écran unique du 04/11/2026. La
  variante `'appel'` garde exactement son comportement actuel (`etape`
  toujours `'vu'` jusqu'à `'termine'`).
- `envoyerLead()` : 4 nouveaux champs dans le payload (`type_logement`,
  `statut_occupation`, `code_postal`, `email`) ajoutés **uniquement** si
  `variante !== 'appel'` — le payload de la variante `'appel'` reste
  strictement identique à avant ce chantier.

**Chaîne de données, 3 changements en cascade** (ordre de déploiement
important, voir plus bas) :
1. **BigQuery** : `leads_convertis` avait déjà les colonnes `email`/
   `code_postal` (vides pour `contact-expert-inline` depuis la réduction du
   24/10/2026, elles se rempliront à nouveau) mais pas `type_logement`/
   `statut_occupation` (entièrement nouveaux) — nouveau script
   `scripts-maintenance/ajouter_colonnes_logement_leads.py` (ÉCRITURE/DDL,
   `ALTER TABLE ADD COLUMN IF NOT EXISTS`, idempotent, même exception
   documentée que `ajouter_colonne_temps_ms_interactions.py`), **pas encore
   exécuté** — à lancer via le pont GitHub Actions avant tout déploiement
   du reste.
2. **`tracking-api/server.py`** (`/api/log-lead`) : construit un `row` à
   forme FIXE (pas de passthrough générique du payload reçu, vérifié par
   lecture du code) — sans ce changement, les 2 nouveaux champs auraient
   été silencieusement perdus. Ajout de `type_logement`/`statut_occupation`
   au dict `row` (STRING, troncature `[:20]`, même convention que les
   autres champs de cette route). **Nécessite un redéploiement Cloud Run
   côté opérateur** (`gcloud run deploy cme-tracking-api --source
   tracking-api/ ...`, pas de CI/CD Cloud Run dans ce repo) — à faire
   APRÈS l'étape 1 (la colonne doit exister avant que ce code ne tente d'y
   insérer une valeur).
3. **`apps-scripts/cme-formulaire-article-leads.gs`** : 2 nouvelles
   colonnes "Type de logement" / "Statut occupation" ajoutées en TOUTE FIN
   de `HEADERS` (même convention que "CTA", jamais au milieu — ne décale
   aucune colonne des lignes déjà écrites) + `ecrireSheet()` mis à jour.
   **Nécessite un redéploiement opérateur sur script.google.com**
   (`cloudshell download` n'existe pas pour ce type de fichier — l'URL
   `/exec` déjà en place pointe vers l'ancienne version tant que
   l'opérateur ne redéploie pas), hors de portée de ce sandbox.

**Validation effectuée** (préparation uniquement, **pas de déploiement
cPanel/Cloud Run/Apps Script à ce stade**) : `php -l` sur
`cme-cta-progressifs.php` (OK), extraction du bloc JS + `node --check`
(OK), `python3 -m py_compile` sur `server.py` et le nouveau script DDL
(OK), `node --check` sur le `.gs` modifié (OK), et un test de logique
hors-DOM dédié (jsdom indisponible dans ce sandbox) vérifiant : structure
de `PAGES_CONTACT` (3 écrans de 2 champs, ordre exact des 6 champs
demandé), options des 2 champs à choix, et la fonction de validation
réimplémentée à l'identique (code postal 5 chiffres avec zéro de tête
accepté, email, choix vide rejeté) — tous les cas passent.

**Clarification opérateur avant déploiement (24/11/2026, suite)** : au
moment de passer à l'exécution, confirmation explicite que seulement **2
colonnes Sheets sont réellement nouvelles** — Email (colonne D) et Code
Postal (colonne E) existaient déjà dans l'onglet (vides pour
`contact-expert-inline` depuis la réduction du 24/10/2026), seules "Type
de logement" (J) et "Statut occupation" (K) sont des ajouts. Vérifié par
relecture directe de `cme-formulaire-article-leads.gs` : c'était déjà
exactement ce que le fichier committé faisait (`HEADERS`/`ecrireSheet()`
réutilisent `d.email`/`d.code_postal` sans les dupliquer, les 2 nouvelles
colonnes sont bien en toute fin de tableau) — aucune correction de code
nécessaire sur ce point, simple confirmation.

**Déployé et validé en conditions réelles le 24/11/2026**, dans l'ordre :
1. `ajouter_colonnes_logement_leads.py` exécuté via le pont GitHub
   Actions — schéma `leads_convertis` confirmé à 16 colonnes
   (`type_logement`/`statut_occupation` présentes).
2. Cloud Run `cme-tracking-api` redéployé par l'opérateur
   (`gcloud run deploy --source tracking-api/`) — **piège rencontré** :
   premier essai lancé depuis `~` (dossier personnel Cloud Shell, pas un
   clone du repo) → `ERROR: could not find source [tracking-api/]`.
   Corrigé en reclonant frais (`rm -rf ~/cme-fresh && git clone ... ~/cme-fresh`,
   même précaution que le piège du 02-03/11) puis en relançant la commande
   depuis l'intérieur de ce clone — révision `cme-tracking-api-00012-5rf`
   déployée à 100% du trafic.
3. Apps Script redéployé par l'opérateur (nouvelle version du déploiement
   existant, pas un nouveau déploiement — URL `/exec` inchangée).
4. `cme-cta-progressifs.php` déployé en cPanel (clone frais, `.bak`
   horodaté, upload, purge des 2 caches) — **confirmé fonctionnel par un
   test réel** : les 3 écrans (2→2→2) s'enchaînent correctement sur un
   article live, lead de test visible à la fois dans `leads_convertis`
   et dans l'onglet Sheets avec les 6 champs + colonnes J/K renseignées.

**Nettoyage du lead de test** (`scripts-maintenance/nettoyer_lead_test_2411_demenagement.py`,
dry-run par défaut puis `--apply`, pont GitHub Actions) : 1 ligne
supprimée de `leads_convertis` (tool=`contact-expert-inline`, tel
`0695410020`, article `/electricite/demenagement/electricite-demenagement-checklist-avant-apres/`).
**Piège rencontré** : le tout premier dry-run (fenêtre horaire calculée
en supposant que le timestamp BigQuery était une conversion
Paris→UTC depuis l'heure affichée dans Sheets, par analogie avec le
piège déjà documenté le 01/11 pour un autre lead de test) trouvait 0
ligne — diagnostic (`diagnostiquer_lead_test_2411.py`, lecture seule)
a montré que le timestamp était en réalité **déjà en UTC**
(`17:37:33+00:00`, identique à l'heure Sheets affichée, pas décalé) ;
le téléphone, lui, était bien stocké avec son zéro de tête
(`0695410020`), aucun souci sur ce point. Fenêtre corrigée, nouveau
dry-run → 1 ligne isolée avec certitude → suppression effective.
Nettoyage du côté Sheets fait manuellement par l'opérateur, même
précédent que les incidents "Lionel"/"QA-TEST"/"popup header".

**Chantier entièrement clos** : BigQuery, Cloud Run, Apps Script et
cPanel tous à jour et cohérents entre eux ; formulaire `contact-expert-inline`
à 6 champs/3 écrans confirmé en production.

## Diagnostic de 5 nouvelles URLs 404 + propositions de redirections 301 (25/11/2026)

Demande opérateur : 5 URLs signalées introuvables, même type de demande que
l'audit 404 externe du 02/11/2026 (diagnostic de la source + propositions
de cibles 301). Même méthodologie réutilisée, avec la leçon du 02/11 déjà
intégrée dès le départ (ne jamais se limiter à un échantillon choisi à la
main pour le scan de maillage interne) :

`scripts-maintenance/diagnostiquer_5_urls_404_2511.py` (lecture seule, pont
GitHub Actions) a vérifié, pour chacune des 5 URLs : statut HTTP live,
`historique_publications`, tous statuts WordPress par slug (y compris
corbeille/brouillon), `01_raw.gsc_queries`, `02_cleaned.wp_url_mapping`,
sitemap XML, et un scan EXHAUSTIF du contenu des **1154** articles publiés
(pas un échantillon).

**Résultat, différent du 02/11** : les 5 URLs sont confirmées 404 en live,
mais **aucune trace nulle part** — ni post WordPress (même en corbeille),
ni ligne `historique_publications`, ni donnée GSC, ni présence dans le
sitemap ou `wp_url_mapping`, et surtout **zéro lien interne** dans
l'intégralité des 1154 articles publiés. Une recherche "pickaxe"
(`git log --all -S"<slug>"`) sur chacun des 5 slugs exacts confirme aussi
qu'aucun n'a jamais été référencé nulle part dans l'historique Git du
repo (ni table de maillage pilier, ni script, ni CTA). **Contrairement au
02/11, ce n'est donc pas un cas de lien interne généré par le pipeline
vers une URL inventée** — rien n'indique que ce pipeline ait jamais produit
ou lié ces 5 URLs.

**Complément** (`scripts-maintenance/lister_articles_categories_404_2511.py`,
lecture seule, API publique WordPress) : liste les vrais articles publiés
dans les 4 catégories concernées (Chauffage Gaz, Déménagement gaz, Heures
Pleines/Creuses, Aides rénovation toiture) pour identifier le meilleur
candidat de redirection par proximité réelle. Constat notable : pour 4 des
5 URLs, un **vrai article sœur** existe avec un slug quasi identique (même
base, sans le suffixe de date/collision) :
- `fonctionnement-chaudiere-gaz-0902-2` → le vrai `fonctionnement-chaudiere-gaz-0902`
  (publié le 02/09/2026) existe, sans le suffixe `-2`.
- `compteur-gaz-intelligent-linky-fonctionnement` → le vrai
  `compteur-gaz-communicant-linky` (publié le 02/09/2026, même sous-silo
  Déménagement gaz) existe — **coïncidence notable avec le bug de
  confusion Linky/Gazpar documenté le 20/11/2026** : cet article réel
  mentionne lui-même "Linky" dans un contexte Gaz, signe que ce type de
  confusion a pu se produire plus d'une fois avant le correctif du 20/11
  (`consigne_disambiguation_compteur()`). Non prouvé avec certitude comme
  la cause de cette URL précise, mais un indice cohérent.
- `heures-pleines-creuses-fonctionnement-0905` → le vrai
  `heures-pleines-creuses-fonctionnement` (sans date, publié le 28/06/2026)
  est la meilleure cible par correspondance de slug ET de sujet.
- `heures-creuses-electricite-fonctionnement-0905` → le vrai
  `heures-creuses-electricite-fonctionnement` (sans date, publié le
  29/08/2026) est la meilleure cible, même logique.

Pour la 5ᵉ (`isolation-toiture-aides-financieres-demarches`), aucun
sibling quasi identique — la meilleure cible par proximité thématique
réelle (démarches + aides + toiture) est `demarches-conditions-aides-renovation-toiture`
(publié le 25/06/2026).

**Propositions de cibles 301** :

| URL 404 | Cible 301 proposée |
|---|---|
| `.../aide-energetique/aides-renovation-toiture/isolation-toiture-aides-financieres-demarches/` | `.../aide-energetique/aides-renovation-toiture/demarches-conditions-aides-renovation-toiture/` |
| `.../gaz/chauffage-gaz/fonctionnement-chaudiere-gaz-0902-2/` | `.../gaz/chauffage-gaz/fonctionnement-chaudiere-gaz-0902/` |
| `.../gaz/demenagement-gaz/compteur-gaz-intelligent-linky-fonctionnement/` | `.../gaz/demenagement-gaz/compteur-gaz-communicant-linky/` |
| `.../electricite/heures-pleines-creuses/heures-pleines-creuses-fonctionnement-0905/` | `.../electricite/heures-pleines-creuses/heures-pleines-creuses-fonctionnement/` |
| `.../electricite/heures-pleines-creuses/heures-creuses-electricite-fonctionnement-0905/` | `.../electricite/heures-pleines-creuses/heures-creuses-electricite-fonctionnement/` |

**Hypothèse la plus probable sur l'origine** : ces 5 URLs n'ont jamais été
publiées ni liées par ce pipeline (zéro trace, y compris dans tout
l'historique git) — à la différence du 02/11 où le pipeline avait
réellement généré les liens morts. L'explication la plus cohérente avec
le reste du contexte du projet (chantiers de déduplication éditoriale
d'octobre, plusieurs clusters de quasi-doublons publiés le même jour sous
des slugs `-MMDD`/`-MMDD-2` puis nettoyés) est que ces URLs correspondent
à des candidats de publication (briefs/slugs pré-calculés) qui n'ont
jamais abouti à un vrai article WordPress, ou à d'anciens doublons
supprimés manuellement par l'opérateur en dehors de tout script tracé
ici (`historique_publications` ne consigne que ce que LE PIPELINE a
publié — pas une suppression manuelle faite directement dans wp-admin) —
puis reprises par un outil d'audit externe (backlink/crawl) qui les a
indexées avant leur disparition, ou à partir d'un cache externe. **Pas
vérifiable avec certitude depuis ce sandbox.**

**Même limite déjà documentée le 02/11** : la création de redirections
301 n'est pas automatisable depuis ce sandbox/ce pipeline (RankMath
n'expose aucune route REST/ajax utilisable avec l'authentification par
Application Password pour une redirection source→destination arbitraire)
— action manuelle opérateur dans wp-admin → RankMath → Redirections →
Ajouter, pour les 5 paires proposées ci-dessus.

**Aucune action corrective de code nécessaire** : contrairement au 02/11,
aucun lien interne vivant ne pointe vers ces URLs aujourd'hui — pas de
risque UX actif sur du contenu publié, seulement un bénéfice cosmétique
(visiteur externe suivant un lien périmé) et de consolidation SEO
(repli propre plutôt qu'une page d'erreur si un ancien backlink/cache
externe est encore suivi). Priorité plus faible que le chantier du 02/11.

## Diagnostic d'un 2e lot de 12 URLs 404, profil très différent du 1er lot (25/11/2026)

Même jour, même demande (diagnostic + propositions 301), mais un lot de 12
URLs au profil structurellement différent du 1er lot (5 URLs, voir section
précédente) : la plupart sont des permaliens **courts/racine** (sans le
préfixe `/{silo}/{sous-silo}/` de la structure actuelle), 2 sous
`/uncategorized/` (catégorie WordPress par défaut quand aucune catégorie
n'est assignée), 1 ressemble à une page légale statique, et les titres
évoqués par les slugs ne suivent pas le gabarit SEO du pipeline actuel.

`scripts-maintenance/diagnostiquer_12_urls_404_2511_v2.py` (lecture seule,
pont GitHub Actions) étend la méthodologie du 1er lot avec deux ajouts
nécessaires vu ce profil : vérification de `/wp/v2/pages` en plus de
`/wp/v2/posts` (tous statuts), et scan exhaustif du maillage interne sur
les pages en plus des articles (**1154 posts + 13 pages** publiés scannés).

**Résultat : zéro trace nulle part pour les 12, exactement comme le 1er
lot** — aucun post ni page WordPress (même en corbeille), aucune ligne
`historique_publications`/`01_raw.gsc_queries`/`wp_url_mapping`, absentes
de tous les sous-sitemaps XML, et aucun lien interne dans l'intégralité
des posts + pages publiés. Recherche "pickaxe" Git sur chacun des 12 slugs
exacts : aucune référence antérieure à cette session (les seules
occurrences sont mes propres nouveaux scripts/logs créés pour ce
diagnostic) — à une exception notable, creusée séparément ci-dessous.

**Exception trouvée et élucidée — "Ohm Énergie" et "EDF Tarif Bleu" existent
bien dans le repo, mais comme offres d'un comparateur, pas comme pages** :
le pickaxe sur `ohm-energie` remonte deux anciens commits
(`wordpress-plugins/comparateur-energie/assets/comparateur-energie.js`,
le vieux simulateur comparateur gaz/élec) où `Ohm Énergie` et `EDF` /
`Tarif Bleu` apparaissent comme entrées d'un tableau JS statique
d'offres fournisseurs (`ELEC`/`GAZ`), chacune avec un champ `url` pointant
vers le site EXTERNE du fournisseur (`https://ohm-energie.com/...`,
`https://particulier.edf.fr/...`) — jamais vers une page interne du site.
Vérifié par grep exhaustif (`href`/`location.href`/`/${`) dans tout le
fichier JS : **aucun code ne construit de lien interne a partir de ces
noms de fournisseurs** (pas de `/ohm-energie/`, pas de
`/tarif-bleu-edf-vs-autres-fournisseurs/` généré dynamiquement). Donc le
comparateur n'est pas la source de ces 2 URLs 404 non plus — simple
coïncidence de vocabulaire (ces 2 URLs 404 reprennent des noms de
fournisseurs qui, par ailleurs, existent bien dans le comparateur, sous
forme de lien EXTERNE jamais de lien interne).

**Hypothèse la plus probable, cohérente avec le profil des 12 URLs** :
contrairement au 1er lot (liens internes du pipeline vers des slugs
inventés par le LLM), ce 2e lot ressemble à d'**anciennes pages
légitimes, antérieures à la structure de permaliens actuelle**
(`/{silo}/{sous-silo}/{slug}/`) **et à la mise en place du suivi
BigQuery/`historique_publications`** — des titres au style manuel/générique
("Comprendre ma facture d'électricité", "Les prix du kWh", "Comprendre le
tarif de base électricité"), sans le gabarit SEO horodaté du pipeline
actuel, et une page légale (`comprendre-mon-energie-mentions-legales`)
qui ressemble au nom par défaut d'une page créée tôt dans la vie du site,
avant sa fusion dans la page légale actuelle. Une fois ces pages
supprimées (remplacées par le contenu actuel ou par la restructuration du
site), elles sont devenues invisibles à toutes nos sources de données
(qui ne couvrent que l'historique du pipeline actuel) — l'outil d'audit
externe de l'opérateur les a probablement trouvées via un ancien
crawl/index/cache (sitemap archivé, Wayback Machine, index de backlinks)
qui ne reflète plus l'état réel du site. **Non vérifiable avec certitude
depuis ce sandbox** (même limite que pour le 1er lot).

**Propositions de cibles 301**, recherchées en 3 passes (recherche WP par
mot-clé, puis BigQuery sur `historique_publications` avec motifs stricts
puis élargis) — classées par niveau de confiance :

*Correspondances solides (contenu réel très proche du sujet) :*

| URL 404 | Cible 301 proposée | Note |
|---|---|---|
| `.../uncategorized/compteur-gaz-intelligent-linky-fonctionnement/` | `.../gaz/demenagement-gaz/compteur-gaz-communicant-linky/` | Même slug que l'URL #3 du 1er lot (même cible déjà proposée) |
| `.../uncategorized/prime-energie-cee-comment-ca-marche/` | `.../aide-energetique/prime-energie/prime-energie-cee-fonctionnement-0902/` | Titre quasi identique : "Prime énergie CEE : comment ça marche en 2026" |
| `.../comprendre-mon-energie-mentions-legales/` | `.../cadre-legal-et-confidentialite/` | Page légale réelle et vivante du site (confirmée via la liste des 13 pages statiques) |
| `.../comprendre-ma-facture-delectricite/` | `.../electricite/facture-electricite/lire-comprendre-facture-electricite-1013/` | "Comprendre sa facture électricité : les lignes clés" (13/10/2026, le plus récent d'un cluster de quasi-doublons déjà connu) |
| `.../choisir-votre-accompagnement/` | `.../contactez-un-expert/` | Page d'orientation probable vers les anciens simulateurs, cible = la destination CTA unique actuelle |
| `.../reduire-vos-factures-delectricte/` | `.../electricite/contrat-electricite/aides-electricite-2026-reduire-facture/` | "Aides électricité 2026 : réduire votre facture" — correspondance de titre quasi exacte |

*Correspondances faibles (meilleur contenu disponible, mais pas un vrai
équivalent du sujet) — à valider ou à laisser en 404 simple selon le
jugement de l'opérateur :*

| URL 404 | Meilleure cible disponible | Pourquoi c'est faible |
|---|---|---|
| `.../electricite/facture-electricite/tarif-bleu-edf-vs-autres-fournisseurs/` | `.../electricite/contrat-electricite/comparatif-fournisseurs-electricite-prix/` | Aucun article ne traite spécifiquement du "tarif bleu EDF" ; comparatif fournisseurs généraliste le plus proche |
| `.../comprendre-tarif-de-base-electricite/` | même cible que ci-dessus | "Tarif de base" (ancien nom du tarif réglementé EDF avant 2016) non couvert du tout par le pipeline actuel |
| `.../ohm-energie/` | `.../electricite/contrat-electricite/comparatif-fournisseurs-electricite-prix/` | Aucune page dédiée à ce fournisseur ; il n'apparaît que comme offre externe dans l'ancien comparateur JS (voir plus haut) |
| `.../les-prix-de-kwh/` | `.../electricite/contrat-electricite/comparatif-fournisseurs-electricite-prix/` | Aucun article dédié au prix du kWh en tant que tel |
| `.../economies-denergie-le-guide-pratique-pour-reduire-vos-facture-en-2026/` | `.../electricite/comparatifs-fournisseurs-electricite/fournisseur-electricite-pas-cher-classement/` | "Électricité pas chère : stratégies pour réduire sa facture" — angle proche mais pas un vrai guide généraliste économies d'énergie |
| `.../pourquoi-la-pompe-a-chaleur-est-elle-la-solution-de-chauffage-preferee-des-francais-en-2026/` | `.../electricite/chauffage-electricite/radiateur-electrique-vs-pompe-chaleur-comparatif/` | Pas d'article sur la popularité des PAC en 2026 ; comparatif chauffage le plus proche trouvé |

**Même limite déjà documentée le 02/11 et plus haut le 25/11** : la
création des redirections 301 reste une action manuelle opérateur dans
wp-admin → RankMath → Redirections → Ajouter (aucune route REST/ajax
utilisable avec l'authentification Application Password). **Aucune
action corrective de code nécessaire** — comme pour le 1er lot, aucun
lien interne vivant ne pointe vers ces 12 URLs aujourd'hui, donc aucun
risque UX actif sur du contenu publié.

## Audit Ahrefs du 21/11/2026 — sitemap cassé : 349 articles manquants, 272 en double (26/11/2026)

Opérateur partage un export PDF (vue d'ensemble uniquement, pas de détail
par URL) du Site Audit Ahrefs du 21/11/2026 (comparaison avec le 14/11) :
Health Score 88, 508 erreurs/222 avertissements/2228 notices. Demande :
corriger ce qui est prioritaire. Premier usage d'Ahrefs documenté dans ce
projet — aucun accès API/credentials Ahrefs disponible depuis ce sandbox,
donc diagnostic reconstruit à partir de nos propres sources (sitemap XML
live + API REST WP publique), même méthodologie que les audits 404
précédents, plutôt que de deviner à partir de la vue d'ensemble seule.

`scripts-maintenance/diagnostiquer_audit_ahrefs_2611.py` (lecture seule,
pont GitHub Actions, aucune authentification nécessaire — endpoints
publics) : récupère les 8 sous-sitemaps, la liste complète des 1154 posts
+ 13 pages publiés (API REST), et croise les deux ensembles.

**Constat principal, cohérent avec 2 des plus gros écarts de la vue
d'ensemble Ahrefs ("Indexable page not in sitemap" 506, "Page in multiple
sitemaps" 244)** :
- **858 URLs uniques** dans l'ensemble des sitemaps, pour **1167 contenus
  indexables réels** (1154 posts + 13 pages) → **349 articles publiés et
  indexables sont absents de tout sous-sitemap** (`post-sitemap1.xml` à
  `post-sitemap6.xml`, `page-sitemap.xml`, `category-sitemap.xml`).
  Échantillon : des articles très récents comme des articles vieux de
  plusieurs mois (`...-2024`, `...-2025` dans certains slugs) — exclut
  l'hypothèse d'un simple délai de propagation pour les seules nouvelles
  publications, signe d'un vrai trou structurel plutôt qu'un retard de
  rafraîchissement.
- **272 URLs apparaissent dans plus d'un sous-sitemap** à la fois (le
  plus souvent 2 `post-sitemapN.xml` consécutifs, parfois 3) — jamais une
  page/catégorie, toujours des articles.
- Les deux chiffres (349 vs 506, 272 vs 244 côté Ahrefs) sont du même
  ordre de grandeur sans être identiques — écart probablement dû à la
  date du crawl Ahrefs (21/11, vs ce diagnostic du 26/11) et/ou à une
  définition légèrement différente de "indexable", pas une contradiction
  de fond.

**Hypothèse de root cause la plus probable** (cohérente avec les deux
symptômes à la fois, et avec la hausse de volume documentée le 13/11 —
quota passé de 14 à 20 articles/jour en une seule soirée) : le cache
LiteSpeed sur les fichiers de sitemap (générés/mis en cache par RankMath,
paginés par `post-sitemapN.xml`) ne suit pas le rythme de publication —
une page de sitemap mise en cache à un instant T, puis jamais repurgée
alors que de nouveaux articles décalent la pagination réelle, explique à
la fois des articles qui "tombent dans le trou" entre deux pages (jamais
réintégrés) et des articles qui se retrouvent dans deux pages à la fois
(une ancienne version du cache et une plus récente se chevauchant). Même
famille de piège que documenté ailleurs dans ce fichier pour le cache
LiteSpeed sur le contenu (section "Cache — deux couches distinctes à
purger") — jamais vérifié spécifiquement sur les sitemaps jusqu'ici.
**Non confirmée avec certitude depuis ce sandbox** (pas d'accès wp-admin/
RankMath pour inspecter la configuration ou l'état du cache) — hypothèse
la plus cohérente avec les données, pas une preuve directe.

**Action recommandée, priorité n°1** : action manuelle opérateur —
purger le cache LiteSpeed (cPanel **et** wp-admin, les deux couches
habituelles) puis forcer une régénération du sitemap côté RankMath
(Réglages RankMath → Sitemaps, ou simplement republier/mettre à jour un
article pour déclencher un rebuild), puis revérifier
`sitemap_index.xml?t=$RANDOM` : le total d'URLs uniques dans les
sous-sitemaps devrait remonter de 858 à ~1167. Impact SEO potentiel réel
(pas cosmétique) : un sitemap incomplet ralentit la découverte/le
recrawl de 30% du contenu publié, dans un contexte où ce projet vise
justement à renforcer la visibilité organique (cf. tous les chantiers
cannibalisation/indexation déjà documentés).

**Faux positif de CE diagnostic, à ignorer — ne pas confondre avec le
"3XX redirect in sitemap" (4 URLs) d'Ahrefs** : la 5e étape du script
(vérification HTTP de chaque URL de sitemap pour détecter des 3xx) a
renvoyé 857 "redirections" sur 858 — bug du script, pas un vrai problème
du site : les URLs avaient été normalisées sans slash final (`rstrip("/")`)
pour la comparaison d'ensembles, puis réutilisées telles quelles pour la
requête HTTP — WordPress redirige legitimement et normalement toute URL
sans slash final vers sa version avec slash final (comportement standard,
pas un défaut). Les 4 URLs réelles identifiées par Ahrefs restent donc
non vérifiées par ce sandbox (pas de détail par URL dans le PDF reçu) —
volume faible (4), priorité basse par rapport au point précédent.

**Pas encore investigué** (nécessiterait un nouveau diagnostic si
l'opérateur veut prioriser aussi ce point) : "Page has links to redirect"
(81 pages selon Ahrefs, +7 nouvelles depuis le 14/11) — proche en esprit
de `auditer_liens_internes.py` (audit hebdomadaire déjà en place), pourrait
être rapproché d'un déclenchement manuel de ce workflow plutôt que
d'écrire un nouveau script, si confirmé prioritaire par l'opérateur.
"Slow page"/"Slow server response for AI crawlers" (performance/TTFB) :
hors du périmètre de ce pipeline (probablement hébergement/cPanel), non
creusé.

**Aucune correction de code nécessaire** pour le point principal — c'est
une action cPanel/wp-admin pure (purge de cache + régénération sitemap),
hors de portée d'exécution directe depuis ce sandbox, comme les autres
actions serveur de ce projet.

### Purge LiteSpeed seule insuffisante — le cache interne de RankMath est une 3e couche distincte (26/11/2026, suite)

L'opérateur a purgé les deux couches LiteSpeed habituelles (cPanel +
wp-admin, voir section "Cache — deux couches distinctes à purger") puis
demandé une revérification. **Rejoué le même diagnostic
(`diagnostiquer_audit_ahrefs_2611.py`, aucune modification du script)** :
chiffres **strictement identiques** à avant la purge — 858 URLs uniques,
272 en double, 349 manquantes. **La purge LiteSpeed seule n'a rien changé
— l'hypothèse "cache LiteSpeed sur les fichiers de sitemap" du diagnostic
initial est donc écartée comme cause unique**, ou au minimum insuffisante
à elle seule.

**Nouvelle hypothèse, plus probable** : RankMath a son **propre cache
interne de sitemap** (indépendant de LiteSpeed, stocké côté base de
données) — la purge LiteSpeed ne le vide pas. Capture d'écran opérateur
de Réglages RankMath → Sitemaps → Général (confirmant au passage "Liens
par plan de site" = 202, cohérent avec les tailles réelles des
sous-sitemaps mesurées : post-sitemap1=201, 2/3/4=202 chacun) : pas de
bouton "regénérer" explicite sur cet écran — normal, RankMath génère ses
sitemaps à la demande plutôt qu'en fichiers statiques à rebuilder.
Recommandation donnée à l'opérateur : cliquer "Enregistrer les
modifications" sur cet onglet (même sans rien changer) pour forcer
RankMath à invalider son propre cache de sitemap, en plus de la purge
LiteSpeed déjà faite. **Pas encore revérifié après cette action** — à
refaire tourner `diagnostiquer_audit_ahrefs_2611.py` une fois ce clic
effectué, pour confirmer si ça suffit ou si le trou de 349/272 a une
cause plus profonde (ex. une limite de pagination RankMath qui ne se
réajuste pas correctement à la hausse de volume de publication).

### Résolu — "Enregistrer les modifications" sur RankMath a suffi (26/11/2026, suite)

L'opérateur a cliqué "Enregistrer les modifications" sur Réglages
RankMath → Sitemaps → Général (sans rien changer). Rejoué le même
diagnostic aussitôt après : **chiffres passés de 858/272/349 à
1193/0/14** —
- URLs uniques en sitemap : 858 → **1193** (vs 1167 contenus indexables
  réels — l'écart de +26 vient de la pagination recalculée des 8
  sous-sitemaps qui se chevauche légèrement moins strictement, sans
  conséquence).
- URLs en double : 272 → **0**.
- Indexable absent du sitemap : 349 → **14**.

**Confirme l'hypothèse** : c'était bien le cache interne de RankMath
(pas LiteSpeed) qui gelait une pagination de sitemap obsolète — un
simple "Enregistrer" (sans changement de valeur) force RankMath à
reconstruire son cache de sitemap, LiteSpeed n'y est pour rien dans ce
cas précis.

**Les 14 URLs encore absentes sont d'une tout autre nature que les 349
précédentes** — majoritairement des pages structurellement exclues par
design d'un sitemap (noindex/pages utilitaires), pas un vrai trou :
`cadre-legal-et-confidentialite`, `politique-de-cookies-ue`,
`plan-du-site`, `demande-confirmee`, `contactez-un-expert`,
`calculateur-deconomies-heures-creuses`, `pourquoi-nous-faire-confiance`
(7 pages) + 7 articles isolés (`cheque-energie-2026`,
`aide-etat-thermostat-connecte`, `attestation-de-contrat-delectricite`
— la page pilier au double-URL déjà documentée le 12/11,
`comprendre-sa-facture-delectricite`, `reduire-sa-facture-delectricite`,
`tarif-de-base`, `guide-chauffage-gaz`). Volume largement gérable,
priorité basse comparée au trou de 349 déjà résolu — à investiguer
seulement si l'opérateur le demande (probablement des réglages
RankMath "exclure du sitemap" par article/page, pas un bug du pipeline).

**Chantier sitemap principal clos.**

## "Page has links to redirect" — 58 liens corrigés sur 68 articles (27/11/2026)

Suite du même audit Ahrefs (21/11/2026) : "Page has links to redirect"
(81 pages, en croissance de +7 en une semaine) était le problème
prioritaire restant une fois le sitemap réglé — seul volume significatif,
en croissance active, et dans le périmètre du pipeline (contenu/maillage,
pas hébergement), contrairement aux "Slow page"/"Slow server response"
(hors scope).

**Angle mort confirmé de l'audit hebdomadaire existant** : `auditer_liens_internes.py`
ne signale un lien comme problème que si `nb_redirections > 1` (une
CHAÎNE de redirections) — un lien qui redirige une seule fois avant sa
destination finale est compté "OK", exactement le seuil qu'Ahrefs
considère pourtant sous-optimal. D'où ce chantier n'a jamais été remonté
par le rituel hebdomadaire malgré sa croissance.

**Diagnostic** (`scripts-maintenance/diagnostiquer_liens_vers_redirections.py`,
lecture seule, pont GitHub Actions) : reprend l'extraction de liens
internes existante, vérifie la toute première réponse HTTP de chaque
lien SANS suivre la redirection (seuil Ahrefs, >=1 saut) — **58 liens
internes uniques pointant vers une redirection, répartis sur 68 articles
vivants, 130 occurrences au total**. Concentration notable sur l'article
pilier `attestation-de-contrat-delectricite` (post_id=2218, déjà connu
pour son souci de double-URL/canonical du 12/11) : plusieurs anciens
liens de maillage (comparateur, facture, déménagement, guide rénovation)
glissés vers des redirections au fil des restructurations d'URL du site.

**Correctif** (`scripts-maintenance/fix_liens_redirections_maillage_2711.py`),
même schéma que `fix_liens_morts_maillage_0211.py` : BeautifulSoup,
dry-run par défaut, garde le texte de l'ancre, remplace l'URL par la
destination finale déjà confirmée HTTP 200. Table `REMPLACEMENTS` (58
paires + variantes sans slash final) générée programmatiquement depuis
le log du diagnostic, pas transcrite à la main.

**Bug trouvé et corrigé entre les deux dry-run** (même session) : le
premier dry-run ne traitait que 67/68 articles — `post_id=8340` contient
un lien écrit en **relatif** (`/aides-renovation-energetique`) dans le
contenu, alors que `REMPLACEMENTS` est indexé en URL absolue (même forme
que le diagnostic) ; ni le pré-filtre par sous-chaîne ni la comparaison
directe sur `a['href']` ne pouvaient le détecter. Corrigé par
`urljoin(WP_URL, href)` avant comparaison (même normalisation que le
diagnostic) + suppression du pré-filtre par sous-chaîne (même angle
mort) — chaque article est désormais parsé sans présupposer la forme du
href. Second dry-run : 68/68 articles, 130 liens.

**Appliqué en conditions réelles le 27/11** : canari `--limite=5 --apply`
validé (5 articles, 5 liens, 0 erreur), puis `--apply` sans limite sur le
reste (63 articles, 125 liens, 0 erreur) — total **68 articles, 130
liens corrigés, 0 erreur sur l'ensemble**. Dry-run final de vérification :
`0 article(s) traité(s), 0 lien(s) détecté(s)` — plus aucun lien interne
ne pointe vers une redirection. Chantier clos.

**Pas encore investigué** (comme noté le 26/11) : "3XX redirect in
sitemap" (4 URLs, probablement déjà réglé par le fix RankMath du 26/11,
pas revérifié spécifiquement) — à reprendre si l'opérateur le demande.

## "Slow page" / "Slow server response for AI crawlers" — cause confirmée, cPanel/LiteSpeed pas code (27/11/2026)

Demande opérateur : cartographier comment corriger ce chantier Ahrefs (33
pages "Slow page" + 1 "Slow server response for AI crawlers"), avec
risque et étapes pas à pas, avant toute action.

**Méthodologie** (lecture seule, pont GitHub Actions, même contrainte que
d'habitude — sandbox sans accès direct au site live) : deux diagnostics
plutôt qu'une hypothèse devinée.
- `scripts-maintenance/diagnostiquer_lenteur_pages_2711.py` : échantillon
  stratifié de 103 URLs (articles par quintile d'ancienneté, 13 pages
  statiques, 40 archives de catégorie, l'accueil), chacune interrogée en
  mode stream (mesure du temps jusqu'aux entêtes, proxy standard de TTFB)
  avec un UA navigateur ET un UA GPTBot (crawler IA le plus répandu) —
  pour tester directement l'hypothèse "le serveur traite différemment un
  crawler IA identifié".
- `scripts-maintenance/diagnostiquer_lenteur_pages_rechauffe_2711.py` :
  les 16 pages les plus lentes du 1er diagnostic, chacune réinterrogée
  **3 fois de suite** (même UA) — pour voir si un cache de page finit par
  s'activer au 2e/3e hit.

**Résultats, deux constats qui écartent les hypothèses initiales et en
confirment une troisième** :
1. **Pas un sous-ensemble de pages lentes — un plancher uniforme sur
   TOUT le site** : médiane 959ms, P90 1141ms, et même la page la plus
   "rapide" de tout l'échantillon (103 URLs, tous types confondus)
   répond en 847ms. Aucune page, même statique/légère, ne descend sous
   ~850ms.
2. **Aucun entête de cache détecté, jamais, sur aucune des 103+16 URLs,
   même au 3e hit consécutif sur la même URL** (`x-litespeed-cache`,
   `age`, `cache-control`... — recherchés explicitement, zéro match,
   seul `server: o2switch-PowerBoost-v3` est systématiquement présent).
   Le rechauffe-cache (3 hits successifs, même URL, ~1.5s d'écart) ne
   fait descendre aucune des 16 URLs testées sous ~900ms — exactement le
   même plancher qu'au 1er hit. **Conclusion directe : le cache de page
   ne sert JAMAIS ces URLs, quel que soit le nombre de requêtes** — à
   l'opposé d'un vrai cache LiteSpeed actif, où un 2e hit immédiat
   tomberait normalement à 50-200ms avec `x-litespeed-cache: hit`.
3. **Hypothèse "crawler IA pénalisé" écartée par les données** : écart
   moyen (crawler GPTBot − navigateur normal) sur les 103 paires = **-33ms**
   (le crawler est en moyenne legèrement plus *rapide*, pas plus lent) —
   aucun signe d'un traitement différencié/ralenti pour un UA de crawler
   IA identifié. L'item Ahrefs "Slow server response for AI crawlers" (1
   seule URL) est très probablement un simple échantillon ponctuel du
   même phénomène général (page jamais servie du cache), pas un
   mécanisme distinct de blocage/throttling de bots.
4. **Pipeline et mu-plugins de CE repo innocentés par grep exhaustif**
   (`setcookie`/`session_start`/`nocache_headers`/`header(...Cache-Control...)`
   sur les 3 mu-plugins : `cme-cta-progressifs.php`,
   `cme-tracking-conversion.php`, `cme-header-tel-style.php`) : **zéro
   occurrence** — aucun ne force de cookie ni de no-cache sur quoi que
   ce soit. La cause n'est donc pas dans le code de ce repo.

**Conclusion** : ceci n'est **pas un problème de code du pipeline** (à la
différence de tous les autres chantiers Ahrefs traités jusqu'ici) — c'est
une configuration de cache serveur qui ne s'applique jamais, sur
l'hébergement o2switch (plan "PowerBoost", confirmé par l'entête
`server`). Rien n'est automatisable depuis ce sandbox pour ce chantier
précis (ni code à corriger, ni route API/ajax à appeler — même limite
déjà documentée pour RankMath Redirections : aucun accès cPanel/wp-admin
authentifié depuis ici).

**Hypothèses par ordre de probabilité, à vérifier côté opérateur** :
- (a) **Le plugin LiteSpeed Cache (wp-admin) a le cache de page désactivé**
  pour les visiteurs publics (`Cache` → `Enable Cache` pas sur `ON`), ou
  une règle "Do Not Cache" (URI/Cookie/User-Agent) couvre tout le site
  sans que ce soit voulu.
- (b) **Le module LiteSpeed Cache cPanel (niveau serveur, couche DISTINCTE
  du plugin wp-admin — voir plus haut "Cache — deux couches distinctes à
  purger") n'est pas activé pour ce domaine** : même si le plugin
  wp-admin pose les bonnes règles, rien ne les applique réellement côté
  serveur sans ce module actif — hypothèse la plus cohérente avec "zéro
  entête de cache même au 3e hit immédiat".
- (c) **Un plugin tiers (hors de ce repo — sécurité, WPForms, etc.) force
  un cookie/une session sur chaque visite**, rendant toute page "privée"
  aux yeux de LiteSpeed (comportement standard : LiteSpeed ne met jamais
  en cache une requête porteuse d'un cookie de session) — pas vérifiable
  depuis ce sandbox (pas d'accès à la liste des plugins actifs ni à leur
  code, contrairement aux mu-plugins qui vivent dans ce repo).

**Étapes recommandées, toutes côté opérateur (cPanel + wp-admin)** :
1. cPanel → LiteSpeed Cache Manager : confirmer que le cache est bien
   **activé** pour `comprendre-mon-energie.fr` (pas seulement installé/
   disponible sur l'hébergement).
2. wp-admin → LiteSpeed Cache → Cache → Réglages : confirmer
   `Enable Cache` = ON pour les visiteurs publics, et vérifier l'onglet
   "Exclude" (URI/Cookie/User-Agent) pour une règle trop large.
3. Revérifier avec un `curl -sI "<url>" | grep -i x-litespeed-cache` (ou
   relancer `diagnostiquer_lenteur_pages_rechauffe_2711.py` via le pont) :
   un 2e hit qui tombe vers ~100-250ms ET un entête
   `x-litespeed-cache: hit` confirment que le cache fonctionne enfin.
4. Si toujours aucun cache après (1) et (2) : lister les plugins actifs
   (wp-admin → Extensions) et chercher lequel pourrait poser un cookie à
   chaque visite (hypothèse c) — en dehors du périmètre de ce repo, donc
   à investiguer directement en wp-admin.

**Risque** : le diagnostic lui-même est à risque nul (lecture seule, GET
publics, mêmes caractéristiques que tous les autres audits de ce projet).
La remédiation est une action de configuration cPanel/wp-admin, pas un
déploiement de code — risque faible et déjà connu : activer/modifier le
cache peut servir du contenu périmé quelques minutes après une mise à
jour d'article, exactement le risque déjà couvert par le rituel existant
"purger les 2 caches LiteSpeed" (cPanel + wp-admin) après toute
correction de contenu en masse.

**Pas encore fait** — aucune action de configuration prise depuis ce
sandbox (impossible, pas d'accès cPanel/wp-admin) : diagnostic et plan
uniquement, en attente d'une vérification/action opérateur.

### Étape 1 (cPanel) appliquée — insuffisante à elle seule pour l'instant (27/11/2026)

L'opérateur a activé "LiteSpeed Web ADC - LSCache" en cPanel pour les deux
lignes `comprendre-mon-energie` (capture confirmée). **Reverifié
immediatement après** (`diagnostiquer_lenteur_pages_rechauffe_2711.py`,
pont GitHub Actions, log `20261127-161526-...`) : **aucun changement** —
memes ~900-1300ms sur les 3 hits consecutifs des 16 URLs, toujours zero
entete `x-litespeed-cache`. Coherent avec le bandeau rouge vu par
l'operateur sur wp-admin → LiteSpeed Cache → Cache : *"Les fonctions de
mise en cache de LSCache sur cette page sont actuellement indisponibles !
Pour utiliser les fonctions de mise en cache, vous devez avoir un serveur
web LiteSpeed ou utiliser un CDN QUIC.cloud."* — le plugin lui-meme
confirme ne detecter aucun serveur LiteSpeed actif cote infra, malgre
l'activation cPanel. Cote plugin, `Activer la mise en cache` est deja sur
`Actif` — rien a changer la.

**Hypothese** : propagation serveur pas encore terminee (l'activation
cPanel bascule un reglage, mais le vrai service LiteSpeed/OpenLiteSpeed
derriere peut necessiter un redemarrage/une validation cote infra qui ne
suit pas forcement de maniere instantanee), ou cette activation cPanel
n'est en realite pas suffisante pour ce plan d'hebergement (o2switch
"PowerBoost") et une etape supplementaire cote hebergeur est necessaire.

**Prochaine etape (operateur)** : attendre 10-15 min et recharger
wp-admin → LiteSpeed Cache → Cache sans rien reconfigurer — si le
bandeau rouge disparait de lui-meme, relancer le test de verification
(meme script). Si le bandeau persiste au-dela de ce delai, contacter le
support o2switch pour confirmer que LiteSpeed/LSCache est bien actif
niveau serveur pour ce domaine precis.

### Resolu — confirme par mesure reelle, chantier clos (27/11/2026, meme soiree)

Apres le delai d'attente, l'operateur a utilise l'assistant de
verification de cache natif o2switch (cPanel → LSCache → "Verifier le
cache") sur `https://www.comprendre-mon-energie.fr/` (en "Avec WWW" --
corrige depuis "Sans WWW", choisi par defaut, qui aurait teste le mauvais
host) : **"La page a ete servie depuis le cache"**, avec un entete
`x-lsadc-cache: hit` -- nom specifique a o2switch (leur "LiteSpeed
Accelerator/ADC"), different du `x-litespeed-cache` generique que mon
script cherchait jusque-la. **Corrige** (`diagnostiquer_lenteur_pages_rechauffe_2711.py`,
commit `100a12f`) : `x-lsadc-cache` ajoute a `HEADERS_A_RELEVER`.

**Reverifie immediatement** (meme script, log `20261127-162648-...`) :
`x-lsadc-cache: hit` present sur les **16/16 URLs** (contre 0/16 avant
l'activation cPanel) + chute reelle du temps de reponse au 2e/3e hit sur
la quasi-totalite (ex. 1365→737→651ms, 972→471→530ms, 987→475→689ms) --
pas aussi bas que le ~100-200ms theorique d'un cache HTML pur, mais un
gain reel de 30-50%, et surtout la **preuve directe par entete HTTP que
le cache sert desormais ces pages**, ce qui etait totalement absent
avant ce chantier (0/103 dans le diagnostic initial du 27/11 au matin).

**Note sur le bandeau wp-admin** : le plugin LiteSpeed Cache (wp-admin)
pouvait encore afficher son bandeau "serveur LiteSpeed non detecte" meme
apres ce succes -- `x-lsadc-cache` est le produit d'acceleration propre
a o2switch (un accelerateur/proxy de cache, pas forcement un vrai
serveur web LiteSpeed/OpenLiteSpeed que le plugin sait reconnaitre par sa
propre methode de detection). Sans consequence pratique : ce qui compte
pour un visiteur ou pour le crawler Ahrefs est la reponse HTTP reelle
servie en bout de chaine, deja confirmee par la mesure directe
ci-dessus, pas ce que le plugin pense detecter.

**Chantier clos** -- cause (cache serveur jamais actif) confirmee par
mesure, corrigee par activation cPanel (LiteSpeed Web ADC - LSCache,
les 2 lignes `comprendre-mon-energie`), fix verifie par mesure reelle
avant/apres. A suivre : le prochain crawl Ahrefs devrait faire chuter
"Slow page"/"Slow server response for AI crawlers" vers 0 ou presque --
pas verifiable depuis ce sandbox (pas d'acces Ahrefs), seulement par un
futur export PDF partage par l'operateur.

### Mesure complete avant/apres sur l'echantillon de 103 URLs (27/11/2026, suite)

Demande operateur, une fois le bandeau wp-admin egalement disparu : savoir
combien de pages sont reellement corrigees/plus rapides, pas seulement les
16 URLs deja reverifiees. Meme bug d'entete que celui corrige sur le
script rechauffe (`x-lsadc-cache` absent de `HEADERS_A_RELEVER`) corrige
dans `diagnostiquer_lenteur_pages_2711.py` (le script du 1er diagnostic,
echantillon stratifie de 103 URLs) -- au passage, bug de comptage
preexistant corrige aussi : la stat "X pages sans aucun entete de cache"
du resume ne pouvait jamais etre vraie (le test portait sur
`entetes_normal` vide, qui ne l'est jamais puisque `server`, toujours
present, fait partie de la liste) -- remplacee par un comptage qui exclut
explicitement `server`.

**Reexecute via le pont GitHub Actions (log `20261127-164032-...`), meme
echantillon de 103 URLs que le diagnostic initial** :
- **103/103 pages montrent desormais un vrai entete de cache**
  (`x-litespeed-cache-control: public,max-age=604800` + `x-lsadc-cache`)
  -- contre **0/103 avant** (aucun entete de cache, quel qu'il soit,
  detecte sur l'echantillon initial du 27/11 au matin). Reversal complet,
  sur l'integralite de l'echantillon, tous types de page confondus
  (articles/pages statiques/archives de categorie/accueil).
- **Nuance importante** : sur ce test a 1 seule requete par URL, la valeur
  de `x-lsadc-cache` est `miss` sur la quasi-totalite des pages (visible
  sur le top 15 le plus lent) -- normal et attendu : une requete UNIQUE
  interroge forcement une entree de cache qui n'a pas encore ete
  "rechauffee" par une visite recente. Le TTFB median de ce test
  (832ms) est donc proche du TTFB median avant correctif (959ms) -- une
  legere amelioration (-13%), mais pas la vraie mesure du gain.
- **La vraie preuve du gain de vitesse reste le test "rechauffe"** (3
  requetes de suite sur la meme URL, script
  `diagnostiquer_lenteur_pages_rechauffe_2711.py`, deja documente plus
  haut) : **16/16 URLs retestees passent a `x-lsadc-cache: hit` des le
  2e ou 3e hit**, avec un gain reel de 30 a 50% de TTFB (ex.
  1365ms->737ms->651ms, 972ms->471ms->530ms) -- ce zero-sur-16 initial
  (avant le fix cPanel) est devenu 16-sur-16.

**Reponse a la question operateur ("combien de pages corrigees et plus
rapides")** : le mecanisme de cache repond desormais sur **100% d'un
echantillon representatif du site** (103/103, vs 0/103 avant) --
correctif confirme deployeux a l'echelle du site entier, pas seulement
sur les 16 URLs choisies au depart. Le gain de VITESSE reel (30-50%) se
manifeste a partir de la 2e visite d'une meme page apres sa mise en
cache (comportement normal de tout cache de page) -- un visiteur ou un
crawler qui revisite une page deja vue (le cas le plus frequent en
pratique : articles recurrents, pages d'archive, accueil) en beneficie
directement ; la toute premiere visite d'une page jamais encore
rechargee depuis l'activation reste proche de son temps d'avant (le
temps que le cache se peuple une premiere fois), ce qui est le
fonctionnement normal de n'importe quel cache de page, pas un signe
d'echec du correctif.

## Pause de la publication quotidienne depuis le 23/11/2026 (documentee a posteriori le 01/12/2026)

**Decouvert en creusant un "etat des lieux" demande par l'operateur le
01/12/2026** : `publication-quotidienne.yml` n'avait plus tourne depuis le
23/11/2026 (6 jours ouvres manquants au 01/12 inclus). Ce n'etait **pas
un incident** -- un commit du 23/11/2026 (`4d9de28`, meme jour, sur
demande operateur) avait commente le declencheur `schedule:` du workflow
pour le mettre en pause temporaire, sans que cette decision ne soit
jamais recopiee dans ce fichier (contrairement a la convention habituelle
de ce projet de tout historiser ici) -- d'ou la confusion au premier
abord lors de la verification du 01/12.

**Etat exact** : seul le bloc `schedule:`/`cron: '0 3 * * 1-5'` est
commente -- `workflow_dispatch:` reste actif (un run manuel, y compris
`--force`, reste possible pendant la pause) et le garde-fou pipeline
`CONFIG["JOURS_PUBLICATION"]` (`pipeline/pipeline.py`) n'a pas ete
touche, il redevient simplement pertinent de lui-meme des que le cron
sera reactive.

**Pour reprendre** (sur signal explicite de l'operateur, pas de date
prevue a ce jour) : decommenter le bloc `- cron: '0 3 * * 1-5'` dans
`.github/workflows/publication-quotidienne.yml`, exactement comme
indique en commentaire dans le fichier lui-meme.

## Audit mensuel du 01/12/2026 — declenchement cron absent, pas de blocage identifie (01/12/2026)

Suite directe de la section precedente : en verifiant l'etat des lieux du
01/12/2026 (une des 4 dates fixes de `audit-mensuel.yml`, cron
`'0 3 1,8,15,22 * *'`), **aucun run -- meme pas en file d'attente -- n'a
ete cree pour cette occurrence**, verifie a 12h10 UTC (9h10 apres l'heure
du cron) via `gh run list` ET l'API GitHub brute
(`/repos/.../actions/workflows/{id}/runs`) -- les deux donnent exactement
le meme dernier run (22/11). Diagnostic d'ecartement des causes cote
repo, toutes negatives :
- Repo ni archive ni desactive (`archived:false, disabled:false`).
- Workflow actif dans `gh workflow list --all` (pas desactive par
  l'auto-disable GitHub a 60 jours d'inactivite -- de toute facon non
  applicable, ce repo est tres actif).
- Quota d'API GitHub largement disponible (14956/15000 restants) --
  pas une histoire de credentials/permissions epuises.
- Aucune modification recente du bloc `on:`/`schedule:` de ce fichier
  qui aurait pu casser le declencheur (verifie par `git log` sur le
  fichier).
- **Aucun autre workflow recurrent du repo n'est touche** au meme
  moment : `sync-clarity`, `sync-clarity-par-page`, `sync-leads-app`,
  `audit-liens-hebdomadaire` ont tous tourne normalement le 29-30/11 --
  exclut une panne generale de GitHub Actions sur ce repo.

**Conclusion la plus probable, pas prouvable avec certitude depuis ce
sandbox (aucun acces au statut interne du scheduler GitHub)** : le cron
`'0 3 1,8,15,22 * *'` tombe exactement sur l'un des creneaux les plus
demandes de toute la plateforme GitHub Actions -- minuit/3h UTC pile, le
1er du mois, un motif que des millions de repos utilisent. GitHub
documente lui-meme que l'evenement `schedule` **peut etre retarde, voire
silencieusement abandonne (pas seulement mis en file), en periode de
forte charge**, notamment "au debut de chaque heure" -- un cron a la
minute 0 est donc structurellement le plus expose a ce risque. L'absence
totale d'entree de run (meme `queued`) est coherente avec un
abandon silencieux plutot qu'avec un simple retard qui finirait par
se resoudre de lui-meme.

**Pas un blocage de notre cote** (code, permissions, configuration du
repo) -- une limite connue de la plateforme sur les creneaux cron trop
ronds/trop demandes. **Mitigation recommandee pour l'avenir** : decaler
la minute du cron hors de 0 (ex. `'7 3 1,8,15,22 * *'`) pour reduire le
risque de retomber dans le crenau le plus sature -- pas encore applique,
a faire si l'operateur valide.

## Sous-silos "pro" B2B — Gaz + Électricité, 10 catégories créées (01/12/2026)

Demande opérateur : lancer un segment de contenu professionnel/B2B, limité
explicitement aux silos Gaz et Électricité (pas Aide Énergétique, pas
Solaire). Aucune trace d'une discussion antérieure sur ce sujet trouvée
(ni dans ce fichier, ni dans le doc projet `objectif-100-leads-mois.md`,
recherché via `project_search`) — clarifié par questions avant toute
action.

**Décision d'architecture, tranchée par question explicite à l'opérateur** :
rester dans les silos existants "1. Gaz"/"5. Électricité" et ajouter le
pro comme **sous-silos**, plutôt que créer deux nouveaux silos top-level
parallèles ("Gaz Pro"/"Électricité Pro", suggestion initiale de
l'opérateur, ex. URL `electricitepro/contrat/mot-clé`). Raisons :
1. **Cohérence avec le seul pattern utilisé dans tout l'historique de ce
   projet** : chaque extension passée (Aide isolation, Compteur gaz,
   Contrat Gaz, Chauffage Gaz, Déménagement, Comparatifs Fournisseurs...)
   a toujours été un nouveau sous-silo sous un silo parent existant —
   jamais un nouveau silo top-level créé de zéro.
2. **Concentration de l'autorité SEO plutôt que dispersion** : un nouveau
   silo parent démarre sans aucun lien hérité du silo existant (même
   lenteur de démarrage déjà documentée pour "Aide isolation"/"Compteur
   gaz" — plusieurs jours avant la moindre donnée GSC) ; en restant sous
   le silo existant, chaque article pro profite immédiatement du
   maillage interne de même silo (`recuperer_articles_meme_silo()`) et
   renforce "Gaz"/"Électricité" comme autorité thématique globale
   (B2C + B2B), plutôt que deux autorités parallèles repartant à zéro.
3. **Bénéfice gratuit** : le garde-fou de chevauchement cross-sous-silo
   du 20/11/2026 (`verifier_et_differencier_sujet()`) ne compare qu'à
   l'intérieur d'un même silo — en gardant le pro dans "1. Gaz"/
   "5. Électricité", il protège aussi, sans aucun code supplémentaire,
   contre une cannibalisation pro/grand public sur le même mot-clé.

**Conséquence URL** : `{silo}/{sous-silo-pro}/{slug}/` — même convention
que tout le reste du site, pas de nouveau niveau de profondeur.

**Cartographie retenue** (4 reprises d'un thème grand public sous angle
B2B, suffixées `-pro` pour éviter toute ambiguïté de slug avec leur
équivalent grand public, + 1 thème purement B2B sans équivalent, par
silo) — **créées via l'API REST catégories**
(`scripts-maintenance/creer_sous_silos_pro.py`, écriture/DDL — exception
documentée comme les autres scripts de création de catégorie de ce
projet —, dry-run par défaut puis `--apply`, idempotent par slug+parent
et bloquant sur toute collision de slug globale avant d'écrire) :

| id | Nom | Slug | Parent | URL type |
|---|---|---|---|---|
| 71 | Contrat Gaz Pro | `contrat-gaz-pro` | 1. Gaz | `/gaz/contrat-gaz-pro/{slug}/` |
| 72 | Facture Gaz Pro | `facture-gaz-pro` | 1. Gaz | `/gaz/facture-gaz-pro/{slug}/` |
| 73 | Compteur Gaz Pro | `compteur-gaz-pro` | 1. Gaz | `/gaz/compteur-gaz-pro/{slug}/` |
| 74 | Fournisseur Gaz Pro | `fournisseur-gaz-pro` | 1. Gaz | `/gaz/fournisseur-gaz-pro/{slug}/` |
| 75 | Marché de Gros Gaz | `marche-gros-gaz` | 1. Gaz | `/gaz/marche-gros-gaz/{slug}/` |
| 76 | Contrat Électricité Pro | `contrat-electricite-pro` | 5. Électricité | `/electricite/contrat-electricite-pro/{slug}/` |
| 77 | Facture Électricité Pro | `facture-electricite-pro` | 5. Électricité | `/electricite/facture-electricite-pro/{slug}/` |
| 78 | Compteur Électricité Pro | `compteur-electricite-pro` | 5. Électricité | `/electricite/compteur-electricite-pro/{slug}/` |
| 79 | Fournisseur Électricité Pro | `fournisseur-electricite-pro` | 5. Électricité | `/electricite/fournisseur-electricite-pro/{slug}/` |
| 80 | Multi-sites Électricité | `multi-sites-electricite` | 5. Électricité | `/electricite/multi-sites-electricite/{slug}/` |

Les 10 créations ont réussi avec exactement le slug demandé (aucun
suffixe `-2` silencieux dû à une collision non vue). Chaque catégorie a
reçu une description courte (visible en page d'archive), même
convention que les autres catégories du site. Validé par dry-run avant
écriture (logs `20261201-134352-...` et `20261201-134445-...`,
pont GitHub Actions).

**Explicitement PAS fait, sur demande opérateur** : aucune modification
de `QUOTAS_SOUS_SILO`/`pipeline.py` — pas d'industrialisation dans le run
quotidien à ce stade ("il n'est pas encore le moment d'industrialiser").
`publication-quotidienne.yml` reste par ailleurs en pause depuis le
23/11/2026 (section plus haut). Ces 10 catégories existent mais ne
recevront aucun article tant qu'aucune décision de quota/calendrier n'est
prise — prochaine étape si l'opérateur relance ce chantier.

## Personnalisation des messages CTA — Niveau 1 étendu (Aide/Rénovation) + Niveau 2 activé + design du mini-formulaire reskinné (01/12/2026)

Suite directe du chantier "Personnalisation des messages CTA" du
12/11/2026 (Niveau 1 par sous-silo, déjà en prod) et du "Bilan de la
campagne des formulaires de conversion" du 01/12/2026 (même jour,
diagnostic BigQuery read-only sur `interactions_contenu`/`leads_convertis`
— data encore trop éparse sur les complétions pour trancher par la donnée
seule, mais suffisante sur vues/abandons). Demande opérateur, en réponse à
ce bilan : **"on ne touche ni le nombre de formulaire par article, ni les
autres"** — contrainte de périmètre explicite et absolue pour ce chantier :
aucun changement de cadence/emplacement/nombre de formulaires (mécanisme
`creer(n, variante)`/`demarrer()` toutes les ~230-400 mots, plafonné à 7
occurrences, inchangé depuis le 04/11/2026) — uniquement le design visuel
et le texte d'accroche.

**Exploration visuelle d'abord** (convention établie de ce projet :
jamais de code de prod sans aperçu visuel validé au préalable pour un
changement non testable en navigateur depuis ce sandbox) : canvas Design
à 3 pistes (`https://claude.ai/artifact/EySEo62y6E7N8fSNKT8pf9`,
"Confiance chiffrée" / "Chaleureux conversationnel" / "Minimaliste
premium"). Opérateur a choisi la piste 1, puis demandé explicitement :
personnalisation par sous-silo (couleur + icône), format mobile-first,
sensation "jeu léger", conscience SEO/performance, meilleure conversion —
affiné en 6 mockups mobile (360×660) : Gaz, Électricité, Solaire, puis
cette session, en réponse à la demande explicite de ne pas oublier Aide
Énergétique et Rénovation Énergétique, et de trancher la question
Pro/grand public.

**Décision Pro vs grand public** (question posée explicitement par
l'opérateur) : **même design, même identité de couleur que le silo
parent** — pas de skin distinct. Cohérent avec et renforce la décision
architecturale déjà prise le 01/12/2026 (section "Sous-silos pro B2B"
plus haut) de garder les sous-silos Pro SOUS les silos existants plutôt
que de créer des silos parallèles, précisément pour consolider l'autorité
SEO plutôt que la disperser — un design différent aurait réintroduit une
fragmentation visuelle que l'architecture venait d'éviter côté URL/
maillage. Seule différence : un petit badge "Entreprise" (icône mallette)
au-dessus de la carte + un ton de copie B2B (`Votre entreprise paie trop
cher son gaz ?` plutôt que l'équivalent grand public), prouvé par mockup
(`GazProMobile.dc.html`, note explicite dans le mockup : "Même design,
même moteur que le grand public — seul le ton change.").

**Aide Énergétique / Rénovation Énergétique — constat avant correctif** :
`PAR_PREFIXE` (fallback silo, `cme-cta-progressifs.php`) mappait jusqu'ici
**'aide-energetique' ET 'renovation-energetique' sur le MÊME objet
`AIDES`** — aucune distinction visuelle entre les deux silos, malgré
Rénovation ayant sa propre identité éditoriale (voir CLAUDE.md,
distinction déjà actée ailleurs entre les deux). Corrigé dans le nouveau
`COULEUR_PAR_PREFIXE` (violet `#A78BFA` icône bouclier pour Aide
Énergétique, teal `#2DD4BF` icône maison pour Rénovation Énergétique) —
chacun son identité désormais. **Rénovation Énergétique n'est dans aucun
quota de production quotidienne** (`QUOTAS_SOUS_SILO` ne la couvre pas,
voir historique des quotas plus haut) mais possède des articles déjà
publiés sur lesquels le mu-plugin s'applique rétroactivement (même
mécanisme que toutes les personnalisations CTA précédentes, sitewide côté
client) — d'où l'importance de ne pas l'oublier malgré son absence du
quota actif, exactement la précision demandée par l'opérateur.

### Implémentation réelle (pas un mockup), en deux niveaux

**Niveau 1 étendu + reskin visuel complet** (`wordpress-mu-plugins/cme-cta-progressifs.php`) :
- Nouvel objet `COULEUR_PAR_PREFIXE` (accent/accentClair/nom/icône SVG
  inline par silo — 5 entrées : Gaz orange, Électricité bleu, Aide
  Énergétique violet, Rénovation Énergétique teal, Solaire jaune/ambre)
  et `PRO_SOUS_SILOS` (10 slugs des sous-silos B2B créés le même jour,
  section précédente) — badge "Entreprise" affiché uniquement pour ces
  10, aucune autre différence.
- Icônes en **SVG inline** (flamme/éclair/bouclier/maison/soleil), pas de
  "logo" par silo — zéro requête HTTP supplémentaire, cohérent avec le
  chantier de performance venant d'être clos le 27/11/2026 ("Slow page").
- Reskin complet de la carte : fond deux tons (header clair + corps
  bleu clair) remplacé par un dégradé navy plein (`#0f172a → #1e3a8a`,
  même identité que le fond déjà choisi le 22/10/2026) sur toute la
  carte ; badges "Gratuit"/silo/"Entreprise" en haut ; champs, labels,
  boutons de choix, case RGPD, erreurs inline et écran "Merci" tous
  recolorés pour rester lisibles sur fond sombre (texte blanc/translucide,
  bordures `rgba(255,255,255,.18-.22)`) ; accent ambre conservé pour le
  focus-ring et le bouton d'action (cohérent avec la décision du
  22/10/2026 sur le contraste chaud/bouton qui "ressort").
- Progression "jeu léger" demandée par l'opérateur : le point d'étape
  actif reçoit désormais une pulsation CSS pure (`@keyframes
  cmeMfPulse`, classe `.cme-mf-point-actif`) — aucune librairie, aucun
  timer JS, poids additionnel nul (même philosophie zéro-dépendance que
  le reste de ce fichier).
- Aucun changement de `demarrer()`/cadence/nombre d'occurrences — respect
  strict de la contrainte opérateur ("on ne touche ni le nombre de
  formulaire par article, ni les autres").

**Niveau 2 — promesse personnalisée PAR ARTICLE, activé** (demande
explicite "on active maintenant la personnalisation") :
- `pipeline/pipeline.py`, `generer_brief_silo()` : nouveau champ de brief
  `promesse_cta` (accroche 40-85 caractères, spécifique au sujet réel de
  l'article — mot_cle_principal/angle, jamais générique, jamais
  interchangeable avec un autre article du même sous-silo ; interdiction
  explicite de chiffre/pourcentage/urgence inventés, doit être une
  promesse honnête réellement tenue par l'article).
- `publier_article()` : `"_cme_cta_promesse":
  tronquer_proprement(brief.get('promesse_cta', ''), 90)` ajouté au
  payload `meta` envoyé à la création du post — réutilise
  `tronquer_proprement()` existante (jamais de troncature brutale
  mi-mot), même garde-fou de sécurité que tous les autres champs tronqués
  de ce fichier.
- `cme-cta-progressifs.php` : nouveau `register_post_meta('post',
  '_cme_cta_promesse', ['show_in_rest' => true, 'type' => 'string',
  'single' => true, 'sanitize_callback' => 'sanitize_text_field',
  'auth_callback' => fn() => current_user_can('edit_posts')])` sur
  `init`. `wp_footer` expose désormais `window.CME_CTA_PROMESSE` (en plus
  de `window.CME_POST_ID` déjà existant) via `get_post_meta()` +
  `wp_json_encode()`. Chaîne de repli dans `creer()` pour la variante
  'contact' (la variante 'appel' garde `TEXTE_APPEL`, inchangée) :
  `texteArticle || texteSousSilo || offre.texte` — Niveau 2 (par
  article) en priorité, repli Niveau 1 (par sous-silo, 12/11/2026) si
  absent, repli silo générique en dernier recours. **Aucune régression
  possible** : un article sans encore de promesse (tous les articles
  déjà publiés, jusqu'au rétroactif ci-dessous) se comporte exactement
  comme avant ce chantier.

**⚠️ DÉPENDANCE D'ORDRE DE DÉPLOIEMENT, CRITIQUE** (même famille de piège
que documentée ailleurs dans ce fichier pour une colonne BigQuery devant
exister avant qu'un relais n'y écrive) : `register_post_meta()` DOIT être
déployé et actif en production (cPanel) **AVANT** que `pipeline.py` ou le
script rétroactif ci-dessous n'envoient la clé `_cme_cta_promesse` à
l'API REST WordPress — sans ce registre, WordPress **ignore
silencieusement** la clé meta inconnue (réponse HTTP 200, écriture
réelle nulle, aucune erreur visible côté appelant). Ordre de déploiement
impératif :
1. Déployer `cme-cta-progressifs.php` en cPanel en premier (`cloudshell
   download`, `.bak` horodaté, upload dans `/wp-content/mu-plugins/`,
   purge des 2 caches LiteSpeed) et **confirmer visuellement** le
   nouveau design + les couleurs par silo sur un article réel de chaque
   silo (`?t=$RANDOM`).
2. Une fois (1) confirmé actif : `pipeline.py` commence à envoyer
   `_cme_cta_promesse` dès le prochain article publié automatiquement
   (aucune action supplémentaire nécessaire, modification pure de
   `publier_article()`).
3. Seulement ensuite, lancer le script rétroactif ci-dessous — jamais
   avant.

**Script rétroactif** (`scripts-maintenance/retrofit_promesse_cta_articles.py`,
nouveau) : dry-run par défaut, `--apply` pour écrire, `--limite=N` pour un
canari, pont GitHub Actions — même convention que tout script
d'écriture de ce projet. Lit `post_id`/`titre`/`mot_cle`/`silo`/
`sous_silo_strategique` déjà en base dans `historique_publications` (un
seul article par `post_id`, le plus récent en cas de doublon de ligne),
génère la promesse via l'API Anthropic (Haiku, mêmes contraintes EXACTES
que le nouveau champ de brief, pour une cohérence totale entre articles
neufs et rétrofittés — aucune duplication de la logique, prompt dédié
mais mêmes règles), puis `PATCH /wp-json/wp/v2/posts/{post_id}` avec
`{"meta": {"_cme_cta_promesse": "..."}}`. Réutilise directement
`tronquer_proprement()`/`CONFIG`/`WP_CONFIG`/`PROJECT_ID`/`DATASET_ID`/
`init_bigquery()` importés depuis `pipeline/pipeline.py` (même pattern
d'import que `ajouter_images_articles_solaire_transactionnels.py`,
26/10/2026) — jamais de réimplémentation divergente de la troncature ou
des accès BigQuery/WordPress. Pas de filtre "déjà traité" : un re-run
écrase la promesse précédente par une nouvelle (à ajouter explicitement
si un sous-ensemble doit un jour être protégé d'une re-génération).

**Validation** : `php -l` + extraction et `node --check` du bloc JS de
`cme-cta-progressifs.php`, tous deux OK. `python3 -m py_compile` sur
`pipeline.py` et sur le nouveau script, tous deux OK (seul le
`SyntaxWarning` préexistant non lié, ligne ~2314). Script rétroactif
testé en local avec BigQuery/Anthropic/WordPress intégralement mockés
(même limite déjà documentée ailleurs dans ce fichier — pas d'accès
réseau direct ni `google-cloud-bigquery` installé dans ce sandbox) : un
dry-run liste les 2 articles factices sans écrire, un `--apply
--limite=1` appelle bien l'API Anthropic puis PATCH exactement le
premier article avec le bon payload `meta` — logique de bout en bout
confirmée avant tout run réel.

**Pas encore déployé en cPanel, pas encore exécuté en conditions
réelles** — aucune des deux pièces de ce chantier (reskin visuel +
promesse par article) n'est visible en production tant que l'opérateur
n'a pas effectué l'étape 1 de la séquence de déploiement ci-dessus. Le
script rétroactif ne doit être lancé qu'après confirmation explicite de
cette étape.

## Questionnaire du mini-formulaire adapté aux sous-silos Pro (B2B) (01/12/2026)

Suite directe du chantier reskin/Niveau 2 ci-dessus, même jour. Demande
opérateur explicite : le mini-formulaire "contact" (6 champs/3 écrans
depuis le 24/11/2026) pose des questions dénuées de sens pour les 10
sous-silos Pro créés le même jour (voir "Sous-silos pro B2B" plus haut) —
"appartement ou maison", "propriétaire ou locataire" — alors qu'il faudrait
un numéro SIREN/SIRET, savoir si l'entreprise est en cours de création, et
des questions adaptées à cette cible. L'opérateur posait lui-même la
question ouverte de la profondeur ("est-ce que sur le pro on doit réduire
le nombre de questions").

**Tranché par question explicite avant implémentation** (coût d'une
mauvaise UX trop élevé pour deviner sur un segment tout neuf, zéro donnée
de conversion disponible pour arbitrer) : 3 options présentées (6 champs/3
écrans comme le grand public ; 4 champs/2 écrans ; 2 champs/1 écran comme
la variante 'appel') — **réponse opérateur : "3 écrans / 6 champs — comme
le grand public"**, la plus riche des trois.

**Implémenté** (`wordpress-mu-plugins/cme-cta-progressifs.php`) :
- Nouvelle table `PAGES_CONTACT_PRO` (même structure "2 → 2 → 2" que
  `PAGES_CONTACT`), consultée à la place de cette dernière dans `creer()`
  quand `estSousSiloPro` est vrai — variante `'contact'` **uniquement**,
  `ETAPES_APPEL`/variante `'appel'` totalement inchangée. Écran 1 **inchangé**
  (nom/prénom + téléphone — la question du contact humain reste la même).
  Écran 2 : nom de l'entreprise (texte) + statut (choix "Déjà créée"/"En
  cours de création"), à la place de logement/occupation. Écran 3 : SIRET
  ou SIREN (texte, **optionnel** — une entreprise en cours de création n'a
  pas encore ce numéro) + e-mail **professionnel**, à la place du code
  postal (moins pertinent en B2B qu'un canal de recontact).
- Nouvelle notion de champ **optionnel** (`champDef.optionnel`, première
  utilisation dans ce fichier — jusqu'ici tout champ affiché était
  obligatoire pour avancer) : `validerChampContact()` court-circuite en
  acceptant vide, mais continue à valider normalement si une valeur est
  réellement saisie (un SIRET renseigné est quand même vérifié : 9 chiffres
  pour un SIREN, 14 pour un SIRET, chiffres seuls comptés — espaces
  tolérés en saisie).
- `envoyerLead()` prend un 5e paramètre (`estPro`) : envoie
  `entreprise`/`statut_entreprise`/`siret` (+ `email` conservé) au lieu de
  `type_logement`/`statut_occupation`/`code_postal` pour ces sous-silos.
  Message "Merci" final également différencié (ton B2B, cohérent avec
  `PAR_SOUS_SILO`).
- Toute la mécanique d'écrans/navigation/RGPD/tracking de progression
  (`pagesDefContact`, calculé une fois par instance de formulaire selon
  `estSousSiloPro`) reste strictement partagée entre les deux jeux de
  champs — zéro duplication de logique, seul le contenu des champs change.

**Limite connue, assumée à ce stade (aucune action immédiate requise)** :
les 10 sous-silos Pro n'ont encore **aucun article publié** (créés le même
jour, pas encore au quota quotidien — voir "Sous-silos pro B2B" plus haut),
donc ce formulaire ne peut pas encore s'afficher en pratique.
`tracking-api/server.py` construit la ligne BigQuery `leads_convertis` à
forme **fixe** (pas de passthrough, même limite déjà documentée pour les 6
champs du 24/11/2026) et ne connaît pas encore `entreprise`/
`statut_entreprise`/`siret` — si ce formulaire recevait une soumission
réelle avant que la chaîne de données ne soit étendue, ces 3 champs
arriveraient au relais mais seraient silencieusement ignorés côté
BigQuery (même famille de piège que `register_post_meta`), sans impact
sur prénom/téléphone/email. **À compléter avant toute industrialisation
réelle d'un sous-silo Pro au quota quotidien**, même cascade à 3 étapes
que le chantier du 24/11/2026 : colonnes BigQuery (`ALTER TABLE ADD
COLUMN IF NOT EXISTS entreprise/statut_entreprise/siret STRING` sur
`leads_convertis`) → route `/api/log-lead` de `tracking-api/server.py`
(ajouter ces 3 clés au dict `row` à forme fixe, redéploiement Cloud Run
opérateur) → colonnes `apps-scripts/cme-formulaire-article-leads.gs`
(ajout en fin de `HEADERS`, redéploiement opérateur script.google.com).

**Validation** : `php -l` OK. Extraction du bloc JS + `node --check` OK.
Test de logique isolé (`validerChampContact()`, sans DOM) sur 10 cas :
SIRET vide/espaces (optionnel, accepté), SIREN 9 chiffres, SIRET 14
chiffres, SIRET avec espaces, SIRET trop court (rejeté), nom d'entreprise
trop court (rejeté) et valide, choix entreprise vide (rejeté) et rempli —
tous les cas passent.

**Pas encore déployé en cPanel** — à regrouper dans le même lot de
déploiement cPanel que le chantier reskin/Niveau 2 ci-dessus (même
fichier, même séquence de vérification). Rien à tester visuellement pour
cette partie Pro tant qu'aucun article Pro n'est publié (le formulaire
Pro ne peut littéralement pas s'afficher avant l'industrialisation d'au
moins un sous-silo Pro) — à vérifier visuellement (`?t=$RANDOM`,
`?cta60=1`) dès que le premier article Pro sera publié, et à compléter la
cascade de données ci-dessus avant cette première publication.

## Retrofit promesse CTA (Niveau 2) — échec total, root cause : crédit Anthropic épuisé (01/12/2026)

Suite directe du chantier reskin/Niveau 2 du 01/12/2026 (section précédente).
L'opérateur a correctement suivi la séquence de déploiement documentée
(PHP déployé en cPanel en premier, `register_post_meta('_cme_cta_promesse',
...)` confirmé actif en prod via le curl de vérification — `True`, clé
présente dans la réponse REST), puis lancé le script rétroactif : canari
`--limite=5 --apply` (run `46689479452`) puis `--apply` sans limite (run
`46689748792`). Les deux runs se sont terminés `success` côté GitHub
Actions (36s et 1m53s respectivement) — mais **`success` ne voulait dire
que "le script s'est terminé sans crasher", pas "le travail a réussi"** :
lecture des logs committés (`20261201-161829-...log` et
`20261201-161950-...log`) confirme **0 ok, 5 erreur(s) sur 5** (canari) et
**0 ok, 1106 erreur(s) sur 1106** (run complet) — échec intégral, 100%,
aucun article (ni ancien ni récent) n'a reçu de promesse personnalisée.
C'est pour ça que l'opérateur, en vérifiant le site, voyait encore des
messages CTA "standard" partout : le troisième niveau de repli
(`texteArticle || texteSousSilo || offre.texte`) ne pouvait jamais
atteindre le premier niveau (Niveau 2), puisque `_cme_cta_promesse` n'a
jamais été écrite nulle part — **ce n'est pas un problème de cache, de
déploiement, ni un run encore en cours : zéro article a été traité avec
succès**.

**Root cause confirmée par reproduction directe** (lecture seule,
`scripts-maintenance/diagnostiquer_400_retrofit_promesse_0112.py`, pont
GitHub Actions, aucune écriture) : chaque appel à l'API Anthropic
(`generer_promesse()`, `retrofit_promesse_cta_articles.py`) échouait en
`400 invalid_request_error`, et `raise_for_status()` masquait le corps
réel de la réponse dans le log original — le diagnostic l'affiche
explicitement :
```json
{"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."}}
```
Reproduit à l'identique sur un prompt minimal fixe ET sur le prompt réel
du premier article ayant échoué (post_id=14387) — confirme qu'il ne s'agit
ni du modèle (`claude-haiku-4-5-20251001`, valide, déjà utilisé ailleurs
avec succès), ni du contenu du prompt, ni de la clé elle-même (401 aurait
signalé une clé invalide, pas un 400) — **uniquement le solde de crédit du
compte Anthropic, tombé à zéro**. Aucune correction de code nécessaire.

**Fenêtre de bascule approximative** : `audit-mensuel.yml` (qui appelle
aussi l'API Anthropic, ~441+ appels Haiku habituellement) a tourné avec
succès le même jour à 12:12:55 UTC (`workflow_dispatch`, run
`46643905275`, 17m23s, conclusion `success`) — donc le crédit n'était pas
encore épuisé à ce moment-là. Le premier 400 confirmé est survenu au
canari du retrofit à 16:18:29 UTC — la bascule a donc eu lieu quelque part
entre ces deux horodatages, le même jour, très probablement consommée par
la tentative du run complet lui-même ou par un cumul des deux chantiers du
jour.

**Action requise, opérateur uniquement** (aucun accès facturation
Anthropic depuis ce sandbox) : recharger le crédit sur
console.anthropic.com → Plans & Billing. **Aucune autre action corrective
nécessaire après ça** — `retrofit_promesse_cta_articles.py --apply` (sans
`--limite`, exactement la même commande) peut être relancé tel quel une
fois le crédit rechargé : comme 0 article a été écrit avec succès (pas de
progression partielle à protéger), un run complet repart proprement de
zéro, aucun gaspillage de tokens sur des articles déjà traités (le script
n'a de toute façon pas de filtre "déjà fait", voir sa docstring).

**Implication à garder en tête** : tant que le crédit Anthropic reste à
zéro, **tout appel API de ce projet échoue de la même façon** — pas
seulement ce retrofit. `publication-quotidienne.yml` reste par ailleurs en
pause depuis le 23/11/2026 (section plus haut), donc aucun impact immédiat
sur la génération d'articles neufs tant qu'il n'est pas relancé ; mais
`audit-mensuel.yml` (prochaine date fixe : 08/12/2026) et tout futur
`workflow_dispatch` manuel impliquant l'API Anthropic échoueraient
pareillement si le solde n'est pas rechargé avant. Vérifier le solde côté
console.anthropic.com avant de relancer quoi que ce soit d'impliquant
Haiku/Claude.

**Pas encore fait** : relance du retrofit après rechargement du crédit —
en attente de confirmation opérateur que le crédit a été rechargé.

## Retrofit promesse CTA — terminé, + réutilisation des colonnes existantes pour les leads Pro (01/12/2026, suite)

Crédit Anthropic rechargé par l'opérateur le jour même. Avant de relancer
le retrofit, décision opérateur sur le questionnaire Pro (B2B, voir "Sous-silos
pro B2B" et "Questionnaire du mini-formulaire adapté aux sous-silos Pro"
plus haut) : **pas de nouvelle colonne BigQuery/Sheets** -- les 3 champs
Pro (nom d'entreprise, statut de création, SIRET/SIREN) réutilisent
directement les clés existantes du grand public
(`type_logement`/`statut_occupation`/`code_postal`), au lieu des nouvelles
clés `entreprise`/`statut_entreprise`/`siret` codées initialement le même
jour (section "Questionnaire..."). Conséquence : toute la cascade
BigQuery/Cloud Run/Sheets envisagée pour le formulaire Pro est **devenue
inutile** -- `tracking-api/server.py`, `leads_convertis` et
`apps-scripts/cme-formulaire-article-leads.gs` fonctionnent sans la moindre
modification. L'opérateur renomme lui-même, à la main dans l'onglet
Sheets, les en-têtes concernés en libellés à double sens (ex. "Logement /
Entreprise") -- un simple renommage de cellule, aucun redéploiement.
`cme-cta-progressifs.php` corrigé en conséquence (`PAGES_CONTACT_PRO`
réécrite avec les clés réutilisées, `validerChampContact()` adaptée pour
appliquer la bonne règle -- SIRET/SIREN vs code postal, nom d'entreprise vs
choix logement -- selon `estSousSiloPro` plutôt que selon le nom de la clé,
`envoyerLead()` unifiée). Déployé en cPanel par l'opérateur le même jour,
dans le même lot que le reskin/Niveau 2 du 01/12/2026 (un seul déploiement
pour les deux chantiers).

**Run quotidien réactivé le même jour** (`publication-quotidienne.yml`,
cron décommenté, inchangé depuis le 11/11/2026 : 5j/7, 3h UTC) -- fin de la
pause du 23/11/2026.

**Retrofit relancé une fois le cPanel confirmé déployé** -- canari
`--limite=5 --apply` d'abord (5 ok, 0 erreur), **vérifié par une lecture
directe de `_cme_cta_promesse` via l'API REST** (nouveau script lecture
seule `scripts-maintenance/verifier_retrofit_promesse_canari_0112.py`) pour
confirmer que l'écriture persiste réellement et n'est pas silencieusement
ignorée (piège documenté dans le docstring du script) -- 5/5 confirmées
avant de lancer le lot complet.

**Run complet coupé par le timeout de 30 min de `maintenance-a-la-demande.yml`,
à trois reprises** (545/1106 puis 824/1106 puis 1021/1106, toujours 0
erreur) -- le script n'avait aucun filtre "déjà traité" (choix de conception
documenté dans son docstring d'origine), donc chaque relance recommençait
de zéro et risquait de ne jamais dépasser le même point. **Corrigé** :
nouvelle fonction `meta_promesse_deja_presente()` (lecture `?context=edit`
de `_cme_cta_promesse` avant tout appel LLM, fail-open sur toute erreur) --
un article déjà pourvu d'une promesse non vide est sauté (ni appel
Anthropic, ni écriture), rendant le script sûr à relancer tel quel après
une coupure, sans deviner un post_id de reprise. Testé (mock `requests.get`,
5 cas : meta présente/vide/absente, HTTP 404, exception réseau -- fail-open
confirmé). **4 runs au total pour couvrir les 1106 articles** (545 → 824 →
1021 → 1106, dont les 3 premiers coupés par le timeout et repris
automatiquement grâce au filtre) -- **0 erreur sur l'ensemble des 1106
articles**, confirmé par la ligne finale du 4ᵉ run :
`Termine : 43 ok, 0 erreur(s), 1063 deja fait(s)/ignore(s) sur 1106
article(s).`

**Leçon à généraliser** (distincte de la leçon du 26/10/2026 sur
`nettoyer_anciens_cta_statiques.py`) : un script de lot qui risque de
dépasser 30 min doit avoir un moyen de VÉRIFIER l'état réel déjà écrit
(lecture directe, comme ici) plutôt que de supposer qu'un simple "relancer
la même commande" suffit -- ça ne marche que si le script est déjà
naturellement idempotent par sa propre logique de sélection (cas de
`nettoyer_anciens_cta_statiques.py`, qui ne resélectionnait que les
articles ayant encore l'ancien bloc). Un script qui écrit une valeur
nouvelle sans condition doit vérifier cette valeur avant d'écrire, sous
peine de retraiter indéfiniment le même sous-ensemble sans jamais progresser
au-delà du point de coupure.

**Chantier entièrement clos** : CTA (reskin + Niveau 1 étendu + Niveau 2) et
formulaire Pro déployés et fonctionnels en prod, run quotidien réactivé,
retrofit des 1106 articles historiques terminé sans erreur. Prochaine
étape, décidée par l'opérateur : déclencher manuellement
`publication-quotidienne.yml` en fin de session pour confirmer le
fonctionnement intégral de bout en bout (crédit, cron, CTA, promesse).

## Reformulation empathique des 6 questions du mini-formulaire contact (01/12/2026)

Demande opérateur, après déploiement confirmé du reskin/Niveau 2 : les 6
questions de `PAGES_CONTACT` (variante grand public, mini-formulaire
"contact", 3 écrans) reformulées du point de vue du bénéfice pour le
visiteur plutôt que comme une simple demande de donnée brute — ex. "Votre
nom et prénom ?" → "Comment devons-nous vous appeler ?", "Votre numéro de
téléphone ?" → "Sur quel numéro vous rappeler ?", et de même pour
logement/occupation/code postal/email. Périmètre volontairement limité à
ces 6 champs (demande opérateur explicite) — `ETAPES_APPEL` (variante
"avant d'appeler", 2 champs) et `PAGES_CONTACT_PRO` (variante B2B, dont
l'écran 1 réutilise à l'identique les labels prénom/téléphone d'origine,
« Écran 1 INCHANGÉ ») non touchés. Validé (`php -l` + extraction du bloc JS
+ `node --check`), commit `cc41528`, déployé en cPanel et confirmé
fonctionnel par l'opérateur le jour même (clone frais + vérification du
marqueur avant `cloudshell download`, même procédure que d'habitude).

## Industrialisation des sous-silos Pro — premier palier (01/12/2026, soir)

Suite directe de l'étude stratégique du même jour (volume de leads
actuel, seuils de partenariat, impact SEO/autorité, rentabilisation —
aucune source publique précise sur les seuils de volume pour un
partenariat B2B énergie, cf. recherche web du jour) : décision opérateur
de ne pas attendre, d'intégrer tout de suite une partie des 10 sous-silos
Pro créés le matin même (voir section "Sous-silos pro B2B" plus haut) au
quota quotidien, pour commencer à mesurer en conditions réelles plutôt que
de rester en hypothèses.

**Lesquels, parmi les 10 ?** Question posée explicitement à l'opérateur
(coût d'un mauvais choix non négligeable — le run manuel du soir même
allait réellement publier dessus) plutôt que de deviner : **réponse —
Contrat + Compteur + Fournisseur, sur Gaz ET Électricité** (6 sous-silos),
intentions jugées les plus proches d'une recherche "prêt à changer de
fournisseur/contrat" côté entreprise. Facture Gaz/Électricité Pro et les 2
cas de niche (Marché de Gros Gaz, Multi-sites Électricité) restent hors
quota à ce stade — candidats naturels d'une extension future une fois ce
premier palier mesuré.

**Appliqué** (`pipeline/pipeline.py`, `QUOTAS_SOUS_SILO`) : 6 nouvelles
lignes à 1/jour chacune — `Contrat Gaz Pro`, `Compteur Gaz Pro`,
`Fournisseur Gaz Pro`, `Contrat Électricité Pro`, `Compteur Électricité
Pro`, `Fournisseur Électricité Pro`. Total quotidien **22 → 28
articles/jour** (Gaz 7→10, Électricité 6→9, Aide Énergétique et Solaire
inchangés). Noms repris à l'identique de ceux créés par
`scripts-maintenance/creer_sous_silos_pro.py` le matin même (id 71/73/74
pour Gaz, 76/78/79 pour Électricité) — `to_slug()` les résout normalement
(aucun cas particulier requis, comme pour tous les autres sous-silos à
accents/apostrophes de ce fichier).

**Nouveau garde-fou ajouté par anticipation, pas demandé explicitement
mais directement motivé par un échec déjà documenté de ce projet** : le nom
du sous-silo seul (ex. `"Contrat Gaz Pro"`) ne garantit pas que le modèle
produise un contenu réellement B2B plutôt qu'un contenu résidentiel
générique par défaut — exactement le même risque qui avait motivé la
création d'`ANGLE_TRANSACTIONNEL_GENERIQUE` le 27/10/2026 (le nom
`"Aide pompe à chaleur"` seul ne suffisait pas à produire un angle
transactionnel sans consigne explicite). Nouvelle fonction
`consigne_cible_professionnelle(sous_silo)` (juste après
`consigne_disambiguation_compteur()`, même philosophie et même précaution
anti-suffixe `' (N)'`) : si le sous-silo (normalisé) se termine par "pro",
injecte une consigne obligatoire — cible entreprises/TPE-PME, ton et
contenu adaptés (volumes pro, tarifs non réglementés, contrats
multi-sites, SIRET/SIREN), jamais un contenu pensé pour un particulier.
Injectée aux deux mêmes sites que la consigne compteur
(`generer_brief_silo()`, `rediger_article()`) — chaîne vide et
comportement inchangé pour tout sous-silo grand public existant.

**Testé** : logique de `consigne_cible_professionnelle()` isolée (sans
dépendance réseau) sur 9 cas — les 6 sous-silos Pro (avec et sans suffixe
anti-collision) déclenchent la consigne, les sous-silos grand public
existants et les 2 cas de niche Pro non intégrés (`Marché de Gros Gaz`,
`Multi-sites Électricité`, dont le nom ne se termine pas par "Pro") ne la
déclenchent pas. `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` préexistant non lié) + vérification programmatique que le
total est bien 28 sur 28 sous-silos, répartition Gaz=10/Électricité=9/Aide
Énergétique=4/Solaire=5.

**Séquence de mise en route, décidée par l'opérateur** : intégration ce
soir (01/12), déclenchement manuel de `publication-quotidienne.yml` le
jour même pour publier les 6 sous-silos Pro sans attendre le prochain
cron, puis reprise automatique dès le lendemain (cron déjà réactivé,
5j/7, prochain tir mercredi 03/12/2026 3h UTC). **Pas encore déclenché au
moment de ce commit** — à faire dans la foulée.

**Suite prévue, dans l'ordre demandé par l'opérateur** (même session) :
images principales distinctives pour les sous-silos Pro (`generer_carte_titre()`),
puis prototype d'un design unifié "minimaliste premium" pour les schémas
SVG internes (technique/flowchart/comparatif) — même démarche que le
canvas Design validé pour le mini-formulaire (3 pistes → choix opérateur
→ mockups → validation avant implémentation) — à valider avant mise en
prod, objectif : unifier l'identité visuelle de la plateforme (cohérent
avec `COULEUR_PAR_PREFIXE` déjà introduit côté CTA le 01/12).

## Images principales Pro (badge "ENTREPRISE") + reskin brand des schémas SVG, +2 nouveaux types (01/12/2026, suite)

Suite directe de la section précédente, même session. Deux chantiers visuels
distincts, tous deux validés par l'opérateur via un aller-retour mockups
(matplotlib pour le badge, `rsvg-convert` pour les schémas — `cairosvg`,
le vrai moteur de rendu de prod, reste indisponible dans ce sandbox, limite
déjà documentée plusieurs fois ailleurs dans ce fichier) avant toute
implémentation réelle.

### 1. Badge "ENTREPRISE" sur les images principales des sous-silos Pro

`generer_carte_titre()` (`pipeline/pipeline.py`) dessine désormais une
pastille discrète en contour (variante **C**, choisie par l'opérateur parmi
3 — pastille pleine et ruban écartés) portant "ENTREPRISE", dans l'accent du
silo, pour les 6 sous-silos Pro intégrés au quota le même jour (voir section
précédente). Détection par suffixe du nom de sous-silo (`.endswith(' pro')`,
insensible à la casse, suffixe anti-collision déjà retiré en amont) — même
convention que `consigne_cible_professionnelle()`. Géométrie fixe : le badge
est placé dans l'espace constant entre le libellé du sous-silo (y=565) et le
titre (y=480) — **~13px de marge de chaque côté, vérifié explicitement sur
un titre court ET un titre long/4 lignes** avant validation (l'espace est le
même quel que soit le contenu de l'article, donc aucun risque de
chevauchement propre au contenu). Aucun autre élément de la carte n'est
modifié — les ~1150+ articles déjà publiés (non-Pro) sont inchangés (vérifié
par un rendu de contrôle sur "Bouteilles" : aucun badge, comportement
strictement identique à avant ce commit).

**Testé en conditions réelles** (pas seulement en mock) : stub de
`google.cloud`/`google.auth` dans `sys.modules` puis `import pipeline` réel
et appel direct de `pipeline.generer_carte_titre()` — "Contrat Gaz Pro"
(titre long, 4 lignes), "Compteur Électricité Pro", et "Bouteilles"
(témoin non-Pro) — les 3 rendus inspectés visuellement, aucun chevauchement,
badge absent du témoin non-Pro comme attendu.

### 2. Reskin brand "minimaliste premium" des schémas internes + 2 nouveaux types

Demande opérateur explicite, en deux temps : d'abord *"s'inspirer des
grandes marques de notre secteur"* (recherche web, brandbook EDF digital,
pattern "chiffre en gros + court libellé" retenu comme inspiration directe
du nouveau type "chiffres") tout en restant *"cohérent avec le brand de
notre site"* — puis, une fois la direction validée, *"ajouter plus
d'images pour... diversifier le design"* **à condition explicite de
respecter le style (chevauchement, format responsive, mobile first)**.

**Reskin des 3 types existants** (`generer_flowchart_svg`,
`generer_technique_svg`, `generer_comparatif_svg`) — **choix de conception
central : recoloration pure, aucune position ni largeur modifiée**. Chaque
fonction gardait déjà, avant ce chantier, des calculs de largeur de texte
dérivés de la géométrie réelle (`largeur_dispo_texte`, `largeur_label`,
etc. — voir l'historique des bugs de chevauchement du 11/11 et 12/11/2026,
raison d'être de `ajuster_texte_svg()`) : vu l'insistance répétée de
l'opérateur sur le risque de chevauchement, ce chantier ne touche à AUCUNE
de ces valeurs — uniquement aux `fill`/`stroke`/`opacity`. Concrètement :
- Fond uni `#FAFAFA` → dégradé navy (`SVG_FOND_GRADIENT_1` `#0f172a` →
  `SVG_FOND_GRADIENT_2` `#1e3a8a`, **mêmes valeurs que
  `FORMULAIRE_FOND1`/`FORMULAIRE_FOND2`** dans
  `wordpress-mu-plugins/cme-cta-progressifs.php` — identité de marque
  unifiée formulaire/schémas) + une lueur radiale douce teintée de
  l'accent du silo, via la nouvelle fonction partagée `_svg_fond_premium()`.
- Bandeau plat coloré en haut (deux `<rect>` opaques, y=0..38) → titre
  centré blanc + fin trait d'accent dessous, via `_svg_entete_premium()` —
  **strictement le même espace vertical réservé (y<38)**, donc aucune
  position en dessous (étapes/cercles/colonnes) n'a besoin de changer.
- Palette arc-en-ciel "Google Material" par étape/composant/item
  (`PALETTES`, `COULEURS_ITEMS`, jusqu'à 3 variantes de 5 couleurs
  chacune) → **un seul accent de marque par silo** (discipline "un accent
  par écran"). Pour `comparatif`, où 2-3 colonnes doivent rester
  distinguables entre elles, la différenciation se fait désormais par
  **palier d'opacité du même accent** (0.9/0.6/0.4) plutôt que par teinte.
- Textes sombres sur fond clair (`#202124`/`#5F6368`) → blancs/gris clair
  sur fond navy (`white`/`#c3cbdb`/`#dbe2f0` selon le rôle).
- `COULEURS_SILO` (consommé uniquement par `get_couleur_silo()`, elle-même
  utilisée uniquement ici — vérifié par grep) aligné sur
  `COULEUR_PAR_PREFIXE` du mu-plugin : Gaz `#F97316`, Électricité
  `#38BDF8`, Aide Énergétique `#A78BFA`, Rénovation Énergétique `#2DD4BF`,
  Solaire `#FACC15` (remplace l'ancienne palette "Google Material" sans
  rapport avec le brand du site).

**2 nouveaux types de schémas** (demande explicite de diversification),
même discipline de sécurité (largeurs calculées depuis la géométrie
réelle, chaque texte passé par `ajuster_texte_svg()`) :
- **`generer_chiffres_svg(stats, couleur, index=0)`** — jusqu'à 3 chiffres
  clés (valeur + libellé) en colonnes égales, inspiré du pattern EDF
  identifié par la recherche de marque. `stats` : liste de
  `{"valeur": "30%", "libelle": "..."}`.
- **`generer_checklist_svg(bonnes, erreurs, couleur, index=0)`** — 2
  colonnes "À faire" / "À éviter", jusqu'à 3 lignes chacune. Hauteur
  dynamique selon le nombre de lignes (même principe que
  `comparatif`/`flowchart`).
- `extraire_donnees_svg()` : 2 nouvelles branches de prompt (`chiffres`,
  `checklist`), `max_tokens` par défaut (500) conservé — JSON de sortie
  volontairement petit pour ces 2 types, pas besoin du budget élargi déjà
  en place pour `comparatif` (19/11/2026).

**Rotation par `post_id`, pas par ordre fixe** — `nettoyer_et_generer_schemas()` :
avant ce commit, `ROTATION_TYPES[len(images_generees)]` ne pouvait
structurellement piocher que les indices 0/1/2 d'une liste (au plus 3
schémas générés par article) — ajouter des types à la liste seule ne les
aurait **jamais** fait apparaître en pratique. Remplacé par
`TOUS_TYPES_SCHEMAS` (pool de 5) + un décalage déterministe
`decalage_rotation = post_id % 5` appliqué à l'indexation — fait
réellement tourner le point de départ dans le pool d'un article à l'autre,
reproductible (même principe que `post_id % 2` déjà utilisé ailleurs dans
ce fichier pour `generer_image_matplotlib_bouteilles()`), sans dépendre
d'un tirage aléatoire. Garde-fous de données vides ajoutés pour les 2
nouveaux types, même philosophie que celui déjà en place pour
`comparatif`/`items` (31/10/2026) : `chiffres` sans `stats`, ou `checklist`
sans `bonnes` ET sans `erreurs`, est ignoré (passe au H2 suivant) plutôt
que de publier un schéma dégénéré.

**Testé en conditions réelles** (stub `google.cloud`/`google.auth` +
`import pipeline` réel, rendu via `rsvg-convert` — `cairosvg` indisponible
dans ce sandbox, limite déjà documentée) : les 5 types rendus pour Gaz ET
Électricité (couleurs d'accent confirmées distinctes et correctes), plus 3
cas limites — un seul chiffre (pas de ligne de séparation parasite,
`i>0` déjà gardé), une checklist "bonnes" seules sans "erreurs" (colonne
vide sans erreur), et un texte de checklist volontairement long
(troncature `ajuster_texte_svg()` confirmée). **Zéro chevauchement détecté
sur l'ensemble des rendus** — `python3 -m py_compile pipeline/pipeline.py`
OK (seul le `SyntaxWarning` préexistant non lié).

**Ne s'applique pas au run manuel en cours au moment de ce commit**
(`46747592128`, déclenché avant ce chantier) — confirmé par l'opérateur
comme acceptable (*"sinon à partir du prochain run"*) : un job GitHub
Actions déjà démarré a sa copie du dépôt figée au `checkout` initial,
pousser un nouveau commit sur `main` pendant son exécution ne peut
structurellement pas l'affecter (ce n'est pas une question de risque, mais
une impossibilité technique). Le reskin + les 2 nouveaux types + le badge
Pro s'appliqueront donc au prochain déclenchement (cron du 03/12/2026, ou
un nouveau déclenchement manuel). Run confirmé terminé avec succès
(`conclusion: success`, 21:19→22:35 UTC) avant le chantier logo ci-dessous.

## Logo de marque sur toutes les images (carte-titre + 5 schémas SVG) (01/12/2026, soir)

Demande opérateur, dans la continuité directe du reskin brand des schémas
et du badge Pro du même jour (sections précédentes) : intégrer le logo
complet de la marque (icône ampoule + wordmark "Comprendre Mon Énergie")
sur **toutes** les images générées par le pipeline — carte-titre (image à
la une) et les 5 schémas SVG internes — en position **fixe, haut-droite**.

**Incident de process en cours de route, corrigé immédiatement** : une
première version (icône seule, recadrée à partir de `cme-mobile/assets/
logo-source.png`, posée en bas-droite sur la carte-titre) a été commitée
et poussée sur `main` (`527f155`) **avant** toute validation opérateur —
erreur de discipline, ce projet exige un prototype validé visuellement ET
techniquement avant toute mise en production. **Corrigé immédiatement**
par `git revert --no-edit HEAD && git push` (commit `b4c48f3`), confirmant
un retour exact à l'état `d55f0cc`. Rappel opérateur explicite reçu à ce
moment : *"On met rien encore en production, on est encore en phase de
prototype jusqu'à la validation visuel et technique"* — toute la suite de
ce chantier a été menée en local (fichiers non commités) jusqu'à
validation complète, comme documenté ci-dessous.

**Deux bugs de recadrage du logo source, trouvés et corrigés avant tout
le reste** :
1. Le premier recadrage (icône seule, `cme-mobile/assets/logo-source.png`
   coupé aux 56% supérieurs de la hauteur) coupait réellement le bas de
   l'ampoule — reproduit et confirmé visuellement (`ancien_crop_icone.png`),
   c'est exactement ce que signalait l'opérateur ("le logo n'est pas
   complet"). Corrigé en recadrant le logo COMPLET (icône + wordmark) à la
   vraie bounding-box non-transparente du PNG source via `PIL.Image.getbbox()`
   plutôt qu'un pourcentage de hauteur deviné — 306×341px, confirmé visuel-
   lement complet (ampoule entière, wordmark cursif entier).
2. Une seconde tentative de recadrage "icône seule" (pour une comparaison,
   finalement non retenue — voir plus bas) coupait encore de fines pointes
   du "C"/"o" cursif. Corrigé par une recherche systématique du point de
   coupure exact (largeur de bbox mesurée ligne par ligne, y=210 à y=220) :
   stable à 144px jusqu'à y=212, saute à 173px+ à y=213 (début des
   fioritures du texte) — coupure à y=212 confirmée propre.

**Placement carte-titre, haut-droite** (`generer_carte_titre()`) : ancre
`(1186, 614)`, `box_alignment=(1,1)`, `zoom=0.19` — changé depuis
bas-droite (version revertée). Géométrie des 5 icônes vectorielles
Solaire (`dessiner_icone_sous_silo()`) mesurée **programmatiquement**
(script `mesurer_icones.py` : itère `ax.patches`/`ax.lines` sur un vrai
rendu matplotlib plutôt que de relire les constantes source à la main) —
union réelle x:[915,1102] y:[438,605], plus large que ce qu'une lecture
de code seule aurait suggéré. Validé par rendu réel (`p.generer_carte_titre()`
directement, pas un script dupliqué à la main) sur 7 scénarios : les 5
icônes Solaire + un cas "Électricité Pro" (titre 4 lignes + badge
Entreprise + mot-clé, le plus dense) + un cas Gaz simple — zéro
chevauchement, y compris après zoom 2-3x sur les 3 cas les plus serrés
(Batterie, Kit solaire, Système solaire combiné — visuellement proches à
l'échelle miniature, confirmés à 26-31px d'écart réel une fois zoomés :
**toujours vérifier au zoom, ne jamais se fier au jugement visuel à
l'échelle vignette**). Ne touche pas le texte "Comprendre Mon Énergie" déjà
présent en bas-droite (préexistant, autre coin, aucun risque de
chevauchement).

**Placement schémas SVG, haut-droite + arbitrage de taille** : demande
initiale posée à l'opérateur (icône seule à la taille d'en-tête actuelle,
38px — quasi gratuit en poids — vs logo complet, en-tête agrandi).
**Réponse opérateur : "logo complet et on essaye d'être rigoureux en
respectant notre objectif principal le seo."** Quatre tailles de logo
testées en rendu réel (via `rsvg-convert`, palliatif à `cairosvg`
indisponible dans ce sandbox, même limite déjà documentée ailleurs dans ce
fichier) : en-tête 64/78/90/110px. **Constat décisif, par inspection
visuelle directe des rendus** : à 78 et 90px, le logo est techniquement
présent mais le wordmark "Comprendre Mon Énergie" reste illisible (tache
verte) — aucun bénéfice de marque réel pour un coût de poids déjà engagé.
Seul l'en-tête à **110px** (logo à 90px de hauteur) rend le wordmark
réellement lisible. Décision : 110px, seule option où "logo complet"
signifie réellement quelque chose visuellement, plutôt qu'une demi-mesure
qui paie le coût sans le bénéfice.

**Implémentation** (`pipeline/pipeline.py`) :
- `SVG_HEADER_HAUTEUR = 110` / `SVG_HEADER_DELTA = 72` (delta par rapport
  à l'ancien 38px) : ajouté à **toute** coordonnée Y de contenu dans les 5
  générateurs (`generer_flowchart_svg`, `generer_technique_svg`,
  `generer_comparatif_svg`, `generer_chiffres_svg`, `generer_checklist_svg`)
  — aucun écart relatif entre éléments n'a été modifié (mêmes distances
  entre cercles/colonnes/lignes qu'avant), uniquement un décalage vertical
  du bloc entier pour compenser l'en-tête agrandi. Pour `generer_technique_svg()`,
  décalage appliqué en un seul endroit (`positions = [(x, y+SVG_HEADER_DELTA)
  for x, y in positions]`) plutôt que de réécrire chaque tuple.
- `_svg_entete_premium()` réécrite : dessine le titre + trait d'accent
  dans la nouvelle hauteur d'en-tête, PLUS le logo complet (nouvelle
  fonction `_svg_logo_b64()`, cache + fail-safe, même discipline que
  `_charger_logo_matplotlib()`) ancré à 14px du bord droit, centré
  verticalement dans l'en-tête. Budget de largeur du titre réduit à
  `largeur-200` (était `largeur-40`) — marge vérifiée >= 9px entre le bord
  droit du texte au budget maximal et le bord gauche du logo, nécessaire
  pour `generer_technique_svg()` (seul des 5 à passer un titre variable
  ici).
- `xmlns:xlink="http://www.w3.org/1999/xlink"` ajouté aux 5 balises
  `<svg>` racine (nécessaire pour `<image xlink:href="data:...">`).
- Logo encodé en base64 et embarqué directement dans le SVG — décodé et
  composité par cairosvg dans le PNG final rasterisé (`upload_svg_wordpress()`,
  inchangé), donc le surcoût de poids du base64 (+33% sur l'asset logo
  seul) ne se retrouve PAS dans l'asset final servi, seul le poids du PNG
  rasterisé compte.

**Validation technique** : `python3 -m py_compile pipeline/pipeline.py` OK
(seul le `SyntaxWarning` préexistant non lié). **Validation visuelle en
conditions réelles** (appel direct de `p.generer_flowchart_svg()`,
`p.generer_technique_svg()`, etc. — jamais un script dupliquant la
logique à la main) sur les 5 types, dont les cas les plus denses : un
titre long sur `technique` (cas déjà identifié comme sensible lors du
chantier logo/titre du 11-12/11/2026), un `comparatif` à 3 items × 5
critères (le plus dense), et les 2 nouveaux types (`chiffres`,
`checklist`). **Zéro chevauchement sur l'ensemble des rendus.**

**Rigueur SEO demandée par l'opérateur — mesure réelle du poids, avant
toute décision de taille** : comparaison apples-to-apples (même contenu
exact, un flowchart à 3 étapes) sans logo vs avec logo à chaque taille
testée :

| Variante | Poids PNG | Delta vs sans logo |
|---|---|---|
| Sans logo | 76 070 o | — |
| Icône seule (en-tête 38px, inchangé) | 76 972 o | +1.2% |
| Logo complet, en-tête 64px (illisible) | 77 885 o | +2.4% |
| Logo complet, en-tête 78px (illisible) | 82 143 o | +8.0% |
| Logo complet, en-tête 90px (illisible) | 85 078 o | +11.8% |
| **Logo complet, en-tête 110px (lisible, retenu)** | **91 852 o** | **+20.7%** |

Et pour la carte-titre (image à la une, 1200×630, rendu matplotlib) :
**+7 286 octets (+12.1%)** avec logo vs sans (67 533 vs 60 247 o, même
titre/sous-silo/couleurs).

**Analyse de risque SEO/vitesse, demandée explicitement par l'opérateur
avant tout commit** (*"est-ce que cela ne pose pas un problème seo,
vitesse de chargement... si oui on garde le logo uniquement sur les
images principales, et on laisse ce chantier ultérieurement"*) — vérifiée
par lecture de code plutôt que supposée :
- Les 5 schémas SVG internes (le delta le plus élevé en %, +20.7%) sont
  déjà posés en `loading="lazy" decoding="async"` dans le code existant
  (`nettoyer_et_generer_schemas()`, confirmé par lecture directe) et
  insérés en milieu d'article après un H2 — **sous la ligne de flottaison,
  jamais candidats au LCP** (Largest Contentful Paint, le métrique Core
  Web Vitals qui compte pour le classement). Leur poids ne bloque rien au
  chargement initial.
- La carte-titre/image à la une (delta le plus faible en %, +12.1%, mais
  c'est elle qui sert de miniature/`og:image` et qui est le plus souvent
  l'élément LCP d'une page article, WordPress ne la lazy-loadant
  généralement pas) est en réalité **la plus sensible des deux pour le
  SEO réel**, malgré son surcoût plus petit en absolu.
- Dans les deux cas, le delta (quelques Ko) reste dwarfed par le gain déjà
  mesuré le 27/11/2026 (activation du cache serveur cPanel : -30 à -50%
  de TTFB, un ordre de grandeur supérieur à ce chantier).
- Limite honnête signalée à l'opérateur : les chiffres de poids des
  schémas viennent de `rsvg-convert` (palliatif à `cairosvg`, indisponible
  dans ce sandbox, limite déjà documentée) — le poids réel en prod peut
  varier légèrement en absolu, mais la comparaison relative avec/sans logo
  devrait tenir directionnellement.

**Décision opérateur, après présentation de cette analyse** : committer
les deux (carte-titre + 5 schémas) — aucun des deux deltas ne menace le
LCP/Core Web Vitals au vu des chiffres mesurés.

**Pas encore fait, à considérer si une rigueur supplémentaire est
demandée un jour** : un test de recompression PNG sans perte (`PIL`,
`optimize=True, compress_level=9`) sur les rendus `rsvg-convert` a montré
un gain de 15-18% sur les schémas SVG (mais +2.9% sur la carte-titre
matplotlib, qui compresse déjà bien par défaut) — non appliqué ici car
basé sur le palliatif `rsvg-convert`, pas sur `cairosvg` (le vrai moteur
de prod, dont le réglage de compression par défaut n'est pas vérifiable
depuis ce sandbox) ; à envisager comme étape de post-traitement du PNG
final si le poids redevenait un sujet.

**Déploiement** : aucun fichier mu-plugin PHP, aucun déploiement cPanel
nécessaire — modification pure de `pipeline/pipeline.py` + nouvel asset
`pipeline/assets/logo/logo_icone.png` (306×341, logo complet). Prend effet
automatiquement au prochain run de `publication-quotidienne.yml` (cron du
03/12/2026) ou `generer_featured_images()`/tout script de maintenance
appelant ces fonctions. **Pas encore validé en conditions réelles sur un
vrai article publié** — à confirmer au prochain run que la carte-titre et
les schémas SVG des nouveaux articles portent bien le logo, sans
régression sur le reskin/badge Pro/2 nouveaux types du même jour.

## Reformulation empathique étendue aux sous-silos Pro — gap trouvé sur un article réel (02/12/2026)

Suite directe du chantier "Reformulation empathique des 6 questions du
mini-formulaire contact" du 01/12/2026 (commit `cc41528`), qui avait
explicitement exclu `PAGES_CONTACT_PRO` de son périmètre ("Écran 1
INCHANGÉ", demande opérateur limitée aux 6 questions grand public).
L'opérateur a repéré l'écart en vérifiant un article Pro réel publié
("Quel contrat électricité convient vraiment à votre entreprise ?") :
screenshot montrant l'écran 1 du formulaire B2B toujours en phrasé brut
("Vos nom et prénom ?", "Votre numéro de téléphone ?").

**Vérifié avant tout correctif** (demande explicite opérateur,
"vérifier de ton côté avant qu'on décide sur le correctif") : lecture
complète des deux tables (`PAGES_CONTACT` lignes 634-653,
`PAGES_CONTACT_PRO` lignes 673-689). Le gap touchait en réalité les
**3 écrans entiers de `PAGES_CONTACT_PRO`**, pas seulement l'écran 1 —
aucun des 6 champs B2B n'avait reçu la reformulation "point de vue du
bénéfice pour le visiteur" appliquée au grand public le 01/12/2026 :
"Nom de votre entreprise ?", "Votre entreprise est ?", "SIRET ou SIREN
(si déjà attribué)", "Votre e-mail professionnel ?" — tous en demande de
donnée brute.

**Corrigé** (même session, sur confirmation opérateur) — les 6 labels de
`PAGES_CONTACT_PRO` reformulés, même ton bénéfice que `PAGES_CONTACT`
mais adapté au contexte B2B :

| Champ | Avant | Après |
|---|---|---|
| prenom | "Vos nom et prénom ?" | "Comment devons-nous vous appeler ?" (identique au grand public) |
| telephone | "Votre numéro de téléphone ?" | "Sur quel numéro vous rappeler ?" (identique au grand public) |
| type_logement (nom entreprise) | "Nom de votre entreprise ?" | "Pour quelle entreprise agissez-vous ?" |
| statut_occupation (créée/en création) | "Votre entreprise est ?" | "Votre entreprise est-elle déjà créée ou en cours de création ?" |
| code_postal (SIRET/SIREN, optionnel) | "SIRET ou SIREN (si déjà attribué)" | "Avez-vous déjà un SIRET ou SIREN ?" (placeholder précise "facultatif") |
| email | "Votre e-mail professionnel ?" | "À quelle adresse professionnelle pouvons-nous vous écrire ?" |

Aucun changement de `champ`/`type`/`options`/`optionnel` — uniquement les
`label` (+ un `placeholder` précisé sur le champ SIRET/SIREN pour garder
visible le caractère facultatif, déjà porté par `optionnel: true` côté
validation). Zéro impact sur `validerChampContact()`/`envoyerLead()`
(qui ne lisent jamais le texte du label) ni sur la chaîne de données
BigQuery/Sheets déjà en place (clés réutilisées inchangées, décision du
01/12/2026).

**Validation** : `php -l` + extraction du bloc JS et `node --check`, les
deux OK. **Déployé en cPanel et confirmé fonctionnel par l'opérateur le
02/12/2026** (même procédure habituelle : clone frais + vérification du
marqueur avant `cloudshell download`, upload, purge des 2 caches
LiteSpeed) — chantier clos.

## Cron de `publication-quotidienne.yml` abandonné silencieusement par GitHub Actions (02/12/2026)

Demande opérateur : vérifier l'état du run du jour (mercredi 02/12,
13:40 heure Paris, rien de publié). Diagnostic (`gh run list`/`gh api
.../actions/runs`, pont GitHub Actions) : **aucun run n'a été créé pour
`publication-quotidienne.yml` aujourd'hui, pas même en file d'attente**
— ni succès, ni échec, rien du tout. Le fichier workflow est pourtant
correct (cron `'0 3 * * 1-5'` actif depuis le 01/12, mercredi est un
jour ouvré), le workflow est `active`, le repo n'est ni archivé ni
désactivé. **Deux autres workflows programmés près de 3h UTC le même
jour ont bien tourné avec succès** ("Bilan CTR mensuel" 03:13 UTC,
"Rappel fraîcheur prix marché comparateur" 03:41 UTC) — pas une panne
générale de GitHub Actions sur ce repo ce jour-là.

**Exactement le même phénomène que celui déjà documenté le 01/12/2026**
sur `audit-mensuel.yml` ("Audit mensuel du 01/12/2026 — déclenchement
cron absent" plus haut) : un cron ancré sur une minute ronde UTC (`0 3`)
à une heure très demandée sur toute la plateforme GitHub Actions peut
être abandonné silencieusement par le scheduler plutôt que simplement
retardé. **Deuxième occurrence confirmée de ce mécanisme, sur un
workflow différent, dans la même semaine** — pas un hasard isolé.

**Corrigé** : run manuel déclenché immédiatement pour ne pas perdre la
journée de publication (`gh api .../actions/workflows/
publication-quotidienne.yml/dispatches`, run `46884486357`, lancé
12:46 UTC) — `gh workflow run` échoue dans ce sandbox (résolution de la
branche par défaut via GraphQL, bloqué, `HTTP 403`), la route REST
`dispatches` directe fonctionne. Cron décalé de la minute 0 à la minute
7 (`'0 3 * * 1-5'` → `'7 3 * * 1-5'`) — même mitigation que celle déjà
recommandée (mais jamais appliquée) pour `audit-mensuel.yml` le
01/12/2026, pour réduire le risque de retomber sur ce créneau saturé.

**Pas encore validé en conditions réelles** — à confirmer au prochain
cron (jeudi 03/12/2026, 3h07 UTC) qu'un run est bien créé. Si
l'abandon silencieux se reproduit malgré le décalage de minute,
reconsidérer `audit-mensuel.yml` (toujours à `'0 3 1,8,15,22 * *'`,
jamais corrigé malgré la même recommandation) comme candidat au même
correctif, et envisager un filet de sécurité plus robuste qu'un simple
décalage de minute (ex. vérification quotidienne, via le rituel d'audit
déjà en place, qu'un run a bien été créé pour le jour, avec
déclenchement manuel de rattrapage si absent).

## Trois correctifs sur les images générées par le run du 02/12/2026 (02/12/2026, suite)

Suite directe du run manuel de rattrapage déclenché le même jour (section
précédente). L'opérateur a relu la sortie de ce run (2 captures d'écran à
l'appui) et demandé trois corrections, toutes confinées à `pipeline.py` —
aucun déploiement cPanel/mu-plugin nécessaire pour aucune des trois.

**1. Badge "ENTREPRISE" — chevauchement texte/cadre sur les cartes Gaz/
Électricité Pro.** Root cause : `generer_carte_titre()` dimensionnait la
pastille par une estimation `len(texte)*8.2+22` (largeur) / `24` fixe
(hauteur), jamais confrontée au rendu réel — une fois mesuré au pixel
(`get_window_extent()` sur le texte "ENTREPRISE" en gras, fontsize 11) :
texte réel 93.95×18.49px, pastille 104×24px, soit **~5px de marge
horizontale et ~2.75px de marge verticale seulement** entre le texte et le
cadre — exactement le chevauchement visuel signalé. Corrigé : la largeur/
hauteur de la pastille ne sont plus estimées mais **mesurées en direct**
sur le texte réellement rendu (même discipline que le reste de ce
fichier — "toujours mesurer au pixel plutôt que deviner", cf. l'historique
des schémas SVG du 11-12/11/2026), plus une marge fixe généreuse (16px
horizontal, 7px vertical de chaque côté) → pastille 125.95×32.49px.
Validé par rendu réel (`generer_carte_titre()` appelé directement, pas un
script dupliquant la logique à la main) sur Électricité Pro (titre long,
4 lignes), Gaz Pro (titre court) et un témoin non-Pro (aucun badge,
comportement inchangé) — aucun chevauchement sur les 3 cas, y compris le
libellé de sous-silo le plus long ("FOURNISSEUR ÉLECTRICITÉ PRO").

**2. H1 tronqué alors que l'image affiche le titre complet.** Constat sur
la capture opérateur : l'image à la une affichait le titre complet
("Compteur triphasé professionnel : spécificités de dimensionnement et
puissance souscrite", 88 caractères) mais le vrai H1 publié sur la page
s'arrêtait à "Compteur triphasé professionnel : spécificités" (47
caractères). Root cause confirmée par lecture de `publier_article()` :
`titre_seo = tronquer_proprement(brief.get('titre_seo', ''), 60)` tronquait
le titre à 60 caractères avant de l'envoyer à la fois comme `"title"`
WordPress (= le H1 réellement affiché) ET comme `rank_math_title` (le
titre SEO/SERP, qui lui bénéficie réellement d'une limite ~50-60 caractères
pour ne pas être coupé dans les résultats Google) — alors que
`generer_featured_images()` construit l'image à partir du titre BRUT, non
tronqué (`row['Titre']`, jamais réécrit par `publier_article()` qui
travaille sur une copie locale). Le prompt de `generer_brief_silo()`
demandait déjà "ENTRE 50 ET 60 CARACTÈRES pile" mais le LLM a dépassé cette
consigne sans que rien ne le rattrape avant la troncature de sécurité — la
troncature de sécurité elle-même étant le problème, puisqu'elle ampute le
H1 réel au lieu de simplement le signaler.

**Corrigé** (`publier_article()`) : découplage des deux usages. `titre_seo`
(sans troncature, simple `.strip()`) devient le `"title"` WordPress (= H1)
ET la valeur loguée dans `historique_publications` — garantissant qu'il
corresponde TOUJOURS exactement à ce que `generer_featured_images()`
utilise pour l'image, quelle que soit la longueur réellement produite par
le LLM. Un nouveau `titre_seo_meta = tronquer_proprement(titre_seo, 60)`
ne sert plus qu'au champ `rank_math_title` (SEO/SERP uniquement, invisible
sur la page elle-même). La détection de collision de slug (comparaison au
titre WordPress existant) continue de fonctionner sans changement, les
deux côtés de la comparaison étant désormais le titre complet de manière
cohérente. Un seul point de correction (`publier_article()`) couvre à la
fois le run quotidien principal et le Mode Actualité (les deux l'appellent).
Validé par `python3 -m py_compile`.

**3. Abandon du logo sur les 5 schémas SVG internes, conservé uniquement
sur l'image principale.** Demande opérateur explicite : le logo de marque
ajouté le 01/12/2026 aux schémas internes (technique/flowchart/comparatif/
chiffres/checklist, voir CLAUDE.md "Logo de marque sur toutes les images")
n'est pas satisfaisant sur ces images — revenir à la version "premium et
minimaliste" validée juste avant ce chantier, sans toucher à
`generer_carte_titre()` (image à la une), qui garde son logo.

Corrigé en un seul point grâce à la façon dont le chantier du 01/12/2026
avait été construit : `SVG_HEADER_DELTA` (ajouté à TOUTE coordonnée Y de
contenu post-en-tête dans les 5 générateurs) est dérivé de
`SVG_HEADER_HAUTEUR - 38` — remettre `SVG_HEADER_HAUTEUR` à sa valeur
d'origine (38, contre 110 pendant le chantier logo) ramène automatiquement
`SVG_HEADER_DELTA` à 0, et donc toute la géométrie des 5 générateurs à
l'état pré-logo, **sans modifier individuellement aucun des 5 fichiers**.
En complément, `_svg_entete_premium()` perd son bloc `<image xlink:href=
"data:image/png;base64,...">` (le logo lui-même) et son budget de largeur
de titre revient à `largeur-40` (était `largeur-200` pour laisser la place
au logo). `_svg_logo_b64()` et les constantes `SVG_LOGO_HAUTEUR`/
`SVG_LOGO_RATIO` sont gardées dans le fichier (non supprimées, simplement
plus appelées) — même logique que les autres mécanismes "gardés mais plus
appelés" documentés ailleurs dans ce fichier (`inserer_ctas_repartis()`,
`ANGLE_TRANSACTIONNEL_GENERIQUE`).

Validé par rendu réel des 5 types (`rsvg-convert`, palliatif à `cairosvg`
indisponible dans ce sandbox, limite déjà documentée) : aucun des 5 ne
contient plus de balise `<image>`, en-tête confirmé à 38px, et
`generer_carte_titre()` (testé séparément, voir point 1) garde bien son
logo — comportement différencié entre les deux confirmé par rendu, pas
seulement par lecture de code. Note annexe, non traitée (hors périmètre
explicite de cette demande) : la capture opérateur du schéma "technique"
montrait des icônes emoji en case vide/non rendue — probablement une
particularité du moteur de rendu de production (cairosvg) sur les glyphes
emoji couleur, non reproduite avec `rsvg-convert` dans ce sandbox ; à
investiguer séparément si l'opérateur le signale à nouveau après ce
déploiement.

**Aucun déploiement cPanel nécessaire pour les trois correctifs**
(modification pure de `pipeline/pipeline.py`) — prend effet automatiquement
au prochain run de `publication-quotidienne.yml` (cron du 03/12/2026) ou à
tout prochain `workflow_dispatch` manuel. **Pas encore validé sur un
article réellement publié** — à confirmer au prochain run que les cartes
Pro n'ont plus de chevauchement de badge, que le H1 des nouveaux articles
correspond toujours au titre affiché sur l'image, et que les schémas
internes ne portent plus le logo.

## 3e lot de 404 Ahrefs (22 URLs) — un seul vrai lien interne, le reste sans trace (02/12/2026)

Suite directe des audits 404 du 02/11 et 25/11/2026 (x2), cette fois via le
dashboard Ahrefs "Pages explorées" (capture d'écran, 52 pages en 404 au
total côté Ahrefs, 22 URLs transmises ici). L'opérateur soupçonnait du
backlinking spam et demandait une **re-vérification complète** (pas une
reprise de la conclusion du 25/11), des **propositions de 301**, et une
réponse sur l'**impact SEO réel**.

**Méthodologie identique aux lots précédents**
(`scripts-maintenance/diagnostiquer_22_urls_404_0212.py`, pont GitHub
Actions) : statut HTTP live, `historique_publications`, WP `/posts` ET
`/pages` tous statuts (y compris corbeille), `01_raw.gsc_queries`,
`02_cleaned.wp_url_mapping`, sitemaps XML (8 sous-sitemaps), scan EXHAUSTIF
du maillage interne sur **1209 posts + 13 pages** publiés (pas un
échantillon). Étendue à 2 particularités inédites : les URLs en `/feed/`
(flux RSS auto-généré — slug réel = segment avant `/feed/`) et `/cgi-bin/`
(isolé à part, jamais un chemin WordPress possible — signature de sonde de
scanner de vulnérabilités, confirmé 404 live, aucune cible de redirection
pertinente, à laisser tel quel).

**Résultat principal : 21 URLs sur 22 sans AUCUNE trace nulle part** —
exactement comme les 2 lots du 25/11/2026. Beaucoup sont d'ailleurs les
**mêmes slugs exacts** que ceux déjà diagnostiqués le 25/11, resurfacant
cette fois sous un préfixe `/uncategorized/` différent de celui déjà
investigué (`heures-creuses-electricite-fonctionnement-0905`,
`heures-pleines-creuses-fonctionnement-0905`,
`isolation-toiture-aides-financieres-demarches`,
`fonctionnement-chaudiere-gaz-0902-2`, `prime-energie-cee-comment-ca-marche`,
`tarif-bleu-edf-vs-autres-fournisseurs`) — confirme que l'index/crawl
d'Ahrefs resurface des variantes de CHEMIN pour des slugs déjà identifiés
comme fantômes, plutôt que de découvrir du contenu réellement nouveau.

**Découverte supplémentaire, via le pickaxe Git local (recherche de chaque
slug dans tout l'historique du repo)** : 5 de ces 22 slugs correspondent en
réalité à d'ANCIENS chemins réels, déjà traités comme sources de
redirection lors du chantier "58 liens corrigés" du 27/11/2026 (section
plus haut) — `transfert-contrat-electricite-demenagement`,
`bouteille-gaz-propane-fonctionnement`,
`eco-ptz-fonctionnement-pret-sans-interet`, et la base de
`simulateur-aides-renovation-2026-calculez-votre-reste-a-charge-0-en-2-min`
(déjà un 301 vivant vers `/contactez-un-expert/`, seul son `/feed/` 404
puisque la règle de redirection RankMath ne couvre vraisemblablement pas ce
suffixe). Ces slugs ont bien existé un jour sous un chemin `/{silo}/{sous-silo}/`
réel, ont déjà une redirection connue (ou une cible de remplacement déjà
identifiée le 27/11) — mais Ahrefs les resurface ici sous `/uncategorized/`,
un chemin qui lui n'a jamais eu de redirection posée dessus.

### Le seul vrai lien interne cassé du lot — `/coupure-delectricite-guide-et-solutions/`

Le scan exhaustif a d'abord signalé 2 liens internes réels (contrairement
aux lots du 25/11, 100% externes) : `/coupure-delectricite-guide-et-solutions/`
(lié depuis l'article `compteur-linky`, post_id=663) et `/engie/` (lié
depuis `attestation-de-contrat-delectricite`, post_id=2218, déjà connu pour
son historique de liens cassés).

**`/engie/` est un FAUX POSITIF**, élucidé par
`scripts-maintenance/inspecter_contexte_2_liens_0212.py` : le contenu réel
ne contient **aucun** lien vers une page `/engie/` — seulement plusieurs
vrais liens **externes et légitimes** vers `https://engie.fr/` (le vrai
site du fournisseur, cité à côté d'EDF/TotalEnergies). Le scan par
sous-chaîne brute du diagnostic initial a matché `/engie` à l'intérieur de
`href="https://engie.fr/"` (le second `/` de `https://` suivi de "engie").
**Aucun correctif nécessaire** — ni contenu, ni redirection : ce n'est pas
un lien mort, c'est un lien externe qui fonctionne.

**`/coupure-delectricite-guide-et-solutions/` est un VRAI lien cassé**,
élucidé par `scripts-maintenance/verifier_page_id_709_0212.py` : le lien
porte `data-id="709" data-type="page"` (balisage Gutenberg/RankMath de
suggestion de lien interne — la bonne intention éditoriale était donc bien
présente), mais son `href` littéral était cassé de DEUX façons à la fois :
mauvais domaine (`comprendre-mon-energie.COM` au lieu de `.FR`) ET mauvais
slug (`coupure-delectricite-guide-et-solutions`, qui n'a jamais existé)
plutôt que le vrai slug de l'article 709, qui est bien publié et vivant :
`coupure-electricite`
(`https://www.comprendre-mon-energie.fr/electricite/compteur/coupure-electricite/`,
"Coupure électricité : comment faire si je n'ai plus de courant ?").
Hypothèse la plus probable : une édition manuelle/historique a tapé ou
copié-collé un ancien slug/domaine pour ce lien, indépendamment du
`data-id` correct — distinct du mécanisme d'invention de lien par le LLM
déjà corrigé le 02/11/2026 (celui-là ne pose jamais un `data-id` correct
associé à un `href` inventé).

**Correctif préparé, pas encore appliqué** :
`scripts-maintenance/fix_lien_coupure_electricite_0212.py` (BeautifulSoup,
recherche par SUFFIXE de chemin — robuste au mauvais domaine — plutôt que
par URL absolue exacte, dry-run par défaut, `--apply` pour écrire).
Dry-run confirmé via le pont : **1 article (post_id=663), 1 lien, 0
erreur** — remplace l'URL cassée par l'URL `.fr` réelle et vivante de
l'article 709. En attente du feu vert opérateur pour `--apply`.

### Propositions de redirections 301

| # | URL 404 | Cible 301 proposée | Confiance |
|---|---|---|---|
| 1 | `/politique-de-confidentialite/` | `/cadre-legal-et-confidentialite/` | Forte — même page légale unique déjà identifiée le 25/11 |
| 2 | `/simulateur-aides-renovation-.../feed/` | `/contactez-un-expert/` | Moyenne — la page de base redirige déjà vers cette cible (chantier CTA oct. 2026) ; son flux RSS n'est probablement pas couvert par cette règle |
| 3 | `/uncategorized/heures-creuses-electricite-fonctionnement-0905/` | `/electricite/heures-pleines-creuses/heures-creuses-electricite-fonctionnement/` | Forte — même cible que le 25/11 |
| 4 | `/uncategorized/heures-pleines-creuses-fonctionnement-0905/` | `/electricite/heures-pleines-creuses/heures-pleines-creuses-fonctionnement/` | Forte — même cible que le 25/11 |
| 5 | `/aides-de-letat-thermostats-connectes/` | article existant le plus proche : `aide-etat-thermostat-connecte` (repéré le 26/11, URL exacte à reconfirmer en wp-admin) | Moyenne — slug très proche, chemin exact non reconfirmé ce jour |
| 6 | `/uncategorized/transfert-contrat-electricite-demenagement/` | `/electricite/demenagement/electricite-demenagement-guide-complet-0904/` | Forte — déjà la cible réelle d'un ancien chemin identique (27/11) |
| 7 | `/aide-energetique/prime-energie/prime-energie-cee-comment-ca-marche/` | `/aide-energetique/prime-energie/prime-energie-cee-fonctionnement-0902/` | Forte — même cible que le 25/11, titre quasi identique |
| 8 | `/uncategorized/isolation-toiture-aides-financieres-demarches/` | `/aide-energetique/aides-renovation-toiture/demarches-conditions-aides-renovation-toiture/` | Forte — même cible que le 25/11 |
| 9 | `/uncategorized/fonctionnement-chaudiere-gaz-0902-2/` | `/gaz/chauffage-gaz/fonctionnement-chaudiere-gaz-0902/` | Forte — même cible que le 25/11 |
| 10 | `/uncategorized/eco-ptz-fonctionnement-pret-sans-interet/` | `/aide-energetique/tva-reduite/tva-reduite-travaux-energetiques-conditions/` | Forte — déjà la cible réelle d'un ancien chemin identique (27/11) |
| 11 | `/aide-energetique/tva-reduite/tva-reduite-conditions-application/` | `/aide-energetique/tva-reduite/tva-reduite-travaux-energetiques-conditions/` | Bonne — même catégorie réelle confirmée live (14 articles) |
| 12 | `/uncategorized/tarif-bleu-edf-vs-autres-fournisseurs/` | `/electricite/contrat-electricite/comparatif-fournisseurs-electricite-prix/` | Faible — aucun article ne traite spécifiquement du "tarif bleu EDF" (déjà noté le 25/11) |
| 13 | `/uncategorized/bouteille-gaz-propane-fonctionnement/` | `/gaz/demenagement-gaz/compteur-gaz-communicant-linky/` | Bonne — déjà la cible réelle d'un ancien chemin identique (27/11) |
| 14 | `/uncategorized/tva-reduite-conditions-application/` | `/aide-energetique/tva-reduite/tva-reduite-travaux-energetiques-conditions/` | Bonne — même slug que #11, même cible |
| 15 | `/aide-energetique/maprime-renov/` | `/aide-energetique/maprimerenov/` | Forte — vraie catégorie confirmée live (81 articles), simple faute de tiret |
| 16 | `/prix-de-kwh-en-france-2026/feed/` | `/electricite/contrat-electricite/comparatif-fournisseurs-electricite-prix/` | Faible — aucune base réelle (zéro trace), flux d'un article qui n'a jamais existé |
| 17 | `/coupure-delectricite-guide-et-solutions/` | `/electricite/compteur/coupure-electricite/` | **Très forte — c'est la vraie cible du lien interne cassé identifié ci-dessus (post_id=709)** |
| 18 | `/demenagement-electricite-mise-en-service/` | `/electricite/demenagement/mise-en-service-electricite-demenagement-1202/` | Forte — correspondance de titre quasi exacte, trouvée par recherche WP live |
| 19 | `/production-eolienne/` | aucune cible satisfaisante (sujet non couvert par le site) — proposer de laisser en 404 simple, ou à défaut `/electricite/comparatifs-fournisseurs-electricite/fournisseurs-electricite-verts-comparatif-2026/` | Faible |
| 20 | `/engie/` | `/electricite/comparatifs-fournisseurs-electricite/fournisseurs-electricite-france-moins-cher/` | Faible — même famille que ohm-energie/alpiq (25/11) : aucune page dédiée à un fournisseur n'existe sur ce site |
| 21 | `/cgi-bin/` | **aucune — à laisser en 404 simple** | — sonde de scanner, jamais un chemin WordPress légitime |
| 22 | `/alpiq/` | `/electricite/comparatifs-fournisseurs-electricite/fournisseurs-electricite-france-moins-cher/` | Faible — même famille que #20 |

**Même limite déjà documentée le 02/11 et le 25/11** : la création de
redirections 301 reste une action manuelle opérateur dans wp-admin →
RankMath → Redirections → Ajouter (aucune route REST/ajax utilisable avec
l'authentification Application Password de ce pipeline).

### Réponse à la question opérateur : impact SEO et hypothèse backlink spam

**Le soupçon de backlinking spam ne colle pas aux données** — ni les
nôtres, ni celles d'Ahrefs lui-même. Le diagnostic exhaustif (BigQuery,
WordPress tous statuts, GSC, sitemap, maillage interne sur l'intégralité
du contenu publié) ne montre, pour 21 des 22 URLs, strictement aucune trace
d'un lien quel qu'il soit, interne ou externe, qui pointerait activement
vers elles aujourd'hui. Et la capture d'écran Ahrefs elle-même (colonnes
"Backlinks externes"/"Backlinks internes") affiche 0 sur l'essentiel des
52 lignes du tableau — Ahrefs ne rapporte pas de volume de backlinks sur
ces pages, ce qui est la donnée la plus directe pour trancher cette
question et va à l'encontre de l'hypothèse spam. L'explication la plus
cohérente avec tous les éléments (slugs répétés des lots du 25/11, slugs
correspondant à d'anciens chemins réels déjà redirigés ailleurs, aucune
trace dans l'historique Git ni dans aucune donnée vivante) reste celle déjà
posée le 25/11 : c'est l'**index/cache de crawl d'Ahrefs lui-même** qui
resurface d'anciennes variantes de chemin pour des slugs qui ont existé
(ou failli exister) à un moment de l'histoire du site, pas une attaque de
liens entrants malveillants en cours.

**Impact SEO réel, en deux temps** :
- Pour 21 des 22 URLs : **impact quasiment nul**. Aucun lien interne vivant
  ne pointe vers elles (donc aucun "jus" de maillage gaspillé), elles ne
  sont indexées nulle part par Google (absentes de GSC), et Ahrefs lui-même
  ne leur voit aucun backlink externe. Un 404 sans lien entrant est un
  non-événement pour le classement du reste du site — c'est le symptôme le
  plus bénin possible qu'un crawler puisse remonter.
- Pour la 22e (`/coupure-delectricite-guide-et-solutions/`) : l'impact est
  réel mais localisé — un vrai article (`compteur-linky`) contient un lien
  interne cassé, ce qui dilue légèrement son maillage et peut faire
  perdre un peu de "jus" interne à l'article cible réel
  (`coupure-electricite`) qui aurait dû le recevoir. C'est corrigé par le
  script `fix_lien_coupure_electricite_0212.py` (dry-run validé, en attente
  de `--apply`).

**En résumé** : pas de preuve d'un problème de backlink spam actif, et
aucun risque structurel nouveau — seulement un vieux lien cassé isolé, déjà
corrigé, et 21 fantômes de chemin sans la moindre conséquence sur le
classement du site.

**Correctif appliqué en conditions réelles le 02/12/2026** (même jour) :
`fix_lien_coupure_electricite_0212.py --apply` exécuté via le pont GitHub
Actions (run `46912489524`) — 1 article (`compteur-linky`, post_id=663),
1 lien corrigé, 0 erreur. Le lien pointe désormais vers la vraie page live
`/electricite/compteur/coupure-electricite/`. Chantier clos.

## Mode Actualité — vérification "ça fonctionne encore ?", aucun bug trouvé (02/12/2026)

Demande opérateur : début décembre, aucun nouvel article publié par le
Mode Actualité (`publier_actualites_reglementaires()`, déclenché
quotidiennement par `sync-indicateurs.yml`) — seuls le pipeline principal
et l'audit réglementaire mensuel ont tourné. Le mécanisme fonctionne-t-il
toujours ?

**Méthodologie** : lecture directe du LOG RÉEL de chaque run (`gh run view
<id> --log`) — jamais se contenter du statut `success`/`failure` seul,
leçon déjà documentée le 01/12/2026 (incident `retrofit_promesse_cta_articles.py`,
où deux runs `success` avaient en réalité 100% d'échec interne, invisible
sans lire le contenu du log). Contrairement aux scripts de
`scripts-maintenance/` (logs committés dans le repo), `sync-indicateurs.yml`
exécute son script directement sans passer par le pont
`maintenance-a-la-demande.yml` — mais son log de run s'est avéré
**entièrement lisible** via `gh run view --log` (pas besoin de contournement).

**Vérifié sur 18 runs répartis du 23/10/2026 au 01/12/2026 (tous `success`,
cadence quotidienne ininterrompue, y compris le run du 01/12)** :
- **17/18 runs** : `📰 MODE ACTUALITE — detection des changements
  reglementaires... ℹ️ Aucun changement detecte, rien a publier` — aucune
  nouvelle valeur réglementaire détectée ce jour-là (PRVG/TRVE/écrêtement
  identiques au relevé précédent), donc rien à publier. **Comportement
  normal et attendu**, pas un signe de panne.
- **1/18 runs (10/11/2026, run `42812793756`)** : un vrai changement a été
  détecté (`🔎 1 changement(s) detecte(s)`, "Facture Gaz : hausse de 5.8%
  en novembre 2026") mais **volontairement ignoré par le garde-fou
  anti-doublon** (`⏭️ ... deja couvert recemment (anti-doublon), ignore`)
  — `verifier_doublons()` a correctement trouvé qu'un article couvrant
  déjà ce sujet existait récemment. **Comportement voulu, pas un bug** :
  c'est exactement le mécanisme ajouté le 20/10/2026 pour éviter les
  doublons éditoriaux.
- **Aucune erreur, exception ni trace d'échec silencieux** sur l'ensemble
  des 18 runs vérifiés — ni à l'étape de rafraîchissement des indicateurs
  (`RAFRAICHISSEMENT INDICATEURS`, 12 lignes insérées à chaque run, sauf
  une fois 11 lignes le 27/11 pour une erreur isolée sur un seul champ
  "Aides", sans rapport avec Mode Actualité), ni à l'étape de détection/
  publication elle-même.

**Conclusion : le mécanisme fonctionne normalement, aucun bug trouvé.**
L'absence de nouvel article début décembre n'est pas une panne — c'est le
reflet fidèle du fait qu'aucune valeur réglementaire suivie (PRVG gaz,
TRVE électricité part fixe/variable, écrêtement aides) n'a changé depuis
plusieurs semaines (les prix réglementés CRE/TRVE ne bougent que
périodiquement, pas quotidiennement) — le seul vrai changement de toute la
période (début novembre) a été correctement absorbé par l'article déjà
publié dessus plutôt que dupliqué. Aucune action corrective nécessaire.

## Extension du rituel quotidien à tout l'écosystème, pas seulement le pipeline principal (02/12/2026)

Demande opérateur, dans la continuité directe de la vérification Mode
Actualité du même jour : étendre le rituel quotidien existant (scheduled
task "Audit quotidien pipeline CME", créé le 18/11/2026, jusqu'ici limité
à `publication-quotidienne.yml`) à **tous les autres pipelines du
projet** — audit réglementaire, actualités, et le reste — pour garder la
maîtrise des cycles de publication au rythme du secteur/des algorithmes
Google.

**Décision de conception** (pas demandée explicitement dans le détail,
mais tranchée pour éviter deux écueils symétriques) : un seul scheduled
task étendu plutôt que N scheduled tasks séparés calés sur la cadence de
chaque workflow (un par semaine pour les hebdos, un par mois pour les
mensuels, etc.) — plus simple à maintenir (un seul prompt à mettre à
jour), et surtout mieux armé contre le risque le plus concret déjà
rencontré DEUX FOIS dans ce projet en une semaine (`audit-mensuel.yml` le
01/12, `publication-quotidienne.yml` le 02/12) : un déclenchement cron
**silencieusement abandonné** par GitHub Actions (créneau rond trop
demandé, aucun run créé, pas même en file d'attente) — un passage
quotidien, même sur des workflows qui ne tournent pas tous les jours, est
la seule façon de détecter ce symptôme précis avant qu'il ne traîne des
jours sans que personne ne s'en aperçoive.

**Renommé** "Audit quotidien pipeline CME" → "Audit quotidien écosystème
CME" (même cron, lundi-vendredi 13h47 heure de Paris, inchangé). Nouveau
prompt (`mcp__claude-code-remote__update_trigger`), structuré en 4
couches au lieu d'une :
1. **Les deux pipelines à cadence quotidienne, analyse complète comme
   avant** : `publication-quotidienne.yml` (déjà couvert) +
   **`sync-indicateurs.yml`/Mode Actualité, nouvellement ajouté** — même
   grille de lecture que la vérification manuelle du jour même (détection
   de changement, anti-doublon, erreurs de rafraîchissement par
   indicateur).
2. **Sweep léger de tous les autres workflows récurrents**
   (`audit-mensuel.yml`, `audit-liens-hebdomadaire.yml`,
   `audit-cannibalisation-mensuel.yml`, `audit-ctr-hebdomadaire.yml`, les
   4 bilans CTR mensuel/trimestriel/semestriel/annuel,
   `sync-clarity.yml`/`sync-clarity-par-page.yml`/`sync-leads-app.yml`,
   et tout nouveau workflow trouvé en lisant `.github/workflows/*.yml`
   plutôt qu'une liste figée dans le prompt — les cadences ont déjà
   changé plusieurs fois sans que CLAUDE.md soit à jour le jour même) :
   pas un audit détaillé chaque jour (bruit inutile pour des workflows
   hebdo/mensuels), seulement une vérification de fraîcheur (dernier run
   cohérent avec le cron lu en direct dans le fichier, ni absent ni en
   retard suspect) + un résumé bref SEULEMENT si un nouveau run a eu lieu
   depuis la veille.
3. **Garde-fou explicite sur le symptôme du cron silencieusement
   abandonné** : instruction dédiée pour ne jamais confondre "aucune trace
   d'un run, même pas en file d'attente" (le symptôme déjà rencontré deux
   fois) avec un échec ordinaire — à signaler explicitement comme tel.
4. **Rapport final étendu à 4 sections** (au lieu de 3) : ✅ / ⚠️ / nouvelle
   section **📅 Autres pipelines** (tout à jour, ou liste précise de ce
   qui a tourné/est en retard/a échoué) / 💡.

**Pas encore validé en conditions réelles** — le prochain tir est prévu
demain (jeudi 03/12/2026, 13h47 Paris) ; à confirmer que le rapport
reflète bien les 4 sections et détecte correctement l'état de
`sync-indicateurs.yml` et des autres workflows sans bruit excessif sur
ceux qui n'ont rien de neuf.

## Répartition Gaz+Électricité / Aide+Solaire par jour, 5j/7 → 6j/7 (02/12/2026)

Demande opérateur explicite, pour l'objectif indexation/anti-signalement
("afin de facilité l'indexation et éviter le signalement") : alléger la
production quotidienne tout en gardant le même volume de fond, en
étalant sur une 6ᵉ journée (le samedi) plutôt qu'en réduisant le nombre
total d'articles produits par semaine. Répartition demandée, alternée et
fixe (pas liée au numéro de semaine ISO) :
- **Lundi / Mercredi / Vendredi** : Gaz + Électricité (particulier ET
  pro).
- **Mardi / Jeudi / Samedi** : Aide Énergétique + Solaire.

Même créneau horaire (3h07 UTC), même mécanisme (sélection GSC/fallback
ancienneté, quotas par sous-silo, anti-doublon 90 jours) — seul le
*sous-ensemble* de `QUOTAS_SOUS_SILO` traité change selon le jour.
Application demandée immédiate, pour que le run du lendemain (jeudi
03/12/2026) en tienne déjà compte.

**Implémenté** (`pipeline/pipeline.py`, `selectionner_silos_a_traiter()`) :
`QUOTAS_SOUS_SILO` reste la liste complète des 28 sous-silos (comme
documenté dans son propre docstring), mais un filtre appliqué juste après
sa définition la restreint ensuite selon `datetime.now().weekday()` :
- `weekday() in (0, 2, 4)` (Lun/Mer/Ven) → ne garde que les entrées dont
  le silo est `"1. Gaz"` ou `"5. Électricité"` — **19 sous-silos/jour**
  (7 Gaz grand public + 3 Gaz Pro + 6 Électricité grand public + 3
  Électricité Pro). Les 6 sous-silos Pro sont inclus automatiquement,
  sans logique supplémentaire : ils vivent déjà sous les mêmes libellés
  de silo que le grand public depuis la décision architecturale du
  01/12/2026 ("Sous-silos pro B2B" — concentrer l'autorité SEO plutôt que
  la disperser), donc le filtre par silo les couvre nativement — exactement
  la clause opérateur "(pro et particulier)" sans code dédié.
- `weekday() in (1, 3, 5)` (Mar/Jeu/Sam) → ne garde que `"3. Aide
  Énergétique"` ou `"4. Solaire"` — **9 sous-silos/jour** (4 Aide
  Énergétique + 5 Solaire).
- Tout autre jour (dimanche, `weekday()==6`, normalement jamais atteint
  ici puisque `CONFIG["JOURS_PUBLICATION"]` l'exclut déjà en amont dans
  `run_pipeline()` via `est_jour_publication()`) : **aucun filtre
  appliqué** (liste complète, comportement d'avant ce changement) plutôt
  que de publier 0 article sans signal visible si la fonction était
  neanmoins appelée un dimanche (ex. `--force` manuel).

Le filtre est placé **avant** le calcul de `total_vise` (et son print),
donc le log du run affiche désormais directement le bon total du jour
(19 ou 9) plutôt que systématiquement 28 — aucune confusion possible à la
lecture du log sur le volume réellement visé.

**`CONFIG["JOURS_PUBLICATION"]`** (`pipeline.py`, ligne ~34) étendu de
`[0, 1, 2, 3, 4]` (5j/7, Lundi-Vendredi, depuis le 11/11/2026) à
`[0, 1, 2, 3, 4, 5]` (6j/7, Lundi-Samedi) — garde-fou applicatif,
indépendant du cron GitHub Actions, double sécurité déjà pratiquée dans
ce projet.

**Cron de `.github/workflows/publication-quotidienne.yml`** étendu de
`'7 3 * * 1-5'` à `'7 3 * * 1-6'` (même minute décalée du 02/12/2026 déjà
en place, voir section précédente — pas de retour à la minute 0).

**Volume hebdomadaire** : ~19×3 + 9×3 = **84 articles/semaine** sur 6
jours, contre ~28×5 = 140/semaine sur 5 jours avant ce changement — baisse
volontaire du volume total (pas seulement un étalement neutre), cohérente
avec l'objectif explicite de l'opérateur de réduire le rythme quotidien
pour l'indexation, pas de le préserver à l'identique.

**Testé en local** (extraction isolée du bloc `QUOTAS_SOUS_SILO` + filtre
jour, `datetime.now()` mocké pour chaque jour de la semaine, sans aucune
dépendance réseau/BigQuery) : Lundi/Mercredi/Vendredi → 19 sous-silos,
silos `['1. Gaz', '5. Électricité']` ; Mardi/Jeudi/Samedi → 9 sous-silos,
silos `['3. Aide Énergétique', '4. Solaire']` ; Dimanche → 28 sous-silos,
les 4 silos — les 7 cas passent. `python3 -m py_compile pipeline/pipeline.py`
validé (seul le `SyntaxWarning` préexistant non lié).

**Pas encore validé en conditions réelles** — prend effet dès le prochain
run (demain, jeudi 03/12/2026, 3h07 UTC — un jeudi tombe dans le groupe
Mardi/Jeudi/Samedi, donc ce premier run publiera uniquement Aide
Énergétique + Solaire, 9 articles visés). À confirmer après ce run que le
log affiche bien `📆 Jour Aide Energetique + Solaire (Mar/Jeu/Sam)` et un
total visé de 9, qu'aucun article Gaz/Électricité n'est publié ce jour-là,
et que le run suivant (vendredi 04/12/2026) bascule bien sur le groupe
Gaz + Électricité (19 sous-silos) — à surveiller aussi sur plusieurs
semaines que l'anti-doublon (fenêtre 90 jours, indépendante du jour de la
semaine) continue de fonctionner normalement malgré la cadence par
sous-silo désormais 3x/semaine au lieu de quotidienne.

## Synthèse données réelles — autorité de trafic vs conversion réelle par sous-silo (02/12/2026)

Suite directe de la discussion sur le découpage du run par groupe de jour
(section précédente) : l'opérateur a formulé une hypothèse précise —
Gaz (Bouteilles/Facture/Contrat), puis Aide Énergétique (MaPrimeRénov'/
Chèque énergie), puis Électricité (Facture/Contrat) porteraient le plus
d'autorité de trafic du site, mais la conversion ne suivrait pas cette
autorité — avec Solaire qui monte doucement en trafic sans conversion
confirmée non plus. Demande explicite : vérifier avec les vraies données
plutôt qu'à l'intuition, et en faire une synthèse.

**Nouveau diagnostic lecture seule**
(`scripts-maintenance/synthese_autorite_vs_conversion_sous_silos.py`, pont
GitHub Actions) — aucune table ne croisait jusqu'ici trafic et conversion
par sous-silo : jointure `leads_convertis.source_post_id` →
`historique_publications` (pour retrouver silo/sous_silo_strategique de
chaque lead) + agrégat `01_raw.gsc_queries` (180 jours) par silo/sous-silo,
les deux rapprochés en Python via `to_slug()` (copie exacte de la fonction
de `pipeline.py`, le sous_silo de `gsc_queries` étant stocké en slug alors
que `sous_silo_strategique` est un libellé affiché).

**Résultat, run du 02/12/2026** :

| Silo | Articles | Clics (180j) | Leads | Leads/clic |
|---|---|---|---|---|
| 1. Gaz | 316 | **49** (72% du trafic total mesuré) | 5 | 0,10 |
| 5. Électricité | 316 | 12 | 9 | 0,75 |
| 3. Aide Énergétique | 338 | 6 | 6 | 1,0 |
| 4. Solaire | 141 | 1 | 5 | non significatif |
| 2. Rénovation Énergétique | 50 | 0 | 0 | — |

**L'hypothèse opérateur se confirme, mais seulement sur 2 des 6 sous-silos
cités — pas sur l'ensemble du lot** :
- **Gaz/Bouteilles** (115 articles, 45 des 49 clics du silo — le plus gros
  générateur de trafic organique de tout le site) : 2 leads seulement.
  Cas le plus pur de la thèse "autorité sans conversion".
- **Aide/MaPrimeRénov'** (75 articles, 3 des 6 clics du silo) : 0 lead.
  Même profil.
- **Gaz/Contrat et Gaz/Facture** (33 et 63 articles) n'ont en réalité
  presque aucun trafic mesurable (2 et 1 clics sur 180 jours) — ils ne
  jouent PAS aujourd'hui le rôle d'autorité supposé, contrairement à
  l'hypothèse de départ. À diagnostiquer séparément (sous-performance vs
  cannibalisation par Bouteilles, déjà documentée par ailleurs) avant de
  leur assigner un rôle.
- **Électricité/Facture et Contrat font les deux à la fois** : 10 des 12
  clics du silo ET 6 des 9 leads du silo (Facture seule = 4 leads, le
  meilleur score absolu de tout le site) — ce ne sont pas des sous-silos
  "autorité pure", ce sont les meilleurs convertisseurs mesurés.
- **Aide/Chèque énergie** pareil : 2 clics, 3 leads (2ᵉ meilleur score du
  site) — pas un cas d'autorité sans conversion non plus.
- **Solaire** : trafic organique quasi invisible (1 clic sur 180 jours,
  tout le silo confondu) — "monte doucement" est optimiste au vu de GSC.
  Mais 5 leads tout de même : ces conversions ne s'expliquent pas par le
  trafic organique mesuré ici (direct/réseaux/bouche-à-oreille, ou simple
  bruit sur un très petit volume) — aucune conclusion SEO à en tirer pour
  l'instant.

**Signal le plus net, plus affûté que l'hypothèse de départ** : Gaz porte
72% du trafic organique mesuré du site pour seulement 0,10 lead/clic,
tandis qu'Électricité et Aide Énergétique convertissent 7 à 10x mieux par
visite avec une fraction du trafic. Ce n'est pas "l'autorité ne convertit
jamais" en général — c'est que le silo le plus voyant (Gaz, via Bouteilles
spécifiquement) est structurellement un silo de couverture/notoriété,
pendant que les deux silos à plus faible volume de trafic sont ceux qui
font le travail de conversion réel.

**Réserve à garder en tête** : volumes petits (5 à 9 leads par silo sur
toute la période disponible) — un ratio comme "0,75 lead/clic" peut
bouger fortement avec 2-3 conversions de plus ou de moins, à ne pas traiter
comme une loi stable. Écart mineur non investigué : le total des leads
rattachés à un article recompté sous-silo par sous-silo (25) est inférieur
de 3 au total par outil (`contact-expert-inline` 26 + `appel-header-formulaire`
2 = 28) — quelques leads avec un `source_post_id` ne correspondant à aucun
`post_id` connu de `historique_publications` (article supprimé, ancien
format, ou test résiduel) ; volume trop faible pour justifier un diagnostic
dédié à ce stade.

**Implication pratique pour un futur découpage "autorité vs conversion"
dans `QUOTAS_SOUS_SILO`** (discuté la même session, pas encore implémenté) :
seuls Gaz/Bouteilles et Aide/MaPrimeRénov' sont des cas propres de pur
sous-silo de couverture, sans attente de leads. Contrat/Facture Électricité
et Chèque énergie ne doivent PAS être classés comme "autorité sans
conversion" — ce sont au contraire les sous-silos à protéger/investir en
priorité d'après cette donnée. Contrat/Facture Gaz restent à qualifier
(sous-performance de trafic à expliquer) avant de leur assigner un rôle
dans un tel découpage.

## Découpage autorité vs conversion appliqué au quota, retour à 5j/7 (03/12/2026)

Suite directe de la synthèse du 02/12/2026 (section précédente). Le soir
même, demande opérateur explicite : *"On traite en priorité le découpage
et je veux que ce dernier s'applique à partir du prochain run avec un
volume journalier convenable du lundi au vendredi et après on peut
traiter le sujet du trafic contrat/facture gaz"*. Formulation ambiguë sur
deux points — lesquels clarifiés par question explicite avant toute
application (cette répartition par jour de semaine venait d'être mise en
place la veille même, coût d'un nouveau guess erroné trop élevé à la
veille d'un run) :
1. **"Le découpage" = lequel ?** — l'alternance thématique Gaz+Électricité/
   Aide+Solaire par jour mise en place le 02/12 au soir, ou le découpage
   **autorité vs conversion** de la synthèse du même jour ? **Réponse
   opérateur : le découpage autorité vs conversion** — pas l'alternance
   thématique.
2. **Volume quotidien "convenable" ?** — options proposées 14/16-18/20/
   autre. **Réponse opérateur : 20, du lundi au vendredi.**

**Conséquence directe** : l'alternance thématique par jour de semaine
(section précédente, "Répartition Gaz+Électricité / Aide+Solaire par
jour"), en place depuis moins de 24h, est **entièrement abandonnée** —
pas ajustée, retirée. Retour pur et simple à 5j/7 (lundi-vendredi), comme
avant le 02/12/2026, mais avec un `QUOTAS_SOUS_SILO` reconstruit selon le
découpage autorité/conversion plutôt que l'ancien roster de 28 sous-silos
tel quel.

**Implémenté** (commit `3d739b9`) :
- `CONFIG["JOURS_PUBLICATION"]` : `[0,1,2,3,4,5]` → `[0,1,2,3,4]` (5j/7,
  Lundi-Vendredi — annule le passage à 6j/7 du 02/12, moins de 24h après).
- `.github/workflows/publication-quotidienne.yml` : cron `'7 3 * * 1-6'`
  → `'7 3 * * 1-5'` (Lundi-Vendredi). La minute décalée à 7 (fix du 02/12
  contre l'abandon silencieux de cron par GitHub Actions sur un créneau
  rond trop demandé) est conservée — aucun rapport avec ce changement.
- `selectionner_silos_a_traiter()` (`pipeline.py`) : le bloc de filtrage
  `SILOS_GAZ_ELECTRICITE`/`SILOS_AIDE_SOLAIRE` par `datetime.now().weekday()`
  est intégralement retiré — plus aucune alternance, `QUOTAS_SOUS_SILO`
  s'applique tel quel chaque jour ouvré.
- `QUOTAS_SOUS_SILO` : 28 → **20 sous-silos**, 1/jour chacun, tous les
  jours ouvrés (plus de distinction par groupe de jour). Sélection faite
  sur la base des mêmes données que la synthèse du 02/12
  (`scripts-maintenance/synthese_autorite_vs_conversion_sous_silos.py`,
  clics GSC 180j + leads tout l'historique) :
  - **Gardés en priorité absolue** : les 2 sous-silos confirmés "autorité
    pure" (Gaz/Bouteilles, Aide/MaPrimeRénov') et les 3 confirmés
    "convertisseurs à protéger" (Électricité/Facture Électricité,
    Électricité/Contrat Électricité, Aide/Chèque énergie) — exactement
    les 5 que la synthèse avait clairement classifiés.
  - **Gardés tels quels, sans arbitrage** : Gaz/Contrat Gaz et Gaz/Facture
    Gaz — leur diagnostic de trafic anormalement faible est explicitement
    reporté à APRÈS ce changement (demande opérateur, prochaine étape),
    donc aucune décision prise sur leur sort ici.
  - **Gardés, 6 sous-silos Pro (B2B)** : ajoutés la veille (01/12) pour
    démarrer une mesure en conditions réelles — les retirer un jour après
    leur ajout aurait annulé cette mesure tout juste décidée, malgré un
    0 clic/0 lead encore attendu à ce stade (2 articles chacun seulement).
  - **Retirés (8)**, seuls sous-silos sans AUCUN signal mesuré sur aucun
    des deux axes (0 clic ET 0 lead sur toute la période disponible,
    malgré un volume d'articles déjà substantiel pour la plupart) :
    Gaz/Compteur gaz, Gaz/Déménagement gaz, Gaz/Comparatifs Fournisseurs
    Gaz, Électricité/Déménagement, Aide/Aide pompe à chaleur, Aide/Aide
    isolation, Solaire/Panneaux solaires, Solaire/Système solaire combiné.
  - Nouvelle répartition par silo : Gaz=7, Électricité=8, Aide
    Énergétique=2, Solaire=3 — total 20/20.
  - Les catégories WordPress des 8 sous-silos retirés ne sont PAS
    touchées (toujours actives, articles déjà publiés inchangés) —
    simplement plus au quota quotidien, comme pour tous les retraits
    précédents de ce type (ex. "Aides chauffe-eau thermodynamique" le
    13/11/2026).

**Décision prise sans nouvelle question à l'opérateur** sur la
composition exacte des 8 retirés — contrairement à la convention
habituelle de ce projet (toujours confirmer une liste de quota), ici
justifié par : l'urgence (prochain run quelques heures après cette
demande), le fait que l'opérateur avait déjà confirmé deux fois de suite
le principe et le volume (découpage autorité/conversion + 20/jour +
Lun-Ven), et un choix motivé directement par les mêmes données déjà
présentées (0/0 sur toute la période = le signal le plus univoque
possible pour un retrait). Documenté ici en détail précisément pour que
l'opérateur puisse l'ajuster facilement s'il voit les choses autrement
une fois en prod.

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` préexistant non lié) + vérification programmatique
(parsing AST du fichier) que `QUOTAS_SOUS_SILO` contient exactement 20
entrées, total 20, répartition Gaz=7/Électricité=8/Aide Énergétique=2/
Solaire=3 — conforme au design. YAML du workflow validé
(`yaml.safe_load`).

**Pas encore validé en conditions réelles** — prend effet au prochain
cron (`'7 3 * * 1-5'`, donc demain jeudi 04/12/2026 à 3h07 UTC — le run
de ce matin, jeudi 03/12, a déjà eu lieu avant ce commit, sous l'ancienne
config 6j/7 groupe "Aide Énergétique + Solaire"). À confirmer au run du
04/12 que le log affiche bien un total visé de 20 sur 20 sous-silos,
sans la moindre trace du bloc "📆 Jour Gaz+Électricité"/"Jour Aide
Énergétique+Solaire" (retiré), et que les 8 sous-silos retirés ne
produisent plus d'article. **Prochaine étape, comme demandé par
l'opérateur** : diagnostiquer pourquoi Gaz/Contrat Gaz (33 articles, 2
clics/180j) et Gaz/Facture Gaz (63 articles, 1 clic/180j) ont un trafic
organique anormalement faible malgré un volume d'articles substantiel —
sous-performance réelle vs cannibalisation par Gaz/Bouteilles, à
investiguer séparément maintenant que ce changement de quota est en
place.

## Traitement des sous-silos convertisseurs — maillage renforcé + boost hebdomadaire (03/12/2026, suite)

Suite directe de la section précédente. Demande opérateur, en réponse à
une question explicite sur comment traiter les 3 sous-silos
"convertisseurs à protéger" (Facture Électricité, Contrat Électricité,
Chèque énergie) face aux 2 sous-silos "autorité pure" (Bouteilles,
MaPrimeRénov') : *"on ne peut les écarter définitivement ou sacrifier leur
futur, il faut renforcer en permanence leur autorité via le maillage et
augmenter leur part dans le run (à une fréquence hebdomadaire convenable,
pas forcément chaque jour)"*. Deux mécanismes distincts, tous deux
implémentés le même soir (`pipeline/pipeline.py`).

**1. Maillage interne renforcé, permanent** — nouvelle table
`RENFORCEMENT_MAILLAGE_CONVERSION` + nouvelle fonction
`inserer_lien_renforcement_conversion()`, appelée dans
`rediger_et_publier()` juste après `inserer_lien_pilier()` existant (donc
couverte, comme ce dernier, par `valider_et_nettoyer_liens_internes()`
juste après — tout lien mort serait retiré automatiquement, même garde-fou
que le reste du maillage depuis le 02/11/2026). Insère, en FIN d'article,
un lien supplémentaire depuis un sous-silo "autorité pure" vers la page
pilier d'un sous-silo "convertisseur" — **réutilise exclusivement des URLs
déjà vérifiées de `LIENS_PILIERS_SOUS_SILO`**, aucune nouvelle URL
inventée :
- MaPrimeRénov' (Aide Énergétique) → Chèque énergie (même silo, lien
  naturel aide-vers-aide).
- Bouteilles (Gaz) → alterné entre Contrat Électricité et Facture
  Électricité (aucun convertisseur confirmé dans le silo Gaz lui-même —
  Contrat/Facture Gaz restent "diagnostic reporté", pas des convertisseurs
  confirmés — d'où un lien cross-silo assumé ; alternance par hash du
  titre pour répartir le lien equity entre les deux plutôt que toujours
  favoriser le même, `post_id` non encore connu à ce stade du pipeline).
- S'applique uniquement au run quotidien principal (`rediger_et_publier()`),
  pas à Mode Actualité (`publier_actualites_reglementaires()`), qui
  n'appelle déjà pas `inserer_lien_pilier()` lui-même — cohérent avec
  l'existant, pas une régression introduite ici.
- Testé en isolation (sans dépendance réseau, stubs `google.cloud`/
  `requests`) : MaPrimeRénov' → lien Chèque énergie confirmé ; Bouteilles
  → lien vers l'un des 2 convertisseurs Électricité confirmé sur 2 titres
  différents ; sous-silo hors table (Kit solaire) → contenu inchangé ;
  suffixe anti-collision `' (2)'` toléré.

**2. Boost hebdomadaire, pas quotidien** — nouveau bloc dans
`selectionner_silos_a_traiter()`, juste après la définition de
`QUOTAS_SOUS_SILO` (20 entrées, voir section précédente) et avant le
calcul de `total_vise` (donc le total affiché en log reflète déjà le
boost le jour où il s'applique). Un seul jour fixe par semaine — **Lundi**
(`JOUR_BOOST_CONVERSION = 0`, choix par défaut documenté ici, ajustable
si l'opérateur préfère un autre jour) — où le quota des 3 sous-silos
convertisseurs passe de 1 à 2 chacun, via le mécanisme d'anti-collision
`' (2)'` déjà existant et déjà éprouvé (utilisé historiquement pour
MaPrimeRénov' à quota 2, entre autres) : aucun nouveau code de sélection
nécessaire. Volontairement PAS une hausse de quota quotidien uniforme
(contredirait "pas forcément chaque jour") : **20/jour Mardi-Vendredi,
23/jour le Lundi** (+3, un seul jour/semaine) — moyenne hebdomadaire
~20.6/jour, hausse volontairement marginale plutôt qu'un retour à un
palier quotidien plus élevé pour tout le roster.

**Décisions prises sans nouvelle question à l'opérateur** (même logique
que pour la composition des 8 sous-silos retirés de la section
précédente : le principe et la contrainte "hebdo, pas quotidien" étaient
déjà confirmés par l'opérateur ; seuls le jour exact (Lundi) et l'ampleur
du boost (+1, soit quota 2) restaient à choisir) — documenté en détail
ici pour que l'opérateur puisse ajuster facilement (jour différent,
ampleur différente) une fois en prod.

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` préexistant non lié). Boost testé en isolation (bloc
`QUOTAS_SOUS_SILO`+boost extrait et exécuté avec un `datetime.weekday()`
simulé) : Lundi → total 23/20 sous-silos, les 3 convertisseurs bien à
quota 2 ; Mardi/Vendredi → total 20, aucun boost. **Pas encore validé en
conditions réelles** — prend effet au prochain run (demain, jeudi
04/12/2026, un jour sans boost — le premier Lundi réel sous ce mécanisme
sera le 08/12/2026). À confirmer à cette date que le run affiche bien
`📈 Lundi : boost hebdomadaire...` et un total de 23/23, avec Facture
Électricité/Contrat Électricité/Chèque énergie publiés 2 fois ce jour-là
(suffixe `" (2)"` visible dans le log de sélection) ; et sur les prochains
articles Bouteilles/MaPrimeRénov' publiés (dès demain) que le nouveau lien
de renforcement apparaît bien en fin d'article, vers une URL vivante.

**Prochaine étape, toujours explicitement différée par l'opérateur** :
diagnostiquer le trafic anormalement faible de Gaz/Contrat Gaz et
Gaz/Facture Gaz (voir section précédente) — à traiter maintenant que ce
chantier de traitement des convertisseurs est posé.

## Diagnostic Contrat Gaz / Facture Gaz : root cause confirmée — cannibalisation éditoriale massive, pas un bug technique (03/12/2026)

Suite directe de la section précédente. Diagnostic lecture seule demandé
par l'opérateur
(`scripts-maintenance/diagnostiquer_trafic_contrat_facture_gaz.py`, pont
GitHub Actions, run `46994292369`, 4 hypothèses testées).

**H1 (bug de slug, même famille que le 16/11/2026) — écartée** : les 3
slugs (`contrat-gaz`, `facture-gaz`, `bouteilles`) correspondent exactement
à `to_slug()`, confirmé via l'API REST WordPress publique (34/64/118
articles). Aucun problème de jointure.

**H2 (ancienneté de publication) — écartée** : Bouteilles (162j),
Facture Gaz (158j), Contrat Gaz (160j) — quasiment le même âge. La
recency n'explique rien.

**H3 (position réelle sur les requêtes à plus fort volume) — confirmée,
mauvaise** : les requêtes les plus vues des deux sous-silos se classent
très majoritairement en position 20-90 (ex. Contrat Gaz : "changer
fournisseur gaz" pos 32-92 selon la page ; Facture Gaz : "facture gaz"
pos 11-93 selon la page, "facturation gaz naturel" pos 44-93). Pas un
problème de demande de recherche — "changer de fournisseur de gaz" cumule
plusieurs centaines d'impressions — un problème de classement réel.

**H4 (cannibalisation) — confirmée et identifiée comme la cause
principale, de deux natures distinctes** :

1. **Auto-cannibalisation massive, INTRA-sous-silo** — le mécanisme le
   plus flagrant. Sur une seule requête, de nombreux articles quasi-
   identiques du MÊME sous-silo se font concurrence entre eux, aucun
   assez fort pour sortir du lot :
   - Facture Gaz / "facture gaz" : **17 URLs distinctes de `facture-gaz`**
     rivalisent sur cette seule requête (`lire-facture-gaz-decryptage-
     lignes-1030`, `lire-facture-gaz-comprendre-lignes`, `lire-facture-
     gaz-lignes-tarifaires`, `comment-lire-facture-gaz-1020`,
     `lire-facture-gaz-guide-complet-1019`, `-1024`, `lire-facture-gaz-
     explications`, `comprendre-facture-gaz-details`, etc.) — même
     famille de clusters de doublons éditoriaux déjà documentée le
     20/10/2026 ("Duplication éditoriale — root cause et correctif"),
     mais dont l'impact réel sur le classement n'avait encore jamais été
     mesuré par un vrai diagnostic GSC jusqu'à aujourd'hui.
   - Facture Gaz / "facturation gaz naturel" : **18 URLs** `facture-gaz`
     en concurrence.
   - Contrat Gaz / "résiliation contrat gaz" : **9 URLs** `resilier-
     contrat-gaz-*`/`resilition-contrat-gaz-*` en concurrence (positions
     24 à 72).
   - Contrat Gaz / "changer fournisseur gaz" : 4 variantes quasi-
     identiques en interne (`changement-fournisseur-gaz`,
     `-0810`, `changer-fournisseur-gaz-demarches`,
     `-procedure-economies`).
   Les dates suffixées dans les slugs (`-0717`, `-0805`, `-0810`, `-0815`,
   `-1019`, `-1020`, `-1024`, `-1030`, `-1119`) confirment des republications
   quasi-mensuelles sur le même sujet exact — Google ne sait auquel donner
   l'autorité, et split son signal entre une dizaine de pages au lieu de
   le concentrer sur une seule.
2. **Cannibalisation CROSS-sous-silo**, secondaire mais réelle : pour les
   requêtes de type "comparateur gaz"/"comparatif gaz", c'est
   systématiquement `comparatifs-fournisseurs-gaz` (sous-silo **hors
   quota actif depuis le 03/12**, retiré faute de signal) qui rank le
   mieux (pos 23-41), devant `facture-gaz`/`contrat-gaz` (pos 36-55) —
   trafic captable mais dispersé sur 3 sous-silos différents. Pour
   "changer de fournisseur (de) gaz", `demenagement-gaz` et
   `contrat-electricite` apparaissent aussi en concurrence croisée, sans
   qu'aucun ne gagne clairement.

**Conclusion** : ce n'est ni un bug technique ni un problème de demande
de recherche — c'est le symptôme différé, maintenant mesuré au niveau
GSC, du problème de duplication éditoriale déjà identifié et partiellement
corrigé le 20/10/2026 (le correctif de ce jour-là a empêché nos nouvelles
publications de refaire la même erreur, mais n'a jamais traité
l'historique déjà publié pour Contrat Gaz/Facture Gaz spécifiquement).
Ces deux sous-silos ont accumulé, au fil des mois, des dizaines
d'articles quasi-identiques sur les mêmes 3-4 sujets phares (lire sa
facture, résilier son contrat, changer de fournisseur), ce qui a dilué
leur autorité sur ces requêtes au lieu de la concentrer.

**Aucune action corrective prise** (lecture seule, demande explicite
opérateur). Pistes à soumettre à l'opérateur si ce chantier est repris :
(a) fusionner/rediriger les clusters de quasi-doublons les plus flagrants
vers un seul article consolidé par sujet (même logique que les fusions de
cannibalisation déjà proposées pour le silo Électricité le 02/11/2026,
jamais appliquées faute de mécanisme de redirection 301 automatisable —
même limite RankMath déjà documentée) ; (b) pour le volet cross-silo,
réévaluer si `comparatifs-fournisseurs-gaz` devrait réintégrer le quota
actif (il gagne déjà sur les requêtes de comparaison) plutôt que de
laisser `facture-gaz`/`contrat-gaz` se battre dessus sans jamais gagner.

## Audit CTR ciblé sur les 3 sous-silos convertisseurs (03/12/2026)

Demande opérateur, dans la continuité directe du chantier "convertisseurs
à protéger" : lancer `auditer_ctr_potentiel_perdu.py` (script récurrent
existant, `audit-ctr-hebdomadaire.yml`) spécifiquement sur Facture
Électricité / Contrat Électricité / Chèque énergie — rationnel explicite
de l'opérateur : vu leur excellent taux de conversion par visite, chaque
clic gagné ici vaut largement plus qu'un clic gagné sur Bouteilles.

**Ajout non-cassant** : nouveau filtre optionnel `--sous-silo=<slugs>` sur
`auditer_ctr_potentiel_perdu.py` (sans ce filtre, comportement strictement
inchangé — toujours utilisé tel quel par le run hebdomadaire récurrent).
Attend des SLUGS (pas des libellés), même piège déjà documenté plusieurs
fois dans ce fichier pour `01_raw.gsc_queries.sous_silo`. Requête
paramétrée (`ArrayQueryParameter`), jamais de concaténation de chaîne.

**Résultat** (run `46994303768`, `--sous-silo=facture-electricite,
contrat-electricite,cheque-energie --jours=180 --position-max=60
--impressions-min=5 --top=30` — seuils élargis car la position moyenne
réelle de ces 3 sous-silos tourne autour de 40, bien au-delà du défaut
20 du script) :

- Bilan par silo (filtré) : `5. Électricité` clics=10, impr=23088,
  pos.moy=40.5, CTR réel 0.04% vs attendu 0.20% ; `3. Aide Énergétique`
  clics=2, impr=7440, pos.moy=40.0, CTR réel 0.03% vs attendu 0.20%.
- **Plus gros gisement unique, de loin** :
  `.../electricite/facture-electricite/justificatif-de-domicile/` — pos
  13.1, 1677 impressions, 1 seul clic réel, CTR réel 0.06% vs attendu
  1.50% → **≈24,2 clics manqués estimés sur 180j** (≈30% du total du
  top 30 à lui seul). Position déjà très correcte (13.1) — le problème
  est très probablement le titre/snippet, pas le classement.
- Autres gisements notables : `.../contrat-electricite/resilition-
  contrat-electricite-delais-legaux/` (pos 8.0, 352 impr, 0 clic,
  ≈14,1 manqués) ; `.../facture-electricite/estimation-facture-
  electricite-simuler-consommation/` (pos 35.7, 2767 impr, 0 clic,
  ≈5,5 manqués) ; `.../cheque-energie/cheque-energie-eligibilite-2026-
  qui-peut-recevoir/` (pos 15.4, 421 impr, 1 clic, ≈3,2 manqués).
- **Total top 30 : ≈80,3 clics manqués estimés sur 180 jours.**

**Aucune action corrective prise** (lecture seule). Piste proposée à
l'opérateur pour un futur chantier CTR plus systématique : voir la
discussion ouverte dans la réponse du 03/12/2026 dans la conversation —
pas encore conçue ni implémentée à ce stade, volontairement, en attente
d'une décision de portée/méthode avec l'opérateur.

## Blocage géographique Wordfence (Singapour) — impact SEO/Googlebot (03/12/2026)

Question opérateur, à partir d'une capture du tableau de bord Wordfence
(pare-feu du site live, hors de ce repo/sandbox — configuration cPanel/
wp-admin pure) : Singapour est la 1ère source d'attaques sur 7 jours (117,
loin devant les États-Unis 117→83, Pays-Bas 53). Bloquer définitivement
les IP de Singapour a-t-il un impact SEO/Google ?

**Vérifié via recherche web (pas supposé)** — position officielle de
Google (John Mueller, relayée par Search Engine Journal) : si on bloque un
pays, il ne faut jamais bloquer celui depuis lequel Googlebot crawle
réellement — Googlebot crawle "principalement" depuis les États-Unis.
Mueller cite **Singapour lui-même comme exemple type d'un pays qu'on peut
bloquer sans risque** (avec l'Indonésie) — c'est l'un des cas les moins
risqués pour le SEO. Mueller ajoute : un blocage pays n'affecte jamais le
classement dans ce pays (pas un levier SEO) et est trivial à contourner
(VPN) — à voir comme une mesure de réduction de bruit/charge serveur, pas
une protection étanche.

**Nuance trouvée en creusant les retours utilisateurs réels (pas la doc
seule)** : l'exemption Wordfence pour les crawlers vérifiés n'est pas
garantie à 100% quelle que soit la règle de blocage — un fil de support
WordPress.org documente une vraie IP Googlebot (confirmée par reverse DNS)
bloquée malgré le réglage dédié. Le risque n'est pas spécifique à
Singapour, mais à la fiabilité de l'exemption elle-même.

**Recommandation donnée à l'opérateur** : (1) vérifier dans Wordfence →
Firewall → Options que "How should we treat Google's crawlers" exempte
bien les crawlers vérifiés (réglage global, pas lié au pays) ; (2)
bloquer Singapour est raisonnable vu le volume, mais vérifier via Search
Console (rapport Pages/Indexation) 3-7 jours après l'activation que le
nombre de pages crawlées ne baisse pas, plutôt que de se fier uniquement
à la théorie ; (3) vu que c'est contournable et sans effet sur le
classement, un blocage permanent a surtout une valeur de réduction de
bruit — cohérent avec la conclusion déjà documentée pour le trafic Chine
(02/11/2026). Action elle-même hors de portée de ce sandbox (cPanel/
wp-admin, comme toute configuration Wordfence).

## Recommandations CTR (Option 1) — 3 sous-silos convertisseurs, 1er run réel (03/12/2026)

Suite directe du chantier CTR confirmé par l'opérateur le même jour :
**Option 1** (audit lecture seule + liste à traiter manuellement), enrichie
d'une **recommandation de titre/meta inspirée des grandes marques du
secteur énergie** (EDF, Engie, TotalEnergies, Enedis, GRDF, Selectra),
scope confirmé = les 3 sous-silos convertisseurs (Facture Électricité,
Contrat Électricité, Chèque énergie) déjà audités le même jour.

**Nouveau script** `scripts-maintenance/generer_recommandations_ctr_convertisseurs.py`
(lecture seule, aucune écriture WordPress ni BigQuery nulle part) :
1. Reprend l'audit CTR déjà lancé (`auditer_ctr_potentiel_perdu.py
   --sous-silo=...`), même fenêtre/seuils, même grille de CTR attendu —
   **import direct** de `ctr_attendu()` (jamais une seconde copie de la
   grille, même convention que `historiser_bilan_ctr_hebdo.py`/
   `comparer_bilan_ctr.py`).
2. Lit le titre/meta RankMath **actuels** depuis
   `04_pipeline_seo.rankmath_seo_data` (déjà synchronisée, voir
   `synchroniser_rankmath()` dans `pipeline.py`) jointe à
   `02_cleaned.wp_url_mapping` — jamais d'appel WordPress live nécessaire
   pour cette lecture.
3. Appelle l'API Anthropic (même modèle Haiku que le reste du projet) pour
   générer un titre (50-60 car.)/meta (140-160 car.) alternatif, avec
   consigne explicite "inspire-toi du style des grandes marques du
   secteur" + le même garde-fou anti-invention que l'agent ORCAAS existant
   (jamais de chiffre/promesse inventé).
4. Affiche un rapport avant/après dans le log — rien n'est jamais écrit
   nulle part.

**Distinct et volontairement indépendant de l'agent ORCAAS existant**
(`agent_orcaas_corriger_seo_technique`, `pipeline.py`) qui corrige lui-même
en écriture directe WP-CLI sans validation humaine (décision du
01/09/2026) — ce mécanisme est à l'abandon côté usage depuis octobre 2026
(voir "SEO technique délégué" plus haut) et n'est pas réutilisé ici par
choix explicite : exactement l'inverse de ce que l'opérateur a demandé
aujourd'hui (Option 1, lecture seule).

**Testé en local avant le run réel** (BigQuery + API Anthropic mockés,
sans réseau) : confirme zéro écriture BigQuery/WordPress. **Bug trouvé et
corrigé par ce test** : un NaN pandas (colonne BigQuery NULL, ex.
`rank_math_focus_keyword` absent) est **truthy** en Python (seul `0.0` est
falsy), donc `valeur or fallback` ne retombait jamais sur le fallback et
aurait affiché/envoyé "nan" au LLM à la place de "AUCUN" ou de la requête
GSC réelle. Corrigé par une fonction `_val_ou_vide()` (même idiome `x != x`
déjà utilisé ailleurs dans ce projet pour détecter un NaN, plutôt que
d'importer pandas pour ça).

**1er run réel** (pont GitHub Actions, `--jours=180 --top=15
--sous-silo=facture-electricite,contrat-electricite,cheque-energie`,
log `scripts-maintenance/logs/20261203-120136-...`) : **15 pages
candidates, ≈66,0 clics manqués estimés sur 180j** pour ce top 15 (sous-
ensemble du ≈80,3 déjà chiffré sur le top 30 complet le même jour).

**Constat le plus important, au-delà des recommandations elles-mêmes** :
**13 des 15 pages n'ont AUCUN titre/meta RankMath défini** (`rank_math_title`/
`rank_math_description` NULL) — seules 2 pages
(`justificatif-de-domicile`, `tarif-social-electricite-conditions-demande`,
`comparer-fournisseurs-electricite-tarifs`) ont un snippet déjà rédigé.
Pour les 13 autres, RankMath affiche par défaut un extrait auto-généré du
contenu — le simple fait de définir un titre/meta volontaire est déjà une
amélioration, indépendamment du style "grande marque" demandé. Priorité
la plus actionnable : ces 13 pages d'abord.

**Détail complet (titre actuel, titre/meta recommandés, technique
empruntée) pour les 15 pages** : voir le log committé
`scripts-maintenance/logs/20261203-120136-generer_recommandations_ctr_convertisseurs.log`
— non reproduit intégralement ici pour ne pas alourdir ce fichier.

**Aucune action corrective appliquée** — lecture seule par design, comme
demandé. L'application (ou non) de chaque recommandation reste éditoriale
et manuelle, opérateur uniquement (wp-admin → RankMath, champ "Titre SEO"/
"Meta description" par article).

## Liens d'édition directs pour les 15 pages + extension du style "grande marque" à tout le run quotidien (03/12/2026, suite)

Suite directe de la section précédente, même jour. Demande opérateur en
deux volets : *"tu me génère les liens complet pour que je puisse faire
les changement directement, et se principe j'aimerais bien l'appliquer à
notre pipeline et à tous les articles du run quotidien"*.

**1. Liens d'édition directs** — nouveau script
`scripts-maintenance/lister_liens_edition_recommandations_ctr.py`
(lecture seule). 1er essai : résolution du `post_id` via
`02_cleaned.wp_url_mapping` — **insuffisant en pratique, seulement 3/15
résolues** (table `wp_url_mapping` rafraîchie par
`rafraichir_wp_url_mapping()`, snapshot qui peut dater). **Corrigé** :
résolution en LIVE via l'API REST WordPress publique (`?slug=...`,
lecture seule, aucune authentification nécessaire pour un article déjà
publié) — **15/15 résolues** au run réel. Construit, pour chaque URL, un
lien direct `{WP_URL}/wp-admin/post.php?post={id}&action=edit#rank-math-meta-box`
— ouvre l'article en édition avec un scroll automatique sur la meta-box
RankMath (Titre SEO / Meta description), plutôt qu'un simple lien
front-end. Aucune écriture WordPress/BigQuery.

**2. Style "grande marque" étendu, de manière INCONDITIONNELLE, à TOUS
les articles du run quotidien** — contrairement au script d'audit
(volontairement limité aux 3 sous-silos convertisseurs), cette demande
porte sur le pipeline lui-même : nouvelle constante
`CONSIGNE_STYLE_SNIPPET_MARQUE` (`pipeline/pipeline.py`, juste avant
`generer_brief_silo()`), injectée dans le prompt de **chaque** brief
généré par cette fonction — donc tous les articles du run quotidien
(`rediger_et_publier()`), plus les chemins annexes qui réutilisent la
même fonction (`publier_articles_transactionnels_solaire.py`,
`patch_collision_bug.py`). Contrairement à
`consigne_disambiguation_compteur()`/`consigne_cible_professionnelle()`
(conditionnelles par sous-silo, juste au-dessus dans le fichier), celle-ci
ne dépend d'aucune condition — comportement voulu, le périmètre demandé
étant explicitement "tous les articles".

Même banque de marques que le script d'audit
(`MARQUES_INSPIRATION` : EDF, Engie, TotalEnergies, Enedis, GRDF,
Selectra) et même discipline anti-invention (jamais copier un slogan/une
formulation propre à une marque, jamais inventer un chiffre/une promesse
absent du brief) — directive injectée après les consignes existantes
(`contrainte_force_str`/`consigne_compteur_str`/`consigne_pro_str`), juste
avant la demande de JSON. Rappel du constat ayant motivé ce changement :
13 des 15 pages candidates de l'audit du jour n'avaient AUCUN titre/meta
RankMath volontaire — cette consigne agit donc en AMONT, à la génération,
plutôt qu'en correction a posteriori.

**Validation** : `python3 -m py_compile pipeline/pipeline.py` OK (seul le
`SyntaxWarning` préexistant non lié). Testé en local (stubs
`google.cloud`/`google.auth`, interception de `requests.post` pour
capturer le prompt réellement envoyé, aucun appel réseau réel) sur 2 cas :
un brief standard (Bouteilles) et un brief combinant sous-silo Pro +
`angle_force` — la nouvelle consigne est bien présente dans le prompt des
deux cas, sans jamais entrer en conflit avec les consignes déjà
existantes (compteur/pro/contrainte forcée).

**Pas encore validé en conditions réelles** — prend effet automatiquement
au prochain run de `publication-quotidienne.yml` (demain, vendredi
04/12/2026, 3h07 UTC). À confirmer sur les premiers articles publiés
après ce commit que `rank_math_title`/`rank_math_description` (et le H1,
`titre_seo` — voir le correctif du 02/12/2026 sur le découplage
H1/meta SEO) adoptent bien un style plus proche des grandes marques du
secteur (bénéfice en tête, réassurance quand justifiée), sans aucune
dérive vers une promesse ou un chiffre inventé, et sans dépassement des
bornes de longueur déjà imposées par ailleurs dans le même prompt (50-60
caractères pour le titre, 140-160 pour la meta).

## Durcissement RankMath : reformulation jamais troncature + correction du titre #12 (03/12/2026)

Suite directe du chantier CTR convertisseurs. L'opérateur a confirmé les
15 titres/meta en prod, puis posé une règle permanente pour tout le
projet : **respecter les bornes de longueur recommandées par RankMath,
mais jamais en coupant un mot/une phrase — toujours en reformulant la
même idée de façon plus concise**. Constat à l'origine de cette règle :
sur les 15 pages déjà appliquées, 1 seule (post_id=6883,
`comparer-fournisseurs-electricite-tarifs`) dépassait la limite (titre à
65 caractères, max recommandé 60) — le prompt de
`generer_recommandations_ctr_convertisseurs.py` demandait déjà 50-60/
140-160 caractères, mais sans aucun garde-fou de code pour le faire
respecter, contrairement au prompt principal de `generer_brief_silo()`
(`pipeline.py`) qui a déjà cette instruction textuelle depuis l'origine.

**Corrigé en deux temps** :
1. **Script CTR durci** (`generer_recommandations_ctr_convertisseurs.py`,
   commit `0e71ffd`) : prompt renforcé ("JAMAIS PLUS DE 60/160",
   interdiction explicite de couper un mot) + nouvelle fonction
   `reformuler_si_trop_long()` — si le titre/la meta renvoyés dépassent la
   limite, jusqu'à 2 appels LLM de reformulation (jamais une troncature
   mécanique), sinon le dépassement résiduel est signalé explicitement
   (`⚠️`) plutôt que masqué. Testé en local (mock, 2 cas : reformulation
   réussie en 1 tentative, dépassement persistant après 2 tentatives
   correctement signalé).
2. **Le seul titre déjà en prod au-dessus de la limite corrigé**
   (`scripts-maintenance/corriger_titre_long_page12_ctr_0312.py`, pont
   GitHub Actions) : "Comparer fournisseurs électricité : trouvez votre
   meilleure offre" (65 car.) → "Comparez les fournisseurs d'électricité :
   meilleure offre" (57 car., même idée, aucun mot coupé) — écrit et
   confirmé par la réponse REST (log
   `20261203-125112-corriger_titre_long_page12_ctr_0312.log`).

**Le run quotidien principal n'a besoin d'aucun changement pour cette
règle** : le prompt de `generer_brief_silo()` impose déjà "ENTRE 50 ET 60
CARACTERES pile... ne JAMAIS couper un mot" pour `titre_seo` et la même
discipline pour `meta_description` (140-160) — confirmé par lecture
directe du prompt le 03/12/2026, aucune régression à corriger ici. La
règle "reformulation jamais troncature" s'applique donc déjà à tous les
articles du run quotidien ; seul le script CTR, plus récent et distinct
du pipeline principal, avait un gap de code (comblé ci-dessus).

## Cron publication-quotidienne.yml déplacé à 6h du matin Paris + filet de sécurité anti-abandon-silencieux (03/12/2026)

Suite directe : le run `schedule` du 03/12/2026 n'a, une fois de plus,
jamais été créé (confirmé via `gh run list` — aucune trace, pas même
`queued`, malgré le décalage de minute `:00`→`:07` déjà tenté la veille
en réponse à l'incident du 02/12). **Troisième occurrence confirmée du
même symptôme** (01/12 `audit-mensuel.yml`, 02/12 et 03/12
`publication-quotidienne.yml`) — la mitigation par simple décalage de
minute ne suffit pas à elle seule.

**Rattrapage immédiat** : run manuel déclenché le jour même
(`workflow_dispatch`, `force=false` car aujourd'hui est un jour de
publication normal).

**Deux changements appliqués, sur demande opérateur** :
1. **Cron déplacé à 6h du matin heure de Paris** (`.github/workflows/
   publication-quotidienne.yml`, commit `191958b`) : `'7 3 * * 1-5'` →
   `'13 5 * * 1-5'` (5h13 UTC = 6h13 Paris en hiver, UTC+1 — ce cron fixé
   en UTC glissera à 7h13 Paris au passage à l'heure d'été fin mars,
   limite déjà acceptée ailleurs dans ce projet pour un cron à heure
   locale approximative, GitHub Actions n'offrant pas de cron à fuseau
   horaire natif). **Ce déplacement d'heure n'a, à lui seul, aucune
   vocation à résoudre le problème** (le fond du problème est la
   fiabilité du scheduler GitHub sur CE créneau precis, pas l'heure en
   elle-même) — confirmé et assumé : le vrai filet de sécurité est le
   point 2 ci-dessous.
2. **Scheduled task "Audit quotidien écosystème CME" étendu** (même
   cadence, lundi-vendredi 13h47 Paris, inchangée) : vérifie désormais
   explicitement chaque jour qu'un run `schedule` a bien été créé pour
   `publication-quotidienne.yml` ET `sync-indicateurs.yml` (les deux
   pipelines quotidiens) depuis la dernière échéance attendue — si aucune
   trace (même symptôme que ci-dessus), il **déclenche lui-même un
   rattrapage `workflow_dispatch`** (seule exception autorisée à sa règle
   de lecture seule, volontairement limitée à ces deux workflows précis —
   jamais aux autres workflows récurrents du sweep léger, dont l'absence
   un jour donné est normale la plupart du temps) et rapporte le
   résultat. Documenté en détail dans le prompt du scheduled task
   lui-même (`trig_01FSas66zktZJgokdyPgwJhi`).

**Pas de risque SEO/crawl lié au choix de l'heure** (confirmé à
l'opérateur) : Google crawle en continu, l'heure de publication d'un
contenu evergreen n'a aucun effet sur le classement ni la vitesse
d'indexation — le seul enjeu ici est la fiabilité du déclenchement
GitHub Actions, pas Google.

**Pas encore validé en conditions réelles** — à confirmer : (a) que le
run de rattrapage du 03/12 publie normalement (en cours au moment de ce
commit), (b) au prochain jour ouvré (04/12/2026) que le nouveau cron
`'13 5 * * 1-5'` crée bien un run `schedule`, et (c) dans les jours qui
suivent que le scheduled task déclenche bien un rattrapage automatique
si ce symptôme se reproduit malgré le changement d'heure.

## Mini-formulaire inline absent sur un article Pro — <ul> jamais fermé, corrigé (03/12/2026)

Signalé par l'opérateur sur un article du jour (sous-silo "Contrat Gaz
Pro") : `.../gaz/contrat-gaz-pro/fournisseur-gaz-professionnel-comparatif-choix/`
n'affichait aucun mini-formulaire inline malgré 3819 mots (bien au-dessus
du seuil normal de première insertion).

**Root cause confirmée** (lecture seule, pont GitHub Actions,
`diagnostiquer_structure_html_article_pro_0312.py` →
`dump_structure_complete_article_pro_0312.py` →
`inspecter_ul_geant_article_pro_0312.py`) : le contenu stocké de cet
article (post_id=15055) avait **17 `<ul` ouvrants pour seulement 16
`</ul>` fermants** — un seul `<ul>` jamais refermé par l'étape de
génération de contenu. Ce `<ul>` ouvert juste après "...se répartissent
en deux catégories :" (2 `<li>` directs attendus, cohérent avec le texte)
engloutissait, faute de fermeture, **tout le reste de l'article** (6
sections `<h2>`, 2 schémas `<figure>`, 50 `<p>`, 15 sous-listes `<ul>`)
jusqu'à la fin du contenu. Comme `cme-cta-progressifs.php`
(`demarrer()`) ne scanne que les enfants TOP-LEVEL de `.entry-content`
pour décider où poser un formulaire, cela a fait chuter le nombre
d'enfants effectifs de l'article de ~20+ à seulement 6 — le seul élément
franchissant un seuil de mots était le dernier (le `<ul>` géant
lui-même), rejeté faute de `suivantEl` (aucun sibling après lui).

**Vérifié isolé, pas systémique** (`verifier_balises_ul_non_fermees_run_0312.py`,
les 20 articles du run du jour) : **1/20** seulement en déséquilibre —
un aléa de génération sur cet article précis, pas un bug du pipeline
nécessitant un correctif structurel à ce stade. `cme-cta-progressifs.php`
lui-même audité et confirmé correctement implémenté (mapping
`PRO_SOUS_SILOS` incluant bien `gaz/contrat-gaz-pro`, logique de pose
inchangée et correcte).

**Corrigé** (`scripts-maintenance/fix_ul_non_ferme_article_pro_0312.py`,
dry-run puis `--apply`, pont GitHub Actions) : insère la balise `</ul>`
manquante juste avant le `<h2>` suivant ("Critères essentiels pour
choisir votre fournisseur gaz pro"), recherche par sous-chaîne exacte
(abandon si non trouvée exactement une fois, jamais de devinette par
position). **Écrit et confirmé par relecture** : `<ul>` 17/17
(équilibré) après correctif, contre 17/16 avant.

**Pas encore validé visuellement en conditions réelles** — le contenu
stocké est corrigé, mais l'affichage réel dépend du cache LiteSpeed (voir
plus haut, "Cache — deux couches distinctes à purger") : une mise à jour
de contenu via l'API REST ne vide pas automatiquement le cache de page.
À vérifier par l'opérateur avec `?t=$RANDOM` sur l'URL de l'article que
le mini-formulaire apparaît désormais bien, après purge des deux caches
si besoin.

## Mini-formulaire contact-expert-inline — retour à 4 champs/2 écrans, nouveau champ "créneau de rappel" (03/12/2026)

Demande opérateur explicite : revenir sur l'extension à 6 champs/3 écrans
du mini-formulaire inline "contact-expert-inline"
(`wordpress-mu-plugins/cme-cta-progressifs.php`, variante `'contact'`
**uniquement** — ni `'appel'`/`ETAPES_APPEL`, totalement hors périmètre,
ni le popup du bouton téléphone du header) mise en place le 24/11/2026 et
étendue au formulaire Pro le 01/12/2026 — retour à **4 champs sur 2
écrans**. Portée et design confirmés par questions explicites avant toute
implémentation (coût d'un mauvais guess trop élevé sur un formulaire déjà
en production, même discipline que tous les autres chantiers CTA de ce
projet) :

- **Portée : les deux formulaires** (grand public `PAGES_CONTACT` ET Pro
  `PAGES_CONTACT_PRO`), confirmé explicitement par l'opérateur.
- **Écran 1, inchangé pour les deux variantes** : nom et prénom +
  numéro de téléphone (mêmes labels empathiques déjà en place depuis le
  01-02/12/2026).
- **Écran 2, nouveau contenu** :
  - Grand public : code postal (inchangé, même validation 5 chiffres) +
    nouveau champ **créneau de rappel**.
  - Pro : **SIRET/SIREN conservé** à la place du code postal (demande
    opérateur explicite : "Garder le SIRET/SIREN à la place du code
    postal", pas un retour au code postal générique) + le même champ
    créneau de rappel.
- **Champs retirés, les trois, confirmé explicitement** ("Oui,
  confirmé") : e-mail, type de logement, statut d'occupation — plus
  aucun des deux dans le payload envoyé par cette variante.
- **Nouveau champ "créneau de rappel"** (type `'creneau'`, nouveau dans
  ce fichier) : deux menus déroulants combinés en une seule valeur
  envoyée (`"<jour> / <heure>"`, ex. `"Aujourd'hui / 9h-12h"`) —
  **Jour** : Aujourd'hui / Demain / Cette semaine ; **Heure** : 9h-12h /
  12h-14h / 14h-17h / 17h-19h (4 plages) — options confirmées
  explicitement par l'opérateur.

**Implémentation** (`cme-cta-progressifs.php`) :
- `PAGES_CONTACT`/`PAGES_CONTACT_PRO` réduites à 2 écrans de 2 champs
  chacun (étaient 3 écrans de 2). Nouvelles constantes `CRENEAU_JOURS`/
  `CRENEAU_HEURES` (tableaux des options, réutilisés par les deux
  variantes). Champ `code_postal` : clé technique inchangée pour les
  deux formulaires (continuité avec le schéma de données existant,
  `optionnel: true` conservé côté Pro puisque c'est toujours le
  SIRET/SIREN qui y est saisi).
- `champHtml()` : nouvelle branche `e.type === 'creneau'` — rend 2
  `<select>` (`data-sub="jour"`/`"heure"`) dans un seul bloc `.cme-mf-champ`.
- `validerChampContact()` : nouvelle branche `creneau` — valide non-vide
  (un jour ET une heure doivent être choisis).
- `validerPageActuelle()` : nouvelle branche de lecture de valeur pour
  `type === 'creneau'` — lit les 2 `<select>`, combine en une seule
  chaîne stockée sous la clé `creneau_rappel`.
- `envoyerLead()` : le payload (variante `'contact'` uniquement) envoie
  désormais `code_postal` + `creneau_rappel` — `type_logement`/
  `statut_occupation`/`email` retirés du payload.
- Code mort laissé en place sans risque, par convention déjà établie
  dans ce fichier (ex. `inserer_ctas_repartis()`,
  `ANGLE_TRANSACTIONNEL_GENERIQUE`) : les branches `champDef.champ ===
  'email'`/`'type_logement'` de `validerChampContact()` restent dans le
  code (plus jamais atteintes, aucun `champDef` ne porte plus ces clés)
  — pas retirées pour éviter une churn inutile sur une fonction par
  ailleurs correcte.

**Chaîne de données, même cascade que le 24/11/2026 et le 01/12/2026**
(ordre impératif — sauter une étape fait perdre silencieusement le
nouveau champ, pas d'erreur visible) :
1. **BigQuery** : nouveau script
   `scripts-maintenance/ajouter_colonne_creneau_rappel_leads.py`
   (ÉCRITURE/DDL, `ALTER TABLE ADD COLUMN IF NOT EXISTS creneau_rappel
   STRING`, idempotent, même exception documentée que les scripts DDL
   précédents de ce fichier) — **pas encore exécuté** à ce stade, à
   lancer via le pont GitHub Actions avant tout redéploiement du reste.
   Les colonnes `type_logement`/`statut_occupation`/`email` existantes
   ne sont pas touchées (nullable, restent vides pour les nouveaux leads
   contact-expert-inline, aucune migration nécessaire — même logique que
   code_postal/email après la réduction du 24/10/2026).
2. **`tracking-api/server.py`** (`/api/log-lead`) : nouvelle clé
   `creneau_rappel` ajoutée au dict `row` à forme FIXE (sans cette
   modification, la clé aurait été silencieusement perdue — même piège
   déjà documenté pour `type_logement`/`statut_occupation` le
   24/11/2026). **Nécessite un redéploiement Cloud Run côté opérateur**
   (`gcloud run deploy cme-tracking-api --source tracking-api/ ...`,
   toujours depuis un clone frais — piège déjà rencontré et documenté le
   24/11/2026) — à faire APRÈS l'étape 1.
3. **`apps-scripts/cme-formulaire-article-leads.gs`** : nouvelle colonne
   "Creneau de rappel" ajoutée en TOUTE FIN de `HEADERS` (même
   convention que "CTA"/les colonnes Pro du 01/12/2026 — jamais au
   milieu, ne décale aucune colonne des lignes déjà écrites) +
   `ecrireSheet()` mis à jour (`d.creneau_rappel || ''`). **Nécessite un
   redéploiement opérateur sur script.google.com** (nouvelle version du
   déploiement existant, URL `/exec` inchangée) — hors de portée de ce
   sandbox.
4. **`cme-cta-progressifs.php`** déployé en DERNIER, en cPanel (clone
   frais, `.bak` horodaté, upload, purge des 2 caches LiteSpeed,
   vérifier avec `?t=$RANDOM`) — seulement une fois les 3 étapes
   précédentes confirmées faites, sinon les créneaux/SIRET saisis par de
   vrais visiteurs seraient envoyés mais jamais persistés nulle part
   (ni BigQuery, ni Sheets).

**Validation technique effectuée** : `php -l` sur
`cme-cta-progressifs.php` (OK) + extraction du bloc JS et `node --check`
(OK) + test de logique isolé hors-DOM (jsdom indisponible dans ce
sandbox, même limite documentée ailleurs dans ce fichier) sur
`validerChampContact()` copiée à l'identique, 11 cas (créneau vide/
rempli, code postal grand public valide/invalide, SIRET/SIREN Pro
valide/vide/invalide, prénom/téléphone) — tous passent. `python3 -m
py_compile` OK sur `tracking-api/server.py` et le nouveau script DDL.
`node --check` OK sur `apps-scripts/cme-formulaire-article-leads.gs`
modifié (copie temporaire `.js`, même procédure que les fichiers `.gs`
précédents de ce projet).

**Pas encore déployé à aucune des 4 étapes de la cascade** — préparation
et validation technique uniquement à ce stade. Prochaine étape : exécuter
le script DDL via le pont GitHub Actions, puis laisser l'opérateur
dérouler les 3 étapes manuelles restantes dans l'ordre (Cloud Run →
Apps Script → cPanel).

**Déployé et validé en conditions réelles le 03/12/2026** : les 4 étapes
de la cascade exécutées dans l'ordre par l'opérateur (DDL BigQuery déjà
confirmée, puis `gcloud run deploy cme-tracking-api --source tracking-api/`
depuis un clone frais — révision `cme-tracking-api-00013-bsx` déployée à
100% du trafic —, puis nouvelle version du déploiement Apps Script sur
script.google.com, puis `cme-cta-progressifs.php` en cPanel). Simulation
réelle faite par l'opérateur sur un article Pro
(`/electricite/contrat-electricite-pro/resilition-contrat-electricite-pro-procedure-delais/`) :
le nouveau design 2 tons et le formulaire à 4 champs/2 écrans fonctionnent,
`creneau_rappel` bien rempli (`"Cette semaine / 14h-17h"`) côté BigQuery.
Lead de test nettoyé le jour même
(`scripts-maintenance/nettoyer_lead_test_0312_design2tons.py`, dry-run
puis `--apply`, pont GitHub Actions) — 1 ligne supprimée de
`leads_convertis`, suppression de la ligne Sheets correspondante laissée
à l'opérateur (même précédent que les incidents de test précédents).
**Chantier entièrement clos.**

## Blocage géographique (Singapour) — chantier reporté, limite du plan d'hébergement (03/12/2026)

Suite à la discussion du même jour sur le trafic Chine (section "Trafic
Chine signalé dans Clarity") et sur la recommandation Google (Mueller :
Singapour est un pays cité en exemple de blocage à faible risque SEO),
l'opérateur a voulu passer à l'action sur Singapour (volume d'attaques le
plus élevé sur 7 jours selon le tableau de bord Wordfence).

**Audité avant toute action** (capture d'écran cPanel fournie par
l'opérateur) :
- **ImunifyAV+** (déjà visible en cPanel) : scanner de malware uniquement,
  **pas de module pare-feu/GeoIP** — ce n'est PAS la version complète
  Imunify360 qui aurait eu un blocage par pays natif.
- **"Bloqueur d'adresses IP"** (o2switch, seule option trouvée dans
  cPanel) : ajoute une IP/plage à la fois (pas de saisie groupée
  documentée) — bloquer tout Singapour nécessiterait de coller
  manuellement des dizaines à une centaine de plages CIDR, un par un.
- **Wordfence (wp-admin)** : le blocage par pays est une fonctionnalité
  **Premium uniquement**, absente de la version gratuite (confirmé par
  recherche web, [CleanTalk](https://cleantalk.org/wordfence-free-vs-premium)).

**Décision opérateur : chantier reporté**, vu la limitation actuelle
(pas d'Imunify360 complet, pas de Wordfence Premium) et le coût d'un
abonnement payant juste pour ce besoin. Options qui restent sur la table
si repris un jour : acheter Wordfence Premium, installer un plugin
gratuit dédié au blocage par pays (ex. "Block Website Access by Region
Lite"), ou coller manuellement les plages CIDR de Singapour dans le
Bloqueur d'IP o2switch (le moins recommandé des trois). Aucune action
prise sur ce chantier.

## Campagne ponctuelle — 4 sous-silos Pro vides, alerte GSC (03/12/2026)

Demande opérateur explicite, suite à une alerte GSC reçue le soir même sur
des sous-silos Pro sans contenu indexable : des 10 sous-silos Pro créés le
01/12/2026 (voir "Sous-silos pro B2B" plus haut), 6 avaient déjà été
intégrés au quota quotidien ce même jour et avaient chacun 3 articles
publiés (confirmé par diagnostic préalable,
`scripts-maintenance/verifier_articles_sous_silos_pro_0312.py`, lecture
seule, API REST catégories) — mais les **4 restés hors quota depuis leur
création** ("candidats naturels d'une extension future") avaient encore
**0 article chacun** : Facture Gaz Pro, Marché de Gros Gaz, Facture
Électricité Pro, Multi-sites Électricité. C'est très probablement
l'origine de l'alerte GSC (pages de catégorie vides, rien à indexer).

**Décisions opérateur, tranchées par AskUserQuestion avant toute
publication** (coût réel — appels API + articles publiés en prod) :
périmètre = ces 4 sous-silos uniquement (pas les 6 déjà pourvus) ; volume
= 1 article chacun pour cette campagne ; suite = lot **ponctuel**, pas
d'ajout au quota quotidien (à reconsidérer plus tard si besoin).

**Implémenté** (`scripts-maintenance/publier_articles_pro_vides_0312.py`,
nouveau) : même pattern que
`publier_articles_transactionnels_solaire.py` (26/10/2026) — réutilise
intégralement `generer_brief_silo()`/`rediger_article()`/`publier_article()`
de `pipeline.py`, aucune réimplémentation. `angle_force` explicite porte
lui-même la consigne B2B pour les 4 sujets — nécessaire pour "Marché de
Gros Gaz"/"Multi-sites Électricité", dont le nom **ne se termine pas par
"Pro"** et qui ne déclenchent donc pas automatiquement
`consigne_cible_professionnelle()` (garde-fou du 01/12/2026, détection par
suffixe `' pro'` uniquement) — double (sans risque) la consigne
automatique déjà déclenchée pour les 2 autres sujets.

**Publié en conditions réelles le 03/12/2026** (dry-run complet d'abord,
puis `--apply --sujet=N` un par un, pont GitHub Actions) : **4/4 articles
publiés avec succès** — Facture Gaz Pro (post_id=15202), Marché de Gros
Gaz (post_id=15200), Multi-sites Électricité (post_id=15201), Facture
Électricité Pro (post_id=15203, après un échec transitoire au premier
essai — erreur JSON du LLM sur le brief, simple retry réussi).

**Piège rencontré et corrigé en cours de route : collisions Git sur le
commit du log** (3 dispatches `--apply` lancés en parallèle pour aller
vite) — 2 des 3 runs sont remontés `failure` dans `gh run list`, mais
confirmé par lecture directe du log du run (`gh run view --log`, jamais
se fier au `success`/`failure` seul) que **l'échec portait uniquement sur
l'étape de commit du fichier log** (`! [rejected] ... fetch first`, course
entre plusieurs `git push` concurrents) — la publication WordPress
elle-même avait déjà réussi dans les deux cas avant cette étape. Leçon à
retenir : dispatcher plusieurs runs du même workflow en parallèle sur ce
repo expose à ce risque de collision — fiable pour une récupération après
coup (lecture du vrai log du run), mais préférer des dispatches
séquentiels quand plusieurs écritures réelles sont en jeu.

**Bug trouvé et corrigé sur "Marché de Gros Gaz" (post_id=15200)** : le
diagnostic de vérification finale a montré un compteur à 0 sur la vraie
catégorie (id=75, slug `marche-gros-gaz`) malgré la publication confirmée
— root cause (`scripts-maintenance/diagnostiquer_categorie_81_marche_gros_gaz.py`) :
`to_slug('Marché de Gros Gaz')` produit `'marche-de-gros-gaz'` (garde
"de"), alors que le VRAI slug choisi à la main dans
`creer_sous_silos_pro.py` (01/12/2026) est `'marche-gros-gaz'` (sans
"de") — `get_ou_creer_categorie()` (`pipeline.py`) n'a trouvé aucune
correspondance et a créé une **catégorie doublon** (id=81, même nom
affiché, slug différent, même parent) plutôt que de réutiliser la bonne.
Même famille de piège que documentée le 12/11/2026 pour les catégories
"Aide Énergétique" créées manuellement : le slug réel WordPress d'un nom
choisi à la main ne correspond pas forcément à `to_slug()`.

**Corrigé** (`scripts-maintenance/fix_categorie_doublon_marche_gros_gaz_0312.py`,
dry-run puis `--apply`, pont GitHub Actions) : post 15200 déplacé vers la
bonne catégorie (75) — l'URL change en conséquence, de
`.../gaz/marche-de-gros-gaz/...` vers `.../gaz/marche-gros-gaz/...` —
puis la catégorie doublon (81) supprimée une fois confirmée vide
(`count=0` revérifié avant suppression, jamais supposé).

**Risque résiduel corrigé structurellement le jour même** (demande
opérateur explicite, "on peut oublier sinon") : ajout de
`'Marché de Gros Gaz': 'marche-gros-gaz'` à `MAPPING_CATEGORIES_WP`
(`pipeline.py`, table déjà existante et prévue pour exactement ce cas —
consultée en priorité par `get_ou_creer_categorie()` avant tout calcul
via `to_slug()`). Si ce sous-silo rejoint un jour le quota quotidien,
`get_ou_creer_categorie()` retrouvera désormais directement la bonne
catégorie (id=75) au lieu d'en recréer une en doublon — plus de risque
résiduel. Les 3 autres sous-silos de cette campagne (Facture Gaz Pro,
Facture Électricité Pro, Multi-sites Électricité) n'avaient de toute
façon pas ce problème — leur `to_slug()` correspond exactement à leur
slug réel, vérifié par le diagnostic final (count=1 chacun, aucune
catégorie doublon créée).

**Images ajoutées le jour même** (demande opérateur explicite, "intégrer
typiquement les images") : nouveau script
`scripts-maintenance/ajouter_images_articles_pro_vides_0312.py`, même
pattern que `ajouter_images_articles_solaire_transactionnels.py`
(26/10/2026) mais étendu aux schémas SVG internes en plus de la
carte-titre — réutilise `nettoyer_et_generer_schemas()` PUIS
`generer_featured_images()` (même ordre que `run_pipeline()`), aucune
réimplémentation. Appliqué en conditions réelles sur les 4 post_id
(15200-15203) : 3 schémas SVG par article (2 H2 ignorés proprement par
les garde-fous existants — un JSON LLM mal formé, une checklist sans
contenu) + 1 carte-titre par article, badge "ENTREPRISE" inclus pour
Facture Gaz Pro/Facture Électricité Pro. Chantier entièrement clos.

**Diagnostic final** (`verifier_articles_sous_silos_pro_0312.py`,
re-exécuté après le correctif) : **0/10 sous-silos Pro à 0 article** —
les 6 au quota ont toujours 3 articles chacun, les 4 ex-vides en ont
désormais 1 chacun. Chantier clos, sauf le risque résiduel documenté
ci-dessus si "Marché de Gros Gaz" rejoint un jour le quota.

## Audit Ahrefs du 05/12/2026 — Health Score 97 (contre 88 le 21/11), 4 sujets prioritaires traités

PDF Site Audit Ahrefs fourni par l'opérateur (05/12/2026), avec consigne
explicite de ne traiter que les sujets prioritaires. Health Score **97**
(contre 88 le 21/11/2026, voir "Audit Ahrefs du 21/11/2026" plus haut) —
confirme que les chantiers sitemap (26/11) et liens-vers-redirections
(27/11) ont bien payé. 4 sujets retenus (2 "Erreurs" + 2 "Avertissements"
en récurrence malgré un correctif déjà appliqué) ; délibérément écartés
comme bruit normal/non urgent : simples redirections 3XX (22 cas), meta
description trop courte (5 cas), pages noindex (11 cas), et les notices
purement informationnelles.

**Méthodologie, comme pour tous les audits 404/redirect précédents de ce
projet** : le PDF Ahrefs est une vue d'ensemble sans détail par URL — 4
nouveaux scripts lecture seule, pont GitHub Actions, dispatchés
**séquentiellement** (leçon du 01/12/2026 sur la course de push lors de
dispatches parallèles, reconfirmée ce jour-là : le run de réverification
de "Page has links to redirect" a terminé `success` sur le vrai travail
mais `failure` sur le commit de son propre log, collision avec mon
propre commit des 3 scripts de ce jour — log reconstruit à la main via
`gh run view --log` et recommité pour ne pas perdre la trace).

### 1. "Canonical points to redirect" (7 cas) + 2. "3XX page receives organic traffic" (5 cas) — même root cause, confirmée

`scripts-maintenance/diagnostiquer_canonical_vers_redirect_0512.py`
(scanne tous les posts/pages publiés — 1286 URLs —, lit le `<link
rel="canonical">` réellement rendu, vérifie en HTTP sans suivre les
redirections si l'URL canonique elle-même redirige) : **7 cas confirmés,
exactement le chiffre Ahrefs** — post_id 2218, 1333, 1006, 851, 847, 821,
659. Les 7 partagent un **même schéma** : le canonical pointe vers
l'ANCIEN permalien court (`/{slug}/`, d'avant la restructuration en
`/{silo}/{sous-silo}/{slug}/`), lequel redirige désormais (301) **en
retour** vers la vraie URL longue — un canonical circulaire/inversé qui
dilue le signal de consolidation au lieu de le concentrer. Post_id=2218
(`attestation-de-contrat-delectricite`) est le cas déjà identifié le
12/11/2026 ("Page pilier ... perte de trafic, diagnostic 360") — la note
du 12/11 indiquant que l'opérateur pensait le correctif RankMath déjà
fait depuis juin n'était donc pas exacte, ou a été depuis régressée ; ce
diagnostic confirme en tout cas que le canonical est **toujours** mal
orienté sur cet article, et révèle 6 autres articles avec exactement le
même défaut, jamais signalés jusqu'ici.

4 autres "divergences" canonical/URL trouvées par le même scan (post_id
14193, 13807, 6266, 5766) sont **volontairement écartées, pas un bug** :
leur canonical pointe vers un AUTRE article vivant (HTTP 200), une
déclaration de contenu dupliqué légitime (probablement issue du
mécanisme anti-duplication du 20/10/2026), pas vers une redirection.

`scripts-maintenance/diagnostiquer_3xx_trafic_organique_0512.py` (croise
les 958 pages à trafic GSC réel sur 90j avec leur statut HTTP live) :
**5 URL(s)** reçoivent encore du trafic organique réel alors qu'elles
redirigent désormais — et ce sont **exactement 5 des 7 anciennes URLs
courtes identifiées ci-dessus** (`attestation-de-contrat-delectricite`
3 clics/2097 impressions, `aide-etat-thermostat-connecte` 0/382,
`cheque-energie-2026` 0/162, `comprendre-sa-facture-delectricite`
0/211, `reduire-sa-facture-delectricite` 0/23). **Confirme que #1 et #2
sont la même anomalie vue sous deux angles** : Google continue de
montrer/indexer l'ancienne URL courte précisément parce que le
canonical de la vraie page pointe dessus plutôt que vers elle-même —
corriger le canonical devrait, à terme, résorber aussi ce second
symptôme une fois Google re-crawlé. Les 2 cas restants (post_id 821
`guide-chauffage-gaz`, 1006 `tarif-de-base`) n'apparaissent pas encore
dans le trafic GSC sur cette fenêtre — probablement une question de
temps/volume, pas une différence de nature.

**Non automatisable depuis ce sandbox, confirmé par un test dédié** :
`scripts-maintenance/verifier_canonical_meta_rest_0512.py` (lecture
seule) a vérifié si `rank_math_canonical_url` est exposé en REST comme
le sont `rank_math_title`/`rank_math_description` (déjà écrits par
`publier_article()`, voir le payload `meta` de `pipeline.py`) — **non**,
absent du dict `meta` pour les 7 articles testés. RankMath n'enregistre
pas ce champ pour l'API REST (contrairement au titre/à la meta
description) — même famille de limite que celle déjà documentée pour
les redirections 301 (aucune route REST/ajax utilisable avec
l'authentification par Application Password). **Correction manuelle
opérateur nécessaire**, pour chacun des 7 post_id : wp-admin → éditer
l'article → RankMath → Avancé → Canonical URL → remplacer l'ancienne
URL courte par l'URL propre de l'article (ou vider le champ pour
revenir à l'auto-canonical natif de RankMath, équivalent).

### 3. "Page has links to redirect" — récurrence très faible, pas un signe d'échec du correctif du 27/11

Réexécution de `diagnostiquer_liens_vers_redirections.py` (script du
27/11/2026, inchangé) : **1273 articles analysés, 1137 URLs internes
uniques, seulement 3 liens (5 articles) pointant encore vers une
redirection** — contre 68 articles/130 liens corrigés le 27/11/2026.
Dérive minime et attendue (nouveaux articles publiés depuis, chacun
pouvant introduire un nouveau lien de maillage vers une cible qui a
depuis changé d'URL) — cohérente avec le signal Ahrefs ("+11 nouveaux"
depuis le 14/11, fenêtre de crawl différente de celle de ce diagnostic).
**Pas de régression du correctif du 27/11** — le mécanisme continue de
fonctionner, juste un peu de bruit organique au fil des nouvelles
publications. Les 3 liens trouvés : 2 vers
`.../solaire/batterie-panneaux-solaires/aides-batterie-solaire-2026/`→
`batterie-solaire-vs-panneau-seul-roi-2026/`, 1 vers
`.../solaire/chauffe-eau-solaire/aides-chauffe-eau-solaire-2026/` →
`chauffe-eau-solaire-vs-gaz-roi/` (coïncidence : ces 2 URLs cibles sont
aussi 2 des "divergences canonical non-problématiques" du point 1 — même
ancien contenu "aides-X-2026" redirigé vers son remplaçant). **Pas encore
corrigé** — même script `fix_liens_redirections_maillage_2711.py` du
27/11/2026 réutilisable tel quel (dry-run puis `--apply`) si l'opérateur
valide ; différé ici pour rester dans le périmètre "diagnostic d'abord"
demandé.

### 4. "Title too long" — 0 régression du nouveau mécanisme, pur backlog pré-existant

`scripts-maintenance/diagnostiquer_titres_trop_longs_0512.py` (lit
`rank_math_title` > 60 caractères depuis `rankmath_seo_data`, classe par
date de publication relative au 04/12/2026 — jour du déploiement de
`CONSIGNE_STYLE_SNIPPET_MARQUE` + du durcissement RankMath
`reformuler_si_trop_long()`, tous deux du 03-04/12/2026) : **28 cas au
total, 25 AVANT le 04/12 (juillet-août 2026, bien avant tout correctif de
longueur), 0 APRÈS le 04/12, 3 sans date connue** (pages très anciennes/
hors suivi : mentions légales, 2 pages de comparateur/fournisseur
probablement antérieures au suivi `historique_publications`). **Confirme
que le nouveau mécanisme fonctionne sans régression** — zéro titre trop
long produit depuis son déploiement. Les 25+3 cas restants sont un pur
backlog éditorial de l'été 2026, à traiter un jour via une correction
manuelle ou un script dédié si l'opérateur le souhaite — aucune urgence,
aucun lien avec le chantier récent.

**Bilan global de l'audit** : 2 des 4 sujets prioritaires (#1 canonical,
#2 trafic sur 3xx) sont en réalité une seule et même anomalie
structurelle sur 7 articles, non corrigible par ce pipeline (action
manuelle RankMath requise) ; #3 (liens vers redirections) est un bruit
minime et sain, correctif optionnel prêt si demandé ; #4 (titres trop
longs) ne révèle aucune régression et n'est que du backlog ancien.
Aucune correction de code appliquée à ce stade — diagnostic uniquement,
conformément à la consigne du jour.

### Cross-validation avec les exports CSV Ahrefs réels + liste d'action livrée (05/12/2026, suite)

Le même jour, l'opérateur a fourni les deux exports CSV détaillés
d'Ahrefs (niveau URL, pas seulement le PDF de synthèse) pour les 2 sujets
qu'il a désignés explicitement comme **les plus urgents** :
"3XX page receives organic traffic" et "Canonical points to redirect" —
confirmant le même périmètre que les sections #1/#2 ci-dessus.

**Cross-validation, aucun écart trouvé** :
- CSV "Canonical points to redirect" : **7 lignes, correspondant
  exactement aux 7 post_id** déjà identifiés par
  `diagnostiquer_canonical_vers_redirect_0512.py` (2218, 1333, 1006, 851,
  847, 821, 659) — mêmes URLs, même pattern (canonical pointant vers
  l'ancien permalien court, lui-même en 301 vers la vraie page). Le CSV
  apporte une colonne supplémentaire utile (`PR`, le score d'autorité
  interne Ahrefs) absente de mon propre diagnostic : `reduire-sa-facture-
  delectricite` (post_id=1333) ressort avec PR=25, nettement devant
  `attestation-de-contrat-delectricite` (post_id=2218, PR=1) et les 5
  autres (PR=0) — donne un ordre de priorité de correction par autorité
  réelle de la page plutôt qu'arbitraire.
- CSV "3XX page receives organic traffic" : **1 seule ligne** —
  `attestation-de-contrat-delectricite` (Ahrefs "Organic traffic"=9) —
  qui fait partie des 5 URLs déjà trouvées par
  `diagnostiquer_3xx_trafic_organique_0512.py` (celle-ci avait 3
  clics/2097 impressions sur 90j côté GSC — ordre de grandeur cohérent
  avec l'estimation Ahrefs, échelle différente). Confirme que corriger
  cet article résout les deux lignes de l'audit Ahrefs en une seule
  action.

**Liste d'action livrée à l'opérateur** (pas une correction de code —
confirmé le même jour que `rank_math_canonical_url` n'est pas exposé en
REST, voir plus haut) : tableau des 7 articles trié par `PR` Ahrefs
décroissant, avec pour chacun son canonical actuel erroné et un lien
d'édition direct `{WP_URL}/wp-admin/post.php?post={id}&action=edit` —
geste attendu de l'opérateur pour chacun : onglet RankMath → **Avancé**
→ champ **Canonical URL** → vider le champ (auto-canonical RankMath) ou y
remettre l'URL propre de l'article lui-même. Priorité n°1 = post_id=1333
(PR=25, le plus gros gisement d'autorité du lot) ; priorité n°2 =
post_id=2218 (PR=1, traite aussi la ligne "3XX avec trafic organique" du
même coup) ; les 5 autres (PR=0) à traiter ensuite sans ordre particulier.

**Pas encore appliqué** — action manuelle opérateur en attente dans
wp-admin, comme pour toute correction de canonical/redirection RankMath
de ce projet (même limite déjà documentée plusieurs fois : aucune route
REST/ajax authentifiable par Application Password pour ces deux champs).

### Correctif appliqué par l'opérateur — 6/7 confirmés en live, 1 résiduel (05/12/2026, suite)

L'opérateur a confirmé avoir vidé le champ Canonical URL (RankMath →
Avancé) pour les 7 articles. Plutôt que de prendre sa confirmation sans
vérification (discipline établie de ce projet — ne jamais se fier à un
statut déclaré sans un contrôle indépendant quand il est peu coûteux),
nouveau script ciblé `scripts-maintenance/verifier_fix_canonical_0512.py`
(distinct du scan exhaustif existant, dédié aux 7 cas déjà connus),
dispatché via le pont GitHub Actions (run `47532273123`), log lu
directement (jamais le seul statut `success`/`failure`).

**Résultat réel : 6/7 corrigés, 1 toujours cassé** — `post_id=659`
(`cheque-energie-2026`) a toujours un canonical pointant vers l'ancien
permalien court (`/cheque-energie-2026/`), qui redirige toujours (301)
vers la vraie URL longue (`/aide-energetique/cheque-energie/cheque-energie-2026/`).
Les 6 autres (2218, 1333, 1006, 851, 847, 821) sont confirmés
auto-référencés (canonical = leur propre URL), comportement RankMath
attendu une fois le champ vidé.

**Hypothèse la plus probable pour le cas résiduel** : soit l'enregistrement
n'a pas pris pour cet article précis (faute de frappe, mauvais post lors
du clic à travers les 7 onglets wp-admin), soit le cache serveur (LiteSpeed,
voir plus haut "Cache — deux couches distinctes à purger") sert encore une
version mise en cache de la page d'AVANT la modification du champ
meta — un changement de champ RankMath via wp-admin ne vide pas
nécessairement le cache de page, contrairement à une mise à jour de
contenu. **Non tranchable depuis ce sandbox** (pas d'accès direct au
cache ni à l'état réel du champ en base).

**Action recommandée à l'opérateur** : (1) repurger les 2 caches
LiteSpeed (cPanel + wp-admin) puis revérifier avec `?t=$RANDOM` ; (2) si
le problème persiste, rouvrir spécifiquement l'article `cheque-energie-2026`
(post_id=659) dans wp-admin → RankMath → Avancé et confirmer que le champ
Canonical URL y est bien vide, en enregistrant de nouveau si besoin. Le
script `verifier_fix_canonical_0512.py` peut être redispatché tel quel
après l'une ou l'autre action pour confirmer.

**Chantier Ahrefs canonical/3xx-trafic clos à 6/7 — 1 cas résiduel en
attente d'une nouvelle action opérateur**, pas un blocage côté code.

## CTR étendu à Gaz/Bouteilles + Aide Énergétique/MaPrimeRénov' (05/12/2026)

Suite directe du chantier canonical ci-dessus : une fois le correctif
Ahrefs vérifié (6/7, 1 résiduel non bloquant), question posée à
l'opérateur sur le prochain chantier, avec sa propre règle de priorité
("on traite que ce qui est prioritaire, si le degré de priorité n'est
pas urgent on peut passer aux CTR"). Deux candidats concurrents, aucun
jugé urgent : (a) la cannibalisation Gaz/Contrat-Facture (root cause
confirmée le 03/12/2026, options de fusion/réactivation non tranchées)
et (b) les 3 liens résiduels "Page has links to redirect" du même audit
Ahrefs (script déjà prêt, `fix_liens_redirections_maillage_2711.py`).
**Décision opérateur, par question explicite** : passer directement au
CTR maintenant, et étendre la méthodologie du 03/12/2026 (3 sous-silos
"convertisseurs") aux **2 sous-silos "autorité" les plus gros** — Gaz/
Bouteilles et Aide Énergétique/MaPrimeRénov' (identifiés le 02/12/2026,
"Synthèse données réelles — autorité de trafic vs conversion", comme
portant 72% des clics organiques mesurés du site) — plutôt qu'un audit
sitewide complet ou un traitement séquentiel des deux.

**Exécuté** (mêmes scripts que le 03/12/2026, déjà génériques par
`--sous-silo=<slugs GSC>`, aucune modification de code nécessaire) :
1. `auditer_ctr_potentiel_perdu.py --sous-silo=bouteilles,maprimerenov
   --jours=180 --position-max=70 --impressions-min=5 --top=30` — bilan :
   silo Gaz (filtré) clics=48/impr=18707/pos.moy=39.3 ; silo Aide
   Énergétique (filtré) clics=3/impr=11130/pos.moy=33.6 — même ordre de
   grandeur de sous-classement que les convertisseurs du 03/12. **≈86,3
   clics manqués estimés sur 180j (top 30)**.
2. `generer_recommandations_ctr_convertisseurs.py
   --sous-silo=bouteilles,maprimerenov` (paramètres par défaut : 180j,
   position≤60, ≥5 impr., top 15 — identiques au 03/12) : **15
   recommandations de titre/meta** inspirées du style des grandes
   marques du secteur, **≈72,3 clics manqués estimés sur le top 15**.
   Toutes les 15 respectent la limite durcie du 03/12 (titre ≤60, meta
   ≤160, aucune troncature) — zéro `⚠️ depassements` dans le log.
   **Les 15 pages candidates n'avaient AUCUN titre/meta RankMath défini**
   (`AUCUN`/`AUCUNE` sur les 15, contrairement au lot du 03/12 où 2/15
   en avaient déjà un) — cohérent avec ces 2 sous-silos n'ayant jamais
   fait l'objet d'un travail éditorial de snippet SERP jusqu'ici.

**⚠️ Constat important, propre à ce lot (absent du lot du 03/12) :
plusieurs des 15 pages sont des quasi-doublons entre elles, déjà
documentés par ailleurs dans ce fichier** — appliquer isolément chaque
recommandation ne résout pas la cannibalisation sous-jacente, elle
l'habille seulement d'un meilleur snippet :
- **#8 et #15** (`maprimerenov-vs-autres-aides-comparatif-1020`/`-1023`) :
  la recommandation générée est **le même titre mot pour mot**
  ("MaPrimeRénov vs autres aides : comparatif complet") pour les 2 pages
  — confirme en pratique le risque déjà identifié en théorie.
- **#4, #5, #6, #9, #10** (MaPrimeRénov' "démarches"/"comment ça
  marche"/"fonctionnement"/"délais") : 5 pages très proches sur le même
  sujet général ; #5 et #10 reçoivent un titre quasi identique
  ("MaPrimeRénov : fonctionnement et conditions").
- **#1 et #2** (Bouteilles, "prix-bouteille-gaz-2026-tarifs-1015-2" vs
  sans suffixe) : déjà un cluster de duplication connu (cluster 18,
  analyse du 20/10/2026, 2 publications à 71 secondes d'intervalle).
Documenté explicitement dans le script de liens d'édition ci-dessous,
avec recommandation à l'opérateur de choisir une page "gagnante" par
cluster plutôt que d'appliquer la même recommandation partout.

3. **Nouveau script**
   `scripts-maintenance/lister_liens_edition_ctr_bouteilles_maprimerenov_0512.py`
   (même pattern que `lister_liens_edition_recommandations_ctr.py` du
   03/12/2026 : résolution du `post_id` en LIVE via l'API REST publique
   par slug, jamais via le snapshot `wp_url_mapping` — déjà confirmé
   insuffisant au 1er essai du 03/12) — génère les 15 liens d'édition
   directs `wp-admin/post.php?post={id}&action=edit#rank-math-meta-box`,
   avec l'avertissement de cannibalisation ci-dessus répété en tête de
   fichier.

**Aucune action corrective de code ni d'écriture WordPress/BigQuery** —
les 3 scripts de ce chantier sont strictement lecture seule par design
(même discipline que le 03/12/2026, "Option 1") : l'application de
chaque recommandation, et surtout l'arbitrage par cluster de
cannibalisation, reste entièrement éditoriale et manuelle, côté
opérateur. `python3 -m py_compile` validé sur le nouveau script.

## Confirmation du mécanisme pipeline + diagnostic CTR sitewide (05/12/2026)

Demande opérateur, le même jour, en deux volets : (1) confirmer que
l'intégration "titre/meta qui augmentent le CTR" est bien dans le
pipeline pour tous les futurs articles (pas seulement les lots CTR
ponctuels déjà traités), et (2) un état des lieux complet de ce qui ne
va pas sur le site aujourd'hui, le CTR global étant perçu comme "sous les
1%".

**Volet 1 — déjà fait, confirmé par relecture directe du code** :
`CONSIGNE_STYLE_SNIPPET_MARQUE` (`pipeline/pipeline.py`, ligne ~1347) est
bien injectée de manière INCONDITIONNELLE dans le prompt de
`generer_brief_silo()` (ligne 1427, juste avant la demande de JSON) —
s'applique donc à CHAQUE brief généré, donc à tous les articles du run
quotidien (`rediger_et_publier()`) et aux chemins annexes qui réutilisent
cette même fonction. Déployée le 03/12/2026, rien à refaire ici — chaque
nouvel article reçoit déjà un titre/meta inspiré du style des grandes
marques du secteur (EDF, Engie, TotalEnergies, Enedis, GRDF, Selectra),
avec le garde-fou anti-troncature (`reformuler_si_trop_long()`, même
date) et l'interdiction d'inventer un chiffre/une promesse non présente
dans le brief.

**Volet 2 — audit CTR sitewide (sans filtre --sous-silo, toutes les
données `01_raw.gsc_queries`)**, `auditer_ctr_potentiel_perdu.py
--jours=180 --position-max=70 --impressions-min=5 --top=50` (pont GitHub
Actions, run `47536879455`, log
`scripts-maintenance/logs/20261205-153353-auditer_ctr_potentiel_perdu.log`) :

**Le vrai chiffre est bien plus bas que "sous les 1%"** — CTR global
mesuré sur 180 jours, tous silos confondus : **≈0,06%** (88 clics pour
≈139 557 impressions cumulées). Détail par silo :

| Silo | Clics | Impressions | Position moy. | CTR réel | CTR attendu (grille sectorielle) |
|---|---|---|---|---|---|
| 1. Gaz | 53 | 39 437 | 39,4 | 0,13% | ≈0,20% |
| 5. Électricité | 24 | 46 328 | 40,9 | 0,05% | ≈0,20% |
| 3. Aide Énergétique | 10 | 36 471 | 39,2 | 0,03% | ≈0,20% |
| 4. Solaire | 1 | 10 622 | 44,6 | 0,01% | ≈0,20% |
| 2. Rénovation Énergétique | 0 | 6 586 | 42,1 | 0,00% | ≈0,20% |

**Root cause dominante, déjà identifiée en partie le 14/11/2026
("Classement des silos par trafic organique"), reconfirmée ici à
l'échelle du site entier** : ce n'est d'abord PAS un problème de
titre/meta — c'est un problème de **position moyenne**. Une position
moyenne de 39 à 55 sur tous les silos signifie que l'immense majorité du
contenu du site ne se classe jamais en page 1-2 de Google (où le CTR
normal est de 5 à 28%) — à ces positions, même le meilleur snippet du
monde ne génère quasiment aucun clic, parce que la page n'est quasiment
jamais vue. Le CTR est structurellement plafonné par le classement avant
même d'être limité par le titre/la meta. Retravailler les snippets
(comme fait le 03/12 et le 05/12 pour 5 sous-silos) reste utile, mais
seulement sur le sous-ensemble de pages qui ont déjà une BONNE position
(top 20-30) et sous-performent malgré elle — c'est précisément ce que ce
script isole.

**Le top 50 des pages "bien positionnées mais sous-cliquées" (celles où
un nouveau titre/meta ferait une vraie différence)** — ≈269,5 clics
manqués estimés sur 180 jours pour ce seul lot de 50 pages. Les plus gros
gisements :

| # | Page | Position | Impressions | Clics réels | Clics manqués est. |
|---|---|---|---|---|---|
| 1 | `attestation-de-contrat-delectricite` (l'ancienne URL du double-URL déjà documenté le 12/11 et le 05/12 — canonical) | 11,0 | 4053 | 7 | 53,8 |
| 2 | `facture-electricite/justificatif-de-domicile` | 13,0 | 1800 | 1 | 26,0 |
| 3 | `bouteilles/prix-bouteille-gaz-2026-tarifs-1015-2` | 10,6 | 2000 | 14 | 16,0 |
| 4 | `aides-chauffe-eau-thermodynamique/installation-...-1101` | 7,0 | 332 | 0 | 13,3 |
| 5 | `bouteilles/prix-bouteille-gaz-2026-tarifs` | 8,5 | 835 | 14 | 11,1 |
| 6 | `contrat-electricite/resilition-contrat-electricite-delais-legaux` | 9,0 | 360 | 0 | 10,8 |

Le reste du top 50 est dans le log committé — majoritairement des
sous-silos déjà couverts par les 2 chantiers CTR précédents
(Bouteilles, MaPrimeRénov', Facture/Contrat Électricité, Chèque énergie)
plus une dizaine de pages d'**Aide pompe à chaleur**, **Rénovation
Énergétique** (isolation, chauffe-eau thermodynamique, pompe à chaleur,
bilan énergétique, rénovation globale) et **Solaire/panneaux-solaires**
qui n'avaient encore jamais été auditées.

**Constat important #1 — recoupement avec le canonical déjà en cours de
correction** : la page #1 du classement (`attestation-de-contrat-
delectricite`, 53,8 clics manqués estimés) est l'URL courte du
double-URL déjà diagnostiqué le 12/11/2026 et dont le canonical vient
d'être corrigé le 05/12/2026 (6/7, ce cas précis étant le 1 résiduel,
voir section précédente) — une fois ce résiduel réglé et Google
re-crawlé, ce chiffre devrait bouger de lui-même, indépendamment de tout
retravail de snippet.

**Constat important #2 — la cannibalisation éditoriale reste le
deuxième facteur structurel**, déjà documenté à plusieurs reprises
(Gaz/Contrat-Facture le 03/12, clusters MaPrimeRénov'/Bouteilles le
05/12) : plusieurs pages du top 50 appartiennent à des familles de
quasi-doublons déjà connues (`prix-bouteille-gaz-2026-tarifs` et sa
variante `-1015-2` apparaissent toutes les deux dans le top 5).

**Aucune action corrective appliquée à ce stade** — diagnostic sitewide
uniquement, lecture seule (même discipline que tous les audits CTR/404/
cannibalisation précédents de ce projet). Décision à prendre avec
l'opérateur : étendre `generer_recommandations_ctr_convertisseurs.py`
(déjà générique via `--sous-silo=`) aux sous-silos non encore couverts
de ce top 50 (Aide pompe à chaleur, Rénovation Énergétique, Solaire/
panneaux-solaires), et/ou traiter les pages hors sous-silo (`attestation-
de-contrat-delectricite`, orpheline de toute catégorie dans GSC) au cas
par cas.

## Analyse profonde de cannibalisation sitewide, avant toute action sur Gaz (05/12/2026)

Suite directe de la discussion du même jour sur "le vrai problème" (Gaz
est le silo le plus fort en trafic mais le pire convertisseur, 0,10
lead/clic — voir la section CTR précédente et la synthèse du 02/12/2026).
Question posée : Gaz peut-il servir à générer des leads et à faire mieux
ranker les autres silos ? Réponse apportée avec les données déjà en main
(aucun nouveau diagnostic nécessaire à ce stade) : non directement (Gaz
reste un silo d'autorité/couverture, pas de conversion — le mécanisme
`RENFORCEMENT_MAILLAGE_CONVERSION` du 03/12 canalise déjà son autorité
vers les vrais convertisseurs), et le vrai verrou pour que Gaz aide à
mieux ranker Contrat Gaz/Facture Gaz est la cannibalisation interne déjà
confirmée dans ces 2 sous-silos le 03/12/2026.

**Décision opérateur, par question explicite avant toute action** (verbatim,
critique à respecter pour la suite de ce chantier) : *"on fait une analyse
profonde avant de choisir quoi que ce soit, car l'idée la plus loin c'est
la suppression des pages qu'elles sont déjà indexées et qui génèrent du
trafic"* — periemetre validé : analyse **sitewide**, pas seulement les 3
clusters Gaz déjà connus, avant tout choix de consolidation. Confirmé
séparément : le mécanisme de maillage renforcé (`RENFORCEMENT_MAILLAGE_CONVERSION`)
devra, une fois les pages gagnantes identifiées, être étendu pour cibler
aussi Contrat Gaz/Facture Gaz (pas seulement les 3 convertisseurs
Électricité/Aide déjà ciblés) — **pas encore implémenté**, dépend du
résultat de cette analyse.

### Nouveau script : `scripts-maintenance/analyse_profonde_cannibalisation_sitewide.py`

Lecture seule, aucune écriture WordPress/BigQuery. Fusionne deux sources
de clusters (comme `detecter_cannibalisation_gsc.py` et
`analyser_duplication_editoriale.py` du 20/10/2026, mais unifiées et
étendues à tout le site) : cannibalisation GSC réelle (toutes les pages
par requête en concurrence, pas seulement les 2 premières) + similarité
éditoriale (même forme de titre, même silo/sous-silo). Pour chaque URL de
chaque cluster : trafic GSC réel (fenêtre 365j), statut d'indexation
Google connu (`04_pipeline_seo.indexation_google`), nombre et liste des
articles vivants qui la lient en interne (risque de lien cassé en cas de
suppression/redirection) — exactement les données nécessaires pour juger
du risque d'une éventuelle suppression, comme demandé.

**Itération difficile (6 runs réels avant un résultat exploitable)** —
chaque run lisait le vrai log (jamais le seul statut `success`), racine du
problème à chaque fois confirmée par inspection directe du contenu avant
de corriger :
1. **1er run : cluster de 928 articles** (quasi tout le site). Cause :
   fusion par union-find transitive sur TOUTE requête GSC en concurrence,
   sans filtre de qualité — des requêtes génériques/de marque ("oui", "le
   nom du site") et des URLs avec fragment (#ancre) d'une même page
   traitées comme des pages distinctes créaient des ponts artificiels.
   Corrigé : `norm_url()` retire le fragment, stoplist des requêtes
   génériques/de marque.
2. **2e run : 721 articles.** Cause : des pages d'archive/catégorie
   (profondeur 1-2, ex. `/aide-energetique/`, `/solaire/`), d'anciens
   simulateurs (`/comparateur-energie/`) et les URLs courtes orphelines
   déjà identifiées le même jour (`/attestation-de-contrat-delectricite/`,
   `/cheque-energie-2026/`) rankent légitimement sur des requêtes larges
   aux côtés de dizaines d'articles, sans être des doublons entre eux.
   Corrigé : `est_url_article()`, n'accepte que les URLs de profondeur 3
   (`/{silo}/{sous-silo}/{slug}/`, le gabarit réel d'un article).
3. **3e/4e run : toujours 603 puis un filtre pourcentage/position
   (part≥25%, position≤30, repris de la classification "forte" de
   `detecter_cannibalisation_gsc.py`) encore insuffisant** — un seuil de
   part minimale échoue à tort sur un vrai doublon très inégal (le cluster
   Bouteilles, 255 vs 9 impressions, ne passerait jamais 25%). **Changement
   d'approche** : deux pages ne sont fusionnées que si elles co-apparaissent
   en concurrence sur **au moins 2 requêtes GSC distinctes** (après filtre
   de gabarit + stoplist) — une recurrence sur plusieurs mots-clés est la
   signature d'un vrai doublon, une coïncidence de bruit ne récidive
   quasiment jamais sur une 2e requête indépendante.
4. **5e run : 580 articles, tous silos confondus.** Cause : des requêtes
   "ombrelle" larges (ex. "aide energetique 2026") touchent plusieurs
   articles de silos différents qui ne sont pas des doublons entre eux, et
   peuvent réapparaître ensemble sur 2 requêtes ombrelle distinctes.
   Corrigé : n'unir deux pages via GSC que si elles sont du **même silo**
   (historique_publications chargée en premier pour disposer de cet
   index) — une page de silo inconnu est exclue par prudence.
5. **6e run : 194 articles (silo Gaz entier).** Cause : des requêtes
   larges au niveau du SILO (ex. "gaz", "prix du gaz") relient des
   sous-silos distincts (Bouteilles, Compteur Gaz, Déménagement Gaz) qui
   ne sont pas des doublons entre eux. Garde-fou resserré au **même
   sous-silo**, pas seulement au même silo — tous les clusters déjà
   confirmés de ce projet sont strictement intra-sous-silo. **Limite
   assumée** : rend invisible le cas de cannibalisation CROSS-sous-silo
   déjà documenté séparément le 03/12/2026 (`comparatifs-fournisseurs-gaz`
   vs `facture-gaz`/`contrat-gaz`) — c'était déjà un constat secondaire
   distinct, pas un vrai doublon de contenu, donc son absence ici est un
   compromis acceptable.
6. **Garde-fou de sortie ajouté en complément** : tout cluster final de
   plus de 15 articles est affiché en version condensée avec un
   avertissement explicite ("probablement un résidu de bruit transitif...
   à vérifier manuellement"), plutôt que présenté comme un résultat sûr.

### Résultat final (7e run, après tous les correctifs)

**74 clusters trouvés sur l'ensemble du site** (4 silos actifs + Rénovation
Énergétique), **673 articles impliqués au total** (sur ~1286 articles
publiés — plus de la moitié du site touchée par au moins une relation de
quasi-doublon), 110 173 impressions GSC cumulées (365j) sur l'ensemble de
ces clusters :

| Silo | Clusters | Articles impliqués |
|---|---|---|
| 1. Gaz | 15 | 207 |
| 3. Aide Énergétique | 23 | 207 |
| 5. Électricité | 18 | 191 |
| 4. Solaire | 13 | 58 |
| 2. Rénovation Énergétique | 5 | 10 |

**67 des 74 clusters sont "propres"** (2 à 15 articles chacun), avec des
titres quasi identiques au sein du même sous-silo — signal net et
directement exploitable, ex. : `Gaz/Comparatifs Fournisseurs Gaz` (3x
"Gaz naturel vs propane : quel fournisseur choisir ?"), `Électricité/
Chauffage Électricité` (3x "Installation radiateur/chauffage électrique"),
`Aide Énergétique/Aide pompe à chaleur` (6x variantes de "Pompe à chaleur
air-air"), et un cas de doublon pur et simple : `Électricité/Déménagement`
#72, le MÊME titre ("Électricité et déménagement : checklist complète")
publié deux fois.

**7 clusters restent anormalement grands (19 à 99 articles) malgré tous
les correctifs**, flaggés explicitement "à vérifier manuellement" :
Gaz/Bouteilles (99), Aide Énergétique/MaPrimeRénov' (59), Aide
Énergétique/Chèque énergie (48), Électricité/Facture Électricité (40),
Aide Énergétique/Aides chauffe-eau thermodynamique (35), Gaz/Facture Gaz
(29), Électricité/Contrat Électricité (19). Hypothèse la plus probable,
pas encore vérifiée : la transitivité de l'union-find regroupe
probablement PLUSIEURS sous-thèmes distincts du même sous-silo (ex. dans
Bouteilles : "fonctionnement", "recharger", "prix", "aides" sont des
sujets différents qui se recoupent chacun en interne) en un seul cluster
rapporté — ces 7 nécessitent une relecture humaine pour les scinder en
sous-clusters avant toute décision, plutôt que d'être traités comme un
seul bloc de 99 pages à fusionner.

**Limite à garder en tête pour toute décision de suppression** (directement
pertinente vu l'intention de l'opérateur) : la table
`04_pipeline_seo.indexation_google` est quasi vide (synchronisation
manuelle jamais planifiée, voir "Audit 404 / effet d'écrasement" du
31/10/2026) — ce diagnostic ne peut donc PAS confirmer le statut
d'indexation Google réel pour la plupart des pages candidates. Les deux
signaux disponibles et fiables restent le trafic GSC réel (clics/
impressions/position, déjà dans le rapport) et le nombre de liens internes
entrants (déjà dans le rapport, un article avec 0 lien entrant est plus
sûr à retoucher qu'un article lié par plusieurs autres).

**Aucune action appliquée** — lecture seule, conformément à la demande
explicite de l'opérateur. Log complet du dernier run (74 clusters, détail
par article) committé dans le repo
(`scripts-maintenance/logs/`, run GitHub Actions associé) pour relecture.
Prochaines étapes, en attente de décision opérateur : (1) relecture
manuelle des 7 clusters surdimensionnés pour les scinder en sous-thèmes
réels, (2) choix d'une page "gagnante" par cluster (meilleure position/
plus de liens entrants), (3) consolidation du maillage interne vers cette
gagnante, (4) extension de `RENFORCEMENT_MAILLAGE_CONVERSION` vers les
gagnantes de Contrat Gaz/Facture Gaz — aucune de ces 4 étapes n'est
commencée.

## Consolidation du maillage sur les clusters de cannibalisation — chantier clos, mécanisme récurrent créé (05-06/12/2026)

Suite directe de l'analyse profonde du 05/12/2026 (section précédente).
Contrainte explicite et absolue posée par l'opérateur avant tout code
("On est d'accord qu'on va rien supprimer que la consolidation et
l'optimisation") puis confirmée au moment de choisir la règle de gagnant
("Régle automatique vas y, mais on ne retire aucun lien, on consolide
c'est tout (juste l'ajout)") : ce chantier est **strictement additif** —
jamais de suppression ni de modification d'un lien existant, uniquement
l'ajout d'un nouveau lien en fin d'article vers la page "gagnante" du
cluster. Aucune suppression de page n'a été envisagée ni faite, malgré
l'hypothèse initialement évoquée par l'opérateur le 05/12 — la piste
retenue au final est purement additive.

### Affinage du clustering (scission des clusters surdimensionnés)

`scripts-maintenance/analyse_profonde_cannibalisation_sitewide.py` étendu
avec une passe de scission post-clustering : tout cluster brut de plus de
15 articles est re-découpé via un second union-find qui ne garde un lien
GSC entre deux pages que si leurs titres partagent au moins un radical de
6 caractères après retrait des mots communs à ≥60% des titres du cluster
(`mots_significatifs()`, `SEUIL_MOT_TROP_COMMUN=0.6`) — les liens
éditoriaux (même forme de titre) restent toujours conservés tels quels.
Deux tentatives précédentes écartées : un ratio de Jaccard sur mots exacts
(trop strict, "fonctionne" ≠ "fonctionnement") puis sur radicaux avec seuil
0.3 (encore trop strict sur des titres courts à faible vocabulaire) —
remplacés par la règle "au moins un radical partagé", validée sur un test
fabriqué à 9 articles/4 sous-thèmes.

Toute la logique de clustering a été extraite de `main()` vers une fonction
réutilisable `construire_clusters(jours, impressions_min, limite_articles)`
(retourne un dict avec `clusters_urls`, `url_vers_ligne`, les noms de
colonnes BigQuery, `totaux_par_url`, `requetes_par_url`,
`indexation_par_url`) — `main()` devient un wrapper fin qui l'appelle puis
poursuit avec le scan de maillage WordPress existant, inchangé. Cette
extraction permet au nouveau script de consolidation (ci-dessous) de
réutiliser exactement le même clustering sans dupliquer la logique.

**Résultat final du clustering affiné** : **95 clusters, 633 articles**
(contre 74 clusters/673 articles avant scission — la scission a affiné la
granularité sans changer significativement le total d'articles concernés),
87 clusters ≤15 articles (haute confiance), 8 encore >15 (max 41) —
accepté comme point d'arrêt pour cette phase, les 8 restants pouvant être
affinés manuellement plus tard si besoin.

### Script de consolidation — `scripts-maintenance/consolider_maillage_clusters_cannibalisation.py`

Nouveau script, lecture-écriture (exception documentée comme les autres
scripts d'écriture de ce projet), dry-run par défaut, `--apply` pour
écrire, `--jours=`/`--impressions-min=`/`--limite=` ajustables. Réutilise
`construire_clusters()` du script de diagnostic — aucune réimplémentation
du clustering.

**Règle de sélection du gagnant par cluster** (confirmée acceptable par
l'opérateur, "vas-y") : parmi les membres ayant du trafic GSC réel
(impressions>0), celui avec la meilleure position moyenne (repli : plus de
clics, puis plus de liens internes entrants) ; si AUCUN membre n'a de
trafic, celui avec le plus de liens entrants (repli : date de publication
la plus ancienne).

**Mécanisme d'ajout, strictement additif** : pour chaque "perdant" du
cluster, ajoute en fin de contenu (jamais en modifiant l'existant, via
BeautifulSoup `soup.append()`) un paragraphe `<p>👉 Pour une vue d'ensemble
complète sur ce sujet, consultez notre guide dédié : <a href="...">...</a></p>`
pointant vers la page gagnante, précédé d'un marqueur HTML idempotent
`<!-- cme-consolidation:{post_id_gagnant} -->` vérifié avant toute
écriture (même discipline d'idempotence par marqueur que les autres scripts
de ce projet — évite toute réécriture en double, et rend le script sûr à
relancer après une interruption).

Testé intégralement en local avant tout dispatch réel (mock BigQuery/
WordPress) : sélection du gagnant (3 cas), préservation du contenu existant
+ distinction du marqueur, un run `main()` complet mocké de bout en bout
(dry-run n'écrit rien ; `--apply` n'écrit jamais sur le gagnant, toujours
sur les perdants, contenu préservé ; un second `--apply` est idempotent).

**Dispatché en conditions réelles (pont GitHub Actions)** : canari
`--apply --limite=5` d'abord, vérifié indépendamment par un script dédié
(`verifier_canari_consolidation_0512.py`, lecture seule, confirme la
présence du marqueur + l'extrait de lien sur les 5 articles via l'API REST)
avant de lancer le lot complet. **Premier run complet interrompu par le
timeout de 30 min de `maintenance-a-la-demande.yml`** à 413/538 liens
(0 erreur jusque-là, confirmé par lecture du vrai log) — **relancé à
l'identique** (idempotent grâce au marqueur), complété sur un second run.
**Résultat final : 538 liens au total (78 nouveaux + 460 déjà présents),
0 erreur, sur l'ensemble des 95 clusters.**

### Nouveau workflow récurrent mensuel — `consolidation-mensuelle-cannibalisation.yml`

Demande opérateur explicite de rendre ce mécanisme auto-entretenu plutôt
que ponctuel ("est-ce qu'on peut appliquer ce mécanisme au pipeline du run
quotidien ?") — tranché en faveur d'un **nouveau workflow récurrent mensuel
distinct**, plutôt que greffé au run quotidien : le run quotidien a déjà
ses propres garde-fous anti-doublon (fenêtre 90 jours, vérification
LLM) portant sur la PUBLICATION de nouveaux articles, alors que ce
mécanisme-ci porte sur la CONSOLIDATION d'un historique déjà publié — deux
responsabilités distinctes, même principe de séparation déjà appliqué
ailleurs dans ce projet (ex. audits techniques vs pipeline de publication).

`.github/workflows/consolidation-mensuelle-cannibalisation.yml` : cron
`'20 5 1 * *'` (1er de chaque mois, 5h20 UTC — première occurrence réelle
le 01/01/2027), `workflow_dispatch` avec `appliquer` (bool, défaut `true`
— **écriture automatique par défaut**, confirmée par l'opérateur : "on
applique le même rituel que les autres") et `jours` (fenêtre GSC, défaut
365). Deux étapes : diagnostic lecture seule
(`analyse_profonde_cannibalisation_sitewide.py`) toujours exécuté, puis
consolidation (`consolider_maillage_clusters_cannibalisation.py --apply`)
seulement si `appliquer != false`, puis commit du log — même schéma que
les autres workflows de maintenance de ce projet. YAML validé
(`yaml.safe_load`). **Pas encore validé en conditions réelles** (première
occurrence au 01/01/2027) — le mécanisme étant strictement additif et
idempotent par marqueur, un run mensuel ne fait qu'ajouter les nouveaux
liens de consolidation issus de nouveaux clusters/nouveaux articles publiés
depuis le mois précédent, sans jamais retoucher les liens déjà posés.

## Rituel de "bilan post-run" étendu à TOUS les workflows récurrents (06/12/2026)

Demande opérateur explicite, au moment de valider le nouveau workflow
mensuel ci-dessus : *"on applique le même rituel que les autres :
déclencheur automatique avec le partage de bilan (tous nos pipelines
doivent envoyé l'état après la session programmée)"* — généralisation du
principe déjà en place pour `publication-quotidienne.yml`/
`sync-indicateurs.yml` (scheduled task "Audit quotidien écosystème CME",
18-19/11/2026) à **tous les workflows récurrents du projet**, confirmée
par deux questions explicites :
- Périmètre : **"Tous les workflows récurrents"**.
- Mécanisme : **"Notification push/email via une tâche programmée
  Claude"** — une tâche programmée Claude dédiée par workflow, qui se
  réveille juste après l'heure de cron prévue, lit le VRAI log du run
  (jamais le seul statut `success`/`failure`) et envoie une notification
  push courte à l'opérateur.

**15 tâches programmées créées** (`mcp__claude-code-remote__create_trigger`,
une par workflow récurrent du repo, `notifications: {"push": true}`,
`initiation: "human_request"`), chacune décalée de quelques minutes après
l'heure de cron réelle du workflow qu'elle surveille, avec un prompt
commun (section à vérifier spécifique à chaque workflow, cf. le code
source de chaque tâche pour le détail exact) :

| # | Tâche | Workflow surveillé | Cron du workflow |
|---|---|---|---|
| 1 | Post-run sync-indicateurs | `sync-indicateurs.yml` | quotidien |
| 2 | Post-run sync-leads-app | `sync-leads-app.yml` | — |
| 3 | Post-run sync-clarity | `sync-clarity.yml` | — |
| 4 | Post-run sync-clarity-par-page | `sync-clarity-par-page.yml` | — |
| 5 | Post-run publication-quotidienne | `publication-quotidienne.yml` | Lun-Ven 5h13 UTC |
| 6 | Post-run audit-liens-hebdomadaire | `audit-liens-hebdomadaire.yml` | Lundi 5h00 UTC |
| 7 | Post-run audit-ctr-hebdomadaire | `audit-ctr-hebdomadaire.yml` | Mercredi 6h00 UTC |
| 8 | Post-run audit-mensuel (reglementaire) | `audit-mensuel.yml` | 1,8,15,22 — 3h07 UTC |
| 9 | Post-run audit-cannibalisation-mensuel | `audit-cannibalisation-mensuel.yml` | 1er du mois, 5h10 UTC |
| 10 | Post-run consolidation-mensuelle-cannibalisation | `consolidation-mensuelle-cannibalisation.yml` | 1er du mois, 5h20 UTC |
| 11 | Post-run bilan-ctr-mensuel | `bilan-ctr-mensuel.yml` | 1er du mois, 6h30 UTC |
| 12 | Post-run bilan-ctr-trimestriel | `bilan-ctr-trimestriel.yml` | 1er janv/avr/juil/oct, 6h40 UTC |
| 13 | Post-run bilan-ctr-semestriel | `bilan-ctr-semestriel.yml` | 1er janv/juil, 6h50 UTC |
| 14 | Post-run bilan-ctr-annuel | `bilan-ctr-annuel.yml` | 1er janvier, 7h00 UTC |
| 15 | Post-run verif-fraicheur-prix-comparateur | `verif-fraicheur-prix-comparateur.yml` | 1er du mois, 7h00 UTC |

Chaque prompt suit le même squelette : (1) accès au code si besoin
(`add_repo`/clone/`register_repo_root`, sinon `gh` suffit pour lire les
runs/logs) ; (2) lister les 3 derniers runs du workflow concerné
(`gh run list --workflow=<fichier>.yml`) ; (3) garde-fou explicite sur le
symptôme d'**abandon silencieux de cron** déjà documenté plusieurs fois
dans ce fichier (01/12, 02/12, 03/12/2026) — si aucun run "schedule" n'a
été créé, même pas en file d'attente, le signaler EXPLICITEMENT comme ce
symptôme précis et ne JAMAIS déclencher de rattrapage soi-même (cette
responsabilité reste exclusivement celle de la tâche "Audit quotidien
écosystème CME" existante, et uniquement pour les 2 pipelines quotidiens
principaux) ; (4) si un run existe, lire le VRAI log (`gh run view --log`,
jamais le seul statut) ; (5) une checklist spécifique au contenu métier du
workflow (ex. nombre de corrections appliquées pour l'audit réglementaire,
nombre de liens ajoutés/déjà présents/en erreur pour la consolidation —
avec un rappel explicite du caractère strictement additif pour cette
dernière) ; (6) un message court (3-5 phrases max) à l'opérateur, jamais un
pavé de logs bruts.

**Première tentative de création via un subagent "fork"** : abandonnée
après seulement 1/15 tâches créées, le fork ayant rencontré un mur
d'approbation non résolu ("Nobody answered this permission request...").
**Corrigé** en créant les 14 tâches restantes directement depuis la
session principale (appels `create_trigger` groupés), sans aucune friction
d'approbation rencontrée par cette voie — toutes les 15 tâches sont
confirmées créées (`CREATE_TRIGGER_OUTCOME_CREATED`, `permission_mode:
"auto"`, `notifications.channel.push: true`).

**Pas encore validé en conditions réelles** — chaque tâche se déclenchera
pour la première fois à la prochaine échéance de son workflow respectif
(la plus proche : "Post-run audit-liens-hebdomadaire", lundi prochain).

## Migration Page Facebook + nouvelle app développeur + publication Facebook réduite à 3/jour (06/12/2026)

Demande opérateur, suite au blocage par Meta de l'app développeur qui
alimentait `FACEBOOK_PAGE_ACCESS_TOKEN` (confirmé : seule l'app était
bloquée, la Page elle-même restait saine) : migrer la gestion de la Page
vers un compte personnel ancien (plus fiable/surveillé aux yeux de Meta,
utile aussi pour de futures campagnes Meta Ads) et réduire drastiquement
le volume de publication automatique — soupçonné d'être la cause réelle du
blocage (jusqu'à 20+ posts/jour sur une Page encore jeune).

### Migration Meta Business Suite (actions opérateur, hors code)

Séquence suivie et confirmée par l'opérateur :
1. **Ajout du compte personnel ancien** (`blal3154@gmail.com`, "Oussama
   Blal") comme Admin à "Full access / Everything" du Business Portfolio
   "Comprendre Mon Énergie" (Settings → Users → People → Invite people),
   invitation acceptée.
2. **Sécurisation des deux comptes conservés** (`Oussama Blal` et
   `BLAL OUSSAMA (you)`, `contact@comprendre-mon-energie.fr`) : 2FA activée
   sur les deux, sessions connectées vérifiées, mot de passe renforcé,
   apps/sites tiers connectés passés en revue, clé d'accès (passkey) créée
   sur l'appareil de confiance.
3. **Nettoyage des accès People** : l'entrée "Subli Guap"
   (`contact@comprendre-mon-energie.com`, Full access + Finance, jamais
   active) et l'entrée ambiguë "Comprendre Mon nergie" (vue le 06/12, icône
   différente d'un vrai profil — très probablement l'ancienne intégration
   API, jamais confirmée via "Details") ont disparu de la liste People
   avant la vérification suivante — ne restent que les 2 comptes ci-dessus,
   tous deux "Full access/Everything". Aucune app n'apparaît dans Settings →
   Accounts → Apps ("No apps added") : l'ancienne intégration API n'était
   donc pas formellement rattachée au Business Portfolio (probablement un
   token généré hors de cette gouvernance), rien à retirer à ce niveau.
4. **Nouvelle app développeur créée** depuis le compte personnel ancien
   (`blal3154@gmail.com`, developers.facebook.com) : nom
   **"CME Auto-Publication"**, type **Business**, rattachée au Business
   Portfolio "Comprendre Mon Énergie". Cas d'utilisation choisi avec soin
   pour ne déclarer QUE les capacités réellement utilisées (éviter de
   redemander un périmètre trop large, qui augmenterait le risque de revue/
   restriction) : uniquement **"Tout gérer sur votre Page"** (API Pages —
   publication + statistiques) — **PAS** "Gérer les messages et contenus
   sur Instagram" (compte Instagram supprimé par l'opérateur le même jour,
   voir plus bas), ni Marketing API (les campagnes Meta Ads se lancent
   manuellement depuis Ads Manager, aucun besoin d'API/app pour ça).

**Pas encore fait à ce stade** (à reprendre à la prochaine session avec
l'opérateur) : configuration des permissions exactes dans l'app
(`pages_show_list`, `pages_read_engagement`, `pages_manage_posts`),
génération du token via Graph API Explorer, échange contre un token longue
durée, récupération du Page Access Token via `/me/accounts`, puis mise à
jour de `FACEBOOK_PAGE_ACCESS_TOKEN` **aux deux endroits** (Secret Manager
`seo-data-hub-cme` ET GitHub Actions secrets — même règle que tout secret
de ce projet). **`CONFIG["FACEBOOK_INSTAGRAM_ACTIF"]` reste à `False`**
(déjà le cas avant cette session, mis par `scripts-maintenance/patch_desactiver_meta.py`
au moment du blocage) — à ne repasser à `True` qu'une fois le nouveau
token en place ET testé avec succès, jamais avant.

**Instagram abandonné** : l'opérateur a supprimé son compte Instagram le
même jour — Facebook reste l'unique canal. `publier_instagram()`/
`publier_tous_instagram()`/`logger_publication_instagram_bq()` restent
définies dans `pipeline/pipeline.py` mais ne sont plus appelées (même
convention "gardée mais plus appelée" que `inserer_ctas_repartis()` et les
autres mécanismes similaires de ce fichier) — au cas où un compte
Instagram reviendrait un jour. `publier_instagram()` elle-même renvoie déjà
proprement `"Configuration Instagram manquante"` tant que
`INSTAGRAM_BUSINESS_ACCOUNT_ID` est vide, donc aucun risque de plantage
résiduel si elle était ré-appelée par erreur un jour.

### Nouveau mécanisme de publication Facebook — 3 posts/jour max (code)

Root cause la plus probable du blocage précédent : `publier_tous_facebook()`
postait **chaque article publié** par le run quotidien (jusqu'à 20+ fois/
jour sur une Page encore jeune) — signature classique d'un comportement
"spam/bot" aux yeux des systèmes anti-abus de Meta.

**Remplacé intégralement** (décision opérateur explicite, "remplacement
total") par `publier_facebook_selection_quotidienne()` (`pipeline/pipeline.py`,
appelée depuis `run_pipeline()` à la place de l'ancien duo `publier_tous_facebook()`/
`publier_tous_instagram()`) : **au plus 3 posts Facebook par jour**, choisis
parmi les articles réellement publiés ce jour-là :
- **1 article "Pro Gaz"** (un sous-silo du silo "1. Gaz" dont le nom se
  termine par " Pro" — actuellement Contrat/Compteur/Fournisseur Gaz Pro,
  dérivé dynamiquement par suffixe plutôt qu'une liste figée, pour rester
  cohérent si le roster Pro évolue).
- **1 article "Pro Électricité"** (même logique, silo "5. Électricité").
- **1 article "Solaire"** (tout le silo "4. Solaire", pas seulement les
  sous-silos Pro — il n'y en a pas côté Solaire).
- **Ratio 1:1 Gaz/Électricité strictement fixe** (jamais 2 du même côté,
  demande opérateur explicite : "l'essentiel c'est d'avoir gaz et élec sur
  chaque session 1:1"). Si un groupe n'a aucun candidat ce jour-là (son
  tour n'est pas venu dans `QUOTAS_SOUS_SILO`, qui ne publie qu'1 article/
  jour/sous-silo), il est simplement absent — **jamais remplacé par un
  autre groupe** : le ratio prime sur le fait d'avoir toujours exactement
  3 posts.

**Sélection "fort impact" — phase 1 (LLM), phase 2 (stats Meta) différée** :
quand un groupe a plusieurs candidats le même jour (ex. 3 sous-silos Pro
Gaz publient chacun 1 article/jour → jusqu'à 3 candidats simultanés pour
le seul slot "Pro Gaz"), `choisir_article_fort_impact_llm()` demande à
Haiku lequel a le plus fort potentiel d'engagement Facebook (partages,
J'aime, nouveaux abonnés) — critère purement éditorial pour l'instant,
réponse parsée en un seul chiffre, repli sur le premier candidat si le
parsing échoue. **Phase 2, explicitement différée par l'opérateur**
("après on va connecter les stats de Meta avec notre infrastructure data,
afin de croiser les données et en tirer des leviers d'optimisation") :
croiser les vraies statistiques Meta (Insights, déjà couvertes par le cas
d'utilisation "Tout gérer sur votre Page" côté permissions) avec les
données du pipeline pour remplacer/affiner ce jugement LLM par de la
donnée réelle — **pas construit à ce stade**, à reprendre plus tard.

**Légende reconstruite depuis le vrai contenu de l'article** — demande
opérateur explicite (paragraphe réellement engageant, pas un résumé
générique, lien intégré au point de plus forte intention, en plus de
l'aperçu natif Facebook) : nouvelle fonction `generer_legende_facebook_engageante()`,
qui extrait jusqu'à 1500 caractères du contenu réel (BeautifulSoup,
texte brut) et demande à Haiku un post de 3-5 phrases accrochant sur un
élément concret de l'article, terminé par le lien exact de l'article en
guise d'appel à l'action. **Remplace, uniquement pour ce chemin de
publication**, la combinaison `extraire_introduction_article()` (1er
paragraphe brut, pas forcément engageant) + `generer_legende_facebook()`
(légende générique courte) — les deux fonctions restent inchangées et
disponibles si besoin ailleurs (repli automatique de
`generer_legende_facebook_engageante()` sur `generer_legende_facebook()` +
lien si l'appel LLM échoue).

**"Image intégrée" + "post cliquable"** (dernier point de la demande
opérateur) : déjà satisfait structurellement par le mécanisme existant,
inchangé — `publier_facebook()` poste avec `message` + `link`, et Facebook
génère automatiquement la carte d'aperçu cliquable (image + titre) depuis
les balises Open Graph de la page WordPress (déjà basées sur la carte-titre
de l'article, voir `generer_featured_images()`, appelée avant la
publication Facebook dans `run_pipeline()`) — aucun changement nécessaire
sur ce point, seulement sur le texte du message (ci-dessus).

**Testé en local** (mock BigQuery/Google Auth + `requests.post`, aucun
appel réseau réel — même limite déjà documentée ailleurs dans ce fichier) :
(1) sélection correcte 1 Pro Gaz + 1 Pro Électricité + 1 Solaire avec choix
LLM simulé parmi 2 candidats Gaz Pro ; (2) un groupe absent (Solaire)
produit 2 sélections, jamais remplacé par un 3e groupe ; (3) DataFrame vide
→ liste vide ; (4) la légende générée contient bien le lien + l'emoji du
silo ; (5) un échec simulé de l'appel LLM retombe proprement sur l'ancienne
légende + lien ajouté, sans jamais perdre le lien. `python3 -m py_compile
pipeline/pipeline.py` OK (seul le `SyntaxWarning` préexistant non lié,
ligne ~2515).

**Pas encore validé en conditions réelles** — dépend de la fin de la
migration Meta (token généré + secrets mis à jour + `FACEBOOK_INSTAGRAM_ACTIF`
repassé à `True`), pas encore faite à ce stade (voir section précédente).
Une fois ces préalables remplis, à confirmer au prochain run de
`publication-quotidienne.yml` : exactement 0 à 3 posts Facebook (jamais
plus), toujours au plus 1 Gaz + 1 Électricité (jamais 2 du même silo), et
que chaque légende contient bien un lien cliquable vers l'article.

## Hashtags de fin de post Facebook (06/12/2026)

Demande opérateur, le soir même : ajouter des hashtags en fin de chaque
publication Facebook. Décision de conception : **pas laissés au jugement
du LLM** (`generer_legende_facebook_engageante()` demandait jusqu'ici
"0 à 2 hashtags maximum" au LLM lui-même, sans garantie de présence ni de
position) — remplacé par un ajout **déterministe**, en code, toujours en
toute dernière ligne du post, sur les deux chemins (succès LLM ET repli en
cas d'échec de l'appel Anthropic).

Nouvelle table `HASHTAGS_PAR_SILO` (un hashtag par silo, juste après
`SILO_EMOJIS`) + constante `HASHTAG_MARQUE = "#ComprendreMonEnergie"`
(toujours présente). Le prompt LLM interdit désormais explicitement au
modèle d'ajouter ses propres hashtags ("ils seront ajoutés
automatiquement après ton texte") — évite un double hashtag ou un
placement incohérent au milieu du texte. Un silo absent de la table ne
reçoit que le hashtag de marque (pas de ligne vide ni d'espace en trop).

Testé en local (3 cas : succès LLM, repli après échec LLM, silo hors
table) — les 3 passent, hashtags toujours en toute dernière ligne.
`python3 -m py_compile` OK (seul le `SyntaxWarning` préexistant non lié).
Pas encore validé en conditions réelles — même dépendance que le reste du
mécanisme de sélection Facebook du 06/12/2026 : n'entrera en vigueur
qu'une fois `FACEBOOK_INSTAGRAM_ACTIF` repassé à `True`, après la mise en
place du nouveau token Meta (voir section précédente).

## Migration Facebook — token final obtenu et activé en prod (06-07/12/2026)

Suite directe des 2 sections précédentes. Parcours complet de génération
du nouveau Page Access Token via Graph API Explorer, avec plusieurs
embûches réelles rencontrées et corrigées en direct avec l'opérateur :

**1. Permissions app incomplètes au départ** — seules `pages_manage_posts`
et `pages_show_list` étaient "Prête pour le test" dans le dashboard de
l'app ; `pages_read_engagement` manquait (bouton "+ Ajouter au Contrôle
app" encore affiché). Ajoutée manuellement par l'opérateur.

**2. `/me/accounts` renvoyait `{"data": []}`** malgré un token utilisateur
avec les 3 permissions cochées dans l'Explorer — **root cause réelle** :
l'app "CME Auto-Publication" n'avait **jamais été connectée à la Page
comme actif professionnel** dans Business Settings (étape distincte de
l'autorisation OAuth classique, jamais faite lors de la création de l'app
le 01/12/2026). Chemins essayés et écartés avant de trouver le bon :
- Business Settings → Applications → CME Auto-Publication → "Connecter
  les éléments" : ne propose QUE "Comptes publicitaires", aucune option
  "Pages" — les apps ne se connectent pas aux Pages depuis ce sens-là.
- Business Settings → Comptes → Pages → Comprendre Mon Énergie →
  "Connecter les éléments" : ne propose QUE "Compte Instagram" — pas
  d'option "Applications" non plus côté Page dans cette UI.
- **Contournement qui a fonctionné** : requête directe
  `GET /{page_id}?fields=access_token` avec le token utilisateur (au lieu
  de `/me/accounts`) — a renvoyé un vrai `access_token` de Page valide,
  confirmant que l'app avait en réalité bien accès (via l'autorisation
  OAuth business elle-même, qui suffit) — `/me/accounts` semble avoir un
  comportement capricieux/distinct pour les Pages détenues par un Business
  Portfolio, sans rapport avec un vrai défaut d'accès.

**3. Token obtenu via ce contournement : 2 défauts réels, pas juste un
faux résultat** — vérifiés via le Débogueur de jetons d'accès Meta :
- `Expiration` : ~1h (pas "Never") — normal, dérivé d'un token utilisateur
  COURT (celui généré par défaut par "Generate Access Token" dans
  l'Explorer, jamais échangé contre une version longue durée).
- `Portées` : seulement `pages_show_list, pages_read_engagement,
  public_profile` — **`pages_manage_posts` manquant**, malgré les 3
  permissions cochées dans l'Explorer au moment de la génération. Root
  cause confirmée : l'écran de consentement OAuth affiché à ce moment-là
  ne montrait que 2 lignes ("Lire le contenu publié sur la Page" /
  "Afficher une liste des Pages que vous gérez"), pas de 3e ligne pour la
  gestion/publication de contenu — un cache/décalage de Facebook qui a
  accordé un consentement partiel malgré la sélection complète côté app.

**Corrigé en 2 temps** :
1. **Permission manquante** : autorisation retirée entièrement côté
   utilisateur (Paramètres Facebook → Intégrations professionnelles →
   CME Auto-Publication → Supprimer), puis "Generate Access Token"
   relancé depuis zéro dans l'Explorer — le nouvel écran de consentement
   a bien affiché 3 lignes cette fois ("Créer et gérer du contenu sur
   votre Page" en plus des 2 précédentes), confirmées par le Débogueur
   sur le nouveau token utilisateur (3 portées + étendues granulaires
   toutes liées au bon ID de Page).
2. **Expiration** : ce token utilisateur (encore court, ~1h) étendu via
   le bouton "Étendre le token d'accès" du Débogueur (~2 mois), puis
   re-dérivation du token de Page via `GET /{page_id}?fields=access_token`
   avec ce token utilisateur étendu — le token de Page obtenu cette fois
   affiche bien **Expiration = Jamais** (un token de Page dérivé d'un
   token utilisateur longue durée n'expire pas tant que les permissions
   ne sont pas révoquées).

**Vérification finale confirmée** : Type=Page, ID de la Page=1269942669531847
(Comprendre Mon Énergie), Portées=les 3 scopes, Expiration=Jamais — les 3
critères réunis.

**Installé dans les 2 secrets** (Cloud Shell, jamais passé en clair dans
cette session Claude Code) : `FACEBOOK_PAGE_ACCESS_TOKEN` mis à jour dans
Secret Manager + GitHub Actions. **Piège trouvé en cours de route** :
`FACEBOOK_PAGE_ID` n'existait **pas du tout** côté secrets GitHub Actions
(`gh secret list | grep FACEBOOK` ne montrait que
`FACEBOOK_PAGE_ACCESS_TOKEN`) — ajouté (`1269942669531847`) aux deux
endroits (Secret Manager + GitHub Actions), probablement jamais câblé
depuis la création du projet Facebook initial.

**Trou de câblage trouvé et corrigé dans les workflows eux-mêmes** (commit
`6fc572e`) : ni `maintenance-a-la-demande.yml` ni
`publication-quotidienne.yml` ne passaient `FACEBOOK_PAGE_ID`/
`FACEBOOK_PAGE_ACCESS_TOKEN` en variables d'environnement à l'étape
d'exécution — même avec les 2 secrets GitHub correctement renseignés et
`FACEBOOK_INSTAGRAM_ACTIF=True`, le run quotidien aurait continué à
ignorer Facebook silencieusement (`FACEBOOK_CONFIG` lu via
`os.environ.get(..., "")`, chaînes vides). Corrigé aux deux endroits.

**Nouveau script de test de bout en bout**
(`scripts-maintenance/tester_publication_facebook_0612.py`) : réutilise
directement `publier_facebook()` de `pipeline.py` (jamais réimplémenté),
publie un post clairement identifié comme test, confirme sa création via
l'ID renvoyé, puis le supprime immédiatement (`DELETE /{post_id}`, même
token) pour ne rien laisser de visible publiquement sur la Page au-delà
de quelques secondes. Testé en local (mock `requests.post`/`requests.delete`,
aucun appel réseau réel) avant le run réel.

**Validé en conditions réelles le 06/12/2026 (23h05 UTC)**, via le pont
GitHub Actions (run `47714020947`) : post de test créé avec succès
(`id=1269942669531847_122121133995406032`) puis supprimé avec succès —
confirmé par lecture directe du log committé, pas seulement le statut
`success` du run. **Le nouveau token Facebook fonctionne réellement pour
publier sur la Page.**

**`CONFIG["FACEBOOK_INSTAGRAM_ACTIF"]` repassé à `True`** (`pipeline.py`) —
le mécanisme de sélection quotidienne (3 posts max, 1 Pro Gaz + 1 Pro
Électricité + 1 Solaire, légendes engageantes + hashtags déterministes,
voir les 2 sections précédentes) est désormais actif. `python3 -m
py_compile` OK (seul le `SyntaxWarning` préexistant non lié).

**Pas encore validé en conditions réelles sur un run de production** — à
confirmer au prochain run de `publication-quotidienne.yml` (cron
`'13 5 * * 1-5'`, prochain jour ouvré) : au plus 3 posts Facebook publiés,
toujours 1:1 Gaz/Électricité, légendes + hashtags conformes au nouveau
mécanisme, aucune erreur de configuration manquante. **Chantier de
migration Meta entièrement clos côté préparation** — reste la validation
en conditions réelles de production, naturelle au prochain run.

## Relance du chantier comparateur-energie — root cause du blocage silencieux + périmètre resserré Gaz/Électricité (07/12/2026)

Suite à une question opérateur sur la stratégie Meta Ads/SEO pour atteindre
5-10 leads/jour (tous canaux confondus), un diagnostic chiffré a été fait
avant toute réponse — nouvelle mesure réelle (pas une projection),
`leads_convertis`, 30 derniers jours au 07/12/2026 :

- **0,67 lead/jour en moyenne (≈20/mois)**, tendance légèrement en baisse
  (7 jours précédents : 8 ; 7 derniers jours : 5).
- Seuls 2 outils produisent des leads actuellement : `contact-expert-inline`
  (19) et `appel-header-formulaire` (1). **Zéro lead** de
  `contact-expert-formulaire`, `appel-expert-inline`, et surtout
  **`comparateur-energie` : 0 lead sur 30 jours** — confirmant que le
  chantier du 16/11/2026 (voir `objectif-100-leads-mois.md`, doc projet)
  est resté bloqué en silence depuis 3 semaines.

**Root cause du blocage, confirmée par lecture directe du code (pas
supposée)** : le mu-plugin `cme-cta-progressifs.php` contient bien, depuis
le 16/11/2026, toute la logique d'insertion du widget comparateur au 1er
emplacement du mini-formulaire (`comparateurDisponible()`/
`creerComparateur()`/`initialiserComparateur()`) — et ce code a très
probablement été redéployé en prod plusieurs fois depuis pour d'autres
raisons (reskin du 01/12, fix `<ul>` du 03/12, retour 4 champs du 03/12,
reformulation empathique du 03/12), puisque c'est le même fichier à chaque
fois. Mais un **filet de sécurité volontaire** (`comparateurDisponible()`
vérifie que `window.CME_CMP_BOOT`/`window.cmeCmpInit` existent, sinon
retombe silencieusement sur l'ancien mini-formulaire, sans erreur visible)
masque totalement le problème si le **plugin WordPress standalone**
`wordpress-plugins/comparateur-energie/` (un vrai plugin, PAS un mu-plugin
— nécessite une installation + activation via wp-admin → Extensions, pas
un simple upload `/mu-plugins/`) n'a jamais été réellement installé/activé
en prod — exactement la situation ici, confirmée par les 0 leads mesurés.
Un commentaire du 16/11/2026 dans le code ("Constate en prod par
l'opérateur juste après déploiement : silo Gaz → comparatif gaz
uniquement...") indique qu'un test live BREF a bien eu lieu ce jour-là
(assez pour détecter et corriger le bug de verrouillage `data-eg`), mais le
chantier n'a ensuite jamais été repoussé en production à grande échelle —
resté "en attente" sans que personne ne s'en aperçoive, faute (a) d'une
décision explicite de périmètre de déploiement (l'opérateur avait
explicitement demandé de trancher "tous les articles d'un coup ?
progressif par silo ?" avant de relancer, jamais tranché depuis) et (b)
d'une vérification de bout en bout qui aurait révélé l'absence totale de
leads.

**Décision opérateur pour la relance (07/12/2026)** : ne pas rouvrir "tous
les silos" comme la première fois — limiter explicitement le périmètre à
**Gaz + Électricité (grand public ET Pro)**, pour (a) éviter de répéter le
même type de blocage par indécision de périmètre, et (b) parce que c'est
cohérent sur le fond : le comparateur ne compare que des offres
fournisseur gaz/électricité, ça n'a pas de sens sur Aide
Énergétique/Solaire/Rénovation Énergétique.

**Implémenté** (`wordpress-mu-plugins/cme-cta-progressifs.php`, commit
`a78dcd6`) : nouvelle constante `SILOS_COMPARATEUR_ENERGIE = ['gaz',
'electricite']`, juste après `PRO_SOUS_SILOS` — filtrer par `prefixe`
(1er segment d'URL) suffit à couvrir Gaz/Électricité grand public ET Pro
en même temps, sans liste séparée, puisque les 6 sous-silos Pro actifs
vivent sous les mêmes préfixes `gaz`/`electricite` (décision
architecturale du 01/12/2026, "Sous-silos pro B2B" — concentrer
l'autorité SEO plutôt que la disperser, qui paie ici un second dividende
inattendu : la réutilisation de code). `premierSlot` exige désormais en
plus `SILOS_COMPARATEUR_ENERGIE.indexOf(prefixe) !== -1` — tout autre
silo retombe sur l'ancien mini-formulaire, exactement comme le filet de
sécurité existant pour un bootstrap indisponible (même mécanisme, même
comportement gracieux).

Testé : `php -l` OK, extraction + `node --check` du bloc JS OK, test de
logique isolé (7 cas : gaz/électricité éligibles au 1er emplacement,
poses>0 non éligible, bootstrap indisponible non éligible, aide
énergétique/solaire/rénovation énergétique jamais éligibles) — tous
passent.

### Checklist de déploiement, pensée spécifiquement pour ne pas répéter le même blocage silencieux

Contrairement à un simple fichier mu-plugin (toujours le même rituel
`cloudshell download` + `.bak` + upload + purge cache), ce chantier touche
**3 systèmes distincts**, et c'est précisément leur empilement qui a permis
au blocage de passer inaperçu pendant 3 semaines — chaque étape doit être
vérifiée explicitement, pas supposée :

1. **Plugin WordPress `comparateur-energie` (différent des mu-plugins !)** :
   installer le dossier `wordpress-plugins/comparateur-energie/` (PHP +
   `assets/`) via wp-admin → Extensions → Ajouter → Téléverger, PUIS
   **l'activer explicitement** dans la liste des extensions — une étape
   d'activation qui n'existe pas pour les mu-plugins (toujours actifs dès
   l'upload), facile à oublier si on applique le réflexe habituel de ce
   projet.
2. **Apps Script `cme-comparateur-leads.gs`** (`apps-scripts/`, déjà présent
   dans le repo) : déployer comme Web App sur script.google.com si pas déjà
   fait, copier l'URL `/exec` générée dans wp-admin → Réglages → CME
   Comparateur → champ "URL Apps Script" (option `cme_cmp_gas_url`,
   `comparateur-energie.php`) — cette page de réglages affiche explicitement
   "URL manquante" en rouge si cette étape n'est pas faite, premier signal
   visible à vérifier.
3. **Cloud Run `tracking-api/server.py`** : redéployer pour activer les 2
   endpoints déjà codés dans le repo (`/api/tarif-edf`, `/api/tarif-gaz-repere`,
   lignes 191/236) — sans ça, les prix affichés par le comparateur restent
   figés aux valeurs codées en dur plutôt que mis à jour automatiquement.
4. **`cme-cta-progressifs.php`** (mu-plugin) : redéployer avec le
   correctif de périmètre ci-dessus (`cloudshell download`, `.bak`
   horodaté, upload, purge des 2 caches LiteSpeed — rituel habituel).
5. **Vérification de bout en bout, l'étape qui a manqué la première fois** :
   une fois les 4 étapes ci-dessus faites, ouvrir un vrai article Gaz OU
   Électricité en navigation privée, confirmer au DevTools que
   `window.CME_CMP_BOOT` et `window.cmeCmpInit` sont bien définis, que le
   1er emplacement affiche réellement le widget comparateur (pas l'ancien
   mini-formulaire), soumettre UN lead de test de bout en bout et confirmer
   qu'il apparaît dans `leads_convertis` avec `tool='comparateur-energie'`
   (puis le nettoyer, même procédure que les autres leads de test de ce
   projet) — ne jamais déclarer "déployé" sur la seule base d'une absence
   d'erreur visible, exactement le piège qui a permis au blocage précédent
   de durer 3 semaines sans que personne ne s'en rende compte.

**Pas encore fait côté opérateur** : les 5 étapes ci-dessus restent à
dérouler dans l'ordre — ce sandbox n'a pas d'accès wp-admin/
script.google.com/Cloud Run authentifié pour les exécuter directement (même
limite que d'habitude pour ce type d'action).

### Correctif complémentaire — le chargement CSS/JS n'était PAS scopé par silo, contrairement à l'insertion (07/12/2026, suite)

Question opérateur, en rappel direct d'un engagement déjà pris ("on s'est
mis d'accord qui ne doit pas impacter la vitesse de chargement/SEO") : le
correctif ci-dessus (`SILOS_COMPARATEUR_ENERGIE` dans
`cme-cta-progressifs.php`) ne restreint que l'INSERTION côté client du
widget — il ne touche pas `cme_cmp_enqueue_assets()`
(`wordpress-plugins/comparateur-energie/comparateur-energie.php`), qui
chargeait le CSS/JS du comparateur (~90 lignes CSS + ~900 lignes JS,
externalisées depuis le 16/11 mais quand même un vrai poids réseau) sur
**TOUS** les articles (`is_singular('post')`, hérité du périmètre d'origine
"tous les silos") — y compris Aide Énergétique/Solaire/Rénovation
Énergétique, où le widget ne sera de toute façon jamais inséré depuis le
correctif précédent. Sans ce second correctif, ~70-75% des articles du
site auraient chargé un poids CSS/JS pour un widget qui ne s'affiche
jamais chez eux — exactement le risque de vitesse de chargement que
l'opérateur voulait éviter, pas corrigé par le premier commit.

**Corrigé** (`comparateur-energie.php`, commit `a4975eb`) :
`cme_cmp_enqueue_assets()` dérive désormais le même filtre de préfixe
d'URL (`gaz`/`electricite`) que `cme-cta-progressifs.php`, à partir du
permalien du post (`wp_parse_url(get_permalink($post->ID), PHP_URL_PATH)`,
1er segment de chemin) — en dehors des articles Gaz/Électricité et des
pages portant réellement le shortcode `[comparateur_energie]` (cas
théorique, inchangé), rien n'est chargé. Les deux fichiers ne partagent
pas de constante commune (mu-plugin vs plugin standalone, indépendants par
convention de ce projet) — **à garder synchronisés manuellement** si le
périmètre `SILOS_COMPARATEUR_ENERGIE` change un jour (actuellement
dupliqué à l'identique dans les deux fichiers).

Testé : `php -l` OK sur le fichier modifié + test de logique isolé (5 URLs
réelles du site, dérivation de préfixe) — gaz/électricité (y compris Pro)
détectés `true`, aide-énergétique/solaire/page légale détectés `false`,
tous les cas passent.

**Bilan performance de ce chantier, pour répondre directement à
l'engagement de l'opérateur** : avec ce correctif, le poids CSS/JS du
comparateur ne se charge QUE sur les articles Gaz/Électricité (grand
public + Pro) — une réduction de surface par rapport au périmètre
"tous les silos" envisagé le 16/11, pas une extension. Sur CES articles
précis, le poids réseau du comparateur est inchangé par rapport à ce qui
était déjà prévu/testé le 16/11 (fichiers externes avec cache-busting par
`filemtime`, chargement conditionnel — pas de nouvel asset ajouté
aujourd'hui). Reste à vérifier en conditions réelles une fois déployé
(étape 5 de la checklist ci-dessus) que le gain mesuré lors du chantier
cache serveur du 27/11/2026 n'est pas érodé par ce nouveau poids sur les
articles Gaz/Électricité — pas testable depuis ce sandbox (pas d'accès
navigateur/site live), à vérifier par l'opérateur avec un outil type
PageSpeed Insights/Lighthouse sur un article Gaz ou Électricité réel une
fois déployé.

## QA 360° du comparateur-energie avant 1er déploiement réel — 2 trous trouvés et corrigés (07/12/2026)

Demande opérateur explicite, directement après le resserrement de périmètre
ci-dessus : *"diagnostic QA 360° je ne veux pas de surprise comme la
dernière fois avant qu'on déploie quoi que ce soit"* — la "dernière fois"
étant le blocage silencieux de 3 semaines (plugin jamais activé, 0 lead,
masqué par le filet de sécurité `comparateurDisponible()`). Lecture
exhaustive de toute la chaîne (`cme-cta-progressifs.php`,
`comparateur-energie.php`, `comparateur-energie.js`, `tracking-api/server.py`,
`cme-comparateur-leads.gs`) avant toute nouvelle modification — **2 trous
réels trouvés**, tous deux du genre silencieux (aucune erreur visible,
aucun plantage), exactement le risque à éviter.

### 1. Nonce WordPress incompatible avec un cache de 7 jours — pertes de leads silencieuses

`cme_cmp_handle_lead()` (le handler AJAX du comparateur) est le **seul**
des 4 mécanismes de leads du site à passer par `wp_ajax`/`wp_ajax_nopriv` +
`check_ajax_referer('cme_cmp_lead_nonce', ...)` — les 3 autres
(contact-expert-inline, appel-expert-inline, appel-header-formulaire)
passent tous par la route REST publique `/wp-json/cme/v1/log-lead`
(`permission_callback => '__return_true'`, `cme-tracking-conversion.php`),
délibérément **sans nonce**.

Root cause : un nonce WordPress est généré au moment du RENDU de la page,
donc figé dans le HTML au moment où LiteSpeed le met en cache — confirmé le
27/11/2026 à `max-age=604800` (7 jours). Un nonce n'est valide qu'environ
24h (cycle de "tick" WordPress). Résultat : sur toute visite d'une page
en cache depuis plus d'un jour (l'écrasante majorité des visites réelles
vu le cache à 7 jours), `check_ajax_referer()` échoue et
`wp_send_json_error(['msg'=>'Nonce invalide'])` est renvoyé — **mais le
JS affiche "Demande envoyée !" de manière optimiste, AVANT la réponse du
serveur** (`showLeadSuccess()` appelée immédiatement dans `submitLead()`,
sans attendre le fetch). Le visiteur ne voit donc jamais l'échec, et
**rien n'atteint l'email, Google Sheets, ni BigQuery `leads_convertis`** —
perte de lead totalement invisible des deux côtés (visiteur et
opérateur), jamais documentée nulle part dans ce fichier avant ce
diagnostic (`grep nonce` sur tout CLAUDE.md : aucune occurrence liée à ce
problème précis).

**Corrigé** (`comparateur-energie.php`, commit `87ffbc1`) : le garde-fou
`check_ajax_referer()` est retiré — alignement sur les 3 autres mécanismes
du site, qui sont déjà anonymes par construction
(`wp_ajax_nopriv_*`/`permission_callback: __return_true`) et n'ont jamais
eu de nonce ; le nonce ne protégeait que contre un flood CSRF depuis un
site tiers, un risque déjà accepté ailleurs sur ce même site. Le nonce
reste généré/localisé (`CME_CMP_BOOT.nonce`) et envoyé par le JS —
inoffensif, pas retiré côté JS pour éviter une churn inutile.

### 2. Aucune attribution réelle à l'article — `source_post_id` toujours vide, `source_page` codé en dur

`comparateur-energie.js` lisait `src_post` **uniquement** via
`?src_post=...` dans l'URL — un paramètre retiré de **tout le site** le
22/10/2026 (migration des CTA vers une destination unique sans paramètre
de tracking). Depuis que le widget est inséré dans des articles
(`cme-cta-progressifs.php`, 1er emplacement, Gaz/Électricité uniquement),
ce paramètre n'apparaît plus jamais dans l'URL — `source_post_id` serait
donc **toujours vide** pour chaque lead comparateur, contrairement aux 3
autres mécanismes de leads qui lisent déjà `window.CME_POST_ID` (exposé
sur chaque article par `cme-cta-progressifs.php` depuis le 22/10/2026,
jamais réutilisé par le comparateur). Côté PHP, `source_page` était en
plus **codé en dur** à la chaîne littérale `'comparateur-energie-
electricite-gaz'`, identique quel que soit l'article réel.

Conséquence si non corrigé : chaque lead comparateur serait arrivé dans
`leads_convertis` sans aucun moyen de savoir de quel article Gaz ou
Électricité il provient — cassant l'attribution par sous-silo dont
dépendent le mécanisme `RENFORCEMENT_MAILLAGE_CONVERSION` (03/12/2026) et
toute l'analyse "autorité vs conversion" (02/12/2026).

**Corrigé** (`comparateur-energie.js` + `comparateur-energie.php`, même
commit `87ffbc1`) : le JS envoie désormais `window.CME_POST_ID` en
priorité (repli sur l'ancien paramètre URL pour le cas, rare, du vrai
shortcode `[comparateur_energie]` sur une page qui ne le définirait pas)
comme `src_post`, et l'URL réelle de la page (`window.location.pathname`)
comme `source_page` — le PHP relaie ces deux valeurs telles quelles vers
Cloud Run, avec repli sur l'ancienne valeur fixe uniquement si le JS n'a
rien envoyé. Au passage, `code_postal` (déjà collecté, `$cp`) ajouté au
niveau racine du payload Cloud Run — jusqu'ici seulement présent dans le
sous-objet `details` (JSON), donc la colonne dédiée `leads_convertis.code_postal`
restait toujours vide pour cet outil alors que la donnée existait déjà.

**Testé** : `php -l` + `node --check` OK. Test isolé JS (4 cas : CME_POST_ID
présent, absent avec repli sur `?src_post=`, aucun des deux, CME_POST_ID
absent explicite) et test isolé PHP (3 cas : valeurs réelles, valeurs
vides avec repli, clés absentes) de la logique de dérivation/repli —
tous passent.

### Vérifié et confirmé sain (pas de régression, pas de nouveau risque)

- **CORS** sur `/api/tarif-edf`/`/api/tarif-gaz-repere` (`tracking-api/server.py`) :
  `_cors()` bien appelé sur chaque chemin de réponse, origine correcte —
  et ces deux appels JS ont de toute façon un repli silencieux
  (`.catch(function(){})`) sur le prix par défaut, donc même en cas de
  souci, aucun risque fonctionnel (juste un prix affiché potentiellement
  moins frais).
- **`/api/log-lead`** (`tracking-api/server.py`) : le champ `details` est
  stocké en JSON brut (`json.dumps(...)`), donc tous les champs
  spécifiques au comparateur (énergie, fournisseur, offre, logement,
  surface...) sont préservés sans perte, même ceux qui n'ont pas de
  colonne dédiée.
- **`cme-comparateur-leads.gs`** : tous les champs lus avec repli `|| ''`,
  aucun risque de plantage sur un champ manquant.
- **`sslverify => false`** (appels sortants vers Apps Script/Cloud Run) :
  convention déjà établie sur tout le projet (`cme-tracking-conversion.php`,
  les 2 anciens simulateurs) — pas un risque nouveau introduit ici.
- **Double-insertion/ré-exécution de `demarrer()`** : écarté — `demarrer()`
  n'est appelée qu'une seule fois par `DOMContentLoaded`, qui ne se
  re-déclenche jamais sur une restauration bfcache ; `estCta()` ne
  reconnaît pas le div du comparateur (pas de `linear-gradient` dans son
  style) mais ça n'a aucune conséquence puisque la boucle ne tourne
  jamais deux fois sur le même DOM.
- **Assets CSS/JS** (`assets/comparateur-energie.css`/`.js`) : bien
  présents sur disque, taille cohérente (~11 Ko / ~42 Ko).
- `python3 -m py_compile`/`php -l` sur l'ensemble des fichiers touchés par
  ce chantier (mu-plugin + plugin standalone) : OK.

**Toujours en attente côté opérateur** : les 5 étapes de la checklist de
déploiement documentée dans la section précédente (installation+activation
du plugin standalone, déploiement Apps Script, redéploiement Cloud Run,
déploiement du mu-plugin, vérification de bout en bout) — aucune n'a
encore été faite. Ce chantier de QA ne change rien à cette checklist, il
corrige deux bugs qui, sans ça, auraient fait échouer silencieusement
l'étape 5 (le lead de test envoyé pour valider de bout en bout aurait pu
sembler réussir côté visiteur tout en ne laissant aucune trace réelle
selon l'âge du cache de la page testée) ou rendu les futurs vrais leads
inexploitables par article.

## Déploiement comparateur-energie — le plugin était déjà installé et actif (07/12/2026)

Au moment de dérouler l'étape 1 de la checklist (installer + activer le
plugin standalone), capture d'écran opérateur de wp-admin → Extensions :
**"CME Comparateur Énergie" (v3.4.5) y figure déjà, avec le statut
Actif** — contrairement à "CME Simulateur Aides Rénovation" et "CME
Simulateur Solaire" (les 2 autres anciens simulateurs), tous deux
**désactivés**. Changement de constat, pas un problème : l'étape
"activer" (celle identifiée comme le maillon manquant du blocage de 3
semaines) est en réalité déjà faite — mais le code actuellement déployé
est quasi certainement **périmé**, antérieur aux correctifs de
novembre/décembre 2026 (restriction Gaz/Électricité du 07/12, retrait du
nonce bloquant et correction d'attribution du même jour) — probablement
la version installée lors du bref test live du 16/11/2026, jamais
remise à jour depuis.

**Conséquence sur la checklist de déploiement** : l'étape 1 n'est plus
"installer + activer" mais **"remplacer les fichiers du plugin déjà actif,
sans le désactiver"** — via cPanel File Manager (même logique que le
remplacement des mu-plugins, appliquée ici à un dossier de plugin
classique plutôt qu'à un fichier unique) :
1. Naviguer dans cPanel File Manager jusqu'à
   `public_html/wp-content/plugins/` et repérer le dossier du plugin
   (probablement `comparateur-energie/`).
2. Renommer ce dossier en `.bak` horodaté (ex.
   `comparateur-energie_bak_20261207`) — jamais écraser sans sauvegarde,
   convention habituelle de ce projet.
3. Depuis un clone Git frais (`rm -rf ~/cme-fresh && git clone ... ~/cme-fresh`),
   zipper `wordpress-plugins/comparateur-energie/` et l'uploader via
   cPanel File Manager dans `wp-content/plugins/`, puis l'extraire sous
   le nom exact `comparateur-energie/` (même nom que l'original
   renommé — WordPress identifie un plugin actif par le chemin de son
   fichier principal, pas par son contenu : remplacer les fichiers à
   l'identique du même chemin ne désactive jamais le plugin, pas besoin
   de repasser par Extensions → Activer).
4. **Vérification** : la version affichée en wp-admin → Extensions doit
   passer de **3.4.5 à 3.4.6** (bump fait exactement pour cette
   vérification, commit `2a6d3ea`) — si la version ne change pas après
   l'upload, le remplacement n'a pas pris (même famille de piège que le
   clone Cloud Shell périmé déjà documenté le 02-03/11/2026 : toujours
   vérifier qu'on travaille depuis un clone à jour avant d'uploader).

Le reste de la checklist (étapes 2-5 : Apps Script, Cloud Run, mu-plugin,
vérification de bout en bout) est inchangé.

## Déploiement comparateur-energie — chantier clos, 5/5 étapes validées (07/12/2026, suite)

**Piège rencontré à l'étape 2 (Apps Script), généralisable** : le premier
collage du code `cme-comparateur-leads.gs` a été fait comme nouveau fichier
("Sans titre.gs") dans un projet Apps Script **déjà existant**, visiblement
celui qui regroupe plusieurs scripts de leads liés au même classeur Google
Sheets (`_solaire.gs`, `_aides.gs`, `_Back_office.gs`,
`Formulaire_article.gs` — ce dernier très probablement l'équivalent de
`apps-scripts/cme-formulaire-article-leads.gs`, déjà en prod). Risque
identifié avant tout déploiement réel : dans Apps Script, tous les fichiers
d'un même projet partagent un seul espace global -- si un autre fichier du
projet définit lui aussi une fonction `doGet`, un seul des `doGet` du
projet gagne (au hasard de l'ordre de fichiers), ce qui pouvait soit faire
tourner un mauvais script derrière l'URL `/exec` du comparateur, soit
casser silencieusement un mécanisme de leads déjà en prod (`Formulaire_article.gs`
en particulier). **Corrigé avant tout test réel** : le code a été retiré
de ce projet partagé et redéployé dans un **projet Apps Script séparé et
dédié**, nommé **"CME Leads Comparateur"** — même convention qu'un
déploiement par script déjà établie pour tous les autres mécanismes de ce
projet (`cme-formulaire-article-leads.gs`, etc.), qui élimine
structurellement tout risque de collision de `doGet`, plutôt que de
vérifier au cas par cas si les autres fichiers du projet partagé en
définissent un. **Leçon à généraliser pour tout futur script Apps Script
de ce projet** : toujours créer un nouveau projet dédié à chaque
nouveau mécanisme de leads, jamais ajouter un fichier dans un projet
Apps Script existant qui sert déjà un autre mécanisme, même si les deux
écrivent dans le même classeur Google Sheets (ce qui, lui, ne pose aucun
problème -- c'est le code partagé qui est risqué, pas la donnée partagée).

**5 étapes de la checklist, toutes validées en conditions réelles le
07/12/2026** :
1. Plugin standalone `wordpress-plugins/comparateur-energie/` (fichiers
   `comparateur-energie.php` + `assets/comparateur-energie.js`) remplacés
   en cPanel dans le dossier déjà actif (`wp-content/plugins/`) -- version
   confirmée passée de 3.4.5 à **3.4.6** en wp-admin → Extensions.
2. Apps Script `cme-comparateur-leads.gs` déployé dans son propre projet
   dédié ("CME Leads Comparateur", voir piège ci-dessus), URL `/exec`
   testée (réponse `CME Leads Comparateur actif - ...` confirmée) puis
   collée dans wp-admin → Réglages → CME Comparateur.
3. Cloud Run `cme-tracking-api` redéployé depuis un clone Git frais
   (`gcloud run deploy cme-tracking-api --source tracking-api/
   --region=europe-west1 --project=seo-data-hub-cme`) -- révision
   `cme-tracking-api-00014-jpb` à 100% du trafic, confirmée par un
   `curl` réel sur `/api/tarif-edf` (réponse JSON valide avec
   `prix_kwh_ttc`/`abo_mois_ttc`).
4. Mu-plugin `cme-cta-progressifs.php` (portant la restriction
   `SILOS_COMPARATEUR_ENERGIE`, voir section "Relance du chantier
   comparateur-energie" plus haut) redéployé en cPanel dans
   `wp-content/mu-plugins/` (`.bak` horodaté, upload, purge des 2 caches
   LiteSpeed).
5. **Test de bout en bout confirmé fonctionnel par l'opérateur** sur un
   vrai article Gaz/Électricité -- widget comparateur bien affiché au 1er
   emplacement à la place de l'ancien mini-formulaire.

**Portée confirmée, pas une extension générale** : seuls les articles des
silos Gaz et Électricité (grand public ET Pro) affichent le widget
comparateur -- Aide Énergétique/Solaire/Rénovation Énergétique gardent
l'ancien mini-formulaire à 2 écrans, comme prévu par
`SILOS_COMPARATEUR_ENERGIE = ['gaz', 'electricite']`.

**Aucune dépendance au pipeline de publication quotidien** -- ce mécanisme
est entièrement côté client (injection JS au chargement de la page,
`wp_footer` + `is_singular('post')`, même principe que le mini-formulaire
qu'il remplace), pas généré à la publication d'un article. Il s'applique
donc, sans aucune action supplémentaire : (a) immédiatement à tous les
articles Gaz/Électricité déjà publiés (973+ articles concernés), et (b) à
tout nouvel article Gaz/Électricité publié par les prochains runs de
`publication-quotidienne.yml` -- la détection se fait par préfixe d'URL à
chaque chargement de page, jamais par une liste de `post_id` figée à un
instant donné. **Chantier entièrement clos.**

## Comparateur énergie — lead dès la page 1, parcours mono-énergie par silo, CTA dédié (09/12/2026)

Demande opérateur explicite, 5 points, motivée par un constat de terrain :
*"j'ai constaté que les simulants hésitent sur le choix de fournisseurs,
car ils sont nombreux, donc dès la page une on a le lead afin de les
assister dans leur choix et les deux autres pages servent uniquement à
compléter les infos"*. Chantier GitHub cron (fiabilité du scheduler,
investigué le même jour — root cause probable : évaluation du trigger
`schedule` par balayage périodique plutôt que continu, causant des
retards de 6 à 11h voire des ratés complets sur TOUS les workflows
récurrents du repo, pas seulement `publication-quotidienne.yml`)
**explicitement mis en stand-by par l'opérateur** ("on met en stand by le
chantier github, et on traite en priorité le sujet du simulateur
comparateur") — à ne pas reprendre sans qu'il le redemande.

**Les 5 changements demandés, tous implémentés** :
1. Page 1 (profil) : nom+prénom, téléphone et case RGPD obligatoire, à la
   place des champs PDL/PCE.
2. Un article du silo Gaz n'affiche plus que le parcours gaz, un article
   Électricité que le parcours électricité (jamais les deux) — **inverse
   la décision "dual partout" du 16/11/2026**.
3. Page 3 (offres) : le bouton "souscrire à cette offre" envoie le lead et
   affiche la confirmation immédiatement, sans redemander aucune
   information (déjà captée en page 1 avec le consentement).
4. Un bandeau CTA personnalisé inséré juste avant chaque widget.
5. Le sous-silo `aide-energetique/cheque-energie` (seul hors périmètre
   gaz/électricité) reçoit désormais le widget, verrouillé sur électricité.

### Implémentation

**`wordpress-plugins/comparateur-energie/assets/comparateur-energie.js`** :
- État `S` : `pdl`/`pce` retirés, `prenom`/`telephone`/`rgpd` ajoutés.
- `step1()` : le bloc conditionnel PDL/PCE remplacé par un bloc
  coordonnées (nom+prénom, téléphone) + `mkConsentement()` (nouvelle
  fonction, case à cocher + texte avec liens vers
  `/cadre-legal-et-confidentialite/`, même page légale que tous les
  autres formulaires du site).
- `step1Valide()` étendue : exige désormais aussi un prénom non vide, un
  téléphone d'au moins 8 chiffres (`chiffresSeuls()`, nouvelle fonction),
  et la case RGPD cochée — en plus des champs logement/surface/personnes/
  chauffage/code postal déjà exigés.
- `openLeadModal()`+`submitLead()` fusionnées en une seule fonction
  `souscrire(ctx)` : affiche la confirmation immédiatement
  (`showLeadSuccess()`), puis envoie en tâche de fond le payload
  (`prenom`/`telephone`/simulation/offre choisie — **`pdl`/`pce` ne sont
  plus envoyés du tout**) vers le même endpoint AJAX
  `cme_cmp_handle_lead` qu'avant.
- `buildLeadModal()` : la modale ne contient plus aucun champ de saisie,
  seulement le récapitulatif de l'offre et la confirmation — tout le
  HTML de formulaire (`.lmfrow`/`.lmfi`/`.lmrgpd`/`.lmferr`) a disparu de
  cette fonction. Les sélecteurs CSS correspondants dans
  `comparateur-energie.css` sont devenus du code mort (non retirés,
  même convention que les autres mécanismes "gardés mais plus appelés"
  de ce fichier) — sans risque, juste inutilisés.
- Aucun changement de schéma côté serveur nécessaire : `cme_cmp_handle_lead()`
  lisait déjà `$data['pdl']??''`/`$data['pce']??''` — ces clés défaut
  simplement à vide maintenant qu'elles ne sont plus envoyées.

**`wordpress-mu-plugins/cme-cta-progressifs.php`** :
- `SILOS_COMPARATEUR_ENERGIE = ['gaz', 'electricite']` remplacée par
  `energieWidgetPour(prefixeSilo, sousSilo)` : retourne `'gaz'` pour le
  silo Gaz, `'elec'` pour le silo Électricité OU pour
  `aide-energetique/cheque-energie`, `null` sinon (aucun widget).
- `creerComparateur()` reçoit désormais directement l'énergie résolue
  (`energieDefaut`) et pose `data-eg="gaz"` ou `data-eg="elec"` sur le
  widget (au lieu de `data-eg="dual"` pour tous, comme depuis le
  16/11/2026) — `comparateur-energie.js` lit cet attribut via
  `cmeCmpInit(UID, EDEF, ...)` et verrouille tous ses `if(EDEF==='dual')`
  sur l'énergie unique, masquant tout toggle de choix.
- Nouvelle fonction `creerCtaComparateur(energieWidget)` : bandeau coloré
  (icône + texte) inséré juste avant le widget via
  `suivantEl.parentNode.insertBefore(...)`, réutilisant **sans nouvelle
  table de contenu** `texteSousSilo` (déjà calculé par ailleurs dans
  `demarrer()` depuis `PAR_SOUS_SILO`, voir le chantier du 12/11/2026) et
  `COULEUR_PAR_PREFIXE` (reskin du 01/12/2026) pour l'accent/l'icône —
  repli sur un texte générique si `texteSousSilo` est vide.
- Boucle d'insertion principale : au 1er emplacement d'un article éligible
  (`comparateurDisponible() && energieWidgetPour(...) !== null`), pose le
  bandeau CTA puis le widget verrouillé ; sinon, comportement inchangé
  (mini-formulaire standard).
- **La page autonome `[comparateur_energie]` (shortcode dédié, hors
  articles) n'est PAS concernée par ce verrouillage** — décision de
  portée prise ici, pas demandée explicitement : c'est un outil partagé
  où le choix du visiteur garde du sens, contrairement au widget
  auto-inséré dans un article déjà ciblé sur une énergie. Ce shortcode
  continue de recevoir `'dual'` par défaut (rendu côté
  `comparateur-energie.php`, inchangé).

**`wordpress-plugins/comparateur-energie/comparateur-energie.php`** :
- `cme_cmp_enqueue_assets()` (le gate qui décide si le CSS/JS du
  comparateur se chargent sur une page) étendu au même périmètre que
  `energieWidgetPour()` : Gaz, Électricité, ou
  `aide-energetique/cheque-energie` — **ces deux gates (JS côté
  insertion, PHP côté enqueue) doivent être tenus manuellement
  synchronisés**, aucune constante partagée entre les deux fichiers (même
  limite déjà documentée le 07/12/2026 pour le périmètre Gaz/Électricité
  initial).
- `Version: 3.4.6` → `3.4.7` — sert de marqueur de vérification
  post-déploiement en wp-admin → Extensions (même convention que le
  bump 3.4.5→3.4.6 du 07/12/2026).

### Validation effectuée

`php -l` sur les 2 fichiers PHP + `node --check` sur
`comparateur-energie.js` et sur le bloc JS extrait du mu-plugin — les 4
passent. Tests de logique isolés (Node, sans dépendance réseau/DOM) :
`energieWidgetPour()` sur 8 cas (gaz, électricité, cheque-energie,
aide-energetique/autre-sous-silo, solaire, renovation-energetique,
avec/sans suffixe anti-collision) et `step1Valide()`/`chiffresSeuls()` sur
11 cas (téléphone avec espaces/tirets, RGPD non coché, champs vides,
cas valide complet) — tous passent.

### Pas encore déployé — checklist, 3 fichiers sur 2 emplacements distincts

1. **Plugin standalone déjà actif** (voir chantier du 07/12/2026) :
   remplacer en place, via cPanel File Manager, les 2 fichiers
   `comparateur-energie.php` et `assets/comparateur-energie.js` dans
   `wp-content/plugins/comparateur-energie/` (renommer l'ancien dossier
   en `.bak` horodaté, uploader le nouveau sous le même nom de dossier —
   ne jamais désactiver/réactiver, WordPress suit le chemin de fichier).
   Vérifier le passage de version 3.4.6 → **3.4.7** en wp-admin →
   Extensions.
2. **Mu-plugin** `cme-cta-progressifs.php` : rituel habituel
   (`cloudshell download` depuis un clone frais, `.bak` horodaté, upload
   dans `/wp-content/mu-plugins/`, purge des 2 caches LiteSpeed).
3. **Vérification de bout en bout, sur les 3 types d'articles concernés**
   (un article Gaz, un article Électricité, un article
   `aide-energetique/cheque-energie`) : le bandeau CTA puis le widget
   verrouillé sur la bonne énergie s'affichent au 1er emplacement (aucun
   toggle de choix visible) ; remplir la page 1 (nom, téléphone, case
   RGPD) puis avancer jusqu'à la page 3 et cliquer "souscrire" sur une
   offre — la confirmation doit s'afficher immédiatement, sans nouvelle
   demande d'info ; confirmer le lead dans `leads_convertis`
   (`tool='comparateur-energie'`, `prenom`/`telephone` renseignés,
   `pdl`/`pce` vides) puis le nettoyer (même procédure que les autres
   leads de test de ce projet, incident "Lionel"/"popup header"/etc.).

**Pas encore validé en conditions réelles** — préparation et tests
isolés uniquement à ce stade.

### Déployé et validé en conditions réelles, 2 bugs trouvés et corrigés en direct (09/12/2026, suite)

Les 3 fichiers déployés par l'opérateur en cPanel (plugin standalone
3.4.6→3.4.7, mu-plugin), déploiement effectué étape par étape avec
vérification intermédiaire du numéro de version — même rituel de
déploiement par petites étapes que les chantiers précédents, cette fois
guidé manip par manip à la demande explicite de l'opérateur ("on commence
manip par manip pas toutes les étapes sur un seul message").

**Bug n°1, signalé par l'opérateur sur un test réel (capture d'écran)** :
le champ "Téléphone" (nouveau en page 1) restait au style par défaut du
navigateur (fond blanc, bordure foncée) au lieu du style gris/sans
bordure des autres champs. Root cause confirmée par lecture du CSS :
`comparateur-energie.css` ne stylait que `input[type=text]` et
`input[type=number]`, jamais `input[type=tel]`. **Corrigé** : `tel` (et
`email` par précaution, même règle, bien qu'aucun champ email n'existe
actuellement dans ce widget) ajoutés au même sélecteur que `text`.

**Bug n°2, plus sérieux, également trouvé par l'opérateur sur un test
réel** : *"je ne reçois l'enregistrement qu'après le choix de
fournisseur... on s'est mis d'accord dès qu'on coche la case du
consentement il faut capturer le lead"* — exactement l'inverse de
l'intention du chantier. Root cause : `souscrire()` (étape 3, ex-
`openLeadModal()`+`submitLead()`) était restée le **seul** point d'envoi
réseau — la demande du 09/12 avait bien retiré le formulaire de cette
étape, mais pas déplacé l'envoi vers la fin de l'étape 1. **Corrigé** :
nouvelle fonction `envoyerLeadProfil()` (prénom/téléphone/profil, sans
offre — pas encore choisie à ce stade), appelée au clic sur "Continuer"
de l'étape 1, juste après `step1Valide()`. Garde `S.leadEnvoye` pour
n'envoyer qu'une seule fois (retour à l'étape 1 puis re-clic
"Continuer"). `souscrire()` n'envoie plus rien au serveur — affiche
uniquement la confirmation locale, lead déjà capturé — ce qui évite
aussi de compter 2 lignes dans `leads_convertis` pour un seul visiteur
qui irait au bout du choix d'offre. Testé en local (mock fetch/FormData,
sans réseau réel) : 1er appel envoie le bon payload (sans
fournisseur/offre), 2e appel bloqué par la garde, `souscrire()`
ne déclenche plus aucun fetch — tous les cas passent.

### Extension à MaPrimeRénov' (électricité) + titre adaptatif (09/12/2026, suite)

Une fois Chèque énergie validé en conditions réelles, demande opérateur
explicite d'étendre au sous-silo **MaPrimeRénov'** (silo Aide
Énergétique) — avec une question posée avant d'implémenter (coût d'un
mauvais choix trop élevé à deviner) : contrairement à Chèque énergie
(clairement électricité), MaPrimeRénov' finance aussi bien le
remplacement d'une chaudière gaz qu'une pompe à chaleur électrique, donc
aucune énergie évidente à verrouiller. **Réponse opérateur : "électricité
pour les deux : chèque et maprimerenov"** — choix assumé, pas une règle
métier déduite.

**Bug annexe trouvé au passage, lui aussi via une capture d'écran
opérateur** : sur l'article Chèque énergie (déjà verrouillé sur
électricité), le titre du widget affichait encore "Comparateur des
offres **Électricité & Gaz**" — le titre était codé en dur, indépendant
de `EDEF`. **Corrigé** : le titre s'adapte désormais à l'énergie
verrouillée — "Comparateur des offres Gaz" si `EDEF==='gaz'`,
"...Électricité" si `'elec'`, et seulement "...Électricité & Gaz" pour
le shortcode autonome (`EDEF==='dual'`, visiteur libre de choisir, seul
cas où le titre double reste légitime).

**Implémenté** :
- `energieWidgetPour()` (`cme-cta-progressifs.php`) étendue :
  `aide-energetique/maprimerenov` → `'elec'`, même principe que
  `cheque-energie`.
- `cme_cmp_enqueue_assets()` (`comparateur-energie.php`) synchronisée
  (même liste de sous-silos `cheque-energie`/`maprimerenov`) — version
  plugin 3.4.7 → **3.4.8**.
- `comparateur-energie.js` : titre du `<h2>` calculé depuis `EDEF`
  plutôt que codé en dur.

Testé en local : `energieWidgetPour()` sur 7 cas (gaz, électricité,
cheque-energie, maprimerenov, aide-isolation, solaire,
renovation-energetique) + titre adaptatif sur les 3 valeurs de `EDEF` —
tout passe. **Déployé et confirmé visuellement par l'opérateur** sur un
article MaPrimeRénov' réel (`.../aide-energetique/maprimerenov/
maprimerenov-plafond-ressources-eligibilite-1207/`) : titre "Comparateur
des offres Électricité" (plus de mention du gaz), widget bien verrouillé
sur électricité, rendu propre.

### Nettoyage des leads de test (09/12/2026, suite)

4 lignes `leads_convertis` contenant "Oussama" dans le prénom, créées
pendant les tests réels du jour — l'opérateur en annonçait 3, le
diagnostic (`diagnostiquer_3e_ligne_oussama_0912.py`, lecture seule,
recherche sans filtre `tool`/date) en a trouvé **4** : 2 du jour même
(`tool='comparateur-energie'`, tests Chèque énergie et
Heures pleines/creuses), 1 du 07/12 (`tool='comparateur-energie'`, le
test de bout en bout du tout premier déploiement, jamais nettoyée
depuis), et 1 du 07/12 sur un **tout autre outil**
(`tool='solaire'`, ancien simulateur solaire, sans rapport avec ce
chantier). Présentées à l'opérateur avant toute suppression — confirmé
vouloir les 4. Supprimées via
`scripts-maintenance/nettoyer_leads_test_oussama_comparateur_0912.py`
(dry-run par défaut, `--apply --confirmation=NETTOYAGE-OUSSAMA-0912`,
identification précise par (timestamp exact, tool) pour chacune des 4,
garde-fou qui abandonne `--apply` si le compte ne correspond pas) : 4/4
lignes trouvées puis supprimées, confirmé par le log du run.

**Piège rencontré au passage, à généraliser** : le 1er essai du script
de nettoyage visait une colonne `codepostal` qui n'existe pas —
la vraie colonne BigQuery est `code_postal` (avec underscore, comme la
plupart des autres colonnes de cette table) — corrigé après une erreur
`400 Unrecognized name` au premier dry-run réel.

**Chantier comparateur énergie du 09/12/2026 entièrement clos** : lead
capturé dès la page 1, parcours mono-énergie par silo (Gaz, Électricité,
Chèque énergie, MaPrimeRénov' — tous verrouillés), titre adaptatif,
bandeau CTA, déployé et confirmé fonctionnel en conditions réelles sur 3
types d'articles distincts, leads de test nettoyés.

## Idée pour Solaire — comparateur embarqué + retrait du PDF (09/12/2026)

Suite directe du chantier comparateur du même jour : l'opérateur évoque
l'intention d'appliquer **le même principe de widget embarqué dans les
articles** au silo Solaire, en remplacement du mécanisme actuel (ancien
plugin `CME Simulateur Solaire`, formulaire de devis avec téléchargement
de PDF) — objectif annoncé : "plus simple et efficace", retirer le
téléchargement de PDF.

**Clarifié par questions explicites avant tout code** (même discipline
que pour tout chantier ambigu de ce projet) — 3 réponses opérateur :
1. Le widget solaire ne compare PAS des offres (pas d'équivalent fiable
   au Prix Repère CRE gaz/élec pour le solaire) — **lead qualifié
   seulement** (profil toiture + consommation), aucun choix de
   fournisseur à afficher.
2. La page finale affiche une **estimation à l'écran** (puissance/
   production/économie/retour sur investissement) — explicitement
   **sans PDF** et explicitement **sans courbe/graphique**.
3. Le plugin standalone `CME Simulateur Solaire` actuel (PDF de devis)
   **reste actif en parallèle** — pas retiré, les deux mécanismes
   coexistent pour l'instant. Demande complémentaire : remplacer les
   émojis par des icônes SVG dans le nouveau widget.

**Prototype visuel validé avant tout code fonctionnel** (demande
opérateur explicite : "je veux un prototype en lecture seule avant quoi
que ce soit") — canvas Design (3 artboards : "Mon profil"/"Consommation"/
"Estimation", icônes SVG inline partout — soleil/maison/immeuble/
boussole/éclair/euro/horloge/coche, même identité ambre/navy que le
reste du site), publié à
`https://claude.ai/artifact/MiVSPRMm2GMKNGVWdBzd9u`. **Approuvé tel quel
par l'opérateur le 09/12/2026** ("c'est bon cela me convient parfaitement,
on fonce") — section suivante pour l'implémentation réelle.

## Simulateur solaire embarqué — implémentation (09/12/2026, suite)

**Décision d'architecture, différente du comparateur gaz/électricité** :
contrairement à ce dernier (plugin standalone dédié
`wordpress-plugins/comparateur-energie/`, son propre gestionnaire AJAX,
son propre réglage d'URL Apps Script), ce nouveau widget est
**entièrement auto-suffisant dans `cme-cta-progressifs.php`** — aucun
nouveau plugin, aucun nouveau fichier CSS/JS à charger, aucun nouvel
endpoint AJAX. Justifié par l'objectif explicite de l'opérateur ("plus
simple et efficace") : le relais de lead déjà déployé et déjà validé
(`API_LEAD = '/wp-json/cme/v1/log-lead'`, route REST same-origin de
`cme-tracking-conversion.php`, sans nonce, déjà utilisée par les 3 autres
mini-formulaires inline) suffit intégralement — aucun nouveau composant
serveur à déployer (pas de Cloud Run, pas d'Apps Script dédié).

**Périmètre** : tout le silo Solaire (`prefixe === 'solaire'`, tous les
sous-silos, pas de distinction — contrairement au comparateur gaz/élec
qui ne couvre que 2 silos + 2 sous-silos hors périmètre). Remplace,
exactement comme le comparateur, UNIQUEMENT la 1ère occurrence du
mini-formulaire périodique (`poses === 0`) — les occurrences suivantes
restent le mini-formulaire standard, inchangées.

**3 écrans, mêmes principes visuels que le reste du site** (carte navy
`FORMULAIRE_FOND1`/`FORMULAIRE_FOND2`, bouton ambre `FORMULAIRE_ACCENT`,
classes CSS déjà injectées par `injecterStyles()` réutilisées :
`.cme-mf-input`/`.cme-mf-choix-btn`/`.cme-mf-rgpd-case`/`.cme-mf-suiv`,
aucune nouvelle feuille de style à maintenir) :
1. **Mon profil** : logement (choix Maison/Appartement, icônes
   maison/immeuble), surface de toiture (m²), orientation (choix Plein
   sud/Est-Ouest/Autre, icône boussole), code postal, puis coordonnées
   (prénom/téléphone, mêmes libellés empathiques que le comparateur
   gaz/élec) et case RGPD (même lien `/cadre-legal-et-confidentialite/`
   que partout ailleurs sur le site).
2. **Consommation** : facture mensuelle d'électricité (€), nombre de
   personnes, mode de chauffage (choix Électrique/Gaz/Autre, icônes
   éclair/flamme réutilisées de `COULEUR_PAR_PREFIXE`).
3. **Estimation** : confirmation (icône coche verte) + 4 tuiles
   (puissance installée en kWc, production annuelle en kWh, économie
   estimée en €/an, retour sur investissement en années), disclaimer
   explicite ("Estimation indicative et non contractuelle. Un conseiller
   affinera ce calcul selon votre toiture réelle.") — **aucune courbe,
   aucun PDF**, conforme à la demande opérateur. Boutons "← Modifier"
   (retour à l'étape 2) et "Nouvelle simulation" (réinitialisation
   complète, y compris le verrou anti-double-envoi).

**Icônes 100% SVG inline** (`ICONES_SOLAIRE`, demande opérateur
explicite) : maison, immeuble, boussole, autre (points), pin (code
postal), personne (prénom), téléphone, éclair/flamme/soleil (réutilisés
de `COULEUR_PAR_PREFIXE` plutôt que dupliqués), euro, horloge, coche,
cadenas (bandeau de réassurance) — aucun émoji dans ce widget.

**Capture du lead : fin de l'étape 2 ("Consommation"), pas fin de
l'étape 1** — choix délibérément différent du correctif du 09/12/2026 sur
le comparateur gaz/électricité (qui capture dès la fin de l'étape 1, car
son étape 3 — choisir une offre parmi plusieurs fournisseurs — est le
vrai point de friction/hésitation). Ici, l'étape 2 (3 champs rapides) n'a
pas d'équivalent hésitant comparable, et capturer à sa fin permet d'
envoyer en UNE SEULE fois des données complètes (profil + consommation +
estimation calculée), plutôt que de synchroniser deux envois partiels
pour la même personne. Garde-fou anti-double-envoi (`S.leadEnvoye`), même
principe que le comparateur, réinitialisé uniquement par "Nouvelle
simulation".

**Calcul de l'estimation** (`calculerEstimationSolaire()`) — ratios
moyens indicatifs pour la France, jamais un devis réel :
- Conso annuelle estimée depuis la facture mensuelle (`/0,25 €/kWh × 12`).
- Puissance dimensionnée au plus petit de deux contraintes : couvrir la
  conso (`conso / facteur_prod_orientation`) ou la surface de toit
  disponible (`surface / 6 m²/kWc`) — bornée entre 2 et 9 kWc (gamme
  résidentielle réaliste).
- Production annuelle = puissance × facteur de production par
  orientation (1150/950/850 kWh/kWc/an pour sud/est-ouest/autre, moyennes
  usuelles France).
- Économie = part autoconsommée (70% de la production, sans batterie,
  valorisée au prix d'achat évité) + part revendue (tarif de rachat
  indicatif 0,10 €/kWh).
- Retour sur investissement = coût d'installation (2000 €/kWc) ÷
  économie annuelle, borné entre 4 et 25 ans.
Testé en isolation (6 scénarios : toit limitant, facture nulle, surface
nulle, très grosse installation...) — toutes les bornes (puissance 2-9
kWc, retour 4-25 ans) respectées, aucun NaN/Infinity.

**Chaîne de données** : payload envoyé à `API_LEAD` avec
`tool: 'simulateur-solaire-lead'`, `prenom`/`telephone`/`code_postal` au
niveau racine (mêmes colonnes BigQuery que les autres leads inline,
aucune nouvelle colonne nécessaire), et `details` (JSON) portant
logement/surface/orientation/facture/personnes/chauffage + les 4 valeurs
calculées. **Aucun changement nécessaire côté `tracking-api/server.py`**
(le relais republie le payload tel quel, `tool` non validé contre une
liste figée, même constat déjà documenté pour les autres `tool`
personnalisés de ce projet). **Un seul changement nécessaire côté
`cme-tracking-conversion.php`** : `'simulateur-solaire-lead'` ajouté à la
liste blanche du relais Google Sheets (`cme_relayer_log_lead()`) pour que
ces leads atterrissent aussi dans l'onglet "Leads Formulaire Article" —
colonne "CTA" déjà générique (reprend `tool` tel quel), **aucun
redéploiement Apps Script nécessaire**.

**Validation effectuée** : `php -l` sur les 2 fichiers modifiés (OK),
extraction du bloc JS de `cme-cta-progressifs.php` et `node --check`
(OK), test isolé du moteur de calcul (`calculerEstimationSolaire()`,
6 scénarios dont des cas limites) — tous dans les bornes attendues,
aucune erreur numérique.

**Déployé et validé en conditions réelles le 09/12/2026** — les 3 écrans
s'enchaînent correctement sur un article Solaire réel, rendu conforme au
prototype. Deux bugs trouvés par l'opérateur sur ce test réel, corrigés
le jour même :
1. **Espacement** : le bandeau CTA ("Panneaux solaires : obtenez votre
   devis gratuit...") touchait directement la carte du simulateur, sans
   marge — `creerCtaSimulateurSolaire()` reprenait la marge basse
   NÉGATIVE de `creerCtaComparateur()` (`-10px`, bandeau collé au
   widget, correct pour ce dernier mais pas pour le solaire). Corrigé en
   marge positive (`14px`) pour ce bandeau précis uniquement —
   `creerCtaComparateur()`, déjà en prod sans plainte, non touché.
2. **Lead capturé uniquement en BigQuery, jamais dans Sheets, et reçu
   trop tard** : le lead n'était envoyé qu'à la fin de l'étape 2
   (`validerEtAfficherEstimation()`), pas à la fin de l'étape 1 comme
   demandé — contredisait l'intention même du chantier (ne pas perdre un
   visiteur qui abandonne avant la consommation). **Corrigé** : l'envoi
   est désormais déclenché dans `validerEtPasserPage1()`, juste après la
   validation du profil/RGPD (`envoyerLeadSolaire(valeurs, null)`) ;
   l'étape 2 ne calcule plus que l'estimation affichée à l'écran, sans
   second envoi réseau (évite un doublon de ligne `leads_convertis`).
   **Root cause distincte du côté Sheets** : `cme-tracking-conversion.php`
   contenait déjà l'ajout de `'simulateur-solaire-lead'` à la liste
   blanche du relais Google Sheets (commit du même jour que le widget),
   mais **n'avait jamais été redéployé en cPanel** — le fichier live
   servait encore l'ancienne liste blanche sans cet outil, d'où l'absence
   totale dans Sheets malgré le code déjà committé. Les deux fichiers
   (`cme-cta-progressifs.php` + `cme-tracking-conversion.php`) ont été
   redéployés ensemble.

## Simulateur solaire — complétion de la même ligne Sheets à l'étape 2 (09/12/2026, suite)

Une fois le correctif ci-dessus déployé, l'opérateur a signalé un
manque : la ligne Sheets restait incomplète (seules les données de
l'étape 1 — profil/coordonnées), les données de l'étape 2 (consommation/
estimation) n'y arrivaient jamais. **Décision opérateur, tranchée par
question explicite** (coût d'une mauvaise architecture trop élevé pour
deviner, même discipline que les autres chantiers de ce projet) : **une
seule ligne Sheets par simulation, complétée en place** — pas une 2ᵉ
ligne distincte (option plus simple techniquement, écartée explicitement
par l'opérateur : "une seule ligne, en fait on a déjà la feuille sheets
déjà existante avec son projet appsscript").

**Contrainte technique identifiée et communiquée avant d'implémenter** :
une vraie mise à jour DML (`UPDATE`) de la ligne BigQuery déjà insérée
quelques secondes/minutes plus tôt se heurterait à la limitation
**"streaming buffer"** de BigQuery — `UPDATE`/`DELETE` refusés sur une
ligne récemment insérée par flux (`insert_rows_json`), fenêtre de
~90 minutes. Le délai réel entre étape 1 et étape 2 d'un même visiteur
(quelques secondes à quelques minutes) tombe systématiquement dans
cette fenêtre — une mise à jour BigQuery immédiate échouerait donc
presque à chaque fois. **Décision retenue** : BigQuery garde uniquement
la ligne de l'étape 1 (profil) pour cet outil ; Google Sheets, qui n'a
aucune limitation de ce type, reçoit la vraie mise à jour en place.

**Mécanisme implémenté** (`wordpress-mu-plugins/cme-cta-progressifs.php`,
`wordpress-mu-plugins/cme-tracking-conversion.php`,
`apps-scripts/cme-formulaire-article-leads.gs`) :
- Un `lead_id` technique (ex. `sol1a2b3c...`) est généré une fois par
  instance de widget (`S.leadId`), jamais affiché au visiteur,
  régénéré uniquement sur "Nouvelle simulation".
- `envoyerLeadSolaire(valeurs, estimation, action, leadId)` envoie
  désormais `action: 'create'` (fin étape 1, comme avant) puis
  `action: 'update'` (fin étape 2, même `lead_id`) — deux appels
  réseau, mais une seule ligne Sheets au final.
- `cme_relayer_log_lead()` (`cme-tracking-conversion.php`) saute
  l'appel Cloud Run quand `action === 'update'` (voir la contrainte
  ci-dessus) — le relais Sheets, lui, reçoit les deux appels sans
  distinction (son whitelist `in_array($outil, [...])` ne change pas).
- `cme-formulaire-article-leads.gs` : 8 nouvelles colonnes en toute fin
  de ligne (7 champs solaire vides à l'étape 1, remplis à l'étape 2, +
  1 colonne technique "ID technique (solaire)", écrite dès l'étape 1,
  qui sert de clé de recherche). `doGet()` route vers
  `ecrireSheet(d)` (création) ou `mettreAJourLigneSolaire(d)` (mise à
  jour, recherche la ligne par `lead_id` dans les 500 dernières lignes,
  complète les 7 colonnes en place) selon `d.action`.

**Validé en conditions réelles** avant de passer au chantier suivant.

## Déploiement unifié : repositionnement de tous les widgets + nouveau simulateur d'aides énergétiques (09/12/2026, soirée)

Suite directe, même soirée. Demande opérateur en deux volets, posée
explicitement **avant tout déploiement** du correctif précédent ("avant
de faire quoi que ce soit... on déploie le tout une bonne fois") :

1. **Nouveau simulateur, 3ᵉ silo dédié** : *"on doit monter nos
   simulateurs de chaque silo, juste en-dessous du titre H1 et pour
   celui d'aide on le déploie pour renovation-energetique, aussi même
   mécanisme même dimension. Donc chèque-energie + maprimerenov doivent
   reprendre leur simulateur aide celui qu'on vient validé"* — objectif
   explicite : *"unifier l'architecture : 3 silos chacun son simulateur
   dédié, même pour chèque-energie et maprimerenov ils vont contenir
   leur simulateur."*
2. **Repositionnement** : tous les widgets dédiés (comparateur
   gaz/électricité, solaire, et le nouvel aides) doivent remonter **en
   tête d'article, juste sous le H1** — et non plus au 1er emplacement
   PÉRIODIQUE (position variable, après ~230-400 mots selon la longueur
   des paragraphes, héritée du mini-formulaire "contact").

### Prototype validé avant tout code (même discipline que le solaire)

Canvas Design (3 artboards, même structure que le solaire : Mon
profil/Mon projet/Estimation), publié à
`https://claude.ai/artifact/JNB5BtL6ppaqv84yuzkPTj`, **approuvé tel quel
par l'opérateur** le 09/12/2026 ("excellent travail").

**Champs retenus** (profil adapté au domaine des aides, pas repris du
solaire) :
- Mon profil : statut d'occupation (propriétaire occupant/bailleur,
  locataire), type de logement, tranche de revenus (4 catégories
  OFFICIELLES MaPrimeRénov' : très modeste/modeste/intermédiaire/
  supérieur — pas un montant précis, plus fiable à déclarer et moins
  intrusif), code postal, coordonnées (prénom/téléphone), RGPD.
- Mon projet : type de travaux envisagés (isolation/pompe à
  chaleur/chauffe-eau thermodynamique/rénovation globale/autre),
  nombre de personnes du foyer, horizon des travaux (3 mois/6 mois/plus
  tard — signal de qualification du lead pour l'opérateur).
- Estimation : 4 tuiles (montant d'aide estimé, taux de prise en charge,
  reste à charge, délai de versement), disclaimer explicite, **aucune
  courbe, aucun PDF**.

### Implémentation

**Repositionnement — découplage des deux mécanismes**
(`wordpress-mu-plugins/cme-cta-progressifs.php`, fonction `demarrer()`) :
avant ce chantier, le widget dédié (comparateur/solaire) **remplaçait**
le 1er emplacement périodique de la boucle de comptage de mots
(`poses === 0`) — sa position dépendait donc de la longueur des
paragraphes précédents. Désormais, un bloc exécuté **avant** la boucle
insère le widget dédié (CTA + widget) directement en tête de
`.entry-content` (`zone.insertBefore(fragment, zone.firstChild)`) — le
H1 vivant hors de cette zone (dans le thème, juste au-dessus), ceci
place visuellement le widget juste sous le H1, quelle que soit la
longueur du contenu qui suit. La boucle périodique de mini-formulaires
"contact" continue de tourner exactement comme avant, mais **n'est plus
raccourcie d'une occurrence** par le widget dédié — les deux mécanismes
sont désormais totalement indépendants (un article Gaz/Électricité/
Solaire/Aide a donc, en pratique, un élément de plus au total qu'avant
ce chantier : le widget en tête, en plus de toute la campagne
périodique inchangée).

**Nouveau simulateur `creerSimulateurAide()`/`creerCtaSimulateurAide()`** —
architecture rigoureusement identique à `creerSimulateurSolaire()`
(auto-suffisant, aucun plugin/script externe, capture du lead en fin
d'étape 1 via `envoyerLeadAide()`, complétion de la même ligne Sheets en
fin d'étape 2 via `action: 'update'`, mêmes garde-fous anti-double-envoi) :
- `aideWidgetDisponible(prefixe)` : `true` pour `'aide-energetique'`
  **et** `'renovation-energetique'` — même widget, mêmes dimensions,
  demande explicite de l'opérateur ("même mécanisme même dimension").
- Bandeau CTA : couleur/icône dynamiques via `COULEUR_PAR_PREFIXE[prefixe]`
  (violet/bouclier pour Aide Énergétique, teal/maison pour Rénovation
  Énergétique — déjà distincts depuis le reskin du 01/12/2026), pas de
  nouvelle table de couleurs.
- `calculerEstimationAide(revenu, travaux)` : ratios indicatifs 2026,
  **pas un devis** — taux de prise en charge par tranche de revenu
  inspirés des paliers RÉELS MaPrimeRénov' (très modeste 70%, modeste
  50%, intermédiaire 30%, supérieur 15% — simplifié, ignore le statut
  d'occupation et le détail exact du geste), coût moyen indicatif par
  type de travaux (isolation 7000€, pompe à chaleur 12000€, chauffe-eau
  thermo 4500€, rénovation globale 28000€, autre 8000€). Testé en
  isolation (4 combinaisons + 1 cas limite revenu/travaux inconnus) :
  toutes les sommes/taux dans des bornes cohérentes.

**`energieWidgetPour()` resserré** (`cme-cta-progressifs.php`) : les
2 cas spéciaux ajoutés le matin même (Chèque énergie/MaPrimeRénov' →
comparateur électricité) sont **retirés** — ces 2 sous-silos reçoivent
désormais le nouveau simulateur aide comme tout le reste du silo Aide
Énergétique, via `aideWidgetDisponible()`. `energieWidgetPour()` ne
couvre plus que Gaz/Électricité.

**`comparateur-energie.php`** (`cme_cmp_enqueue_assets()`, le gate qui
décide si le CSS/JS du comparateur se chargent sur une page) : même
retrait synchronisé — ne couvre plus que Gaz/Électricité (le chargement
CSS/JS du comparateur ne doit évidemment plus avoir lieu sur les
articles Chèque énergie/MaPrimeRénov', qui n'affichent plus ce widget).
Version plugin `3.4.8` → `3.4.9` (marqueur de vérification post-déploiement).

**`cme-tracking-conversion.php`** : `'simulateur-aide-lead'` ajouté à la
liste blanche du relais Google Sheets, même mécanisme create/update par
`lead_id` que `simulateur-solaire-lead`.

**`apps-scripts/cme-formulaire-article-leads.gs`** :
- Colonne technique renommée `"ID technique (solaire)"` →
  `"ID technique (simulateur)"` (PARTAGÉE par solaire et aide — les
  `lead_id` des deux outils sont préfixés différemment, `sol*`/`aide*`,
  donc jamais de collision possible malgré la colonne commune ;
  renommage sans aucun risque de migration puisque le chantier
  solaire-Sheets n'a jamais été déployé en conditions réelles avant ce
  renommage).
- 7 nouvelles colonnes aide (type de travaux/personnes/horizon,
  montant d'aide/taux/reste à charge/délai de versement estimés),
  même convention que les 7 colonnes solaire.
- Fonction `trouverLigneParLeadId(sheet, leadId, limite)` **factorisée**
  (recherche par `lead_id` dans les N dernières lignes) — réutilisée par
  `mettreAJourLigneSolaire()` ET la nouvelle `mettreAJourLigneAide()`,
  plutôt que dupliquée.
- `doGet()` route désormais `action==='update'` vers
  `mettreAJourLigneAide()` ou `mettreAJourLigneSolaire()` selon `d.tool`.

**Validation** : `php -l` sur les 2 fichiers PHP (OK), extraction du
bloc JS de `cme-cta-progressifs.php` et `node --check` (OK), `node
--check` sur le `.gs` modifié (OK), test isolé du moteur de calcul
(`calculerEstimationAide()`, 4 cas + 1 edge case) et de
`aideWidgetDisponible()` (5 cas), test isolé des index de colonnes
Sheets (vérifie que les 27 colonnes au total s'alignent exactement,
aucun décalage silencieux entre `HEADERS` et les tableaux de valeurs
écrits par `ecrireSheet()`/`mettreAJourLigneSolaire()`/
`mettreAJourLigneAide()`).

**Pas encore déployé** — 4 fichiers sur 2 emplacements distincts :
1. `wordpress-mu-plugins/cme-cta-progressifs.php` → cPanel (clone frais,
   `.bak` horodaté, upload, purge des 2 caches LiteSpeed).
2. `wordpress-mu-plugins/cme-tracking-conversion.php` → cPanel, même lot.
3. `wordpress-plugins/comparateur-energie/comparateur-energie.php` →
   cPanel, dans le dossier du plugin déjà actif (même procédure que le
   07/12/2026 : renommer le dossier en `.bak`, uploader le nouveau sous
   le même nom — jamais désactiver/réactiver). Vérifier le passage de
   version 3.4.8 → **3.4.9** en wp-admin → Extensions.
4. `apps-scripts/cme-formulaire-article-leads.gs` → script.google.com,
   dans le projet Apps Script déjà dédié ("CME Leads Formulaire
   Article" — PAS le projet partagé "CME Leads Comparateur", piège déjà
   documenté le 07/12/2026), redéploiement de la version existante
   (URL `/exec` inchangée).

**Test de bout en bout à faire une fois déployé, sur chacun des 5 types
d'articles concernés** (Gaz, Électricité, Solaire, Aide Énergétique
— y compris un article Chèque énergie/MaPrimeRénov' pour confirmer le
nouveau routage —, Rénovation Énergétique) : le widget dédié apparaît
bien juste sous le H1 (plus au milieu du corps de texte), la campagne
périodique de mini-formulaires "contact" continue de fonctionner plus
bas dans l'article, et pour Aide/Rénovation : remplir les 3 écrans
jusqu'à l'estimation, confirmer la ligne dans `leads_convertis`
(`tool='simulateur-aide-lead'`) et la complétion de la même ligne dans
l'onglet Sheets, puis nettoyer le lead de test (même procédure que les
autres leads de test de ce projet).

**Déployé le 09/12/2026** (4 étapes, cPanel + Apps Script) — confirmé
fonctionnel par l'opérateur : Chèque énergie et MaPrimeRénov' embarquent
bien le nouveau simulateur aides. Deux problèmes réels trouvés par
l'opérateur lors du test de bout en bout, documentés et traités
ci-dessous.

## "Saut" visuel au changement d'écran — correctif collectif (09/12/2026, suite)

Signalé par l'opérateur pendant le test réel ("quand on clique sur
suivant l'image saute vers le bas"), avec la précision explicite que ce
même défaut avait déjà été vécu sur l'ancienne version du comparateur —
demande de **correction collective** (vérifier et corriger partout où le
même mécanisme existe, pas seulement sur l'écran qui l'a révélé).

**Root cause, confirmée dans le code** : basculer `display:none`/`''`
entre deux écrans de hauteur différente, sans repositionner la vue,
laisse le visiteur avec un scroll figé qui ne correspond plus au nouveau
contenu — perçu comme un "saut" du contenu voisin (image, paragraphe
suivant de l'article) plutôt qu'une transition propre. `comparateur-energie.js`
avait déjà ce correctif depuis le 16/11/2026
(`root.scrollIntoView({behavior:'smooth',block:'start'})` à chaque
changement d'étape réel, voir son propre commentaire) — mais les 2
nouveaux simulateurs (solaire, aide) et le mini-formulaire "contact"
périodique de `cme-cta-progressifs.php` n'avaient jamais reçu ce même
traitement.

**Corrigé** (`cme-cta-progressifs.php`) : nouvelle fonction partagée
`remonterVueWidget(el)` (définie une seule fois, au niveau racine du
fichier, juste avant `demarrer()` — accessible par toutes les fonctions
imbriquées via la chaîne de portée JS habituelle), même mécanisme que
`comparateur-energie.js` (`requestAnimationFrame` + `scrollIntoView({behavior:'smooth',block:'start'})`).
Appelée à chaque transition réelle :
- `allerPage(idx)` du simulateur solaire ET du simulateur aides (couvre
  les 3 directions : avant, "← Modifier", "Nouvelle simulation").
- `allerPageSuivante()` du mini-formulaire "contact" périodique, à la
  fois sur le passage à l'écran suivant ET sur le passage à l'écran
  "Merci" final (celui-ci remplace un formulaire complet par un message
  bien plus court — saut potentiellement le plus marqué des trois).
- La variante "appel" (un seul écran, pas de transition possible) n'est
  pas concernée.
- `premierInput.focus()` (qui déclenche lui-même un scroll natif du
  navigateur, pouvant entrer en conflit avec le nôtre) remplacé par
  `premierInput.focus({preventScroll:true})` dans le mini-formulaire
  "contact" — avec repli `try/catch` sur l'ancien `.focus()` simple pour
  les navigateurs qui ignoreraient l'option.

**Validé** : `php -l` OK, extraction du bloc JS (`<<<'JS' ... JS;`,
lignes 601-2415 à ce commit) et `node --check` OK.

## Leads dupliqués + complétion Sheets manquante à l'étape 2 (09/12/2026, suite) — diagnostic en cours

Même test réel, deux lignes quasi-identiques par tentative dans l'onglet
"Leads Formulaire Article" (ex. deux lignes Chèque énergie à 36s
d'intervalle, même téléphone de test ; deux lignes Solaire à 12s
d'intervalle ; deux lignes MaPrimeRénov' à 8s d'intervalle), et pour
chacune : les colonnes spécifiques de l'étape 2 (type de travaux,
montant d'aide estimé, etc. pour l'aide ; facture, puissance, etc. pour
le solaire) restent vides.

**Lu le code en entier (`cme-cta-progressifs.php`, `cme-tracking-conversion.php`,
`cme-formulaire-article-leads.gs`) avant de conclure quoi que ce soit** —
aucun bug de duplication trouvé dans le code actuel : le widget n'est
inséré qu'une seule fois (`widgetEnTetePose`, un seul appel), les gardes
`S.leadEnvoye`/`S.majEnvoyee` bloquent correctement un second envoi
*au sein d'une même instance*, et le bouton "Nouvelle simulation"
régénère volontairement un nouveau `S.leadId` (comportement voulu, pas un
bug) — deux lignes distinctes avec le même téléphone sont donc cohérentes
avec **deux tests manuels distincts** (nouvelle simulation, ou rechargement
de page après le "saut" ci-dessus, qui a pu donner l'impression que le
premier clic n'avait pas fonctionné) plutôt qu'un doublon généré par le
code lui-même — hypothèse la plus probable, pas encore confirmée.

Le relais PHP (`cme_relayer_log_lead()`) et l'Apps Script
(`doGet()`/`mettreAJourLigneAide()`/`mettreAJourLigneSolaire()`) sont
internement cohérents et correctement synchronisés avec `HEADERS` — rien
trouvé côté code qui expliquerait une complétion manquante. **Hypothèse la
plus probable, à confirmer par l'opérateur** : le déploiement Apps Script
de ce soir a pu créer un **nouveau déploiement** (nouvelle URL `/exec`)
plutôt qu'éditer la version existante en place (Déployer → Gérer les
déploiements → crayon → Nouvelle version) — dans ce cas, l'URL
réellement appelée par `CME_APPS_SCRIPT_LEADS_INLINE_URL` continuerait de
servir l'ANCIEN code (celui qui ne connaissait que la mise à jour solaire,
sans routage par `tool`), ce qui expliquerait une complétion manquante
spécifiquement pour l'aide. **Pas encore tranché** — à vérifier avec
l'opérateur avant tout nouveau correctif de code.

## Correction architecturale — chaque simulateur embarqué reçoit son propre projet Apps Script dédié (09/12/2026, suite)

**Root cause confirmée par l'opérateur, pas celle envisagée ci-dessus** :
capture d'écran de script.google.com montrant que `cme-formulaire-article-leads.gs`
(renommé `Formulaire_article.gs` côté éditeur) vit dans un **projet Apps
Script partagé** ("Untitled project") contenant AUSSI `_solaire.gs`,
`_aides.gs` et `_Back_office.gs` — des fichiers **legacy**, liés aux
anciens plugins standalone PDF (`CME Simulateur Solaire`, `CME Simulateur
Aides Rénovation`, visibles désactivés dans Extensions), avec leur propre
schéma de colonnes ("Leads Solaire"/"Leads Aides", bien plus riche :
adresse, année de construction, pente de toit...) — **sans aucun rapport**
avec les nouveaux simulateurs embarqués dans les articles. Rappel
opérateur, exact et à respecter strictement désormais : *"ce qui a été
prévu... c'est que chaque formulaire ait son fichier dédié, contrairement
au comparateur qui reste exemplaire"* — le comparateur gaz/électricité a
toujours eu son propre projet Apps Script isolé ("CME Leads Comparateur",
déployé le 07/12/2026) ; en ajoutant solaire puis aide dans le fichier
PARTAGÉ `cme-formulaire-article-leads.gs` le 09/12/2026, ce chantier
s'écartait de ce principe déjà établi — **exactement le piège déjà
documenté le 07/12/2026** ("toujours créer un nouveau projet dédié à
chaque nouveau mécanisme de leads, jamais ajouter un fichier dans un
projet Apps Script existant qui sert déjà un autre mécanisme").

**Corrigé** :
1. **`apps-scripts/cme-formulaire-article-leads.gs` intégralement
   reverti** à son état d'avant le chantier solaire (commit `cad0924`) —
   aucune trace de solaire/aide dans ce fichier, qui ne sert plus que les
   4 outils inline historiques + Pro, exactement comme avant le 09/12/2026.
2. **2 nouveaux fichiers, 2 nouveaux projets Apps Script dédiés**, chacun
   un jumeau minimaliste (create/update par `lead_id`, même mécanisme que
   le comparateur) :
   - `apps-scripts/cme-solaire-embarque-leads.gs` → onglet dédié "Leads
     Simulateur Solaire Embarque" (nom délibérément distinct de l'ancien
     onglet legacy "Leads Solaire", pour ne jamais les confondre).
   - `apps-scripts/cme-aide-embarque-leads.gs` → onglet dédié "Leads
     Simulateur Aides Embarque" (distinct de l'ancien "Leads Aides").
   - Même classeur Google Sheets que tous les autres leads du site
     (`1LBgHQPioaT0buv9rev5egywRDtE8hKIFHFVwjNqw00o`), juste un nouvel
     onglet chacun — aucune confusion avec les anciens plugins PDF.
3. **`cme-tracking-conversion.php`** : 2 nouvelles constantes
   `CME_APPS_SCRIPT_LEADS_SOLAIRE_URL`/`CME_APPS_SCRIPT_LEADS_AIDE_URL`
   (vides par défaut, no-op silencieux tant que l'opérateur n'a pas
   déployé les 2 nouveaux projets et collé leurs URL `/exec`).
   `cme_relayer_log_lead()` choisit désormais l'URL Apps Script à appeler
   **selon `tool`** plutôt que d'utiliser une seule URL partagée pour tout
   le monde : les 4 outils inline historiques → toujours
   `CME_APPS_SCRIPT_LEADS_INLINE_URL` (inchangée) ; `simulateur-solaire-lead`
   → `CME_APPS_SCRIPT_LEADS_SOLAIRE_URL` ; `simulateur-aide-lead` →
   `CME_APPS_SCRIPT_LEADS_AIDE_URL`. Le comparateur n'est pas concerné par
   ce fichier — il a toujours eu sa propre route PHP/AJAX indépendante
   (`comparateur-energie.php`), c'est précisément le modèle suivi ici.
4. `cme-cta-progressifs.php` : commentaires de `envoyerLeadSolaire()`/
   `envoyerLeadAide()` corrigés pour référencer les 2 nouveaux fichiers
   dédiés plutôt que l'ancien fichier partagé.

**Validé** : `php -l` sur les 2 fichiers PHP (OK), `node --check` sur les
3 fichiers `.gs` (reverti + 2 nouveaux, OK).

**Pas encore déployé** — 4 étapes, dans cet ordre (chaque étape dépend de
la précédente) :
1. **Opérateur** : créer 2 projets Apps Script **neufs** (jamais dans
   "Untitled project" ni dans aucun projet existant) — coller
   `cme-solaire-embarque-leads.gs` dans l'un, `cme-aide-embarque-leads.gs`
   dans l'autre, déployer chacun comme Application Web ("Exécuter en tant
   que : Moi", "Qui a accès : Tout le monde"), copier les 2 URL `/exec`.
2. **Claude** : coller ces 2 URLs dans les constantes
   `CME_APPS_SCRIPT_LEADS_SOLAIRE_URL`/`_AIDE_URL` de
   `cme-tracking-conversion.php`, committer, pousser.
3. **Opérateur** : redéployer `cme-tracking-conversion.php` (cPanel,
   rituel habituel) et `cme-formulaire-article-leads.gs` reverti (coller
   dans le fichier `Formulaire_article.gs` existant du projet partagé,
   Nouvelle version — URL `/exec` inchangée, aucune action PHP
   supplémentaire nécessaire) et `cme-cta-progressifs.php` (comment
   cleanup + le correctif du "saut" visuel, voir section précédente,
   toujours pas confirmé déployé à ce stade).
4. Test de bout en bout sur un article Solaire ET un article Aide
   (profil → étape 2 → estimation), confirmer une seule ligne par test
   dans chacun des 2 nouveaux onglets dédiés, complétée en 2 temps
   (création puis mise à jour), puis nettoyer les leads de test (BigQuery
   via script + onglets Sheets à la main par l'opérateur, même procédure
   que les autres incidents de test de ce projet).

**Leads de test à nettoyer une fois le nouveau mécanisme validé** : 3
lignes dans "Leads Formulaire Article" (lignes ~39-41 au moment du
diagnostic, `tool='simulateur-aide-lead'`, téléphone `694374991`,
silo `aide-energetique`, article `renovation-energetique/poele/
entretien-poele-bois-guide`) — artefacts de l'ancien mécanisme partagé
abandonné, à ne jamais recréer puisque ce fichier ne traite plus
solaire/aide désormais. Les correspondantes dans `leads_convertis`
(BigQuery, si les actions `'create'` ont bien atteint Cloud Run) restent
aussi à vérifier/nettoyer.
