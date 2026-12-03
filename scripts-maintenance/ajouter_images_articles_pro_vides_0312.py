"""
CME — Ajout rétroactif des schémas SVG internes + de l'image à la une aux
4 articles publiés le 03/12/2026 par publier_articles_pro_vides_0312.py
(campagne ponctuelle sur les 4 sous-silos Pro restés à 0 article -- Facture
Gaz Pro, Marché de Gros Gaz, Facture Électricité Pro, Multi-sites
Électricité -- voir CLAUDE.md, "Campagne ponctuelle — 4 sous-silos Pro
vides, alerte GSC").

Contexte : ce script de campagne appelait volontairement UNIQUEMENT
generer_brief_silo / rediger_article / publier_article (meme choix que
publier_articles_transactionnels_solaire.py le 26/10/2026, qui avait
ensuite recu son propre script retroactif
ajouter_images_articles_solaire_transactionnels.py -- MEME PATTERN repris
ici, mais etendu aux SCHEMAS SVG en plus de l'image a la une, puisque
l'operateur a demande "integrer TYPIQUEMENT les images" -- comprendre :
le traitement complet habituel du run quotidien
(nettoyer_et_generer_schemas() PUIS generer_featured_images(), meme ordre
que run_pipeline()), pas seulement la carte-titre.

Reutilise integralement les deux fonctions existantes de pipeline.py --
AUCUNE reimplementation :
  - nettoyer_et_generer_schemas(df_publications, wp_config, config) :
    relit le contenu LIVE de chaque post_id via l'API REST (ignore
    Contenu_HTML du DataFrame), insere jusqu'a 3 schemas SVG
    (flowchart/technique/comparatif/chiffres/checklist en rotation
    deterministe par post_id) -- inclut deja le reskin brand/logo
    actuellement en vigueur (voir CLAUDE.md, chantiers du 01/12/2026),
    aucune configuration specifique necessaire ici.
  - generer_featured_images(df_publications, client_bq, config,
    openai_config, wp_config) : carte-titre matplotlib (couleurs du
    silo, logo, badge "ENTREPRISE" pour les sous-silos Pro -- 2 des 4
    articles de ce lot se terminent par "Pro", voir
    consigne_cible_professionnelle()/badge Pro du 01-02/12/2026) --
    controle d'unicite par empreinte sha256 deja integre, aucun risque
    de doublon avec les articles existants.

Meme ordre d'appel que run_pipeline() (schemas D'ABORD, puis featured
image) -- pas l'inverse, pour rester strictement coherent avec le run
quotidien normal.

USAGE :
  python3 ajouter_images_articles_pro_vides_0312.py            # dry-run (defaut) : affiche ce qui serait fait, rien n'est publie
  python3 ajouter_images_articles_pro_vides_0312.py --apply    # genere et pose reellement schemas + image pour les 4 articles

Necessite WP_APP_PASSWORD, ANTHROPIC_API_KEY (schemas SVG, extraire_donnees_svg())
et GOOGLE_APPLICATION_CREDENTIALS dans l'environnement si --apply.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))

try:
    from pipeline import (
        CONFIG, WP_CONFIG, OPENAI_CONFIG, init_bigquery,
        nettoyer_et_generer_schemas, generer_featured_images,
        PROJECT_ID, DATASET_ID,
    )
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

# Les 4 post_id publiés le 03/12/2026 par publier_articles_pro_vides_0312.py
# (voir le bilan final de ce run + CLAUDE.md, section "Campagne ponctuelle").
POST_IDS = [15200, 15201, 15202, 15203]


def main():
    apply_mode = "--apply" in sys.argv

    print(f"{'='*70}")
    print(f"Mode : {'PUBLICATION RÉELLE (--apply)' if apply_mode else 'DRY-RUN (lecture seule, rien n’est publié)'}")
    print(f"{'='*70}")

    client_bq = init_bigquery()

    ids_sql = ", ".join(str(i) for i in POST_IDS)
    df = client_bq.query(f"""
        SELECT post_id AS Post_ID, silo AS Silo, titre AS Titre,
               mot_cle AS Mot_cle, sous_silo_strategique AS sous_silo,
               image_id, url_wp
        FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
        WHERE post_id IN ({ids_sql})
        ORDER BY post_id
    """).to_dataframe()

    if df.empty:
        sys.exit("❌ Aucun des 4 post_id attendus n'a été trouvé dans historique_publications.")

    manquants = set(POST_IDS) - set(df['Post_ID'].tolist())
    if manquants:
        print(f"⚠️ {len(manquants)} post_id introuvable(s) dans historique_publications (ignorés) : {sorted(manquants)}")

    deja_illustres = df[df['image_id'].notna() & (df['image_id'] != '')]
    if not deja_illustres.empty:
        print(f"\n⚠️ {len(deja_illustres)} article(s) ont déjà un image_id enregistré "
              f"(retraités quand même -- le contrôle d'unicité de generer_featured_images() s'applique normalement) :")
        for _, r in deja_illustres.iterrows():
            print(f"   - post_id={r['Post_ID']} : image_id={r['image_id']}")

    print(f"\n{len(df)}/{len(POST_IDS)} article(s) trouvés :")
    for _, r in df.iterrows():
        print(f"  - post_id={r['Post_ID']} | {r['sous_silo']} | {r['Titre']}")
        print(f"      {r['url_wp']}")

    if not apply_mode:
        print("\n🔍 [DRY-RUN] Rien n'est publié. Relancer avec --apply pour générer et poser réellement schémas + image.")
        return

    df_publications = df.copy()
    # H1 non re-scrapé : generer_featured_images() retombe sur Titre quand
    # Contenu_HTML est vide, ce qui est le cas attendu ici (Titre =
    # titre_seo stocké en base = H1 réel de publier_article()).
    df_publications['Contenu_HTML'] = ''

    print("\n--- Étape 1/2 : schémas SVG internes ---")
    nettoyer_et_generer_schemas(df_publications, WP_CONFIG, CONFIG)

    print("\n--- Étape 2/2 : image à la une (carte-titre) ---")
    generer_featured_images(df_publications, client_bq, CONFIG, OPENAI_CONFIG, WP_CONFIG)


if __name__ == "__main__":
    main()
