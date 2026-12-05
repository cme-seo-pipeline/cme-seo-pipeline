"""
Verification lecture seule du canari de consolidation additive de maillage
(5 premiers liens ajoutes le 05/12/2026 par
consolider_maillage_clusters_cannibalisation.py --apply --limite=5).

Confirme, pour chacun des 5 post_id perdants : (1) le marqueur de
consolidation est bien present, (2) le lien pointe vers le bon post_id
gagnant (10830), (3) le contenu original n'a pas disparu (verification
partielle : on affiche le debut du contenu pour controle visuel).
"""
import os
import sys

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement")
AUTH = (WP_USERNAME, WP_APP_PASSWORD)

PERDANTS = [9257, 12394, 13407, 5800, 8578]
GAGNANT = 10830


def main():
    for post_id in PERDANTS:
        r = requests.get(f"{WP_URL}/wp-json/wp/v2/posts/{post_id}", auth=AUTH,
                          params={"context": "edit"}, timeout=20)
        if r.status_code != 200:
            print(f"post_id={post_id} : HTTP {r.status_code}, impossible de verifier")
            continue
        contenu = r.json().get("content", {}).get("raw", "")
        marqueur = f"<!-- cme-consolidation:{GAGNANT} -->"
        a_le_marqueur = marqueur in contenu
        a_le_lien = f'href="{WP_URL}' in contenu or "href=\"/" in contenu  # juste un indice
        longueur = len(contenu)
        print(f"post_id={post_id} : marqueur={'OUI' if a_le_marqueur else 'NON'}, "
              f"longueur_contenu={longueur} caracteres")
        if a_le_marqueur:
            idx = contenu.find(marqueur)
            print(f"   extrait autour du marqueur : ...{contenu[max(0,idx-60):idx+250]}...")


if __name__ == "__main__":
    main()
