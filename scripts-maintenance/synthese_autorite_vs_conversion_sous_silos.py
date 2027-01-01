"""
CME — Synthese "autorite de trafic" vs "conversion reelle" par sous-silo.

Demande operateur (02/12/2026) : croiser deux choses qui ne vivent dans
aucune table commune aujourd'hui --
  (a) le trafic/autorite reel (GSC : impressions, clics, position) par
      sous-silo, sur une fenetre longue (180 jours par defaut) ;
  (b) les leads REELS generes par sous-silo, via la seule donnee qui existe
      pour ca (leads_convertis.source_post_id -> historique_publications
      pour retrouver silo/sous_silo_strategique de l'article).

Objectif : verifier l'hypothese operateur ("le gaz -- bouteilles, facture,
contrat -- porte le plus d'autorite, suivi d'Aide Energetique -- MaPrimeRenov',
Cheque energie -- puis Electricite -- facture, contrat -- mais la conversion
ne suit PAS cette autorite de trafic ; Solaire monte doucement en trafic mais
sa conversion reste incertaine aussi") avec les vraies donnees plutot qu'a
l'intuition.

LECTURE SEULE -- aucune ecriture, aucune correction. 3 requetes BigQuery
(leads x historique_publications, gsc_queries agrege, historique_publications
agrege pour le volume publie), puis jointure en Python via to_slug() (meme
fonction que pipeline.py, copiee ici pour ne pas importer tout pipeline.py
dans ce script de diagnostic).

Usage :
  python3 synthese_autorite_vs_conversion_sous_silos.py [--jours-gsc=180]
"""
import re
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"
DATASET_ID = "04_pipeline_seo"


def to_slug(texte):
    """Copie exacte de to_slug() dans pipeline/pipeline.py -- ne pas laisser
    diverger, c'est la seule facon fiable de faire correspondre un
    sous_silo_strategique (libelle affiche) au sous_silo (slug) stocke dans
    01_raw.gsc_queries."""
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
        if arg.startswith("--jours-gsc="):
            jours = int(arg.split("=", 1)[1])
    return jours


