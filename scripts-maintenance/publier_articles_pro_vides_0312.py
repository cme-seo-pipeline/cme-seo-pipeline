"""
CME — Campagne ponctuelle (03/12/2026) : 1 article chacun sur les 4
sous-silos Pro (B2B) restes a 0 article depuis leur creation le 01/12/2026
(voir CLAUDE.md, "Sous-silos pro B2B" -- Facture Gaz Pro, Marche de Gros
Gaz, Facture Electricite Pro, Multi-sites Electricite -- volontairement
laisses hors quota quotidien a l'origine, "candidats naturels d'une
extension future").

Contexte : alerte GSC recue par l'operateur le 03/12/2026 au soir sur ces
sous-silos sans contenu indexable -- diagnostic prealable
(verifier_articles_sous_silos_pro_0312.py, meme jour) confirme que les 6
AUTRES sous-silos Pro (deja au quota depuis le 01/12) ont bien 3 articles
chacun, mais ces 4-ci sont restes a 0. Decision operateur (AskUserQuestion) :
1 article chacun, campagne PONCTUELLE (pas d'ajout au quota quotidien --
a reconsiderer plus tard si besoin).

Reutilise integralement les fonctions existantes de pipeline/pipeline.py --
AUCUNE reimplementation de la logique de redaction/publication, meme
pattern que publier_articles_transactionnels_solaire.py (26/10/2026) :
  - generer_brief_silo(..., mot_cle_force=..., angle_force=...)
  - rediger_article() -- identique au run quotidien, y compris la
    verification/nettoyage des liens internes morts (02/11/2026) et les
    schemas SVG/images (nettoyer_et_generer_schemas()/generer_featured_images(),
    APPELES SEPAREMENT apres publier_article(), voir run_pipeline() -- ce
    script ne les appelle PAS (meme choix que le precedent Solaire,
    volontairement hors perimetre pour un lot aussi petit -- articles
    publies sans schema/image a la une, a generer a la main plus tard si
    souhaite).
  - publier_article() -- publication WordPress + log BigQuery, identique.

CIBLE PROFESSIONNELLE (B2B), angle_force explicite pour les 4 sujets --
necessaire pour "Marche de Gros Gaz"/"Multi-sites Electricite" qui NE SE
TERMINENT PAS par "Pro" et ne declenchent donc PAS automatiquement
consigne_cible_professionnelle() (garde-fou du 01/12/2026, qui ne detecte
que le suffixe " pro") -- l'angle_force ci-dessous porte la consigne B2B
lui-meme pour ces 2 cas, et double (sans risque) la consigne automatique
deja declenchee pour les 2 autres ("Facture Gaz Pro"/"Facture Electricite
Pro").

Volontairement HORS PERIMETRE (meme choix que le precedent Solaire) :
verifier_et_differencier_sujet() (aucun historique existant sur ces 4
sous-silos, donc rien a differencier), schemas SVG, featured images,
Facebook/Instagram.

USAGE :
  python3 publier_articles_pro_vides_0312.py                 # dry-run (defaut) : genere et affiche, ne publie rien
  python3 publier_articles_pro_vides_0312.py --limite=1       # dry-run sur le 1er sujet seulement (test rapide)
  python3 publier_articles_pro_vides_0312.py --apply --limite=1   # publie REELLEMENT 1 seul article (test/canari)
  python3 publier_articles_pro_vides_0312.py --apply          # publie REELLEMENT les 4 articles

Necessite ANTHROPIC_API_KEY (+ WP_APP_PASSWORD si --apply) et
GOOGLE_APPLICATION_CREDENTIALS dans l'environnement.
"""
import sys
import os
import re
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))

try:
    from pipeline import (
        CONFIG, WP_CONFIG, init_bigquery, creer_table_historique,
        generer_brief_silo, recuperer_articles_meme_sous_silo,
        recuperer_articles_meme_silo, rediger_article,
        publier_article, nettoyer_texte_ia,
    )
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

# 4 sujets (1 par sous-silo vide), intention B2B explicite dans
# l'angle_force -- noms de sous-silo repris A L'IDENTIQUE de
# creer_sous_silos_pro.py (01/12/2026), seule source fiable de la
# casse/accentuation reelle en base WordPress.
SUJETS = [
    {"silo": "1. Gaz", "sous_silo": "Facture Gaz Pro",
     "mot_cle_force": "facture gaz professionnelle entreprise comprendre réduire",
     "angle_force": "CIBLE PROFESSIONNELLE (B2B) OBLIGATOIRE, pas un particulier : "
                     "comment lire et comprendre une facture de gaz d'entreprise "
                     "(composantes, volumes professionnels, TVA), et les leviers "
                     "réels pour la réduire côté entreprise (suivi de consommation, "
                     "renégociation de contrat, éco-gestes professionnels)."},
    {"silo": "1. Gaz", "sous_silo": "Marché de Gros Gaz",
     "mot_cle_force": "marché de gros du gaz naturel prix entreprise",
     "angle_force": "CIBLE PROFESSIONNELLE (B2B) OBLIGATOIRE, pas un particulier : "
                     "expliquer simplement ce qu'est le marché de gros du gaz "
                     "naturel (cotations, indexation) et pourquoi le prix payé par "
                     "une entreprise sur un contrat non régulé y est directement lié, "
                     "par opposition au tarif réglementé réservé aux particuliers."},
    {"silo": "5. Électricité", "sous_silo": "Facture Électricité Pro",
     "mot_cle_force": "facture électricité professionnelle entreprise comprendre réduire",
     "angle_force": "CIBLE PROFESSIONNELLE (B2B) OBLIGATOIRE, pas un particulier : "
                     "comment lire et comprendre une facture d'électricité "
                     "d'entreprise (puissance souscrite professionnelle, heures "
                     "pleines/creuses pro, TURPE), et les leviers réels pour la "
                     "réduire côté entreprise."},
    {"silo": "5. Électricité", "sous_silo": "Multi-sites Électricité",
     "mot_cle_force": "gérer électricité plusieurs sites entreprise contrats compteurs",
     "angle_force": "CIBLE PROFESSIONNELLE (B2B) OBLIGATOIRE, pas un particulier : "
                     "comment une entreprise multi-établissements gère plusieurs "
                     "contrats et compteurs électriques sur différents sites "
                     "(consolidation de facturation, négociation groupée, suivi "
                     "centralisé de consommation)."},
]


