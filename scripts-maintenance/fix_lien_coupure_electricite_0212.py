"""
CME — Correctif cible (02/12/2026), lot de 22 404 Ahrefs du jour
(diagnostiquer_22_urls_404_0212.py).

Des 22 URLs signalees, 1 SEULE provient reellement de notre propre
maillage (les 21 autres restent 100% sans trace, comme les lots du 25/11) :

  /coupure-delectricite-guide-et-solutions/ , lien trouve dans l'article
  "compteur-linky" (post_id=663).

Root cause elucide par inspecter_contexte_2_liens_0212.py puis
verifier_page_id_709_0212.py : le lien porte bien
`data-id="709" data-type="page"` (balisage Gutenberg/RankMath de
suggestion de lien interne, donc cible initialement la BONNE idee) MAIS
son `href` litteral est casse de DEUX facons a la fois :
  1. mauvais domaine : "comprendre-mon-energie.COM" au lieu de ".FR"
  2. mauvais slug : "coupure-delectricite-guide-et-solutions" (n'a jamais
     existe, zero trace nulle part) au lieu du vrai slug de l'article 709,
     qui est bien PUBLIE : "coupure-electricite"
     (https://www.comprendre-mon-energie.fr/electricite/compteur/coupure-electricite/,
     "Coupure électricité : comment faire si je n'ai plus de courant ?").

Hypothese la plus probable : une edition manuelle/anterieure a invente ou
copie-colle un ancien slug/domaine pour ce lien, independamment du
data-id correct -- pas le mecanisme d'invention de lien par le LLM deja
corrige le 02/11/2026 (celui-la ne pose jamais de data-id correct associe
a un href invente).

Correctif : remplace l'URL cassee par l'URL .fr reelle et vivante de
l'article 709, QUEL QUE SOIT le domaine/schema present dans le href
existant (recherche par SUFFIXE de chemin, pas par URL absolue exacte --
plus robuste qu'un dict d'URL completes face a ce genre de faute de
domaine). Scanne TOUS les posts publies (pas seulement compteur-linky)
par precaution, au cas ou la meme faute existerait ailleurs.

Note sur /engie/ (2e URL du lot initialement suspectee de lien interne) :
FAUX POSITIF de la recherche par sous-chaine brute du diagnostic initial --
confirme par inspecter_contexte_2_liens_0212.py : le "lien" detecte etait
en realite la sous-chaine "/engie" presente dans
`href="https://engie.fr/"` (lien EXTERNE legitime vers le vrai site
d'Engie, fournisseur reel cite dans l'article), jamais un lien interne
vers une page "/engie/" inexistante. Aucun correctif necessaire pour ce
cas -- voir CLAUDE.md pour le detail complet.

Meme schema que les scripts precedents (BeautifulSoup, pas de regex sur
du HTML imbrique) : dry-run par defaut, --apply pour ecrire,
--limite=N pour un canari.

Necessite WP_APP_PASSWORD (+ WP_USERNAME optionnel).
"""
import os
import sys
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))

import requests
from bs4 import BeautifulSoup

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
AUTH = (WP_USERNAME, WP_APP_PASSWORD)
TIMEOUT = 20
PER_PAGE = 100

SUFFIXE_CASSE = "coupure-delectricite-guide-et-solutions/"
CIBLE_REELLE = f"{WP_URL}/electricite/compteur/coupure-electricite/"


def lister_tous_les_posts():
    posts = []
    page = 1
    while True:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts",
            params={"per_page": PER_PAGE, "page": page, "status": "publish",
                    "_fields": "id,link,content"},
            timeout=TIMEOUT,
        )
        if r.status_code != 200:
            break
        data = r.json()
        if not data:
            break
        posts.extend(data)
        page += 1
    return posts


def traiter_article(contenu_html):
    soup = BeautifulSoup(contenu_html, "html.parser")
    corrections = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.rstrip("/").endswith(SUFFIXE_CASSE.rstrip("/")):
            corrections.append(f"REMPLACE : {href!r} -> {CIBLE_REELLE!r} (texte : {a.get_text()!r})")
            a["href"] = CIBLE_REELLE
    return (str(soup), corrections) if corrections else (None, [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limite", type=int, default=None)
    args = ap.parse_args()

    print("Recuperation de tous les posts publies...")
    posts = lister_tous_les_posts()
    print(f"{len(posts)} post(s) recupere(s).\n")

    traites = 0
    total_liens = 0
    erreurs = 0

    for post in posts:
        contenu = post.get("content", {}).get("rendered", "") or ""
        nouveau_contenu, corrections = traiter_article(contenu)
        if not corrections:
            continue
        if args.limite is not None and traites >= args.limite:
            break

        print(f"### post_id={post['id']} | {post.get('link')}")
        for c in corrections:
            print(f"    {c}")
        total_liens += len(corrections)
        traites += 1

        if args.apply:
            try:
                r = requests.post(
                    f"{WP_URL}/wp-json/wp/v2/posts/{post['id']}",
                    auth=AUTH, timeout=TIMEOUT,
                    json={"content": nouveau_contenu},
                )
                if r.status_code == 200:
                    print("    -> ECRIT avec succes")
                else:
                    erreurs += 1
                    print(f"    -> ERREUR HTTP {r.status_code} : {r.text[:200]}")
            except Exception as e:
                erreurs += 1
                print(f"    -> ERREUR : {e}")

    print(f"\n{'APPLIQUE' if args.apply else 'DRY-RUN (pas de --apply)'} : "
          f"{traites} article(s) traite(s), {total_liens} lien(s) corrige(s), {erreurs} erreur(s).")


if __name__ == "__main__":
    main()
