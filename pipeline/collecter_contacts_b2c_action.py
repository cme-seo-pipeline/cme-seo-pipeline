"""
Collecteur quotidien automatise Habitat B2C (objectif : 100 particuliers/jour, 7j/7).
Combine :
  - Phase 1 : S2 (Listes Mairies / Offices de Tourisme) + S3 (Sites perso) avec decoupage HTML par bloc foyer
  - Phase 2 : S1 (Google Maps + crawl /contact) par code postal prioritaire (H1 -> H2 -> H3)
Filtre strictement toute societe B2B (API SIRENE) et tout hebergement insolite/hotel.
Deduplique par telephone E.164, par e-mail et par foyer (priorite mobile 06/07).
"""
import argparse
import hashlib
import html
import os
import re
import socket
import time
import unicodedata
from urllib.parse import urljoin, urlparse
import requests

BASE_URL = (os.environ.get("CME_DB_API_URL") or "https://api-cme.comprendre-mon-energie.fr").rstrip("/")
DB_TOKEN = os.environ.get("CME_DB_API_TOKEN", "").strip()
SEARCH_KEY = os.environ.get("SEARCH_API_KEY", "").strip()
ADEME_BASE = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe03existant"

HEADERS_DB = {"X-CME-Token": DB_TOKEN, "Content-Type": "application/json"}
HEADERS_WEB = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9",
}

DEPT_FIXE_PREFIX = {
    **{d: "01" for d in ("75", "77", "78", "91", "92", "93", "94", "95")},
    **{d: "02" for d in ("14", "18", "22", "27", "28", "29", "35", "36", "37", "41", "44", "45", "49", "50", "53", "56", "61", "72", "76", "85")},
    **{d: "03" for d in ("02", "08", "10", "21", "25", "39", "51", "52", "54", "55", "57", "58", "59", "60", "62", "67", "68", "70", "71", "80", "88", "89", "90")},
    **{d: "04" for d in ("01", "03", "04", "05", "06", "07", "11", "13", "15", "26", "2A", "2B", "30", "34", "38", "42", "43", "48", "63", "66", "69", "73", "74", "83", "84")},
    **{d: "05" for d in ("09", "12", "16", "17", "19", "23", "24", "31", "32", "33", "40", "46", "47", "64", "65", "79", "81", "82", "86", "87")},
}

PHONE_RE = re.compile(
    r"(?<![\d+])((?:\+33|0033)\s*[1-79](?:[\s.\-]?\d{2}){4}|0[1-79](?:[\s.\-]?\d{2}){4})(?!\d)"
)
EMAIL_RE = re.compile(r"(?<![a-zA-Z0-9._%+\-])([a-zA-Z0-9._%+\-]{2,45}@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,8})\b")
CP_RE = re.compile(r"(?<!\d)(\d{5})(?!\d)")
ADDR_RE = re.compile(
    r"\b(\d{1,4}\s*(?:bis|ter)?\s+(?:rue|route|chemin|impasse|place|avenue|all[ée]e|boulevard|lieu[- ]dit|hameau)\s+[A-Za-zÀ-ÿ0-9'’\- ]{3,45})",
    re.IGNORECASE,
)
CIV_RE = re.compile(
    r"\b((?:M\.\s*(?:et|&)\s*Mme|Mme\s*(?:et|&)\s*M\.|Monsieur\s+et\s+Madame|Mme|M\.|Monsieur|Madame)\s+[A-ZÀ-Ÿ][A-Za-zÀ-ÿ'’\- ]{2,36})"
)
HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)

INSOLITE_OR_PRO = (
    "cabane", "roulotte", "yourte", "bulle", "tiny", "insolite", "tipi", "glamping",
    "camping", "mobil-home", "mobilhome", "hotel", "hôtel", "chateau", "château",
    "manoir", "abbaye", "spa privatif", "love room", "suite & spa", "conciergerie",
    "village vacances", "resort", "auberge", "relais", "peniche", "seminaire",
    "agence immobiliere", "mandataire", "honoraires", "orpi", "century 21", "iad ", "safti",
    "mairie de", "secretariat de mairie", "office de tourisme", "horaires d'ouverture",
    "accueil touristique", "communaute de communes", "syndicat d'initiative",
    "campanile", "ibis", "kyriad", "b&b hotel", "pierre & vacances", "belambra",
)
CORP_WORDS = ("sarl", "sas", "sasu", "eurl", "sci ", "earl", "gaec", "scea", "syndic", "cabinet")
GENERIC_TITLES = ("donnez nous votre avis", "livre d'or", "accueil", "contact", "bienvenue", "hebergements etape")
ALLOWED_EI_NAF = ("55.20", "55.90", "68.20")