def main():
    jours_gsc = parse_args()
    client = bigquery.Client(project=PROJECT_ID)

    print(f"🔎 Synthese autorite (GSC, {jours_gsc}j) vs conversion (leads, "
          f"tout l'historique) par sous-silo\n")

    # --- A. Volume publie + leads reels par sous-silo (jointure sur post_id) ---
    q_leads = f"""
        WITH pubs AS (
            SELECT post_id, silo, sous_silo_strategique,
                   REGEXP_REPLACE(sous_silo_strategique, r' \\(\\d+\\)$', '') AS sous_silo_sans_suffixe
            FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
        ),
        volume AS (
            SELECT silo, sous_silo_sans_suffixe AS sous_silo,
                   COUNT(DISTINCT post_id) AS articles_publies
            FROM pubs
            GROUP BY silo, sous_silo_sans_suffixe
        ),
        leads_bruts AS (
            SELECT l.tool, l.source_post_id, l.timestamp,
                   p.silo, p.sous_silo_sans_suffixe AS sous_silo
            FROM `{PROJECT_ID}.{DATASET_ID}.leads_convertis` l
            JOIN pubs p
              ON SAFE_CAST(l.source_post_id AS INT64) = p.post_id
            WHERE l.source_post_id IS NOT NULL AND l.source_post_id != ''
        ),
        leads_agg AS (
            SELECT silo, sous_silo,
                   COUNT(*) AS leads_total,
                   COUNTIF(tool != 'appel-telephone') AS leads_qualifies,
                   COUNT(DISTINCT source_post_id) AS articles_avec_au_moins_1_lead,
                   MIN(timestamp) AS premier_lead,
                   MAX(timestamp) AS dernier_lead
            FROM leads_bruts
            GROUP BY silo, sous_silo
        )
        SELECT v.silo, v.sous_silo, v.articles_publies,
               COALESCE(la.leads_total, 0) AS leads_total,
               COALESCE(la.leads_qualifies, 0) AS leads_qualifies,
               COALESCE(la.articles_avec_au_moins_1_lead, 0) AS articles_avec_lead,
               la.premier_lead, la.dernier_lead
        FROM volume v
        LEFT JOIN leads_agg la USING (silo, sous_silo)
        ORDER BY v.silo, leads_total DESC
    """
    try:
        df_leads = client.query(q_leads).to_dataframe()
    except Exception as e:
        sys.exit(f"❌ Erreur BigQuery (leads) : {e}")

    # --- B. Trafic/autorite reel GSC par (silo, sous_silo slug) ---
    q_gsc = f"""
        SELECT silo, sous_silo,
               SUM(impressions) AS impressions,
               SUM(clics) AS clics,
               SAFE_DIVIDE(SUM(clics * 1.0), NULLIF(SUM(impressions), 0)) AS ctr,
               SAFE_DIVIDE(SUM("position" * impressions), NULLIF(SUM(impressions), 0)) AS position_moyenne
        FROM `{PROJECT_ID}.01_raw.gsc_queries`
        WHERE date >= DATE_SUB(CURRENT_DATE(), INTERVAL {jours_gsc} DAY)
        GROUP BY silo, sous_silo
        ORDER BY silo, clics DESC
    """
    try:
        df_gsc = client.query(q_gsc).to_dataframe()
    except Exception as e:
        sys.exit(f"❌ Erreur BigQuery (gsc) : {e}")

    # --- Jointure Python via to_slug() ---
    df_leads["slug"] = df_leads["sous_silo"].apply(to_slug)
    df_gsc["slug"] = df_gsc["sous_silo"].apply(to_slug)

    merged = df_leads.merge(
        df_gsc[["slug", "impressions", "clics", "ctr", "position_moyenne"]],
        on="slug", how="left", suffixes=("", "_gsc")
    )
    for col in ("impressions", "clics", "ctr", "position_moyenne"):
        merged[col] = merged[col].fillna(0 if col != "position_moyenne" else float("nan"))

    merged["leads_pour_100_articles"] = merged.apply(
        lambda r: round(100.0 * r["leads_total"] / r["articles_publies"], 2) if r["articles_publies"] else 0.0,
        axis=1
    )
    merged["clics_pour_1_article"] = merged.apply(
        lambda r: round(r["clics"] / r["articles_publies"], 2) if r["articles_publies"] else 0.0,
        axis=1
    )

    pd = None
    try:
        import pandas as pd  # noqa
    except Exception:
        pass

    print("=" * 130)
    print(f"{'Silo':<20}{'Sous-silo':<32}{'Articles':>9}{'Clics(180j)':>13}{'Pos.moy':>9}"
          f"{'LeadsTotal':>12}{'LeadsQual.':>11}{'Art.avecLead':>13}{'Leads/100art':>13}")
    print("=" * 130)
    merged_sorted = merged.sort_values(["silo", "clics"], ascending=[True, False])
    for _, r in merged_sorted.iterrows():
        pos = f"{r['position_moyenne']:.1f}" if r["position_moyenne"] == r["position_moyenne"] else "—"
        print(f"{str(r['silo']):<20}{str(r['sous_silo']):<32}{int(r['articles_publies']):>9}"
              f"{int(r['clics']):>13}{pos:>9}{int(r['leads_total']):>12}{int(r['leads_qualifies']):>11}"
              f"{int(r['articles_avec_lead']):>13}{r['leads_pour_100_articles']:>13}")
    print("=" * 130)

    print("\n📊 TOTAUX PAR SILO :")
    tot = merged.groupby("silo").agg(
        articles=("articles_publies", "sum"),
        clics=("clics", "sum"),
        leads_total=("leads_total", "sum"),
        leads_qualifies=("leads_qualifies", "sum"),
    ).reset_index()
    for _, r in tot.sort_values("clics", ascending=False).iterrows():
        print(f"  {r['silo']:<20} articles={int(r['articles'])}  clics(180j)={int(r['clics'])}  "
              f"leads_total={int(r['leads_total'])}  leads_qualifies={int(r['leads_qualifies'])}")

    print("\n📅 Fenetre GSC analysee :", jours_gsc, "jours. "
          "Leads : tout l'historique disponible dans leads_convertis (deja nettoye des leads de test connus).")

    # Detail des leads par outil (tool), tous sous-silos confondus -- pour
    # contexte sur la composition (combien sont des clics tel: anonymes vs
    # des vraies soumissions avec coordonnees).
    q_outils = f"""
        SELECT tool, COUNT(*) AS n
        FROM `{PROJECT_ID}.{DATASET_ID}.leads_convertis`
        WHERE source_post_id IS NOT NULL AND source_post_id != ''
        GROUP BY tool
        ORDER BY n DESC
    """
    try:
        df_outils = client.query(q_outils).to_dataframe()
        print("\n🔧 Repartition des leads rattaches a un article, par outil :")
        for _, r in df_outils.iterrows():
            print(f"  {r['tool']:<30} {int(r['n'])}")
    except Exception as e:
        print(f"  ⚠️ Repartition par outil indisponible : {e}")

    print("\nTermine.")


if __name__ == "__main__":
    main()
