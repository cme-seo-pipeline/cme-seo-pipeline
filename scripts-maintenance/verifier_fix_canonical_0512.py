"""
CME — Verification du correctif manuel "Canonical points to redirect"
(audit Ahrefs du 05/12/2026). Lecture seule.

L'operateur a confirme avoir vide le champ "Canonical URL" (RankMath ->
Avance) pour les 7 articles identifies par
diagnostiquer_canonical_vers_redirect_0512.py (post_id 2218, 1333, 1006,
851, 847, 821, 659) -- un canonical circulaire/invers; qui pointait vers
l'ancien permalien court, lui-meme en 301 vers la vraie URL longue.

Ce script revient sur ces 7 URLs precises en LIVE et confirme que :
1. Le <link rel="canonical"> rendu sur chaque page correspond desormais a
   l'URL propre de l'article (auto-canonical RankMath, comportement
   attendu une fois le champ vide) -- plus un pointage vers l'ancien
   permalien court.
2. Fichier separe de diagnostiquer_canonical_vers_redirect_0512.py (qui
   reste le script de scan EXHAUSTIF, a reutiliser si un futur audit
   Ahrefs remonte de nouveaux cas) -- celui-ci est une verification
   CIBLEE, rapide, des 7 cas deja connus.

USAGE :
  python3 verifier_fix_canonical_0512.py
"""
import re

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"

POST_IDS = [2218, 1333, 1006, 851, 847, 821, 659]


def recuperer_url(post_id):
    for type_contenu in ("posts", "pages"):
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/{type_contenu}/{post_id}",
            params={"_fields": "id,link"},
            timeout=20,
        )
        if r.status_code == 200:
            return r.json()["link"]
    return None


def extraire_canonical(html):
    m = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)["\']', html, re.I)
    if not m:
        return None
    return m.group(1)


def normaliser(url):
    return url.rstrip("/")


def verifier_statut_sans_suivre(url):
    try:
        r = requests.get(url, timeout=15, allow_redirects=False)
        return r.status_code
    except Exception as e:
        return str(e)


def main():
    print(f"Verification du correctif canonical sur {len(POST_IDS)} post_id(s)...\n")

    n_ok = 0
    n_toujours_casse = 0
    n_erreur = 0

    for post_id in POST_IDS:
        url_propre = recuperer_url(post_id)
        if not url_propre:
            print(f"post_id={post_id} : ⚠️ introuvable via l'API REST (posts/pages)")
            n_erreur += 1
            continue

        try:
            r = requests.get(url_propre, timeout=20)
        except Exception as e:
            print(f"post_id={post_id} ({url_propre}) : ⚠️ erreur fetch ({e})")
            n_erreur += 1
            continue

        if r.status_code != 200:
            print(f"post_id={post_id} ({url_propre}) : ⚠️ page repond {r.status_code}")
            n_erreur += 1
            continue

        canonical = extraire_canonical(r.text)
        if not canonical:
            print(f"post_id={post_id} ({url_propre}) : ⚠️ aucune balise canonical trouvee")
            n_erreur += 1
            continue

        if normaliser(canonical) == normaliser(url_propre):
            print(f"post_id={post_id} : ✅ CORRIGE -- canonical = {canonical} (auto-reference)")
            n_ok += 1
            continue

        # Canonical toujours different de l'URL propre -- verifier s'il redirige encore
        statut = verifier_statut_sans_suivre(canonical)
        est_redirect = statut in (301, 302, 307, 308)
        marqueur = "🔴 TOUJOURS CASSE (redirige)" if est_redirect else f"(repond {statut}, a verifier)"
        print(f"post_id={post_id} ({url_propre})")
        print(f"    canonical actuel : {canonical}")
        print(f"    {marqueur}")
        n_toujours_casse += 1

    print(f"\n{'='*70}")
    print(f"BILAN : {n_ok}/{len(POST_IDS)} corriges (canonical auto-reference), "
          f"{n_toujours_casse} toujours divergents, {n_erreur} erreur(s)/non resolus.")


if __name__ == "__main__":
    main()
