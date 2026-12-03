"""
CME — Nettoyage d'un lead de test unique (03/12/2026), suite a la simulation
de bout en bout faite par l'operateur apres le deploiement cPanel du retour
au design en 2 tons + reduction a 4 champs/2 ecrans (creneau de rappel) du
mini-formulaire contact-expert-inline (voir CLAUDE.md, section du
03/12/2026). Meme precaution que tous les nettoyages de leads de test
precedents de ce projet (nettoyer_lead_test_2411_demenagement.py, etc.) :
dry-run par defaut, --apply pour executer reellement.

Lead cible (fourni par l'operateur, ligne BigQuery copiee telle quelle) :
  timestamp = 2026-12-03 17:04:03.267514 UTC
  tool      = contact-expert-inline
  prenom    = oussam
  telephone = 0694374991

AUCUNE adresse email n'est utilisee comme filtre ici (et aucune n'est
ecrite dans ce fichier) -- principe absolu du projet (ne jamais coder en
dur une donnee personnelle identifiante dans le repo). Le filtre
tool + telephone (match exact, pas de suffixe necessaire ici -- le numero
fourni par l'operateur porte deja son zero de tete) + fenetre temporelle
large (±15 min autour de l'horodatage donne) suffit amplement a isoler ce
lead precis sans ambiguite.

USAGE :
  python3 nettoyer_lead_test_0312_design2tons.py           # dry-run
  python3 nettoyer_lead_test_0312_design2tons.py --apply   # supprime reellement
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"
TABLE_REF = f"{PROJECT_ID}.04_pipeline_seo.leads_convertis"

TOOL_CIBLE = "contact-expert-inline"
TELEPHONE_CIBLE = "0694374991"
FENETRE_DEBUT = "2026-12-03 16:50:00"
FENETRE_FIN = "2026-12-03 17:20:00"


def main():
    apply_reel = "--apply" in sys.argv
    client = bigquery.Client(project=PROJECT_ID)

    query = f"""
    SELECT timestamp, tool, telephone, prenom, source_post_id, source_page, details, creneau_rappel
    FROM `{TABLE_REF}`
    WHERE tool = @tool_cible
      AND telephone = @tel_cible
      AND timestamp BETWEEN TIMESTAMP(@debut) AND TIMESTAMP(@fin)
    """
    job_config = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("tool_cible", "STRING", TOOL_CIBLE),
        bigquery.ScalarQueryParameter("tel_cible", "STRING", TELEPHONE_CIBLE),
        bigquery.ScalarQueryParameter("debut", "STRING", FENETRE_DEBUT),
        bigquery.ScalarQueryParameter("fin", "STRING", FENETRE_FIN),
    ])
    lignes = list(client.query(query, job_config=job_config).result())

    print(f"{len(lignes)} ligne(s) correspondante(s) trouvee(s) :")
    for l in lignes:
        print(f"  - {l.timestamp} | tool={l.tool} | tel=...{str(l.telephone)[-6:]} | "
              f"post_id={l.source_post_id} | page={l.source_page} | "
              f"creneau_rappel={l.creneau_rappel} | details={l.details}")

    if not lignes:
        print("Rien a supprimer.")
        return

    if len(lignes) != 1:
        print("⚠️ Plus d'une ligne trouvee -- verification manuelle requise avant --apply, "
              "aucune suppression effectuee par securite.")
        return

    if not apply_reel:
        print("\nDry-run : aucune suppression effectuee. Relancer avec --apply pour supprimer reellement.")
        return

    delete_query = f"""
    DELETE FROM `{TABLE_REF}`
    WHERE tool = @tool_cible
      AND telephone = @tel_cible
      AND timestamp BETWEEN TIMESTAMP(@debut) AND TIMESTAMP(@fin)
    """
    job = client.query(delete_query, job_config=job_config)
    job.result()
    print(f"✅ {job.num_dml_affected_rows} ligne(s) supprimee(s).")


if __name__ == "__main__":
    main()
