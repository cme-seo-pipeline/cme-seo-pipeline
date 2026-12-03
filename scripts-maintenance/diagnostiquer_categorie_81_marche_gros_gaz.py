"""
CME — Diagnostic (03/12/2026) : post_id=15200 (Marche de Gros Gaz) a ete
categorise sous l'id WordPress 81, pas 75 (la vraie categorie
"Marche de Gros Gaz" creee par creer_sous_silos_pro.py le 01/12/2026).
Verifie le nom/slug reel de la categorie 81, pour confirmer l'hypothese
d'une collision de slug lors de get_ou_creer_categorie() dans
publier_article() (pipeline.py) -- lecture seule.

USAGE :
  python3 diagnostiquer_categorie_81_marche_gros_gaz.py
"""
import sys
import os

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import to_slug
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

WP_URL = "https://www.comprendre-mon-energie.fr"


def main():
    print(f"to_slug('Marché de Gros Gaz') = {to_slug('Marché de Gros Gaz')!r}")

    r = requests.get(f"{WP_URL}/wp-json/wp/v2/categories/81", timeout=15)
    if r.status_code != 200:
        print(f"HTTP {r.status_code} : {r.text[:300]}")
        return
    d = r.json()
    print(f"\nCategorie 81 : name={d.get('name')!r} | slug={d.get('slug')!r} | "
          f"parent={d.get('parent')} | count={d.get('count')}")


if __name__ == "__main__":
    main()
