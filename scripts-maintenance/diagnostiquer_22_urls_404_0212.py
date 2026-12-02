"""
CME — Diagnostic d'un 3e lot de 404 signale par l'operateur le 02/12/2026,
cette fois via le dashboard "Pages explorees" d'Ahrefs (capture d'ecran,
52 pages en 404 au total cote Ahrefs, 22 URLs transmises ici) -- pas un
export CSV comme les lots precedents (02/11, 25/11 x2). L'operateur
soupconne du backlinking spam comme origine et demande (a) une
RE-verification complete (pas une simple reprise de la conclusion du
25/11 "ca ne vient pas de notre maillage"), (b) des propositions de
redirections 301, (c) une reponse sur l'impact SEO reel de ces liens
casses.

Les 22 URLs :
  1.  /politique-de-confidentialite/
  2.  /simulateur-aides-renovation-2026-calculez-votre-reste-a-charge-0-en-2-min/feed/
  3.  /uncategorized/heures-creuses-electricite-fonctionnement-0905/
  4.  /uncategorized/heures-pleines-creuses-fonctionnement-0905/
  5.  /aides-de-letat-thermostats-connectes/
  6.  /uncategorized/transfert-contrat-electricite-demenagement/
  7.  /aide-energetique/prime-energie/prime-energie-cee-comment-ca-marche/
  8.  /uncategorized/isolation-toiture-aides-financieres-demarches/
  9.  /uncategorized/fonctionnement-chaudiere-gaz-0902-2/
  10. /uncategorized/eco-ptz-fonctionnement-pret-sans-interet/
  11. /aide-energetique/tva-reduite/tva-reduite-conditions-application/
  12. /uncategorized/tarif-bleu-edf-vs-autres-fournisseurs/
  13. /uncategorized/bouteille-gaz-propane-fonctionnement/
  14. /uncategorized/tva-reduite-conditions-application/   (MEME slug que #11, chemin different)
  15. /aide-energetique/maprime-renov/
  16. /prix-de-kwh-en-france-2026/feed/
  17. /coupure-delectricite-guide-et-solutions/
  18. /demenagement-electricite-mise-en-service/
  19. /production-eolienne/
  20. /engie/
  21. /cgi-bin/                                            (probable sonde de scanner, pas du contenu)
  22. /alpiq/

Particularites inedites par rapport aux lots precedents (02/11, 25/11 x2) :
  - 2 URLs en /feed/ : le flux RSS auto-genere par WordPress pour TOUT
    post -- si le post sous-jacent n'existe pas, le flux 404 aussi. On
    verifie le slug sous-jacent (avant /feed/), pas le chemin /feed/
    litteralement.
  - /cgi-bin/ : chemin classique de sonde de scanner de vulnerabilites,
    jamais un chemin WordPress legitime -- traite a part, sans recherche
    de cible de redirection pertinente.
  - Au moins 5 des 20 URLs "de contenu" restantes sont le MEME SLUG EXACT
    qu'une URL deja diagnostiquee le 25/11/2026 (1er ou 2e lot), mais
    recapturee ici sous un AUTRE prefixe de chemin :
        heures-creuses-electricite-fonctionnement-0905   (etait /electricite/heures-pleines-creuses/, ici /uncategorized/)
        heures-pleines-creuses-fonctionnement-0905         (idem)
        isolation-toiture-aides-financieres-demarches      (etait /aide-energetique/aides-renovation-toiture/, ici /uncategorized/)
        fonctionnement-chaudiere-gaz-0902-2                (etait /gaz/chauffage-gaz/, ici /uncategorized/)
        prime-energie-cee-comment-ca-marche                (etait /uncategorized/ aussi le 25/11, confirme ici sous /aide-energetique/prime-energie/)
        tarif-bleu-edf-vs-autres-fournisseurs              (etait /electricite/facture-electricite/, ici /uncategorized/)
    A confirmer explicitement si le statut (zero trace partout) est
    identique a celui deja etabli le 25/11 pour ces memes slugs.
  - #11 et #14 sont le MEME slug (tva-reduite-conditions-application) sous
    deux chemins differents -- meme phenomene que ci-dessus, a l'interieur
    de ce seul lot.

Meme methodologie que diagnostiquer_12_urls_404_2511_v2.py (le plus
recent/complet des scripts precedents), etendue :
  - statut HTTP live
  - historique_publications (BigQuery)
  - WP /wp/v2/posts ET /wp/v2/pages, TOUS statuts (publish/draft/trash/
    pending/future/private)
  - 01_raw.gsc_queries (LIKE)
  - 02_cleaned.wp_url_mapping
  - sitemaps XML (tous les sous-sitemaps, posts + pages)
  - scan EXHAUSTIF du contenu de TOUS les posts ET TOUTES les pages
    publies (jamais un echantillon -- lecon du 02/11/2026)

Le pickaxe Git (recherche de chaque slug dans tout l'historique du repo)
est fait a part, directement en bash depuis le sandbox (pas besoin du
pont GitHub Actions pour ca).

LECTURE SEULE. Necessite WP_APP_PASSWORD (+ WP_USERNAME optionnel).
"""
import os
import sys
import re
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))

