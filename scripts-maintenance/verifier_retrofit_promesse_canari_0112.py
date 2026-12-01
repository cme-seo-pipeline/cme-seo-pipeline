"""
CME — Verification du canari retrofit_promesse_cta_articles.py (01/12/2026).

Lecture seule : le script d'origine ne verifie que le HTTP 200 renvoye par
l'API REST WordPress -- piege deja documente (docstring du script retrofit) :
une cle meta non enregistree via register_post_meta est ignoree
SILENCIEUSEMENT par WordPress (200 OK, rien ecrit). Avant de lancer le run
complet sur 1106 articles, ce script relit directement
`_cme_cta_promesse` via l'API REST (?context=edit, authentifie) pour les 5
articles du canari, et confirme qu'elle est bien presente et non vide.
"""
import sys
import os
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import WP_CONFIG
except Exception as e:
    sys.exit(f"Import de pipeline/pipeline.py impossible : {e}")

if not WP_CONFIG.get("app_password"):
    sys.exit("WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")

AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])

POST_IDS = [14387, 14386, 14385, 14384, 14383]

n_ok, n_vide = 0, 0
for post_id in POST_IDS:
    r = requests.get(
        f"{WP_CONFIG['url']}/wp-json/wp/v2/posts/{post_id}",
        params={"context": "edit"},
        auth=AUTH,
        timeout=30,
    )
    if r.status_code != 200:
        print(f"  ❌ post_id={post_id} -- HTTP {r.status_code} : {r.text[:200]}")
        n_vide += 1
        continue
    meta = r.json().get("meta", {})
    promesse = meta.get("_cme_cta_promesse", "")
    if promesse:
        print(f"  ✅ post_id={post_id} -- _cme_cta_promesse = \"{promesse}\" ({len(promesse)} car.)")
        n_ok += 1
    else:
        print(f"  ❌ post_id={post_id} -- _cme_cta_promesse ABSENTE ou vide (meta complet : {meta!r})")
        n_vide += 1

print(f"\nTermine : {n_ok} confirmee(s), {n_vide} absente(s)/vide(s) sur {len(POST_IDS)} article(s).")
