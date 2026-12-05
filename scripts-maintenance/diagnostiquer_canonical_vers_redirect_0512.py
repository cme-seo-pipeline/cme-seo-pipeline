"""
CME — Diagnostic "Canonical points to redirect" (audit Ahrefs du 05/12/2026,
7 cas, categorie Erreurs). Lecture seule.

Scanne tous les posts + pages publies (API REST WordPress publique), lit
le <link rel="canonical"> REELLEMENT rendu sur chaque page live (pas
l'API -- RankMath n'expose pas forcement cette valeur via REST), et
verifie en HTTP (sans suivre les redirections, allow_redirects=False) si
l'URL canonique elle-meme repond par une redirection (3xx) au lieu d'un
200 direct -- c'est exactement le symptome Ahrefs : le canonical d'une
page vivante pointe vers une URL qui redirige ailleurs, diluant le signal
de consolidation au lieu de le concentrer.

Meme famille de piege deja rencontree le 12/11/2026 (attestation-de-
contrat-delectricite, deux URLs live pour le meme post_id, canonical mal
oriente) -- ce diagnostic generalise la verification a TOUT le site
plutot qu'a un cas isole deja connu.

USAGE :
  python3 diagnostiquer_canonical_vers_redirect_0512.py
"""
import sys
import re
import time

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"


def recuperer_toutes_urls():
    urls = []
    for type_contenu in ("posts", "pages"):
        page = 1
        while True:
            r = requests.get(
                f"{WP_URL}/wp-json/wp/v2/{type_contenu}",
                params={"per_page": 100, "page": page, "status": "publish",
                        "_fields": "id,link"},
                timeout=20,
            )
            if r.status_code != 200:
                break
            data = r.json()
            if not data:
                break
            for item in data:
                urls.append((item["id"], type_contenu, item["link"]))
            if len(data) < 100:
                break
            page += 1
    return urls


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
        return r.status_code, r.headers.get("Location")
    except Exception as e:
        return None, str(e)


def main():
    print("Recuperation de la liste complete des posts + pages publies...")
    urls = recuperer_toutes_urls()
    print(f"{len(urls)} URLs a verifier (posts + pages).\n")

    divergences = []
    for i, (post_id, type_contenu, url_propre) in enumerate(urls):
        try:
            r = requests.get(url_propre, timeout=20)
        except Exception as e:
            print(f"  ⚠️ {url_propre} : erreur fetch ({e})")
            continue
        if r.status_code != 200:
            continue
        canonical = extraire_canonical(r.text)
        if not canonical:
            continue
        if normaliser(canonical) == normaliser(url_propre):
            continue  # canonical auto-reference, cas normal, rien a verifier

        # Le canonical differe de l'URL propre -- verifier son statut REEL
        statut, extra = verifier_statut_sans_suivre(canonical)
        divergences.append({
            "post_id": post_id, "type": type_contenu,
            "url_propre": url_propre, "canonical": canonical,
            "statut_canonical": statut, "redirect_vers": extra if statut in (301, 302, 307, 308) else None,
        })
        if (i + 1) % 200 == 0:
            print(f"  ... {i+1}/{len(urls)} verifies")

    print(f"\n{'='*70}")
    print(f"{len(divergences)} URL(s) avec un canonical DIFFERENT de leur propre URL :")
    print(f"{'='*70}")
    n_redirige = 0
    for d in divergences:
        est_redirect = d["statut_canonical"] in (301, 302, 307, 308)
        marqueur = "🔴 CANONICAL REDIRIGE" if est_redirect else f"(canonical repond {d['statut_canonical']})"
        if est_redirect:
            n_redirige += 1
        print(f"\n  post_id={d['post_id']} ({d['type']})")
        print(f"    URL reelle   : {d['url_propre']}")
        print(f"    Canonical -> : {d['canonical']}")
        print(f"    {marqueur}" + (f" -> redirige vers {d['redirect_vers']}" if d["redirect_vers"] else ""))

    print(f"\n{'='*70}")
    print(f"BILAN : {n_redirige} cas confirmes ou le canonical pointe vers une URL qui redirige "
          f"(sur {len(divergences)} divergences canonical/URL trouvees, {len(urls)} URLs scannees).")


if __name__ == "__main__":
    main()
