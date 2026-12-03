"""
CME — Ajoute 1 colonne a la table leads_convertis (ECRITURE/DDL, PAS
lecture seule -- meme exception documentee que
creer_table_interactions_contenu.py / ajouter_colonne_temps_ms_interactions.py /
ajouter_colonnes_logement_leads.py).

Contexte (03/12/2026) : demande operateur de revenir sur le mini-formulaire
inline "contact-expert-inline" (wordpress-mu-plugins/cme-cta-progressifs.php,
variante 'contact' UNIQUEMENT -- pas 'appel'), de 6 champs/3 ecrans
(24/11/2026, etendu au Pro le 01/12/2026) a 4 champs/2 ecrans : nom et
prenom + telephone (ecran 1, inchange), puis code postal (SIRET/SIREN pour
le Pro, meme cle reutilisee) + un nouveau champ "creneau de rappel" (ecran
2). email/type_logement/statut_occupation sont retires du payload envoye
par le formulaire -- leurs colonnes existantes restent dans le schema
(nullable, aucune migration necessaire, simplement toujours vides pour les
nouveaux leads contact-expert-inline a partir de ce commit, meme logique
que code_postal/email apres la reduction du 24/10/2026).

`creneau_rappel` n'a en revanche JAMAIS existe dans ce schema -- d'ou ce
script. Valeur envoyee par le JS sous forme d'une seule chaine combinee
"<jour> / <heure>" (ex. "Aujourd'hui / 9h-12h"), jour parmi
Aujourd'hui/Demain/Cette semaine, heure parmi 4 plages
(9h-12h/12h-14h/14h-17h/17h-19h) -- choix delibere d'une colonne dediee
STRING plutot que 2 colonnes separees (jour/heure), puisque l'operateur
et l'onglet Sheets n'ont besoin de lire qu'une seule valeur lisible, pas
de filtrer separement sur le jour et l'heure.

STRING, nullable -- les lignes existantes (tous les autres `tool`, et les
anciennes soumissions contact-expert-inline/appel-expert-inline/
appel-header-formulaire/contact-expert-formulaire) restent valides avec
cette colonne a NULL, aucune migration de donnees requise. La variante
'appel' (bouton d'appel, hors perimetre de cette demande) n'enverra jamais
ce champ -- NULL pour elle aussi, par construction, pas une anomalie.

ALTER TABLE ADD COLUMN IF NOT EXISTS -- idempotent, reexecutable sans
risque si la colonne existe deja.

A executer UNE SEULE FOIS, avant tout redeploiement du nouveau payload
cote tracking-api/server.py et cme-cta-progressifs.php -- meme precaution
d'ordre que documentee pour interactions_contenu/temps_ms/type_logement/
statut_occupation (la colonne doit exister avant qu'une insertion ne
tente de l'utiliser, sinon BigQuery rejette la ligne entiere plutot que
de l'accepter avec un champ ignore).

Execution via le pont GitHub Actions (maintenance-a-la-demande.yml) :
necessite GOOGLE_APPLICATION_CREDENTIALS (memes credentials BigQuery que
les scripts habituels).

USAGE :
  python3 ajouter_colonne_creneau_rappel_leads.py
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"
TABLE_REF = f"{PROJECT_ID}.04_pipeline_seo.leads_convertis"


def main():
    client = bigquery.Client(project=PROJECT_ID)

    requete = f"ALTER TABLE `{TABLE_REF}` ADD COLUMN IF NOT EXISTS creneau_rappel STRING"
    print(f"Execution : {requete}")
    job = client.query(requete)
    job.result()
    print("✅ Colonne creneau_rappel presente (ajoutee ou deja existante).")

    table = client.get_table(TABLE_REF)
    print("\nSchema effectif :")
    for champ in table.schema:
        print(f"  - {champ.name} ({champ.field_type})")


if __name__ == "__main__":
    main()
