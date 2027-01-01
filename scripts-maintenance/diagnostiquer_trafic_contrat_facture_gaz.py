"""
CME — Diagnostic du trafic organique anormalement faible de "Contrat Gaz"
et "Facture Gaz" (silo 1. Gaz), explicitement reporte le 02-03/12/2026
(voir CLAUDE.md, "Decoupage autorite vs conversion applique au quota") :
ces 2 sous-silos ont ete gardes TELS QUELS dans QUOTAS_SOUS_SILO sans
diagnostic a ce moment-la, avec un volume d'articles substantiel
(33 et 63 articles) mais un trafic GSC quasi nul (2 et 1 clics/180j) --
tres en dessous de Bouteilles (meme silo, 115 articles, 45 clics/180j).

Demande operateur (03/12/2026) : diagnostiquer cette anomalie maintenant
que le traitement des convertisseurs est pose. LECTURE SEULE -- aucune
ecriture, aucune correction. Teste plusieurs hypotheses :
  1. Bug de correspondance slug (meme famille que le bug du 16/11/2026 sur
     "Aide pompe à chaleur"/"Aide isolation" mal routes dans une vue) --
     verifie le VRAI slug WordPress de ces 2 categories (API REST publique)
     contre to_slug() (utilise pour joindre historique_publications a
     01_raw.gsc_queries, lui-meme reconstruit par parseUrl() dans
     apps-scripts/cme-gsc-to-bq.gs -- 2e segment de l'URL, un SLUG, pas un
     libelle).
  2. Anciennete de publication : ces 2 sous-silos sont-ils plus recents
     que Bouteilles (moins de temps pour accumuler du trafic) ?
  3. Position reelle sur les requetes a plus fort volume d'impressions --
     mauvais classement (position tres degradee) vs simple faible demande
     de recherche (position correcte mais peu de volume).
  4. Cannibalisation : une page Bouteilles (ou une autre page du site)
     ranke-t-elle pour les MEMES requetes que Contrat Gaz/Facture Gaz,
     avec une bien meilleure position -- captant le peu de trafic
     disponible plutot que de laisser la bonne page ressortir ?

Usage :
  python3 diagnostiquer_trafic_contrat_facture_gaz.py [--jours=180]
"""
import re
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

try:
    import requests
except ImportError:
    requests = None

PROJECT_ID = "seo-data-hub-cme"
DATASET_ID = "04_pipeline_seo"
WP_URL = "https://www.comprendre-mon-energie.fr"

SOUS_SILOS_A_DIAGNOSTIQUER = ["Contrat Gaz", "Facture Gaz"]
SOUS_SILO_BASELINE = "Bouteilles"  # meme silo, pour comparaison


def to_slug(texte):
    """Copie exacte de to_slug() dans pipeline/pipeline.py -- meme
    precaution que synthese_autorite_vs_conversion_sous_silos.py (ne pas
    laisser diverger, c'est la seule facon fiable de joindre un libelle
    affiche au slug stocke dans 01_raw.gsc_queries)."""
    texte = texte.lower()
    for a, b in [('à', 'a'), ('â', 'a'), ('é', 'e'), ('è', 'e'), ('ê', 'e'),
                 ('î', 'i'), ('ô', 'o'), ('ù', 'u'), ('û', 'u'), ('ç', 'c'),
                 ("'", ""), ("’", "")]:
        texte = texte.replace(a, b)
    texte = re.sub(r'[^a-z0-9-]', '-', texte)
    texte = re.sub(r'-+', '-', texte).strip('-')
    return texte


def parse_args():
    jours = 180
    for arg in sys.argv:
        if arg.startswith("--jours="):
            jours = int(arg.split("=", 1)[1])
    return jours


