"""
CME — Corrige le titre RankMath d'UNE page (post_id=6883,
comparer-fournisseurs-electricite-tarifs), le seul des 15 recommandations
CTR du 03/12/2026 (generer_recommandations_ctr_convertisseurs.py) a avoir
ete applique AVANT le durcissement de ce meme jour (voir CLAUDE.md,
reformuler_si_trop_long()) : titre a 65 caracteres, au-dessus de la
limite RankMath de 60, deja ecrit en prod par
appliquer_recommandations_ctr_convertisseurs.py.

Reformulation manuelle (meme idee, plus concise, aucun mot coupe) :
"Comparer fournisseurs électricité : trouvez votre meilleure offre" (65)
  -> "Comparez les fournisseurs d'électricité : meilleure offre" (57)
Meta-description INCHANGEE (147 caracteres, deja dans la fourchette
140-160 -- pas de probleme sur ce champ).

Dry-run par defaut, --apply pour ecrire -- meme convention que tout
script d'ecriture de ce projet.

USAGE :
  python3 corriger_titre_long_page12_ctr_0312.py           # dry-run
  python3 corriger_titre_long_page12_ctr_0312.py --apply   # ecrit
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

POST_ID = 6883
NOUVEAU_TITRE = "Comparez les fournisseurs d'électricité : meilleure offre"


def main():
    apply_mode = "--apply" in sys.argv
    print(f"Mode : {'ECRITURE REELLE (--apply)' if apply_mode else 'dry-run (lecture seule)'}")

    r = requests.get(
        f"{WP_URL}/wp-json/wp/v2/posts/{POST_ID}",
        params={"context": "edit"},
        auth=AUTH,
        timeout=15,
    )
    if r.status_code != 200:
        sys.exit(f"❌ Lecture impossible : HTTP {r.status_code}")
    meta = r.json().get("meta") or {}
    titre_avant = meta.get("rank_math_title")
    meta_avant = meta.get("rank_math_description")

    print(f"post_id={POST_ID}")
    print(f"Titre AVANT : {titre_avant!r}  ({len(titre_avant or '')} car.)")
    print(f"Titre APRES : {NOUVEAU_TITRE!r}  ({len(NOUVEAU_TITRE)} car.)")
    print(f"Meta (inchangee) : {meta_avant!r}  ({len(meta_avant or '')} car.)")

    if not apply_mode:
        print("\nDry-run termine -- relancer avec --apply pour ecrire reellement.")
        return

    resp = requests.post(
        f"{WP_URL}/wp-json/wp/v2/posts/{POST_ID}",
        json={"meta": {"rank_math_title": NOUVEAU_TITRE}},
        auth=AUTH,
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    if resp.status_code == 200:
        meta_ecrite = resp.json().get("meta") or {}
        if meta_ecrite.get("rank_math_title") == NOUVEAU_TITRE:
            print("\n✅ Ecrit et confirme par la reponse REST.")
        else:
            print(f"\n⚠️ HTTP 200 mais titre renvoye different : {meta_ecrite.get('rank_math_title')!r}")
    else:
        print(f"\n❌ HTTP {resp.status_code} : {resp.text[:300]}")


if __name__ == "__main__":
    main()
