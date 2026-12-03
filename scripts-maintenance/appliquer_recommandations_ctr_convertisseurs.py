"""
CME — Applique REELLEMENT les 15 recommandations de titre/meta RankMath
generees par generer_recommandations_ctr_convertisseurs.py (03/12/2026),
sur demande explicite de l'operateur : la premiere livraison de ce
chantier (lister_liens_edition_recommandations_ctr.py) n'etait que de la
LECTURE SEULE (liens d'edition manuels) -- l'operateur a verifie en prod
que les anciennes meta etaient toujours en place et a demande une
ecriture reelle via l'API REST plutot qu'une saisie manuelle wp-admin
article par article.

Ecrit `rank_math_title` et `rank_math_description` (meta RankMath,
exactement les memes cles que publier_article() ecrit a la creation d'un
nouvel article -- meme payload REST `{"meta": {...}}`, meme
authentification Application Password), sur les 15 posts DEJA PUBLIES
identifies par generer_recommandations_ctr_convertisseurs.py le meme
jour (log scripts-maintenance/logs/20261203-120136-...).

Resolution du post_id EN LIVE via l'API REST publique par slug (meme
methode que lister_liens_edition_recommandations_ctr.py -- 02_cleaned.
wp_url_mapping s'est deja revelee insuffisante/perimee pour cet usage le
meme jour, voir CLAUDE.md) -- jamais de post_id code en dur a partir d'un
run precedent.

Dry-run par defaut (lit et affiche avant/apres, n'ecrit rien) ; --apply
pour ecrire reellement ; --limite=N pour un canari -- meme convention que
tout script d'ecriture de ce projet.

USAGE :
  python3 appliquer_recommandations_ctr_convertisseurs.py                   # dry-run
  python3 appliquer_recommandations_ctr_convertisseurs.py --limite=3 --apply  # canari
  python3 appliquer_recommandations_ctr_convertisseurs.py --apply             # les 15

Necessite WP_APP_PASSWORD dans l'environnement (fourni par le pont GitHub
Actions, jamais en dur ici).
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import WP_CONFIG
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

try:
    import requests
except ImportError:
    sys.exit("❌ requests manquant")

if not WP_CONFIG.get("app_password"):
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")

WP_URL = WP_CONFIG["url"]
AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])

# Les 15 pages + recommandations du run du 03/12/2026 (scripts-maintenance/
# logs/20261203-120136-generer_recommandations_ctr_convertisseurs.log),
# meme ordre (clics manques estimes decroissants) que deja communique a
# l'operateur dans le format simplifie (lien + titre + meta).
RECOMMANDATIONS = [
    {
        "url": f"{WP_URL}/electricite/facture-electricite/justificatif-de-domicile/",
        "titre": "Justificatif de Domicile : Demande Gratuite en Ligne",
        "meta": "Obtenez votre justificatif de domicile rapidement et gratuitement. Demande en ligne en 2 minutes ou par courrier. Sans engagement.",
    },
    {
        "url": f"{WP_URL}/electricite/contrat-electricite/resilition-contrat-electricite-delais-legaux/",
        "titre": "Préavis EDF ouverture : délais et démarches",
        "meta": "Délais légaux de préavis EDF pour ouverture de compteur. Infos officielles, démarches simples et sans frais. Découvrez vos obligations.",
    },
    {
        "url": f"{WP_URL}/electricite/facture-electricite/estimation-facture-electricite-simuler-consommation/",
        "titre": "Simuler votre consommation électrique - Estimation",
        "meta": "Estimez votre facture d'électricité gratuitement. Simulateur de consommation sans engagement pour anticiper vos dépenses énergétiques.",
    },
    {
        "url": f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-eligibilite-2026-qui-peut-recevoir/",
        "titre": "Chèque Énergie 2026 : Qui est Éligible ?",
        "meta": "Vérifiez votre éligibilité au chèque énergie 2026. Aide financière officielle, sans engagement. Découvrez les critères et conditions d'accès.",
    },
    {
        "url": f"{WP_URL}/electricite/facture-electricite/tarif-electricite-comprendre-calcul-prix/",
        "titre": "Prix du kWh électricité : comprendre votre calcul",
        "meta": "Découvrez comment se calcule le prix de votre électricité. Explication simple des tarifs kWh et facteurs qui les influencent.",
    },
    {
        "url": f"{WP_URL}/electricite/facture-electricite/tarif-social-electricite-conditions-demande/",
        "titre": "Tarif social électricité : conditions et demande 2026",
        "meta": "Accédez au tarif social électricité si vous êtes éligible. Vérifiez les conditions, lancez votre demande et réalisez des économies.",
    },
    {
        "url": f"{WP_URL}/electricite/facture-electricite/cheques-energie-electricite-obtenir-utiliser/",
        "titre": "Chèque Énergie : Comment l'Obtenir et l'Utiliser",
        "meta": "Découvrez comment bénéficier du chèque énergie, les conditions d'éligibilité et les étapes pour l'utiliser. Guide complet et gratuit.",
    },
    {
        "url": f"{WP_URL}/electricite/facture-electricite/cout-tarif-electricite-facteurs/",
        "titre": "Coût et calcul de l'électricité : tous les facteurs",
        "meta": "Comprendre les facteurs qui influencent votre facture d'électricité. Guide complet et gratuit pour maîtriser vos dépenses énergétiques.",
    },
    {
        "url": f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-montant-conditions-beneficiaires/",
        "titre": "Plafond Chèque Énergie : Montants et Conditions",
        "meta": "Découvrez les montants du chèque énergie selon vos revenus. Conditions d'éligibilité, barèmes officiels et comment en bénéficier facilement.",
    },
    {
        "url": f"{WP_URL}/electricite/contrat-electricite/types-contrats-electricite-conditions/",
        "titre": "Types de contrats électricité | Conditions EDF Bleu",
        "meta": "Découvrez les différents types de contrats électricité et conditions EDF Bleu. Comprendre les offres disponibles pour bien choisir votre contrat.",
    },
    {
        "url": f"{WP_URL}/electricite/contrat-electricite/duree-conditions-legales-contrat-electricite/",
        "titre": "Durée et conditions légales d'un contrat d'électricité",
        "meta": "Comprendre les durées de contrat électricité et vos droits légaux. Informations officielles sur les conditions, résiliations et obligations.",
    },
    {
        "url": f"{WP_URL}/electricite/facture-electricite/comparer-fournisseurs-electricite-tarifs/",
        "titre": "Comparer fournisseurs électricité : trouvez votre meilleure offre",
        "meta": "Comparez les fournisseurs d'électricité en France. Gratuit et sans engagement. Accédez aux meilleures offres et tarifs du marché en quelques clics.",
    },
    {
        "url": f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-vs-maprimerenov-lequel-choisir/",
        "titre": "Chèque Énergie ou MaPrimeRénov : Quel aide choisir",
        "meta": "Comparez Chèque Énergie et MaPrimeRénov pour vos travaux de rénovation. Découvrez quelle aide est faite pour vous, sans engagement.",
    },
    {
        "url": f"{WP_URL}/electricite/facture-electricite/tarifs-facture-electricite-explication/",
        "titre": "Prix du kWh électricité : comprendre votre tarif",
        "meta": "Découvrez comment se calcule le prix du kWh de votre électricité. Explication simple des tarifs et facteurs qui influencent votre facture.",
    },
    {
        "url": f"{WP_URL}/aide-energetique/cheque-energie/cheque-energie-eligibilite-conditions-1001/",
        "titre": "Plafond Chèque Énergie : Conditions et Montants",
        "meta": "Découvrez les plafonds de revenus et montants du chèque énergie. Vérifiez votre éligibilité sans engagement. Aide officielle pour vos factures énergétiques.",
    },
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


def lire_meta_actuelle(post_id):
    """Lecture authentifiee ?context=edit -- necessaire pour voir les
    valeurs reelles de rank_math_title/rank_math_description (absentes du
    contexte public view)."""
    try:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts/{post_id}",
            params={"context": "edit"},
            auth=AUTH,
            timeout=15,
        )
        if r.status_code != 200:
            return None, None
        meta = r.json().get("meta") or {}
        return meta.get("rank_math_title"), meta.get("rank_math_description")
    except Exception:
        return None, None


def ecrire_meta(post_id, titre, meta_desc):
    return requests.post(
        f"{WP_URL}/wp-json/wp/v2/posts/{post_id}",
        json={"meta": {"rank_math_title": titre, "rank_math_description": meta_desc}},
        auth=AUTH,
        headers={"Content-Type": "application/json"},
        timeout=30,
    )


def main():
    apply_mode = "--apply" in sys.argv
    limite = None
    for arg in sys.argv[1:]:
        if arg.startswith("--limite="):
            limite = int(arg.split("=", 1)[1])

    lignes = RECOMMANDATIONS[:limite] if limite else RECOMMANDATIONS

    print(f"Mode : {'ECRITURE REELLE (--apply)' if apply_mode else 'dry-run (lecture seule)'}")
    if limite:
        print(f"Limite : {limite} premiere(s) page(s) (canari)")
    print(f"{len(lignes)} page(s) a traiter.\n")

    ok, erreurs = 0, 0
    for i, rec in enumerate(lignes, start=1):
        slug = slug_depuis_url(rec["url"])
        post_id, err = resoudre_post_id(slug)
        print(f"#{i} — {rec['url']}")
        if not post_id:
            print(f"   ❌ post_id introuvable ({err})")
            erreurs += 1
            print()
            continue

        titre_avant, meta_avant = lire_meta_actuelle(post_id)
        print(f"   post_id={post_id}")
        print(f"   Titre AVANT : {titre_avant!r}")
        print(f"   Titre APRES : {rec['titre']!r}")
        print(f"   Meta  AVANT : {meta_avant!r}")
        print(f"   Meta  APRES : {rec['meta']!r}")

        if apply_mode:
            try:
                r = ecrire_meta(post_id, rec["titre"], rec["meta"])
                if r.status_code == 200:
                    meta_ecrite = r.json().get("meta") or {}
                    reussi = (
                        meta_ecrite.get("rank_math_title") == rec["titre"]
                        and meta_ecrite.get("rank_math_description") == rec["meta"]
                    )
                    if reussi:
                        print("   ✅ Ecrit et confirme par la reponse REST.")
                        ok += 1
                    else:
                        print(f"   ⚠️ HTTP 200 mais meta renvoyee differente de l'attendu : {meta_ecrite}")
                        erreurs += 1
                else:
                    print(f"   ❌ HTTP {r.status_code} : {r.text[:300]}")
                    erreurs += 1
            except Exception as e:
                print(f"   ❌ Erreur ecriture : {e}")
                erreurs += 1
        print()

    if apply_mode:
        print(f"Termine : {ok} ok, {erreurs} erreur(s) sur {len(lignes)} page(s).")
    else:
        print("Dry-run termine -- relancer avec --apply pour ecrire reellement.")


if __name__ == "__main__":
    main()
