"""
CME -- Diagnostic lecture seule : l'operateur attend 3 lignes "oussama" dans
leads_convertis, le script de nettoyage n'en trouve que 2 (filtre
tool='comparateur-energie' + date du jour). Elargit la recherche (prenom
LIKE '%oussama%' seul, aucune autre contrainte, sur toute la table) pour
localiser la 3e ligne -- autre tool, autre jour, ou casse differente.
"""
from google.cloud import bigquery

PROJECT_ID = "seo-data-hub-cme"
TABLE = f"{PROJECT_ID}.04_pipeline_seo.leads_convertis"

client = bigquery.Client(project=PROJECT_ID)
df = client.query(f"""
    SELECT timestamp, tool, prenom, telephone, source_page, source_post_id
    FROM `{TABLE}`
    WHERE LOWER(prenom) LIKE '%oussama%'
    ORDER BY timestamp DESC
""").to_dataframe()

print(f"✅ {len(df)} ligne(s) trouvee(s) au total (sans filtre tool/date) :\n")
print("=" * 120)
for _, row in df.iterrows():
    print(f"  {row['timestamp']}  tool={row['tool']!r}  prenom={row['prenom']!r}  tel={row['telephone']!r}  "
          f"source_page={row['source_page']!r}  post_id={row['source_post_id']!r}")
print("=" * 120)
