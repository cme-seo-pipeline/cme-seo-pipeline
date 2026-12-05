"""
CME — Genere les liens d'edition wp-admin DIRECTS pour les 15 pages
listees par generer_recommandations_ctr_convertisseurs.py --sous-silo=
bouteilles,maprimerenov (05/12/2026) -- extension du chantier CTR du
03/12/2026 aux 2 sous-silos "autorite" les plus gros (Gaz/Bouteilles,
Aide Energetique/MaPrimeRenov'), decidee par l'operateur le 05/12/2026.

Lecture seule, aucune ecriture. Meme pattern exact que
lister_liens_edition_recommandations_ctr.py (03/12/2026) : resolution du
post_id EN LIVE via l'API REST WordPress publique (`?slug=...`, lecture
seule, aucune authentification necessaire pour un article publie) --
jamais via 02_cleaned.wp_url_mapping (snapshot qui peut dater, confirme
insuffisant lors du 1er essai du 03/12 : seulement 3/15 URLs resolues).

⚠️ AVERTISSEMENT CANNIBALISATION, A LIRE AVANT D'APPLIQUER QUOI QUE CE
SOIT (voir CLAUDE.md -- meme famille de probleme que "Contrat Gaz /
Facture Gaz : cannibalisation editoriale massive", 03/12/2026) :
plusieurs des 15 pages ci-dessous sont des QUASI-DOUBLONS entre elles
-- generer_recommandations_ctr_convertisseurs.py traite chaque page
isolement, donc 2 pages quasi-identiques recoivent des titres/meta
quasi-identiques (ex. #8 et #15 : les 2 recommandations sont LE MEME
titre "MaPrimeRénov vs autres aides : comparatif complet"). Appliquer un
nouveau titre a CHACUNE des pages d'un meme cluster ne resout pas la
cannibalisation : ca ameliore le CTR individuel en theorie, mais les
pages continuent de se disputer le meme mot-cle. Avant application,
pour chaque cluster liste ci-dessous, l'operateur devrait d'abord
choisir UNE page "gagnante" (ou traiter le cluster comme son propre
chantier de fusion, comme propose le 03/12 pour Gaz/Contrat-Facture)
plutot que d'appliquer la recommandation telle quelle sur toutes les
pages du cluster.

Clusters reperes dans ce lot de 15 (meme famille que
analyser_duplication_editoriale.py, 20/10/2026) :
  - #8 et #15 (MaPrimeRénov' vs autres aides, comparatif) : TITRE
    RECOMMANDE IDENTIQUE pour les 2 pages.
  - #4, #5, #6, #9, #10 (MaPrimeRénov' "comment ca marche"/"demarches"/
    "fonctionnement"/"delais") : 5 pages tres proches sur le meme sujet
    general, titres recommandes qui se chevauchent fortement (#5 et #10
    quasi identiques : "MaPrimeRénov : fonctionnement et conditions").
  - #1 et #2 (Bouteilles, prix 2026) : 2 URLs quasi-identiques
    (`-1015-2` vs sans suffixe), deja un cluster de duplication connu
    (voir CLAUDE.md, cluster 18 de l'analyse du 20/10/2026).

USAGE :
  python3 lister_liens_edition_ctr_bouteilles_maprimerenov_0512.py
"""
import sys

try:
    import requests
except ImportError:
    sys.exit("❌ requests manquant")

WP_URL = "https://www.comprendre-mon-energie.fr"

# Les 15 URLs du run du 05/12/2026
# (scripts-maintenance/logs/<horodatage>-generer_recommandations_ctr_convertisseurs.log,
# --sous-silo=bouteilles,maprimerenov), dans l'ordre d'affichage de ce
# log (classees par clics manques estimes decroissants).
URLS_ORDRE = [
    f"{WP_URL}/gaz/bouteilles/prix-bouteille-gaz-2026-tarifs-1015-2/",
    f"{WP_URL}/gaz/bouteilles/prix-bouteille-gaz-2026-tarifs/",
    f"{WP_URL}/aide-energetique/maprimerenov/maprimerenov-travaux-eligibles-non-eligibles/",
    f"{WP_URL}/aide-energetique/maprimerenov/maprimerenov-demarches-obtention-guide/",
    f"{WP_URL}/aide-energetique/maprimerenov/comment-fonctionne-maprimerenov-1018/",
    f"{WP_URL}/aide-energetique/maprimerenov/maprimerenov-fonctionnement-systeme-complet/",
    f"{WP_URL}/gaz/bouteilles/recharge-bouteille-gaz-guide-tarifs/",
    f"{WP_URL}/aide-energetique/maprimerenov/maprimerenov-vs-autres-aides-comparatif-1020/",
    f"{WP_URL}/aide-energetique/maprimerenov/maprimerenov-delais-versement-statut/",
    f"{WP_URL}/aide-energetique/maprimerenov/comment-fonctionne-maprimerenov-dossier/",
    f"{WP_URL}/aide-energetique/maprimerenov/maprimerenov-montants-revenus-regions/",
    f"{WP_URL}/gaz/bouteilles/prix-bouteille-de-gaz-tarifs-1002/",
    f"{WP_URL}/gaz/bouteilles/bouteille-gaz-butane-vs-propane/",
    f"{WP_URL}/aide-energetique/maprimerenov/conditions-eligibilite-maprimerenov-montants/",
    f"{WP_URL}/aide-energetique/maprimerenov/maprimerenov-vs-autres-aides-comparatif-1023/",
]


def slug_depuis_url(url):
    segments = [s for s in url.replace(WP_URL, "").split("/") if s]
    return segments[-1] if segments else ""


def resoudre_post_id(slug):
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
    print("LIENS D'EDITION DIRECTS — 15 pages, recommandations CTR du 05/12/2026 "
          "(Bouteilles + MaPrimeRénov')")
    print("=" * 100)
    print("⚠️ Voir l'avertissement de cannibalisation en tete de ce fichier avant "
          "d'appliquer les recommandations sur tout un cluster de pages proches.\n")
    print("Resolution EN LIVE via l'API REST WordPress publique (par slug).")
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
