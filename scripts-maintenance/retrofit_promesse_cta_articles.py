"""
CME — Rétrofit de la promesse CTA personnalisée par article
(_cme_cta_promesse) sur les articles DÉJÀ PUBLIÉS.

Contexte (chantier du 01/12/2026, "Personnalisation des messages CTA —
Niveau 2", voir CLAUDE.md) : pipeline/pipeline.py génère désormais, pour
CHAQUE NOUVEL article, un champ de brief `promesse_cta` (accroche courte et
spécifique à l'article, 40-85 caractères) écrit en post meta
`_cme_cta_promesse` au moment de publier_article() -- lu côté
cme-cta-progressifs.php via window.CME_CTA_PROMESSE, avec repli sur le
message de sous-silo (Niveau 1, 12/11/2026) puis de silo si absent, donc
jamais de régression pour un article qui n'a pas encore cette valeur.

Ce script couvre le RÉTROACTIF sur l'historique déjà publié -- décision
opérateur confirmée le 01/12/2026 ("Niveau 2 ... prévu comme chantier
séparé ... avec génération sur les nouveaux articles ET rétroactif sur
l'historique déjà publié, il y a du trafic dessus").

⚠️ DÉPENDANCE D'ORDRE DE DÉPLOIEMENT, CRITIQUE -- NE JAMAIS LANCER CE
SCRIPT AVEC --apply AVANT QUE CETTE CONDITION NE SOIT CONFIRMÉE :
le mu-plugin cme-cta-progressifs.php doit avoir été déployé en cPanel
AVEC le nouveau register_post_meta('_cme_cta_promesse', ['show_in_rest'
=> true, ...]) déjà en place et ACTIF en production (cloudshell download,
.bak horodaté, upload, purge des 2 caches LiteSpeed -- même contrainte
habituelle de ce projet pour ce fichier). Si ce registre n'existe pas
côté WordPress au moment de l'écriture, l'API REST ignore SILENCIEUSEMENT
la clé meta envoyée (pas d'erreur, pas d'écriture, la réponse HTTP reste
200) -- ce script croirait avoir réussi alors que rien n'aurait réellement
été écrit. Même précaution d'ordre déjà documentée dans ce projet pour
toute colonne BigQuery devant exister avant qu'un relais n'y écrive.

Génère la promesse via l'API Anthropic (Haiku, mêmes contraintes EXACTES
que le champ `promesse_cta` du brief de generer_brief_silo() -- 40-85
caractères, spécifique à l'article, honnête, sans chiffre/urgence
inventés -- pour une cohérence totale entre articles neufs et
rétrofittés), à partir de titre/mot-clé déjà en base dans
historique_publications -- pas besoin de relire le contenu complet de
chaque article. Réutilise directement tronquer_proprement() de
pipeline/pipeline.py (jamais une réimplémentation qui pourrait diverger).

FILTRE "DÉJÀ TRAITÉ" (ajouté le 01/12/2026, après coup -- voir CLAUDE.md) :
le run complet du 01/12/2026 a été interrompu par le timeout de 30 min du
job GitHub Actions (maintenance-a-la-demande.yml) après 545/1106 articles
traités (0 erreur) -- exactement le même type de coupure déjà documenté le
26/10/2026 pour nettoyer_anciens_cta_statiques.py, mais CE script n'avait,
contrairement à celui-là, aucun mécanisme pour reprendre proprement là où
il s'était arrêté (sa sélection ne dépend pas de l'état déjà écrit). Plutôt
que de deviner un post_id de reprise (fragile : l'ordre vient de
`ORDER BY date_publication DESC`, pas du post_id), chaque article passe
désormais par `meta_promesse_deja_presente()` avant tout appel LLM : une
lecture `?context=edit` de `_cme_cta_promesse` qui, si elle trouve déjà une
valeur non vide, saute l'article (ni appel Anthropic, ni écriture) --
un re-run après une coupure ne refait donc plus le travail déjà fait, et
ça rend aussi le script sûr à relancer tel quel en cas de nouvelle coupure
future. Coût : un GET supplémentaire par article (rapide, sans commune
mesure avec l'appel LLM qu'il permet d'éviter), actif en dry-run comme en
--apply (le dry-run reste ainsi un aperçu fidèle de ce qu'un --apply ferait
réellement). Si un sous-ensemble doit un jour être EXCLU de cette
régénération pour une autre raison (ex. un article ajusté à la main), le
traiter séparément plutôt que de contourner ce filtre.

USAGE :
  python3 retrofit_promesse_cta_articles.py                     # dry-run (défaut) : génère et affiche, n'écrit rien
  python3 retrofit_promesse_cta_articles.py --limite=5 --apply  # écrit réellement, 5 premiers articles seulement (canari)
  python3 retrofit_promesse_cta_articles.py --apply             # écrit réellement, TOUS les articles publiés (saute ceux déjà traités)

Nécessite WP_APP_PASSWORD, ANTHROPIC_API_KEY et GOOGLE_APPLICATION_CREDENTIALS
dans l'environnement (fournis automatiquement par le pont GitHub Actions,
voir maintenance-a-la-demande.yml -- jamais en dur ici).
"""
import sys
import os
import time
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import (
        CONFIG, WP_CONFIG, PROJECT_ID, DATASET_ID, init_bigquery,
        tronquer_proprement,
    )
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

