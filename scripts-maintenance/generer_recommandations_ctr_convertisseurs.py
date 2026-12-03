"""
CME — Recommandations de titre/meta (inspirees des grandes marques du
secteur) pour les pages bien positionnees mais sous-cliquees des 3
sous-silos "convertisseurs a proteger" (Facture Electricite, Contrat
Electricite, Cheque energie -- voir CLAUDE.md "Decoupage autorite vs
conversion", 03/12/2026).

Demande operateur (03/12/2026) : Option 1 du chantier d'optimisation CTR
-- audit lecture seule + liste a traiter manuellement, enrichie d'une
recommandation de titre SEO / meta-description inspiree de la facon dont
les grandes marques du secteur energie en France (EDF, Engie,
TotalEnergies, Enedis, GRDF, Selectra) redigent des snippets SERP
engageants. Explicitement PAS une correction automatique : aucune
ecriture WordPress ni BigQuery ici -- le choix d'appliquer (ou non) une
recommandation reste entierement editorial et manuel, cote operateur
(wp-admin -> RankMath).

Distinct de l'agent ORCAAS existant (agent_orcaas_corriger_seo_technique,
pipeline.py), qui corrige lui-meme en ecriture directe WP-CLI sans
validation humaine (decision du 01/09/2026) -- ce mecanisme est a
l'abandon cote usage depuis octobre 2026 (voir CLAUDE.md "SEO technique
delegue") et n'est volontairement pas reutilise ici.

METHODE :
1) Reprend l'audit CTR deja lance le 03/12/2026
   (auditer_ctr_potentiel_perdu.py --sous-silo=...) : meme fenetre/seuils,
   meme grille de CTR attendu, par IMPORT DIRECT de ctr_attendu() --
   jamais une seconde copie de la grille qui pourrait diverger.
2) Pour chaque page candidate, lit le titre/meta RankMath ACTUELS depuis
   04_pipeline_seo.rankmath_seo_data (deja synchronise, voir
   synchroniser_rankmath() dans pipeline.py) joint a
   02_cleaned.wp_url_mapping -- aucun appel WordPress live necessaire
   pour cette lecture.
3) Appelle l'API Anthropic (meme modele Haiku que le reste du projet)
   pour generer un titre/meta alternatif, avec consigne explicite
   "inspire-toi du style des grandes marques du secteur" + le meme
   garde-fou anti-invention deja utilise par l'agent ORCAAS (jamais de
   chiffre/promesse invente).
4) Affiche un rapport avant/apres, page par page, dans le log --
   rien n'est jamais ecrit nulle part par ce script.

USAGE :
  python3 generer_recommandations_ctr_convertisseurs.py
  python3 generer_recommandations_ctr_convertisseurs.py --jours=180 --top=15 \
      --sous-silo=facture-electricite,contrat-electricite,cheque-energie

Necessite GOOGLE_APPLICATION_CREDENTIALS et ANTHROPIC_API_KEY dans
l'environnement.
"""
import json
import os
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

try:
    import requests
except ImportError:
    sys.exit("❌ requests manquant")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from auditer_ctr_potentiel_perdu import ctr_attendu  # noqa: E402

PROJECT_ID = "seo-data-hub-cme"
MODEL = "claude-haiku-4-5-20251001"

SOUS_SILOS_DEFAUT = ["facture-electricite", "contrat-electricite", "cheque-energie"]

MARQUES_INSPIRATION = "EDF, Engie, TotalEnergies, Enedis, GRDF, Selectra"


def _val_ou_vide(x):
    """Normalise une valeur BigQuery/pandas potentiellement NULL -> None.
    Piege : un NaN flottant (colonne pandas issue d'une valeur NULL
    cote BigQuery) est TRUTHY en Python (seul 0.0 est falsy), donc un
    simple `x or fallback` ne retombe jamais sur le fallback pour un NaN
    -- meme idiome de detection NaN (x != x) que ctr_attendu() /
    auditer_ctr_potentiel_perdu.py, pour rester coherent avec le reste
    du projet plutot que d'importer pandas ici."""
    if x is None:
        return None
    try:
        if x != x:  # NaN
            return None
    except Exception:
        pass
    return x


