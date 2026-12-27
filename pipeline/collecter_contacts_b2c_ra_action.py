"""
Pipeline Industriel Multi-Pays Habitat B2C v11 (--country FR par defaut, --country ES pret pour CAEs).
Nouveautes v11 :
  - Architecture modulaire multi-pays via market_profiles_b2c (FR: "06_habitat_b2c_ra" | ES: "07_habitat_es_cae")
  - Rattrapage ADEME historique dpe-v2 (2013-2021) en repli de dpe03existant (0 credit SearchAPI)
  - Verification DNS MX reelle (dnspython + cache RAM) avec promotion automatique d'un email secondaire valide
  - Crawl d'annuaires a 2 niveaux (jusqu'a 8 sous-fiches detail internes en parallele, 0 credit SearchAPI supp.)
  - Pool HTTP persistant (requests.Session) pour accelerer les appels BAN / ADEME / SIRENE / Passerelle DB
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import html
import io
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse
import requests
from requests.adapters import HTTPAdapter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_profiles_b2c as mp

csv.field_size_limit(2_000_000)

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

BASE_URL = (os.environ.get("CME_DB_API_URL") or "https://api-cme.comprendre-mon-energie.fr").rstrip("/")
DB_TOKEN = os.environ.get("CME_DB_API_TOKEN", "").strip()
SEARCH_KEY = os.environ.get("SEARCH_API_KEY_RA", "").strip()

HEADERS_DB = {"X-CME-Token": DB_TOKEN, "Content-Type": "application/json"}
HEADERS_WEB = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9,es-ES;q=0.8,es;q=0.7",
}

EMAIL_RE = re.compile(r"(?<![a-zA-Z0-9._%+\-])([a-zA-Z0-9._%+\-]{2,45}@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,8})\b")
CP_RE = re.compile(r"(?<!\d)(\d{5})(?!\d)")
CP_CITY_PAIR_RE = re.compile(r"(?<!\d)(\d{5})\s+([A-ZÀ-Ÿa-zà-ÿ][A-Za-zÀ-ÿ'’\- ]{2,38})")
HREF_RE = re.compile(r'href=["\']([^"\'#]+)["\']', re.IGNORECASE)
URL_STRIP_RE = re.compile(r"https?://\S+", re.IGNORECASE)
SMALL_SURF_RE = re.compile(r"\b([1-3]\d)\s*(?:m2|m²)\b", re.IGNORECASE)

CIV_TRAILING_STOP_RE = re.compile(
    r"\s+\b(?:T[ée]l\.?|T[ée]l[ée]phone|Tel[ée]fono|Portable|Mobile|M[óo]vil|Fixe|Mail|E-?mail|Courriel|Correo|"
    r"Adresse|Direcci[óo]n|Meubl[ée]s?|Chambres?|G[îi]tes?|Casa|Capacit[ée]|Classement|Tarifs?|Site|Web|"
    r"Rue|Route|Avenue|Chemin|Place|Impasse|Lieu[- ]dit|Calle|Avenida|Camino|Plaza)\b.*$",
    re.IGNORECASE,
)
METADATA_LINE_RE = re.compile(
    r"^(classement|meubl[ée]\s*\d|logements?\s*\d|\d+\s*[ée]toiles|capacit[ée]|tarifs?|prix|surface|"
    r"nombre\s+de|r[ée]sidence\s+secondaire|appartement|studio|semaine|nuit[ée]e|week-end|ouvert|"
    r"toute\s+l'ann[ée]e|description|contact|adresse|t[ée]l|mail|courriel|site\s+web|personnes|"
    r"chambre\s+\d|\d+\s+personnes|\d+\s+chambres|\d+\s+plazas|categor[íi]a|\d{5}\b)",
    re.IGNORECASE,
)

GENERIC_TITLES = ("donnez nous votre avis", "livre d'or", "accueil", "contact", "bienvenue", "hebergements etape", "inicio", "contacto")
GENERIC_NAME_KEYS = {
    "gite", "gites", "chambredhotes", "chambresdhotes", "meubledetourisme",
    "meublesdetourisme", "location", "maisondevacances", "hebergement",
    "giterural", "chambredhote", "gitesetchambresdhotes", "sejourhebergement",
    "proprietaireparticulier", "casarural", "alojamientorural", "propietarioparticular",
}

HTTP_SESS = requests.Session()
_adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
HTTP_SESS.mount("https://", _adapter)
HTTP_SESS.mount("http://", _adapter)


import time as _db_time
import requests as _db_requests

_DB_SESS = _db_requests.Session()
_DB_LAST_USED = 0.0


def _reset_db_sess():
    global _DB_SESS, _DB_LAST_USED
    try:
        _DB_SESS.close()
    except Exception:
        pass
    _DB_SESS = _db_requests.Session()
    _DB_LAST_USED = 0.0


def _post_db_resilient(url, headers=None, json=None, timeout=55, max_attempts=5, **kwargs):
    global _DB_LAST_USED
    last_err = None
    eff_timeout = (15, timeout) if isinstance(timeout, (int, float)) else timeout
    for attempt in range(1, max_attempts + 1):
        # Recycle tout socket Keep-Alive inactif > 3s avant le POST (evite le FIN/RST Apache)
        if _DB_LAST_USED and (_db_time.monotonic() - _DB_LAST_USED) > 3.0:
            _reset_db_sess()
        req_headers = dict(headers or {})
        if attempt > 1:
            req_headers["Connection"] = "close"
        try:
            resp = _DB_SESS.post(url, headers=req_headers, json=json, timeout=eff_timeout, **kwargs)
            _DB_LAST_USED = _db_time.monotonic()
            is_transient_http = resp.status_code in (408, 429, 502, 503, 504) or (
                resp.status_code == 500 and "application/json" not in resp.headers.get("Content-Type", "").lower()
            )
            if is_transient_http and attempt < max_attempts:
                wait_s = min(15.0, 1.5 * (2 ** (attempt - 1)))
                print(f"  [DB-RETRY {attempt}/{max_attempts}] HTTP {resp.status_code} sur api-cme -> pause {wait_s:.1f}s")
                _reset_db_sess()
                _db_time.sleep(wait_s)
                continue
            return resp
        except (
            _db_requests.exceptions.ConnectionError,
            _db_requests.exceptions.Timeout,
            _db_requests.exceptions.ChunkedEncodingError,
        ) as exc:
            last_err = exc
            _reset_db_sess()
            if attempt >= max_attempts:
                raise
            wait_s = min(15.0, 1.5 * (2 ** (attempt - 1)))
            print(f"  [DB-RETRY {attempt}/{max_attempts}] {type(exc).__name__} sur api-cme -> reconnexion dans {wait_s:.1f}s")
            _db_time.sleep(wait_s)
    raise last_err


import time as _sapi_time

_SEARCHAPI_DISABLED_REASON = None


def _call_searchapi_safe(sess, params=None, timeout=25):
    """Interroge SearchAPI avec 2 essais reseau et bascule sans planter si le quota est epuise (402/429)."""
    global _SEARCHAPI_DISABLED_REASON
    if _SEARCHAPI_DISABLED_REASON:
        return None
    for attempt in range(1, 3):
        try:
            resp = sess.get("https://www.searchapi.io/api/v1/search", params=params, timeout=timeout)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (401, 402, 403, 429):
                _SEARCHAPI_DISABLED_REASON = f"HTTP {resp.status_code}: {(resp.text or '')[:140]}"
                print(f"  [SEARCHAPI-STOP] Quota/acces bloque ({_SEARCHAPI_DISABLED_REASON}) -> cloture sur S7 + tampon.")
                return None
            if resp.status_code >= 500 and attempt == 1:
                _sapi_time.sleep(3.0)
                continue
            print(f"  [SEARCHAPI-WARN] HTTP {resp.status_code} ignore (requete conservee en file).")
            return None
        except Exception as exc:
            if attempt == 1:
                _sapi_time.sleep(3.0)
                continue
            print(f"  [SEARCHAPI-WARN] {type(exc).__name__} ignore (requete conservee en file).")
            return None
    return None


def db_query(sql, params=None):
    payload = {"sql": sql}
    if params is not None:
        payload["params"] = params
    for attempt in range(3):
        r = _post_db_resilient(f"{BASE_URL}/api/db/query", headers=HEADERS_DB, json=payload, timeout=55)
        if r.status_code >= 500 and attempt < 2:
            time.sleep(2 * (attempt + 1))
            continue
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "ok":
            raise RuntimeError(data)
        return data.get("rows", [])
    return []


def norm_city_slug(name):
    s = mp.strip_accents(str(name or "")).lower()
    s = re.sub(r"\bst\b", "saint", s)
    s = re.sub(r"\bste\b", "sainte", s)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


def is_pavillonnaire_commune(c_info):
    pop = int(c_info.get("population") or 0)
    nb_m = int(c_info.get("nb_dpe_maisons") or 0)
    ratio = (nb_m / pop) if pop > 0 else 0.20
    return (pop <= 1000) or (pop <= 18000 and ratio >= 0.10) or (pop <= 30000 and ratio >= 0.16)


def passes_lexical_house_precheck(cfg, nom, addr, full_context_txt):
    raw_no_url = URL_STRIP_RE.sub(" ", f"{nom or ''} {addr or ''} {full_context_txt or ''}")
    norm_txt = mp.strip_accents(raw_no_url).lower()
    if cfg["collectif_bureau_pro_re"].search(norm_txt):
        return False
    if SMALL_SURF_RE.search(norm_txt):
        return False
    nom_low = mp.strip_accents(str(nom or "")).lower()
    if any(g in nom_low for g in GENERIC_TITLES):
        return False
    return True


def clean_civility_match(raw_civ):
    s = re.sub(r"\s+", " ", str(raw_civ or "").splitlines()[0]).strip(" -–|,;:")
    s = CIV_TRAILING_STOP_RE.sub("", s).strip(" -–|,;:")
    s = re.sub(r"^Mr\.?\s+(?:et|&)\s+Mme\b", "M. et Mme", s, flags=re.I)
    s = re.sub(r"^M\.?\s+(?:et|&)\s+Mme\b", "M. et Mme", s, flags=re.I)
    s = re.sub(r"^Mr\.?\s+", "M. ", s, flags=re.I)
    s = re.sub(r"^Mmes\s+", "Mme ", s, flags=re.I)
    s = re.sub(r"^Mlle\.?\s+", "Mme ", s, flags=re.I)
    tokens = s.split()
    if len(tokens) > 6:
        s = " ".join(tokens[:6])
    name_part = re.sub(
        r"^(?:M\.\s*et\s*Mme|Mme\s*et\s*M\.|Monsieur\s+et\s+Madame|M\.|Mme|Monsieur|Madame|"
        r"D\.\s*y\s*D[ñn]a\.|Don|Do[ñn]a|D[ñn]a\.|D\.|Sr\.|Sra\.)\s+",
        "",
        s,
        flags=re.I,
    ).strip()
    if len(name_part) < 2 or re.search(r"\d", name_part):
        return None
    return s[:60]


def make_name_key(nom):
    clean = re.sub(
        r"^(?:M\.\s*(?:et\s*Mme)?|Mme\s*(?:et\s*M\.)?|Monsieur|Madame|D\.|D[ñn]a\.|Don|Do[ñn]a|Sr\.|Sra\.|"
        r"Propri[ée]taire\s*—|Propietario\s*—)\s+",
        "",
        str(nom or ""),
        flags=re.I,
    )
    clean = clean.replace("(Propriétaire)", "").replace("(Propietario)", "")
    return re.sub(r"[^a-z]", "", mp.strip_accents(clean).lower())[:26]


def has_civil_identity(nom):
    s = str(nom or "").strip()
    return (
        s.startswith(("M. ", "Mme ", "M. et Mme ", "Mme et M. ", "Monsieur ", "Madame ", "D. ", "Dña. ", "Don ", "Doña ", "Sr. ", "Sra. "))
        or "(Propriétaire)" in s
        or "(Propietario)" in s
    )


def organize_phones(phone_tuples):
    by_e164 = {}
    for pr, e164, pt in phone_tuples:
        if e164 and e164 not in by_e164:
            by_e164[e164] = (pr, e164, pt)
    ordered = sorted(
        by_e164.values(),
        key=lambda x: 0 if x[2] == "mobile" else (1 if x[2] == "box_09" else 2),
    )
    if not ordered:
        return None, None, None, None
    prim = ordered[0]
    sec = " / ".join(x[0] for x in ordered[1:]) if len(ordered) > 1 else None
    return prim[0], prim[1], prim[2], sec


def clean_emails(cfg, text):
    out, seen = [], set()
    for m in EMAIL_RE.finditer(text or ""):
        cand = m.group(1).lower().rstrip(".-_")
        dom = cand.split("@", 1)[1]
        if any(b in dom for b in cfg["bad_email_domains"]) or cand.endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf")):
            continue
        if any(cand.startswith(pref) for pref in cfg["bad_email_prefixes"]):
            continue
        if cand not in seen:
            seen.add(cand)
            out.append(cand)
    return out


def derive_name_from_perso_email(cfg, prim_email):
    if not prim_email or "@" not in prim_email:
        return None
    loc, dom = prim_email.lower().split("@", 1)
    if dom not in cfg["perso_email_domains"]:
        return None
    loc_clean = re.sub(r"\d+$", "", loc)
    parts = [p for p in re.split(r"[._\-]+", loc_clean) if p]
    gen_em = {
        "gite", "gites", "contact", "info", "infos", "location", "locations", "maison",
        "chambre", "chambres", "accueil", "famille", "reservation", "reservations",
        "meuble", "tourisme", "ferme", "moulin", "chalet", "villa", "clos", "domaine", "logis",
        "casa", "casarural", "rural", "alojamiento", "reservas", "contacto", "finca", "masia",
    }
    lbl = cfg["owner_fallback_label"]
    if len(parts) == 2 and all(p.isalpha() and p not in gen_em for p in parts):
        p0, p1 = parts[0], parts[1]
        if len(p0) >= 3 and len(p1) >= 3:
            return f"{p0.capitalize()} {p1.capitalize()} ({lbl})"[:60]
        if 1 <= len(p0) <= 2 and len(p1) >= 4:
            return f"{p0.upper()}. {p1.capitalize()} ({lbl})"[:60]
        if len(p0) >= 4 and 1 <= len(p1) <= 2:
            return f"{p1.upper()}. {p0.capitalize()} ({lbl})"[:60]
    return None


def extract_clean_contact_name(cfg, blk, page_title, addr_street, commune, prim_email):
    phone_re = cfg["phone_re"]
    civ_m = cfg["civ_re"].search(blk or "")
    if civ_m:
        cleaned_c = clean_civility_match(civ_m.group(1))
        if cleaned_c:
            return cleaned_c

    lab_m = cfg["labeled_owner_re"].search(blk or "")
    if lab_m:
        cand_l = clean_civility_match(lab_m.group(1)) or lab_m.group(1).strip()[:55]
        if cand_l and not any(g in mp.strip_accents(cand_l).lower() for g in ("gite", "chambre", "mairie", "office", "tourisme", "ayuntamiento", "turismo")):
            if not has_civil_identity(cand_l):
                cand_l = f"{cand_l} ({cfg['owner_fallback_label']})"
            return cand_l[:60]

    em_name = derive_name_from_perso_email(cfg, prim_email)
    if em_name:
        return em_name

    for raw_ln in (blk or "").splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip(" -–|:•\t")
        if not (4 <= len(ln) <= 56):
            continue
        if phone_re.search(ln) or "@" in ln or "http" in ln.lower() or CP_RE.search(ln):
            continue
        if METADATA_LINE_RE.search(mp.strip_accents(ln)) or METADATA_LINE_RE.search(ln):
            continue
        if re.search(r"(?:–|-|,)\s*\d{1,4}\s+", ln):
            continue
        if re.match(r"^\d{1,4}\s*(?:bis|ter)?\s+(?:le|la|les|rue|route|avenue|place|chemin|impasse|boulevard|calle|avda|camino)\b", mp.strip_accents(ln), re.I):
            continue
        low = mp.strip_accents(ln).lower()
        if any(g in low for g in GENERIC_TITLES):
            continue
        return ln[:60]

    loc_label = (addr_street or commune or cfg["house_note_prefix"]).strip()
    return f"{cfg['owner_fallback_label']} — {loc_label}"[:60]


def resolve_cp_and_commune_in_text(text, cp_to_communes, default_commune_row=None):
    for m in CP_CITY_PAIR_RE.finditer(text or ""):
        cp_cand = m.group(1)
        if cp_cand not in cp_to_communes:
            continue
        after_slug = norm_city_slug(m.group(2))
        for c_row in cp_to_communes[cp_cand]:
            c_slug = c_row["slug"]
            if after_slug.startswith(c_slug) or c_slug.startswith(after_slug[:max(5, len(c_slug))]):
                return c_row

    for m in CP_RE.finditer(text or ""):
        cp_cand = m.group(1)
        if cp_cand not in cp_to_communes:
            continue
        if default_commune_row and cp_cand[:2] != default_commune_row["code_dept"][:2]:
            continue
        return cp_to_communes[cp_cand][0]

    return default_commune_row


def detect_page_commune(cfg, url, raw_html_or_text, title, cp_to_communes, slug_to_commune):
    host = urlparse(url or "").netloc.lower().replace("www.", "")
    dom_base = host.split(".")[0]
    for pref in cfg["muni_url_prefixes"]:
        if dom_base.startswith(pref):
            dom_base = dom_base[len(pref):]
            break
    dom_slug = norm_city_slug(dom_base)
    if dom_slug in slug_to_commune:
        return slug_to_commune[dom_slug]

    plain_full = html.unescape(re.sub(r"<[^>]+>", " ", (title or "") + " " + (raw_html_or_text or "")[:180000]))
    return resolve_cp_and_commune_in_text(plain_full, cp_to_communes, None)


def extract_blocks_from_pdf_bytes(cfg, raw_bytes):
    phone_re = cfg["phone_re"]
    civ_re = cfg["civ_re"]
    if PdfReader is None or not raw_bytes:
        return [], ""
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception:
        return [], ""
    blocks, all_txt = [], []
    for page in reader.pages[:18]:
        try:
            txt = page.extract_text() or ""
        except Exception:
            continue
        all_txt.append(txt[:8000])
        if not phone_re.search(txt):
            continue
        cur_lines, cur_phones = [], 0
        for raw_ln in txt.splitlines():
            ln = re.sub(r"\s+", " ", raw_ln).strip()
            if not ln:
                if cur_lines and cur_phones > 0:
                    blocks.append("\n".join(cur_lines))
                    cur_lines, cur_phones = [], 0
                continue
            ln_phones = len(phone_re.findall(ln))
            is_new_hdr = bool(civ_re.search(ln)) or bool(re.match(r"^(?:g[îi]te|chambre|maison|villa|pavillon|casa\s+rural|chez\s)", ln, re.I))
            if cur_phones > 0 and (is_new_hdr or (cur_phones + ln_phones > 2)):
                blocks.append("\n".join(cur_lines))
                cur_lines, cur_phones = [ln], ln_phones
            else:
                cur_lines.append(ln)
                cur_phones += ln_phones
        if cur_lines and cur_phones > 0:
            blocks.append("\n".join(cur_lines))
    return [b for b in blocks if 1 <= len(phone_re.findall(b)) <= 3], "\n".join(all_txt)


def _parse_html_to_phone_blocks(cfg, full_raw_html):
    phone_re = cfg["phone_re"]
    civ_re = cfg["civ_re"]
    raw = re.sub(r"(?is)<(script|style|noscript|svg|head|footer|nav)\b.*?</\1>", " ", full_raw_html)
    raw = re.sub(
        r'(?is)<a\b[^>]*href=["\']mailto:([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,8})(?:\?[^"\']*)?["\'][^>]*>(.*?)</a>',
        r" \1 \2 ",
        raw,
    )
    raw = re.sub(
        r"(?<=[a-zA-Z0-9._%+\-])</?(?:span|font|b|i|em|strong)\b[^>]*>(?=[a-zA-Z0-9._%+\-@])",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    raw = re.sub(r"</?(?:tr|li|article|section|hr|h[1-5])\b[^>]*>", "\n||BLOCK||\n", raw, flags=re.IGNORECASE)
    raw = re.sub(r"</?(?:p|div|blockquote)\b[^>]*>", "\n\n", raw, flags=re.IGNORECASE)
    raw = re.sub(r"(?:<br\b[^>]*>|</td>|</th>)", "\n", raw, flags=re.IGNORECASE)
    raw = re.sub(r"<[^>]+>", " ", raw)

    txt = html.unescape(raw).replace("\xa0", " ")
    txt = re.sub(r"[ \t\r]+", " ", txt)

    final_blocks = []
    for seg in txt.split("||BLOCK||"):
        seg = seg.strip()
        if not seg or not phone_re.search(seg):
            continue
        paras = [p.strip() for p in re.split(r"\n\s*\n", seg) if p.strip()]
        paras_with_phone = [p for p in paras if phone_re.search(p)]
        if len(paras_with_phone) <= 1:
            candidates = [seg]
        else:
            candidates, pending_header = [], ""
            for p in paras:
                if phone_re.search(p):
                    candidates.append((pending_header + "\n" + p).strip() if pending_header else p)
                    pending_header = ""
                elif not EMAIL_RE.search(p) and len(p) <= 80:
                    pending_header = p
                elif candidates:
                    candidates[-1] = candidates[-1] + "\n" + p

        for cand in candidates:
            if len(phone_re.findall(cand)) <= 2:
                final_blocks.append(cand)
            else:
                cur_lines, cur_has_phone = [], False
                for ln in [l.strip() for l in cand.splitlines() if l.strip()]:
                    is_new_owner = bool(civ_re.search(ln)) or bool(re.match(r"^(?:g[îi]te|chambre|maison|villa|pavillon|casa\s+rural)", ln, re.I))
                    if cur_has_phone and is_new_owner:
                        final_blocks.append("\n".join(cur_lines))
                        cur_lines = [ln]
                        cur_has_phone = bool(phone_re.search(ln))
                    else:
                        cur_lines.append(ln)
                        if phone_re.search(ln):
                            cur_has_phone = True
                if cur_lines and cur_has_phone:
                    final_blocks.append("\n".join(cur_lines))

    return [b for b in final_blocks if 1 <= len(phone_re.findall(b)) <= 3]


def _fetch_detail_subpage(cfg, sub_url):
    try:
        r = HTTP_SESS.get(sub_url, headers=HEADERS_WEB, timeout=6, allow_redirects=True)
        if r.status_code != 200 or "text/html" not in (r.headers.get("Content-Type") or "").lower():
            return []
        return _parse_html_to_phone_blocks(cfg, r.text[:140000])[:2]
    except Exception:
        return []


def fetch_structured_blocks(cfg, url, allow_subcrawl=True):
    """Extrait les blocs contacts directs + explore jusqu'a 8 sous-fiches detail internes si l'annuaire masque les numeros."""
    low_u = (url or "").lower()
    if not url or low_u.endswith((".doc", ".docx", ".xls", ".xlsx", ".zip")):
        return [], ""
    if any(b in low_u for b in cfg["blocked_site_domains"]):
        return [], ""
    try:
        r = HTTP_SESS.get(url, headers=HEADERS_WEB, timeout=10, allow_redirects=True, stream=True)
        if r.status_code != 200:
            return [], ""
        final_u = r.url
        if any(b in final_u.lower() for b in cfg["blocked_site_domains"]):
            r.close()
            return [], ""
        ctype = (r.headers.get("Content-Type") or "").lower()
        chunks, size = [], 0
        max_bytes = 2600000 if ("application/pdf" in ctype or low_u.endswith(".pdf")) else 260000
        for ch in r.iter_content(chunk_size=32768):
            chunks.append(ch)
            size += len(ch)
            if size >= max_bytes:
                break
        r.close()
        raw_bytes = b"".join(chunks)
    except Exception:
        return [], ""

    if "application/pdf" in ctype or low_u.endswith(".pdf"):
        return extract_blocks_from_pdf_bytes(cfg, raw_bytes)
    if "text/html" not in ctype:
        return [], ""

    full_raw_html = raw_bytes.decode("utf-8", errors="replace")
    raw_ctx = full_raw_html[:15000] + " " + full_raw_html[-15000:]
    blocks = _parse_html_to_phone_blocks(cfg, full_raw_html)

    # NOUVEAU V11 : Crawl a 2 niveaux (0 credit SearchAPI) sur les annuaires municipaux / OT / Turismo Rural
    if allow_subcrawl and len(blocks) < 6:
        base_host = urlparse(final_u).netloc.lower()
        detail_urls = []
        for href in HREF_RE.findall(full_raw_html[:120000]):
            if href.startswith(("mailto:", "tel:", "javascript:")):
                continue
            full_sub = urljoin(final_u, href).split("#")[0].rstrip("/")
            parsed_sub = urlparse(full_sub)
            if parsed_sub.netloc.lower() != base_host or full_sub.rstrip("/") == final_u.rstrip("/"):
                continue
            if cfg["detail_link_re"].search(parsed_sub.path) and full_sub not in detail_urls:
                detail_urls.append(full_sub)
            if len(detail_urls) >= 8:
                break

        if detail_urls:
            with ThreadPoolExecutor(max_workers=4) as ex:
                for sub_blks in ex.map(lambda u: _fetch_detail_subpage(cfg, u), detail_urls):
                    blocks.extend(sub_blks)

    return blocks, raw_ctx


def deep_find_site_owner_contacts(cfg, country, url, dept_code):
    low_u = (url or "").lower()
    if not url or any(b in low_u for b in cfg["blocked_site_domains"]):
        return [], [], None, False
    found_emails, found_phones = [], []
    owner_name = None
    try:
        r = HTTP_SESS.get(url, headers=HEADERS_WEB, timeout=7, allow_redirects=True)
        if r.status_code != 200 or "text/html" not in (r.headers.get("Content-Type") or "").lower():
            return [], [], None, False
        if any(b in r.url.lower() for b in cfg["blocked_site_domains"]):
            return [], [], None, True
        pages_html = [r.text[:100000]]
        home_sample = mp.strip_accents(re.sub(r"<[^>]+>", " ", r.text[:25000])).lower()
        if any(bad in home_sample for bad in ("panier d'achat", "ajouter au panier", "nos magasins", "bailleur social", "anadir al carrito")):
            return [], [], None, True
        if cfg["collectif_bureau_pro_re"].search(URL_STRIP_RE.sub(" ", home_sample[:12000])):
            return [], [], None, True

        base_host = urlparse(r.url).netloc.lower()
        sub_urls = []
        for href in HREF_RE.findall(r.text[:60000]):
            low = href.lower()
            if low.startswith("mailto:"):
                found_emails.extend(clean_emails(cfg, low))
            elif any(k in low for k in ("mention", "legal", "aviso", "contact", "propos", "reserv", "infos")):
                full = urljoin(r.url, href)
                if urlparse(full).netloc.lower() == base_host and full not in sub_urls:
                    sub_urls.append(full)
        for sub in sub_urls[:2]:
            rs = HTTP_SESS.get(sub, headers=HEADERS_WEB, timeout=6, allow_redirects=True)
            if rs.status_code == 200:
                pages_html.append(rs.text[:80000])

        for raw_h in pages_html:
            cleaned = html.unescape(re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw_h))
            plain = re.sub(r"<[^>]+>", " ", cleaned)
            if re.search(r"\b(sarl|sas|sasu|eurl|sci|siret|rcs|s\.l\.u?|s\.a\.u?)\b", mp.strip_accents(plain).lower()):
                return [], [], None, True
            found_emails.extend(clean_emails(cfg, cleaned))
            for pm in cfg["phone_re"].finditer(plain):
                pr, e164, pt = mp.normalize_phone_market(country, pm.group(1), dept_code)
                if e164:
                    found_phones.append((pr, e164, pt))
            if not owner_name:
                cm = cfg["civ_re"].search(plain)
                if cm:
                    owner_name = clean_civility_match(cm.group(1))
                if not owner_name:
                    om = cfg["labeled_owner_re"].search(plain)
                    if om:
                        owner_name = clean_civility_match(om.group(1))
    except Exception:
        pass
    return found_phones[:4], found_emails[:3], owner_name, False


def compute_offre_and_score(cfg, zone_clim, default_offre, ptype, email_ok, hit, mode_m, pct_efg, is_named_person, is_cert_house):
    sc = 46.0 + (15.0 if ptype == "mobile" else 4.0) + (15.0 if email_ok else 0.0)
    if is_named_person:
        sc += 9.0
    if is_cert_house:
        sc += 6.0
    offre = default_offre or cfg["default_offre_by_zone"].get(zone_clim, cfg["priority_pac_offre"])

    if hit:
        sc += 8.0 if mode_m == "exact_ban" else 4.0
        dpe = str(hit.get("etiquette_dpe") or "").upper()
        en = mp.strip_accents(str(hit.get("type_energie_principale_chauffage") or "")).lower()
        is_foss_or_elec = any(k in en for k in ("fioul", "gaz", "gpl", "propane", "elec", "charbon", "catastro"))
        if dpe in ("E", "F", "G"):
            sc += 12.0
            if zone_clim in cfg["hot_zones"] and is_foss_or_elec:
                offre = cfg["priority_pac_offre"]
        else:
            sc += 3.0
            if zone_clim in cfg["solar_zones"] and dpe in ("A", "B", "C"):
                offre = cfg["solar_offre"]
    elif pct_efg >= 40.0:
        sc += 4.0

    return offre, min(100.0, round(sc, 1))


def allocate_daily_lot(schema, target_contacts):
    cur_n = int(db_query(f"""
        SELECT COUNT(*) AS n
        FROM "{schema}"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible = 'PARTICULIER_PUR'
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    needed = max(0, target_contacts - cur_n)
    if needed == 0:
        return cur_n, 0

    buf_rows = db_query(f"""
        SELECT id_ban, nom_trouve, type_telephone, email_trouve, email_mx_valide,
               zone_climatique, score_confiance, notes_audit
        FROM "{schema}"."poc_matching_contacts"
        WHERE lot_date IS NULL
          AND statut_cible = 'PARTICULIER_PUR'
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)
    if not buf_rows:
        return cur_n, 0

    def potential_rank(r):
        notes = str(r.get("notes_audit") or "")
        exact_house = 1 if "ADEME=[exact_ban]" in notes else 0
        dpe_efg = 1 if re.search(r"DPE [EFG]\b", notes) else 0
        civ = 1 if has_civil_identity(r.get("nom_trouve")) else 0
        em_ok = 1 if (r.get("email_trouve") and r.get("email_mx_valide") is not False) else 0
        mob = 1 if r.get("type_telephone") == "mobile" else 0
        contact_completeness = (2 if mob else 0) + (2 if em_ok else 0) + (1 if civ else 0)
        energy_potential = (2 if exact_house else 0) + (2 if dpe_efg else 0)
        return (contact_completeness + energy_potential, float(r.get("score_confiance") or 0))

    buf_rows.sort(key=potential_rank, reverse=True)
    chosen_ids = [r["id_ban"] for r in buf_rows[:needed]]

    if chosen_ids:
        ph = ", ".join(["%s"] * len(chosen_ids))
        db_query(
            f'UPDATE "{schema}"."poc_matching_contacts" SET lot_date = CURRENT_DATE WHERE id_ban IN ({ph});',
            params=chosen_ids,
        )
    return cur_n + len(chosen_ids), len(chosen_ids)


def log_daily_observability(schema, country, added_buffer, merged_run, credits_used, t0):
    dur = round(time.time() - t0, 1)
    summary = db_query(rf"""
        SELECT
            COUNT(*) AS tot,
            SUM(CASE WHEN type_telephone = 'mobile' THEN 1 ELSE 0 END) AS mob,
            SUM(CASE WHEN email_trouve IS NOT NULL THEN 1 ELSE 0 END) AS em,
            SUM(CASE WHEN notes_audit ~ 'DPE [EFG]' THEN 1 ELSE 0 END) AS efg,
            COUNT(DISTINCT code_dept) AS nb_depts
        FROM "{schema}"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible = 'PARTICULIER_PUR'
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]

    buf_rem = int(db_query(f"""
        SELECT COUNT(*) AS n
        FROM "{schema}"."poc_matching_contacts"
        WHERE lot_date IS NULL
          AND statut_cible = 'PARTICULIER_PUR'
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    by_src = db_query(f"""
        SELECT COALESCE(NULLIF(SPLIT_PART(source_matching, ':', 2), ''), source_matching) AS src, COUNT(*) AS n
        FROM "{schema}"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible = 'PARTICULIER_PUR'
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL
        GROUP BY 1 ORDER BY 2 DESC;
    """)
    src_str = ", ".join(f"{r['src']}:{r['n']}" for r in by_src) + f" | Zones:{summary['nb_depts']} | Tampon:{buf_rem}"

    rem_web = int(db_query(f'SELECT COUNT(*) AS n FROM "{schema}"."file_requetes_s2_s3" WHERE statut=\'a_faire\';')[0]["n"])
    rem_cp = int(db_query(f'SELECT COUNT(*) AS n FROM "{schema}"."file_exploration_cp" WHERE statut=\'a_faire\';')[0]["n"])

    db_query(
        f"""
        INSERT INTO "{schema}"."journal_collecte_quotidienne" (
            run_date, total_jour, ajoutes_dernier_run, enrichis_dernier_run,
            nb_mobiles, nb_emails, nb_dpe_efg, credits_searchapi,
            repartition_sources, restant_web_queries, restant_cp_maps, duree_sec, updated_at
        ) VALUES (
            CURRENT_DATE, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s, %s, CURRENT_TIMESTAMP
        )
        ON CONFLICT (run_date) DO UPDATE SET
            total_jour = EXCLUDED.total_jour,
            ajoutes_dernier_run = EXCLUDED.ajoutes_dernier_run,
            enrichis_dernier_run = EXCLUDED.enrichis_dernier_run,
            nb_mobiles = EXCLUDED.nb_mobiles,
            nb_emails = EXCLUDED.nb_emails,
            nb_dpe_efg = EXCLUDED.nb_dpe_efg,
            credits_searchapi = COALESCE("{schema}"."journal_collecte_quotidienne".credits_searchapi, 0) + EXCLUDED.credits_searchapi,
            repartition_sources = EXCLUDED.repartition_sources,
            restant_web_queries = EXCLUDED.restant_web_queries,
            restant_cp_maps = EXCLUDED.restant_cp_maps,
            duree_sec = COALESCE("{schema}"."journal_collecte_quotidienne".duree_sec, 0) + EXCLUDED.duree_sec,
            updated_at = CURRENT_TIMESTAMP;
        """,
        params=[
            int(summary["tot"] or 0), added_buffer, merged_run,
            int(summary["mob"] or 0), int(summary["em"] or 0), int(summary["efg"] or 0), credits_used,
            src_str[:240], rem_web, rem_cp, dur,
        ],
    )
    print(f"[OBSERVABILITE V11 {country}] Lot_Jour={summary['tot']} | Mobiles={summary['mob']} | Emails={summary['em']} | DPE_EFG={summary['efg']} | Tampon={buf_rem} | Credits_Run={credits_used}")


def main():
    t0 = time.time()
    parser = argparse.ArgumentParser()
    parser.add_argument("--country", type=str, default=os.environ.get("MARKET_COUNTRY", "FR"))
    parser.add_argument("--target", type=int, default=int(os.environ.get("TARGET_CONTACTS", "30")))
    parser.add_argument("--prefetch-buffer", type=int, default=int(os.environ.get("PREFETCH_BUFFER", "15")))
    parser.add_argument("--max-credits", type=int, default=int(os.environ.get("MAX_CREDITS", "35")))
    args = parser.parse_args()

    country = args.country.strip().upper()
    cfg = mp.get_market_profile(country)
    cfg = dict(cfg)
    cfg["schema"] = os.environ.get("RA_DB_SCHEMA", "06_habitat_b2c_ra")
    schema = cfg["schema"]

    if not DB_TOKEN or not SEARCH_KEY:
        raise SystemExit("Variables CME_DB_API_TOKEN et SEARCH_API_KEY requises.")

    cur_today = int(db_query(f"""
        SELECT COUNT(*) AS n
        FROM "{schema}"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible = 'PARTICULIER_PUR'
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    cur_buffer = int(db_query(f"""
        SELECT COUNT(*) AS n
        FROM "{schema}"."poc_matching_contacts"
        WHERE lot_date IS NULL
          AND statut_cible = 'PARTICULIER_PUR'
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    needed_today = max(0, args.target - cur_today)
    pool_goal = needed_today + max(0, args.prefetch_buffer)

    print(f"=== COLLECTEUR B2C V11 [{country} -> {schema}] : Lot_Jour={cur_today}/{args.target} | Tampon={cur_buffer} (cible={pool_goal}) | DNS_MX={'dnspython' if mp.DNS_AVAILABLE else 'socket'} ===")

    insee_stats = {}
    cp_to_communes = {}
    slug_counts, slug_first = {}, {}

    for r in db_query(f"""
        SELECT z.code_insee, z.code_postal, z.code_dept, r.zone_climatique, r.offre_prioritaire,
               z.nom_commune, z.pct_dpe_efg, z.population, z.nb_dpe_maisons, z.nb_dpe_efg
        FROM "{schema}"."zones_scoring_communes" z
        JOIN "{schema}"."ref_departements_france" r ON r.code_dept = z.code_dept
        WHERE r.urbain_dense = FALSE
        ORDER BY z.nb_dpe_efg DESC NULLS LAST, z.population DESC NULLS LAST;
    """):
        c_slug = norm_city_slug(r["nom_commune"])
        r["slug"] = c_slug
        if r.get("code_insee"):
            insee_stats[r["code_insee"]] = r
        cp_k = r.get("code_postal")
        if cp_k:
            cp_to_communes.setdefault(cp_k, []).append(r)
        if len(c_slug) >= 4:
            slug_counts[c_slug] = slug_counts.get(c_slug, 0) + 1
            slug_first.setdefault(c_slug, r)

    slug_to_unique_commune = {s: slug_first[s] for s, cnt in slug_counts.items() if cnt == 1 and slug_first[s].get("code_postal")}

    b2c_records = {}
    phone_to_id, email_to_id, namecp_to_id = {}, {}, {}
    blacklisted_phones = set()
    seen_det_ids = set()

    for r in db_query(f"""
        SELECT id_ban, code_dept, code_postal, nom_trouve, telephone_brut, telephone_e164,
               type_telephone, telephones_secondaires, email_trouve, emails_secondaires,
               statut_cible, source_matching
        FROM "{schema}"."poc_matching_contacts";
    """):
        seen_det_ids.add(r["id_ban"])
        dept_r = r.get("code_dept")
        p_list = []
        if r.get("telephone_e164"):
            p_list.append((r.get("telephone_brut") or "", r["telephone_e164"], r.get("type_telephone") or "fixe"))
        for sp in str(r.get("telephones_secondaires") or "").split("/"):
            pr, e164, pt = mp.normalize_phone_market(country, sp.strip(), dept_r)
            if e164:
                p_list.append((pr, e164, pt))

        e_list = []
        if r.get("email_trouve"):
            e_list.append(r["email_trouve"].strip().lower())
        for se in str(r.get("emails_secondaires") or "").split("/"):
            if "@" in se:
                e_list.append(se.strip().lower())

        is_active = (
            r.get("statut_cible") == "PARTICULIER_PUR"
            and str(r.get("source_matching") or "").startswith("piste_b_")
        )
        if not is_active:
            for _, e164, _ in p_list:
                blacklisted_phones.add(e164)
            continue

        rid = r["id_ban"]
        b2c_records[rid] = {"phones": p_list, "emails": e_list, "dept": dept_r, "nom": r.get("nom_trouve") or ""}
        for _, e164, _ in p_list:
            phone_to_id[e164] = rid
        for em in e_list:
            email_to_id[em] = rid
        nk = make_name_key(r.get("nom_trouve"))
        if r.get("code_postal") and len(nk) >= 7 and nk not in GENERIC_NAME_KEYS:
            namecp_to_id[(r["code_postal"], nk)] = rid

    # Anti-doublon inter-bras (lecture seule sur le Bras A national 06_habitat_b2c)
    try:
        _arm_a_res = db_query("""
            SELECT telephone_e164, COALESCE(telephones_secondaires, '') AS tsec
            FROM "06_habitat_b2c"."poc_matching_contacts"
            WHERE code_dept IN ('01','07','26','38','42','69','73','74')
              AND telephone_e164 IS NOT NULL;
        """)
        _arm_a_rows = _arm_a_res.get("rows", []) if isinstance(_arm_a_res, dict) else (_arm_a_res or [])
        for _ra_r in _arm_a_rows:
            if _ra_r.get("telephone_e164"):
                blacklisted_phones.add(str(_ra_r["telephone_e164"]).strip())
            for _m_p in cfg["phone_re"].finditer(str(_ra_r.get("tsec") or "")):
                _, _e164_s, _ = mp.normalize_phone_market(country, _m_p.group(1))
                if _e164_s:
                    blacklisted_phones.add(_e164_s)
        print(f"  [ANTI-DOUBLON A->B] {len(_arm_a_rows)} foyer(s) Rhone-Alpes du Bras A exclus en lecture seule.")
    except Exception as _e_dedup:
        print(f"  [ANTI-DOUBLON A->B] Avertissement lecture Bras A : {_e_dedup}")

    def try_merge_or_check_blacklist(cand_phones, cand_emails, cp, nom_fiche):
        if any(e164 in blacklisted_phones for _, e164, _ in cand_phones):
            return "blacklisted", None
        match_id = None
        for _, e164, _ in cand_phones:
            if e164 in phone_to_id:
                match_id = phone_to_id[e164]
                break
        if not match_id:
            for em in cand_emails:
                if em in email_to_id:
                    match_id = email_to_id[em]
                    break
        if not match_id:
            nk = make_name_key(nom_fiche)
            if cp and len(nk) >= 7 and nk not in GENERIC_NAME_KEYS and (cp, nk) in namecp_to_id:
                match_id = namecp_to_id[(cp, nk)]

        if not match_id:
            return "new", None

        rec = b2c_records[match_id]
        old_e164s = {x[1] for x in rec["phones"]}
        old_ems = set(rec["emails"])
        has_new_p = any(x[1] not in old_e164s for x in cand_phones)
        has_new_e = any(e not in old_ems for e in cand_emails)
        upgrade_name = (not has_civil_identity(rec["nom"])) and has_civil_identity(nom_fiche)

        if has_new_p or has_new_e or upgrade_name:
            combined_p = rec["phones"] + cand_phones
            combined_e = rec["emails"] + cand_emails
            prim_p, prim_e164, prim_pt, sec_p = organize_phones(combined_p)
            prim_em, mx_ok, sec_em = mp.select_best_verified_emails(combined_e, cfg["perso_email_domains"])
            new_nom = nom_fiche[:60] if upgrade_name else rec["nom"][:60]
            db_query(
                f"""
                UPDATE "{schema}"."poc_matching_contacts"
                SET nom_trouve = %s,
                    telephone_brut = %s,
                    telephone_e164 = %s,
                    type_telephone = %s,
                    telephones_secondaires = %s,
                    email_trouve = %s,
                    email_mx_valide = COALESCE(%s, email_mx_valide),
                    emails_secondaires = %s
                WHERE id_ban = %s;
                """,
                params=[new_nom, prim_p, prim_e164, prim_pt, sec_p, prim_em, mx_ok, sec_em, match_id],
            )
            rec["phones"], rec["emails"], rec["nom"] = combined_p, combined_e, new_nom
            for _, e164, _ in cand_phones:
                phone_to_id[e164] = match_id
            for em in cand_emails:
                email_to_id[em] = match_id
        return "merged", match_id

    def save_to_buffer(canal_tag, c_info, addr_street, nom_fiche, cand_phones, cand_emails, link_ref, full_context_txt):
        nonlocal cur_buffer, added_buffer
        if not passes_lexical_house_precheck(cfg, nom_fiche, addr_street, full_context_txt):
            return False

        cp = c_info["code_postal"]
        dept = c_info["code_dept"]
        prim_p, prim_e164, prim_pt, sec_p = organize_phones(cand_phones)
        prim_em, mx_ok, sec_em = mp.select_best_verified_emails(cand_emails, cfg["perso_email_domains"])
        det_id = f"B2C_{dept}_" + hashlib.md5(f"{prim_e164}|{cp}".encode("utf-8")).hexdigest()[:10]
        if det_id in seen_det_ids:
            return False

        is_house, geo, hit, mode_m, is_cert_house = mp.verify_individual_house_market(
            country, addr_street, c_info, f"{nom_fiche} {full_context_txt}", canal_tag, is_pavillonnaire_commune, HTTP_SESS
        )
        if not is_house:
            if "collectif" in mode_m or "plurifamiliar" in mode_m:
                for _, pe164, _ in cand_phones:
                    blacklisted_phones.add(pe164)
            return False

        exact_c = insee_stats.get(geo["citycode"], c_info) if (geo and geo.get("citycode")) else c_info
        if not is_cert_house and not is_pavillonnaire_commune(exact_c):
            return False

        st_b2c = mp.qualify_strict_particulier_market(
            country, nom_fiche, addr_street, cp, full_context_txt, has_civil_identity, HTTP_SESS
        )
        if st_b2c != "PARTICULIER_PUR":
            for _, pe164, _ in cand_phones:
                blacklisted_phones.add(pe164)
            return False

        comm_name, pct_comm = exact_c["nom_commune"], float(exact_c.get("pct_dpe_efg") or 0)
        comm_ctx = f"{comm_name[:18]} ({pct_comm:.1f}%)"

        if hit:
            dpe = str(hit.get("etiquette_dpe") or "?").upper()
            en = str(hit.get("type_energie_principale_chauffage") or "?")[:16]
            sf = hit.get("surface_habitable_logement")
            sf_txt = f"{int(round(sf))}m2" if isinstance(sf, (int, float)) else "?"
            ademe_str = f"[{mode_m}] DPE {dpe} | {en} | {sf_txt}"
        else:
            ademe_str = mode_m

        offre, score = compute_offre_and_score(
            cfg, exact_c["zone_climatique"], exact_c["offre_prioritaire"],
            prim_pt, bool(prim_em and mx_ok), hit, mode_m, pct_comm, has_civil_identity(nom_fiche), is_cert_house,
        )
        addr_full = f"{addr_street}, {cp} {comm_name}".strip(", ")
        notes = f"{cfg['house_note_prefix']} | BAN={geo['id_ban'] if geo else 'NA'} | ADEME={ademe_str} | {comm_ctx}"
        if link_ref:
            notes += f" | {link_ref[:110]}"

        db_query(
            f"""
            INSERT INTO "{schema}"."poc_matching_contacts" (
                id_ban, code_dept, code_postal, adresse_complete, nom_trouve,
                telephone_brut, telephone_e164, type_telephone, telephones_secondaires,
                email_trouve, email_mx_valide, emails_secondaires,
                source_matching, score_confiance, notes_audit,
                zone_climatique, statut_cible, offre_prioritaire, lot_date, tested_at
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s,
                %s, 'PARTICULIER_PUR', %s, NULL, CURRENT_TIMESTAMP
            )
            ON CONFLICT (id_ban) DO NOTHING;
            """,
            params=[
                det_id, dept, cp, addr_full[:160], nom_fiche[:60],
                prim_p, prim_e164, prim_pt, sec_p,
                prim_em, mx_ok, sec_em,
                f"piste_b_v11:{canal_tag}", score, notes,
                exact_c["zone_climatique"], offre,
            ],
        )

        seen_det_ids.add(det_id)
        b2c_records[det_id] = {"phones": cand_phones, "emails": cand_emails, "dept": dept, "nom": nom_fiche}
        for _, pe164, _ in cand_phones:
            phone_to_id[pe164] = det_id
        for em in cand_emails:
            email_to_id[em] = det_id
        nk = make_name_key(nom_fiche)
        if len(nk) >= 7 and nk not in GENERIC_NAME_KEYS:
            namecp_to_id[(cp, nk)] = det_id

        cur_buffer += 1
        added_buffer += 1
        sec_tag = f" (+{sec_p})" if sec_p else ""
        print(f"  [Maison {cur_buffer:>3}] {canal_tag:<24} | {exact_c['zone_climatique']} {cp} | {nom_fiche[:25]:<25} | {prim_p}{sec_tag} | {prim_em or '-'}")
        return True

    credits_used = 0
    added_buffer = 0
    merged_run = 0

    # ==========================================================================
    # ETAGE 1A : S7 OPEN DATA REGIONAL (PLAFOND 30/RUN -> 0 CREDIT SEARCHAPI)
    # ==========================================================================
    if cur_buffer < pool_goal:
        s7_feeds = db_query(f"""
            SELECT resource_id, dataset_title, resource_url, curseur_ligne
            FROM "{schema}"."file_opendata_s7"
            WHERE statut = 'a_faire'
            ORDER BY last_run_at ASC NULLS FIRST, resource_id ASC
            LIMIT 4;
        """)
        s7_added_run = 0
        for feed in s7_feeds:
            if cur_buffer >= pool_goal or s7_added_run >= 30:
                break
            rurl = feed["resource_url"]
            start_idx = int(feed["curseur_ligne"] or 0)
            try:
                resp = HTTP_SESS.get(rurl, headers=HEADERS_WEB, timeout=25, stream=True)
                if resp.status_code != 200 or "text/html" in (resp.headers.get("Content-Type") or "").lower():
                    resp.close()
                    db_query(f'UPDATE "{schema}"."file_opendata_s7" SET statut=\'invalide\', last_run_at=CURRENT_TIMESTAMP WHERE resource_id=%s;', params=[feed["resource_id"]])
                    continue
                chunks, sz, truncated = [], 0, False
                for ch in resp.iter_content(chunk_size=65536):
                    chunks.append(ch)
                    sz += len(ch)
                    if sz >= 22_000_000:
                        truncated = True
                        break
                resp.close()
                raw_b = b"".join(chunks)
                if truncated and b"\n" in raw_b:
                    raw_b = raw_b[:raw_b.rfind(b"\n")]
                try:
                    txt_csv = raw_b.decode("utf-8-sig")
                except UnicodeDecodeError:
                    txt_csv = raw_b.decode("cp1252", errors="replace")
            except Exception:
                continue

            first_nl = txt_csv.find("\n")
            hdr_line = txt_csv[:first_nl] if first_nl != -1 else txt_csv[:1000]
            delim = ";" if hdr_line.count(";") >= hdr_line.count(",") else ","
            reader = csv.DictReader(io.StringIO(txt_csv), delimiter=delim)
            fnames = reader.fieldnames or []

            cp_cols = [c for c in fnames if re.search(r"(code[_\s\-]*postal|codepostal|\bcp\b|postcode|cod[_\s\-]*postal)", mp.strip_accents(c), re.I)]
            addr_cols = [c for c in fnames if re.search(r"(adresse|voie|rue|lieu[_\s\-]*dit|direccion|calle|domicilio)", mp.strip_accents(c), re.I) and not re.search(r"(mail|courriel|correo|web|site)", c, re.I)]
            civ_cols = [c for c in fnames if re.search(r"(civilite|tratamiento)", mp.strip_accents(c), re.I)]
            owner_cols = [c for c in fnames if re.search(r"(proprietaire|propietario|titular|nom[_\s\-]*contact|prenom[_\s\-]*contact|loueur)", mp.strip_accents(c), re.I)]
            name_cols = [c for c in fnames if re.search(r"(^(nom|nombre|intitule|titre|libelle|denominacion)$|nom[_\s\-]*offre|syndicobjectname)", mp.strip_accents(c), re.I)]
            tel_cols = [c for c in fnames if re.search(r"(tel|phone|mobile|portable|movil|communication)", mp.strip_accents(c), re.I)]

            cur_idx, scanned_new, added_feed, eof_reached = 0, 0, 0, True
            for row in reader:
                cur_idx += 1
                if cur_idx <= start_idx:
                    continue
                scanned_new += 1
                if scanned_new > 1000 or added_feed >= 15 or s7_added_run >= 30 or cur_buffer >= pool_goal:
                    eof_reached = False
                    break

                row_blob = " | ".join(str(v or "") for v in row.values() if v)
                if not passes_lexical_house_precheck(cfg, "", "", row_blob):
                    continue

                cp_found = None
                for c in cp_cols:
                    v = re.sub(r"\.0$", "", str(row.get(c) or "").strip())
                    if re.fullmatch(r"\d{4}", v):
                        v = "0" + v
                    if v in cp_to_communes:
                        cp_found = v
                        break
                if not cp_found:
                    for m in CP_RE.finditer(row_blob):
                        if m.group(1) in cp_to_communes:
                            cp_found = m.group(1)
                            break
                if not cp_found:
                    continue

                c_info = cp_to_communes[cp_found][0]
                addr_street = " ".join(str(row.get(c) or "").strip() for c in addr_cols if row.get(c)).strip()[:80]
                if not is_pavillonnaire_commune(c_info) and not re.search(r"\d+", addr_street):
                    continue

                dept = c_info["code_dept"]
                row_phones = []
                for pm in cfg["phone_re"].finditer(row_blob):
                    pr, e164, pt = mp.normalize_phone_market(country, pm.group(1), dept)
                    if e164:
                        row_phones.append((pr, e164, pt))
                for tc in tel_cols:
                    for chunk_p in re.split(r"[;/|#,\n]+", str(row.get(tc) or "")):
                        pr, e164, pt = mp.normalize_phone_market(country, chunk_p, dept)
                        if e164:
                            row_phones.append((pr, e164, pt))
                if not row_phones:
                    continue

                row_emails = clean_emails(cfg, row_blob)
                prim_em = row_emails[0] if row_emails else None

                civ_str = " ".join(str(row.get(c) or "").strip() for c in civ_cols if row.get(c)).strip()
                own_str = " ".join(str(row.get(c) or "").strip() for c in owner_cols if row.get(c)).strip()
                offer_str = next((str(row.get(c)).strip() for c in name_cols if row.get(c) and str(row.get(c)).strip()), "")

                nom_fiche = None
                if own_str:
                    raw_comb = f"{civ_str} {own_str}".strip() if civ_str else own_str
                    nom_fiche = clean_civility_match(raw_comb) or (f"{raw_comb[:45]} ({cfg['owner_fallback_label']})" if not re.search(r"\d", raw_comb) else None)
                if not nom_fiche:
                    cm = cfg["civ_re"].search(row_blob)
                    if cm:
                        nom_fiche = clean_civility_match(cm.group(1))
                if not nom_fiche:
                    nom_fiche = derive_name_from_perso_email(cfg, prim_em)
                if not nom_fiche:
                    nom_fiche = offer_str[:58] if offer_str else f"{cfg['owner_fallback_label']} — {c_info['nom_commune']}"

                if not prim_em and not has_civil_identity(nom_fiche):
                    continue

                status_m, _ = try_merge_or_check_blacklist(row_phones, row_emails, cp_found, nom_fiche)
                if status_m in ("blacklisted", "merged"):
                    if status_m == "merged":
                        merged_run += 1
                    continue

                if save_to_buffer("S7_opendata_gouv", c_info, addr_street, nom_fiche, row_phones, row_emails, rurl, row_blob):
                    added_feed += 1
                    s7_added_run += 1

            new_statut = "termine" if (eof_reached and cur_idx > start_idx) or cur_idx == 0 else "a_faire"
            db_query(
                f"""
                UPDATE "{schema}"."file_opendata_s7"
                SET curseur_ligne = %s,
                    nb_contacts_extraits = nb_contacts_extraits + %s,
                    statut = %s,
                    last_run_at = CURRENT_TIMESTAMP
                WHERE resource_id = %s;
                """,
                params=[cur_idx, added_feed, new_statut, feed["resource_id"]],
            )

    # ==========================================================================
    # ETAGE 1B : SEARCHAPI + CRAWL 2 NIVEAUX (PRIORITE POTENTIEL ENERGETIQUE)
    # ==========================================================================
    seen_urls = {r["url_hash"] for r in db_query(f'SELECT url_hash FROM "{schema}"."urls_explorees_b2c";')}
    s2_cap = max(10, min(95, (args.max_credits * 4) // 5))

    if cur_buffer < pool_goal and credits_used < s2_cap:
        s2_queue = db_query(f"""
            SELECT req_id, canal, code_dept, zone_climatique, query_str
            FROM "{schema}"."file_requetes_s2_s3"
            WHERE statut = 'a_faire'
            ORDER BY priorite DESC, req_id ASC
            LIMIT %s;
        """, params=[s2_cap])

        for q_row in s2_queue:
            if cur_buffer >= pool_goal or credits_used >= s2_cap:
                break
            raw_q = q_row["query_str"]
            page_num = 2 if raw_q.endswith("||PAGE2") else 1
            clean_q = raw_q.replace("||PAGE2", "").strip()

            r_serp = _call_searchapi_safe(
                HTTP_SESS,
                params={"engine": "google", "q": clean_q, "gl": cfg["gl"], "hl": cfg["hl"], "num": 10, "page": page_num, "api_key": SEARCH_KEY},
                timeout=25,
            )
            if r_serp is None:
                if _SEARCHAPI_DISABLED_REASON:
                    break
                continue
            credits_used += 1
            found_for_req = 0
            allow_sub = q_row["canal"] != "S3_sites_perso"

            if r_serp.status_code == 200:
                for item in (r_serp.json().get("organic_results") or [])[:10]:
                    link = str(item.get("link") or "").split("#")[0].strip()
                    if not link or any(b in link.lower() for b in cfg["blocked_site_domains"]):
                        continue
                    uhash = hashlib.md5(link.lower().encode("utf-8")).hexdigest()
                    if uhash in seen_urls:
                        continue
                    seen_urls.add(uhash)

                    title = str(item.get("title") or "").strip()
                    blocks, raw_ctx = fetch_structured_blocks(cfg, link, allow_subcrawl=allow_sub)
                    if not blocks:
                        db_query(
                            f'INSERT INTO "{schema}"."urls_explorees_b2c" (url_hash, url_brute, canal, nb_contacts) VALUES (%s,%s,%s,0) ON CONFLICT DO NOTHING;',
                            params=[uhash, link[:300], q_row["canal"]],
                        )
                        continue

                    page_commune = detect_page_commune(cfg, link, raw_ctx, title + " " + str(item.get("snippet") or ""), cp_to_communes, slug_to_unique_commune)
                    found_on_url = 0

                    for blk in blocks:
                        if found_on_url >= 80:
                            break
                        if not passes_lexical_house_precheck(cfg, "", "", blk):
                            continue
                        c_info = resolve_cp_and_commune_in_text(blk, cp_to_communes, page_commune)
                        if not c_info or not c_info.get("code_postal"):
                            continue
                        cp = c_info["code_postal"]
                        dept = c_info["code_dept"]

                        blk_phones = []
                        for pm in cfg["phone_re"].finditer(blk):
                            pr, e164, pt = mp.normalize_phone_market(country, pm.group(1), dept)
                            if e164:
                                blk_phones.append((pr, e164, pt))
                        if not blk_phones:
                            continue

                        blk_emails = clean_emails(cfg, blk)
                        prim_em = blk_emails[0] if blk_emails else None
                        addr_m = cfg["addr_re"].search(blk)
                        addr_street = addr_m.group(1).strip() if addr_m else ""
                        nom_fiche = extract_clean_contact_name(cfg, blk, title, addr_street, c_info["nom_commune"], prim_em)

                        status_m, _ = try_merge_or_check_blacklist(blk_phones, blk_emails, cp, nom_fiche)
                        if status_m in ("blacklisted", "merged"):
                            if status_m == "merged":
                                merged_run += 1
                            continue

                        if save_to_buffer(q_row["canal"], c_info, addr_street, nom_fiche, blk_phones, blk_emails, link, f"{title} {blk}"):
                            found_for_req += 1
                            found_on_url += 1

                    db_query(
                        f'INSERT INTO "{schema}"."urls_explorees_b2c" (url_hash, url_brute, canal, nb_contacts) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING;',
                        params=[uhash, link[:300], q_row["canal"], found_on_url],
                    )
                    if cur_buffer >= pool_goal + 25:
                        break

            db_query(
                f'UPDATE "{schema}"."file_requetes_s2_s3" SET statut=\'termine\', nb_contacts_trouves=%s, explored_at=CURRENT_TIMESTAMP WHERE req_id=%s;',
                params=[found_for_req, q_row["req_id"]],
            )
            time.sleep(0.18)

    # ==========================================================================
    # ETAGE 1C (FILET DE COMPLETION SUR CP PAVILLONNAIRES UNIQUEMENT) : S1 MAPS
    # ==========================================================================
    rem_credits = max(0, args.max_credits - credits_used)
    if (cur_today + cur_buffer) < args.target and rem_credits > 0:
        cp_queue = db_query(f"""
            SELECT code_postal, requete_type, code_dept, zone_climatique, offre_prioritaire, commune_principale
            FROM "{schema}"."file_exploration_cp"
            WHERE statut = 'a_faire'
            ORDER BY score_priorite DESC
            LIMIT %s;
        """, params=[rem_credits])

        for cp_row in cp_queue:
            if (cur_today + cur_buffer) >= args.target or credits_used >= args.max_credits:
                break
            cp = cp_row["code_postal"]
            cd = cp_row["code_dept"]
            comm = cp_row["commune_principale"] or ""
            rtype = cp_row["requete_type"]

            if country == "ES":
                q_gm = f'"casa rural" OR "alojamiento rural" {cp} {comm}'
            elif rtype == "gite_chambre_hotes":
                q_gm = f'"chambre d\'hôtes" OR "gîte" {cp} {comm}'
            elif rtype == "maison_vacances_meuble":
                q_gm = f'"maison d\'hôtes" OR "maison de vacances" {cp} {comm}'
            else:
                q_gm = f'"chambres d\'hôtes" OR "gîte rural" {cp}'

            r_gm = _call_searchapi_safe(
                HTTP_SESS,
                params={"engine": "google_maps", "q": q_gm, "hl": cfg["hl"], "gl": cfg["gl"], "api_key": SEARCH_KEY},
                timeout=25,
            )
            if r_gm is None:
                if _SEARCHAPI_DISABLED_REASON:
                    break
                continue
            credits_used += 1
            found_cp = 0

            if r_gm.status_code == 200:
                for loc in (r_gm.json().get("local_results") or []):
                    if (cur_today + cur_buffer) >= args.target + 10:
                        break
                    title = str(loc.get("title") or "").strip()
                    addr = str(loc.get("address") or "").strip()
                    phone_raw = str(loc.get("phone") or "").strip()
                    website = str(loc.get("website") or "").strip()
                    g_type = str(loc.get("type") or "") + " " + " ".join(loc.get("types") or [])
                    g_type_low = mp.strip_accents(g_type).lower()
                    type_and_title = mp.strip_accents(f"{title} {g_type}").lower()

                    if not title or (website and any(b in website.lower() for b in cfg["blocked_site_domains"])):
                        continue
                    if any(bt in g_type_low for bt in cfg["bad_gmaps_types"]) or not any(al in type_and_title for al in cfg["allowed_gmaps_lodging"]):
                        continue
                    if not passes_lexical_house_precheck(cfg, title, addr, g_type):
                        continue

                    cp_m = CP_RE.search(addr)
                    cp_found = cp_m.group(1) if cp_m else cp
                    if not cp_found.startswith(cd) or cp_found not in cp_to_communes:
                        continue

                    pretty, e164, ptype = mp.normalize_phone_market(country, phone_raw, cd)
                    if not e164:
                        continue

                    site_phones, site_emails, owner_civ, is_comm_or_col = deep_find_site_owner_contacts(cfg, country, website, cd)
                    if is_comm_or_col:
                        blacklisted_phones.add(e164)
                        continue
                    cand_phones = [(pretty, e164, ptype)] + site_phones
                    prim_em = site_emails[0] if site_emails else None

                    display_name = title
                    if owner_civ:
                        display_name = f"{owner_civ} ({title})"[:60]
                    else:
                        em_nm = derive_name_from_perso_email(cfg, prim_em)
                        if em_nm:
                            display_name = em_nm

                    status_m, _ = try_merge_or_check_blacklist(cand_phones, site_emails, cp_found, display_name)
                    if status_m in ("blacklisted", "merged"):
                        if status_m == "merged":
                            merged_run += 1
                        continue

                    addr_street = addr.split(",")[0].strip()
                    c_info = cp_to_communes[cp_found][0]
                    if save_to_buffer("S1_google_maps", c_info, addr_street, display_name, cand_phones, site_emails, website, f"{title} {g_type} {addr}"):
                        found_cp += 1

            db_query(
                f'UPDATE "{schema}"."file_exploration_cp" SET statut=\'termine\', nb_contacts_trouves=%s, derniere_exploration_at=CURRENT_TIMESTAMP WHERE code_postal=%s AND requete_type=%s;',
                params=[found_cp, cp, rtype],
            )
            time.sleep(0.18)

    # ==========================================================================
    # ETAGE 2 : ALLOCATION PURE PAR POTENTIEL ENERGETIQUE & QUALITE CONTACT
    # ==========================================================================
    final_today, newly_allocated = allocate_daily_lot(schema, args.target)
    log_daily_observability(schema, country, added_buffer, merged_run, credits_used, t0)
    print(f"\n=== FIN COLLECTE V11 [{country}] : Lot_Jour={final_today}/{args.target} (+{newly_allocated} alloues) | +{added_buffer} maisons au tampon | {merged_run} enrichis | credits={credits_used} ===")


if __name__ == "__main__":
    main()
