"""
CME — Corrige le <ul> jamais fermé dans l'article Pro
"fournisseur-gaz-professionnel-comparatif-choix" (post_id=15055), root
cause confirmée le 03/12/2026 de l'absence de mini-formulaire inline sur
cet article (cas ISOLÉ : 1/20 articles du run du jour, voir
verifier_balises_ul_non_fermees_run_0312.py -- pas un bug systémique du
pipeline, un aléa de génération sur cet article précis).

Diagnostic complet (inspecter_ul_geant_article_pro_0312.py) :
- 17 '<ul' ouvrants pour 16 '</ul>' fermants dans le HTML stocké.
- Le <ul> ouvert juste après "...se répartissent en deux catégories :"
  contient exactement 2 <li> directs (Fournisseurs traditionnels /
  Fournisseurs alternatifs) -- cohérent avec "deux catégories" annoncé
  juste avant par le texte lui-même.
- Faute de fermeture, ce <ul> engloutit TOUT le reste de l'article (6
  sections <h2>, 2 schémas <figure>, 50 <p>, 15 sous-listes <ul>) jusqu'à
  la fin du contenu -- cassant la détection des enfants top-level de
  .entry-content dont dépend cme-cta-progressifs.php (demarrer()) pour
  poser le mini-formulaire inline.

Correctif : insère la balise fermante manquante "</ul>" juste avant le
<h2> suivant ("Critères essentiels pour choisir votre fournisseur gaz
pro"), qui est la frontière réelle de la liste (2 <li>, pas plus, avant
ce <h2>). Recherche par SOUS-CHAÎNE exacte copiée du contenu réel (pas de
position par index de caractère, plus robuste) -- échoue explicitement
si la sous-chaîne n'est pas trouvée EXACTEMENT une fois, plutôt que de
deviner.

Dry-run par défaut, --apply pour écrire -- même convention que tout
script d'écriture de ce projet.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
from pipeline import WP_CONFIG
import requests

WP_URL = WP_CONFIG["url"]
AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])
POST_ID = 15055

# Charnière exacte où la balise fermante manque : juste avant le <h2> de
# la section suivante. Copié du HTML réel (voir le diagnostic du jour).
CHARNIERE = "<h2>Critères essentiels pour choisir votre fournisseur gaz pro</h2>"


def main():
    apply_mode = "--apply" in sys.argv
    print(f"Mode : {'ECRITURE REELLE (--apply)' if apply_mode else 'dry-run (lecture seule)'}")

    r = requests.get(
        f"{WP_URL}/wp-json/wp/v2/posts/{POST_ID}",
        params={"context": "edit"},
        auth=AUTH,
        timeout=20,
    )
    if r.status_code != 200:
        sys.exit(f"❌ Lecture impossible : HTTP {r.status_code}")
    post = r.json()
    content = (post.get("content") or {}).get("raw") or ""

    nb_ul_o_avant = content.count("<ul>") + content.count("<ul ")
    nb_ul_f_avant = content.count("</ul>")
    print(f"Avant correctif : <ul> ouvrants={nb_ul_o_avant}, </ul> fermants={nb_ul_f_avant}")

    occurrences = content.count(CHARNIERE)
    if occurrences != 1:
        sys.exit(f"❌ Charnière trouvée {occurrences} fois (attendu exactement 1) -- abandon, pas de devinette.")

    nouveau_content = content.replace(CHARNIERE, "</ul>\n" + CHARNIERE, 1)

    nb_ul_o_apres = nouveau_content.count("<ul>") + nouveau_content.count("<ul ")
    nb_ul_f_apres = nouveau_content.count("</ul>")
    print(f"Après correctif  : <ul> ouvrants={nb_ul_o_apres}, </ul> fermants={nb_ul_f_apres}")
    if nb_ul_o_apres != nb_ul_f_apres:
        sys.exit("❌ Toujours déséquilibré après le correctif -- abandon, ne jamais écrire un résultat encore cassé.")

    print("\n--- Extrait autour du point d'insertion (200 car.) ---")
    idx = nouveau_content.find(CHARNIERE)
    print(nouveau_content[max(0, idx - 150):idx + 50])

    if not apply_mode:
        print("\nDry-run terminé -- relancer avec --apply pour écrire réellement.")
        return

    resp = requests.post(
        f"{WP_URL}/wp-json/wp/v2/posts/{POST_ID}",
        json={"content": nouveau_content},
        auth=AUTH,
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    if resp.status_code != 200:
        sys.exit(f"❌ HTTP {resp.status_code} : {resp.text[:300]}")

    # Relit pour confirmer l'écriture réelle (pas seulement un HTTP 200).
    r2 = requests.get(
        f"{WP_URL}/wp-json/wp/v2/posts/{POST_ID}",
        params={"context": "edit"},
        auth=AUTH,
        timeout=20,
    )
    content_relu = (r2.json().get("content") or {}).get("raw") or ""
    nb_o = content_relu.count("<ul>") + content_relu.count("<ul ")
    nb_f = content_relu.count("</ul>")
    if nb_o == nb_f and "</ul>\n" + CHARNIERE in content_relu:
        print(f"\n✅ Écrit et confirmé par relecture : <ul> {nb_o}/{nb_f} (équilibré).")
    else:
        print(f"\n⚠️ HTTP 200 mais relecture non concluante : <ul> {nb_o}/{nb_f}")


if __name__ == "__main__":
    main()