BLOCKED_SITE_DOMAINS = (
    "airbnb.", "booking.com", "abritel.fr", "tripadvisor.", "gites-de-france",
    "clevacances.com", "cybevasion.fr", "facebook.com", "instagram.com",
    "pagesjaunes.fr", "118000.fr", "118712.fr", "google.com", "google.fr", "leboncoin.fr",
)
BAD_EMAIL_DOMAINS = (
    "example.com", "sentry.io", "wixpress.com", "wix.com", "wordpress.com",
    "gites-de-france.com", "airbnb.com", "booking.com", "ovh.net", "jimdo.com",
    "solocal.com", "pagesjaunes.fr", "118000.fr", "118712.fr", "mairie", "tourisme",
    "agglo", "cc-", "departement", "gouv.fr", "wanadoo.com", "ville-", "ot-",
)


def db_query(sql, params=None):
    payload = {"sql": sql}
    if params is not None:
        payload["params"] = params
    for attempt in range(3):
        r = requests.post(f"{BASE_URL}/api/db/query", headers=HEADERS_DB, json=payload, timeout=50)
        if r.status_code >= 500 and attempt < 2:
            time.sleep(2 * (attempt + 1))
            continue
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "ok":
            raise RuntimeError(data)
        return data.get("rows", [])
    return []


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c))


def check_dns(email_addr):
    try:
        socket.getaddrinfo(email_addr.split("@", 1)[1].strip().lower(), None)
        return True
    except Exception:
        return False


def normalize_phone(raw_p, dept_code=None):
    digits = re.sub(r"\D", "", raw_p or "")
    if digits.startswith("0033") and len(digits) == 13:
        digits = "0" + digits[4:]
    elif digits.startswith("33") and len(digits) == 11:
        digits = "0" + digits[2:]
    if len(digits) != 10 or not digits.startswith("0"):
        return None, None, None
    pref = digits[:2]
    if pref in ("06", "07"):
        ptype = "mobile"
    elif pref == "09":
        ptype = "box_09"
    elif dept_code and pref == DEPT_FIXE_PREFIX.get(dept_code):
        ptype = f"fixe_{pref}"
    elif not dept_code and pref in ("01", "02", "03", "04", "05"):
        ptype = f"fixe_{pref}"
    else:
        return None, None, None
    pretty = " ".join(digits[i : i + 2] for i in range(0, 10, 2))
    return pretty, "+33" + digits[1:], ptype


def clean_emails(text):
    out, seen = [], set()
    for m in EMAIL_RE.finditer(text or ""):
        cand = m.group(1).lower().rstrip(".-_")
        dom = cand.split("@", 1)[1]
        if any(b in dom for b in BAD_EMAIL_DOMAINS) or cand.endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf")):
            continue
        if cand.startswith(("mairie", "contact@mairie", "accueil@ot", "office", "urbanisme", "dpo@", "webmaster@", "secretariat@")):
            continue
        if cand not in seen:
            seen.add(cand)
            out.append(cand)
    return out


