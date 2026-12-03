"""
CME — Genere les liens d'edition wp-admin DIRECTS pour les 15 pages
listees par generer_recommandations_ctr_convertisseurs.py (03/12/2026),
sur demande explicite de l'operateur ("tu me genere les liens complet
pour que je puisse faire les changement directement").

Lecture seule, aucune ecriture. 1er essai (commit precedent) resolvait le
post_id via 02_cleaned.wp_url_mapping -- insuffisant en pratique (table
rafraichie par rafraichir_wp_url_mapping(), snapshot qui peut dater :
seulement 3 des 15 URLs resolues au 1er run reel). Corrige : resolution
DIRECTE en LIVE via l'API REST WordPress publique (`?slug=...`, lecture
seule, aucune authentification necessaire pour un article publie) --
plus fiable, pas de snapshot a jour a esperer.

Construit, pour chaque URL resolue, le lien d'edition RankMath direct :
wp-admin/post.php?post={id}&action=edit#rank-math-meta-box -- ouvre
l'article en edition ET scrolle directement sur la meta-box RankMath
(titre SEO / meta description), pas seulement l'editeur Gutenberg
generique.

USAGE :
  python3 lister_liens_edition_recommandations_ctr.py
"""
import sys

try:
    import requests
except ImportError:
    sys.exit("❌ requests manquant")

WP_URL = "https://www.comprendre-mon-energie.fr"

# Les 15 URLs du run du 03/12/2026 (scripts-maintenance/logs/20261203-120136-
# generer_recommandations_ctr_convertisseurs.log), dans l'ordre d'affichage
# de ce log (classees par clics manques estimes decroissants).
URLS_ORDRE = [
    f"{WP_URL}/electricite/facture-electricite/justificatif-de-domicile/",
    f"{WP_URL}/electricite/contrat-electricite/resilition-contrat-electricite-delais-legaux/",
    f"{WP_URL}/electricite/facture-electricite/estimation-facture-electricite-simuler-consommation/",
    f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-eligibilite-2026-qui-peut-recevoir/",
    f"{WP_URL}/electricite/facture-electricite/tarif-social-electricite-conditions-demande/",
    f"{WP_URL}/electricite/contrat-electricite/types-contrats-electricite-conditions/",
    f"{WP_URL}/electricite/facture-electricite/cheques-energie-electricite-obtenir-utiliser/",
    f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-montant-conditions-beneficiaires/",
    f"{WP_URL}/electricite/contrat-electricite/duree-conditions-legales-contrat-electricite/",
    f"{WP_URL}/electricite/facture-electricite/tarif-electricite-comprendre-calcul-prix/",
    f"{WP_URL}/electricite/facture-electricite/cout-tarif-electricite-facteurs/",
    f"{WP_URL}/electricite/facture-electricite/comparer-fournisseurs-electricite-tarifs/",
    f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-vs-maprimerenov-lequel-choisir/",
    f"{WP_URL}/electricite/facture-electricite/tarifs-facture-electricite-explication/",
    f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-eligibilite-conditions-1001/",
]


def slug_depuis_url(url):
    """Dernier segment de chemin non vide -- meme convention que le reste
    du projet (ex. to_slug()/verification de collision de slug)."""
    segments = [s for s in url.replace(WP_URL, "").split("/") if s]
    return segments[-1] if segments else ""


def resoudre_post_id(slug):
    """Lecture seule, API REST publique -- aucune authentification
    necessaire pour un article deja publie."""
    try:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts",
            params={"slug": slug, "_fields": "id,link"},
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        return None, f"erreur requete : {e}"
    if not data:
        return None, "aucun article avec ce slug (API REST publique)"
    return data[0]["id"], None


def main():
    print("=" * 100)
    print("LIENS D'EDITION DIRECTS — 15 pages, recommandations CTR du 03/12/2026")
    print("=" * 100)
    print("Resolution EN LIVE via l'API REST WordPress publique (par slug) -- "
          "pas de snapshot BigQuery a esperer a jour.")
    print("Clique sur le lien wp-admin pour ouvrir l'article en edition, scroll "
          "automatique sur la meta-box RankMath (Titre SEO / Meta description).\n")

    manquants = []
    for i, url in enumerate(URLS_ORDRE, start=1):
        slug = slug_depuis_url(url)
        pid, erreur = resoudre_post_id(slug)
        print(f"#{i} — {url}")
        if pid:
            lien_edit = f"{WP_URL}/wp-admin/post.php?post={int(pid)}&action=edit#rank-math-meta-box"
            print(f"   Edition  : {lien_edit}")
        else:
            print(f"   ⚠️ post_id introuvable ({erreur}) -- editer via la recherche wp-admin")
            manquants.append(url)
        print()

    if manquants:
        print(f"⚠️ {len(manquants)} URL(s) sans post_id resolu -- a rechercher "
              f"manuellement dans wp-admin → Articles.")
    print("LECTURE SEULE : aucune ecriture WordPress ni BigQuery.")


if __name__ == "__main__":
    main()
