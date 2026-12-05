"""
CME — Consolidation du maillage interne sur les clusters de cannibalisation
(chantier "consolidation et optimisation, pas de suppression", 05/12/2026).

Decision explicite de l'operateur : on ne retire ni ne modifie AUCUN lien
existant. On AJOUTE seulement, pour chaque page "perdante" d'un cluster de
quasi-doublons, un lien supplementaire vers la page "gagnante" du cluster --
ca concentre un peu d'autorite/de jus de maillage sur la page qui se classe
deja le mieux, sans toucher a la structure existante du site et sans aucun
risque de 404/perte de backlink (meme principe que
RENFORCEMENT_MAILLAGE_CONVERSION du 03/12/2026, qui ajoute deja un lien de
renforcement en fin d'article sans jamais rien retirer).

Reutilise construire_clusters() de analyse_profonde_cannibalisation_sitewide.py
(meme logique de clustering, validee par 6 iterations reelles) -- jamais de
copie divergente de cette logique delicate.

Regle de choix du "gagnant" par cluster, confirmee par l'operateur :
  1. meilleure position GSC moyenne parmi les membres ayant du trafic reel
     (impressions > 0) ;
  2. a egalite : le plus de clics ;
  3. a egalite : le plus de liens internes deja entrants ;
  4. si AUCUN membre n'a de trafic du tout : le plus de liens entrants,
     puis l'article le plus ancien (repli).

Pour chaque page perdante : ajoute un paragraphe en fin de contenu stocke
(`content.raw`, jamais le rendu public) avec un lien vers la gagnante,
marque par un commentaire HTML `<!-- cme-consolidation:{post_id_gagnant} -->`
pour rendre le script IDEMPOTENT (un re-run ne rajoute jamais le meme lien
deux fois) -- meme discipline que documentee pour les scripts de lot de ce
projet (cf. CLAUDE.md, lecon du 01/12/2026 sur retrofit_promesse_cta_articles.py).

LECTURE SEULE PAR DEFAUT (dry-run). `--apply` pour ecrire reellement.
`--limite=N` pour un canari avant le lot complet. `--jours=`/`--impressions-min=`
transmis a construire_clusters().

Necessite GOOGLE_APPLICATION_CREDENTIALS et WP_APP_PASSWORD (WP_USERNAME
optionnel) dans l'environnement.
"""
import os
import sys

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyse_profonde_cannibalisation_sitewide import construire_clusters, norm_url  # noqa: E402

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
AUTH = (WP_USERNAME, WP_APP_PASSWORD)

MARQUEUR_PREFIXE = "cme-consolidation"


def parse_args():
    jours = 365
    impressions_min = 15
    apply_ = False
    limite = None
    for arg in sys.argv:
        if arg == "--apply":
            apply_ = True
        elif arg.startswith("--jours="):
            jours = int(arg.split("=", 1)[1])
        elif arg.startswith("--impressions-min="):
            impressions_min = int(arg.split("=", 1)[1])
        elif arg.startswith("--limite="):
            limite = int(arg.split("=", 1)[1])
    return jours, impressions_min, apply_, limite


def choisir_gagnant(articles):
    """articles : liste de dicts {post_id, titre, url, impressions, clics,
    position_moyenne, nb_liens_entrants, date_publication}. Retourne
    l'article gagnant selon la regle confirmee par l'operateur."""
    avec_trafic = [a for a in articles if (a.get("impressions") or 0) > 0]
    if avec_trafic:
        def cle(a):
            pos = a["position_moyenne"] if a["position_moyenne"] is not None else 9999
            return (pos, -a.get("clics", 0), -a.get("nb_liens_entrants", 0))
        return sorted(avec_trafic, key=cle)[0]
    # Aucun trafic du tout sur ce cluster : repli sur liens entrants puis anciennete.
    def cle_repli(a):
        date = a.get("date_publication") or "9999-99-99"
        return (-a.get("nb_liens_entrants", 0), date)
    return sorted(articles, key=cle_repli)[0]


def recuperer_contenu(post_id):
    r = requests.get(f"{WP_URL}/wp-json/wp/v2/posts/{post_id}", auth=AUTH,
                      params={"context": "edit"}, timeout=20)
    if r.status_code != 200:
        return None
    data = r.json()
    return data.get("content", {}).get("raw", "")


def lien_deja_present(contenu_html, marqueur):
    return marqueur in (contenu_html or "")


def ajouter_lien_consolidation(contenu_html, url_gagnant, titre_gagnant, post_id_gagnant):
    marqueur = f"<!-- {MARQUEUR_PREFIXE}:{post_id_gagnant} -->"
    bloc = (
        f'{marqueur}\n'
        f'<p>👉 Pour une vue d\'ensemble complète sur ce sujet, '
        f'consultez notre guide dédié : '
        f'<a href="{url_gagnant}">{titre_gagnant}</a></p>'
    )
    # BeautifulSoup juste pour ajouter proprement en fin de contenu, sans
    # toucher a quoi que ce soit d'existant (aucune suppression/modification
    # d'un element deja present).
    soup = BeautifulSoup(contenu_html or "", "html.parser")
    nouveau = BeautifulSoup(bloc, "html.parser")
    for el in list(nouveau.children):
        soup.append(el)
    return str(soup)