import requests

try:
    from pipeline import init_bigquery, PROJECT_ID, DATASET_ID
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

WP_URL = "https://www.comprendre-mon-energie.fr"
WP_USERNAME = os.environ.get("WP_USERNAME", "Ouss")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")
if not WP_APP_PASSWORD:
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement (ne jamais le coder en dur ici)")
AUTH = (WP_USERNAME, WP_APP_PASSWORD)
TIMEOUT = 20
PER_PAGE = 100
TOUS_STATUTS = "publish,draft,trash,pending,future,private"

# URLs "de contenu" a diagnostiquer completement (hors /cgi-bin/, traite a part)
URLS_404 = [
    "https://www.comprendre-mon-energie.fr/politique-de-confidentialite/",
    "https://www.comprendre-mon-energie.fr/simulateur-aides-renovation-2026-calculez-votre-reste-a-charge-0-en-2-min/feed/",
    "https://www.comprendre-mon-energie.fr/uncategorized/heures-creuses-electricite-fonctionnement-0905/",
    "https://www.comprendre-mon-energie.fr/uncategorized/heures-pleines-creuses-fonctionnement-0905/",
    "https://www.comprendre-mon-energie.fr/aides-de-letat-thermostats-connectes/",
    "https://www.comprendre-mon-energie.fr/uncategorized/transfert-contrat-electricite-demenagement/",
    "https://www.comprendre-mon-energie.fr/aide-energetique/prime-energie/prime-energie-cee-comment-ca-marche/",
    "https://www.comprendre-mon-energie.fr/uncategorized/isolation-toiture-aides-financieres-demarches/",
    "https://www.comprendre-mon-energie.fr/uncategorized/fonctionnement-chaudiere-gaz-0902-2/",
    "https://www.comprendre-mon-energie.fr/uncategorized/eco-ptz-fonctionnement-pret-sans-interet/",
    "https://www.comprendre-mon-energie.fr/aide-energetique/tva-reduite/tva-reduite-conditions-application/",
    "https://www.comprendre-mon-energie.fr/uncategorized/tarif-bleu-edf-vs-autres-fournisseurs/",
    "https://www.comprendre-mon-energie.fr/uncategorized/bouteille-gaz-propane-fonctionnement/",
    "https://www.comprendre-mon-energie.fr/uncategorized/tva-reduite-conditions-application/",
    "https://www.comprendre-mon-energie.fr/aide-energetique/maprime-renov/",
    "https://www.comprendre-mon-energie.fr/prix-de-kwh-en-france-2026/feed/",
    "https://www.comprendre-mon-energie.fr/coupure-delectricite-guide-et-solutions/",
    "https://www.comprendre-mon-energie.fr/demenagement-electricite-mise-en-service/",
    "https://www.comprendre-mon-energie.fr/production-eolienne/",
    "https://www.comprendre-mon-energie.fr/engie/",
    "https://www.comprendre-mon-energie.fr/alpiq/",
]
URL_CGI_BIN = "https://www.comprendre-mon-energie.fr/cgi-bin/"

CHEMINS_RELATIFS = [u.replace(WP_URL, "") for u in URLS_404]


def extraire_slug(url):
    """Pour une URL en /feed/, le slug reel est le segment AVANT /feed/."""
    chemin = url.replace(WP_URL, "").strip("/")
    segments = chemin.split("/")
    if segments and segments[-1] == "feed":
        segments = segments[:-1]
    return segments[-1] if segments else ""


SLUGS = [extraire_slug(u) for u in URLS_404]


def statut_http(url):
    try:
        r = requests.get(url, timeout=TIMEOUT, allow_redirects=True)
        chain = " -> ".join(str(h.status_code) for h in r.history) + (" -> " if r.history else "")
        return f"{chain}{r.status_code}", r.url
    except Exception as e:
        return f"ERREUR({e})", None