def fetch_structured_blocks(url):
    """Telecharge une page HTML et renvoie une liste de blocs isoles (1 foyer par bloc)."""
    if not url or url.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip")):
        return []
    if any(b in url.lower() for b in BLOCKED_SITE_DOMAINS):
        return []
    try:
        r = requests.get(url, headers=HEADERS_WEB, timeout=8, allow_redirects=True)
        if r.status_code != 200 or "text/html" not in (r.headers.get("Content-Type") or "").lower():
            return []
        raw = r.text[:160000]
    except Exception:
        return []

    # Retirer scripts, styles, nav et footer (evite de capter le tel/mail de la mairie en pied de page)
    raw = re.sub(r"(?is)<(script|style|noscript|svg|head|footer|nav)\b.*?</\1>", " ", raw)

    # Extraire proprement les mailto: AVANT suppression des balises HTML
    raw = re.sub(
        r'(?is)<a\b[^>]*href=["\']mailto:([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,8})(?:\?[^"\']*)?["\'][^>]*>(.*?)</a>',
        r" \1 \2 ",
        raw,
    )
    # Rejoindre les lettres coupees par des balises inline anti-spam (ex: <span>i</span>sabelle)
    raw = re.sub(
        r"(?<=[a-zA-Z0-9._%+\-])</?(?:span|font|b|i|em|strong)\b[^>]*>(?=[a-zA-Z0-9._%+\-@])",
        "",
        raw,
        flags=re.IGNORECASE,
    )

    # Separateurs durs de fiches (lignes de tableau, items de liste, articles, titres)
    raw = re.sub(r"(?i)</?(?:tr|li|article|section|hr|h[1-5])\b[^>]*>", "\n||BLOCK||\n", raw)
    # Separateurs de paragraphes (\n\n) vs retours simples (\n)
    raw = re.sub(r"(?i)</?(?:p|div|blockquote)\b[^>]*>", "\n\n", raw)
    raw = re.sub(r"(?i)(?:<br\b[^>]*>|</td>|</th>)", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)

    txt = html.unescape(raw).replace("\xa0", " ")
    txt = re.sub(r"[ \t\r]+", " ", txt)

    final_blocks = []
    for seg in txt.split("||BLOCK||"):
        seg = seg.strip()
        if not seg or not PHONE_RE.search(seg):
            continue
        paras = [p.strip() for p in re.split(r"\n\s*\n", seg) if p.strip()]
        paras_with_phone = [p for p in paras if PHONE_RE.search(p)]

        if len(paras_with_phone) <= 1:
            candidates = [seg]
        else:
            # Plusieurs paragraphes avec telephone -> chaque paragraphe = 1 proprietaire distinct
            candidates = []
            pending_header = ""
            for p in paras:
                if PHONE_RE.search(p):
                    candidates.append((pending_header + "\n" + p).strip() if pending_header else p)
                    pending_header = ""
                elif not EMAIL_RE.search(p) and len(p) <= 80:
                    pending_header = p
                else:
                    if candidates:
                        candidates[-1] = candidates[-1] + "\n" + p

        for cand in candidates:
            phones_in_cand = PHONE_RE.findall(cand)
            if len(phones_in_cand) <= 2:
                final_blocks.append(cand)
            else:
                # Sous-decoupage ligne par ligne si une liste utilise uniquement <br>
                cur_lines = []
                cur_has_phone = False
                for ln in [l.strip() for l in cand.splitlines() if l.strip()]:
                    is_new_owner = bool(CIV_RE.search(ln)) or bool(re.match(r"^(?:meubl[ée]|g[îi]te|chambre)", ln, re.I))
                    if cur_has_phone and is_new_owner:
                        final_blocks.append("\n".join(cur_lines))
                        cur_lines = [ln]
                        cur_has_phone = bool(PHONE_RE.search(ln))
                    else:
                        cur_lines.append(ln)
                        if PHONE_RE.search(ln):
                            cur_has_phone = True
                if cur_lines and cur_has_phone:
                    final_blocks.append("\n".join(cur_lines))

    # Ecarter tout bloc residuel non structure contenant encore > 3 numeros (zero devinette croisee)
    return [b for b in final_blocks if 1 <= len(PHONE_RE.findall(b)) <= 3]


def deep_find_email_site(url):
    if not url or any(b in url.lower() for b in BLOCKED_SITE_DOMAINS):
        return None
    try:
        r = requests.get(url, headers=HEADERS_WEB, timeout=7, allow_redirects=True)
        if r.status_code != 200:
            return None
        raw = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", r.text[:100000])
        emails = clean_emails(html.unescape(raw))
        if emails:
            return emails[0]
        base_host = urlparse(r.url).netloc.lower()
        sub_urls = []
        for href in HREF_RE.findall(r.text[:60000]):
            low = href.lower()
            if low.startswith("mailto:"):
                em = clean_emails(low)
                if em:
                    return em[0]
            if any(k in low for k in ("contact", "mention", "legal", "reserv", "tarif", "infos")):
                full = urljoin(r.url, href)
                if urlparse(full).netloc.lower() == base_host and full not in sub_urls:
                    sub_urls.append(full)
        for sub in sub_urls[:2]:
            rs = requests.get(sub, headers=HEADERS_WEB, timeout=6, allow_redirects=True)
            if rs.status_code == 200:
                emails = clean_emails(html.unescape(rs.text[:80000]))
                if emails:
                    return emails[0]
    except Exception:
        return None
    return None


