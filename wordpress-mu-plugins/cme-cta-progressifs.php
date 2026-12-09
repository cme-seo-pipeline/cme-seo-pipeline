<?php
/**
 * Plugin Name: CME - Formulaire de contact progressif
 * Description: Insere un mini-formulaire de contact interactif -- variante
 * 'contact' : 3 ECRANS de 2 champs chacun depuis le 24/11/2026 (schema
 * "2 -> 2 -> 2", voir chantier tout en bas) ; variante 'appel' : UN SEUL
 * ECRAN inchange (nom/prenom + telephone affiches ensemble, depuis le
 * 04/11/2026) -- case RGPD sur la derniere etape de saisie dans les deux
 * cas -- a une cadence croissante (300, 500, 700, 900, 1100 mots, puis tous
 * les 400 mots, plafonnee a 7 occurrences) dans le corps de chaque article,
 * avec les couleurs unifiees du site. Remplace les anciens boutons CTA qui
 * renvoyaient vers /contactez-un-expert/ : desormais le visiteur remplit
 * directement un mini-formulaire dans l'article, sans changer de page. Mode
 * apercu par defaut : visible uniquement avec ?cta60=1 dans l'URL. Pour
 * desactiver : supprimer ce fichier.
 *
 * CHANTIER DU 22/10/2026 (remplacement bouton -> formulaire) :
 *  - Demande explicite de l'operateur : plus de banniere flottante (Zendure,
 *    app Android -- retirees separement, voir CLAUDE.md), et le bouton CTA
 *    "Contactez un expert" devient un vrai mini-formulaire integre a
 *    l'article, pas juste un lien de plus vers la page de contact.
 *  - Pourquoi pas le shortcode WPForms directement : WordPress/WPForms
 *    decide COTE SERVEUR, avant le rendu de la page, s'il faut charger son
 *    CSS/JS/nonces, en detectant le shortcode dans le contenu stocke de
 *    l'article AU MOMENT DU RENDU. Un shortcode insere cote client par ce
 *    mu-plugin (apres le chargement de la page) arrive trop tard : WPForms
 *    n'aurait jamais chargé ses propres assets, et le formulaire ne
 *    fonctionnerait pas. D'ou un mini-formulaire maison (HTML/CSS/JS pur,
 *    sans dependance), seule option fiable pour une insertion dynamique.
 *  - Ce mecanisme est modulaire (une seule fonction creer() generatrice,
 *    reutilisee a chaque position) et s'applique automatiquement a TOUS
 *    les articles -- anciens et nouveaux -- sans avoir a retoucher le
 *    contenu stocke de chaque article un par un : le cote "retroactif"
 *    demande par l'operateur est couvert par construction, puisque ce
 *    script tourne deja sur chaque page article existante.
 *  - Champs : nom et prenom, telephone -- reduit de 4 a 2 questions le
 *    24/10/2026 a la demande explicite de l'operateur (email et code postal
 *    retires), pour minimiser la friction au remplissage. La case CGU/RGPD
 *    reste sur la derniere etape de saisie (desormais "telephone"). Les
 *    colonnes email/code_postal de leads_convertis et de l'onglet Sheets
 *    restent vides pour ces soumissions (gerees cote serveur sans erreur,
 *    aucune migration necessaire).
 *  - Soumission : poste directement vers le relais deja deploye et deja
 *    valide en prod, /wp-json/cme/v1/log-lead (voir cme-tracking-conversion.php),
 *    qui republie vers l'API Cloud Run -> table leads_convertis. Aucun
 *    nouveau code backend necessaire. tool = 'contact-expert-inline' pour
 *    distinguer ces soumissions des autres (formulaire page de contact,
 *    appel telephonique).
 *  - Cote pipeline.py : l'ancienne insertion de CTA statique a la
 *    publication (inserer_ctas_repartis) a ete desactivee pour les
 *    nouveaux articles, afin de ne pas superposer un vieux bouton statique
 *    ET le nouveau formulaire dynamique sur le meme article. Voir
 *    CLAUDE.md pour le detail et le script de nettoyage retroactif des
 *    anciens boutons deja publies.
 *
 * AJOUT DU 26/10/2026 (progression du formulaire -- demande operateur) :
 * journalise, pour chaque occurrence du formulaire, sa visibilite reelle
 * (IntersectionObserver), la progression etape par etape, et l'abandon
 * eventuel entre l'etape "nom/prenom" et l'etape "telephone" -- donnee
 * absente jusqu'ici (seules les soumissions COMPLETES etaient journalisees,
 * via envoyerLead/log-lead). Meme relais que le nouveau tracker de clics de
 * cme-tracking-conversion.php (/wp-json/cme/v1/log-interaction), buffer
 * local independant (pas de dependance d'ordre de chargement entre les deux
 * fichiers). Voir CLAUDE.md, section "Cartographie des clics et progression
 * du formulaire".
 *
 * AJOUT DU 01/11/2026 (demande operateur) : `temps_ms` (millisecondes
 * depuis le chargement de la page) sur chaque evenement form_vu/form_etape/
 * form_abandon -- pour savoir, pas seulement QUELLE position (n-ieme
 * formulaire) mais a quel INSTANT de la lecture le formulaire est vu/
 * engage/abandonne/soumis. Necessite la colonne `temps_ms` sur
 * interactions_contenu (scripts-maintenance/ajouter_colonne_temps_ms_interactions.py,
 * meme prealable que pour cme-tracking-conversion.php, voir CLAUDE.md).
 *
 * AJOUT DU 01/11/2026, suite (demande operateur) : nouveau mini-formulaire
 * "avant d'appeler", meme principe que le formulaire de contact ci-dessus
 * (nom/prenom + telephone, meme case RGPD obligatoire, meme validation),
 * mais dont la DERNIERE etape n'affiche pas un message "merci" -- elle
 * affiche un vrai bouton "Appeler maintenant" (lien tel:) : le lead est
 * capture AVANT que l'appel ne soit lance, et le visiteur garde la main sur
 * le moment ou l'appel part reellement (decision operateur, voir CLAUDE.md).
 * Objectif explicite : "l'ajustement au niveau du deploiement se fait une
 * seule fois" -- d'ou un parametre `variante` ajoute a creer() plutot qu'un
 * second generateur de formulaire duplique ; tout le reste (styles, RGPD,
 * validation, navigation, tracking de progression) est partage a 100% entre
 * les deux variantes.
 * Perimetre : articles uniquement (is_singular('post'), comme le formulaire
 * de contact), PAS le numero affiche en header/footer -- celui-ci reste un
 * lien tel: direct, inchange, a la demande explicite de l'operateur.
 * Frequence : UNE SEULE occurrence par article (pas periodique comme le
 * formulaire de contact), ajoutee en toute fin de contenu -- c'est la que
 * l'intention d'appel est la plus forte (lecteur qui a lu tout l'article),
 * et ca n'entre pas en concurrence avec les formulaires de contact
 * periodiques deja en place et deja mesures.
 * Pas de contournement (lien d'appel direct) sur ce bloc : formulaire
 * obligatoire pour commencer, a la demande explicite de l'operateur --
 * revisable plus tard sur la base de donnees reelles si la friction s'avere
 * trop forte.
 * Lead : meme relais que le formulaire de contact (/wp-json/cme/v1/log-lead),
 * mais `tool = 'appel-expert-inline'` (distinct de 'contact-expert-inline'
 * et de 'appel-telephone', voir cme-tracking-conversion.php) pour isoler ce
 * nouveau type de conversion dans les analyses -- et relaye vers le MEME
 * onglet Google Sheets que le formulaire de contact (meme fonction PHP cote
 * serveur, scope elargi, voir cme-tracking-conversion.php), avec source_page
 * et le tracking habituel (source_post_id, position, silo).
 *
 * CHANTIER DU 04/11/2026 (formulaire a un seul ecran + nouvelle cadence,
 * UNIFIE sur tous les silos/tous les articles -- demande explicite de
 * l'operateur, decidee sur la base des donnees de retention/clics/
 * abandon accumulees du 28/10 au 04/11, voir claude/objectif-100-leads-mois.md
 * et CLAUDE.md) :
 *  - Formulaire a UN SEUL ECRAN : nom/prenom ET telephone affiches en meme
 *    temps (plus de type Typeform "une question a la fois"), case RGPD
 *    sous les champs, UN SEUL bouton ("Envoyer" pour la variante contact,
 *    "Appeler maintenant" pour la variante appel -- meme comportement que
 *    le popup header deja en prod : le lead est envoye PUIS l'appel declenche
 *    par window.location.href = 'tel:...', en un seul clic). Motivation
 *    chiffree : 4 abandons sur 6 sessions ayant atteint l'ancienne derniere
 *    etape (telephone), soit ~67% -- la friction se jouait juste avant la
 *    soumission, pas a l'entree du formulaire.
 *  - Nouvelle cadence de placement (variante contact uniquement, le bloc
 *    "avant d'appeler" reste une occurrence unique en fin d'article,
 *    inchange) : 1er formulaire a 300 mots (encore 88% de retention a ce
 *    stade, pas de concurrence avec les images les plus cliquees, groupees
 *    a 100-170 mots) ; tous les 200 mots jusqu'a 1200 mots (zone ou se
 *    concentrait 100% de la conversion mesuree sous l'ancienne cadence a
 *    ~230 mots) ; tous les 400 mots au-dela (public residuel en forte
 *    baisse de retention, rendement marginal plus faible). Plafonne a 7
 *    occurrences meme sur les articles tres longs, pour ne jamais
 *    "wallpaperer" un article. Voir prochainSeuilContact() plus bas.
 *  - Tracking simplifie en consequence (plus d'etape intermediaire
 *    "telephone atteinte" puisqu'il n'y a plus qu'un seul ecran) :
 *    form_vu (visible) et form_etape=termine (soumis) suffisent ;
 *    form_abandon est redefini -- "vu mais jamais soumis" au lieu de
 *    "etape telephone atteinte sans soumettre" (etape='vu' au lieu d'un
 *    numero d'etape). Rupture de continuite ASSUMEE avec les indicateurs
 *    mesures du 28/10 au 04/11 (positions 1/2/3/5, taux d'abandon ~67%,
 *    cadence a 230 mots) : nouveau point de mesure prevu a 30 jours
 *    plutot qu'a 7-10 jours, decision explicite de l'operateur.
 *
 * CORRECTIF DU 04/11/2026, suite -- angle mort "bloc Colonnes" :
 * la boucle de placement du formulaire "contact" ne regardait que les
 * ENFANTS DIRECTS de .entry-content (zone.children), jamais une recherche
 * recursive. Un article dont le corps est redige avec un bloc Gutenberg
 * "Colonnes" (<div class="wp-block-columns"><div class="wp-block-column">
 * ...<p>...</p>...</div></div>) a donc tous ses <p>/<ul>/<ol>/<table>/
 * <figure>/<blockquote> reels NON eligibles (ce sont des enfants du <div>
 * wp-block-column, jamais des enfants directs de .entry-content), quelle
 * que soit la longueur totale de l'article -- confirme sur
 * attestation-de-contrat-delectricite (4461 mots, 0 formulaire "contact"
 * jamais pose) et 16 autres articles (audit exhaustif,
 * scripts-maintenance/auditer_angle_mort_colonnes_cta.py). Le bloc "avant
 * d'appeler" n'etait pas concerne (zone.appendChild(...) inconditionnel,
 * sans condition de tag), ce qui expliquait l'ecart observe (le bloc
 * "appel" apparait normalement, jamais le "contact", sur les memes
 * articles).
 * Corrige en "deplipant" (enfantsEffectifs()) tout <div class="wp-block-
 * columns"> / <div class="wp-block-column"> avant de construire la liste
 * de candidats -- la boucle de placement travaille desormais sur les
 * elements reels (<p>, <table>...) qu'ils contiennent, pas sur le
 * conteneur opaque. L'insertion elle-meme se fait sur le PARENT REEL de
 * l'element de reference (suivantEl.parentNode), plus sur `zone`
 * directement, puisque cet element peut desormais etre imbrique a
 * l'interieur d'un wp-block-column -- Node.insertBefore exige que le
 * noeud de reference soit un enfant DIRECT du noeud sur lequel on
 * l'appelle. Totalement retro-compatible : un article sans bloc Colonnes
 * n'a aucun <div> qui matche, enfantsEffectifs() renvoie alors exactement
 * la meme liste que zone.children, et suivantEl.parentNode === zone dans
 * ce cas (meme comportement qu'avant ce correctif).
 * Perimetre volontairement restreint a wp-block-columns/wp-block-column
 * (seule cause confirmee par l'audit a cette date) -- pas de
 * generalisation a tout <div> (ex. wp-block-group, ou un div d'embed/
 * widget) sans preuve similaire, pour ne pas inserer un formulaire a
 * l'interieur d'un bloc qui n'aurait pas la meme nature purement
 * structurelle.
 *
 * CORRECTIF DU 11/11/2026, suite -- angle mort "<article> brute" :
 * classer_cause_racine_17_angle_mort.py (04/11) avait identifie une DEUXIEME
 * cause distincte, laissee de cote ce soir-la : 6 articles (id=3489, 3488,
 * 3491, 3384, 3385, 3387) ont tout leur contenu reel enveloppe dans un
 * UNIQUE <article class=""> imbrique -- probablement un artefact d'import/
 * copie-collage, puisqu'une balise <article> a l'interieur du
 * post_content stocke n'a rien de semantique ici (le theme pose deja sa
 * propre balise <article class="type-post"> EN DEHORS de .entry-content,
 * voir document.querySelector('article.type-post') plus bas -- celle-ci
 * n'est jamais affectee par ce correctif). Resultat avant correctif :
 * .entry-content n'a QU'UN SEUL enfant direct (cet <article>), de tagName
 * 'ARTICLE' -- jamais P/UL/OL/TABLE/FIGURE/BLOCKQUOTE -- donc la boucle de
 * placement s'arretait immediatement sans jamais poser le moindre
 * formulaire "contact", quelle que soit la longueur reelle de l'article
 * (confirme : 0 formulaire sur les 6, de 1994 a 2849 mots).
 * Meme correctif, meme mecanisme que ci-dessus (enfantsEffectifs() deplie
 * desormais aussi tout <article>, pas seulement wp-block-columns/
 * wp-block-column) -- reutilise exactement la meme recursion et la meme
 * insertion sur le parent reel (suivantEl.parentNode.insertBefore),
 * aucune nouvelle mecanique necessaire. Totalement retro-compatible pour
 * les memes raisons que le correctif du 04/11 : un article sans <article>
 * imbrique n'est pas affecte. Perimetre etendu a <article> (sans
 * condition de classe, par opposition a wp-block-columns qui exige la
 * classe) car cette fois la preuve est specifique au TAG, observee sur
 * les 6 articles cites, et le seul <article> jamais rencontre par ce
 * script est soit le wrapper du theme (hors de .entry-content, jamais un
 * candidat), soit cet artefact d'import -- aucun troisieme cas connu.
 *
 * COMPARATEUR ENERGIE AU 1ER EMPLACEMENT (16/11/2026, perimetre resserre le
 * 07/12/2026) -- demande operateur explicite : remplacer UNIQUEMENT la 1ere
 * occurrence du mini-formulaire "contact-expert-inline" par le widget
 * comparateur-energie (plugin wordpress-plugins/comparateur-energie/),
 * anciens et nouveaux articles -- les occurrences suivantes (2e, 3e...)
 * restent creer(n,'contact') inchange ; le bloc "avant d'appeler" (variante
 * 'appel') et le popup du bouton telephone du header
 * (cme-tracking-conversion.php) ne sont pas concernes. Implementation cote
 * client, meme principe de couverture retroactive "gratuite" que le reste de
 * ce fichier -- aucune reecriture du contenu stocke de chaque article. Voir
 * comparateurDisponible()/creerComparateur()/initialiserComparateur() plus
 * bas, et le point d'entree expose window.cmeCmpInit par
 * comparateur-energie.js, qui doit lui-meme etre charge sur chaque article
 * (gate assoupli dans comparateur-energie.php : cme_cmp_enqueue_assets()
 * tourne desormais aussi sur is_singular('post'), pas seulement sur les
 * pages portant le shortcode reel). Filet de securite volontaire : si le
 * bootstrap (window.CME_CMP_BOOT/cmeCmpInit) est indisponible pour une
 * raison quelconque, OU si energieWidgetPour() renvoie null pour cet article
 * (voir plus bas, perimetre etendu le 09/12/2026), ce 1er
 * emplacement retombe simplement sur l'ancien mini-formulaire -- jamais de
 * placeholder "Chargement..." bloque a l'ecran, jamais de capture de lead
 * perdue a cette position.
 *
 * PERIMETRE RESSERRE (07/12/2026) -- a l'origine deploye "sur TOUS les
 * silos" (texte ci-dessus, inchange pour l'historique) : la mesure du
 * 07/12/2026 (requete BigQuery directe sur leads_convertis, 30 jours) a
 * confirme 0 lead `comparateur-energie` sur toute la periode -- le chantier
 * etait reste bloque en silence depuis le 16/11 (plugin standalone jamais
 * reellement installe/active en prod, malgre ce code mu-plugin deja pret et
 * redeploye plusieurs fois depuis pour d'autres raisons). Decision
 * operateur pour la relance : limiter explicitement a Gaz + Electricite
 * (grand public ET Pro, memes prefixes d'URL -- voir energieWidgetPour()
 * plus bas), plutot que de re-ouvrir a "tous les silos" sans discernement
 * comme la premiere fois.
 *
 * CORRECTIF (16/11/2026, meme jour, REVERSE le 09/12/2026 -- voir plus bas) --
 * data-eg toujours 'dual' : une premiere version de creerComparateur()
 * faisait varier data-eg selon le silo (gaz->'gaz', electricite->'elec'), a
 * tort -- EDEF='gaz'/'elec' ne presectionne pas un onglet, il VERROUILLE tout
 * le parcours sur une seule energie (aucun selecteur ni onglet de bascule,
 * voir comparateur-energie.js). Constate en prod par l'operateur juste apres
 * deploiement : silo Gaz -> comparatif gaz uniquement, silo Electricite ->
 * comparatif elec uniquement. Demande explicite (a l'epoque) : laisser le
 * lecteur choisir lui-meme, un seul comparateur bi-energie partout, aucune
 * presupposition par silo -- data-eg = 'dual' sans exception.
 *
 * CHANTIER DU 09/12/2026 (demande operateur explicite, 5 points, REVIENT sur
 * la decision ci-dessus) :
 *  1. Page 1 du comparateur (comparateur-energie.js, step1()) : PDL/PCE
 *     retires, remplaces par nom/telephone/case CGU des l'etape 1 -- le lead
 *     est desormais capture AVANT que le visiteur n'hesite sur le choix d'un
 *     fournisseur a l'etape 3 (rationnel operateur : trop d'options a la
 *     derniere etape fait abandonner des visiteurs jamais identifies).
 *  2. Un article du silo Gaz ne montre plus qu'un parcours gaz, un article
 *     du silo Electricite qu'un parcours electricite -- jamais les deux,
 *     jamais de toggle. Voir energieWidgetPour() plus bas, qui remplace
 *     SILOS_COMPARATEUR_ENERGIE (retire) : le mecanisme de verrouillage
 *     lui-meme existe deja depuis le 16/11 (inchange), seul le choix de ce
 *     qu'on lui passe revient en arriere.
 *  3. Etape 3 ("Souscrire a cette offre") : n'ouvre plus de formulaire --
 *     le lead (nom/telephone/consentement) etant deja connu depuis l'etape
 *     1, le clic envoie directement la demande et affiche la confirmation.
 *     Voir souscrire() dans comparateur-energie.js (remplace
 *     openLeadModal()+submitLead()).
 *  4. Un CTA personnalise est insere juste AVANT le widget (gaz ET
 *     electricite) -- voir creerCtaComparateur() plus bas, reutilise
 *     texteSousSilo (meme texte que l'accroche de l'ancien mini-formulaire,
 *     PAR_SOUS_SILO) plutot qu'une nouvelle table de contenu.
 *  5. Le widget est desormais aussi affiche sur le sous-silo "Chèque
 *     énergie" (silo Aide Energetique, seul sous-silo hors Gaz/Electricite a
 *     en beneficier), en version ELECTRICITE uniquement -- voir
 *     energieWidgetPour().
 * La page du vrai shortcode `[comparateur_energie]` (page dediee, hors de ce
 * mu-plugin) garde son propre defaut 'dual' -- seule l'insertion automatique
 * cote client geree ici est concernee par le point 2.
 *
 * CHANTIER DU 24/11/2026 (formulaire "contact-expert-inline" etendu a 6
 * champs, schema "2 -> 2 -> 2") -- demande operateur explicite, perimetre
 * STRICTEMENT limite a la variante 'contact' (le mini-formulaire periodique
 * dans le corps des articles) : la variante 'appel' ("avant d'appeler", fin
 * d'article) et le popup du bouton telephone du header
 * (cme-tracking-conversion.php) ne sont PAS concernes, inchanges a
 * l'identique.
 *  - Champs et ordre EXACTS demandes par l'operateur, groupes par paires de
 *    2 sur 3 ecrans : (1) nom et prenom + telephone, (2) appartement ou
 *    maison + proprietaire ou locataire, (3) code postal + adresse e-mail.
 *    Revient donc sur le principe "un seul ecran" du 04/11/2026, mais
 *    UNIQUEMENT pour cette variante -- pas un retour au Typeform
 *    "un-champ-a-la-fois" d'avant le 04/11 non plus : un compromis
 *    intermediaire (2 champs par ecran) propre a cette demande. La
 *    variante 'appel' reste a 1 seul ecran/2 champs, totalement inchangee
 *    (voir ETAPES_APPEL plus bas -- son code de rendu dans creer() est une
 *    branche separee de celle de 'contact', par securite : zero logique
 *    partagee qui pourrait regresser 'appel' en modifiant 'contact').
 *  - "Appartement ou maison" et "proprietaire ou locataire" sont des choix
 *    a 2 options (boutons a selectionner), pas des champs texte libres --
 *    meilleure qualification, zero ambiguite de saisie. Validation code
 *    postal (5 chiffres) et email (regex basique) ajoutee, memes principes
 *    que la validation deja en place sur prenom/telephone.
 *  - Indicateur de progression (3 points) ajoute en haut du formulaire --
 *    dans l'esprit de la barre de progression du tout premier formulaire
 *    (22/10/2026), disparue lors des simplifications successives.
 *  - Navigation : bouton "Suivant ->" sur les 2 premiers ecrans, "Envoyer
 *    ->" sur le dernier (ou la case RGPD, toujours sur la DERNIERE etape de
 *    saisie, inchangeant ce principe). Entree (clavier) = etape suivante,
 *    meme convention que l'ancien Typeform d'avant le 04/11/2026.
 *  - Tracking de progression etendu pour 'contact' uniquement : form_etape
 *    avec etape='1' (ecran 2 atteint) et etape='2' (ecran 3 atteint), en
 *    plus de form_vu/form_etape=termine deja en place -- redonne une vraie
 *    granularite d'abandon par ecran (DERNIER_ETAT.etape, utilise par le
 *    handler form_abandon), perdue lors du passage a l'ecran unique du
 *    04/11/2026. La variante 'appel' garde exactement son comportement
 *    actuel (etape toujours 'vu' jusqu'a 'termine', aucun ecran
 *    intermediaire -- rien ne change pour elle).
 *  - Donnees : 4 nouveaux champs dans le payload envoyerLead() pour la
 *    variante 'contact' uniquement (type_logement, statut_occupation,
 *    code_postal, email -- prenom/telephone inchanges) -- payload de la
 *    variante 'appel' strictement identique a avant (prenom/telephone
 *    seuls). Necessite 2 nouvelles colonnes BigQuery sur leads_convertis
 *    (type_logement, statut_occupation -- email/code_postal existaient
 *    deja) via scripts-maintenance/ajouter_colonnes_logement_leads.py, et
 *    un redeploiement de tracking-api/server.py (route /api/log-lead,
 *    action operateur, pas de CI/CD Cloud Run dans ce repo) AVANT le
 *    deploiement cPanel de ce fichier -- sinon ces 2 champs arriveraient
 *    au relais mais ne seraient pas repris dans la ligne BigQuery ecrite
 *    (le payload serait silencieusement tronque a ce que le code actuel du
 *    relais sait deja faire). 2 nouvelles colonnes Google Sheets ajoutees
 *    en derniere position de l'onglet "Leads Formulaire Article"
 *    (apps-scripts/cme-formulaire-article-leads.gs), meme convention que
 *    "CTA" -- necessite aussi un redeploiement operateur de ce script Apps
 *    Script (hors de portee de ce sandbox, script.google.com).
 *  - PREPARATION UNIQUEMENT a ce stade : build + validation locale (php -l,
 *    node --check sur le bloc JS extrait), PAS de deploiement cPanel --
 *    deploiement differe a la demande de l'operateur, suivant l'ordre
 *    ci-dessus (BigQuery -> Cloud Run -> Apps Script -> cPanel, dans cet
 *    ordre precis pour qu'aucun relais n'ecrive vers une colonne/un onglet
 *    qui n'existe pas encore).
 *
 * CHANTIER DU 01/12/2026 (refonte visuelle + personnalisation par
 * ARTICLE/SILO, demande operateur explicite -- voir CLAUDE.md, "Bilan de la
 * campagne des formulaires de conversion" puis "Design du mini-formulaire") :
 * perimetre VOLONTAIREMENT limite au design/couleur/icone/accroche -- le
 * nombre de formulaires par article, la cadence (prochainSeuilContact), le
 * nombre de champs et d'ecrans (PAGES_CONTACT/ETAPES_APPEL) restent
 * STRICTEMENT inchanges (demande explicite : "on ne touche ni le nombre de
 * formulaire par article, ni les autres").
 *  - Carte entierement repeinte dans l'esprit "Confiance chiffree" valide en
 *    mockup (fond navy degrade sur toute la carte, champs translucides,
 *    libelles clairs) -- avant ce chantier, seul le bandeau d'entete etait
 *    navy, le corps du formulaire restait sur fond bleu clair (#eff6ff) avec
 *    des champs blancs/bordure grise.
 *  - Identite couleur + icone (SVG inline, zero requete HTTP) par SILO (pas
 *    par sous-silo) : nouvelle table COULEUR_PAR_PREFIXE, 5 entrees (gaz
 *    orange/flamme, electricite bleu/eclair, aide-energetique violet/
 *    bouclier, renovation-energetique turquoise/maison, solaire or/soleil).
 *    Rajoute une identite PROPRE a "aide-energetique" et "renovation-
 *    energetique", qui partageaient jusqu'ici le meme texte generique
 *    (objet AIDES, voir PAR_PREFIXE) -- Renovation Energetique n'est pas
 *    industrialisee au quota quotidien (QUOTAS_SOUS_SILO ne la couvre pas),
 *    mais ce mu-plugin s'applique retroactivement a TOUS les articles deja
 *    publies, donc ses articles existants affichent deja ce formulaire.
 *  - Sous-silos "Pro" (B2B, silo Gaz/Electricite, voir CLAUDE.md "Sous-silos
 *    pro B2B", 01/12/2026) : MEME design/MEME couleur que le grand public du
 *    meme silo (coherent avec la decision architecturale du meme jour de les
 *    garder sous le silo existant plutot qu'un silo parallele) -- seule
 *    difference, un petit badge "Entreprise" en plus (PRO_SOUS_SILOS) et un
 *    ton de copie B2B deja porte par PAR_SOUS_SILO (aucune mecanique
 *    supplementaire necessaire pour ce dernier point).
 *  - Barre de progression (variante 'contact', 3 ecrans) : le segment actif
 *    reçoit desormais une pulsation CSS pure (@keyframes, zero JS/lib) --
 *    volonte operateur explicite d'un rendu "comme un jeu". Couleurs des
 *    segments inactifs eclaircies (etaient en navy a 15% d'opacite, donc
 *    quasi invisibles sur le nouveau fond entierement navy).
 *  - Personnalisation par ARTICLE ("Niveau 2", deja prevu dans CLAUDE.md
 *    comme chantier separe "dans quelques semaines" -- active maintenant a
 *    la demande explicite de l'operateur, en meme temps que la couleur/
 *    icone) : nouveau champ pipeline `promesse_cta` (genere par le LLM a
 *    partir du mot-cle/angle REEL de chaque article, voir generer_brief_silo()
 *    dans pipeline.py), stocke en post meta WordPress `_cme_cta_promesse`
 *    (register_post_meta ci-dessous, show_in_rest -- necessaire pour que
 *    pipeline.py puisse l'ecrire via l'API REST au moment de la publication).
 *    Lu cote client exactement comme CME_POST_ID (interpolation PHP unique en
 *    tete de script), avec repli en cascade si absent : promesse de l'article
 *    -> texte du sous-silo (PAR_SOUS_SILO, Niveau 1 du 12/11/2026) -> texte du
 *    silo (PAR_PREFIXE) -- jamais d'erreur ni de formulaire sans accroche.
 *    Variante 'appel' NON concernee (TEXTE_APPEL reste un message d'urgence
 *    universel, volontairement non personnalise par article).
 *  - ORDRE DE DEPLOIEMENT OBLIGATOIRE (meme logique que toute colonne
 *    BigQuery devant exister avant qu'un relais n'y ecrive, voir CLAUDE.md) :
 *    ce fichier (register_post_meta) DOIT etre deploye en cPanel AVANT que
 *    pipeline.py n'envoie `_cme_cta_promesse` dans le payload `meta` d'un
 *    POST /wp/v2/posts -- WordPress ignore silencieusement (sans erreur) une
 *    cle de meta non enregistree via register_post_meta/show_in_rest. Meme
 *    contrainte pour le script retroactif
 *    (scripts-maintenance/retrofit_promesse_cta_articles.py) : a ne lancer
 *    qu'une fois ce fichier deploye.
 *
 * CHANTIER DU 01/12/2026, suite -- questionnaire specifique aux sous-silos
 * Pro (B2B) : demande operateur explicite ("appartement ou maison"/
 * "proprietaire ou locataire" n'ont aucun sens pour une entreprise ; il faut
 * un numero SIREN/SIRET, si l'entreprise est en cours de creation, et des
 * questions adaptees a cette cible). Profondeur tranchee par question
 * explicite a l'operateur (cout d'une mauvaise UX trop eleve pour deviner
 * sur un segment tout neuf, zero donnee de conversion) : "3 ecrans / 6
 * champs -- comme le grand public" (recommande et retenu), plutot qu'une
 * version reduite a 4 ou 2 champs.
 *  - Nouvelle table PAGES_CONTACT_PRO (meme structure que PAGES_CONTACT,
 *    schema "2 -> 2 -> 2" identique), consultee a la place de PAGES_CONTACT
 *    quand estSousSiloPro est vrai (variante 'contact' UNIQUEMENT -- la
 *    variante 'appel', ETAPES_APPEL, n'est pas concernee, aucun changement).
 *    Ecran 1 INCHANGE (nom/prenom + telephone, la question du contact
 *    humain reste la meme quelle que soit la cible). Ecran 2 : nom de
 *    l'entreprise (texte) + statut (choix "Deja creee"/"En cours de
 *    creation") a la place de logement/occupation. Ecran 3 : SIRET ou
 *    SIREN (texte, OPTIONNEL -- une entreprise en cours de creation n'a pas
 *    encore ce numero) + e-mail PROFESSIONNEL, a la place de code postal
 *    (moins pertinent en B2B qu'un canal de recontact).
 *  - Nouvelle notion de champ OPTIONNEL (champDef.optionnel, voir
 *    validerChampContact) -- premiere utilisation de ce concept dans ce
 *    fichier (jusqu'ici, tout champ affiche etait obligatoire pour avancer).
 *    Court-circuite la validation si la valeur est vide, sans empecher la
 *    validation normale si une valeur EST saisie (ex. un SIRET renseigne est
 *    quand meme verifie : 9 chiffres (SIREN) ou 14 (SIRET)).
 *  - REVU LE MEME JOUR (decision operateur explicite, avant tout
 *    deploiement) : la premiere version envoyait entreprise/statut_entreprise/
 *    siret comme NOUVELLES cles de payload, ce qui aurait exige une cascade a
 *    3 etapes (colonne BigQuery -> route Cloud Run -> colonne Google Sheets,
 *    meme famille que le chantier du 24/11/2026) avant toute industrialisation
 *    reelle d'un sous-silo Pro. Operateur a tranche : "pas la peine d'ajouter
 *    d'autres colonnes, on garde le meme ordre" -- les 3 champs Pro
 *    REUTILISENT desormais directement les cles existantes du grand public
 *    (type_logement/statut_occupation/code_postal), seuls label/type/options
 *    changent dans PAGES_CONTACT_PRO. Consequence directe : AUCUNE cascade
 *    BigQuery/Cloud Run/Sheets necessaire -- tracking-api/server.py,
 *    leads_convertis et apps-scripts/cme-formulaire-article-leads.gs
 *    fonctionnent sans la moindre modification, exactement comme pour le
 *    grand public. L'operateur renommera lui-meme, a la main dans l'onglet
 *    Sheets, les en-tetes des colonnes concernees en libelles a double sens
 *    (ex. "Logement / Entreprise", "Occupant / Statut", "Code Postal /
 *    SIRET") -- un simple renommage de cellule, aucun redeploiement de code
 *    necessaire pour ca. envoyerLead() ne distingue plus Pro/grand public
 *    dans la construction du payload (meme cles des deux cotes) ; le
 *    parametre estPro est conserve pour le message "Merci" et le badge
 *    uniquement.
 *
 * CHANTIER DU 03/12/2026 -- reduction a 2 ecrans / 4 champs, variante
 * 'contact' UNIQUEMENT (grand public ET Pro), demande operateur explicite
 * ("revenir a l'ancien design" -- entendu ici comme une nouvelle reduction,
 * pas un retour bit-a-bit au formulaire a 2 champs/1 ecran du 04/11/2026,
 * qui n'a jamais eu de case code postal/creneau). ETAPES_APPEL (variante
 * 'appel') non concernee, aucun changement.
 *  - Ecran 1 INCHANGE pour les deux variantes (nom/prenom + telephone).
 *  - Ecran 2 (dernier ecran, porte donc toujours la case RGPD) : grand
 *    public -> code postal (cle 'code_postal', validation 5 chiffres
 *    inchangee) + creneau de rappel (nouveau). Pro -> SIRET/SIREN (meme
 *    cle 'code_postal' deja reutilisee pour le SIRET depuis le 01/12/2026,
 *    meme validation 9/14 chiffres, toujours OPTIONNEL) + creneau de
 *    rappel (nouveau, identique au grand public).
 *  - Abandonnes entierement pour les DEUX variantes (plus aucune trace
 *    dans le formulaire, decision operateur explicite) : type_logement
 *    (appartement/maison grand public, nom d'entreprise Pro),
 *    statut_occupation (proprietaire/locataire grand public, statut de
 *    creation Pro), email. Les leads deja en base avec ces champs
 *    renseignes restent inchanges ; seuls les NOUVEAUX leads a partir de
 *    ce deploiement auront ces 3 colonnes vides.
 *  - Nouveau champ "creneau de rappel" (cle 'creneau_rappel', nouveau
 *    type de champDef 'creneau') : DEUX listes deroulantes dans un seul
 *    bloc -- JOUR (Aujourd'hui / Demain / Cette semaine) et HEURE (9h-12h /
 *    12h-14h / 14h-17h / 17h-19h), options exactes demandees par
 *    l'operateur. Valeur combinee et envoyee comme une seule chaine
 *    ("Aujourd'hui / 9h-12h") plutot que 2 colonnes separees -- plus
 *    simple cote relais/Sheets pour une info qui n'a de sens qu'ensemble.
 *    Validation : les DEUX selections sont obligatoires (pas de notion de
 *    champ optionnel ici, a la difference du SIRET Pro).
 *  - CASCADE DE DONNEES (meme famille que le chantier du 24/11/2026,
 *    meme ordre de deploiement obligatoire -- BigQuery AVANT Cloud Run
 *    AVANT ce fichier cPanel, sinon le relais recevrait creneau_rappel
 *    sans jamais l'ecrire nulle part, perte silencieuse) :
 *    1. Nouvelle colonne BigQuery `creneau_rappel` (STRING) sur
 *       leads_convertis -- scripts-maintenance/ajouter_colonne_creneau_rappel_leads.py
 *       (DDL, exception lecture-seule habituelle, a executer une seule
 *       fois via le pont GitHub Actions).
 *    2. tracking-api/server.py, route /api/log-lead : nouvelle cle
 *       `creneau_rappel` dans le dict `row` a forme fixe -- necessite un
 *       redeploiement Cloud Run operateur (pas de CI/CD Cloud Run dans ce
 *       repo), comme a chaque fois que ce fichier gagne un nouveau champ.
 *    3. apps-scripts/cme-formulaire-article-leads.gs : nouvelle colonne
 *       "Creneau de rappel" en derniere position de l'onglet "Leads
 *       Formulaire Article" -- necessite un redeploiement operateur sur
 *       script.google.com.
 *    4. Ce fichier (cPanel) -- EN DERNIER, une fois (1)-(3) confirmes.
 *
 * SUITE DU 03/12/2026 (meme jour) -- retour au design visuel en 2 tons,
 * demande operateur separee et distincte de la reduction de champs
 * ci-dessus (meme fichier, meme lot de deploiement cPanel -- "une bonne
 * fois pour toute"). Portee clarifiee par AskUserQuestion : la reference
 * exacte demandee par l'operateur n'etait AUCUN des designs historiques
 * de ce docblock (ni le 4-silos-couleurs d'avant le 22/10, ni le navy
 * 2-tons du 22/10-01/12), mais le popup du bouton telephone du header
 * (creerPopupAppel(), cme-tracking-conversion.php, construit le 01/11/2026,
 * JAMAIS touche par le reskin du 01/12/2026 ci-dessus) -- carte blanche
 * contenant un bandeau d'en-tete au degrade navy (titre + reassurance
 * uniquement) suivi d'un corps bleu clair (#eff6ff) a texte sombre.
 * Perimetre confirme par l'operateur sur un apercu HTML/Playwright
 * (3 cartes : ecran 1 inchange, ecran 2 grand public, ecran 2 Pro) avant
 * toute modification de ce fichier, avec deux hypotheses explicitement
 * annoncees et validees : (1) perimetre limite au mini-formulaire
 * uniquement (pas les schemas SVG/carte-titre de pipeline.py, hors de ce
 * fichier) ; (2) la rangee de badges ("Gratuit"/silo/"Entreprise") et
 * l'animation de pulsation du point de progression (toutes deux ajoutees
 * le 01/12/2026, absentes du popup de reference) sont retirees.
 *  - Carte `d` : le degrade navy plein (background sur toute la carte)
 *    est retire de `d.style.cssText` (qui ne garde que la geometrie) --
 *    il vit desormais uniquement dans le bloc d'en-tete de `d.innerHTML`
 *    (titre + reassurance, sans badges).
 *  - `corpsWrap` : fond repasse de transparent (01/12/2026) a `#eff6ff`
 *    (bleu clair), comme avant le reskin.
 *  - Tous les champs (texte/tel/creneau/choix -- ce dernier mort, voir
 *    plus haut), labels, select, RGPD, erreurs et l'ecran "Merci"
 *    repassent en texte sombre sur fond clair (`#374151`/`#111827` pour
 *    le texte, `#fff` + bordure `#e5e7eb` pour les champs, `#6b7280` pour
 *    le RGPD, `#dc2626` pour les erreurs) -- memes valeurs que le popup
 *    de reference.
 *  - Points de progression : couleur inactive `#dbeafe` (visible sur fond
 *    clair, remplace le `rgba(255,255,255,.18)` quasi invisible pensé
 *    pour fond navy) ; classe `cme-mf-point-actif` (pulsation) plus
 *    appliquee nulle part -- sa regle CSS reste definie dans
 *    injecterStyles() (code mort inoffensif, meme convention que
 *    `inserer_ctas_repartis()`/`ANGLE_TRANSACTIONNEL_GENERIQUE` ailleurs
 *    dans ce projet) au cas ou l'animation reviendrait un jour.
 *  - Rangee de badges retiree entierement (badgeGratuitHtml/badgeProHtml/
 *    badgeSiloHtml/rangeeBadgesHtml + l'assignation `var coul = ...`) --
 *    `COULEUR_PAR_PREFIXE` (la table elle-meme) n'est PLUS REFERENCEE nulle
 *    part dans ce fichier depuis ce commit, mais volontairement LAISSEE EN
 *    PLACE (jamais supprimee) : meme logique de reversibilite que les
 *    autres mecanismes "garde mais plus appele" de ce projet -- a reutiliser
 *    telle quelle si les badges par silo reviennent un jour. `estSousSiloPro`
 *    et toutes ses utilisations FONCTIONNELLES (contenu des champs,
 *    validation, message "Merci") restent intactes -- seul son usage
 *    decoratif (le badge "Entreprise") disparait.
 *  - ETAPES_APPEL (variante 'appel') : ses CHAMPS restent inchanges (2
 *    champs/1 ecran, jamais concernes par aucun des deux chantiers du
 *    03/12/2026) -- mais son CHROME VISUEL (carte `d`/`corpsWrap`/RGPD/
 *    erreurs, tous partages avec la variante 'contact' dans le code) suit
 *    automatiquement le meme retour au design en 2 tons, puisque ces
 *    elements sont communs aux deux variantes.
 *  - Apercu valide par l'operateur avant toute edition de ce fichier
 *    ("Oui cela convient parfaitement").
 *
 * STATUT (03/12/2026, fin de journee) : les deux chantiers ci-dessus
 * (reduction a 4 champs/2 ecrans + retour au design en 2 tons) sont tous
 * les deux prets cote code dans ce meme fichier -- build + validation
 * locale faites (php -l, node --check sur le bloc JS extrait), **aucun
 * deploiement cPanel effectue a ce stade**. Un seul lot de deploiement
 * cPanel (cloudshell download, .bak horodate, upload, purge des 2 caches
 * LiteSpeed, verifier avec ?t=$RANDOM) couvrira les deux changements a la
 * fois, comme demande par l'operateur. Cote donnees, seule la reduction
 * de champs a une cascade (voir plus haut, etapes 1-3, BigQuery deja
 * confirmee) -- le retour au design visuel n'introduit aucun nouveau
 * champ et n'a besoin d'aucune action Cloud Run/Apps Script.
 */
