"""
CME — Diagnostic "3XX page receives organic traffic" (audit Ahrefs du
05/12/2026, 1 cas, categorie Erreurs, signale "Nouveau"). Lecture seule.

Croise les pages avec du trafic GSC REEL (clics ou impressions > 0,
01_raw.gsc_queries) avec leur statut HTTP LIVE actuel (sans suivre les
redirections) -- isole la ou les URLs qui repondent desormais par une
redirection (3xx) alors que Google continue de leur attribuer du trafic
organique reel. Symptome typique : une URL a ete redirigee APRES avoir
ete indexee/classee, et Google n'a pas encore entierement bascule son
classement vers la nouvelle cible -- meme famille que le cas
attestation-de-contrat-delectricite du 12/11/2026 (deux URLs vivantes
pour le meme contenu, l'une gardant le trafic pendant que l'autre est
desormais la cible officielle).

USAGE :
  python3 diagnostiquer_3xx_trafic_organique_0512.py [--jours=90]
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

import requests

PROJECT_ID = "seo-data-hub-cme"
WP_URL = "https://www.comprendre-mon-energie.fr"


def main():
    jours = 90
    for arg in sys.argv:
        if arg.startswith("--jours="):
            jours = int(arg.split("=", 1)[1])

    client = bigquery.Client(project=PROJECT_ID)

    print(f"Lecture des pages avec trafic GSC reel sur {jours} jours...")
    query = f"""
    SELECT page, SUM(clics) AS clics, SUM(impressions) AS impressions
    FROM `{PROJECT_ID}.01_raw.gsc_queries`
    WHERE date >= DATE_SUB(CURRENT_DATE(), INTERVAL @jours DAY)
    GROUP BY page
    HAVING clics > 0 OR impressions > 0
    ORDER BY clics DESC
    """
    job_config = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("jours", "INT64", jours),
    ])
    pages = list(client.query(query, job_config=job_config).result())
    print(f"{len(pages)} pages avec trafic GSC reel sur la periode.\n")

    redirects_avec_trafic = []
    for i, row in enumerate(pages):
        url = row.page
        if not url or not url.startswith(WP_URL):
            continue
        try:
            r = requests.get(url, timeout=15, allow_redirects=False)
        except Exception as e:
            print(f"  ⚠️ {url} : erreur fetch ({e})")
            continue
        if r.status_code in (301, 302, 307, 308):
            redirects_avec_trafic.append({
                "url": url, "statut": r.status_code,
                "redirige_vers": r.headers.get("Location"),
                "clics": row.clics, "impressions": row.impressions,
            })
        if (i + 1) % 100 == 0:
            print(f"  ... {i+1}/{len(pages)} verifiees")

    print(f"\n{'='*70}")
    print(f"BILAN : {len(redirects_avec_trafic)} URL(s) qui redirigent (3xx) MAIS "
          f"recoivent encore du trafic GSC reel sur {jours}j :")
    print(f"{'='*70}")
    for d in redirects_avec_trafic:
        print(f"\n  {d['url']}")
        print(f"    HTTP {d['statut']} -> {d['redirige_vers']}")
        print(f"    Trafic GSC : {d['clics']} clics, {d['impressions']} impressions sur {jours}j")

    if not redirects_avec_trafic:
        print("\nAucun cas trouve -- soit resolu entre-temps, soit l'URL Ahrefs concernee "
              "n'a pas de trafic GSC synchronise (verifier manuellement si besoin).")


if __name__ == "__main__":
    main()
