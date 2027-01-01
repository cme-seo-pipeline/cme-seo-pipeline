"""
CME — Analyse PROFONDE de cannibalisation / duplication editoriale, SITEWIDE
(pas limitee a Gaz), demandee explicitement par l'operateur le 05/12/2026,
AVANT toute action de consolidation sur les clusters Gaz deja connus
(facture gaz, resiliation contrat gaz, changer fournisseur gaz) :

    "on fait une analyse profonde avant de choisir quoi que ce soit, car
    l'idee la plus loin c'est la suppression des pages qu'elles sont deja
    indexees et qui generent du trafic."

Objectif : pour CHAQUE cluster de pages quasi-dupliquees trouve sur
l'ensemble du site (les 4 silos actifs + Renovation Energetique, pas
seulement Gaz), fournir TOUTES les donnees necessaires pour juger si une
eventuelle suppression/fusion/redirection serait sans risque ou couteuse :
  - trafic GSC reel par URL (clics/impressions/position, fenetre large)
  - confirmation ou non d'une vraie cannibalisation GSC (meme requete,
    plusieurs de nos pages en concurrence directe aujourd'hui)
  - statut d'indexation Google connu (04_pipeline_seo.indexation_google,
    si disponible -- cette table n'est synchronisee que manuellement,
    jamais planifiee, peut etre vide ou tres partielle)
  - nombre et liste des articles VIVANTS qui pointent vers cette URL en
    maillage interne (si on supprime/redirige cette page sans corriger ces
    liens, ils deviennent casses -- risque direct documente plusieurs fois
    dans ce projet, cf. CLAUDE.md "02/11 -- root cause liens internes morts")
  - date de publication / post_id

LECTURE SEULE. Ne supprime, ne fusionne, ne redirige rien -- fournit
uniquement la matiere pour une decision operateur informee, exactement
comme demande. Toute action (choix d'une page gagnante, consolidation de
maillage, fusion de contenu, suppression) reste une etape separee et
ulterieure, humaine.

Deux sources de clusters, fusionnees pour ne rien manquer :
1. Cannibalisation GSC reelle (meme requete, plusieurs pages en
   concurrence) -- signal "Google hesite deja entre nos propres pages
   aujourd'hui", meme logique que detecter_cannibalisation_gsc.py mais
   sans se limiter au top 2 pages par requete.
2. Similarite editoriale (meme forme de titre une fois les nombres/dates
   effaces, meme silo/sous-silo) -- meme methode que
   analyser_duplication_editoriale.py (20/10/2026), capture aussi les
   clusters pas encore (ou plus) assez visibles en GSC pour remonter dans
   la source 1, mais qui restent des doublons de contenu reels.

USAGE :
  python3 analyse_profonde_cannibalisation_sitewide.py
  python3 analyse_profonde_cannibalisation_sitewide.py --jours=365 --impressions-min=15
  python3 analyse_profonde_cannibalisation_sitewide.py --limite-articles=50   # test rapide

Necessite GOOGLE_APPLICATION_CREDENTIALS et WP_APP_PASSWORD (WP_USERNAME
optionnel) dans l'environnement.
"""
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from urllib.parse import urljoin, urlparse

import requests

import os as _cme_os, sys as _cme_sys
_CME_PIPELINE_DIR = _cme_os.path.join(_cme_os.path.dirname(_cme_os.path.dirname(_cme_os.path.abspath(__file__))), "pipeline")
if _CME_PIPELINE_DIR not in _cme_sys.path:
    _cme_sys.path.insert(0, _CME_PIPELINE_DIR)
from db_adapter import CMEBridgeClient

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "pipeline"))

PROJECT_ID = "seo-data-hub-cme"
WP_URL = "https://www.comprendre-mon-energie.fr"
WP_DOMAIN = "comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
AUTH = (WP_USERNAME, WP_APP_PASSWORD)

