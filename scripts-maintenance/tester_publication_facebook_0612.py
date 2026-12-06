"""
CME — Test de bout en bout du nouveau token Facebook (06-07/12/2026)

Contexte : migration de la Page "Comprendre Mon Énergie" vers une nouvelle
app développeur ("CME Auto-Publication"), après blocage de l'ancienne app
(voir CLAUDE.md, "Migration Page Facebook + nouvelle app développeur...").
Un nouveau Page Access Token a été généré (type=Page, scopes
pages_show_list/pages_read_engagement/pages_manage_posts, Expiration=Never,
confirmé via le Débogueur de jetons Meta) et installé dans Secret Manager +
GitHub Actions secrets (FACEBOOK_PAGE_ID/FACEBOOK_PAGE_ACCESS_TOKEN).

Ce script valide que ce token fonctionne RÉELLEMENT pour publier sur la
Page, avant de réactiver CONFIG["FACEBOOK_INSTAGRAM_ACTIF"] dans
pipeline.py : publie un post de test clairement identifié (jamais un vrai
article), confirme sa création via l'ID renvoyé par l'API, PUIS le
supprime immédiatement (même token, DELETE /{post_id}) pour ne rien
laisser de visible publiquement sur la Page au-delà de quelques secondes.

Réutilise directement publier_facebook() de pipeline/pipeline.py (jamais
une réimplémentation qui pourrait diverger du code de production) --
mêmes réglages Graph API (POST message+link sur /{page_id}/feed).

Usage : aucun argument, aucun --apply (ce script écrit réellement sur la
Page Facebook live, puis nettoie derrière lui dans la même exécution --
pas de mode dry-run pertinent ici, l'intérêt même du test est de vérifier
l'écriture réelle).
"""
import sys
import os
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import FACEBOOK_CONFIG, publier_facebook
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

if not FACEBOOK_CONFIG.get("page_id"):
    sys.exit("❌ FACEBOOK_PAGE_ID manquant dans l'environnement (ne jamais le coder en dur ici)")
if not FACEBOOK_CONFIG.get("access_token"):
    sys.exit("❌ FACEBOOK_PAGE_ACCESS_TOKEN manquant dans l'environnement (ne jamais le coder en dur ici)")

MESSAGE_TEST = (
    "🧪 Test interne de connectivité (pipeline CME) — ce post est généré "
    "automatiquement pour vérifier la configuration, il sera supprimé "
    "dans quelques secondes."
)
URL_TEST = "https://www.comprendre-mon-energie.fr/"


def main():
    print(f"📘 Test de publication sur la Page {FACEBOOK_CONFIG['page_id']} (CME Auto-Publication)...")

    succes, resultat = publier_facebook(
        titre_article="Test connectivité",
        url_article=URL_TEST,
        message=MESSAGE_TEST,
        facebook_config=FACEBOOK_CONFIG,
    )

    if not succes:
        sys.exit(f"❌ Échec de la publication de test : {resultat}")

    post_id = resultat
    print(f"✅ Post de test créé avec succès — id={post_id}")

    # Nettoyage immédiat : supprime le post de test (jamais laissé visible
    # publiquement plus que le temps de cette exécution).
    print("🧹 Suppression du post de test...")
    try:
        r = requests.delete(
            f"https://graph.facebook.com/v21.0/{post_id}",
            params={"access_token": FACEBOOK_CONFIG["access_token"]},
            timeout=30,
        )
        if r.status_code == 200 and r.json().get("success"):
            print("✅ Post de test supprimé avec succès.")
        else:
            print(f"⚠️ Suppression du post de test : réponse inattendue — HTTP {r.status_code} — {r.text[:300]}")
            print(f"⚠️ Supprimer manuellement le post {post_id} sur la Page si besoin.")
    except Exception as e:
        print(f"⚠️ Erreur lors de la suppression du post de test : {e}")
        print(f"⚠️ Supprimer manuellement le post {post_id} sur la Page si besoin.")

    print("\n🎉 Test de bout en bout réussi : le nouveau token Facebook fonctionne pour publier sur la Page.")


if __name__ == "__main__":
    main()
