"""
CME — Correctif ponctuel (03/12/2026) : post_id=15200 ("Marché de gros du
gaz naturel : prix entreprise", campagne publier_articles_pro_vides_0312.py)
a ete categorise sous une categorie DOUBLON (id=81, slug
"marche-de-gros-gaz", cree automatiquement par get_ou_creer_categorie()
dans pipeline.py) au lieu de la vraie categorie "Marche de Gros Gaz"
(id=75, slug "marche-gros-gaz", creee le 01/12/2026 par
creer_sous_silos_pro.py) -- root cause confirmee (diagnostiquer_categorie_81_marche_gros_gaz.py) :
to_slug("Marché de Gros Gaz") = "marche-de-gros-gaz" (garde "de"), alors
que le slug REEL choisi a la main dans creer_sous_silos_pro.py est
"marche-gros-gaz" (sans "de") -- aucune correspondance, nouvelle categorie
creee silencieusement, meme famille de piege que documente le 12/11/2026
pour les categories "Aide Energetique" crees manuellement (le slug reel
WordPress d'un nom choisi a la main ne correspond pas forcement a
to_slug()).

Corrige :
1. PATCH post 15200 -> categories=[75] (la bonne categorie). L'URL de
   l'article change en consequence (WordPress recalcule le permalien
   selon la nouvelle categorie) : de
   .../gaz/marche-de-gros-gaz/marche-gros-gaz-naturel-prix-entreprise/
   vers .../gaz/marche-gros-gaz/marche-gros-gaz-naturel-prix-entreprise/
2. Supprime la categorie doublon 81 (DELETE, uniquement si son count est
   bien retombe a 0 apres l'etape 1 -- verification programmatique avant
   suppression, jamais suppose).

Dry-run par defaut, --apply pour executer reellement -- meme convention
que tout script d'ecriture de ce projet.

USAGE :
  python3 fix_categorie_doublon_marche_gros_gaz_0312.py           # dry-run
  python3 fix_categorie_doublon_marche_gros_gaz_0312.py --apply   # corrige reellement
"""
import sys
import os

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")

AUTH = (WP_USERNAME, WP_APP_PASSWORD)

POST_ID = 15200
CATEGORIE_DOUBLON_ID = 81
CATEGORIE_CORRECTE_ID = 75


def main():
    apply_mode = "--apply" in sys.argv

    r = requests.get(f"{WP_URL}/wp-json/wp/v2/posts/{POST_ID}", timeout=15)
    if r.status_code != 200:
        sys.exit(f"❌ HTTP {r.status_code} lecture post {POST_ID} : {r.text[:300]}")
    post = r.json()
    print(f"Post {POST_ID} : categories actuelles = {post.get('categories')} | link = {post.get('link')}")

    if post.get("categories") != [CATEGORIE_DOUBLON_ID]:
        print(f"⚠️ Le post n'a pas la categorie doublon attendue ({CATEGORIE_DOUBLON_ID}) -- "
              "verification manuelle requise, aucune action effectuee.")
        return

    if not apply_mode:
        print(f"\n[DRY-RUN] Deplacerait le post {POST_ID} vers la categorie {CATEGORIE_CORRECTE_ID}, "
              f"puis supprimerait la categorie doublon {CATEGORIE_DOUBLON_ID} (si count=0 apres coup).")
        print("Relancer avec --apply pour executer reellement.")
        return

    r2 = requests.post(
        f"{WP_URL}/wp-json/wp/v2/posts/{POST_ID}",
        auth=AUTH,
        json={"categories": [CATEGORIE_CORRECTE_ID]},
        timeout=20,
    )
    if r2.status_code != 200:
        sys.exit(f"❌ Echec PATCH categorie : HTTP {r2.status_code} : {r2.text[:300]}")
    nouveau = r2.json()
    print(f"✅ Post {POST_ID} deplace -- categories={nouveau.get('categories')} | nouveau link={nouveau.get('link')}")

    r3 = requests.get(f"{WP_URL}/wp-json/wp/v2/categories/{CATEGORIE_DOUBLON_ID}", timeout=15)
    if r3.status_code != 200:
        sys.exit(f"❌ Echec relecture categorie doublon : HTTP {r3.status_code} : {r3.text[:300]}")
    count_doublon = r3.json().get("count")
    print(f"Categorie doublon {CATEGORIE_DOUBLON_ID} -- count apres deplacement = {count_doublon}")

    if count_doublon != 0:
        print("⚠️ La categorie doublon n'est pas vide -- suppression annulee par securite "
              "(verification manuelle requise).")
        return

    r4 = requests.delete(
        f"{WP_URL}/wp-json/wp/v2/categories/{CATEGORIE_DOUBLON_ID}",
        auth=AUTH,
        params={"force": "true"},
        timeout=20,
    )
    if r4.status_code != 200:
        sys.exit(f"❌ Echec suppression categorie doublon : HTTP {r4.status_code} : {r4.text[:300]}")
    print(f"✅ Categorie doublon {CATEGORIE_DOUBLON_ID} supprimee.")


if __name__ == "__main__":
    main()
