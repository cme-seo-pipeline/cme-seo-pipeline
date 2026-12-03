"""
CME — Lecture seule : suite directe du diagnostic du 03/12/2026 sur
l'article Pro "fournisseur-gaz-professionnel-comparatif-choix"
(post_id=15055) sans mini-formulaire inline -- root cause confirmee : UN
SEUL <ul> jamais ferme (17 '<ul' ouvrants pour 16 '</ul>' fermants dans le
HTML stocke), qui avale silencieusement 6 sections H2 + 2 schemas + 50
paragraphes + 15 sous-listes dans un unique bloc top-level de
.entry-content -- cassant la logique de pose du mini-formulaire
(cme-cta-progressifs.php, demarrer()), qui ne scanne que les enfants
TOP-LEVEL de .entry-content.

Ce script verifie si c'est un cas ISOLE ou SYSTEMIQUE : compte les '<ul'
ouvrants vs '</ul>' fermants (et pareil pour <ol>, meme famille de bug
possible) sur les 20 articles publies par le run quotidien du 03/12/2026
(meme liste que le log du run 47109926930), en lisant le contenu BRUT
stocke (?context=edit) de chacun via l'API REST live.

Lecture seule integrale -- aucune ecriture.
"""
import sys
import os
import re

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
from pipeline import WP_CONFIG
import requests

WP_URL = WP_CONFIG["url"]
AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])

SLUGS_DU_JOUR = [
    "installation-bouteille-gaz-etapes-securite",
    "thermostat-chauffage-gaz-reglages-economies",
    "releve-compteur-gaz-professionnel",
    "renegocier-contrat-gaz-etapes-delais",
    "fournisseur-gaz-professionnel-comparatif-choix",
    "comprendre-facture-gaz-detail-ligne-par-ligne",
    "changer-fournisseur-gaz-professionnel",
    "comment-utiliser-cheque-energie-fournisseur-1203",
    "maprimerenov-delai-obtention",
    "batterie-solaire-prix-budget-2026",
    "fonctionnement-chauffe-eau-solaire-1203",
    "kit-solaire-prix-budget",
    "radiateur-electrique-fonctionnement-types",
    "offres-electricite-residentiel-comparaison",
    "compteur-linky-fonctionnement-avantages",
    "linky-professionnel-fonctionnement-avantages",
    "resilier-contrat-electricite-droits-delais",
    "resilition-contrat-electricite-pro-procedure-delais",
    "heures-creuses-tarif-electrique-economies",
    "offres-electricite-pro-fonctionnement-tarifs",
]


def main():
    print(f"{len(SLUGS_DU_JOUR)} articles du run du 03/12/2026 a verifier.\n")
    suspects = []
    for slug in SLUGS_DU_JOUR:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts",
            params={"slug": slug, "context": "edit"},
            auth=AUTH,
            timeout=20,
        )
        if r.status_code != 200 or not r.json():
            print(f"  ⚠️ {slug} : introuvable (HTTP {r.status_code})")
            continue
        post = r.json()[0]
        content = (post.get("content") or {}).get("raw") or ""
        nb_ul_o = len(re.findall(r"<ul[\s>]", content))
        nb_ul_f = content.count("</ul>")
        nb_ol_o = len(re.findall(r"<ol[\s>]", content))
        nb_ol_f = content.count("</ol>")
        ok = (nb_ul_o == nb_ul_f) and (nb_ol_o == nb_ol_f)
        marque = "✅" if ok else "❌ DESEQUILIBRE"
        print(f"  {marque}  post_id={post.get('id'):6d}  <ul>:{nb_ul_o}/{nb_ul_f}  <ol>:{nb_ol_o}/{nb_ol_f}  {slug}")
        if not ok:
            suspects.append((post.get("id"), slug, nb_ul_o, nb_ul_f, nb_ol_o, nb_ol_f))

    print(f"\n{'='*70}")
    if suspects:
        print(f"⚠️ {len(suspects)} article(s) sur {len(SLUGS_DU_JOUR)} avec un déséquilibre <ul>/<ol> :")
        for s in suspects:
            print(f"   post_id={s[0]}  {s[1]}  <ul>:{s[2]}/{s[3]}  <ol>:{s[4]}/{s[5]}")
    else:
        print("✅ Aucun autre article du run du jour n'a de déséquilibre <ul>/<ol>.")
        print("   (le cas post_id=15055 reste, pour l'instant, isolé sur cet échantillon)")


if __name__ == "__main__":
    main()
