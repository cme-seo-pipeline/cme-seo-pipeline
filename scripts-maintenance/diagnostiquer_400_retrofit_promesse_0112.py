"""
CME — Diagnostic du 400 Bad Request systematique (100% d'echec, 1106/1106)
rencontre par retrofit_promesse_cta_articles.py le 01/12/2026.

Lecture seule / aucune ecriture WordPress ni BigQuery : reproduit exactement
le meme appel Anthropic que generer_promesse() (meme CONFIG["MODEL"], meme
corps de requete), mais affiche le VRAI corps de la reponse d'erreur
(r.text), que raise_for_status() n'expose jamais dans son message
d'exception -- c'est cette info qui manquait dans le log du run precedent.

Teste 2 cas : un prompt minimal fixe (isole tout probleme de donnees
BigQuery) et un vrai article (post_id=14387, premier a avoir echoue dans le
run reel) pour voir si le probleme vient du contenu genere a partir des
donnees reelles (ex. caractere/encodage) ou de la requete elle-meme
(modele, cle, quota).
"""
import sys
import os
import json
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import CONFIG, PROJECT_ID, DATASET_ID, init_bigquery
except Exception as e:
    sys.exit(f"Import de pipeline/pipeline.py impossible : {e}")

if not CONFIG.get("ANTHROPIC_API_KEY"):
    sys.exit("ANTHROPIC_API_KEY manquant dans l'environnement")

print(f"CONFIG['MODEL'] = {CONFIG.get('MODEL')!r}")
print(f"Cle API presente : {bool(CONFIG.get('ANTHROPIC_API_KEY'))} (longueur={len(CONFIG.get('ANTHROPIC_API_KEY') or '')})")

headers = {
    "x-api-key": CONFIG["ANTHROPIC_API_KEY"],
    "anthropic-version": "2023-06-01",
    "content-type": "application/json",
}


def essai(label, body):
    print(f"\n=== {label} ===")
    print("Corps envoye :", json.dumps(body, ensure_ascii=False)[:500])
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=30)
        print(f"HTTP {r.status_code}")
        print("Reponse brute :", r.text[:1000])
    except Exception as e:
        print(f"Exception reseau : {e}")


# Cas 1 : corps minimal fixe, prompt simple ASCII, pour isoler tout probleme
# de modele/cle/quota des problemes de contenu genere a partir des donnees.
essai("Cas 1 : prompt minimal fixe", {
    "model": CONFIG["MODEL"],
    "max_tokens": 50,
    "messages": [{"role": "user", "content": "Reponds uniquement par le mot OK."}],
})

# Cas 2 : meme corps EXACT que generer_promesse() dans le script reel, avec
# le premier article qui a echoue dans le run du 01/12 (post_id=14387).
client_bq = init_bigquery()
rows = list(client_bq.query(f"""
    SELECT post_id, titre, mot_cle, silo, sous_silo_strategique
    FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
    WHERE post_id = 14387
    ORDER BY date_publication DESC
    LIMIT 1
""").result())

if rows:
    ligne = rows[0]
    print(f"\nArticle reel recupere : post_id={ligne.post_id} titre={ligne.titre!r} mot_cle={ligne.mot_cle!r} silo={ligne.silo!r} sous_silo={ligne.sous_silo_strategique!r}")
    PROMPT_TEMPLATE = """Tu rediges une accroche courte pour le mini-formulaire de contact inline d'un article deja publie sur un site energie francais (comprendre-mon-energie.fr).

Article :
- Titre : {titre}
- Mot-cle principal : {mot_cle}
- Silo / sous-silo : {silo} / {sous_silo}

Ecris UNE SEULE accroche COURTE et FRAPPANTE, ENTRE 40 ET 85 CARACTERES (phrase complete, jamais coupee). Directement liee au sujet REEL de cet article (jamais generique, jamais interchangeable avec un autre article du meme sous-silo). Formulee comme une question ou une affirmation qui parle directement au lecteur de CET article precis (ex. si l'article traite d'une hausse de tarif : "Votre facture a encore grimpe ? Verifions ensemble." ; si l'article traite d'une aide : "Droit a cette aide sans le savoir ?").

INTERDIT : chiffre invente, pourcentage ou montant non mentionne dans le titre/mot-cle ci-dessus, urgence fabriquee ("plus que 3 places", "offre limitee"), promesse que l'article ne tient pas reellement -- la promesse doit etre une aide honnete, jamais un clickbait.

Reponds UNIQUEMENT avec le texte de l'accroche, rien d'autre (pas de guillemets, pas de prefixe)."""
    prompt = PROMPT_TEMPLATE.format(
        titre=ligne.titre or "(titre indisponible)",
        mot_cle=ligne.mot_cle or "(mot-cle indisponible)",
        silo=ligne.silo or "",
        sous_silo=ligne.sous_silo_strategique or "",
    )
    essai("Cas 2 : corps exact du script reel (post_id=14387)", {
        "model": CONFIG["MODEL"],
        "max_tokens": 150,
        "messages": [{"role": "user", "content": prompt}],
    })
else:
    print("\npost_id=14387 introuvable dans historique_publications (inattendu).")

print("\nDiagnostic termine.")
