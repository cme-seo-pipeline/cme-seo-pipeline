"""
CME — Verifie l'etat reel (nb d'articles publies) des 10 sous-silos Pro
crees le 01/12/2026 (voir CLAUDE.md, "Sous-silos pro B2B"), suite a une
alerte GSC recue par l'operateur le 03/12/2026 au soir sur des sous-silos
Pro sans contenu indexable. Lecture seule -- API REST WordPress publique
(champ `count` de chaque categorie), meme methode que
lister_categories_wp.py (12/11/2026).

USAGE :
  python3 verifier_articles_sous_silos_pro_0312.py
"""
import sys

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"

# Les 10 sous-silos Pro (id WordPress tels que crees par
# creer_sous_silos_pro.py le 01/12/2026) + leur statut au quota quotidien
# au 03/12/2026 (voir CLAUDE.md, "Industrialisation des sous-silos Pro" et
# "Decoupage autorite vs conversion") pour contexte.
SOUS_SILOS_PRO = [
    (71, "contrat-gaz-pro", "Contrat Gaz Pro", "au quota (1/jour)"),
    (72, "facture-gaz-pro", "Facture Gaz Pro", "hors quota"),
    (73, "compteur-gaz-pro", "Compteur Gaz Pro", "au quota (1/jour)"),
    (74, "fournisseur-gaz-pro", "Fournisseur Gaz Pro", "au quota (1/jour)"),
    (75, "marche-gros-gaz", "Marché de Gros Gaz", "hors quota"),
    (76, "contrat-electricite-pro", "Contrat Électricité Pro", "au quota (1/jour)"),
    (77, "facture-electricite-pro", "Facture Électricité Pro", "hors quota"),
    (78, "compteur-electricite-pro", "Compteur Électricité Pro", "au quota (1/jour)"),
    (79, "fournisseur-electricite-pro", "Fournisseur Électricité Pro", "au quota (1/jour)"),
    (80, "multi-sites-electricite", "Multi-sites Électricité", "hors quota"),
]


def main():
    print(f"{'ID':<5} {'Slug':<30} {'Nom':<30} {'Articles':<10} {'Statut quota'}")
    print("-" * 110)
    total_vide = 0
    for cid, slug, nom, statut in SOUS_SILOS_PRO:
        try:
            r = requests.get(f"{WP_URL}/wp-json/wp/v2/categories/{cid}", timeout=15)
        except Exception as e:
            print(f"{cid:<5} {slug:<30} {nom:<30} {'ERREUR':<10} {e}")
            continue
        if r.status_code != 200:
            print(f"{cid:<5} {slug:<30} {nom:<30} {'HTTP ' + str(r.status_code):<10} {statut}")
            continue
        data = r.json()
        count = data.get("count", "?")
        if count == 0:
            total_vide += 1
        print(f"{cid:<5} {slug:<30} {nom:<30} {str(count):<10} {statut}")

    print("-" * 110)
    print(f"{total_vide}/10 sous-silos Pro ont 0 article publie.")


if __name__ == "__main__":
    main()