def main():
    jours, impressions_min, apply_, limite = parse_args()
    mode = "--apply (ECRITURE REELLE)" if apply_ else "dry-run (lecture seule)"
    print(f"⚙️ Mode : {mode} — fenetre GSC {jours}j, seuil bruit {impressions_min} impressions")
    if limite:
        print(f"⚙️ Limite canari : {limite} ajout(s) maximum")
    print()

    resultat = construire_clusters(jours, impressions_min)
    clusters_urls = resultat["clusters_urls"]
    url_vers_ligne = resultat["url_vers_ligne"]
    col_titre = resultat["col_titre"]
    col_post = resultat["col_post"]
    col_date = resultat["col_date"]
    totaux_par_url = resultat["totaux_par_url"]

    print(f"\n📊 {len(clusters_urls)} cluster(s) a traiter pour la consolidation de maillage.\n")

    # --- Calcul des liens entrants deja existants (meme logique que le
    #     diagnostic -- necessaire pour le tie-break du choix du gagnant).
    print("🔎 Comptage des liens internes deja entrants (pour le choix du gagnant)...")
    from analyse_profonde_cannibalisation_sitewide import (  # noqa: E402
        lister_tous_les_posts, nettoyer_texte, PATTERN_A, WP_DOMAIN,
    )
    from urllib.parse import urljoin, urlparse
    from collections import defaultdict

    posts = lister_tous_les_posts()
    liens_par_cible = defaultdict(int)
    for post in posts:
        contenu = post.get("content", {}).get("raw") or post.get("content", {}).get("rendered", "")
        for match in PATTERN_A.finditer(contenu):
            href_brut = match.group(2)
            url_absolue = urljoin(WP_URL + "/", href_brut)
            if WP_DOMAIN not in urlparse(url_absolue).netloc:
                continue
            cible = norm_url(url_absolue)
            if cible == norm_url(post.get("link", "")):
                continue
            liens_par_cible[cible] += 1
    print(f"   {len(posts)} articles scannes, {len(liens_par_cible)} URL(s) ciblees par au moins un lien\n")

    def fiche(url):
        ligne = url_vers_ligne.get(url)
        totaux = totaux_par_url.get(url, {"impressions": 0, "clics": 0, "position_moyenne": None})
        if ligne is not None:
            return {
                "post_id": ligne[col_post], "titre": ligne[col_titre], "url": url,
                "date_publication": str(ligne[col_date]) if col_date else None,
                "impressions": totaux["impressions"], "clics": totaux["clics"],
                "position_moyenne": totaux["position_moyenne"],
                "nb_liens_entrants": liens_par_cible.get(url, 0),
            }
        return None  # pas dans historique_publications -> on ne peut pas editer son contenu via post_id

    nb_ajoutes = 0
    nb_deja_present = 0
    nb_ignores_sans_post_id = 0
    nb_erreurs = 0

    for i, urls_cluster in enumerate(clusters_urls, 1):
        articles = [fiche(u) for u in urls_cluster]
        articles = [a for a in articles if a is not None]
        if len(articles) < 2:
            continue  # cluster inexploitable sans au moins 2 post_id connus
        gagnant = choisir_gagnant(articles)
        perdants = [a for a in articles if a["post_id"] != gagnant["post_id"]]
        if not perdants:
            continue

        print(f"CLUSTER {i}/{len(clusters_urls)} — gagnant : post_id={gagnant['post_id']} "
              f"\"{gagnant['titre']}\" (position={gagnant['position_moyenne']}, "
              f"clics={gagnant['clics']}, liens_entrants={gagnant['nb_liens_entrants']})")

        for perdant in perdants:
            if limite is not None and nb_ajoutes >= limite:
                print("   ⏸️ Limite canari atteinte, arret.")
                return

            marqueur = f"<!-- {MARQUEUR_PREFIXE}:{gagnant['post_id']} -->"
            contenu = recuperer_contenu(perdant["post_id"])
            if contenu is None:
                print(f"   ⚠️ post_id={perdant['post_id']} : impossible de recuperer le contenu, ignore.")
                nb_erreurs += 1
                continue
            if lien_deja_present(contenu, marqueur):
                print(f"   ℹ️ post_id={perdant['post_id']} : lien de consolidation deja present, ignore.")
                nb_deja_present += 1
                continue

            print(f"   + post_id={perdant['post_id']} \"{perdant['titre']}\" "
                  f"-> ajoute un lien vers post_id={gagnant['post_id']}")

            if apply_:
                nouveau_contenu = ajouter_lien_consolidation(
                    contenu, gagnant["url"], gagnant["titre"], gagnant["post_id"]
                )
                r = requests.post(
                    f"{WP_URL}/wp-json/wp/v2/posts/{perdant['post_id']}",
                    auth=AUTH, json={"content": nouveau_contenu}, timeout=30,
                )
                if r.status_code == 200:
                    nb_ajoutes += 1
                else:
                    print(f"      ❌ Erreur ecriture HTTP {r.status_code} : {r.text[:200]}")
                    nb_erreurs += 1
            else:
                nb_ajoutes += 1

    print(f"\n{'='*78}")
    print(f"Termine ({'applique' if apply_ else 'dry-run'}) : {nb_ajoutes} lien(s) "
          f"{'ajoute(s)' if apply_ else 'a ajouter'}, {nb_deja_present} deja present(s) (ignore), "
          f"{nb_erreurs} erreur(s).")
    print(f"{'='*78}")


if __name__ == "__main__":
    main()
