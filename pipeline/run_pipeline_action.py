"""Point d'entree autonome pour GitHub Actions -- remplace l'endpoint Flask /run de server.py pour l'execution planifiee."""
import sys
import anti_dup_seo
from pipeline import run_pipeline

if __name__ == "__main__":
    force = "--force" in sys.argv
    try:
        resultat = run_pipeline(force=force)
    except Exception as e:
        print(f"Erreur pipeline : {e}")
        sys.exit(1)
    if resultat == 0:
        if getattr(anti_dup_seo, "QUOTA_ALREADY_MET", False):
            print("Quota quotidien deja complet aujourd'hui : sortie propre (exit 0).")
            sys.exit(0)
        print("Aucun article publie : run considere en echec")
        sys.exit(1)
