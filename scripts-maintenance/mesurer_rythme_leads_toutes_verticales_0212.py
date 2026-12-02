"""
CME — Mesure du rythme REEL de leads, toutes verticales confondues
(grand public Gaz/Electricite/Aide Energetique/Solaire/Renovation,
sous-silos Pro B2B, tous outils de capture confondus), demandee par
l'operateur le 02/12/2026 pour chiffrer un objectif de leads/jour avant
un demarchage de partenaires.

LECTURE SEULE. Necessite GOOGLE_APPLICATION_CREDENTIALS dans l'environnement
(deja fourni par le runner GitHub Actions du pont maintenance-a-la-demande.yml).

Fenetre : 30 derniers jours (assez large pour lisser le bruit jour a jour,
mais assez recente pour refleter les chantiers CTA/reskin deployes fin
novembre/debut decembre).
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"
FENETRE_JOURS = 30


def main():
    client = bigquery.Client(project=PROJECT_ID)

    print("=" * 70)
    print(f"RYTHME DE LEADS, TOUTES VERTICALES -- {FENETRE_JOURS} derniers jours")
    print("=" * 70)

    # 1. Total + par outil
    df_outils = client.query(f"""
        SELECT
            tool,
            COUNT(*) AS nb_leads,
            ROUND(COUNT(*) / {FENETRE_JOURS}, 2) AS leads_par_jour
        FROM `{PROJECT_ID}.04_pipeline_seo.leads_convertis`
        WHERE timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {FENETRE_JOURS} DAY)
        GROUP BY tool
        ORDER BY nb_leads DESC
    """).to_dataframe()
    print("\n--- Par outil de capture ---")
    print(df_outils.to_string(index=False) if not df_outils.empty else "(aucune ligne)")

    total = int(df_outils["nb_leads"].sum()) if not df_outils.empty else 0
    print(f"\n>>> TOTAL toutes verticales/tous outils : {total} leads sur {FENETRE_JOURS}j "
          f"=> {round(total/FENETRE_JOURS, 2)} leads/jour en moyenne.")

    # 2. Par silo (extrait du 1er segment de l'URL source_page), uniquement
    #    pour les outils qui portent une URL d'article (exclut appel-telephone
    #    generique et contact-expert-formulaire, page autonome sans silo).
    df_silo = client.query(f"""
        SELECT
            REGEXP_EXTRACT(source_page, r'comprendre-mon-energie\\.fr/([a-z0-9-]+)/') AS silo_slug,
            tool,
            COUNT(*) AS nb_leads
        FROM `{PROJECT_ID}.04_pipeline_seo.leads_convertis`
        WHERE timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {FENETRE_JOURS} DAY)
          AND source_page IS NOT NULL AND source_page != ''
        GROUP BY silo_slug, tool
        ORDER BY nb_leads DESC
    """).to_dataframe()
    print("\n--- Par silo (1er segment d'URL) x outil ---")
    print(df_silo.to_string(index=False) if not df_silo.empty else "(aucune ligne avec source_page)")

    # 3. Sous-silos Pro specifiquement (2e segment se terminant par -pro)
    df_pro = client.query(f"""
        SELECT
            REGEXP_EXTRACT(source_page, r'comprendre-mon-energie\\.fr/[a-z0-9-]+/([a-z0-9-]+-pro)/') AS sous_silo_pro,
            COUNT(*) AS nb_leads
        FROM `{PROJECT_ID}.04_pipeline_seo.leads_convertis`
        WHERE timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {FENETRE_JOURS} DAY)
          AND REGEXP_CONTAINS(source_page, r'-pro/')
        GROUP BY sous_silo_pro
        ORDER BY nb_leads DESC
    """).to_dataframe()
    print("\n--- Sous-silos Pro (B2B) specifiquement ---")
    print(df_pro.to_string(index=False) if not df_pro.empty else "(0 lead sur un sous-silo Pro -- attendu, quota tout juste etendu le 01/12)")

    # 4. Tendance : 7 derniers jours vs 7 jours precedents (les reskin/Niveau2
    #    CTA ont ete deployes le 01/12 -- trop recent pour un vrai avant/apres,
    #    mais utile pour voir si une tendance se dessine deja)
    df_tendance = client.query(f"""
        SELECT
            CASE
                WHEN timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY) THEN '7 derniers jours'
                WHEN timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 14 DAY) THEN '7 jours precedents'
                ELSE 'plus ancien'
            END AS fenetre,
            COUNT(*) AS nb_leads
        FROM `{PROJECT_ID}.04_pipeline_seo.leads_convertis`
        WHERE timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 14 DAY)
        GROUP BY fenetre
    """).to_dataframe()
    print("\n--- Tendance recente (7j vs 7j precedents) ---")
    print(df_tendance.to_string(index=False) if not df_tendance.empty else "(aucune ligne)")

    print("\n" + "=" * 70)
    print("Fin.")


if __name__ == "__main__":
    main()
