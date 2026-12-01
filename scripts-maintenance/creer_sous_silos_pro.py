"""
CME — Creation des sous-silos "pro" (Gaz + Electricite), chantier B2B du
01/12/2026.

ECRITURE — contrairement a la plupart des scripts de ce repertoire. Cree
10 nouvelles categories WordPress (5 par silo), toutes enfants DIRECTS des
silos parents existants ("1. Gaz" id=45, "5. Electricite" id=46) — PAS de
nouveau silo top-level ("Gaz Pro"/"Electricite Pro") : decision explicite
de l'operateur du 01/12/2026 de rester dans les silos existants plutot que
de creer une nouvelle arborescence parallele (meilleure concentration de
l'autorite SEO sur "Gaz"/"Electricite", coherent avec le fait qu'aucune
extension anterieure de ce projet n'a jamais cree de nouveau silo
top-level — toujours des sous-silos). Voir CLAUDE.md pour le detail de
cette decision.

Convention de nommage retenue : suffixe "-pro" pour les 4 sous-silos qui
reprennent un theme grand public existant (Contrat/Facture/Compteur/
Fournisseur) sous un angle professionnel ; pas de suffixe pour le 5e
sous-silo par silo, purement B2B, sans equivalent grand public (Marche de
Gros Gaz / Multi-sites Electricite).

Dry-run par defaut (affiche ce qui serait cree, aucun appel POST),
--apply pour ecrire reellement. Idempotent : verifie a la fois (a) une
categorie de meme slug DEJA sous le MEME parent (ne recree pas), et (b)
une categorie de meme slug sous un AUTRE parent n'importe ou sur le site
(les slugs de categorie WordPress sont uniques globalement, pas seulement
entre freres — une collision ferait silencieusement suffixer le slug
reel, -2, different de celui demande) — bloque et alerte dans ce cas
plutot que de laisser WordPress trancher en silence.

N'enregistre AUCUNE modification de pipeline.py / QUOTAS_SOUS_SILO —
demande explicite de l'operateur de ne pas encore industrialiser dans le
run quotidien (qui reste par ailleurs en pause depuis le 23/11/2026).

USAGE :
  python3 creer_sous_silos_pro.py            # dry-run
  python3 creer_sous_silos_pro.py --apply    # ecriture reelle

Necessite WP_APP_PASSWORD (et WP_USERNAME, optionnel) dans l'environnement.
"""
import argparse
import os
import sys

import requests

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")

AUTH = (WP_USERNAME, WP_APP_PASSWORD)

ID_GAZ = 45
ID_ELECTRICITE = 46

# (parent_id, nom, slug, description)
NOUVELLES_CATEGORIES = [
    (ID_GAZ, "Contrat Gaz Pro", "contrat-gaz-pro",
     "Tout savoir sur les contrats de gaz naturel pour les professionnels : "
     "choix du fournisseur, résiliation, spécificités des offres entreprise."),
    (ID_GAZ, "Facture Gaz Pro", "facture-gaz-pro",
     "Comprendre et optimiser sa facture de gaz professionnelle : lecture, "
     "composantes, leviers de réduction pour une entreprise."),
    (ID_GAZ, "Compteur Gaz Pro", "compteur-gaz-pro",
     "Fonctionnement, relevé et gestion du compteur de gaz pour un local "
     "commercial ou professionnel."),
    (ID_GAZ, "Fournisseur Gaz Pro", "fournisseur-gaz-pro",
     "Choisir et changer de fournisseur de gaz pour une entreprise : "
     "critères, démarches, offres dédiées professionnels."),
    (ID_GAZ, "Marché de Gros Gaz", "marche-gros-gaz",
     "Comprendre le marché de gros du gaz et son impact sur les prix "
     "proposés aux professionnels, par opposition au tarif réglementé."),

    (ID_ELECTRICITE, "Contrat Électricité Pro", "contrat-electricite-pro",
     "Tout savoir sur les contrats d'électricité pour les professionnels : "
     "choix du fournisseur, résiliation, spécificités des offres entreprise."),
    (ID_ELECTRICITE, "Facture Électricité Pro", "facture-electricite-pro",
     "Comprendre et optimiser sa facture d'électricité professionnelle : "
     "lecture, composantes, leviers de réduction pour une entreprise."),
    (ID_ELECTRICITE, "Compteur Électricité Pro", "compteur-electricite-pro",
     "Fonctionnement, relevé et gestion du compteur électrique pour un "
     "local commercial ou professionnel."),
    (ID_ELECTRICITE, "Fournisseur Électricité Pro", "fournisseur-electricite-pro",
     "Choisir et changer de fournisseur d'électricité pour une entreprise : "
     "critères, démarches, offres dédiées professionnels."),
    (ID_ELECTRICITE, "Multi-sites Électricité", "multi-sites-electricite",
     "Gérer plusieurs contrats et compteurs d'électricité sur différents "
     "sites pour une entreprise multi-établissements."),
]


