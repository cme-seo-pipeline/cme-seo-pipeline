"""
CME — Complement au diagnostic diagnostiquer_22_urls_404_0212.py (02/12/2026).

Celui-ci a confirme 21/22 URLs sans aucune trace (comme les lots du 25/11),
MAIS a aussi trouve 2 VRAIS liens internes casses (contrairement aux lots
precedents, 100% externes) :
  - /coupure-delectricite-guide-et-solutions/ lie depuis
    /electricite/compteur/compteur-linky/
  - /engie/ lie depuis
    /electricite/contrat-electricite/attestation-de-contrat-delectricite/

Ce script cherche, par recherche publique WordPress (API /wp/v2/posts
?search=...) et par categories, les meilleures cibles de redirection 301
pour les cas les moins evidents du lot de 22 :
  - aides-de-letat-thermostats-connectes (proche de "aide-etat-thermostat-connecte"
    deja repere le 26/11/2026 dans la liste d'exclusion du sitemap)
  - maprime-renov (categorie, probable typo de "maprimerenov")
  - coupure-delectricite-guide-et-solutions (vrai lien interne casse, pas de
    cible evidente connue)
  - engie (vrai lien interne casse, pas de cible evidente connue -- jamais
    de page dediee a un fournisseur specifique sur ce site, voir "ohm-energie"
    le 25/11)
  - production-eolienne, demenagement-electricite-mise-en-service (aucune
    trace du tout, cible par proximite thematique)

LECTURE SEULE -- API publique WordPress, pas d'authentification necessaire.
"""
import requests

WP_URL = "https://www.comprendre-mon-energie.fr"
TIMEOUT = 20


def rechercher(mot_cle, per_page=8):
    try:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts",
            params={"search": mot_cle, "per_page": per_page, "_fields": "id,link,title"},
            timeout=TIMEOUT,
        )
        if r.status_code == 200:
            return r.json()
        print(f"    ⚠️ HTTP {r.status_code} pour la recherche {mot_cle!r}")
    except Exception as e:
        print(f"    ⚠️ erreur recherche {mot_cle!r} : {e}")
    return []


def categorie(slug):
    try:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/categories",
            params={"slug": slug, "_fields": "id,name,slug,link,count"},
            timeout=TIMEOUT,
        )
        if r.status_code == 200 and r.json():
            return r.json()[0]
    except Exception as e:
        print(f"    ⚠️ erreur categorie {slug!r} : {e}")
    return None


REQUETES = [
    "thermostat connecté aide",
    "coupure électricité",
    "panne électricité que faire",
    "Engie fournisseur",
    "éolienne production électricité",
    "déménagement électricité mise en service",
]

CATEGORIES_A_VERIFIER = ["maprimerenov", "maprime-renov", "tva-reduite"]


def main():
    print("=" * 100)
    print("RECHERCHE PUBLIQUE WORDPRESS (/wp/v2/posts?search=...) — candidats de redirection 301")
    print("=" * 100)
    for q in REQUETES:
        print(f"\n### recherche : {q!r}")
        resultats = rechercher(q)
        if not resultats:
            print("    aucun resultat")
        for p in resultats:
            titre = p.get("title", {}).get("rendered", "")
            print(f"    - {p.get('link')}  |  {titre}")

    print("\n" + "=" * 100)
    print("VERIFICATION DE CATEGORIES (slug exact, count d'articles)")
    print("=" * 100)
    for slug in CATEGORIES_A_VERIFIER:
        c = categorie(slug)
        if c:
            print(f"    slug={slug!r} -> TROUVEE : id={c['id']}, name={c['name']!r}, "
                  f"link={c['link']!r}, count={c['count']}")
        else:
            print(f"    slug={slug!r} -> AUCUNE categorie avec ce slug exact")


if __name__ == "__main__":
    main()