if not WP_CONFIG.get("app_password"):
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
if not CONFIG.get("ANTHROPIC_API_KEY"):
    sys.exit("❌ ANTHROPIC_API_KEY manquant dans l'environnement (ne jamais le coder en dur ici)")

AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])
LIMITE_CARACTERES = 90  # même limite que publier_article() pour les nouveaux articles

PROMPT_TEMPLATE = """Tu rediges une accroche courte pour le mini-formulaire de contact inline d'un article deja publie sur un site energie francais (comprendre-mon-energie.fr).

Article :
- Titre : {titre}
- Mot-cle principal : {mot_cle}
- Silo / sous-silo : {silo} / {sous_silo}

Ecris UNE SEULE accroche COURTE et FRAPPANTE, ENTRE 40 ET 85 CARACTERES (phrase complete, jamais coupee). Directement liee au sujet REEL de cet article (jamais generique, jamais interchangeable avec un autre article du meme sous-silo). Formulee comme une question ou une affirmation qui parle directement au lecteur de CET article precis (ex. si l'article traite d'une hausse de tarif : "Votre facture a encore grimpe ? Verifions ensemble." ; si l'article traite d'une aide : "Droit a cette aide sans le savoir ?").

INTERDIT : chiffre invente, pourcentage ou montant non mentionne dans le titre/mot-cle ci-dessus, urgence fabriquee ("plus que 3 places", "offre limitee"), promesse que l'article ne tient pas reellement -- la promesse doit etre une aide honnete, jamais un clickbait.

Reponds UNIQUEMENT avec le texte de l'accroche, rien d'autre (pas de guillemets, pas de prefixe)."""


def generer_promesse(titre, mot_cle, silo, sous_silo):
    prompt = PROMPT_TEMPLATE.format(
        titre=titre or "(titre indisponible)",
        mot_cle=mot_cle or "(mot-cle indisponible)",
        silo=silo or "",
        sous_silo=sous_silo or "",
    )
    headers = {
        "x-api-key": CONFIG["ANTHROPIC_API_KEY"],
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": CONFIG["MODEL"],
        "max_tokens": 150,
        "messages": [{"role": "user", "content": prompt}],
    }
    r = requests.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=30)
    r.raise_for_status()
    texte = r.json()["content"][0]["text"].strip().strip('"').strip()
    return tronquer_proprement(texte, LIMITE_CARACTERES)


def recuperer_articles_publies(client_bq):
    """Un seul article par post_id (le plus recent en cas de doublon
    accidentel de ligne) -- post_id/titre/mot_cle/silo/sous_silo_strategique,
    tous deja en base, aucune lecture de contenu necessaire."""
    query = f"""
    SELECT post_id, titre, mot_cle, silo, sous_silo_strategique
    FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
    WHERE post_id IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY post_id ORDER BY date_publication DESC) = 1
    ORDER BY date_publication DESC
    """
    return list(client_bq.query(query).result())