def verifier_slugs_wp():
    """Hypothese 1 : le VRAI slug WordPress de ces categories correspond-il
    bien a to_slug() ? Meme piege que le 16/11/2026 (Aide pompe a
    chaleur/Aide isolation mal routes dans une vue par une logique
    CASE/REGEXP qui ne matchait pas le vrai chemin). API publique, pas
    d'authentification necessaire."""
    print("=" * 100)
    print("HYPOTHESE 1 — correspondance slug WordPress reel vs to_slug()")
    print("=" * 100)
    if requests is None:
        print("⚠️ requests indisponible, etape sautee.\n")
        return
    noms = SOUS_SILOS_A_DIAGNOSTIQUER + [SOUS_SILO_BASELINE]
    try:
        resp = requests.get(f"{WP_URL}/wp-json/wp/v2/categories", params={"per_page": 100}, timeout=15)
        resp.raise_for_status()
        cats = resp.json()
    except Exception as e:
        print(f"⚠️ Impossible de lister les categories WordPress ({e}) -- etape sautee.\n")
        return
    for nom in noms:
        attendu = to_slug(nom)
        trouve = [c for c in cats if c.get("name", "").strip().lower() == nom.strip().lower()]
        if not trouve:
            print(f"  {nom:<16} → ❌ categorie introuvable par nom exact (verifier manuellement)")
            continue
        c = trouve[0]
        slug_reel = c.get("slug", "")
        nb_articles = c.get("count", "?")
        statut = "✅ identique" if slug_reel == attendu else "❌ DIVERGENT"
        print(f"  {nom:<16} → slug reel='{slug_reel}'  to_slug()='{attendu}'  {statut}  ({nb_articles} articles WP)")
    print()


