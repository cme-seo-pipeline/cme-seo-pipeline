"""
CME — Diagnostic chiffre de la regression de trafic signalee par l'operateur
sur le week-end du samedi 05/12/2026 et dimanche 06/12/2026.

Contexte : l'operateur a observe une baisse de trafic "considerable" ce
week-end, mais au moment de la question (06/12) les donnees GSC de ces
2 jours n'etaient pas encore fiables -- CFG.GSC_LAG = 3
(apps-scripts/cme-gsc-to-bq.gs) signifie qu'un jour calendaire n'est
fiable qu'a partir de J+3 (05/12 fiable a partir du 08/12, 06/12 fiable
a partir du 09/12). Cette tache tourne a partir du 09/12 ou apres --
objectif : chiffrer precisement l'ampleur reelle de la regression plutot
que de se fier a une impression, et voir si elle est sitewide (coherent
avec un rollout de la mise a jour core Google de decembre 2026,
pre-annoncee le 24/11 mais pas confirmee en rollout au 06/12) ou
concentree sur un silo/quelques pages precises (coherent avec les causes
internes deja documentees : cannibalisation Gaz/Contrat-Facture non
resolue, 1 canonical residuel casse sur cheque-energie-2026, chantiers
Ahrefs en cours).

LECTURE SEULE -- aucune ecriture, aucune correction. Une seule table
source : `01_raw.gsc_queries` (colonnes date, query, page, clics,
impressions, ctr, position, silo, sous_silo).

Methodologie :
  1. Agrege clics/impressions/position moyenne (ponderee par impressions,
     meme discipline que comparer_bilan_ctr.py/historiser_bilan_ctr_hebdo.py --
     jamais une moyenne arithmetique simple de `position`) pour le
     week-end cible (05-06/12), par silo ET sitewide.
  2. Compare a (a) le week-end immediatement precedent (28-29/11) et
     (b) la moyenne de 4 week-ends precedents (28-29/11, 21-22/11,
     14-15/11, 07-08/11) pour lisser le bruit -- le volume de clics du
     site est encore modeste (CTR global ~0,06%, voir CLAUDE.md), donc un
     seul week-end de reference peut etre lui-meme un outlier.
  3. Calcule l'ecart en % (clics, impressions, position) entre le
     week-end cible et chacune des deux references.
  4. Identifie, par PAGE, le delta de clics entre le week-end cible et la
     moyenne des 4 week-ends de reference -- trie par delta croissant
     (les plus gros reculs en tete) pour isoler ce qui explique le plus
     la variation, si elle existe.

Usage :
  python3 diagnostiquer_regression_weekend_0512.py
"""
import sys

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("❌ google-cloud-bigquery manquant")

PROJECT_ID = "seo-data-hub-cme"

WEEKEND_CIBLE = ["2026-12-05", "2026-12-06"]
WEEKEND_PRECEDENT = ["2026-11-28", "2026-11-29"]
WEEKENDS_REFERENCE_4 = [
    ("2026-11-28", "2026-11-29"),
    ("2026-11-21", "2026-11-22"),
    ("2026-11-14", "2026-11-15"),
    ("2026-11-07", "2026-11-08"),
]
TOUTES_DATES_REFERENCE = [d for paire in WEEKENDS_REFERENCE_4 for d in paire]


def fmt_pct(nouveau, ancien):
    if ancien in (0, None) or ancien != ancien:
        return "—"
    return f"{100.0 * (nouveau - ancien) / ancien:+.1f}%"