def meta_promesse_deja_presente(post_id):
    """Lit directement _cme_cta_promesse via l'API REST (?context=edit) --
    permet de reprendre un run interrompu (ex. timeout GitHub Actions a 30
    min, voir docstring/CLAUDE.md) sans jamais regenerer un article deja
    fait, et sans avoir a deviner un post_id de reprise. Fail-open sur toute
    erreur reseau/HTTP (renvoie False) : par prudence, un article qu'on n'a
    pas pu verifier est traite comme "pas encore fait" plutot que saute a
    tort."""
    try:
        r = requests.get(
            f"{WP_CONFIG['url']}/wp-json/wp/v2/posts/{post_id}",
            params={"context": "edit"},
            auth=AUTH,
            timeout=15,
        )
        if r.status_code != 200:
            return False
        return bool((r.json().get("meta") or {}).get("_cme_cta_promesse"))
    except Exception:
        return False


def ecrire_post_meta(post_id, promesse):
    return requests.post(
        f"{WP_CONFIG['url']}/wp-json/wp/v2/posts/{post_id}",
        json={"meta": {"_cme_cta_promesse": promesse}},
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

    print(f"Mode : {'ECRITURE REELLE (--apply)' if apply_mode else 'dry-run (lecture seule)'}")
    if limite:
        print(f"Limite : {limite} premier(s) article(s) (canari)")
    if apply_mode:
        print(
            "⚠️  Rappel : ce run n'a de sens que si register_post_meta('_cme_cta_promesse', ...) "
            "est deja deploye et actif en production cote cme-cta-progressifs.php (cPanel). "
            "Sans cela, WordPress repondra 200 OK mais n'ecrira rien -- aucune erreur visible ici "
            "ne le signalerait."
        )

    client_bq = init_bigquery()
    lignes = recuperer_articles_publies(client_bq)
    print(f"{len(lignes)} article(s) publie(s) trouve(s) dans historique_publications.")

    if limite:
        lignes = lignes[:limite]

    n_ok, n_erreur, n_deja_fait = 0, 0, 0
    for i, ligne in enumerate(lignes, 1):
        post_id = ligne.post_id

        if meta_promesse_deja_presente(post_id):
            print(f"  ⏭️  [{i}/{len(lignes)}] post_id={post_id} -- deja fait, ignore")
            n_deja_fait += 1
            continue

        try:
            promesse = generer_promesse(ligne.titre, ligne.mot_cle, ligne.silo, ligne.sous_silo_strategique)
        except Exception as e:
            print(f"  ❌ [{i}/{len(lignes)}] post_id={post_id} -- erreur generation LLM : {e}")
            n_erreur += 1
            continue

        print(f"  [{i}/{len(lignes)}] post_id={post_id} -- \"{ligne.titre}\" -> \"{promesse}\" ({len(promesse)} car.)")

        if apply_mode:
            try:
                r = ecrire_post_meta(post_id, promesse)
                if r.status_code == 200:
                    n_ok += 1
                else:
                    print(f"      ❌ echec ecriture WP (HTTP {r.status_code}) : {r.text[:200]}")
                    n_erreur += 1
            except Exception as e:
                print(f"      ❌ echec ecriture WP : {e}")
                n_erreur += 1
            time.sleep(0.3)  # menagement API WordPress/Anthropic, meme precaution que les autres scripts de lot
        else:
            n_ok += 1

    print(f"\nTermine : {n_ok} ok, {n_erreur} erreur(s), {n_deja_fait} deja fait(s)/ignore(s) sur {len(lignes)} article(s).")
    if not apply_mode:
        print(
            "Dry-run -- rien n'a ete ecrit. Relancer avec --apply pour ecrire reellement "
            "(uniquement une fois le register_post_meta() confirme deploye en cPanel)."
        )


if __name__ == "__main__":
    main()
