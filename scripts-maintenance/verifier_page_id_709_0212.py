"""
CME — Verification ponctuelle (02/12/2026) : le lien casse trouve dans
compteur-linky vers "coupure-delectricite-guide-et-solutions" porte
data-id="709" data-type="page" (balisage Gutenberg/RankMath de suggestion
de lien interne) mais un href en *.com* (pas *.fr*) -- on verifie ce
qu'est reellement la page/le post d'ID WordPress 709, tous statuts, pour
savoir si une vraie page existe derriere cet ID (auquel cas le bon
correctif est de reconstruire le bon lien .fr vers elle) ou si l'ID lui-meme
ne correspond a rien (auquel cas aucune cible reelle n'existe).

LECTURE SEULE. Necessite WP_APP_PASSWORD (+ WP_USERNAME optionnel).
"""
import os
import sys

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
AUTH = (WP_USERNAME, WP_APP_PASSWORD)
TIMEOUT = 20


def main():
    for endpoint in ("pages", "posts"):
        print(f"### /wp/v2/{endpoint}/709 (tous statuts) :")
        try:
            r = requests.get(f"{WP_URL}/wp-json/wp/v2/{endpoint}/709",
                              params={"context": "edit"}, auth=AUTH, timeout=TIMEOUT)
            if r.status_code == 200:
                d = r.json()
                print(f"    TROUVE : id={d.get('id')}, status={d.get('status')!r}, "
                      f"slug={d.get('slug')!r}, link={d.get('link')!r}, "
                      f"titre={d.get('title', {}).get('rendered')!r}")
            else:
                print(f"    HTTP {r.status_code} : {r.text[:200]}")
        except Exception as e:
            print(f"    ERREUR : {e}")


if __name__ == "__main__":
    main()
