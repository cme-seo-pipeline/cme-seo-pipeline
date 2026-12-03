"""
CME — Diagnostic lecture seule, double objet, suite au run quotidien du
03/12/2026 (run GitHub Actions 47109926930, 20 articles publies) :

1. Confirme visuellement que le style "grande marque"
   (CONSIGNE_STYLE_SNIPPET_MARQUE, pipeline.py, commit 9bc4f9f) a bien
   influence les titre_seo/rank_math_title/rank_math_description des
   articles publies par CE run (headSha=73d4ebe, qui inclut bien 9bc4f9f
   -- confirme par git merge-base --is-ancestor) -- verification par le
   contenu REEL plutot que par la seule inference d'horodatage de commit.

2. Diagnostique pourquoi l'article Pro "Contrat Gaz Pro"
   (fournisseur-gaz-professionnel-comparatif-choix, publie par ce meme
   run a 13:15:08Z) semble manquer son mini-formulaire inline -- lit le
   contenu BRUT stocke (?context=edit, contourne le cache) pour mesurer
   le nombre de mots reel de .entry-content (approxime par le texte brut
   du champ content.rendu/raw) et le compare au seuil habituel
   d'insertion periodique (~230-400 mots, demarrer() dans
   cme-cta-progressifs.php) : si l'article est trop court, l'absence du
   formulaire est un comportement NORMAL du mu-plugin (jamais insere
   avant le 1er seuil), pas un bug.

Lecture seule integrale -- aucune ecriture.
"""
import re
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import WP_CONFIG
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

try:
    import requests
except ImportError:
    sys.exit("❌ requests manquant")

if not WP_CONFIG.get("app_password"):
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")

WP_URL = WP_CONFIG["url"]
AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])

# Quelques articles publiés par le run du 03/12/2026 (13:xx UTC), à inspecter
# pour le volet 1.
SLUGS_RUN_DU_JOUR = [
    "installation-bouteille-gaz-etapes-securite",
    "comprendre-facture-gaz-detail-ligne-par-ligne",
    "maprimerenov-delai-obtention",
    "resilier-contrat-electricite-droits-delais",
]

# L'article signalé par l'opérateur, volet 2.
SLUG_PRO_SIGNALE = "fournisseur-gaz-professionnel-comparatif-choix"


def get_post_par_slug(slug):
    r = requests.get(
        f"{WP_URL}/wp-json/wp/v2/posts",
        params={"slug": slug, "context": "edit"},
        auth=AUTH,
        timeout=20,
    )
    if r.status_code != 200:
        print(f"  ❌ HTTP {r.status_code} pour slug={slug}")
        return None
    data = r.json()
    if not data:
        print(f"  ❌ Aucun post trouve pour slug={slug}")
        return None
    return data[0]


def compter_mots_html(html):
    texte = re.sub(r"<[^>]+>", " ", html or "")
    texte = re.sub(r"&[a-zA-Z#0-9]+;", " ", texte)
    mots = [m for m in texte.split() if m.strip()]
    return len(mots)


def main():
    print("=" * 70)
    print("VOLET 1 — style 'grande marque' sur le run du 03/12/2026")
    print("=" * 70)
    for slug in SLUGS_RUN_DU_JOUR:
        post = get_post_par_slug(slug)
        if not post:
            continue
        meta = post.get("meta") or {}
        titre_h1 = (post.get("title") or {}).get("raw") or (post.get("title") or {}).get("rendered")
        rm_titre = meta.get("rank_math_title")
        rm_meta = meta.get("rank_math_description")
        print(f"\n[{slug}]")
        print(f"  H1          : {titre_h1!r}")
        print(f"  RM titre    : {rm_titre!r}  ({len(rm_titre or '')} car.)")
        print(f"  RM meta     : {rm_meta!r}  ({len(rm_meta or '')} car.)")

    print("\n" + "=" * 70)
    print("VOLET 2 — article Pro signalé sans mini-formulaire inline")
    print("=" * 70)
    post = get_post_par_slug(SLUG_PRO_SIGNALE)
    if post:
        content_raw = (post.get("content") or {}).get("raw") or (post.get("content") or {}).get("rendered") or ""
        nb_mots = compter_mots_html(content_raw)
        meta = post.get("meta") or {}
        print(f"\npost_id      : {post.get('id')}")
        print(f"slug         : {post.get('slug')}")
        print(f"date         : {post.get('date')}")
        print(f"categories   : {post.get('categories')}")
        print(f"nb mots      : {nb_mots}")
        print(f"meta _cme_cta_promesse : {meta.get('_cme_cta_promesse')!r}")
        # Vérifie si le mot "cme-cta" ou un indice du mécanisme JS apparaît
        # dans le contenu stocké lui-même (ne devrait jamais être le cas —
        # le formulaire est injecté côté client par le mu-plugin, pas écrit
        # dans post_content).
        print(f"\n--- 400 premiers caractères du contenu stocké ---")
        print(content_raw[:400])
    else:
        print("Impossible de lire l'article signalé.")


if __name__ == "__main__":
    main()