def categories_existantes():
    cats = []
    page = 1
    while True:
        try:
            r = requests.get(
                f"{WP_URL}/wp-json/wp/v2/categories",
                params={"per_page": 100, "page": page, "orderby": "id"},
                auth=AUTH,
                timeout=15,
            )
        except Exception as e:
            sys.exit(f"❌ Erreur réseau page {page} : {e}")
        if r.status_code == 400:
            break
        if r.status_code != 200:
            sys.exit(f"❌ HTTP {r.status_code} page {page} : {r.text[:300]}")
        lot = r.json()
        if not lot:
            break
        cats.extend(lot)
        if len(lot) < 100:
            break
        page += 1
    return cats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    existantes = categories_existantes()
    print(f"ℹ️  {len(existantes)} catégories déjà présentes sur le site\n")

    by_slug_parent = {(c["slug"], c.get("parent", 0)): c for c in existantes}
    by_slug_any = {}
    for c in existantes:
        by_slug_any.setdefault(c["slug"], c)

    print(f"Mode : {'ÉCRITURE (--apply)' if args.apply else 'DRY-RUN'}\n")

    crees, deja_la, bloques, erreurs = 0, 0, 0, 0
    for parent_id, nom, slug, description in NOUVELLES_CATEGORIES:
        cle = (slug, parent_id)
        if cle in by_slug_parent:
            c = by_slug_parent[cle]
            print(f"⏭️  '{nom}' (slug={slug}) déjà existante sous ce parent (id={c['id']}), rien à faire")
            deja_la += 1
            continue

        if slug in by_slug_any:
            conflit = by_slug_any[slug]
            print(
                f"⛔ BLOQUÉ : slug '{slug}' déjà utilisé ailleurs sur le site "
                f"(catégorie id={conflit['id']}, parent={conflit.get('parent', 0)}, "
                f"nom='{conflit['name']}') — collision de slug WordPress globale, "
                f"création sautée pour éviter un slug auto-suffixé inattendu (-2)."
            )
            bloques += 1
            continue

        if not args.apply:
            print(f"➕ [dry-run] créerait '{nom}' (slug={slug}, parent={parent_id})")
            crees += 1
            continue

        try:
            r = requests.post(
                f"{WP_URL}/wp-json/wp/v2/categories",
                auth=AUTH,
                timeout=15,
                json={"name": nom, "slug": slug, "parent": parent_id, "description": description},
            )
        except Exception as e:
            print(f"❌ Erreur réseau création '{nom}' : {e}")
            erreurs += 1
            continue
        if r.status_code not in (200, 201):
            print(f"❌ Échec création '{nom}' : HTTP {r.status_code} : {r.text[:300]}")
            erreurs += 1
            continue
        data = r.json()
        if data.get("slug") != slug:
            print(
                f"⚠️  '{nom}' créée mais avec un slug DIFFÉRENT de celui demandé "
                f"(demandé={slug}, obtenu={data.get('slug')}, id={data['id']}) — "
                f"à vérifier manuellement, WordPress a probablement détecté une "
                f"collision non vue par ce script."
            )
        else:
            print(f"✅ Créée '{nom}' -> id={data['id']}, slug={data['slug']}, parent={data.get('parent')}")
        crees += 1

    print(
        f"\nRésumé : {crees} créée(s)/à créer, {deja_la} déjà existante(s), "
        f"{bloques} bloquée(s) (collision slug), {erreurs} erreur(s)"
    )
    if erreurs or bloques:
        sys.exit(1)


if __name__ == "__main__":
    main()
