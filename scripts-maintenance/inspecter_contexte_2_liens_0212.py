"""
CME — Complement de debogage a fix_2_liens_morts_maillage_0212.py (02/12/2026).

Le dry-run de ce script a trouve 0 lien a corriger, alors que
diagnostiquer_22_urls_404_0212.py (recherche de sous-chaine brute dans le
HTML, pas de parsing de balises) en avait trouve 2 :
  - /coupure-delectricite-guide-et-solutions/ dans
    /electricite/compteur/compteur-linky/
  - /engie/ dans
    /electricite/contrat-electricite/attestation-de-contrat-delectricite/

Ce script affiche le contexte brut (200 caracteres avant/apres) autour de
chaque occurrence dans le contenu REEL stocke (API /wp/v2/posts/{id}?
context=edit) de ces 2 articles precis, pour comprendre pourquoi
BeautifulSoup ne les a pas vus comme des balises <a href> classiques
(lien dans un attribut non-href, lien encode differemment, faux positif
de sous-chaine, etc.).

LECTURE SEULE. Necessite WP_APP_PASSWORD (+ WP_USERNAME optionnel).
"""
import os
import sys

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
AUTH = (WP_USERNAME, WP_APP_PASSWORD)
TIMEOUT = 20

CAS = [
    ("compteur-linky", "coupure-delectricite-guide-et-solutions"),
    ("attestation-de-contrat-delectricite", "engie"),
]


def recuperer_contenu_par_slug(slug):
    r = requests.get(
        f"{WP_URL}/wp-json/wp/v2/posts",
        params={"slug": slug, "status": "publish,draft,trash,pending,future,private",
                "context": "edit"},
        auth=AUTH, timeout=TIMEOUT,
    )
    if r.status_code == 200 and r.json():
        p = r.json()[0]
        return p["id"], p.get("content", {}).get("raw") or p.get("content", {}).get("rendered", "")
    print(f"    ⚠️ HTTP {r.status_code} ou aucun resultat pour slug={slug!r}")
    return None, ""


def main():
    for slug_article, motif in CAS:
        print(f"\n{'=' * 100}")
        print(f"### article : {slug_article!r}  |  motif recherche : {motif!r}")
        post_id, contenu = recuperer_contenu_par_slug(slug_article)
        print(f"    post_id={post_id}, longueur contenu={len(contenu)}")
        idx = 0
        occurrences = 0
        contenu_lower = contenu.lower()
        motif_lower = motif.lower()
        while True:
            idx = contenu_lower.find(motif_lower, idx)
            if idx == -1:
                break
            occurrences += 1
            debut = max(0, idx - 200)
            fin = min(len(contenu), idx + len(motif) + 200)
            print(f"\n    --- occurrence {occurrences} (index {idx}) ---")
            print(f"    {contenu[debut:fin]!r}")
            idx += len(motif)
        if occurrences == 0:
            print("    AUCUNE occurrence trouvee dans le contenu brut recupere ici.")


if __name__ == "__main__":
    main()
