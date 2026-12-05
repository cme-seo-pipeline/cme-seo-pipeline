"""
CME — Diagnostic "Title too long" (audit Ahrefs du 05/12/2026, 24 cas au
total, 20 "Nouveau" depuis le 28/11). Lecture seule.

Objectif : savoir si ces 20 titres trop longs viennent d'articles publies
AVANT le deploiement du 03-04/12/2026 (durcissement RankMath --
CONSIGNE_STYLE_SNIPPET_MARQUE + reformuler_si_trop_long(), voir CLAUDE.md)
ou si la consigne recente laisse encore passer des titres trop longs
malgre tout.

Lit rank_math_title depuis 04_pipeline_seo.rankmath_seo_data (deja
synchronisee par synchroniser_rankmath(), pipeline.py) jointe a
02_cleaned.wp_url_mapping pour la date de publication, filtre sur une
longueur > 60 caracteres (seuil recommande RankMath/Google), classe par
date de publication relative au 04/12/2026.

USAGE :
  python3 diagnostiquer_titres_trop_longs_0512.py
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"
DATE_DEPLOIEMENT_CONSIGNE = "2026-12-04"  # premier run avec CONSIGNE_STYLE_SNIPPET_MARQUE


def main():
    client = bigquery.Client(project=PROJECT_ID)

    query = f"""
    SELECT
      r.post_id,
      m.url,
      r.rank_math_title,
      LENGTH(r.rank_math_title) AS longueur_titre,
      h.date_publication
    FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r
    LEFT JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` m ON m.post_id = r.post_id
    LEFT JOIN `{PROJECT_ID}.04_pipeline_seo.historique_publications` h ON h.post_id = r.post_id
    WHERE r.rank_math_title IS NOT NULL
      AND LENGTH(r.rank_math_title) > 60
    ORDER BY h.date_publication DESC
    """
    rows = list(client.query(query).result())
    print(f"{len(rows)} article(s) avec un rank_math_title > 60 caracteres.\n")

    avant_consigne = []
    apres_consigne = []
    sans_date = []
    for row in rows:
        if row.date_publication is None:
            sans_date.append(row)
        elif str(row.date_publication) >= DATE_DEPLOIEMENT_CONSIGNE:
            apres_consigne.append(row)
        else:
            avant_consigne.append(row)

    print(f"{'='*70}")
    print(f"AVANT le deploiement du {DATE_DEPLOIEMENT_CONSIGNE} : {len(avant_consigne)}")
    print(f"{'='*70}")
    for row in avant_consigne[:30]:
        print(f"  [{row.date_publication}] post_id={row.post_id} ({row.longueur_titre} car.)")
        print(f"    {row.rank_math_title}")
        print(f"    {row.url}")

    print(f"\n{'='*70}")
    print(f"APRES le deploiement du {DATE_DEPLOIEMENT_CONSIGNE} (la consigne n'a PAS suffi) : {len(apres_consigne)}")
    print(f"{'='*70}")
    for row in apres_consigne:
        print(f"  [{row.date_publication}] post_id={row.post_id} ({row.longueur_titre} car.)")
        print(f"    {row.rank_math_title}")
        print(f"    {row.url}")

    if sans_date:
        print(f"\n{'='*70}")
        print(f"SANS DATE DE PUBLICATION CONNUE (hors historique_publications) : {len(sans_date)}")
        print(f"{'='*70}")
        for row in sans_date[:20]:
            print(f"  post_id={row.post_id} ({row.longueur_titre} car.) : {row.rank_math_title}")

    print(f"\n{'='*70}")
    print(f"BILAN : {len(avant_consigne)} avant / {len(apres_consigne)} apres le "
          f"deploiement de la consigne / {len(sans_date)} sans date connue, "
          f"sur {len(rows)} au total.")


if __name__ == "__main__":
    main()
