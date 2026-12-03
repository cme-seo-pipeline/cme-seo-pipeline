"""
CME — Verification ponctuelle (03/12/2026) : le compteur "count" de la
categorie Marche de Gros Gaz (id=75) affichait 0 juste apres la
publication confirmee de post_id=15200 (voir log
20261203-210025-publier_articles_pro_vides_0312.log) -- verifie si c'est
un delai de cache cote categories REST, ou un vrai probleme d'assignation
de categorie. Lecture seule.

USAGE :
  python3 verifier_post_15200_marche_gros_gaz.py
"""
import requests

WP_URL = "https://www.comprendre-mon-energie.fr"


def main():
    print("--- Post 15200 (context=edit, categories reelles assignees) ---")
    r = requests.get(f"{WP_URL}/wp-json/wp/v2/posts/15200", timeout=15)
    if r.status_code != 200:
        print(f"HTTP {r.status_code} : {r.text[:300]}")
    else:
        data = r.json()
        print(f"status={data.get('status')} | categories={data.get('categories')} | link={data.get('link')}")

    print("\n--- Categorie id=75 (re-verification du count) ---")
    r2 = requests.get(f"{WP_URL}/wp-json/wp/v2/categories/75", timeout=15)
    if r2.status_code != 200:
        print(f"HTTP {r2.status_code} : {r2.text[:300]}")
    else:
        d2 = r2.json()
        print(f"name={d2.get('name')} | slug={d2.get('slug')} | count={d2.get('count')}")


if __name__ == "__main__":
    main()