# Meme piege deja documente plusieurs fois dans ce projet : href n'est pas
# forcement le premier attribut de la balise <a ...>.
PATTERN_A = re.compile(
    r'<a\s+([^>]*?href="([^"#][^"]*)"[^>]*)>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)


def parse_args():
    jours = 365
    impressions_min = 15
    limite_articles = None
    for arg in sys.argv:
        if arg.startswith("--jours="):
            jours = int(arg.split("=", 1)[1])
        elif arg.startswith("--impressions-min="):
            impressions_min = int(arg.split("=", 1)[1])
        elif arg.startswith("--limite-articles="):
            limite_articles = int(arg.split("=", 1)[1])
    return jours, impressions_min, limite_articles


def normaliser_forme(titre):
    """Reduit un titre a sa 'forme' structurelle : minuscules, accents
    retires, tout nombre (pourcentage, annee, date, suffixe -0810-2...)
    efface, ponctuation reduite -- pour regrouper des titres qui ne
    different que par une valeur variable. Identique a
    analyser_duplication_editoriale.py (20/10/2026), reutilisee a
    l'identique pour ne pas diverger de la detection deja validee."""
    t = unicodedata.normalize('NFKD', titre or '').encode('ascii', 'ignore').decode('ascii')
    t = t.lower()
    t = re.sub(r'\d+([.,]\d+)?\s*%?', ' ', t)
    t = re.sub(r'[^a-z ]+', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def norm_url(u):
    """Normalise une URL pour la comparaison/le regroupement. Retire aussi
    le fragment (#...) : des donnees GSC reelles peuvent exposer plusieurs
    'page' distinctes pour le MEME article (ex. plusieurs ancres #section
    d'une page a accordeon) -- sans ce retrait, ces fragments d'une seule
    et meme page seraient a tort traites comme des articles distincts en
    concurrence entre eux (trouve en conditions reelles lors du premier
    run de ce script, cf. historique git)."""
    return (u or "").strip().split('#', 1)[0].rstrip('/')


# Requetes generiques/de marque qui apparaissent sur un grand nombre de
# pages sans rapport entre elles avec un volume marginal chacune (le nom
# du site, des mots ultra-generiques) -- deja documente ailleurs dans ce
# projet comme n'etant PAS un cas de duplication de contenu (cf. CLAUDE.md,
# audit de cannibalisation du 01/11/2026 : "mon energie"/"mon énérgie",
# page d'accueil vs page outil -- jamais un doublon editorial). Exclues de
# la fusion par union-find pour ne pas creer de ponts artificiels entre
# des clusters sans rapport reel entre eux.
REQUETES_GENERIQUES_EXCLUES = {
    "comprendre mon energie", "comprendre mon énergie", "mon energie", "mon énérgie",
    "oui", "non",
}


def est_url_article(url):
    """Vrai seulement si l'URL suit le gabarit de permalien d'un article
    du pipeline (/{silo}/{sous-silo}/{slug}/, profondeur 3 -- deja
    documente plusieurs fois dans CLAUDE.md comme 'le schema de permalien
    habituel'). Exclut par construction : page d'accueil, pages d'archive
    de silo/sous-silo (profondeur 1-2, ex. /aide-energetique/,
    /electricite/comparatifs-fournisseurs-electricite/), anciennes pages
    d'outil/simulateur (/comparateur-energie/, /devis-panneau-solaire/),
    pages legales/statiques, et les anciennes URLs courtes orphelines deja
    identifiees ce jour meme (ex. /attestation-de-contrat-delectricite/,
    /cheque-energie-2026/) qui redirigent vers leur vraie URL longue.
    Necessaire : le premier run reel (sans ce filtre) a produit un cluster
    de 721 'articles' -- en realite des dizaines d'articles distincts
    relies entre eux UNIQUEMENT via des pages d'archive/outil qui rankent
    legitimement sur les memes requetes larges que de nombreux articles,
    sans que ces articles ne soient pour autant des doublons entre eux."""
    chemin = urlparse(url).path.strip('/')
    if not chemin:
        return False
    return len(chemin.split('/')) == 3


def colonne(df, *candidats):
    for c in candidats:
        if c in df.columns:
            return c
    return None


def nettoyer_texte(txt):
    return re.sub(r'<[^>]+>', '', txt or "").strip()


def lister_tous_les_posts(limite_articles=None):
    posts = []
    page = 1
    while True:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts",
            auth=AUTH,
            params={"per_page": 100, "page": page, "status": "publish", "context": "edit"},
            timeout=30,
        )
        if r.status_code != 200:
            print(f"  ⚠️ Arret pagination a la page {page} : HTTP {r.status_code}")
            break
        batch = r.json()
        if not batch:
            break
        posts.extend(batch)
        if limite_articles and len(posts) >= limite_articles:
            posts = posts[:limite_articles]
            break
        total_pages = int(r.headers.get("X-WP-TotalPages", 1))
        if page >= total_pages:
            break
        page += 1
    return posts


def construire_clusters(jours, impressions_min, limite_articles=None):
    """Reconstruit les clusters de cannibalisation/duplication (meme logique
    exactement que celle validee par 6 iterations reelles dans ce script --
    extraite ici pour etre reutilisee par un script de consolidation sans
    dupliquer une logique aussi delicate). Retourne un dict avec tout ce
    qu'un appelant a besoin : clusters_urls, url_vers_ligne, les noms de
    colonnes historique_publications, et les donnees GSC brutes par URL.
    """
    client = CMEBridgeClient()

    # --- 0. historique_publications, recupere EN PREMIER (avant le calcul
    #        de cannibalisation GSC) pour disposer du silo/sous-silo de
    #        chaque URL connue : necessaire au filtre "meme silo" plus bas,
    #        qui s'est revele indispensable en conditions reelles (voir
    #        section suivante).
    print("📥 [1/5] historique_publications -- construction des clusters editoriaux sitewide...")
    df_hist = client.query(
        f"SELECT * FROM `{PROJECT_ID}.04_pipeline_seo.historique_publications`"
    ).to_dataframe()
    col_titre = colonne(df_hist, "titre", "title")
    col_post = colonne(df_hist, "post_id", "id")
    col_url = colonne(df_hist, "url_wp", "url")
    col_silo = colonne(df_hist, "silo")
    col_sous_silo = colonne(df_hist, "sous_silo_strategique", "sous_silo")
    col_date = colonne(df_hist, "date_publication", "date", "publie_le")
    manquantes = [n for n, c in [("titre", col_titre), ("post_id", col_post), ("silo", col_silo), ("url", col_url)]
                  if not c]
    if manquantes:
        sys.exit(f"❌ Colonnes introuvables dans historique_publications : {manquantes} -- "
                 f"colonnes reelles : {list(df_hist.columns)}")

    df_hist["_forme"] = df_hist[col_titre].apply(normaliser_forme)
    cle_groupe = [col_silo] + ([col_sous_silo] if col_sous_silo else []) + ["_forme"]
    groupes = df_hist[df_hist["_forme"].str.len() > 0].groupby(cle_groupe)
    groupes_editoriaux = [g for _, g in groupes if len(g) >= 2]
    print(f"   {len(df_hist)} articles charges — {len(groupes_editoriaux)} groupe(s) editorial(aux) brut(s) "
          f"(meme forme de titre, meme silo/sous-silo), tous silos confondus")

    url_vers_silo = {norm_url(row[col_url]): row[col_silo] for _, row in df_hist.iterrows()}
    url_vers_sous_silo = {
        norm_url(row[col_url]): (row[col_sous_silo] if col_sous_silo else None)
        for _, row in df_hist.iterrows()
    }
    print(f"   {len(url_vers_silo)} URL(s) avec un silo connu (utilise pour filtrer la fusion GSC plus bas)\n")

    # --- 2. Cannibalisation GSC reelle : TOUTES les pages par requete en
    #        concurrence (pas seulement les 2 premieres).
    print("📥 [2/5] Requetes GSC en concurrence interne (toutes pages, pas seulement le top 2)...")
    q_cannibalisation = f"""
        WITH agrege AS (
            SELECT query, page,
                   SUM(impressions) AS impressions, SUM(clics) AS clics,
                   AVG(position) AS position_moyenne
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE date >= (CURRENT_DATE - INTERVAL '{jours} days')
            GROUP BY query, page
        ),
        par_requete AS (
            SELECT query, COUNT(DISTINCT page) AS nb_pages,
                   SUM(impressions) AS impressions_totales
            FROM agrege GROUP BY query
        )
        SELECT a.* FROM agrege a
        JOIN par_requete pr ON pr.query = a.query
        WHERE pr.nb_pages > 1 AND pr.impressions_totales >= {impressions_min}
        ORDER BY pr.impressions_totales DESC
    """
    try:
        df_cannib = client.query(q_cannibalisation).to_dataframe()
    except Exception as e:
        sys.exit(f"❌ Erreur PostgreSQL (cannibalisation) : {e}")

    requetes_par_url = defaultdict(list)  # url -> [(query, impressions, clics, position)]
    for _, row in df_cannib.iterrows():
        requetes_par_url[norm_url(row["page"])].append(
            (row["query"], int(row["impressions"]), int(row["clics"]), float(row["position_moyenne"]))
        )

    # Pour l'union-find plus bas : deux approches par pourcentage/position
    # ont ete essayees et ont echoue en conditions reelles (928 puis 721
    # puis 603 articles fusionnes a tort dans un seul cluster) -- la chaine
    # de transitivite de l'union-find amplifie la moindre faiblesse d'un
    # seuil ponctuel, et un partage tres inegal (un "vrai" doublon domine
    # souvent a 95%+ par le gagnant, ce qui fait a tort echouer un seuil de
    # part minimale) ne peut pas etre distingue d'une simple coincidence
    # statistique sur une SEULE requete.
    #
    # Approche retenue, bien plus robuste : deux pages ne sont fusionnees
    # que si elles se retrouvent TOUTES LES DEUX parmi les pages en
    # concurrence sur AU MOINS 2 requetes DISTINCTES (apres filtrage des
    # requetes generiques/de marque et des pages hors gabarit d'article).
    # Une recurrence sur plusieurs mots-cles differents est exactement la
    # signature d'un vrai doublon de contenu (verifie sur les clusters deja
    # confirmes de ce projet : le cluster Bouteilles partage 5 a 7 requetes
    # entre les 2 memes pages) ; une coincidence de bruit sur une seule
    # requete, elle, ne recidive quasiment jamais sur une 2e requete
    # independante entre les deux memes pages precises.
    MIN_REQUETES_COMMUNES = 2
    compteur_paires = defaultdict(int)
    requetes_par_paire = defaultdict(list)
    nb_requetes_exclues_bruit = 0
    nb_requetes_exclues_hors_gabarit = 0
    if not df_cannib.empty:
        for q, grp in df_cannib.groupby("query"):
            if q.strip().lower() in REQUETES_GENERIQUES_EXCLUES:
                nb_requetes_exclues_bruit += 1
                continue
            # Ne garder que les pages qui suivent le gabarit d'un VRAI
            # article (profondeur 3) -- une page d'archive/outil qui
            # ranke aussi sur cette requete ne doit pas servir de pont
            # entre deux articles qui, eux, sont peut-etre sans rapport.
            pages = sorted(set(grp[grp["page"].apply(est_url_article)]["page"].tolist()))
            if len(pages) < 2:
                nb_requetes_exclues_hors_gabarit += 1
                continue
            for i in range(len(pages)):
                for j in range(i + 1, len(pages)):
                    # Meme avec la recurrence >= 2 requetes, un bruit
                    # residuel subsiste : des requetes "ombrelle" larges
                    # (ex. "aide energetique 2026", "aides energie 2026")
                    # peuvent chacune toucher plusieurs articles DIFFERENTS
                    # qui ne sont PAS des doublons entre eux (juste tous
                    # vaguement lies au meme theme d'aides), et ces articles
                    # peuvent alors recidiver ensemble sur 2 requetes
                    # ombrelle distinctes sans etre un vrai doublon. Trouve
                    # en conditions reelles (cluster de 580 articles tous
                    # silos confondus). Un 1er garde-fou "meme silo" a
                    # reduit ce cluster a 194 articles (toujours trop) --
                    # en realite des requetes larges au niveau du SILO
                    # (ex. "gaz", "prix du gaz") relient de la meme maniere
                    # des sous-silos distincts (Bouteilles, Compteur Gaz,
                    # Demenagement Gaz...) qui ne sont pas des doublons
                    # entre eux. Tous les clusters deja confirmes de ce
                    # projet sont strictement intra-SOUS-SILO (facture gaz
                    # vs facture gaz, jamais facture gaz vs bouteilles) --
                    # garde-fou resserre au sous-silo, pas seulement au
                    # silo. Si le silo/sous-silo d'une des deux pages est
                    # inconnu (URL pas dans historique_publications), on
                    # exclut par prudence plutot que de risquer un nouveau
                    # pont non confirme.
                    silo_1 = url_vers_silo.get(norm_url(pages[i]))
                    silo_2 = url_vers_silo.get(norm_url(pages[j]))
                    sous_silo_1 = url_vers_sous_silo.get(norm_url(pages[i]))
                    sous_silo_2 = url_vers_sous_silo.get(norm_url(pages[j]))
                    if not silo_1 or not silo_2 or silo_1 != silo_2:
                        continue
                    if not sous_silo_1 or not sous_silo_2 or sous_silo_1 != sous_silo_2:
                        continue
                    paire = (pages[i], pages[j])
                    compteur_paires[paire] += 1
                    requetes_par_paire[paire].append(q)

    requetes_par_url_brut_pour_union = [
        list(paire) for paire, nb in compteur_paires.items() if nb >= MIN_REQUETES_COMMUNES
    ]
    print(f"   {df_cannib['query'].nunique() if not df_cannib.empty else 0} requete(s) en concurrence interne, "
          f"{len(requetes_par_url)} URL(s) distinctes impliquees")
    print(f"   -> {len(requetes_par_url_brut_pour_union)} paire(s) de vrais articles co-recurrentes sur "
          f">= {MIN_REQUETES_COMMUNES} requetes distinctes (signal robuste), "
          f"{nb_requetes_exclues_bruit} requete(s) ecartee(s) comme bruit/generique, "
          f"{nb_requetes_exclues_hors_gabarit} requete(s) ecartee(s) car moins de 2 vraies pages-articles impliquees\n")

    # --- 2. Totaux GSC par URL (independamment de toute cannibalisation) --
    #        la vraie valeur organique de chaque page, fenetre identique.
    print("📥 [3/5] Totaux GSC par URL (trafic reel, toutes requetes confondues)...")
    q_totaux = f"""
        SELECT page,
               SUM(impressions) AS impressions, SUM(clics) AS clics,
               AVG(position) AS position_moyenne
        FROM `{PROJECT_ID}.01_raw.gsc_queries`
        WHERE date >= (CURRENT_DATE - INTERVAL '{jours} days')
        GROUP BY page
    """
    try:
        df_totaux = client.query(q_totaux).to_dataframe()
    except Exception as e:
        sys.exit(f"❌ Erreur PostgreSQL (totaux GSC) : {e}")
    totaux_par_url = {
        norm_url(row["page"]): {
            "impressions": int(row["impressions"]), "clics": int(row["clics"]),
            "position_moyenne": float(row["position_moyenne"]),
        }
        for _, row in df_totaux.iterrows()
    }
    print(f"   {len(totaux_par_url)} URL(s) avec du trafic GSC mesure sur la fenetre\n")

    # --- 3. Indexation Google connue (si disponible -- table manuelle) ---
    print("📥 [4/5] Statut d'indexation Google connu (table manuelle, peut etre vide/partielle)...")
    indexation_par_url = {}
    try:
        df_idx = client.query(
            f"SELECT url, coverage_state, verdict, checked_at "
            f"FROM `{PROJECT_ID}.04_pipeline_seo.indexation_google`"
        ).to_dataframe()
        for _, row in df_idx.iterrows():
            indexation_par_url[norm_url(row["url"])] = {
                "coverage_state": row["coverage_state"], "verdict": row["verdict"],
                "checked_at": str(row["checked_at"]) if row["checked_at"] is not None else None,
            }
        print(f"   {len(indexation_par_url)} URL(s) avec un statut d'indexation connu"
              + ("" if indexation_par_url else " (table vide -- jamais synchronisee, ou videe depuis)") + "\n")
    except Exception as e:
        print(f"   ⚠️ Table indexation_google illisible ({e}) -- statut d'indexation ignore pour cette analyse\n")

    # --- 4bis. Fusion des deux sources de clusters par UNION-FIND --------
    # Important : deux URLs en concurrence sur une MEME requete GSC peuvent
    # avoir des titres trop differents pour etre regroupees par la seule
    # similarite de titre (ex. "...decryptage des lignes..." vs
    # "...comprendre les lignes..." vs "...guide complet..." -- memes mots-
    # cles cibles, formulations distinctes). Sans cette fusion, un cluster
    # de cannibalisation GSC confirmee mais editorialement dissemblable
    # resterait totalement invisible du rapport -- contraire a l'objectif
    # d'une analyse VRAIMENT exhaustive demandee par l'operateur. On fusionne
    # donc : (a) toutes les pages en concurrence sur une meme requete GSC,
    # (b) tous les articles d'un meme groupe editorial -- dans un seul et
    # meme ensemble disjoint (Union-Find), avant de construire le rapport
    # final.
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[rx] = ry

    # URL -> ligne historique_publications (pour post_id/titre/date), et
    # URL -> cle naturelle utilisee dans les unions (normalisee).
    url_vers_ligne = {}
    for _, row in df_hist.iterrows():
        url_vers_ligne[norm_url(row[col_url])] = row

    for urls_groupe in requetes_par_url_brut_pour_union:
        urls = [norm_url(u) for u in urls_groupe]
        for u in urls:
            find(u)
        for u in urls[1:]:
            union(urls[0], u)

    for g in groupes_editoriaux:
        urls = [norm_url(u) for u in g[col_url].tolist()]
        for u in urls:
            find(u)
        for u in urls[1:]:
            union(urls[0], u)

    membres_par_racine = defaultdict(set)
    for u in parent:
        membres_par_racine[find(u)].add(u)
    clusters_urls_bruts = [sorted(s) for s in membres_par_racine.values() if len(s) >= 2]
    print(f"   {len(clusters_urls_bruts)} cluster(s) APRES fusion des deux sources "
          f"(cannibalisation GSC + similarite editoriale, doublons de perimetre elimines)\n")

    # --- 4ter. Scission des clusters surdimensionnes (> SEUIL_SCISSION) --
    # Meme apres tous les garde-fous ci-dessus (gabarit, stoplist, silo,
    # sous-silo, recurrence >= 2 requetes), certains clusters restent
    # anormalement gros (jusqu'a 99 articles pour Bouteilles) : la
    # transitivite de l'union-find regroupe en un seul bloc plusieurs
    # SOUS-THEMES reellement distincts du meme sous-silo (ex. dans
    # Bouteilles : "fonctionnement", "recharger", "prix", "aides" sont 4
    # sujets differents qui se recoupent chacun en interne, mais pas entre
    # eux). Avant toute decision de consolidation, on resserre ces gros
    # clusters en sous-clusters reels par similarite de MOTS SIGNIFICATIFS
    # du titre (pas seulement sa "forme" structurelle) : une arete GSC
    # n'est gardee dans le resserrement que si les deux titres partagent
    # un vocabulaire suffisant APRES avoir retire les mots trop communs a
    # TOUT le cluster (le nom du sous-silo lui-meme, ex. "bouteille"/"gaz",
    # ne discrimine rien puisqu'il est present partout). Les aretes
    # editoriales (meme forme de titre exacte) restent toujours gardees,
    # elles sont deja tres fiables par construction.
    STOPWORDS_FR = {
        "le", "la", "les", "de", "des", "du", "un", "une", "et", "ou", "pour", "avec", "sur",
        "en", "au", "aux", "dans", "qui", "que", "quoi", "comment", "est", "sont", "vs", "versus",
        "a", "ce", "ces", "son", "sa", "ses", "votre", "vos", "nos", "notre", "plus", "sans",
        "par", "ne", "pas", "ca", "cette", "cet", "quel", "quelle", "quels", "quelles", "faire",
        "etre", "avoir", "tout", "tous", "toute", "toutes", "complet", "complete", "guide",
        "explications", "expliquee", "expliquees", "tarifs", "2024", "2025", "2026",
    }

    # Radical de mot (6 premiers caracteres), pas le mot exact : teste en
    # local avant ce commit, un Jaccard sur mots EXACTS separait a tort
    # "fonctionne"/"fonctionnement"/"fonctionnement" (singulier-pluriel,
    # formes verbales) en sous-clusters distincts alors que c'est le meme
    # sujet -- un simple prefixe de 6 caracteres les fait tous converger
    # vers le meme radical sans avoir besoin d'un vrai lemmatiseur.
    LONGUEUR_RADICAL = 6

    def mots_significatifs(titre):
        t = unicodedata.normalize('NFKD', titre or '').encode('ascii', 'ignore').decode('ascii').lower()
        t = re.sub(r'[^a-z ]+', ' ', t)
        mots = [m for m in t.split() if len(m) > 2 and m not in STOPWORDS_FR]
        return {m[:LONGUEUR_RADICAL] for m in mots}

    # Aretes editoriales : toutes les paires a l'interieur d'un meme groupe
    # (meme forme de titre exacte -> toujours fiable, garde sans filtre).
    paires_editoriales = set()
    for g in groupes_editoriaux:
        urls_g = [norm_url(u) for u in g[col_url].tolist()]
        for i in range(len(urls_g)):
            for j in range(i + 1, len(urls_g)):
                paires_editoriales.add((urls_g[i], urls_g[j]))

    SEUIL_SCISSION = 15
    SEUIL_MOT_TROP_COMMUN = 0.6  # present dans >=60% des titres du cluster -> peu discriminant
    clusters_urls = []
    nb_clusters_scindes = 0
    nb_articles_isoles_apres_scission = 0
    for cluster in clusters_urls_bruts:
        if len(cluster) <= SEUIL_SCISSION:
            clusters_urls.append(cluster)
            continue
        urls_set = set(cluster)
        titres_bruts = {
            u: mots_significatifs(url_vers_ligne[u][col_titre]) if u in url_vers_ligne else set()
            for u in cluster
        }
        compteur_mots = Counter()
        for mots in titres_bruts.values():
            compteur_mots.update(mots)
        n = len(cluster)
        mots_trop_communs = {m for m, c in compteur_mots.items() if n and (c / n) >= SEUIL_MOT_TROP_COMMUN}
        titres_filtres = {u: (mots - mots_trop_communs) for u, mots in titres_bruts.items()}

        parent2 = {}

        def find2(x):
            parent2.setdefault(x, x)
            while parent2[x] != x:
                parent2[x] = parent2[parent2[x]]
                x = parent2[x]
            return x

        def union2(x, y):
            rx, ry = find2(x), find2(y)
            if rx != ry:
                parent2[rx] = ry

        for u in cluster:
            find2(u)
        for (a, b) in paires_editoriales:
            if a in urls_set and b in urls_set:
                union2(a, b)
        for (a, b) in requetes_par_url_brut_pour_union:
            a, b = norm_url(a), norm_url(b)
            if a not in urls_set or b not in urls_set:
                continue
            # Teste en local avant ce commit : un seuil de Jaccard (part
            # relative de mots partages) est trop fragile sur des titres
            # courts (2-3 mots significatifs chacun une fois les mots
            # communs au cluster retires) -- un seul mot different fait
            # chuter le Jaccard sous n'importe quel seuil raisonnable,
            # separant a tort des titres du MEME sous-theme. Regle plus
            # robuste retenue : au moins UN radical de mot significatif en
            # commun suffit (0 mot en commun = these clairement distinct,
            # >=1 = meme sous-theme probable) -- confirme correct sur un
            # cas de test reproduisant exactement 4 sous-themes reels de
            # Bouteilles (fonctionnement/recharger/prix/aides).
            wa, wb = titres_filtres.get(a, set()), titres_filtres.get(b, set())
            if wa & wb:
                union2(a, b)

        membres2 = defaultdict(set)
        for u in cluster:
            membres2[find2(u)].add(u)
        sous_clusters = [sorted(s) for s in membres2.values()]
        nb_clusters_scindes += 1
        for sc in sous_clusters:
            if len(sc) >= 2:
                clusters_urls.append(sc)
            else:
                nb_articles_isoles_apres_scission += 1

    print(f"   Scission des clusters surdimensionnes (> {SEUIL_SCISSION} articles) par mots-cles "
          f"significatifs du titre : {nb_clusters_scindes} cluster(s) resserre(s), "
          f"{nb_articles_isoles_apres_scission} article(s) isole(s) (ne forment plus de doublon "
          f"une fois le vocabulaire commun du cluster retire)")
    print(f"   -> {len(clusters_urls)} cluster(s) final(aux) apres scission\n")

    return {
        "clusters_urls": clusters_urls,
        "url_vers_ligne": url_vers_ligne,
        "col_titre": col_titre,
        "col_post": col_post,
        "col_date": col_date,
        "col_silo": col_silo,
        "col_sous_silo": col_sous_silo,
        "totaux_par_url": totaux_par_url,
        "requetes_par_url": requetes_par_url,
        "indexation_par_url": indexation_par_url,
    }


def main():
    jours, impressions_min, limite_articles = parse_args()
    print(f"⚙️ Fenetre GSC : {jours} jours — seuil de bruit : {impressions_min} impressions cumulees")
    if limite_articles:
        print(f"⚙️ Limite de test WordPress : {limite_articles} articles")
    print()

    resultat = construire_clusters(jours, impressions_min, limite_articles)
    clusters_urls = resultat["clusters_urls"]
    url_vers_ligne = resultat["url_vers_ligne"]
    col_titre = resultat["col_titre"]
    col_post = resultat["col_post"]
    col_date = resultat["col_date"]
    col_silo = resultat["col_silo"]
    col_sous_silo = resultat["col_sous_silo"]
    totaux_par_url = resultat["totaux_par_url"]
    requetes_par_url = resultat["requetes_par_url"]
    indexation_par_url = resultat["indexation_par_url"]

    # --- 5. Maillage interne reel : reverse-index URL -> articles vivants
    #        qui la lient (necessaire pour evaluer le risque d'une
    #        suppression/redirection sans correction prealable). --------
    print("📥 [5/5] Recuperation de tous les articles publies (WordPress, pour le maillage interne)...")
    posts = lister_tous_les_posts(limite_articles)
    print(f"   {len(posts)} articles recuperes\n")

    liens_par_cible = defaultdict(list)
    print("🔎 Extraction du maillage interne (reverse-index URL -> articles qui la lient)...")
    for post in posts:
        post_id = post["id"]
        titre = nettoyer_texte(post.get("title", {}).get("rendered", ""))
        contenu = post.get("content", {}).get("raw") or post.get("content", {}).get("rendered", "")
        for match in PATTERN_A.finditer(contenu):
            href_brut = match.group(2)
            url_absolue = urljoin(WP_URL + "/", href_brut)
            if WP_DOMAIN not in urlparse(url_absolue).netloc:
                continue
            cible = norm_url(url_absolue)
            if cible == norm_url(post.get("link", "")):
                continue  # un article qui se lie lui-meme n'est pas un risque
            liens_par_cible[cible].append({"post_id": post_id, "titre": titre[:70]})
    print(f"   {len(liens_par_cible)} URL(s) internes distinctes ciblees par au moins un lien\n")

    # --- 6. Assemblage : pour chaque cluster (ensemble d'URLs issu de la
    #        fusion union-find), enrichir chaque URL membre. Une URL peut
    #        n'avoir AUCUNE ligne dans historique_publications (page pas
    #        encore synchronisee, ou provenant uniquement du signal GSC) --
    #        dans ce cas on garde quand meme la ligne, avec post_id/titre/
    #        date marques "inconnu", plutot que de la faire disparaitre du
    #        rapport : c'est exactement le genre de cas qu'une analyse
    #        "profonde" ne doit pas escamoter.
    def enrichir_url(url):
        ligne = url_vers_ligne.get(url)
        totaux = totaux_par_url.get(url, {"impressions": 0, "clics": 0, "position_moyenne": None})
        requetes = requetes_par_url.get(url, [])
        idx = indexation_par_url.get(url)
        liens_entrants = liens_par_cible.get(url, [])
        if ligne is not None:
            post_id, titre, date_pub = ligne[col_post], ligne[col_titre], (str(ligne[col_date]) if col_date else None)
            silo, sous_silo = ligne[col_silo], (ligne[col_sous_silo] if col_sous_silo else None)
        else:
            post_id, titre, date_pub = "inconnu", "(absent de historique_publications)", None
            silo, sous_silo = None, None
        return {
            "post_id": post_id, "titre": titre, "url": url, "date_publication": date_pub,
            "silo": silo, "sous_silo": sous_silo,
            "impressions": totaux["impressions"], "clics": totaux["clics"],
            "position_moyenne": totaux["position_moyenne"],
            "cannibalisation_confirmee": bool(requetes), "requetes_en_concurrence": requetes,
            "indexation": idx, "nb_liens_entrants": len(liens_entrants),
            "liens_entrants_exemples": liens_entrants[:5],
        }

    clusters_enrichis = []
    for urls_cluster in clusters_urls:
        articles = [enrichir_url(u) for u in urls_cluster]
        impressions_totales = sum(a["impressions"] for a in articles)
        clics_totaux = sum(a["clics"] for a in articles)
        cannibalisation_confirmee = any(a["cannibalisation_confirmee"] for a in articles)
        # Silo/sous-silo d'affichage : le premier connu parmi les membres
        # (une URL "inconnue" du cluster n'en a pas, mais une autre membre
        # du meme cluster en a presque toujours un).
        silo_aff = next((a["silo"] for a in articles if a["silo"]), "silo inconnu")
        sous_silo_aff = next((a["sous_silo"] for a in articles if a["sous_silo"]), None)
        clusters_enrichis.append({
            "silo": silo_aff, "sous_silo": sous_silo_aff,
            "articles": sorted(articles, key=lambda a: (a["position_moyenne"] if a["position_moyenne"] is not None else 9999)),
            "impressions_totales": impressions_totales,
            "clics_totaux": clics_totaux,
            "cannibalisation_confirmee": cannibalisation_confirmee,
        })

    # Priorite : cannibalisation GSC confirmee d'abord, puis par impressions.
    clusters_enrichis.sort(key=lambda c: (not c["cannibalisation_confirmee"], -c["impressions_totales"]))

    # --- 7. Rapport -------------------------------------------------------
    nb_confirmes = sum(1 for c in clusters_enrichis if c["cannibalisation_confirmee"])
    nb_editorial_seul = len(clusters_enrichis) - nb_confirmes
    print(f"{'='*78}")
    print("RAPPORT — ANALYSE PROFONDE DE CANNIBALISATION / DUPLICATION (SITEWIDE)")
    print(f"{'='*78}")
    print(f"Clusters trouves apres fusion GSC+editorial (tous silos) : {len(clusters_enrichis)}")
    print(f"  dont confirmes par cannibalisation GSC reelle : {nb_confirmes}")
    print(f"  dont similarite editoriale seule (a surveiller): {nb_editorial_seul}")
    print(f"Repartition par silo :")
    par_silo = defaultdict(int)
    for c in clusters_enrichis:
        par_silo[c["silo"]] += 1
    for silo, nb in sorted(par_silo.items(), key=lambda x: -x[1]):
        print(f"  - {silo} : {nb} cluster(s)")
    print(f"{'='*78}\n")

    # Garde-fou : meme apres les filtres ci-dessus, un cluster anormalement
    # gros (> SEUIL_ALERTE_TAILLE_CLUSTER articles) est plus probablement
    # un residu de bruit transitif (un maillon encore trop permissif) qu'un
    # vrai cas de duplication a cette echelle -- aucun des clusters reels
    # deja confirmes dans ce projet (facture gaz, resiliation contrat gaz)
    # ne depasse une quinzaine d'articles. On l'affiche quand meme (lecture
    # seule, rien n'est cache), mais en version condensee et signalee, pour
    # ne pas noyer le rapport et pour que ce signal saute aux yeux plutot
    # que de se confondre avec un vrai cluster exploitable.
    SEUIL_ALERTE_TAILLE_CLUSTER = 15

    for i, c in enumerate(clusters_enrichis, 1):
        flag = "🔴 CANNIBALISATION GSC CONFIRMEE" if c["cannibalisation_confirmee"] else "🟡 similarite editoriale seule"
        print(f"\n{'─'*78}")
        print(f"CLUSTER {i}/{len(clusters_enrichis)} — {flag}")
        print(f"  Silo / sous-silo : {c['silo']}" + (f" / {c['sous_silo']}" if c['sous_silo'] else ""))
        print(f"  {len(c['articles'])} article(s) — impressions cumulees ({jours}j) : "
              f"{c['impressions_totales']} — clics cumules : {c['clics_totaux']}")
        print(f"{'─'*78}")

        if len(c["articles"]) > SEUIL_ALERTE_TAILLE_CLUSTER:
            print(f"\n  ⚠️ CLUSTER ANORMALEMENT GRAND ({len(c['articles'])} > {SEUIL_ALERTE_TAILLE_CLUSTER}) -- "
                  f"probablement un residu de bruit transitif (une requete encore trop large relie des pages "
                  f"sans rapport reel) plutot qu'une vraie duplication a cette echelle. Affichage condense "
                  f"(post_id, position, impressions uniquement) -- A VERIFIER MANUELLEMENT avant toute conclusion.")
            for a in c["articles"]:
                pos = f"{a['position_moyenne']:.1f}" if a["position_moyenne"] is not None else "n/a"
                print(f"     post_id={a['post_id']} pos={pos} impr={a['impressions']} clics={a['clics']} — {a['url']}")
            continue

        for a in c["articles"]:
            pos = f"{a['position_moyenne']:.1f}" if a["position_moyenne"] is not None else "n/a"
            idx = a["indexation"]
            idx_txt = (f"{idx['coverage_state']}" + (f" / verdict={idx['verdict']}" if idx.get('verdict') else "")) \
                if idx else "non verifie (table indexation vide/partielle)"
            print(f"\n  📄 post_id={a['post_id']} — \"{a['titre']}\"")
            print(f"     {a['url']}")
            print(f"     publie le : {a['date_publication']}")
            print(f"     GSC ({jours}j) : clics={a['clics']} impressions={a['impressions']} position_moy={pos}")
            if a["cannibalisation_confirmee"]:
                print(f"     🔑 En concurrence reelle sur {len(a['requetes_en_concurrence'])} requete(s) GSC :")
                for q, impr, clics, pos_q in sorted(a["requetes_en_concurrence"], key=lambda x: -x[1])[:5]:
                    print(f"        - \"{q}\" (impressions={impr}, clics={clics}, position={pos_q:.1f})")
            print(f"     Indexation Google : {idx_txt}")
            print(f"     Liens internes entrants (articles vivants qui la lient) : {a['nb_liens_entrants']}")
            if a["liens_entrants_exemples"]:
                for l in a["liens_entrants_exemples"]:
                    print(f"        - post_id={l['post_id']} \"{l['titre']}\"")

    print(f"\n{'='*78}")
    print("FIN DU RAPPORT — lecture seule, aucune action appliquee.")
    print(f"{'='*78}")


if __name__ == "__main__":
    main()