if (!defined('ABSPATH')) {
    exit;
}

// Post meta `_cme_cta_promesse` (01/12/2026, voir docblock) -- promesse
// courte generee par article, lue cote client plus bas. show_in_rest est
// necessaire pour que pipeline.py (publication) et le script retroactif de
// maintenance puissent l'ecrire via l'API REST WordPress standard (meme
// authentification Application Password que le reste du pipeline).
add_action('init', function () {
    register_post_meta('post', '_cme_cta_promesse', [
        'type' => 'string',
        'single' => true,
        'show_in_rest' => true,
        'sanitize_callback' => 'sanitize_text_field',
        'auth_callback' => function () {
            return current_user_can('edit_posts');
        },
    ]);
});

add_action('wp_footer', function () {
    if (!is_singular('post')) {
        return;
    }
    // Identifiant de l'article courant (attribution du lead cote BigQuery,
    // source_post_id) + promesse personnalisee par article (01/12/2026,
    // voir docblock) -- seules valeurs interpolees cote PHP, le reste du
    // script est un bloc JS statique (nowdoc) plus bas. wp_json_encode gere
    // l'echappement (accents, apostrophes, guillemets) sans risque -- meme
    // precaution que partout ailleurs dans ce projet pour les apostrophes.
    $promesse_article = (string) get_post_meta(get_the_ID(), '_cme_cta_promesse', true);
    echo "<script id=\"cme-cta-progressifs-data\">var CME_POST_ID=" . (int) get_the_ID() . ";var CME_CTA_PROMESSE=" . wp_json_encode($promesse_article) . ";</script>\n";
    echo "<script id=\"cme-cta-progressifs\">\n";
    echo <<<'JS'
(function () {
  'use strict';

  // ── REGLAGES ────────────────────────────────────────────────────────────
  var MODE = 'actif';         // 'apercu' : visible seulement avec ?cta60=1 | 'actif' : tous les visiteurs | 'off'
  var MAX_FORMULAIRES_CONTACT = 7;   // plafond volontaire (04/11/2026) -- jamais "wallpaperer" un article tres long
  var MOTS_FIN_MIN = 120;     // pas de formulaire s'il reste moins de mots que cela
  var API_LEAD = '/wp-json/cme/v1/log-lead';   // relais deja deploye (cme-tracking-conversion.php)

  // Cadence de placement du formulaire CONTACT (04/11/2026, voir docblock) --
  // seuil en mots lus depuis le DEBUT de l'article (position ABSOLUE, pas une
  // distance depuis le formulaire precedent) pour le (poses+1)-ieme
  // formulaire deja pose : 300, 500, 700, 900, 1100 (pas de 200 mots), puis
  // 1500, 1900, 2300... (pas de 400 mots) au-dela.
  function prochainSeuilContact(poses) {
    if (poses < 5) { return 300 + poses * 200; }
    return 1100 + (poses - 4) * 400;
  }

  // CTA "avant d'appeler" (01/11/2026) -- une seule occurrence par article,
  // voir docblock plus haut. Meme numero que le bouton du header
  // (wordpress-mu-plugins/cme-header-tel-style.php), affiche a l'identique.
  var MOTS_MIN_CTA_APPEL = 300;   // pas de CTA appel sur un article trop court (stub)
  var TEL_NUMERO = '+33189713648';
  var TEL_AFFICHAGE = '01 89 71 36 48';
  var TEXTE_APPEL = '📞 Besoin d’une réponse immédiate ? Parlez à un conseiller énergie';

  // Couleurs UNIFIEES sur tout le site (22/10/2026, a la demande du porteur de
  // projet) -- avant, chaque silo avait son propre gradient (bleu/ambre/vert).
  // Desormais une seule identite visuelle, reprise du logo du site (fond
  // navy #0a1120 -> bleu accent #60a5fa) pour que le formulaire soit tout de
  // suite reconnu comme "le site officiel" partout, quel que soit le silo.
  // Bouton d'action en orange/ambre (deja present sur le site, silo aides) :
  // contraste chaud sur fond froid, volontairement different du fond pour
  // que le bouton "ressorte" visuellement -- c'est ce contraste de couleur,
  // pas l'harmonie avec le fond, qui pousse le plus au clic sur un CTA.
  var FORMULAIRE_FOND1 = '#0f172a';     // navy, proche du logo (#0a1120)
  var FORMULAIRE_FOND2 = '#1e3a8a';     // bleu de marque, deja utilise gaz/electricite
  var FORMULAIRE_ACCENT = '#f59e0b';    // ambre, deja utilise silo aides -- couleur du bouton

  var GAZ = { texte: 'Comparez les offres Gaz au meilleur prix' };
  var ELEC = { texte: 'Comparez les offres Électricité au meilleur prix' };
  var AIDES = { texte: 'Calculez vos aides à la rénovation' };
  var SOLAIRE = { texte: 'Estimez votre installation solaire' };
  // ZENDURE (partenariat d'affiliation Awin) et la banniere flottante "app/expert"
  // ont ete retires le 22/10/2026 a la demande explicite du porteur de projet --
  // plus aucune banniere flottante sur le site, quelle qu'elle soit. Le bouton CTA
  // qui renvoyait vers /contactez-un-expert/ est remplace ici par un mini-formulaire
  // integre (voir creer() plus bas) : plus de lien sortant du tout non plus. Code
  // retire reste dans l'historique git si l'un ou l'autre devait reprendre un jour.
  var PAR_PREFIXE = { 'gaz': [GAZ], 'electricite': [ELEC], 'aide-energetique': [AIDES], 'renovation-energetique': [AIDES], 'solaire': [SOLAIRE] };

  // Identite couleur + icone PAR SILO (01/12/2026, demande operateur :
  // "design personnalise couleur et logo par sous-silos" -- interprete au
  // niveau SILO plutot que sous-silo : une icone/couleur par sous-silo
  // serait ~40 entrees a maintenir pour un gain visuel marginal, et romprait
  // la coherence visuelle au sein d'un meme silo). Icones = pictogrammes
  // generiques du secteur (flamme, eclair, soleil...), pas un logo de marque
  // -- inline SVG, donc zero requete HTTP supplementaire, conforme a la
  // contrainte de legerete/performance demandee. accent = couleur pleine
  // (pastille/segment actif), accentClair = variante eclaircie pour le texte
  // sur fond navy (lisibilite). Renovation Energetique recoit ici sa PROPRE
  // identite (turquoise) -- elle partageait jusqu'ici le texte generique
  // d'Aide Energetique (objet AIDES) sans aucune distinction visuelle.
  //
  // PLUS UTILISEE depuis le 03/12/2026 (retrait de la rangee de badges, voir
  // docblock) -- gardee en place, jamais supprimee, meme convention de
  // reversibilite que les autres mecanismes "garde mais plus appele" de ce
  // projet (inserer_ctas_repartis(), ANGLE_TRANSACTIONNEL_GENERIQUE).
  var COULEUR_PAR_PREFIXE = {
    'gaz': {
      accent: '#F97316', accentClair: '#fdba74', nom: 'Gaz',
      icone: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2c2 4-2 5-2 9a4 4 0 0 0 8 0c0-3-2-4-2-7 3 2 4 6 4 9a6 6 0 0 1-12 0c0-5 3-7 4-11z"></path></svg>'
    },
    'electricite': {
      accent: '#38BDF8', accentClair: '#7dd3fc', nom: 'Électricité',
      icone: '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M13 2 3 14h7l-1 8 10-12h-7l1-8z"></path></svg>'
    },
    'aide-energetique': {
      accent: '#A78BFA', accentClair: '#c4b5fd', nom: 'Aide Énergétique',
      icone: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2l8 4v6c0 5-3.4 8.4-8 10-4.6-1.6-8-5-8-10V6l8-4z"></path><path d="m9 12 2 2 4-4"></path></svg>'
    },
    'renovation-energetique': {
      accent: '#2DD4BF', accentClair: '#5eead4', nom: 'Rénovation',
      icone: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 11.5 12 4l9 7.5"></path><path d="M5.5 10v9.5h13V10"></path><path d="M10 19.5v-6h4v6"></path></svg>'
    },
    'solaire': {
      accent: '#FACC15', accentClair: '#fde047', nom: 'Solaire',
      icone: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"></path></svg>'
    }
  };

  // Sous-silos "Pro" (B2B, silo Gaz/Electricite -- voir CLAUDE.md, "Sous-silos
  // pro B2B", 01/12/2026) : MEME design/MEME couleur que le grand public du
  // meme silo (COULEUR_PAR_PREFIXE lookup par `prefixe`, inchange) -- cette
  // liste sert uniquement a afficher un petit badge "Entreprise" en plus. Les
  // 10 sous-silos n'ont encore AUCUN article publie au 01/12/2026 (categories
  // WordPress tout juste creees, pas encore au quota quotidien) : sans effet
  // visible aujourd'hui, prepare simplement le terrain pour quand ils seront
  // industrialises.
  var PRO_SOUS_SILOS = [
    'gaz/contrat-gaz-pro', 'gaz/facture-gaz-pro', 'gaz/compteur-gaz-pro',
    'gaz/fournisseur-gaz-pro', 'gaz/marche-gros-gaz',
    'electricite/contrat-electricite-pro', 'electricite/facture-electricite-pro',
    'electricite/compteur-electricite-pro', 'electricite/fournisseur-electricite-pro',
    'electricite/multi-sites-electricite'
  ];

  // Perimetre du comparateur energie (07/12/2026, decision operateur
  // explicite) : relance du chantier du 16/11/2026, qui etait reste "en
  // attente" -- 0 lead `comparateur-energie` mesure sur les 30 jours
  // precedents (confirme le 07/12 par requete BigQuery directe), signe que
  // le plugin standalone n'avait jamais ete reellement installe/active en
  // prod malgre le code cote mu-plugin deja pret et deploye depuis. Pour
  // eviter de repeter le meme blocage (chantier qui stagne sans que
  // personne ne s'en apercoive, faute de decision explicite de perimetre ET
  // de verification de bout en bout), le perimetre est desormais fige en
  // code plutot que laisse a "tous les silos" par defaut.
  //
  // ETENDU + MODIFIE le 09/12/2026 (demande operateur explicite, chantier en
  // 5 points) : energieWidgetPour() remplace l'ancien tableau
  // SILOS_COMPARATEUR_ENERGIE et fait DEUX choses a la fois desormais :
  //  1. Decide SI le widget apparait sur cet article (Gaz, Electricite --
  //     grand public ET Pro, memes prefixes -- plus, nouveau, le sous-silo
  //     "Chèque énergie" malgre son prefixe `aide-energetique` hors
  //     perimetre).
  //  2. Decide QUELLE energie y est verrouillee -- REVIENT sur la decision
  //     du 16/11/2026 ("data-eg toujours 'dual', jamais de presupposition
  //     par silo", voir l'historique dans CLAUDE.md) : nouvelle demande
  //     operateur explicite, opposee a celle du 16/11 -- un article du silo
  //     Gaz ne doit montrer QU'un parcours gaz, un article du silo
  //     Electricite QU'un parcours electricite (jamais les deux, jamais de
  //     toggle de choix). Le code JS qui verrouille reellement une energie
  //     (comparateur-energie.js, conditions `if(EDEF==='dual')`) n'a pas
  //     change depuis le 16/11 -- cette decision n'avait fait que revenir a
  //     toujours passer 'dual', sans jamais retirer le mecanisme de
  //     verrouillage lui-meme : le repasser a 'gaz'/'elec' suffit donc a
  //     restaurer exactement le comportement deja construit et deja teste a
  //     l'epoque.
  // Le vrai shortcode `[comparateur_energie]` (page dediee
  // /comparateur-energie-electricite-gaz/, hors de ce mu-plugin) n'est PAS
  // concerne par ce verrouillage -- il garde son propre defaut 'dual'
  // (energie choisie par le visiteur), inchange : cette fonction ne
  // s'applique qu'a l'insertion automatique cote client geree ici.
  function energieWidgetPour(prefixeSilo, sousSilo) {
    if (prefixeSilo === 'gaz') { return 'gaz'; }
    if (prefixeSilo === 'electricite') { return 'elec'; }
    // Chèque énergie (01/12/2026 pour la creation du concept de sous-silo
    // hors perimetre -- cette affectation precise est nouvelle le
    // 09/12/2026) : seul sous-silo hors Gaz/Electricite a recevoir le
    // widget, en version ELECTRICITE uniquement (demande operateur
    // explicite) -- un beneficiaire du cheque energie reste un
    // consommateur d'electricite avant tout, comparer son contrat elec
    // reste pertinent sur cet article alors que comparer du gaz ne le
    // serait pas forcement.
    if (prefixeSilo === 'aide-energetique' && sousSilo === 'cheque-energie') { return 'elec'; }
    // MaPrimeRénov' (09/12/2026, demande operateur explicite, meme jour que
    // le correctif de capture du lead etape 1) : 2e sous-silo hors perimetre
    // Gaz/Electricite a recevoir le widget, en version ELECTRICITE comme
    // Cheque energie -- decision explicite de l'operateur ("electricite pour
    // les deux : cheque et maprimerenov"), malgre un angle editorial qui
    // couvre aussi bien le remplacement d'une chaudiere gaz qu'une pompe a
    // chaleur electrique -- pas de regle metier deduite, un choix assume.
    if (prefixeSilo === 'aide-energetique' && sousSilo === 'maprimerenov') { return 'elec'; }
    return null;
  }

  // Personnalisation par SOUS-SILO (12/11/2026, demande operateur : messages
  // plus "frappants", avec une promesse de prise en charge specifique au
  // sujet reel de l'article, plutot que le message generique par silo
  // ci-dessus qui reste identique sur ~1000 articles). Niveau 1 d'un
  // chantier en deux temps (voir CLAUDE.md, section "Personnalisation des
  // messages CTA") : ceci est purement cote client, sans nouvelle donnee
  // backend -- le sous-silo est deja dans le 2e segment du chemin d'URL
  // (ex. /aide-energetique/aide-isolation/). Niveau 2 (promesse unique par
  // ARTICLE, pas par sous-silo) prevu comme chantier separe ulterieurement.
  //
  // Cles au format 'prefixe-silo/slug-sous-silo', VERIFIEES contre les
  // vrais slugs WordPress le 12/11/2026 (scripts-maintenance/lister_categories_wp.py,
  // pont GitHub Actions) -- pas devinees : certaines categories "Aide
  // Énergétique" ont ete creees manuellement en wp-admin (ex. "Aide pompe
  // à chaleur", "Aide isolation"), donc leur slug WordPress reel n'etait
  // pas garanti identique a une simple sanitisation du nom. Couvre TOUS
  // les sous-silos ayant deja des articles publies (pas seulement les
  // sous-silos du quota quotidien QUOTAS_SOUS_SILO, qui n'en est qu'un
  // sous-ensemble) -- un sous-silo absent de cette table retombe
  // simplement sur le message de silo generique ci-dessus (PAR_PREFIXE),
  // jamais d'erreur ni de formulaire manquant.
  var PAR_SOUS_SILO = {
    // Gaz
    'gaz/bouteilles': 'Trouvez le meilleur prix de bouteille de gaz près de chez vous',
    'gaz/chauffage-gaz': 'Optimisez votre chauffage au gaz : comparez et économisez',
    'gaz/comparatifs-fournisseurs-gaz': 'Comparez les fournisseurs de gaz et changez en 5 minutes',
    'gaz/contrat-gaz': 'Votre contrat de gaz est-il encore le plus avantageux ?',
    'gaz/demenagement-gaz': 'Déménagement : ouvrez votre nouveau contrat gaz sans coupure',
    'gaz/facture-gaz': 'Facture de gaz trop élevée ? Obtenez votre comparatif gratuit',
    // Électricité
    'electricite/chauffage-electricite': 'Réduisez votre facture de chauffage électrique : comparez',
    'electricite/comparatifs-fournisseurs-electricite': 'Comparez les fournisseurs d’électricité et économisez',
    'electricite/compteur': 'Un souci avec votre compteur électrique ? Un conseiller vous guide',
    'electricite/contrat-electricite': 'Votre contrat d’électricité est-il toujours le plus avantageux ?',
    'electricite/demenagement': 'Déménagement : activez votre électricité sans interruption',
    'electricite/facture-electricite': 'Facture d’électricité en hausse ? Comparez en 2 minutes',
    'electricite/heures-pleines-creuses': 'Heures pleines/creuses : optimisez votre contrat et économisez',
    // Aide Énergétique
    'aide-energetique/aide-isolation': 'Isolation : vérifiez votre éligibilité aux aides en 2 minutes',
    'aide-energetique/aide-pompe-a-chaleur': 'Pompe à chaleur éligible aux aides ? Vérifiez votre montant',
    'aide-energetique/aides-chaudiere': 'Changement de chaudière : calculez vos aides disponibles',
    'aide-energetique/aides-chauffe-eau-thermodynamique': 'Chauffe-eau thermodynamique : estimez votre aide',
    'aide-energetique/aides-combles-perdus': 'Isolation des combles perdus : calculez votre prime',
    'aide-energetique/aides-renovation-toiture': 'Rénovation de toiture : découvrez vos aides disponibles',
    'aide-energetique/cheque-energie': 'Chèque énergie : vérifiez votre éligibilité et vos droits',
    'aide-energetique/eco-pret-a-taux-zero': 'Éco-PTZ : simulez votre prêt à taux zéro en 2 minutes',
    'aide-energetique/maprimerenov': 'MaPrimeRénov’ : calculez le montant de votre aide',
    'aide-energetique/prime-energie': 'Prime Énergie : vérifiez le montant auquel vous avez droit',
    'aide-energetique/tva-reduite': 'TVA réduite travaux : vérifiez votre éligibilité',
    // Rénovation Énergétique (silo distinct, meme principe)
    'renovation-energetique/audit-energetique': 'Audit énergétique : obtenez un diagnostic gratuit',
    'renovation-energetique/bilan-energetique': 'Bilan énergétique gratuit : identifiez vos économies',
    'renovation-energetique/chaudiere': 'Remplacer votre chaudière ? Obtenez un devis et vos aides',
    'renovation-energetique/chauffe-eau-thermodynamique': 'Chauffe-eau thermodynamique : devis et aides en 2 minutes',
    'renovation-energetique/isolation': 'Isolation de votre logement : devis gratuit et aides',
    'renovation-energetique/poele': 'Installer un poêle ? Comparez les offres et vos aides',
    'renovation-energetique/pompe-a-chaleur': 'Pompe à chaleur : devis gratuit et simulation d’aides',
    'renovation-energetique/renovation-globale': 'Rénovation globale : simulez vos aides en 2 minutes',
    // Solaire
    'solaire/batterie-panneaux-solaires': 'Batterie solaire : calculez votre rentabilité en 2 minutes',
    'solaire/chauffe-eau-solaire': 'Chauffe-eau solaire : devis gratuit et simulation d’aides',
    'solaire/kit-solaire': 'Kit solaire : estimez votre installation et vos économies',
    'solaire/panneaux-solaires': 'Panneaux solaires : obtenez votre devis gratuit en 2 minutes',
    'solaire/systeme-solaire-combine': 'Système solaire combiné : simulez votre installation'
  };

  // Variante 'appel' ("avant d'appeler") -- INCHANGEE depuis le 04/11/2026 :
  // 2 champs affiches SIMULTANEMENT, un seul ecran. "prenom" porte le nom ET
  // le prenom en un seul champ (cle technique inchangee pour rester
  // compatible avec le schema BigQuery/Sheets existant). Non concernee par
  // le chantier du 24/11/2026 (voir docblock) -- utilisee par la branche
  // estAppel de creer() uniquement.
  var ETAPES_APPEL = [
    { champ: 'prenom', icone: '👋', label: 'Vos nom et prénom ?', type: 'text', placeholder: 'Nom et prénom' },
    { champ: 'telephone', icone: '📱', label: 'Votre numéro de téléphone ?', type: 'tel', placeholder: '06 12 34 56 78' }
  ];

  // Options du champ 'creneau' (03/12/2026, voir docblock) -- partagees par
  // PAGES_CONTACT et PAGES_CONTACT_PRO, options EXACTES demandees par
  // l'operateur.
  var CRENEAU_JOURS = ['Aujourd’hui', 'Demain', 'Cette semaine'];
  var CRENEAU_HEURES = ['9h-12h', '12h-14h', '14h-17h', '17h-19h'];

  // Variante 'contact' (03/12/2026, reduction a 2 ECRANS / 4 champs --
  // voir docblock, revient sur la profondeur "2 -> 2 -> 2" du 24/11/2026).
  // Chaque sous-tableau = un ecran, affiche un a la fois (navigation
  // "Suivant ->"). type:'choix' = 2 boutons a selectionner ; type:'creneau'
  // = 2 listes deroulantes (jour + heure). La case RGPD s'attache toujours
  // au DERNIER ecran (ici : code postal + creneau de rappel).
  //
  // Libelles reformules avec empathie (01/12/2026, demande operateur) --
  // chaque question posee du point de vue du BENEFICE pour le visiteur
  // (ce qu'on va faire POUR lui), jamais comme une simple demande de
  // donnee ("Votre X ?").
  var PAGES_CONTACT = [
    [
      { champ: 'prenom', icone: '👋', label: 'Comment devons-nous vous appeler ?', type: 'text', placeholder: 'Nom et prénom' },
      { champ: 'telephone', icone: '📱', label: 'Sur quel numéro vous rappeler ?', type: 'tel', placeholder: '06 12 34 56 78' }
    ],
    [
      { champ: 'code_postal', icone: '📍', label: 'Quel est le code postal de votre logement ?', type: 'text', inputmode: 'numeric', placeholder: '75001' },
      { champ: 'creneau_rappel', icone: '🗓️', label: 'Quel créneau vous arrange pour être rappelé(e) ?', type: 'creneau', joursOptions: CRENEAU_JOURS, heuresOptions: CRENEAU_HEURES }
    ]
  ];

  // Variante 'contact', sous-silos PRO (B2B) -- MEME profondeur que le
  // grand public (2 ecrans / 4 champs depuis le 03/12/2026, voir docblock).
  // Ecran 1 INCHANGE (nom/prenom + telephone). Ecran 2 : SIRET/SIREN
  // (OPTIONNEL -- voir champDef.optionnel, validerChampContact -- une
  // entreprise "en cours de creation" n'en a pas encore), reutilise toujours
  // la cle 'code_postal' (decision du 01/12/2026, zero nouvelle colonne pour
  // ce champ precis) + creneau de rappel (nouveau champ, identique au grand
  // public -- nouvelle cle 'creneau_rappel' commune aux deux variantes).
  var PAGES_CONTACT_PRO = [
    [
      { champ: 'prenom', icone: '👋', label: 'Comment devons-nous vous appeler ?', type: 'text', placeholder: 'Nom et prénom' },
      { champ: 'telephone', icone: '📱', label: 'Sur quel numéro vous rappeler ?', type: 'tel', placeholder: '06 12 34 56 78' }
    ],
    [
      { champ: 'code_postal', icone: '🔢', label: 'Avez-vous déjà un SIRET ou SIREN ?', type: 'text', inputmode: 'numeric', placeholder: '123 456 789 00012 (facultatif)', optionnel: true },
      { champ: 'creneau_rappel', icone: '🗓️', label: 'Quel créneau vous arrange pour être rappelé(e) ?', type: 'creneau', joursOptions: CRENEAU_JOURS, heuresOptions: CRENEAU_HEURES }
    ]
  ];
  // Lien vers la vraie page legale du site, meme URL et meme esprit de formule
  // que les cases RGPD des anciens simulateurs (wordpress-plugins/simulateur-*),
  // pour rester cohérent avec ce qui existe déjà ailleurs sur le site.
  var URL_CADRE_LEGAL = 'https://www.comprendre-mon-energie.fr/cadre-legal-et-confidentialite/';

  // ── OUTILS ──────────────────────────────────────────────────────────────
  function mots(el) {
    var t = (el.textContent || '').trim();
    return t ? t.split(/\s+/).length : 0;
  }
  function estCta(el) {
    return el.tagName === 'DIV' && /linear-gradient/.test(el.getAttribute('style') || '');
  }
  function estVide(el) {
    return el.tagName === 'DIV' && el.children.length === 0 && !(el.textContent || '').trim();
  }
  // Correctif du 04/11/2026 (angle mort "bloc Colonnes", voir docblock) --
  // un conteneur purement structurel (Gutenberg "Colonnes") ne doit jamais
  // etre traite comme un bloc opaque : on "deplie" ses enfants a la place.
  // Etendu le 11/11/2026 (angle mort "<article> brute", voir docblock) --
  // meme logique pour une balise <article> imbriquee (artefact d'import,
  // jamais le wrapper du theme qui vit en dehors de .entry-content).
  function estConteneurLayout(el) {
    if (!el) { return false; }
    if (el.tagName === 'ARTICLE') { return true; }
    if (el.tagName !== 'DIV') { return false; }
    var classes = (el.className || '').split(/\s+/);
    return classes.indexOf('wp-block-columns') !== -1 || classes.indexOf('wp-block-column') !== -1;
  }
  // Construit la liste de candidats en depliant recursivement tout
  // conteneur de layout (cf. estConteneurLayout) -- tout le reste
  // (formulaires CTA, divs non-layout, balises atomiques) reste un
  // element unique, a sa place, exactement comme avant ce correctif.
  function enfantsEffectifs(zone) {
    var resultat = [];
    function deplier(liste) {
      for (var j = 0; j < liste.length; j++) {
        var el = liste[j];
        if (estConteneurLayout(el)) {
          deplier(Array.prototype.slice.call(el.children));
        } else {
          resultat.push(el);
        }
      }
    }
    deplier(Array.prototype.slice.call(zone.children));
    return resultat;
  }
  // Etats :focus/:hover impossibles a poser avec de simples attributs style="" :
  // une petite feuille de style injectee une seule fois (idempotent) pour toute
  // la page, plutot qu'une balise <style> par formulaire. Contribue a la
  // conversion : un champ qui reagit visuellement au clic/survol se sent plus
  // "vivant" et incite davantage a continuer qu'un champ statique.
  function injecterStyles() {
    if (document.getElementById('cme-mf-styles')) { return; }
    var style = document.createElement('style');
    style.id = 'cme-mf-styles';
    style.textContent =
      // Halo de focus ambre (meme couleur que le bouton d'action) --
      // inchange par le retour au design en 2 tons du 03/12/2026, fonctionne
      // aussi bien sur un champ a fond blanc que sur l'ancien fond translucide
      // sombre (01/12-03/12/2026).
      '.cme-mf-input:focus{border-color:' + FORMULAIRE_ACCENT + '!important;box-shadow:0 0 0 3px rgba(245,158,11,.25)!important;}' +
      // Placeholder repasse en gris standard (03/12/2026, voir docblock) --
      // les champs sont de nouveau a fond blanc (#fff), le blanc translucide
      // choisi le 01/12/2026 pour un fond sombre y serait quasi invisible.
      '.cme-mf-input::placeholder{color:#9ca3af;}' +
      '.cme-mf-suiv:hover{background:#d97706!important;}' +
      '.cme-mf-rgpd-case{accent-color:' + FORMULAIRE_ACCENT + ';width:16px;height:16px;}' +
      // Boutons de choix (24/11/2026, variante 'contact' -- appartement/
      // maison, proprietaire/locataire) : etat hover, meme esprit que les
      // autres etats interactifs de ce fichier.
      '.cme-mf-choix-btn:hover{border-color:' + FORMULAIRE_ACCENT + '!important;}' +
      // Pulsation CSS pure du segment de progression actif (01/12/2026,
      // demande operateur : rendu "comme un jeu") -- @keyframes uniquement,
      // aucun JS/minuteur/librairie, donc aucun poids supplementaire.
      // PLUS APPLIQUEE depuis le 03/12/2026 (retour au design en 2 tons, voir
      // docblock -- la classe cme-mf-point-actif n'est plus jamais posee sur
      // un element) : regle gardee, inoffensive, au cas ou l'animation
      // reviendrait.
      '@keyframes cmeMfPulse{0%{box-shadow:0 0 0 0 rgba(245,158,11,.5);}70%{box-shadow:0 0 0 6px rgba(245,158,11,0);}100%{box-shadow:0 0 0 0 rgba(245,158,11,0);}}' +
      '.cme-mf-point-actif{animation:cmeMfPulse 1.8s ease-out infinite;}';
    document.head.appendChild(style);
  }

  // ── CARTOGRAPHIE : progression etape par etape + abandon (26/10/2026) ───
  // Buffer local independant de celui de cme-tracking-conversion.php (pas de
  // dependance d'ordre de chargement entre mu-plugins) -- meme principe,
  // meme relais.
  var API_INTERACTION = '/wp-json/cme/v1/log-interaction';
  var FILE_INTERACTIONS = [];
  var SESSION_ID = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  // Reference de temps pour `temps_ms` (01/11/2026, demande operateur) --
  // meme principe que dans cme-tracking-conversion.php, fichier distinct
  // donc variable distincte (pas de partage d'etat entre les deux scripts).
  var DEBUT = Date.now();
  // Dernier etat connu, mis a jour par CHAQUE instance de formulaire sur la
  // page -- sert uniquement a detecter un abandon au moment ou le visiteur
  // quitte/masque la page (on ne sait pas a l'avance lequel des formulaires
  // de la page il a utilise, donc on retient le plus recent). Depuis le
  // 04/11/2026 (formulaire a un seul ecran) : plus d'etape intermediaire a
  // retenir, juste "vu" (vrai) ou pas -- voir docblock, redefinition de
  // form_abandon.
  var DERNIER_ETAT = null;

  function viderInteractions() {
    try {
      if (!FILE_INTERACTIONS.length) { return; }
      var lot = FILE_INTERACTIONS.slice();
      FILE_INTERACTIONS.length = 0;
      var body = JSON.stringify(lot);
      if (navigator.sendBeacon) {
        navigator.sendBeacon(API_INTERACTION, new Blob([body], { type: 'application/json' }));
      } else if (window.fetch) {
        fetch(API_INTERACTION, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body, keepalive: true }).catch(function () {});
      }
    } catch (e) {}
  }
  function journaliserInteraction(evt) {
    try {
      evt.timestamp = new Date().toISOString();
      evt.session_id = SESSION_ID;
      evt.source_page = window.location.href;
      evt.source_post_id = String(window.CME_POST_ID || '');
      evt.user_agent = (navigator.userAgent || '').slice(0, 120);
      evt.temps_ms = Date.now() - DEBUT;
      FILE_INTERACTIONS.push(evt);
      if (FILE_INTERACTIONS.length >= 20) { viderInteractions(); }
    } catch (e) {}
  }
  // Enregistre une seule fois (pas par instance de formulaire). Redefini le
  // 04/11/2026 (formulaire a un seul ecran, voir docblock) : abandon = le
  // formulaire a ete VU (DERNIER_ETAT.vu, mis par l'IntersectionObserver
  // dans creer()) mais jamais soumis (DERNIER_ETAT remis a null au moment
  // de l'envoi reussi, voir envoyer() dans creer()) -- avant il fallait
  // avoir atteint l'etape "telephone" sans avoir complete ; il n'y a plus
  // qu'un seul ecran, donc plus qu'un seul etat possible a detecter.
  window.setInterval(viderInteractions, 15000);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState !== 'hidden') { return; }
    if (DERNIER_ETAT && DERNIER_ETAT.vu) {
      journaliserInteraction({
        type_evenement: 'form_abandon',
        position_contenu: DERNIER_ETAT.position,
        // Depuis le 24/11/2026 : reflete le dernier ecran reellement atteint
        // pour la variante 'contact' ('0'/'1'/'2', mis a jour a chaque
        // passage d'ecran dans creer()) -- avant, toujours 'vu' quel que
        // soit l'etat. La variante 'appel' n'a pas d'ecran intermediaire :
        // DERNIER_ETAT.etape y reste toujours 'vu', comportement identique
        // a avant ce chantier (repli explicite au cas ou etape serait
        // absent, memes raisons).
        etape: DERNIER_ETAT.etape || 'vu',
        silo: DERNIER_ETAT.silo,
        cible: DERNIER_ETAT.variante
      });
      viderInteractions();
      DERNIER_ETAT = null;   // evite un double comptage si la page redevient visible puis se cache encore
    } else {
      viderInteractions();
    }
  });
  window.addEventListener('pagehide', viderInteractions);

  // ── ENVOI DU LEAD (reutilise le relais deja deploye et deja valide en prod) ──
  // variante='appel' (01/11/2026) : meme relais, `tool` distinct pour isoler
  // les leads "avant d'appeler" du formulaire de contact classique dans les
  // analyses et dans leads_convertis -- voir docblock.
  function envoyerLead(valeurs, position, silo, variante, estPro) {
    try {
      var estAppel = variante === 'appel';
      var payload = {
        tool: estAppel ? 'appel-expert-inline' : 'contact-expert-inline',
        prenom: valeurs.prenom || '',
        telephone: valeurs.telephone || '',
        details: JSON.stringify({ position: position, silo: silo }),
        source_post_id: String(window.CME_POST_ID || ''),
        source_page: window.location.href
      };
      if (!estAppel) {
        // Champs 'contact' (03/12/2026, voir docblock -- reduction a 2
        // ecrans/4 champs) : code_postal reste commun aux deux variantes
        // (code postal grand public, SIRET/SIREN Pro, meme cle depuis le
        // 01/12/2026) ; creneau_rappel est NOUVEAU pour les deux variantes
        // (necessite la colonne BigQuery dediee, voir docblock). type_logement/
        // statut_occupation/email abandonnes -- plus jamais envoyes, quelle
        // que soit la variante. La variante 'appel' garde un payload
        // strictement identique a avant ce chantier (estPro n'intervient pas
        // ici, conserve seulement pour le message "Merci"/badge ailleurs).
        payload.code_postal = valeurs.code_postal || '';
        payload.creneau_rappel = valeurs.creneau_rappel || '';
      }
      var body = JSON.stringify(payload);
      if (navigator.sendBeacon) {
        navigator.sendBeacon(API_LEAD, new Blob([body], { type: 'application/json' }));
      } else if (window.fetch) {
        fetch(API_LEAD, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body, keepalive: true }).catch(function () {});
      }
      window.dataLayer = window.dataLayer || [];
      window.dataLayer.push({ event: estAppel ? 'generate_lead_appel_inline' : 'generate_lead_inline', position: position, silo: silo });
    } catch (e) {}
  }

  function demarrer() {
    try {
      if (MODE === 'off') { return; }
      if (MODE === 'apercu' && !/[?&]cta60=1(&|$)/.test(window.location.search)) { return; }
      // A partir d'ici, en mode apercu, chaque arret est explique dans la console du navigateur.
      function arret(raison) {
        if (MODE === 'apercu' && window.console) { window.console.log('cme-cta60 : arret, ' + raison); }
      }
      if (!document.body || !document.body.classList.contains('single-post')) { arret('classe single-post absente de <body>'); return; }

      var article = document.querySelector('article.type-post');
      var zone = article ? article.querySelector('.entry-content') : null;
      if (!zone) { arret('article.type-post .entry-content introuvable'); return; }
      if (zone.getAttribute('data-cta60')) { arret('deja execute sur cette page'); return; }

      var segments = window.location.pathname.split('/').filter(Boolean);
      var prefixe = segments[0];
      var offres = PAR_PREFIXE[prefixe];
      if (!offres || !offres.length) { arret("prefixe d'URL inconnu : " + prefixe); return; }   // pas de formulaire plutot qu'une mauvaise destination
      // Sous-silo (12/11/2026) : surclasse le texte de silo generique quand
      // le 2e segment de l'URL correspond a une entree connue de
      // PAR_SOUS_SILO ; sinon repli silencieux sur le message de silo
      // (comportement identique a avant cette date).
      var texteSousSilo = PAR_SOUS_SILO[prefixe + '/' + segments[1]];
      // Personnalisation par ARTICLE (01/12/2026, "Niveau 2" -- voir
      // docblock) : promesse ecrite pour CET article precis par le pipeline,
      // lue via le post meta interpole cote PHP en tete de script. Repli en
      // cascade gere dans creer() : promesse article -> texte sous-silo ->
      // texte silo generique, jamais vide.
      var texteArticle = (window.CME_CTA_PROMESSE || '').trim();
      // Detection d'un sous-silo "Pro" (badge decoratif retire le
      // 03/12/2026, voir docblock -- la detection elle-meme reste utile
      // pour le contenu des champs, la validation et le message "Merci").
      // COULEUR_PAR_PREFIXE (table de couleurs/icones par silo) n'est plus
      // utilisee depuis ce commit -- gardee en place, voir docblock.
      var estSousSiloPro = PRO_SOUS_SILOS.indexOf(prefixe + '/' + segments[1]) !== -1;
      zone.setAttribute('data-cta60', '1');
      injecterStyles();

      // ── GENERATEUR DE MINI-FORMULAIRE (UN SEUL ECRAN depuis le 04/11/2026) ──
      // Une seule fonction, reutilisee a chaque position : c'est ce qui rend ce
      // mecanisme modulaire plutot que de dupliquer du HTML par position.
      function creer(n, variante) {
        variante = variante || 'contact';
        var estAppel = variante === 'appel';
        var offre = offres[(n - 1) % offres.length];
        // Repli en cascade (01/12/2026) : promesse de l'article precis ->
        // texte du sous-silo (Niveau 1, 12/11/2026) -> texte generique du
        // silo (origine, 22/10/2026). La variante 'appel' garde son message
        // d'urgence universel, volontairement non personnalise (voir docblock).
        var texteIntro = estAppel ? TEXTE_APPEL : (texteArticle || texteSousSilo || offre.texte);
        var texteReassurance = estAppel
          ? '🔒 Vos données restent confidentielles · un conseiller vous répond immédiatement au téléphone'
          : '🔒 Vos données restent confidentielles · un conseiller vous recontacte sous 24h';
        var d = document.createElement('div');
        d.className = 'cme-cta60';
        d.setAttribute('data-pos', String(n));
        // Fond retire d'ici le 03/12/2026 (retour a l'ancien design en 2
        // tons, voir docblock) : le navy vit desormais seulement dans le
        // bandeau d'en-tete ci-dessous (d.innerHTML) ; le corps (corpsWrap)
        // repasse en bleu clair #eff6ff, comme avant le reskin du 01/12/2026.
        d.style.cssText = 'border-radius:16px;margin:26px 0;overflow:hidden;clear:both;max-width:100%;box-sizing:border-box;';

        var rgpdHtml =
          '<label class="cme-mf-rgpd" style="display:flex;align-items:flex-start;gap:8px;margin:2px 0 14px;font-size:12px;color:#6b7280;line-height:1.5;cursor:pointer;">' +
            '<input type="checkbox" class="cme-mf-rgpd-case" style="margin-top:2px;flex-shrink:0;">' +
            '<span>J’accepte d’être recontacté(e) par un conseiller et le traitement de mes données, conformément à notre <a href="' + URL_CADRE_LEGAL + '" target="_blank" rel="noopener" style="color:' + FORMULAIRE_FOND2 + ';text-decoration:underline;">politique de confidentialité</a>.</span>' +
          '</label>';

        function champHtml(e) {
          if (e.type === 'choix') {
            var boutonsHtml = e.options.map(function (opt) {
              return '<button type="button" class="cme-mf-choix-btn" data-champ="' + e.champ + '" data-valeur="' + opt.valeur + '" style="flex:1;padding:12px 10px;border:1.5px solid #e5e7eb;border-radius:10px;background:#fff;font-size:14px;font-weight:600;color:#374151;cursor:pointer;transition:border-color .15s,background .15s,color .15s;">' + opt.texte + '</button>';
            }).join('');
            return '<div class="cme-mf-champ" style="margin-bottom:12px;">' +
              '<label style="display:block;font-weight:600;font-size:12px;color:#374151;margin-bottom:6px;"><span style="font-size:16px;margin-right:6px;">' + e.icone + '</span>' + e.label + '</label>' +
              '<div class="cme-mf-choix-groupe" style="display:flex;gap:10px;">' + boutonsHtml + '</div>' +
            '</div>';
          }
          if (e.type === 'creneau') {
            // 2 listes deroulantes (03/12/2026, voir docblock) -- un seul
            // champ logique (creneau_rappel), 2 <select> data-sub distincts.
            // Reutilise la classe cme-mf-input pour l'etat :focus deja en
            // place (injecterStyles), coherent avec les autres champs.
            var optsJour = '<option value="">Jour…</option>' + e.joursOptions.map(function (j) {
              return '<option value="' + j + '">' + j + '</option>';
            }).join('');
            var optsHeure = '<option value="">Heure…</option>' + e.heuresOptions.map(function (h) {
              return '<option value="' + h + '">' + h + '</option>';
            }).join('');
            var styleSelect = 'flex:1;box-sizing:border-box;padding:12px 13px;border:1.5px solid #e5e7eb;border-radius:10px;background:#fff;color:#111827;font-size:15px;outline:none;transition:border-color .15s,box-shadow .15s;';
            return '<div class="cme-mf-champ" style="margin-bottom:12px;">' +
              '<label style="display:block;font-weight:600;font-size:12px;color:#374151;margin-bottom:6px;"><span style="font-size:16px;margin-right:6px;">' + e.icone + '</span>' + e.label + '</label>' +
              '<div style="display:flex;gap:10px;">' +
                '<select class="cme-mf-input cme-mf-creneau" data-champ="' + e.champ + '" data-sub="jour" style="' + styleSelect + '">' + optsJour + '</select>' +
                '<select class="cme-mf-input cme-mf-creneau" data-champ="' + e.champ + '" data-sub="heure" style="' + styleSelect + '">' + optsHeure + '</select>' +
              '</div>' +
            '</div>';
          }
          return '<div class="cme-mf-champ" style="margin-bottom:12px;">' +
            '<label style="display:block;font-weight:600;font-size:12px;color:#374151;margin-bottom:6px;"><span style="font-size:16px;margin-right:6px;">' + e.icone + '</span>' + e.label + '</label>' +
            '<input type="' + e.type + '" class="cme-mf-input" data-champ="' + e.champ + '" placeholder="' + e.placeholder + '"' + (e.inputmode ? ' inputmode="' + e.inputmode + '"' : '') + ' style="width:100%;box-sizing:border-box;padding:12px 13px;border:1.5px solid #e5e7eb;border-radius:10px;background:#fff;color:#111827;font-size:16px;outline:none;transition:border-color .15s,box-shadow .15s;">' +
          '</div>';
        }

        var corpsWrap = document.createElement('div');
        corpsWrap.className = 'cme-mf-corps';
        // Retour au bloc bleu clair d'origine (03/12/2026, voir docblock) --
        // le degrade navy plein (01/12/2026 au 03/12/2026) est abandonne,
        // vit desormais uniquement dans le bandeau d'en-tete (d.innerHTML).
        corpsWrap.style.cssText = 'background:#eff6ff;padding:16px 20px 20px;';

        if (estAppel) {
          // ── VARIANTE 'appel' : INCHANGEE depuis le 04/11/2026 (2 champs, 1 seul ecran) ──
          var champsHtmlAppel = ETAPES_APPEL.map(champHtml).join('');
          corpsWrap.innerHTML =
            '<div class="cme-mf-formulaire">' +
              champsHtmlAppel + rgpdHtml +
              '<div class="cme-mf-erreur" style="color:#dc2626;font-size:13px;margin-bottom:10px;display:none;"></div>' +
              '<button type="button" class="cme-mf-suiv" style="width:100%;background:' + FORMULAIRE_ACCENT + ';color:#1f2937;font-weight:700;font-size:16px;padding:13px 24px;border:none;border-radius:9px;cursor:pointer;">📞 Appeler maintenant</button>' +
            '</div>';

          function validerAppel(champ, valeur) {
            valeur = (valeur || '').trim();
            if (champ === 'prenom') { return valeur.length >= 2 ? '' : 'Entrez vos nom et prénom.'; }
            if (champ === 'telephone') { return valeur.replace(/\D/g, '').length >= 8 ? '' : 'Numéro invalide.'; }
            return '';
          }
          function afficherErreurAppel(msg) {
            var erreurEl = corpsWrap.querySelector('.cme-mf-erreur');
            if (!erreurEl) { return; }
            if (msg) { erreurEl.textContent = msg; erreurEl.style.display = 'block'; }
            else { erreurEl.style.display = 'none'; }
          }
          function envoyerAppel() {
            var inputs = Array.prototype.slice.call(corpsWrap.querySelectorAll('.cme-mf-input'));
            var valeurs = {};
            var premiereErreur = '';
            for (var k = 0; k < inputs.length; k++) {
              var champ = inputs[k].getAttribute('data-champ');
              var val = inputs[k].value;
              var erreur = validerAppel(champ, val);
              if (erreur && !premiereErreur) { premiereErreur = erreur; }
              valeurs[champ] = val.trim();
            }
            if (!premiereErreur) {
              var caseRgpd = corpsWrap.querySelector('.cme-mf-rgpd-case');
              if (caseRgpd && !caseRgpd.checked) { premiereErreur = 'Merci d’accepter la politique de confidentialité pour continuer.'; }
            }
            if (premiereErreur) { afficherErreurAppel(premiereErreur); return; }
            afficherErreurAppel('');
            envoyerLead(valeurs, n, prefixe, variante, estSousSiloPro);
            journaliserInteraction({ type_evenement: 'form_etape', position_contenu: n, etape: 'termine', silo: prefixe, cible: variante });
            DERNIER_ETAT = null;
            // Meme comportement que le popup du bouton telephone du header
            // (cme-tracking-conversion.php, deja en prod) : lead envoye PUIS
            // appel declenche dans le meme clic, pas d'ecran intermediaire.
            window.location.href = 'tel:' + TEL_NUMERO;
          }
          corpsWrap.querySelector('.cme-mf-suiv').addEventListener('click', envoyerAppel);
          corpsWrap.addEventListener('keydown', function (evt) {
            if (evt.key === 'Enter') { evt.preventDefault(); envoyerAppel(); }
          });
        } else {
          // ── VARIANTE 'contact' (24/11/2026, reduite a 4 champs/2 ecrans
          // le 03/12/2026) : "2 -> 2" ──
          // Retour au design en 2 tons (03/12/2026, voir docblock) :
          // segments inactifs en gris-bleu clair (#dbeafe, visibles sur le
          // corps bleu clair), plus de classe de pulsation (cme-mf-point-actif
          // n'est plus appliquee ici -- CSS gardee dans injecterStyles mais
          // inutilisee, meme convention que le code garde-mais-plus-appele
          // documentee ailleurs dans ce fichier).
          // Pro vs grand public (01/12/2026, voir docblock) : seul le
          // CONTENU des champs change, toute la mecanique d'ecrans/
          // validation/navigation ci-dessous reste partagee a 100%.
          var pagesDefContact = estSousSiloPro ? PAGES_CONTACT_PRO : PAGES_CONTACT;
          var pointsHtml = '<div class="cme-mf-progression" style="display:flex;gap:6px;margin-bottom:14px;">' +
            pagesDefContact.map(function (_, idx) {
              return '<span class="cme-mf-point" data-idx="' + idx + '" style="height:5px;flex:1;border-radius:3px;background:' + (idx === 0 ? FORMULAIRE_ACCENT : '#dbeafe') + ';transition:background .2s;"></span>';
            }).join('') +
          '</div>';
          corpsWrap.innerHTML = pointsHtml + pagesDefContact.map(function (page, idx) {
            var estDerniere = idx === pagesDefContact.length - 1;
            var champsHtml = page.map(champHtml).join('');
            var piedHtml = estDerniere ? rgpdHtml : '';
            var texteBtn = estDerniere ? 'Envoyer →' : 'Suivant →';
            return '<div class="cme-mf-page" style="display:' + (idx === 0 ? '' : 'none') + ';">' +
              champsHtml + piedHtml +
              '<div class="cme-mf-erreur" style="color:#dc2626;font-size:13px;margin-bottom:10px;display:none;"></div>' +
              '<button type="button" class="cme-mf-suiv" style="width:100%;background:' + FORMULAIRE_ACCENT + ';color:#1f2937;font-weight:700;font-size:16px;padding:13px 24px;border:none;border-radius:9px;cursor:pointer;">' + texteBtn + '</button>' +
            '</div>';
          }).join('');

          var pagesEl = Array.prototype.slice.call(corpsWrap.querySelectorAll('.cme-mf-page'));
          var pageActuelle = 0;
          var valeursContact = {};

          function majProgression() {
            var points = corpsWrap.querySelectorAll('.cme-mf-point');
            for (var k = 0; k < points.length; k++) {
              points[k].style.background = k <= pageActuelle ? FORMULAIRE_ACCENT : '#dbeafe';
            }
          }
          majProgression();

          function marquerChoixSelectionne(groupeEl, valeur) {
            var boutons = groupeEl.querySelectorAll('.cme-mf-choix-btn');
            for (var k = 0; k < boutons.length; k++) {
              var actif = boutons[k].getAttribute('data-valeur') === valeur;
              boutons[k].style.borderColor = actif ? FORMULAIRE_ACCENT : '#e5e7eb';
              boutons[k].style.background = actif ? 'rgba(245,158,11,.15)' : '#fff';
              boutons[k].style.color = actif ? '#92400e' : '#374151';
            }
          }
          corpsWrap.addEventListener('click', function (evt) {
            var btn = evt.target.closest ? evt.target.closest('.cme-mf-choix-btn') : null;
            if (!btn) { return; }
            valeursContact[btn.getAttribute('data-champ')] = btn.getAttribute('data-valeur');
            marquerChoixSelectionne(btn.parentNode, btn.getAttribute('data-valeur'));
          });

          function validerChampContact(champDef, valeur) {
            valeur = (valeur || '').trim();
            // Champ optionnel (01/12/2026, Pro -- voir PAGES_CONTACT_PRO/docblock) :
            // vide accepte sans autre verification (ex. SIRET pas encore attribue).
            // Si une valeur EST saisie, elle est quand meme validee normalement
            // ci-dessous (pas de court-circuit pour un champ rempli).
            if (champDef.optionnel && !valeur) { return ''; }
            if (champDef.type === 'choix') { return valeur ? '' : 'Merci de faire un choix.'; }
            // Creneau (03/12/2026) : valeur deja combinee ("Jour / Heure")
            // par validerPageActuelle avant d'arriver ici -- les 2 listes
            // doivent etre choisies, pas de notion d'optionnel pour ce champ.
            if (champDef.type === 'creneau') { return valeur ? '' : 'Merci de choisir un jour et une heure.'; }
            if (champDef.champ === 'prenom') { return valeur.length >= 2 ? '' : 'Entrez vos nom et prénom.'; }
            if (champDef.champ === 'telephone') { return valeur.replace(/\D/g, '').length >= 8 ? '' : 'Numéro invalide.'; }
            if (champDef.champ === 'email') { return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(valeur) ? '' : 'E-mail invalide.'; }
            // Cles reutilisees entre grand public et Pro (01/12/2026, voir
            // PAGES_CONTACT_PRO/docblock) -- la regle de validation depend du
            // CONTEXTE (estSousSiloPro, ferme ici), pas uniquement du nom de
            // la cle, puisque la meme cle porte un sens different selon la
            // variante.
            if (champDef.champ === 'type_logement' && champDef.type === 'text') {
              // Reutilise comme "nom de l'entreprise" en contexte Pro.
              return valeur.length >= 2 ? '' : 'Entrez le nom de l’entreprise.';
            }
            if (champDef.champ === 'code_postal') {
              if (estSousSiloPro) {
                var chiffresSiret = valeur.replace(/\D/g, '');
                return (chiffresSiret.length === 9 || chiffresSiret.length === 14) ? '' : 'SIRET (14 chiffres) ou SIREN (9 chiffres) invalide.';
              }
              return valeur.replace(/\D/g, '').length === 5 ? '' : 'Code postal invalide.';
            }
            return '';
          }
          function afficherErreurPage(pageEl, msg) {
            var erreurEl = pageEl.querySelector('.cme-mf-erreur');
            if (!erreurEl) { return; }
            if (msg) { erreurEl.textContent = msg; erreurEl.style.display = 'block'; }
            else { erreurEl.style.display = 'none'; }
          }
          function afficherMerciContact() {
            // Message Pro distinct (01/12/2026) -- meme ton B2B que
            // PAR_SOUS_SILO pour ces sous-silos, aucune mecanique
            // supplementaire necessaire.
            var messageMerci = estSousSiloPro
              ? 'Merci, un conseiller dédié aux professionnels vous recontacte rapidement.'
              : 'Merci, un expert vous recontacte rapidement.';
            corpsWrap.innerHTML =
              '<div style="text-align:center;padding:6px 0;">' +
                '<div style="font-size:28px;">✅</div>' +
                '<div style="font-weight:700;font-size:15px;color:#111827;margin-top:8px;">' + messageMerci + '</div>' +
              '</div>';
          }
          function validerPageActuelle() {
            var pageEl = pagesEl[pageActuelle];
            var page = pagesDefContact[pageActuelle];
            var premiereErreur = '';
            for (var k = 0; k < page.length; k++) {
              var champDef = page[k];
              var valeurActuelle;
              if (champDef.type === 'choix') {
                valeurActuelle = valeursContact[champDef.champ] || '';
              } else if (champDef.type === 'creneau') {
                // 2 <select> distincts (data-sub) combines en une seule
                // valeur (03/12/2026, voir docblock) -- les deux doivent
                // etre renseignes pour que la valeur combinee soit non vide.
                var selJour = pageEl.querySelector('select.cme-mf-creneau[data-champ="' + champDef.champ + '"][data-sub="jour"]');
                var selHeure = pageEl.querySelector('select.cme-mf-creneau[data-champ="' + champDef.champ + '"][data-sub="heure"]');
                var vJour = selJour ? selJour.value : '';
                var vHeure = selHeure ? selHeure.value : '';
                valeurActuelle = (vJour && vHeure) ? (vJour + ' / ' + vHeure) : '';
                valeursContact[champDef.champ] = valeurActuelle;
              } else {
                var inputEl = pageEl.querySelector('.cme-mf-input[data-champ="' + champDef.champ + '"]');
                valeurActuelle = inputEl ? inputEl.value : '';
                valeursContact[champDef.champ] = valeurActuelle.trim();
              }
              var erreur = validerChampContact(champDef, valeurActuelle);
              if (erreur && !premiereErreur) { premiereErreur = erreur; }
            }
            if (!premiereErreur && pageActuelle === pagesDefContact.length - 1) {
              var caseRgpd = pageEl.querySelector('.cme-mf-rgpd-case');
              if (caseRgpd && !caseRgpd.checked) { premiereErreur = 'Merci d’accepter la politique de confidentialité pour continuer.'; }
            }
            if (premiereErreur) { afficherErreurPage(pageEl, premiereErreur); return false; }
            afficherErreurPage(pageEl, '');
            return true;
          }
          function allerPageSuivante() {
            if (!validerPageActuelle()) { return; }
            if (pageActuelle === pagesDefContact.length - 1) {
              envoyerLead(valeursContact, n, prefixe, variante, estSousSiloPro);
              journaliserInteraction({ type_evenement: 'form_etape', position_contenu: n, etape: 'termine', silo: prefixe, cible: variante });
              DERNIER_ETAT = null;   // termine : plus rien a detecter comme abandon pour cette instance
              afficherMerciContact();
              return;
            }
            pagesEl[pageActuelle].style.display = 'none';
            pageActuelle++;
            pagesEl[pageActuelle].style.display = '';
            majProgression();
            journaliserInteraction({ type_evenement: 'form_etape', position_contenu: n, etape: String(pageActuelle), silo: prefixe, cible: variante });
            if (DERNIER_ETAT) { DERNIER_ETAT.etape = String(pageActuelle); }
            var premierInput = pagesEl[pageActuelle].querySelector('.cme-mf-input');
            if (premierInput) { premierInput.focus(); }
          }
          pagesEl.forEach(function (p) {
            p.querySelector('.cme-mf-suiv').addEventListener('click', allerPageSuivante);
          });
          corpsWrap.addEventListener('keydown', function (evt) {
            if (evt.key === 'Enter') { evt.preventDefault(); allerPageSuivante(); }
          });
        }

        // Rangee de badges ("Gratuit"/silo/"Entreprise", 01/12/2026) retiree
        // le 03/12/2026 -- retour a l'ancien design (celui du popup du
        // bouton telephone du header, cme-tracking-conversion.php, jamais
        // reskinne) : en-tete simple au degrade navy, titre + reassurance,
        // sans badges.
        d.innerHTML =
          '<div style="background:linear-gradient(135deg,' + FORMULAIRE_FOND1 + ',' + FORMULAIRE_FOND2 + ');padding:18px 20px 16px;">' +
            '<div style="color:#fff;font-weight:800;font-size:17px;line-height:1.3;margin-bottom:6px;">' + texteIntro + '</div>' +
            '<div style="color:rgba(255,255,255,.7);font-size:12px;">' + texteReassurance + '</div>' +
          '</div>';
        d.appendChild(corpsWrap);

        // Visibilite reelle (pas juste "present dans le DOM" -- insere via
        // JS, le formulaire existe souvent avant d'etre scrolle en vue) :
        // une seule fois par instance, seuil 50% visible.
        if (window.IntersectionObserver) {
          var observateurVue = new IntersectionObserver(function (entrees) {
            for (var k = 0; k < entrees.length; k++) {
              if (entrees[k].isIntersecting) {
                journaliserInteraction({ type_evenement: 'form_vu', position_contenu: n, silo: prefixe, cible: variante });
                // etape initiale : 'vu' pour 'appel' (pas d'ecran
                // intermediaire, inchange) ; '0' pour 'contact' (1er des 3
                // ecrans, mis a jour a chaque allerPageSuivante() -- voir
                // plus haut) -- 24/11/2026.
                DERNIER_ETAT = { position: n, vu: true, silo: prefixe, variante: variante, etape: estAppel ? 'vu' : '0' };
                observateurVue.disconnect();
                break;
              }
            }
          }, { threshold: 0.5 });
          window.setTimeout(function () { observateurVue.observe(d); }, 0);   // apres insertion dans le DOM
        }

        return d;
      }

      // ── Comparateur energie au 1er emplacement (16/11/2026) ────────────
      // Demande operateur explicite : remplacer UNIQUEMENT la 1ere occurrence
      // du mini-formulaire "contact-expert-inline" (poses===0 dans la boucle
      // plus bas) par le widget comparateur-energie, sur TOUS les silos,
      // anciens et nouveaux articles -- les occurrences suivantes (2e, 3e...)
      // restent creer(n,'contact') inchange, jamais touchees. Insertion cote
      // CLIENT, meme principe de couverture retroactive "gratuite" que
      // creer() lui-meme (aucune reecriture du contenu stocke de chaque
      // article). window.cmeCmpInit est expose globalement par
      // comparateur-energie.js (wp_enqueue_script, meme page) -- fiable des
      // l'execution de ce script car DOMContentLoaded (qui declenche
      // demarrer()) ne peut se produire qu'apres l'execution de TOUS les
      // <script> synchrones de la page, quel que soit leur ordre relatif
      // d'impression en pied de page. Le nonce/l'URL ajax sont localises par
      // cme_cmp_enqueue_assets() (comparateur-energie.php) dans
      // window.CME_CMP_BOOT.
      //
      // Filet de securite volontaire : si CME_CMP_BOOT ou cmeCmpInit sont
      // indisponibles pour une raison quelconque (plugin desactive, echec
      // d'enqueue, script bloque...), on ne cree PAS le placeholder -- on
      // retombe sur l'ancien mini-formulaire a ce 1er emplacement, pour ne
      // jamais laisser un "⏳ Chargement..." bloque a l'ecran du visiteur, ni
      // perdre silencieusement la capture de lead a cette position.
      function comparateurDisponible() {
        return !!(window.CME_CMP_BOOT && window.CME_CMP_BOOT.nonce && window.CME_CMP_BOOT.ajax && window.cmeCmpInit);
      }
      function creerComparateur(energieDefaut) {
        var uid = 'cmeinline' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
        var d = document.createElement('div');
        d.id = uid;
        d.className = 'cme-comp';
        d.style.cssText = 'margin:28px 0;clear:both;';
        d.setAttribute('data-eg', energieDefaut);
        d.setAttribute('data-cme-nonce', window.CME_CMP_BOOT.nonce);
        d.setAttribute('data-ajax', window.CME_CMP_BOOT.ajax);
        d.setAttribute('data-cme-init', '1');   // deja initialise ci-dessous, evite un double-scan
        return d;
      }
      function initialiserComparateur(uid) {
        var el = document.getElementById(uid);
        if (!el) { return; }
        window.cmeCmpInit(uid, el.getAttribute('data-eg'), el.getAttribute('data-cme-nonce'), el.getAttribute('data-ajax'));
      }
      // CTA personnalise affiche juste AVANT le widget comparateur (09/12/2026,
      // demande operateur explicite : "un CTA personnalise avant chaque
      // simulateur que ce soit gaz et elec"). Reutilise texteSousSilo (deja
      // calcule plus haut pour l'accroche de l'ancien mini-formulaire,
      // PAR_SOUS_SILO) plutot que d'inventer une nouvelle table de contenu a
      // maintenir en double -- repli sur un texte generique par energie si le
      // sous-silo precis n'a pas d'entree (ex. les sous-silos "Pro", voir
      // PRO_SOUS_SILOS, qui n'en ont pas encore).
      function creerCtaComparateur(energieWidget) {
        var cfg = COULEUR_PAR_PREFIXE[energieWidget === 'gaz' ? 'gaz' : 'electricite'];
        var texte = texteSousSilo || (energieWidget === 'gaz'
          ? 'Comparez les offres de gaz et trouvez la moins chère en 2 minutes'
          : 'Comparez les offres d’électricité et trouvez la moins chère en 2 minutes');
        var d = document.createElement('div');
        d.style.cssText = 'display:flex;align-items:center;gap:10px;margin:26px 0 -10px;padding:14px 18px;border-radius:14px;background:' + cfg.accent + '14;border:1px solid ' + cfg.accent + '33;font-size:15px;font-weight:600;color:#111827;';
        var ic = document.createElement('span');
        ic.style.cssText = 'display:inline-flex;flex-shrink:0;color:' + cfg.accent + ';';
        ic.innerHTML = cfg.icone;
        var txt = document.createElement('span');
        txt.textContent = texte;
        d.appendChild(ic);
        d.appendChild(txt);
        return d;
      }

      var enfants = enfantsEffectifs(zone);   // "deplie" les blocs Colonnes -- voir docblock, correctif du 04/11/2026
      var i;
      // apres[i] : mots restant apres l'element i avant le prochain formulaire existant (ou la fin)
      var apres = [];
      var acc = 0;
      for (i = enfants.length - 1; i >= 0; i--) {
        apres[i] = acc;
        if (estCta(enfants[i])) { acc = 0; } else { acc += mots(enfants[i]); }
      }

      // Cadence absolue (04/11/2026) : totalMotsVus ne se reinitialise JAMAIS
      // (sauf qu'on ne compte pas les mots d'un formulaire deja existant,
      // comme avant) -- le seuil a atteindre est calcule depuis le DEBUT de
      // l'article, pas depuis le dernier formulaire pose. Voir
      // prochainSeuilContact() dans les REGLAGES plus haut.
      var totalMotsVus = 0;
      var poses = 0;
      var comparateurPose = false;   // true si le 1er emplacement a bien recu le comparateur (pas le mini-formulaire)
      for (i = 0; i < enfants.length; i++) {
        var el = enfants[i];
        if (estCta(el)) { continue; }
        totalMotsVus += mots(el);
        if (poses >= MAX_FORMULAIRES_CONTACT) { break; }
        if (totalMotsVus < prochainSeuilContact(poses)) { continue; }
        if (!/^(P|UL|OL|TABLE|FIGURE|BLOCKQUOTE)$/.test(el.tagName)) { continue; }   // jamais apres un titre, ni au milieu d'un bloc
        var suivantEl = enfants[i + 1];
        if (!suivantEl || estCta(suivantEl) || estVide(suivantEl)) { continue; }
        if (apres[i] < MOTS_FIN_MIN) { continue; }   // trop pres d'un formulaire existant ou de la fin
        // suivantEl peut desormais etre imbrique dans un wp-block-column (voir
        // enfantsEffectifs() plus haut) -- insertBefore exige le PARENT REEL
        // de l'element de reference, jamais `zone` directement (qui echouerait
        // silencieusement/leverait si suivantEl n'est pas son enfant direct).
        var energieWidget = energieWidgetPour(prefixe, segments[1]);
        var premierSlot = (poses === 0) && comparateurDisponible() && (energieWidget !== null);
        if (premierSlot) {
          // 09/12/2026 : deux elements inseres a cette position desormais
          // (CTA + widget), au lieu d'un seul -- voir creerCtaComparateur()
          // plus haut.
          var ctaEl = creerCtaComparateur(energieWidget);
          suivantEl.parentNode.insertBefore(ctaEl, suivantEl);
          var compEl = creerComparateur(energieWidget);
          suivantEl.parentNode.insertBefore(compEl, suivantEl);
          initialiserComparateur(compEl.id);
          comparateurPose = true;
        } else {
          var elementAInserer = creer(poses + 1, 'contact');
          suivantEl.parentNode.insertBefore(elementAInserer, suivantEl);
        }
        poses++;
      }

      // ── CTA "avant d'appeler" (01/11/2026) : une seule occurrence par
      // article, ajoutee en toute fin de contenu, voir docblock. N'affecte
      // pas la frequence/position des formulaires de contact ci-dessus
      // (traversee independante, aucun partage d'etat avec `poses`/`totalMotsVus`).
      var totalMots = 0;
      for (i = 0; i < enfants.length; i++) {
        if (!estCta(enfants[i])) { totalMots += mots(enfants[i]); }
      }
      var posesAppel = 0;
      if (totalMots >= MOTS_MIN_CTA_APPEL && enfants.length) {
        zone.appendChild(creer(poses + 1, 'appel'));
        posesAppel = 1;
      }

      if (MODE === 'apercu' && window.console) {
        window.console.log('cme-cta60 : ' + poses + ' formulaire(s) contact pose(s) (dont 1er = comparateur : ' + comparateurPose + '), ' + posesAppel + ' formulaire(s) appel pose(s), silo ' + prefixe);
      }
    } catch (e) {
      if (window.console) { window.console.error('cme-cta60 : erreur ignoree', e); }
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', demarrer);
  } else {
    demarrer();
  }
})();

JS;
    echo "\n</script>\n";
});