def chercher_par_slug(endpoint, slug):
    try:
        r = requests.get(
            f"{WP_URL}/wp-json/wp/v2/{endpoint}",
            params={"slug": slug, "status": TOUS_STATUTS, "context": "edit"},
            auth=AUTH, timeout=TIMEOUT,
        )
        if r.status_code == 200 and r.json():
            return r.json()
        if r.status_code != 200:
            return [{"erreur": f"HTTP {r.status_code} : {r.text[:200]}"}]
    except Exception as e:
        return [{"erreur": str(e)}]
    return []


def lister_tout(endpoint):
    items = []
    page = 1
    while True:
        try:
            r = requests.get(
                f"{WP_URL}/wp-json/wp/v2/{endpoint}",
                params={"per_page": PER_PAGE, "page": page, "status": "publish",
                        "_fields": "id,link,content"},
                timeout=TIMEOUT,
            )
        except Exception as e:
            print(f"  ⚠️ erreur page {page} ({endpoint}) : {e}")
            break
        if r.status_code != 200:
            break
        data = r.json()
        if not data:
            break
        items.extend(data)
        page += 1
        time.sleep(0.15)
    return items


def verifier_sitemaps():
    trouve = {url: False for url in URLS_404}
    try:
        r = requests.get(f"{WP_URL}/sitemap_index.xml", timeout=TIMEOUT)
        sous_sitemaps = re.findall(r'<loc>([^<]+)</loc>', r.text) if r.status_code == 200 else []
    except Exception as e:
        print(f"  ⚠️ Erreur sitemap_index.xml : {e}")
        return trouve
    print(f"  sitemap_index.xml -> HTTP {r.status_code}, {len(sous_sitemaps)} sous-sitemap(s)")
    for sm in sous_sitemaps[:20]:
        try:
            r2 = requests.get(sm, timeout=TIMEOUT)
            if r2.status_code != 200:
                continue
            for url in URLS_404:
                if url in r2.text or url.rstrip("/") in r2.text:
                    trouve[url] = True
        except Exception:
            continue
        time.sleep(0.1)
    return trouve


