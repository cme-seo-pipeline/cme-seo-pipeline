"""
CME — Bilan complet de la campagne de conversion (01/12/2026), lecture
seule. Demande operateur explicite : extraire des indicateurs pour la
production journaliere a partir de la data reellement accumulee depuis le
lancement du tracking de conversion -- score par silo, impact du style
editorial (angle transactionnel vs informationnel), emplacement optimal
et nombre optimal de formulaires -- avec un doute assume des le depart
("j'espere qu'il y ait de la data suffisante") : chaque section rapporte
EXPLICITEMENT son volume avant toute lecture du chiffre, pour ne pas sur-
interpreter un echantillon trop faible.

Sources (toutes dans seo-data-hub-cme, lecture seule, aucune ecriture) :
- `04_pipeline_seo.interactions_contenu` (cree 26/10/2026) : funnel
  form_vu/form_etape/form_abandon par variante ('contact'/'appel', stocke
  dans la colonne `cible` depuis le 01/11/2026), `position_contenu`
  (numero d'occurrence du formulaire pour les evenements form_*, position
  en mots pour clic_contenu/lecture_position), `temps_ms` (ajoute
  01/11/2026), `silo` (slug, ex. 'gaz'/'electricite'/'aide-energetique'/
  'solaire'/'renovation-energetique' -- confirme par
  verifier_volume_interactions_contenu.py le 29/10, coherent entre tous
  les types d'evenement).
- `04_pipeline_seo.leads_convertis` : vrais leads, par `tool`
  ('contact-expert-inline', 'appel-expert-inline',
  'appel-header-formulaire', 'contact-expert-formulaire',
  'appel-telephone'), avec `source_post_id`/`source_page`.
- `04_pipeline_seo.historique_publications` : `post_id` (INT64),
  `silo`/`sous_silo_strategique` (libelles affiches, ex. "4. Solaire"),
  `date_publication` -- jointure via SAFE_CAST(source_post_id AS INT64)
  pour recuperer le sous-silo et la date de publication de chaque article
  concerne par un lead/une interaction.

Chronologie exploitee (voir CLAUDE.md pour le detail complet) :
- Angle editorial : transactionnel force sur 7 sous-silos (5 Solaire +
  Aide pompe a chaleur + Aide isolation) jusqu'au 13/11/2026 inclus,
  informationnel partout ailleurs et partout depuis -- comparaison
  naturelle avant/apres pour CES 7 sous-silos uniquement.
- Cadence de placement : ~230 mots (lancement 22/10) puis 300/200(jusqu'a
  1100)/400 mots, plafonne a 7 occurrences, depuis le 04/11/2026 --
  inchangee depuis. `position_contenu` des evenements form_* = numero
  d'occurrence (1er, 2e, 3e... formulaire rencontre dans l'article), pas
  un nombre de mots brut.
- Nombre de champs/ecrans : variante 'contact' passee de 2 champs/1 ecran
  (04/11-23/11) a 6 champs/3 ecrans (depuis le 24/11/2026) -- variante
  'appel' et popup header INCHANGES (2 champs/1 ecran) sur toute la
  periode, utilisables comme reference stable.

USAGE :
  python3 bilan_campagne_formulaires_0112.py
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"
DATASET = "04_pipeline_seo"
IC = f"`{PROJECT_ID}.{DATASET}.interactions_contenu`"
LC = f"`{PROJECT_ID}.{DATASET}.leads_convertis`"
HP = f"`{PROJECT_ID}.{DATASET}.historique_publications`"

SOUS_SILOS_TRANSACTIONNEL = [
    "Kit solaire", "Panneaux solaires", "Batterie panneaux solaires",
    "Système solaire combiné", "Chauffe-eau solaire",
    "Aide pompe à chaleur", "Aide isolation",
]
DATE_FIN_ANGLE_TRANSACTIONNEL = "2026-11-13"
DATE_CHANGEMENT_CHAMPS = "2026-11-24"

SEP = "=" * 78


def run(client, titre, sql):
    print(f"\n{SEP}\n{titre}\n{SEP}")
    try:
        df = client.query(sql).to_dataframe()
    except Exception as e:
        print(f"  ⚠️ Erreur requête : {e}")
        return None
    if df.empty:
        print("  (aucune ligne)")
        return df
    with __import__("pandas").option_context("display.max_rows", 60, "display.width", 160):
        print(df.to_string(index=False))
    return df


def main():
    client = bigquery.Client(project=PROJECT_ID)

    # ------------------------------------------------------------------
    # 0. SUFFISANCE DES DONNÉES — à lire avant toute autre section
    # ------------------------------------------------------------------
    run(client, "0a. Volume quotidien interactions_contenu par type_evenement (plage complète)", f"""
        SELECT DATE(timestamp) AS jour, type_evenement, COUNT(*) AS n
        FROM {IC}
        GROUP BY jour, type_evenement
        ORDER BY jour, type_evenement
    """)

    run(client, "0b. Volume total interactions_contenu par type_evenement + variante (cible)", f"""
        SELECT type_evenement, COALESCE(NULLIF(cible, ''), '(vide)') AS variante, COUNT(*) AS n,
               MIN(DATE(timestamp)) AS premiere_date, MAX(DATE(timestamp)) AS derniere_date
        FROM {IC}
        GROUP BY type_evenement, variante
        ORDER BY type_evenement, variante
    """)

    run(client, "0c. Volume total leads_convertis par tool (les 5 outils de ce chantier)", f"""
        SELECT tool, COUNT(*) AS n,
               MIN(DATE(timestamp)) AS premiere_date, MAX(DATE(timestamp)) AS derniere_date
        FROM {LC}
        WHERE tool IN ('contact-expert-inline','appel-expert-inline',
                       'appel-header-formulaire','contact-expert-formulaire',
                       'appel-telephone')
        GROUP BY tool
        ORDER BY n DESC
    """)

    # ------------------------------------------------------------------
    # 1. SCORE PAR SILO
    # ------------------------------------------------------------------
    run(client, "1a. Funnel formulaire (form_vu -> termine) par silo x variante", f"""
        SELECT silo, cible AS variante,
               COUNTIF(type_evenement = 'form_vu') AS vus,
               COUNTIF(type_evenement = 'form_etape' AND etape = 'termine') AS termines,
               COUNTIF(type_evenement = 'form_abandon') AS abandons,
               ROUND(SAFE_DIVIDE(
                 COUNTIF(type_evenement = 'form_etape' AND etape = 'termine'),
                 COUNTIF(type_evenement = 'form_vu')
               ) * 100, 1) AS taux_completion_pct
        FROM {IC}
        WHERE type_evenement IN ('form_vu','form_etape','form_abandon')
          AND silo != ''
        GROUP BY silo, variante
        ORDER BY silo, variante
    """)

    run(client, "1b. Vrais leads par silo (jointure source_post_id -> historique_publications)", f"""
        SELECT COALESCE(hp.silo, '(article inconnu / post_id non résolu)') AS silo,
               lc.tool, COUNT(*) AS n_leads
        FROM {LC} lc
        LEFT JOIN {HP} hp ON SAFE_CAST(lc.source_post_id AS INT64) = hp.post_id
        WHERE lc.tool IN ('contact-expert-inline','appel-expert-inline',
                          'appel-header-formulaire','contact-expert-formulaire')
        GROUP BY silo, lc.tool
        ORDER BY silo, n_leads DESC
    """)

    # ------------------------------------------------------------------
    # 2. STYLE DE RÉDACTION — angle transactionnel (avant 13/11) vs
    #    informationnel, sur les 7 sous-silos concernés par ce changement
    # ------------------------------------------------------------------
    sous_silos_sql = ", ".join(f"'{s}'" for s in SOUS_SILOS_TRANSACTIONNEL)
    run(client, "2a. Articles publiés dans les 7 sous-silos concernés, par angle (avant/après 13/11)", f"""
        SELECT sous_silo_strategique,
               CASE WHEN date_publication < TIMESTAMP('{DATE_FIN_ANGLE_TRANSACTIONNEL}')
                    THEN 'transactionnel (avant 13/11)' ELSE 'informationnel (depuis 13/11)' END AS angle,
               COUNT(*) AS nb_articles,
               MIN(DATE(date_publication)) AS premiere_pub, MAX(DATE(date_publication)) AS derniere_pub
        FROM {HP}
        WHERE sous_silo_strategique IN ({sous_silos_sql})
        GROUP BY sous_silo_strategique, angle
        ORDER BY sous_silo_strategique, angle
    """)

    run(client, "2b. Funnel formulaire par angle éditorial (jointure interactions_contenu -> historique_publications)", f"""
        SELECT
          CASE WHEN hp.sous_silo_strategique IN ({sous_silos_sql})
                    AND hp.date_publication < TIMESTAMP('{DATE_FIN_ANGLE_TRANSACTIONNEL}')
               THEN 'transactionnel (7 sous-silos, avant 13/11)'
               WHEN hp.sous_silo_strategique IN ({sous_silos_sql})
               THEN 'informationnel (7 sous-silos, depuis 13/11)'
               ELSE 'autres sous-silos (toujours informationnel)' END AS groupe_angle,
          COUNTIF(ic.type_evenement = 'form_vu') AS vus,
          COUNTIF(ic.type_evenement = 'form_etape' AND ic.etape = 'termine') AS termines,
          ROUND(SAFE_DIVIDE(
            COUNTIF(ic.type_evenement = 'form_etape' AND ic.etape = 'termine'),
            COUNTIF(ic.type_evenement = 'form_vu')
          ) * 100, 1) AS taux_completion_pct
        FROM {IC} ic
        LEFT JOIN {HP} hp ON SAFE_CAST(ic.source_post_id AS INT64) = hp.post_id
        WHERE ic.type_evenement IN ('form_vu','form_etape')
        GROUP BY groupe_angle
        ORDER BY groupe_angle
    """)

    run(client, "2c. Vrais leads par angle éditorial (même classification)", f"""
        SELECT
          CASE WHEN hp.sous_silo_strategique IN ({sous_silos_sql})
                    AND hp.date_publication < TIMESTAMP('{DATE_FIN_ANGLE_TRANSACTIONNEL}')
               THEN 'transactionnel (7 sous-silos, avant 13/11)'
               WHEN hp.sous_silo_strategique IN ({sous_silos_sql})
               THEN 'informationnel (7 sous-silos, depuis 13/11)'
               ELSE 'autres sous-silos (toujours informationnel)' END AS groupe_angle,
          COUNT(*) AS n_leads
        FROM {LC} lc
        LEFT JOIN {HP} hp ON SAFE_CAST(lc.source_post_id AS INT64) = hp.post_id
        WHERE lc.tool IN ('contact-expert-inline','appel-expert-inline')
        GROUP BY groupe_angle
        ORDER BY groupe_angle
    """)

    # ------------------------------------------------------------------
    # 3. EMPLACEMENT OPTIMAL — complétion par numéro d'occurrence du
    #    formulaire (1er/2e/3e... rencontré dans l'article)
    # ------------------------------------------------------------------
    run(client, "3a. Complétion par numéro d'occurrence du formulaire (position_contenu) x variante", f"""
        SELECT cible AS variante, position_contenu AS numero_occurrence,
               COUNTIF(type_evenement = 'form_vu') AS vus,
               COUNTIF(type_evenement = 'form_etape' AND etape = 'termine') AS termines,
               ROUND(SAFE_DIVIDE(
                 COUNTIF(type_evenement = 'form_etape' AND etape = 'termine'),
                 COUNTIF(type_evenement = 'form_vu')
               ) * 100, 1) AS taux_completion_pct
        FROM {IC}
        WHERE type_evenement IN ('form_vu','form_etape')
          AND position_contenu > 0
        GROUP BY variante, numero_occurrence
        ORDER BY variante, numero_occurrence
    """)

    run(client, "3b. Vitesse de lecture réelle (jalons lecture_position, mots vs temps_ms)", f"""
        SELECT position_contenu AS mots_lus,
               COUNT(*) AS n_jalons,
               ROUND(AVG(temps_ms) / 1000, 1) AS temps_moyen_s,
               ROUND(APPROX_QUANTILES(temps_ms, 2)[OFFSET(1)] / 1000, 1) AS temps_median_s
        FROM {IC}
        WHERE type_evenement = 'lecture_position'
          AND temps_ms IS NOT NULL AND temps_ms > 0
        GROUP BY mots_lus
        ORDER BY mots_lus
    """)

    # ------------------------------------------------------------------
    # 4. NOMBRE OPTIMAL DE CHAMPS/ÉCRANS — avant/après 24/11 (variante
    #    'contact' seule concernée ; 'appel' sert de référence stable)
    # ------------------------------------------------------------------
    run(client, "4a. Funnel 'contact' avant vs après le 24/11 (2 champs/1 écran -> 6 champs/3 écrans)", f"""
        SELECT
          CASE WHEN DATE(timestamp) < '{DATE_CHANGEMENT_CHAMPS}'
               THEN 'avant 24/11 (2 champs, 1 écran)' ELSE 'depuis 24/11 (6 champs, 3 écrans)' END AS periode,
          COUNTIF(type_evenement = 'form_vu') AS vus,
          COUNTIF(type_evenement = 'form_etape' AND etape = 'termine') AS termines,
          COUNTIF(type_evenement = 'form_abandon') AS abandons,
          ROUND(SAFE_DIVIDE(
            COUNTIF(type_evenement = 'form_etape' AND etape = 'termine'),
            COUNTIF(type_evenement = 'form_vu')
          ) * 100, 1) AS taux_completion_pct
        FROM {IC}
        WHERE cible = 'contact' AND type_evenement IN ('form_vu','form_etape','form_abandon')
        GROUP BY periode
        ORDER BY periode
    """)

    run(client, "4b. Détail par étape, variante 'contact', depuis le 24/11 uniquement (où abandonne-t-on ?)", f"""
        SELECT etape, COUNT(*) AS n
        FROM {IC}
        WHERE cible = 'contact' AND type_evenement = 'form_etape'
          AND DATE(timestamp) >= '{DATE_CHANGEMENT_CHAMPS}'
        GROUP BY etape
        ORDER BY CASE etape WHEN '0' THEN 0 WHEN '1' THEN 1 WHEN '2' THEN 2 WHEN 'termine' THEN 3 ELSE 9 END
    """)

    run(client, "4c. Référence stable : funnel variante 'appel' (2 champs/1 écran, inchangé toute la période)", f"""
        SELECT
          CASE WHEN DATE(timestamp) < '{DATE_CHANGEMENT_CHAMPS}' THEN 'avant 24/11' ELSE 'depuis 24/11' END AS periode,
          COUNTIF(type_evenement = 'form_vu') AS vus,
          COUNTIF(type_evenement = 'form_etape' AND etape = 'termine') AS termines,
          ROUND(SAFE_DIVIDE(
            COUNTIF(type_evenement = 'form_etape' AND etape = 'termine'),
            COUNTIF(type_evenement = 'form_vu')
          ) * 100, 1) AS taux_completion_pct
        FROM {IC}
        WHERE cible = 'appel' AND type_evenement IN ('form_vu','form_etape')
        GROUP BY periode
        ORDER BY periode
    """)

    run(client, "4d. Vrais leads contact-expert-inline, avant vs depuis le 24/11 (comptage brut, sanity-check)", f"""
        SELECT
          CASE WHEN DATE(timestamp) < '{DATE_CHANGEMENT_CHAMPS}' THEN 'avant 24/11' ELSE 'depuis 24/11' END AS periode,
          COUNT(*) AS n_leads,
          COUNTIF(email != '') AS avec_email,
          COUNTIF(code_postal != '') AS avec_code_postal
        FROM {LC}
        WHERE tool = 'contact-expert-inline'
        GROUP BY periode
        ORDER BY periode
    """)

    print(f"\n{SEP}\nFIN DU BILAN\n{SEP}")


if __name__ == "__main__":
    main()