def main():
    client = bigquery.Client(project=PROJECT_ID)

    print("=" * 100)
    print("DIAGNOSTIC REGRESSION WEEK-END 05-06/12/2026")
    print("=" * 100)
    print(f"Week-end cible            : {WEEKEND_CIBLE}")
    print(f"Week-end precedent        : {WEEKEND_PRECEDENT}")
    print(f"4 week-ends de reference  : {WEEKENDS_REFERENCE_4}")
    print()

    # --- 1. Agrege sitewide + par silo, pour le week-end cible, le
    # week-end precedent, et chacun des 4 week-ends de reference
    # (labellises explicitement) ---
    q = f"""
        WITH labelled AS (
            SELECT
                date, silo, clics, impressions, position,
                CASE
                    WHEN date IN ({', '.join(f"DATE('{d}')" for d in WEEKEND_CIBLE)})
                        THEN 'cible_05_06_12'
                    WHEN date IN ({', '.join(f"DATE('{d}')" for d in WEEKENDS_REFERENCE_4[0])})
                        THEN 'ref_28_29_11'
                    WHEN date IN ({', '.join(f"DATE('{d}')" for d in WEEKENDS_REFERENCE_4[1])})
                        THEN 'ref_21_22_11'
                    WHEN date IN ({', '.join(f"DATE('{d}')" for d in WEEKENDS_REFERENCE_4[2])})
                        THEN 'ref_14_15_11'
                    WHEN date IN ({', '.join(f"DATE('{d}')" for d in WEEKENDS_REFERENCE_4[3])})
                        THEN 'ref_07_08_11'
                    ELSE NULL
                END AS periode
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE date IN ({', '.join(
                f"DATE('{d}')" for d in (WEEKEND_CIBLE + TOUTES_DATES_REFERENCE)
            )})
        )
        SELECT
            periode,
            silo,
            SUM(clics) AS clics,
            SUM(impressions) AS impressions,
            SAFE_DIVIDE(SUM("position" * impressions), NULLIF(SUM(impressions), 0)) AS position_moyenne
        FROM labelled
        WHERE periode IS NOT NULL
        GROUP BY periode, silo
        ORDER BY periode, silo
    """
    try:
        df = client.query(q).to_dataframe()
    except Exception as e:
        sys.exit(f"❌ Erreur BigQuery (agrege par silo/periode) : {e}")

    if df.empty:
        print("⚠️ Aucune ligne GSC trouvee sur l'ensemble des dates demandees — "
              "soit le sync n'a pas encore tourne pour ces dates, soit la table "
              "est vide sur cette fenetre. Diagnostic impossible en l'etat.")
        return

    # Totaux sitewide par periode
    tot = df.groupby("periode").agg(
        clics=("clics", "sum"),
        impressions=("impressions", "sum"),
    ).reset_index()
    # position moyenne sitewide ponderee (recalculee a partir des lignes brutes, pas une moyenne de moyennes)
    pos_tot = df.groupby("periode").apply(
        lambda g: (g["position_moyenne"] * g["impressions"]).sum() / g["impressions"].sum()
        if g["impressions"].sum() else float("nan")
    ).rename("position_moyenne").reset_index()
    tot = tot.merge(pos_tot, on="periode")

    def get_tot(label):
        row = tot[tot["periode"] == label]
        if row.empty:
            return {"clics": 0, "impressions": 0, "position_moyenne": float("nan")}
        r = row.iloc[0]
        return {"clics": int(r["clics"]), "impressions": int(r["impressions"]),
                "position_moyenne": r["position_moyenne"]}

    cible = get_tot("cible_05_06_12")
    prec = get_tot("ref_28_29_11")
    refs = [get_tot(f"ref_{s}") for s in ["28_29_11", "21_22_11", "14_15_11", "07_08_11"]]
    refs_presentes = [r for r in refs if r["impressions"] > 0 or r["clics"] > 0]
    if refs_presentes:
        moy_clics = sum(r["clics"] for r in refs_presentes) / len(refs_presentes)
        moy_impr = sum(r["impressions"] for r in refs_presentes) / len(refs_presentes)
        positions_valides = [r["position_moyenne"] for r in refs_presentes if r["position_moyenne"] == r["position_moyenne"]]
        moy_pos = sum(positions_valides) / len(positions_valides) if positions_valides else float("nan")
    else:
        moy_clics = moy_impr = 0
        moy_pos = float("nan")

    print("-" * 100)
    print("BILAN SITEWIDE")
    print("-" * 100)
    print(f"{'Periode':<28}{'Clics':>10}{'Impressions':>14}{'Pos.moy':>10}")
    print(f"{'Cible (05-06/12)':<28}{cible['clics']:>10}{cible['impressions']:>14}"
          f"{cible['position_moyenne']:>10.1f}")
    print(f"{'Precedent (28-29/11)':<28}{prec['clics']:>10}{prec['impressions']:>14}"
          f"{prec['position_moyenne']:>10.1f}")
    for i, r in enumerate(refs):
        label = ["28-29/11", "21-22/11", "14-15/11", "07-08/11"][i]
        pos = f"{r['position_moyenne']:.1f}" if r["position_moyenne"] == r["position_moyenne"] else "—"
        print(f"  (ref individuelle {label:<10}){r['clics']:>10}{r['impressions']:>14}{pos:>10}")
    print(f"{'Moyenne des 4 ref.':<28}{moy_clics:>10.1f}{moy_impr:>14.1f}"
          f"{moy_pos:>10.1f}" if moy_pos == moy_pos else
          f"{'Moyenne des 4 ref.':<28}{moy_clics:>10.1f}{moy_impr:>14.1f}{'—':>10}")
    print()
    print(f"Ecart clics  cible vs precedent        : {fmt_pct(cible['clics'], prec['clics'])}")
    print(f"Ecart clics  cible vs moyenne 4 ref.    : {fmt_pct(cible['clics'], moy_clics)}")
    print(f"Ecart impr.  cible vs precedent         : {fmt_pct(cible['impressions'], prec['impressions'])}")
    print(f"Ecart impr.  cible vs moyenne 4 ref.     : {fmt_pct(cible['impressions'], moy_impr)}")
    if cible["position_moyenne"] == cible["position_moyenne"] and prec["position_moyenne"] == prec["position_moyenne"]:
        print(f"Delta position moy. cible vs precedent  : {cible['position_moyenne'] - prec['position_moyenne']:+.1f}")
    if cible["position_moyenne"] == cible["position_moyenne"] and moy_pos == moy_pos:
        print(f"Delta position moy. cible vs moyenne 4r : {cible['position_moyenne'] - moy_pos:+.1f}")
    print()

    # --- 2. Par silo ---
    print("-" * 100)
    print("BILAN PAR SILO")
    print("-" * 100)
    silos = sorted(df["silo"].dropna().unique())
    print(f"{'Silo':<28}{'Clics cible':>12}{'Clics prec.':>12}{'Clics moy.4ref':>15}"
          f"{'Ecart vs prec.':>16}{'Ecart vs moy.4r':>17}")
    for silo in silos:
        d = df[df["silo"] == silo]

        def get(label):
            row = d[d["periode"] == label]
            return int(row["clics"].sum()) if not row.empty else 0

        c_cible = get("cible_05_06_12")
        c_prec = get("ref_28_29_11")
        c_refs = [get(f"ref_{s}") for s in ["28_29_11", "21_22_11", "14_15_11", "07_08_11"]]
        c_moy = sum(c_refs) / 4.0
        print(f"{str(silo):<28}{c_cible:>12}{c_prec:>12}{c_moy:>15.1f}"
              f"{fmt_pct(c_cible, c_prec):>16}{fmt_pct(c_cible, c_moy):>17}")
    print()

    # --- 3. Par page : delta cible vs moyenne des 4 week-ends de reference ---
    print("-" * 100)
    print("TOP PAGES — plus gros reculs de clics (cible vs moyenne des 4 week-ends de reference)")
    print("-" * 100)
    q_pages = f"""
        WITH labelled AS (
            SELECT
                page, silo, sous_silo, clics, impressions,
                CASE
                    WHEN date IN ({', '.join(f"DATE('{d}')" for d in WEEKEND_CIBLE)})
                        THEN 'cible'
                    WHEN date IN ({', '.join(f"DATE('{d}')" for d in TOUTES_DATES_REFERENCE)})
                        THEN 'reference'
                    ELSE NULL
                END AS periode
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE date IN ({', '.join(
                f"DATE('{d}')" for d in (WEEKEND_CIBLE + TOUTES_DATES_REFERENCE)
            )})
        )
        SELECT page, ANY_VALUE(silo) AS silo, ANY_VALUE(sous_silo) AS sous_silo,
               SUM(IF(periode = 'cible', clics, 0)) AS clics_cible,
               SUM(IF(periode = 'reference', clics, 0)) AS clics_reference_total,
               SUM(IF(periode = 'cible', impressions, 0)) AS impressions_cible,
               SUM(IF(periode = 'reference', impressions, 0)) AS impressions_reference_total
        FROM labelled
        WHERE periode IS NOT NULL
        GROUP BY page
    """
    try:
        df_pages = client.query(q_pages).to_dataframe()
    except Exception as e:
        print(f"⚠️ Erreur BigQuery (par page) : {e}")
        df_pages = None

    if df_pages is not None and not df_pages.empty:
        df_pages["clics_reference_moy_weekend"] = df_pages["clics_reference_total"] / 4.0
        df_pages["impressions_reference_moy_weekend"] = df_pages["impressions_reference_total"] / 4.0
        df_pages["delta_clics"] = df_pages["clics_cible"] - df_pages["clics_reference_moy_weekend"]
        # Ne garder que les pages avec un minimum de signal (impressions reference >= 5
        # en moyenne par week-end, sinon le "delta" n'est que du bruit sur du quasi-zero)
        df_signal = df_pages[df_pages["impressions_reference_moy_weekend"] >= 3].copy()
        df_signal = df_signal.sort_values("delta_clics")
        print(f"{'Page':<75}{'Silo':<14}{'ClicsCible':>11}{'ClicsRef(moy/we)':>18}{'Delta':>8}")
        for _, r in df_signal.head(25).iterrows():
            page_courte = str(r["page"]).replace("https://www.comprendre-mon-energie.fr", "")
            if len(page_courte) > 73:
                page_courte = page_courte[:70] + "..."
            print(f"{page_courte:<75}{str(r['silo'])[:12]:<14}{r['clics_cible']:>11.0f}"
                  f"{r['clics_reference_moy_weekend']:>18.1f}{r['delta_clics']:>8.1f}")
        print()
        total_delta_negatif = df_signal[df_signal["delta_clics"] < 0]["delta_clics"].sum()
        total_delta_positif = df_signal[df_signal["delta_clics"] > 0]["delta_clics"].sum()
        print(f"Somme des deltas negatifs (pages avec signal >=3 impr/we en reference) : {total_delta_negatif:.1f}")
        print(f"Somme des deltas positifs (meme filtre)                                 : {total_delta_positif:.1f}")
        nb_pages_avec_recul = (df_signal["delta_clics"] < 0).sum()
        nb_pages_total_signal = len(df_signal)
        print(f"Pages avec un recul de clics (sur {nb_pages_total_signal} pages avec signal) : {nb_pages_avec_recul}")
    else:
        print("⚠️ Aucune ligne page trouvee.")

    print("\nTermine.")


if __name__ == "__main__":
    main()
