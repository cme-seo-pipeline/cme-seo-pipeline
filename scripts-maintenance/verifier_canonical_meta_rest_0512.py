"""
CME — Verification technique : le champ canonical RankMath est-il lisible/
ecrivable via l'API REST WordPress (meme mecanisme que rank_math_title/
rank_math_description, deja utilise par publier_article()) ? Lecture seule.

Si oui, les 7 cas "Canonical points to redirect" de l'audit Ahrefs du
05/12/2026 (voir diagnostiquer_canonical_vers_redirect_0512.py) seraient
corrigeables directement via l'API (PATCH meta), sans la limite deja
documentee pour les redirections 301 RankMath (pas de route REST/ajax
utilisable avec Application Password pour CA).

USAGE :
  python3 verifier_canonical_meta_rest_0512.py
"""
import os
import sys
import requests

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD or not WP_USERNAME:
    sys.exit("❌ WP_USERNAME/WP_APP_PASSWORD manquant dans l'environnement")

AUTH = (WP_USERNAME, WP_APP_PASSWORD)

# Les 7 cas confirmes par diagnostiquer_canonical_vers_redirect_0512.py
POST_IDS = [2218, 1333, 1006, 851, 847, 821, 659]


def main():
    for post_id in POST_IDS:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts/{post_id}",
            params={"context": "edit"},
            auth=AUTH,
            timeout=20,
        )
        if r.status_code != 200:
            print(f"post_id={post_id} : ❌ HTTP {r.status_code} sur GET ?context=edit")
            continue
        data = r.json()
        meta = data.get("meta", {})
        link = data.get("link")
        canonical_meta = meta.get("rank_math_canonical_url", "<absent du dict meta>")
        print(f"post_id={post_id}")
        print(f"  link (API)                : {link}")
        print(f"  meta.rank_math_canonical_url : {canonical_meta!r}")
        # Liste aussi toutes les cles meta dont le nom contient 'canonical'
        cles_canonical = [k for k in meta.keys() if "canonical" in k.lower()]
        print(f"  cles meta contenant 'canonical' : {cles_canonical}")
        print()


if __name__ == "__main__":
    main()