def main():
    client_bq = init_bigquery()

    print("=" * 110)
    print("CAS SPECIAL : /cgi-bin/ -- caracterise a part, jamais un chemin WordPress legitime")
    print("=" * 110)
    statut, url_finale = statut_http(URL_CGI_BIN)
    print(f"  HTTP live sur {URL_CGI_BIN} : {statut}")
    print("  Aucune recherche de cible de redirection pertinente -- ce chemin ne correspond a aucun")
    print("  contenu WordPress possible (pas un slug de post/page), signature typique d'une sonde de")
    print("  scanner de vulnerabilites (bot ou outil tiers testant des chemins serveur generiques).")

    print("\n" + "=" * 110)
    print("ETAPE 1-5 : statut live, historique_publications, statuts WP (posts ET pages), GSC, wp_url_mapping")
    print("=" * 110)

    for url, slug in zip(URLS_404, SLUGS):
        print(f"\n### {url}")
        print(f"    slug reel extrait = {slug!r}" + ("  (URL en /feed/, slug = segment avant /feed/)" if url.rstrip('/').endswith('feed') else ""))

        statut, url_finale = statut_http(url)
        print(f"    HTTP live : {statut}" + (f" (redirige vers {url_finale})" if url_finale and url_finale != url else ""))

        df = client_bq.query(f"""
            SELECT post_id, date_publication, silo, sous_silo_strategique,
                   titre, mot_cle, run_id, type_publication, url_wp
            FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
            WHERE url_wp LIKE '%{slug}%' OR url_wp LIKE '%{slug}/'
            ORDER BY date_publication
        """).to_dataframe()
        if len(df) == 0:
            print("    historique_publications : AUCUNE ligne pour ce slug")
        else:
            for _, r in df.iterrows():
                print(f"    historique_publications : post_id={r['post_id']} | {r['date_publication']} | "
                      f"silo={r['silo']} | sous_silo={r['sous_silo_strategique']} | mot_cle={r['mot_cle']!r}")
                print(f"        titre={str(r['titre'])[:90]!r} | run_id={r['run_id']!r} | "
                      f"type_publication={r['type_publication']!r} | url_wp={r['url_wp']!r}")

        for endpoint in ("posts", "pages"):
            items = chercher_par_slug(endpoint, slug)
            if items:
                for p in items:
                    if "erreur" in p:
                        print(f"    Recherche WP /{endpoint} par slug (tous statuts) : erreur -> {p['erreur']}")
                    else:
                        extra = f", categories={p.get('categories')!r}" if endpoint == "posts" else ""
                        print(f"    Recherche WP /{endpoint} par slug (tous statuts) : id={p.get('id')}, "
                              f"status={p.get('status')!r}, slug reel={p.get('slug')!r}, link={p.get('link')!r}{extra}")
            else:
                mot = "page" if endpoint == "pages" else "post"
                print(f"    Recherche WP /{endpoint} par slug (tous statuts) : AUCUN(e) {mot}, meme en corbeille/brouillon")

        slug_sql = slug.replace("'", "\\'")
        df_gsc = client_bq.query(f"""
            SELECT COUNT(*) AS n, SUM(impressions) AS impressions, SUM(clics) AS clics,
                   MIN(date) AS premiere_date, MAX(date) AS derniere_date
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE page LIKE '%{slug_sql}%'
        """).to_dataframe()
        n_gsc = int(df_gsc.iloc[0]["n"])
        if n_gsc == 0:
            print("    01_raw.gsc_queries : AUCUNE ligne (meme partielle/LIKE) pour ce slug")
        else:
            r = df_gsc.iloc[0]
            print(f"    01_raw.gsc_queries : {n_gsc} ligne(s), impressions={r['impressions']}, "
                  f"clics={r['clics']}, periode {r['premiere_date']} -> {r['derniere_date']}")

        df_map = client_bq.query(f"""
            SELECT post_id, url
            FROM `{PROJECT_ID}.02_cleaned.wp_url_mapping`
            WHERE url LIKE '%{slug_sql}%'
        """).to_dataframe()
        if len(df_map) == 0:
            print("    02_cleaned.wp_url_mapping : AUCUNE ligne pour ce slug")
        else:
            for _, r in df_map.iterrows():
                print(f"    02_cleaned.wp_url_mapping : post_id={r['post_id']} | url={r['url']!r}")

    print("\n" + "=" * 110)
    print("ETAPE 6 : sitemaps XML live (tous les sous-sitemaps, posts et pages)")
    print("=" * 110)
    presence_sitemap = verifier_sitemaps()
    for url, present in presence_sitemap.items():
        print(f"    {'PRESENT' if present else 'absent'} dans un sitemap : {url}")

    print("\n" + "=" * 110)
    print("ETAPE 7 : scan EXHAUSTIF du maillage interne (TOUS les posts ET TOUTES les pages publies)")
    print("=" * 110)
    print("Recuperation de tous les posts publies (contenu complet)...")
    posts = lister_tout("posts")
    print(f"{len(posts)} post(s) recupere(s).")
    print("Recuperation de toutes les pages publiees (contenu complet)...")
    pages = lister_tout("pages")
    print(f"{len(pages)} page(s) recuperee(s).\n")

    tout = [("post", p) for p in posts] + [("page", p) for p in pages]

    trouvailles = {url: [] for url in URLS_404}
    for type_contenu, item in tout:
        contenu = item.get("content", {}).get("rendered", "") or ""
        for url, chemin_rel, slug in zip(URLS_404, CHEMINS_RELATIFS, SLUGS):
            if (url in contenu or url.rstrip("/") in contenu
                    or chemin_rel in contenu or chemin_rel.rstrip("/") in contenu
                    or f"/{slug}/" in contenu or f"/{slug}\"" in contenu):
                trouvailles[url].append(f"[{type_contenu}] {item.get('link')}")

    total = 0
    for url, sources in trouvailles.items():
        if sources:
            total += len(sources)
            print(f"\n*** {url} ***")
            print(f"    LIE DEPUIS {len(sources)} contenu(s) :")
            for s in sources:
                print(f"        - {s}")
        else:
            print(f"\n{url} : aucun lien interne trouve (dans {len(posts)} posts + {len(pages)} pages)")

    print(f"\n{'=' * 110}")
    print(f"TOTAL : {total} lien(s) interne(s) trouve(s) vers les {len(URLS_404)} URLs de contenu, "
          f"sur {len(posts)} posts + {len(pages)} pages scannes.")
    print("(/cgi-bin/ exclu de ce scan -- jamais un lien interne possible.)")
    print("=" * 110)


if __name__ == "__main__":
    main()