def parse_args():
    jours = 180
    position_max = 60.0
    impressions_min = 5
    top = 15
    sous_silos = list(SOUS_SILOS_DEFAUT)
    for arg in sys.argv:
        if arg.startswith("--jours="):
            jours = int(arg.split("=", 1)[1])
        elif arg.startswith("--position-max="):
            position_max = float(arg.split("=", 1)[1])
        elif arg.startswith("--impressions-min="):
            impressions_min = int(arg.split("=", 1)[1])
        elif arg.startswith("--top="):
            top = int(arg.split("=", 1)[1])
        elif arg.startswith("--sous-silo="):
            sous_silos = [s.strip() for s in arg.split("=", 1)[1].split(",") if s.strip()]
    return jours, position_max, impressions_min, top, sous_silos


def recuperer_candidats(client, jours, position_max, impressions_min, top, sous_silos):
    query = f"""
        SELECT
            page,
            ANY_VALUE(silo) AS silo,
            ANY_VALUE(sous_silo) AS sous_silo,
            SUM(clics) AS clics,
            SUM(impressions) AS impressions,
            SAFE_DIVIDE(SUM(clics), SUM(impressions)) AS ctr_reel,
            SAFE_DIVIDE(SUM(position * impressions), SUM(impressions)) AS position_moyenne,
            ARRAY_AGG(query ORDER BY impressions DESC LIMIT 1)[OFFSET(0)] AS requete_principale
        FROM `{PROJECT_ID}.01_raw.gsc_queries`
        WHERE date >= DATE_SUB(CURRENT_DATE(), INTERVAL {jours} DAY)
          AND sous_silo IN UNNEST(@sous_silos)
        GROUP BY page
        HAVING impressions >= {impressions_min}
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ArrayQueryParameter("sous_silos", "STRING", sous_silos)]
    )
    df = client.query(query, job_config=job_config).to_dataframe()
    if df.empty:
        return df

    df["ctr_attendu"] = df["position_moyenne"].apply(lambda p: ctr_attendu(p) if p == p else None)
    df["clics_manques_estimes"] = (
        (df["ctr_attendu"] - df["ctr_reel"]) * df["impressions"]
    ).clip(lower=0)

    candidats = df[
        (df["position_moyenne"] <= position_max) & (df["clics_manques_estimes"] > 0)
    ].sort_values("clics_manques_estimes", ascending=False).head(top)
    return candidats


def recuperer_titre_meta_actuels(client, urls):
    """Lit le titre/meta RankMath actuels depuis les tables deja
    synchronisees (rankmath_seo_data + wp_url_mapping) -- jamais d'appel
    WordPress live necessaire pour cette lecture seule."""
    if not urls:
        return {}
    query = f"""
        SELECT m.url, r.rank_math_title, r.rank_math_description, r.rank_math_focus_keyword
        FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r
        JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` m ON m.post_id = r.post_id
        WHERE m.url IN UNNEST(@urls) OR RTRIM(m.url, '/') IN UNNEST(@urls)
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ArrayQueryParameter("urls", "STRING", urls)]
    )
    try:
        df = client.query(query, job_config=job_config).to_dataframe()
    except Exception as e:
        print(f"  ⚠️ Lecture rankmath_seo_data impossible : {e}")
        return {}
    out = {}
    for _, row in df.iterrows():
        out[row["url"]] = {
            "titre": _val_ou_vide(row["rank_math_title"]),
            "meta": _val_ou_vide(row["rank_math_description"]),
            "mot_cle_focus": _val_ou_vide(row["rank_math_focus_keyword"]),
        }
    return out


def generer_recommandation(api_key, url, mot_cle, position, ctr_reel, ctr_attendu_val,
                            clics_manques, titre_actuel, meta_actuelle):
    prompt = (
        "Tu es un redacteur SEO/SERP specialise dans l'energie en France. "
        "Cette page est DEJA bien positionnee sur Google mais recoit beaucoup "
        "moins de clics qu'attendu pour sa position -- le probleme est donc "
        "le snippet (titre + meta-description affiches dans les resultats), "
        "pas le classement.\n\n"
        f"URL : {url}\n"
        f"Mot-cle principal (requete GSC reelle) : {mot_cle or 'non identifie'}\n"
        f"Position moyenne Google : {position:.1f}\n"
        f"CTR reel : {ctr_reel*100:.2f}%   CTR attendu a cette position : {ctr_attendu_val*100:.2f}%\n"
        f"Clics manques estimes sur la periode : {clics_manques:.1f}\n"
        f"Titre SEO actuel : {titre_actuel or 'AUCUN'}\n"
        f"Meta-description actuelle : {meta_actuelle or 'AUCUNE'}\n\n"
        f"Inspire-toi du STYLE de snippet SERP des grandes marques du secteur "
        f"energie en France ({MARQUES_INSPIRATION}) -- benefice concret en "
        "tete, clarte, reassurance (gratuit / sans engagement / officiel), "
        "formulation active -- SANS copier une marque ni un slogan protege, "
        "et SANS jamais inventer de chiffre, pourcentage, prix ou promesse "
        "qui ne serait pas deja etabli par le contexte ci-dessus.\n\n"
        "Genere UN titre SEO (entre 50 et 60 caracteres) ET UNE "
        "meta-description (entre 140 et 160 caracteres), puis explique en "
        "une phrase quelle technique de redaction tu as empruntee a ce "
        "type de marque.\n\n"
        'Reponds UNIQUEMENT avec un JSON strict : '
        '{"titre": "...", "meta": "...", "technique": "..."}'
    )
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={"model": MODEL, "max_tokens": 400, "messages": [{"role": "user", "content": prompt}]},
            timeout=30,
        )
        resp.raise_for_status()
        texte = resp.json()["content"][0]["text"]
        texte_json = texte[texte.find("{"):texte.rfind("}") + 1]
        return json.loads(texte_json)
    except Exception as e:
        return {"erreur": str(e)[:200]}


def main():
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        sys.exit("❌ ANTHROPIC_API_KEY manquant dans l'environnement (ne jamais le coder en dur ici)")

    jours, position_max, impressions_min, top, sous_silos = parse_args()
    client = bigquery.Client(project=PROJECT_ID)

    print(f"🎯 Recommandations CTR (LECTURE SEULE, aucune ecriture) -- sous-silos : {sous_silos}")
    print(f"   Fenetre : {jours}j, position<={position_max}, >={impressions_min} impr., top {top}\n")

    candidats = recuperer_candidats(client, jours, position_max, impressions_min, top, sous_silos)
    if candidats.empty:
        print("✅ Aucune page candidate sur ces seuils.")
        return

    urls = candidats["page"].tolist()
    titres_meta_actuels = recuperer_titre_meta_actuels(client, urls)

    total_manques = 0.0
    for rang, (_, row) in enumerate(candidats.iterrows(), start=1):
        url = row["page"]
        actuel = titres_meta_actuels.get(url, {})
        titre_actuel = actuel.get("titre")
        meta_actuelle = actuel.get("meta")
        mot_cle = actuel.get("mot_cle_focus") or _val_ou_vide(row["requete_principale"])

        reco = generer_recommandation(
            api_key, url, mot_cle, row["position_moyenne"], row["ctr_reel"],
            row["ctr_attendu"], row["clics_manques_estimes"],
            titre_actuel, meta_actuelle,
        )

        total_manques += row["clics_manques_estimes"]
        print(f"\n{'='*90}")
        print(f"#{rang} — {url}")
        print(f"{row['silo']} / {row['sous_silo']} — position {row['position_moyenne']:.1f} — "
              f"CTR reel {row['ctr_reel']*100:.2f}% vs attendu {row['ctr_attendu']*100:.2f}% — "
              f"≈{row['clics_manques_estimes']:.1f} clics manques")
        print(f"Mot-cle : {mot_cle or 'non identifie'}")
        print("\nACTUEL")
        print(f"  Titre : {titre_actuel or 'AUCUN'}")
        print(f"  Meta  : {meta_actuelle or 'AUCUNE'}")
        if "erreur" in reco:
            print(f"\n⚠️ Generation IA impossible : {reco['erreur']}")
            continue
        print("\nRECOMMANDE")
        print(f"  Titre : {reco.get('titre', '')}")
        print(f"  Meta  : {reco.get('meta', '')}")
        print(f"  Technique empruntee : {reco.get('technique', '')}")

    print(f"\n{'='*90}")
    print(f"Total clics manques estimes sur les {len(candidats)} pages listees : {total_manques:.1f} sur {jours}j.")
    print("LECTURE SEULE : aucune ecriture WordPress ni BigQuery -- a appliquer "
          "manuellement en wp-admin/RankMath apres validation editoriale.")


if __name__ == "__main__":
    main()