def main():
    jours = parse_args()
    client = bigquery.Client(project=PROJECT_ID)
    noms = SOUS_SILOS_A_DIAGNOSTIQUER + [SOUS_SILO_BASELINE]
    slugs = {nom: to_slug(nom) for nom in noms}

    verifier_slugs_wp()

    # --- Hypothese 2 : anciennete de publication (historique_publications) ---
    print("=" * 100)
    print("HYPOTHESE 2 — anciennete de publication (moins de temps pour accumuler du trafic ?)")
    print("=" * 100)
    q_anciennete = f"""
        SELECT
            REGEXP_REPLACE(sous_silo_strategique, r' \\(\\d+\\)$', '') AS sous_silo,
            COUNT(DISTINCT post_id) AS articles,
            MIN(date_publication) AS premiere_publication,
            MAX(date_publication) AS derniere_publication,
            DATE_DIFF(CURRENT_DATE(), DATE(MIN(date_publication)), DAY) AS age_jours_plus_vieux_article
        FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
        WHERE silo = '1. Gaz'
          AND REGEXP_REPLACE(sous_silo_strategique, r' \\(\\d+\\)$', '') IN UNNEST(@noms)
        GROUP BY sous_silo
        ORDER BY articles DESC
    """
    job_config = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ArrayQueryParameter("noms", "STRING", noms)
    ])
    try:
        df_anciennete = client.query(q_anciennete, job_config=job_config).to_dataframe()
    except Exception as e:
        print(f"❌ Erreur BigQuery (anciennete) : {e}\n")
        df_anciennete = None
    if df_anciennete is not None:
        for _, r in df_anciennete.iterrows():
            print(f"  {r['sous_silo']:<16} articles={int(r['articles']):<5} "
                  f"1ere pub={str(r['premiere_publication'])[:10]}  "
                  f"derniere pub={str(r['derniere_publication'])[:10]}  "
                  f"age du plus vieux={int(r['age_jours_plus_vieux_article'])}j")
    print()

    # --- Hypothese 3 : position reelle sur les requetes a plus fort volume ---
    print("=" * 100)
    print(f"HYPOTHESE 3 — top requetes par impressions ({jours}j), position reelle")
    print("=" * 100)
    for nom in SOUS_SILOS_A_DIAGNOSTIQUER:
        print(f"\n  --- {nom} (slug='{slugs[nom]}') ---")
        q_top = f"""
            SELECT query, page,
                   SUM(impressions) AS impressions, SUM(clics) AS clics,
                   SAFE_DIVIDE(SUM(clics * 1.0), NULLIF(SUM(impressions), 0)) AS ctr,
                   SAFE_DIVIDE(SUM("position" * impressions), NULLIF(SUM(impressions), 0)) AS position_moyenne
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE date >= DATE_SUB(CURRENT_DATE(), INTERVAL {jours} DAY)
              AND sous_silo = @slug
            GROUP BY query, page
            ORDER BY impressions DESC
            LIMIT 10
        """
        jc = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter("slug", "STRING", slugs[nom])])
        try:
            df_top = client.query(q_top, job_config=jc).to_dataframe()
        except Exception as e:
            print(f"    ❌ Erreur BigQuery : {e}")
            continue
        if df_top.empty:
            print("    ⚠️ Aucune requete trouvee sur cette fenetre pour ce slug.")
            continue
        for _, r in df_top.iterrows():
            print(f"    '{r['query']}' → impr={int(r['impressions'])} clics={int(r['clics'])} "
                  f"pos={r['position_moyenne']:.1f} ctr={r['ctr']*100:.2f}%  ({r['page']})")
    print()

    # --- Hypothese 4 : cannibalisation -- une autre page ranke-t-elle mieux
    # sur les memes requetes (notamment Bouteilles) ? ---
    print("=" * 100)
    print("HYPOTHESE 4 — cannibalisation : meme requete, une autre page ranke-t-elle mieux ?")
    print("=" * 100)
    for nom in SOUS_SILOS_A_DIAGNOSTIQUER:
        slug = slugs[nom]
        q_requetes = f"""
            SELECT query
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE date >= DATE_SUB(CURRENT_DATE(), INTERVAL {jours} DAY)
              AND sous_silo = @slug
            GROUP BY query
            HAVING SUM(impressions) >= 5
            ORDER BY SUM(impressions) DESC
            LIMIT 15
        """
        jc = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter("slug", "STRING", slug)])
        try:
            requetes = client.query(q_requetes, job_config=jc).to_dataframe()["query"].tolist()
        except Exception as e:
            print(f"  ❌ Erreur BigQuery ({nom}, liste requetes) : {e}")
            continue
        if not requetes:
            print(f"\n  --- {nom} : aucune requete avec >=5 impressions sur la fenetre, etape sautee ---")
            continue
        print(f"\n  --- {nom} : {len(requetes)} requete(s) testee(s) pour cannibalisation ---")
        q_concurrence = f"""
            SELECT query, page, sous_silo,
                   SUM(impressions) AS impressions,
                   SAFE_DIVIDE(SUM("position" * impressions), NULLIF(SUM(impressions), 0)) AS position_moyenne
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE date >= DATE_SUB(CURRENT_DATE(), INTERVAL {jours} DAY)
              AND query IN UNNEST(@requetes)
            GROUP BY query, page, sous_silo
            ORDER BY query, position_moyenne ASC
        """
        jc2 = bigquery.QueryJobConfig(query_parameters=[bigquery.ArrayQueryParameter("requetes", "STRING", requetes)])
        try:
            df_conc = client.query(q_concurrence, job_config=jc2).to_dataframe()
        except Exception as e:
            print(f"    ❌ Erreur BigQuery (concurrence) : {e}")
            continue
        for q in requetes:
            sous = df_conc[df_conc["query"] == q]
            if len(sous) <= 1:
                continue  # une seule page sur cette requete, pas de concurrence
            print(f"    '{q}' :")
            for _, r in sous.iterrows():
                marque = " ⚠️ AUTRE SOUS-SILO" if r["sous_silo"] != slug else ""
                print(f"       pos={r['position_moyenne']:.1f} impr={int(r['impressions'])} "
                      f"sous_silo={r['sous_silo']} {r['page']}{marque}")
    print()
    print("Fin du diagnostic -- lecture seule, aucune ecriture.")


if __name__ == "__main__":
    main()