def traiter_un_sujet(sujet, client_bq, apply_mode, run_id):
    silo, sous_silo = sujet["silo"], sujet["sous_silo"]
    print(f"\n{'='*70}")
    print(f"📂 {silo} | {sous_silo} — mot-clé imposé : {sujet['mot_cle_force']}")
    print(f"{'='*70}")

    contexte = {"silo": silo, "sous_silo": sous_silo}
    brief, erreur = generer_brief_silo(
        contexte, CONFIG,
        mot_cle_force=sujet["mot_cle_force"],
        angle_force=sujet["angle_force"],
    )
    if erreur:
        print(f"  ❌ Brief : {erreur}")
        return None

    annee_courante = datetime.now().year
    brief['titre_seo'] = nettoyer_texte_ia(brief.get('titre_seo', ''), annee_courante)
    brief['meta_description'] = nettoyer_texte_ia(brief.get('meta_description', ''), annee_courante)
    print(f"  📝 Titre SEO : {brief.get('titre_seo')}")
    print(f"  🔑 Mot-clé retenu par le brief : {brief.get('mot_cle_principal')}")

    articles_silo = recuperer_articles_meme_sous_silo(silo, sous_silo, client_bq)
    if not articles_silo:
        articles_silo = recuperer_articles_meme_silo(silo, WP_CONFIG)

    contenu_html, erreur = rediger_article(brief, CONFIG, articles_silo, client_bq)
    if erreur:
        print(f"  ❌ Rédaction : {erreur}")
        return None

    nb_mots = len(re.sub(r'<[^>]+>', '', contenu_html).split())
    liens = re.findall(r'<a href="https://www\.comprendre-mon-energie\.fr[^"]*"', contenu_html)
    print(f"  📊 {nb_mots} mots | {len(liens)} lien(s) interne(s)")

    if not apply_mode:
        print("  🔍 [DRY-RUN] Article généré mais NON publié -- relancer avec --apply pour publier.")
        apercu = re.sub(r'<[^>]+>', ' ', contenu_html)
        apercu = re.sub(r'\s+', ' ', apercu).strip()[:400]
        print(f"  Aperçu texte : {apercu}...")
        return {"titre": brief.get('titre_seo'), "mot_cle": brief.get('mot_cle_principal'), "publie": False}

    resultat = publier_article(brief, silo, sous_silo, contenu_html, WP_CONFIG, client_bq, run_id, CONFIG)
    if resultat.get('success'):
        print(f"  ✅ Publié : {resultat.get('url')} (post_id={resultat.get('post_id')})")
        return {"titre": brief.get('titre_seo'), "mot_cle": brief.get('mot_cle_principal'),
                "publie": True, "url": resultat.get('url')}
    else:
        print(f"  ❌ Publication : {resultat.get('erreur')}")
        return None


def main():
    apply_mode = "--apply" in sys.argv
    limite = None
    sujet_unique = None
    for arg in sys.argv:
        if arg.startswith("--limite="):
            limite = int(arg.split("=", 1)[1])
        if arg.startswith("--sujet="):
            sujet_unique = int(arg.split("=", 1)[1])  # 1-indexe

    print(f"{'='*70}")
    print(f"Mode : {'PUBLICATION RÉELLE (--apply)' if apply_mode else 'DRY-RUN (lecture/génération seule, rien n’est publié)'}")
    if limite:
        print(f"Limité aux {limite} premier(s) sujet(s) sur {len(SUJETS)}")
    print(f"{'='*70}")

    client_bq = init_bigquery()
    if apply_mode:
        creer_table_historique(client_bq)

    run_id = "pro_vides_" + datetime.now().strftime("%Y%m%d_%H%M")

    if sujet_unique:
        sujets_a_traiter = [SUJETS[sujet_unique - 1]]
    else:
        sujets_a_traiter = SUJETS[:limite] if limite else SUJETS
    resultats = []
    for sujet in sujets_a_traiter:
        r = traiter_un_sujet(sujet, client_bq, apply_mode, run_id)
        if r:
            resultats.append(r)

    print(f"\n{'='*70}")
    print(f"BILAN : {len(resultats)}/{len(sujets_a_traiter)} article(s) généré(s) avec succès"
          + (f", {sum(1 for r in resultats if r.get('publie'))} publié(s)" if apply_mode else " (dry-run, rien publié)"))
    print(f"{'='*70}")
    for r in resultats:
        statut = f"→ {r.get('url')}" if r.get('publie') else "(non publié)"
        print(f"  - {r['titre']} [{r['mot_cle']}] {statut}")


if __name__ == "__main__":
    main()
