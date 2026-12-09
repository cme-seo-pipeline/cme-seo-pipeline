"""
CME -- Nettoyage des leads de TEST crees dans leads_convertis le 09/12/2026
pendant la validation en conditions reelles du chantier comparateur-energie
(lead des la page 1, extension MaPrimeRenov'/Cheque energie, voir CLAUDE.md
"Comparateur energie : lead des la page 1...", meme jour) -- demande
operateur explicite : "on nettoie toutes les lignes qui contiennent
oussama sur bigquery: en fait il y a 3".

Filtre volontairement resserre (pas un simple LIKE '%oussama%' sans borne,
pour ne jamais risquer de retirer un futur vrai lead portant ce prenom) :
- prenom contient "oussama" (insensible a la casse)
- tool = 'comparateur-energie' (seul outil teste aujourd'hui)
- timestamp du jour calendaire en cours (UTC) au moment du run

Meme precaution que tous les nettoyages de leads de test precedents de ce
projet (nettoyer_leads_test_comparateur_1611.py, etc.) : dry-run par
defaut (affiche les lignes qui seraient supprimees, avec tous les champs
utiles pour verification humaine), --apply --confirmation=NETTOYAGE-OUSSAMA-0912
pour executer reellement. Necessite les credentials GCP, deja fournis par
le workflow GitHub Actions -- jamais en dur ici.
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"
TABLE = f"{PROJECT_ID}.04_pipeline_seo.leads_convertis"

WHERE = """
    LOWER(prenom) LIKE '%oussama%'
    AND tool = 'comparateur-energie'
    AND DATE(timestamp) = CURRENT_DATE()
"""


def main():
    apply_mode = "--apply" in sys.argv
    confirmation = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--confirmation=")), "")

    if apply_mode and confirmation != "NETTOYAGE-OUSSAMA-0912":
        sys.exit("❌ --apply necessite --confirmation=NETTOYAGE-OUSSAMA-0912 (garde-fou volontaire).")

    client = bigquery.Client(project=PROJECT_ID)

    print("📥 Recherche des lignes de test (prenom contient 'oussama', "
          "tool='comparateur-energie', aujourd'hui)...\n")
    df = client.query(f"""
        SELECT timestamp, tool, prenom, telephone, code_postal,
               JSON_EXTRACT_SCALAR(details, '$.energie') AS energie,
               JSON_EXTRACT_SCALAR(details, '$.fournisseur') AS fournisseur,
               source_page, source_post_id
        FROM `{TABLE}`
        WHERE {WHERE}
        ORDER BY timestamp
    """).to_dataframe()

    print(f"✅ {len(df)} ligne(s) trouvee(s) :\n")
    print("=" * 120)
    for _, row in df.iterrows():
        print(f"  {row['timestamp']}  prenom={row['prenom']!r}  tel={row['telephone']!r}  "
              f"cp={row['code_postal']!r}  energie={row['energie']!r}  fournisseur={row['fournisseur']!r}  "
              f"source_page={row['source_page']!r}  post_id={row['source_post_id']!r}")
    print("=" * 120)

    if not apply_mode:
        print(f"\n(dry-run -- {len(df)} ligne(s) seraient supprimee(s). "
              "Relancer avec --apply --confirmation=NETTOYAGE-OUSSAMA-0912 pour supprimer reellement.)")
        return

    if len(df) == 0:
        sys.exit("❌ Abandon de --apply : aucune ligne trouvee par le filtre -- rien a supprimer.")

    print(f"\n🗑️  Suppression de {len(df)} ligne(s)...")
    job = client.query(f"""
        DELETE FROM `{TABLE}`
        WHERE {WHERE}
    """)
    job.result()
    print(f"✅ Suppression terminee ({job.num_dml_affected_rows} ligne(s) affectee(s)).")


if __name__ == "__main__":
    main()
