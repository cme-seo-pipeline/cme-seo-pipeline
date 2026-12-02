"""
CME — Correctif cible pour les 2 VRAIS liens internes casses trouves par
diagnostiquer_22_urls_404_0212.py (02/12/2026), seuls elements du lot de 22
404 Ahrefs du jour qui proviennent reellement de notre propre maillage
(les 20 autres restent 100% sans trace, comme les lots du 25/11) :

  1. /coupure-delectricite-guide-et-solutions/ , lie depuis
     /electricite/compteur/compteur-linky/
     -> aucune page reelle du site ne traite specifiquement des coupures
        d'electricite (recherche publique WP infructueuse, voir
        rechercher_cibles_301_22urls_0212.py) : le lien est RETIRE (unwrap,
        texte de l'ancre conserve), meme principe que
        fix_liens_morts_maillage_0211.py pour un cas sans cible.
  2. /engie/ , lie depuis
     /electricite/contrat-electricite/attestation-de-contrat-delectricite/
     -> page pilier deja connue pour son historique de liens casses (voir
        CLAUDE.md, 02/11 et 25/11). "Engie" est un nom de fournisseur, pas
        une page dediee (aucune page de ce type n'existe sur ce site, meme
        constat que pour "ohm-energie"/"alpiq" le 25/11) : le lien est
        REMPLACE par le comparatif fournisseurs reel le plus proche
        (fournisseurs-electricite-france-moins-cher), pour preserver
        l'intention editoriale (comparer les fournisseurs) plutot que de
        simplement retirer le lien.

Meme schema que les scripts precedents (BeautifulSoup, pas de regex sur du
HTML imbrique) : dry-run par defaut, --apply pour ecrire, --limite=N pour
un canari.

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

# url morte -> None (retirer le lien, garder le texte) ou url de remplacement
REMPLACEMENTS = {
    f"{WP_URL}/coupure-delectricite-guide-et-solutions/": None,
    f"{WP_URL}/engie/": f"{WP_URL}/electricite/comparatifs-fournisseurs-electricite/fournisseurs-electricite-france-moins-cher/",
}


def normaliser(href):
    if not href:
        return href
    return href.rstrip("/") + "/" if not href.endswith("/feed/") else href


CIBLES_NORMALISEES = {normaliser(k): v for k, v in REMPLACEMENTS.items()}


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


def traiter_article(post_id, contenu_html):
    soup = BeautifulSoup(contenu_html, "html.parser")
    modifie = False
    corrections = []
    for a in soup.find_all("a", href=True):
        href_norm = normaliser(a["href"])
        if href_norm in CIBLES_NORMALISEES:
            cible = CIBLES_NORMALISEES[href_norm]
            texte = a.get_text()
            if cible is None:
                a.replace_with(texte)
                corrections.append(f"RETIRE : {a.get('href')!r} (texte conserve : {texte!r})")
            else:
                corrections.append(f"REMPLACE : {a['href']!r} -> {cible!r} (texte : {texte!r})")
                a["href"] = cible
            modifie = True
    return (str(soup), corrections) if modifie else (None, [])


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
        nouveau_contenu, corrections = traiter_article(post["id"], contenu)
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