def qualify_strict_b2c(nom, addr, cp, context_txt):
    blob_low = strip_accents(f"{nom} {context_txt}").lower()
    if any(w in blob_low for w in INSOLITE_OR_PRO):
        return None
    nom_low = strip_accents(nom).lower()
    if any(w in nom_low for w in CORP_WORDS) or any(g in nom_low for g in GENERIC_TITLES):
        return None

    num_m = re.match(r"^(\d+)", str(addr or "").strip())
    num_exact = num_m.group(1) if num_m else ""
    queries = []
    clean_nom = re.sub(r"^(?:M\.\s*(?:et\s*Mme)?|Mme|Monsieur|Madame)\s+", "", nom, flags=re.I).strip()
    if clean_nom and len(clean_nom) >= 4:
        queries.append(f"{clean_nom[:40]} {cp}")
    if num_exact and addr:
        queries.append(f"{addr[:45]} {cp}")

    for q_str in queries[:2]:
        try:
            r = requests.get(
                "https://recherche-entreprises.api.gouv.fr/search",
                params={"q": q_str, "code_postal": cp, "per_page": 3},
                timeout=8,
            )
            if r.status_code != 200:
                continue
            for ent in r.json().get("results", []):
                siege = ent.get("siege") or {}
                if str(siege.get("code_postal") or "") != str(cp) or str(ent.get("etat_administratif") or "") != "A":
                    continue
                num_s = str(siege.get("numero_voie") or "").strip()
                ent_norm = strip_accents(ent.get("nom_complet") or "").lower()
                mots = [
                    w for w in re.findall(r"[a-z]{4,}", strip_accents(clean_nom).lower())
                    if w not in ("gite", "gites", "chambre", "chambres", "hote", "hotes", "maison", "meuble", "location", "tourisme")
                    and w in ent_norm
                ]
                if (num_exact and num_s == num_exact) or len(mots) >= 1:
                    nj = str(ent.get("nature_juridique") or "")
                    naf = str(ent.get("activite_principale") or "")
                    if nj == "1000" and naf.startswith(ALLOWED_EI_NAF):
                        return "PARTICULIER_LMNP"
                    return None
        except Exception:
            pass
    return "PARTICULIER_PUR"


def enrich_ban_ademe(addr_or_commune, cp):
    q_ban = re.sub(r",?\s*France\s*$", "", f"{addr_or_commune} {cp}", flags=re.I).strip()
    geo = None
    try:
        r = requests.get("https://api-adresse.data.gouv.fr/search/", params={"q": q_ban, "postcode": cp, "limit": 1}, timeout=8)
        feats = r.json().get("features") or [] if r.status_code == 200 else []
        if feats:
            f = feats[0]
            props = f.get("properties") or {}
            coords = (f.get("geometry") or {}).get("coordinates") or [None, None]
            geo = {"id_ban": props.get("id"), "type": props.get("type"), "lon": coords[0], "lat": coords[1]}
    except Exception:
        pass

    if not geo:
        return None, None, "geo_commune"

    sel = "identifiant_ban,etiquette_dpe,type_energie_principale_chauffage,surface_habitable_logement"
    if geo.get("type") == "housenumber" and geo.get("id_ban"):
        r1 = requests.get(
            f"{ADEME_BASE}/lines",
            params={"size": 1, "select": sel, "qs": f'identifiant_ban:"{geo["id_ban"]}"'},
            timeout=10,
        )
        if r1.status_code == 200 and r1.json().get("results"):
            return geo, r1.json()["results"][0], "exact_ban"

    if geo.get("type") in ("housenumber", "street") and geo.get("lon") is not None:
        r2 = requests.get(
            f"{ADEME_BASE}/lines",
            params={
                "size": 1,
                "select": sel,
                "qs": "type_batiment:(maison OR Maison)",
                "geo_distance": f"{geo['lon']},{geo['lat']},120",
            },
            timeout=10,
        )
        if r2.status_code == 200 and r2.json().get("results"):
            return geo, r2.json()["results"][0], "rayon_120m"

    return geo, None, "pas_de_dpe_adresse"


def compute_score(ptype, email_ok, hit, mode_m, pct_efg):
    sc = 52.0 + (15.0 if ptype == "mobile" else 5.0) + (15.0 if email_ok else 0.0)
    if hit:
        sc += 10.0 if mode_m == "exact_ban" else 5.0
        dpe = str(hit.get("etiquette_dpe") or "").upper()
        sc += 12.0 if dpe in ("E", "F", "G") else 4.0
    elif pct_efg >= 45.0:
        sc += 4.0
    return min(100.0, round(sc, 1))


def insert_contact(row_dict):
    db_query(
        """
        INSERT INTO "06_habitat_b2c"."poc_matching_contacts" (
            id_ban, code_dept, code_postal, adresse_complete, nom_trouve,
            telephone_brut, telephone_e164, type_telephone, email_trouve,
            email_mx_valide, source_matching, score_confiance, notes_audit,
            zone_climatique, statut_cible, offre_prioritaire, lot_date, tested_at
        ) VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s, CURRENT_DATE, CURRENT_TIMESTAMP
        )
        ON CONFLICT (id_ban) DO NOTHING;
        """,
        params=[
            row_dict["id_ban"], row_dict["dept"], row_dict["cp"], row_dict["addr"], row_dict["nom"],
            row_dict["pretty"], row_dict["e164"], row_dict["ptype"], row_dict["email"],
            row_dict["mx_ok"], row_dict["source"], row_dict["score"], row_dict["notes"],
            row_dict["zone"], row_dict["statut"], row_dict["offre"],
        ],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, default=int(os.environ.get("TARGET_CONTACTS", "100")))
    parser.add_argument("--max-credits", type=int, default=int(os.environ.get("MAX_CREDITS", "85")))
    args = parser.parse_args()

    if not DB_TOKEN or not SEARCH_KEY:
        raise SystemExit("Variables CME_DB_API_TOKEN et SEARCH_API_KEY requises.")

    # Compter les contacts B2C deja valides sur lot_date = CURRENT_DATE (idempotence)
    cur_today = int(db_query("""
        SELECT COUNT(*) AS n
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    print(f"=== COLLECTE B2C QUOTIDIENNE : deja {cur_today}/{args.target} particuliers sur lot_date=CURRENT_DATE ===")
    if cur_today >= args.target:
        print("Quota journalier deja atteint, aucun credit consomme.")
        return

    valid_cps = {}
    for r in db_query("""
        SELECT DISTINCT ON (z.code_postal)
            z.code_postal, z.code_dept, r.zone_climatique, r.offre_prioritaire, z.nom_commune, z.pct_dpe_efg
        FROM "06_habitat_b2c"."zones_scoring_communes" z
        JOIN "06_habitat_b2c"."ref_departements_france" r ON r.code_dept = z.code_dept
        WHERE z.code_postal IS NOT NULL AND r.urbain_dense = FALSE
        ORDER BY z.code_postal, z.population DESC;
    """):
        valid_cps[r["code_postal"]] = r

    seen_phones = set()
    seen_emails = set()
    seen_names_cp = set()
    for r in db_query('SELECT code_postal, nom_trouve, telephone_e164, email_trouve FROM "06_habitat_b2c"."poc_matching_contacts";'):
        if r.get("telephone_e164"):
            seen_phones.add(r["telephone_e164"])
        if r.get("email_trouve"):
            seen_emails.add(r["email_trouve"].lower())
        if r.get("code_postal") and r.get("nom_trouve"):
            nk = re.sub(r"[^a-z]", "", strip_accents(r["nom_trouve"]).lower())[:22]
            if len(nk) >= 6:
                seen_names_cp.add((r["code_postal"], nk))

    seen_urls = {r["url_hash"] for r in db_query('SELECT url_hash FROM "06_habitat_b2c"."urls_explorees_b2c";')}
    credits_used = 0
    added_run = 0

    # ==========================================================================
    # PHASE 1 : S2 (MAIRIES / OT) + S3 (SITES PERSO) — HAUT RENDEMENT B2C/CREDIT
    # ==========================================================================
    s2_cap = max(4, min(18, args.max_credits // 3))
    s2_queue = db_query("""
        SELECT req_id, canal, code_dept, zone_climatique, query_str
        FROM "06_habitat_b2c"."file_requetes_s2_s3"
        WHERE statut = 'a_faire'
        ORDER BY priorite DESC, code_dept ASC
        LIMIT %s;
    """, params=[s2_cap])

    for q_row in s2_queue:
        if cur_today >= args.target or credits_used >= s2_cap:
            break
        r_serp = requests.get(
            "https://www.searchapi.io/api/v1/search",
            params={"engine": "google", "q": q_row["query_str"], "gl": "fr", "hl": "fr", "num": 10, "api_key": SEARCH_KEY},
            timeout=25,
        )
        credits_used += 1
        found_for_req = 0

        if r_serp.status_code == 200:
            for item in (r_serp.json().get("organic_results") or [])[:8]:
                if cur_today >= args.target:
                    break
                link = str(item.get("link") or "").split("#")[0].strip()
                if not link:
                    continue
                uhash = hashlib.md5(link.lower().encode("utf-8")).hexdigest()
                if uhash in seen_urls:
                    continue
                seen_urls.add(uhash)

                title = str(item.get("title") or "").strip()
                blocks = fetch_structured_blocks(link)
                if not blocks:
                    db_query(
                        'INSERT INTO "06_habitat_b2c"."urls_explorees_b2c" (url_hash, url_brute, canal, nb_contacts) VALUES (%s,%s,%s,0) ON CONFLICT DO NOTHING;',
                        params=[uhash, link[:300], q_row["canal"]],
                    )
                    continue

                # Determiner si la page entiere porte sur un seul CP (ex: mairie d'une commune unique)
                all_cps_page = [m.group(1) for b in blocks for m in CP_RE.finditer(b) if m.group(1) in valid_cps]
                title_cps = [m.group(1) for m in CP_RE.finditer(title + " " + str(item.get("snippet") or "")) if m.group(1) in valid_cps]
                unique_page_cp = None
                if len(set(all_cps_page)) == 1:
                    unique_page_cp = all_cps_page[0]
                elif not all_cps_page and len(set(title_cps)) == 1:
                    unique_page_cp = title_cps[0]

                used_page_emails = set()
                found_on_url = 0

                for blk in blocks:
                    if cur_today >= args.target:
                        break
                    blk_cps = [m.group(1) for m in CP_RE.finditer(blk) if m.group(1) in valid_cps]
                    cp = blk_cps[0] if blk_cps else unique_page_cp
                    if not cp or cp not in valid_cps:
                        continue
                    cp_info = valid_cps[cp]
                    dept = cp_info["code_dept"]

                    # Regrouper tous les telephones du bloc foyer et choisir le mobile 06/07 en priorite
                    blk_phones = []
                    for pm in PHONE_RE.finditer(blk):
                        pr, e164, pt = normalize_phone(pm.group(1), dept)
                        if e164:
                            blk_phones.append((pr, e164, pt))
                    if not blk_phones:
                        continue
                    # Si l'un des numeros du foyer est deja en base, tout le foyer est deja connu
                    if any(p[1] in seen_phones for p in blk_phones):
                        for p in blk_phones:
                            seen_phones.add(p[1])
                        continue
                    blk_phones.sort(key=lambda x: 0 if x[2] == "mobile" else (1 if x[2] == "box_09" else 2))
                    pretty, e164, ptype = blk_phones[0]

                    # Email strictement interne au bloc et non deja consomme sur une autre ligne
                    blk_emails = [em for em in clean_emails(blk) if em not in used_page_emails and em not in seen_emails]
                    email = blk_emails[0] if blk_emails else None

                    # Nom du proprietaire dans le bloc
                    civ_m = CIV_RE.search(blk)
                    if civ_m:
                        nom_fiche = civ_m.group(1).strip()
                    else:
                        first_lines = [
                            ln.strip(" -–|:") for ln in blk.splitlines()
                            if 4 <= len(ln.strip()) <= 58 and not PHONE_RE.search(ln) and "@" not in ln
                        ]
                        nom_fiche = first_lines[0] if first_lines else title[:55]

                    nom_key = re.sub(r"[^a-z]", "", strip_accents(nom_fiche).lower())[:22]
                    if len(nom_key) >= 6 and (cp, nom_key) in seen_names_cp and civ_m:
                        continue

                    addr_m = ADDR_RE.search(blk)
                    addr_street = addr_m.group(1).strip() if addr_m else ""
                    st_b2c = qualify_strict_b2c(nom_fiche, addr_street, cp, blk)

                    # Enregistrer tous les numeros du foyer dans seen_phones (evite doublon fixe + mobile)
                    for p in blk_phones:
                        seen_phones.add(p[1])
                    if not st_b2c:
                        continue

                    if email:
                        used_page_emails.add(email)
                        seen_emails.add(email)
                    if len(nom_key) >= 6:
                        seen_names_cp.add((cp, nom_key))

                    geo, hit, mode_m = enrich_ban_ademe(addr_street or cp_info["nom_commune"], cp)
                    mx_ok = check_dns(email) if email else None
                    pct_comm = float(cp_info["pct_dpe_efg"] or 0)
                    comm_ctx = f"{cp_info['nom_commune'][:18]} ({pct_comm:.1f}%)"

                    if hit:
                        dpe = str(hit.get("etiquette_dpe") or "?").upper()
                        en = str(hit.get("type_energie_principale_chauffage") or "?")[:16]
                        sf = hit.get("surface_habitable_logement")
                        sf_txt = f"{int(round(sf))}m2" if isinstance(sf, (int, float)) else "?"
                        ademe_str = f"[{mode_m}] DPE {dpe} | {en} | {sf_txt}"
                    else:
                        ademe_str = mode_m

                    score = compute_score(ptype, bool(email and mx_ok), hit, mode_m, pct_comm)
                    addr_full = f"{addr_street}, {cp} {cp_info['nom_commune']}".strip(", ")
                    notes = f"Gite/Maison | BAN={geo['id_ban'] if geo else 'NA'} | ADEME={ademe_str} | {comm_ctx} | {link[:110]}"
                    det_id = f"B2C_{dept}_" + hashlib.md5(f"{e164}|{cp}".encode("utf-8")).hexdigest()[:10]

                    insert_contact({
                        "id_ban": det_id, "dept": dept, "cp": cp, "addr": addr_full[:160],
                        "nom": nom_fiche[:60], "pretty": pretty, "e164": e164, "ptype": ptype,
                        "email": email, "mx_ok": mx_ok, "source": f"piste_b_v6:{q_row['canal']}",
                        "score": score, "notes": notes, "zone": cp_info["zone_climatique"],
                        "statut": st_b2c, "offre": cp_info["offre_prioritaire"],
                    })
                    cur_today += 1
                    added_run += 1
                    found_for_req += 1
                    found_on_url += 1
                    print(f"  [{cur_today:>3}/{args.target}] {q_row['canal']:<14} | {cp_info['zone_climatique']} {cp} | {nom_fiche[:26]:<26} | {pretty} | {email or '-'}")

                db_query(
                    'INSERT INTO "06_habitat_b2c"."urls_explorees_b2c" (url_hash, url_brute, canal, nb_contacts) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING;',
                    params=[uhash, link[:300], q_row["canal"], found_on_url],
                )

        db_query(
            """
            UPDATE "06_habitat_b2c"."file_requetes_s2_s3"
            SET statut = 'termine', nb_contacts_trouves = %s, explored_at = CURRENT_TIMESTAMP
            WHERE req_id = %s;
            """,
            params=[found_for_req, q_row["req_id"]],
        )
        time.sleep(0.25)

    # ==========================================================================
    # PHASE 2 : S1 (GOOGLE MAPS + /CONTACT) PAR CODE POSTAL (COMPLETION A 100)
    # ==========================================================================
    rem_credits = max(0, args.max_credits - credits_used)
    if cur_today < args.target and rem_credits > 0:
        cp_queue = db_query("""
            SELECT code_postal, requete_type, code_dept, zone_climatique, offre_prioritaire, commune_principale, pct_efg
            FROM "06_habitat_b2c"."file_exploration_cp"
            WHERE statut = 'a_faire'
            ORDER BY CASE zone_climatique WHEN 'H1' THEN 1 WHEN 'H2' THEN 2 ELSE 3 END,
                     score_priorite DESC
            LIMIT %s;
        """, params=[rem_credits])

        for cp_row in cp_queue:
            if cur_today >= args.target or credits_used >= args.max_credits:
                break
            cp = cp_row["code_postal"]
            cd = cp_row["code_dept"]
            comm = cp_row["commune_principale"] or ""
            q_gm = (
                f"gite chambre d'hotes {cp} {comm}"
                if cp_row["requete_type"] == "gite_chambre_hotes"
                else f"meuble de tourisme maison vacances {cp} {comm}"
            )
            r_gm = requests.get(
                "https://www.searchapi.io/api/v1/search",
                params={"engine": "google_maps", "q": q_gm, "hl": "fr", "gl": "fr", "api_key": SEARCH_KEY},
                timeout=25,
            )
            credits_used += 1
            found_cp = 0

            if r_gm.status_code == 200:
                for loc in (r_gm.json().get("local_results") or []):
                    if cur_today >= args.target:
                        break
                    title = str(loc.get("title") or "").strip()
                    addr = str(loc.get("address") or "").strip()
                    phone_raw = str(loc.get("phone") or "").strip()
                    website = str(loc.get("website") or "").strip()
                    if not title:
                        continue

                    cp_m = CP_RE.search(addr)
                    cp_found = cp_m.group(1) if cp_m else cp
                    if not cp_found.startswith(cd):
                        continue

                    pretty, e164, ptype = normalize_phone(phone_raw, cd)
                    if not e164 or e164 in seen_phones:
                        continue

                    addr_street = addr.split(",")[0].strip()
                    st_b2c = qualify_strict_b2c(title, addr_street, cp_found, addr)
                    seen_phones.add(e164)
                    if not st_b2c:
                        continue

                    email = deep_find_email_site(website)
                    if email and email in seen_emails:
                        continue
                    if email:
                        seen_emails.add(email)

                    geo, hit, mode_m = enrich_ban_ademe(addr, cp_found)
                    mx_ok = check_dns(email) if email else None
                    pct_comm = float(cp_row["pct_efg"] or 0)
                    comm_ctx = f"{comm[:18]} ({pct_comm:.1f}%)"

                    if hit:
                        dpe = str(hit.get("etiquette_dpe") or "?").upper()
                        en = str(hit.get("type_energie_principale_chauffage") or "?")[:16]
                        sf = hit.get("surface_habitable_logement")
                        sf_txt = f"{int(round(sf))}m2" if isinstance(sf, (int, float)) else "?"
                        ademe_str = f"[{mode_m}] DPE {dpe} | {en} | {sf_txt}"
                    else:
                        ademe_str = mode_m

                    score = compute_score(ptype, bool(email and mx_ok), hit, mode_m, pct_comm)
                    notes = f"Gite/Maison | BAN={geo['id_ban'] if geo else 'NA'} | ADEME={ademe_str} | {comm_ctx}"
                    if website:
                        notes += f" | {website[:110]}"
                    det_id = f"GM_{cd}_" + hashlib.md5(f"{e164}|{cp_found}".encode("utf-8")).hexdigest()[:10]

                    insert_contact({
                        "id_ban": det_id, "dept": cd, "cp": cp_found, "addr": addr[:160],
                        "nom": title[:60], "pretty": pretty, "e164": e164, "ptype": ptype,
                        "email": email, "mx_ok": mx_ok, "source": "piste_b_v6:S1_google_maps",
                        "score": score, "notes": notes, "zone": cp_row["zone_climatique"] or "H1",
                        "statut": st_b2c, "offre": cp_row["offre_prioritaire"] or "PAC_ET_SSC_H1",
                    })
                    cur_today += 1
                    added_run += 1
                    found_cp += 1
                    print(f"  [{cur_today:>3}/{args.target}] S1_google_maps | {cp_row['zone_climatique']} {cp_found} | {title[:26]:<26} | {pretty} | {email or '-'}")

            db_query(
                """
                UPDATE "06_habitat_b2c"."file_exploration_cp"
                SET statut = 'termine', nb_contacts_trouves = %s, derniere_exploration_at = CURRENT_TIMESTAMP
                WHERE code_postal = %s AND requete_type = %s;
                """,
                params=[found_cp, cp, cp_row["requete_type"]],
            )
            time.sleep(0.25)

    print(f"\n=== FIN COLLECTE : total_jour={cur_today}/{args.target} (+{added_run} ce run) | credits_searchapi={credits_used} ===")


if __name__ == "__main__":
    main()
