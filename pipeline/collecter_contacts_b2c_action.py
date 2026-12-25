"""
Pipeline Industriel Quotidien Habitat B2C v8 (Objectif : 100 particuliers verifies / jour, 7j/7).
Orchestration transversale :
  - Phase 1 (Web & PDF) : S2_mairies_ot (HTML) + S2_mairies_pdf (PDF pypdf) + S3_sites_perso (8 hebergeurs) + S6_terroir_habitant
  - Phase 2 (Maps)      : S1_google_maps (3 vagues residentielles sans ambiguite 'meuble' + crawl /contact & /mentions-legales)
Qualification :
  - Anti-magasins de meubles / franchises / bailleurs sociaux / instituts spa / federations hors-sujet
  - Verification SIRENE en cache RAM (exclusivement PARTICULIER_PUR ou PARTICULIER_LMNP code 1000)
  - Fusion multi-numeros & multi-emails sur le meme contact (mobile 06/07 et email perso promus en principal)
  - Geocodage BAN avec code_insee exact en RAM + croisement ADEME dpe03existant + routage offre energetique
  - Journalisation automatique dans "06_habitat_b2c"."journal_collecte_quotidienne"
"""
import argparse
import hashlib
import html
import io
import json
import os
import re
import socket
import time
import unicodedata
from urllib.parse import urljoin, urlparse
import requests

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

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

PERSO_EMAIL_DOMAINS = {
    "orange.fr", "wanadoo.fr", "gmail.com", "free.fr", "hotmail.fr", "hotmail.com",
    "laposte.net", "sfr.fr", "yahoo.fr", "yahoo.com", "outlook.fr", "outlook.com",
    "icloud.com", "bbox.fr", "live.fr", "neuf.fr", "aliceadsl.fr", "aol.com",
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

METADATA_LINE_RE = re.compile(
    r"(?i)^(classement|meubl[ée]\s*\d|logements?\s*\d|\d+\s*[ée]toiles|capacit[ée]|tarifs?|prix|surface|"
    r"nombre\s+de|r[ée]sidence\s+secondaire|appartement|studio|semaine|nuit[ée]e|week-end|ouvert|"
    r"toute\s+l'ann[ée]e|description|contact|adresse|t[ée]l|mail|courriel|site\s+web|personnes|"
    r"chambre\s+\d|\d+\s+personnes|\d+\s+chambres|\d{5}\b)"
)

INSOLITE_OR_PRO = (
    "cabane", "roulotte", "yourte", "bulle", "tiny", "insolite", "tipi", "glamping",
    "camping", "mobil-home", "mobilhome", "hotel", "hôtel", "chateau", "château",
    "manoir", "abbaye", "spa privatif", "zen spa", "love room", "suite & spa", "conciergerie",
    "village vacances", "resort", "auberge", "relais", "peniche", "seminaire",
    "premiere classe", "formule 1", "campanile", "ibis", "kyriad", "b&b hotel",
    "aparthotel", "apparthotel", "adagio", "residhome", "pierre & vacances", "belambra",
    "maisons & cites", "maisons et cites", "maisonsetcites", "plurial", "novilia",
    "antenne ", "bailleur", "hlm", "logement social", "office public", "habitat ",
    "magasin", "ameublement", "mobilier", "literie", "canape", "cuisine", "interieurs sur-mesure",
    "maisons du monde", "poltronesof", "l'incroyable", "but ", "conforama", "ikea", "quadro ",
    "centre commercial", "zone commerciale", "salle des ventes", "depot-vente", "enchere",
    "debarras", "demenagement", "nettoyage", "brocante", "cite des ", "citedeselectriciens",
    "musee", "mediatheque", "institut de beaute", "salon de ", "coiffure", "esthetique",
    "agence immobiliere", "mandataire", "honoraires", "orpi", "century 21", "iad ", "safti",
    "mairie de", "secretariat de mairie", "office de tourisme", "horaires d'ouverture",
    "accueil touristique", "communaute de communes", "syndicat d'initiative", "federation",
    "fedepeche", "aappma", "ehpad", "foyer ", "ccas", "centre social", "clinique", "hopital",
)
BAD_GMAPS_TYPES = (
    "hotel", "motel", "auberge", "camping", "parc de vacances", "agence", "association",
    "administration", "mairie", "musee", "attraction", "organisme", "logement social",
    "entrepreneur", "service", "magasin", "meuble", "ameublement", "mobilier", "decoration",
    "maison", "article", "boutique", "centre commercial", "restaurant", "cafe", "bar",
    "institut", "beaute", "bien-etre", "spa", "massage", "ecole", "sante", "medecin",
    "clinique", "syndic", "immobilier", "enchere", "brocante",
)
ALLOWED_GMAPS_LODGING = (
    "gite", "chambre d'hote", "chambres d'hote", "maison d'hote", "maisons d'hote",
    "maison de vacances", "location de vacances", "hebergement", "chalet",
    "bed & breakfast", "b&b", "guest house", "cottage", "lodging", "ferme", "moulin", "longere",
)
CORP_WORDS = ("sarl", "sas", "sasu", "eurl", "sci ", "earl", "gaec", "scea", "syndic", "cabinet")
GENERIC_TITLES = ("donnez nous votre avis", "livre d'or", "accueil", "contact", "bienvenue", "hebergements etape")
GENERIC_NAME_KEYS = {
    "gite", "gites", "chambredhotes", "chambresdhotes", "meubledetourisme",
    "meublesdetourisme", "location", "maisondevacances", "hebergement",
    "giterural", "chambredhote", "gitesetchambresdhotes", "sejourhebergement",
    "proprietaireparticulier",
}
ALLOWED_EI_NAF = ("55.20", "55.90", "68.20")

BLOCKED_SITE_DOMAINS = (
    "airbnb.", "booking.com", "abritel.fr", "tripadvisor.", "gites-de-france",
    "clevacances.com", "cybevasion.fr", "facebook.com", "instagram.com",
    "pagesjaunes.fr", "118000.fr", "118712.fr", "google.com", "google.fr", "leboncoin.fr",
    "fedepeche", "federation", "chasse", "maisonsdumonde", "poltronesofa", "lincroyable",
    "quadro.fr", "magasin", "store.", "shop.", "plurial", "novilia", "maisonsetcites",
    "citedeselectriciens", "societe.com", "pappers.fr", "seloger.com", "bienici.com",
    ".co.uk", ".de/", ".nl/",
)
BAD_EMAIL_DOMAINS = (
    "example.com", "sentry.io", "wixpress.com", "wix.com", "wordpress.com",
    "gites-de-france", "clevacances", "airbnb.com", "booking.com", "ovh.net", "jimdo.com",
    "solocal.com", "pagesjaunes.fr", "118000.fr", "118712.fr", "mairie", "tourisme",
    "agglo", "cc-", "departement", "gouv.fr", "wanadoo.com", "ville-", "ot-",
    "maisonsetcites", "citedeselectriciens", "magasin", "quadro", "plurial",
    "maisonsdumonde", "poltronesofa", "lincroyable", "fedepeche", ".co.uk",
)
BAD_EMAIL_PREFIXES = (
    "mairie", "contact@mairie", "accueil@ot", "office", "urbanisme", "dpo@", "webmaster@",
    "secretariat@", "service.client@", "serviceclient@", "sav@", "magasin@", "boutique@",
    "clients@", "commercial@", "presse@", "recrutement@", "rh@",
)

_SIRENE_CACHE = {}


def db_query(sql, params=None):
    payload = {"sql": sql}
    if params is not None:
        payload["params"] = params
    for attempt in range(3):
        r = requests.post(f"{BASE_URL}/api/db/query", headers=HEADERS_DB, json=payload, timeout=55)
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


def make_name_key(nom):
    clean = re.sub(r"^(?:M\.\s*(?:et\s*Mme)?|Mme\s*(?:et\s*M\.)?|Monsieur|Madame|Propri[ée]taire\s*—)\s+", "", str(nom or ""), flags=re.I)
    clean = clean.replace("(Propriétaire)", "")
    return re.sub(r"[^a-z]", "", strip_accents(clean).lower())[:26]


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


def organize_emails(email_list):
    seen = []
    for em in email_list:
        c = (em or "").strip().lower().rstrip(".-_")
        if c and "@" in c and c not in seen:
            seen.append(c)
    if not seen:
        return None, None
    ordered = sorted(seen, key=lambda e: 0 if e.split("@", 1)[-1] in PERSO_EMAIL_DOMAINS else 1)
    prim = ordered[0]
    sec = " / ".join(ordered[1:]) if len(ordered) > 1 else None
    return prim, sec


def clean_emails(text):
    out, seen = [], set()
    for m in EMAIL_RE.finditer(text or ""):
        cand = m.group(1).lower().rstrip(".-_")
        dom = cand.split("@", 1)[1]
        if any(b in dom for b in BAD_EMAIL_DOMAINS) or cand.endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf")):
            continue
        if any(cand.startswith(pref) for pref in BAD_EMAIL_PREFIXES):
            continue
        if cand not in seen:
            seen.add(cand)
            out.append(cand)
    return out


def extract_clean_contact_name(blk, page_title, addr_street, commune, prim_email):
    """Extrait un vrai nom de proprietaire ou de maison (rejette 'Classement : 4 etoiles', 'Logements 2-4 pers.', etc.)."""
    civ_m = CIV_RE.search(blk or "")
    if civ_m:
        return civ_m.group(1).strip()[:60]

    for raw_ln in (blk or "").splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip(" -–|:•\t")
        if not (4 <= len(ln) <= 56):
            continue
        if PHONE_RE.search(ln) or "@" in ln or "http" in ln.lower():
            continue
        if METADATA_LINE_RE.search(strip_accents(ln)) or METADATA_LINE_RE.search(ln):
            continue
        # Ignorer une ligne qui n'est qu'une adresse postale brute
        if re.match(r"^\d{1,4}\s*(?:bis|ter)?\s+(?:rue|route|avenue|place|chemin|impasse|boulevard)\b", strip_accents(ln), re.I):
            continue
        low = strip_accents(ln).lower()
        if any(g in low for g in GENERIC_TITLES):
            continue
        return ln[:60]

    # Repli intelligent 1 : prenom.nom@ sur messagerie personnelle
    if prim_email and "@" in prim_email:
        loc, dom = prim_email.lower().split("@", 1)
        parts = [p for p in re.split(r"[._\-]+", loc) if p]
        gen_em = {"gite", "gites", "contact", "info", "location", "maison", "chambre", "accueil", "famille", "reservation"}
        if dom in PERSO_EMAIL_DOMAINS and len(parts) == 2 and all(p.isalpha() and len(p) >= 3 and p not in gen_em for p in parts):
            return f"{parts[0].capitalize()} {parts[1].capitalize()} (Propriétaire)"[:60]

    # Repli intelligent 2 : Proprietaire + rue ou commune
    loc_label = (addr_street or commune or "Maison individuelle").strip()
    return f"Propriétaire — {loc_label}"[:60]


def extract_blocks_from_pdf_bytes(raw_bytes):
    if PdfReader is None or not raw_bytes:
        return []
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception:
        return []
    blocks = []
    for page in reader.pages[:15]:
        try:
            txt = page.extract_text() or ""
        except Exception:
            continue
        if not PHONE_RE.search(txt):
            continue
        cur_lines, cur_phones = [], 0
        for raw_ln in txt.splitlines():
            ln = re.sub(r"\s+", " ", raw_ln).strip()
            if not ln:
                if cur_lines and cur_phones > 0:
                    blocks.append("\n".join(cur_lines))
                    cur_lines, cur_phones = [], 0
                continue
            ln_phones = len(PHONE_RE.findall(ln))
            is_new_hdr = bool(CIV_RE.search(ln)) or bool(re.match(r"^(?:g[îi]te|chambre|maison|chez\s)", ln, re.I))
            if cur_phones > 0 and (is_new_hdr or (cur_phones + ln_phones > 2)):
                blocks.append("\n".join(cur_lines))
                cur_lines, cur_phones = [ln], ln_phones
            else:
                cur_lines.append(ln)
                cur_phones += ln_phones
        if cur_lines and cur_phones > 0:
            blocks.append("\n".join(cur_lines))
    return [b for b in blocks if 1 <= len(PHONE_RE.findall(b)) <= 3]


def fetch_structured_blocks(url):
    low_u = (url or "").lower()
    if not url or low_u.endswith((".doc", ".docx", ".xls", ".xlsx", ".zip")):
        return []
    if any(b in low_u for b in BLOCKED_SITE_DOMAINS):
        return []
    try:
        r = requests.get(url, headers=HEADERS_WEB, timeout=10, allow_redirects=True, stream=True)
        if r.status_code != 200:
            return []
        if any(b in r.url.lower() for b in BLOCKED_SITE_DOMAINS):
            return []
        ctype = (r.headers.get("Content-Type") or "").lower()
        chunks, size = [], 0
        max_bytes = 2400000 if ("application/pdf" in ctype or low_u.endswith(".pdf")) else 220000
        for ch in r.iter_content(chunk_size=32768):
            chunks.append(ch)
            size += len(ch)
            if size >= max_bytes:
                break
        raw_bytes = b"".join(chunks)
    except Exception:
        return []

    if "application/pdf" in ctype or low_u.endswith(".pdf"):
        return extract_blocks_from_pdf_bytes(raw_bytes)
    if "text/html" not in ctype:
        return []

    raw = raw_bytes.decode("utf-8", errors="replace")
    raw = re.sub(r"(?is)<(script|style|noscript|svg|head|footer|nav)\b.*?</\1>", " ", raw)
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
    raw = re.sub(r"(?i)</?(?:tr|li|article|section|hr|h[1-5])\b[^>]*>", "\n||BLOCK||\n", raw)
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
            candidates, pending_header = [], ""
            for p in paras:
                if PHONE_RE.search(p):
                    candidates.append((pending_header + "\n" + p).strip() if pending_header else p)
                    pending_header = ""
                elif not EMAIL_RE.search(p) and len(p) <= 80:
                    pending_header = p
                elif candidates:
                    candidates[-1] = candidates[-1] + "\n" + p

        for cand in candidates:
            if len(PHONE_RE.findall(cand)) <= 2:
                final_blocks.append(cand)
            else:
                cur_lines, cur_has_phone = [], False
                for ln in [l.strip() for l in cand.splitlines() if l.strip()]:
                    is_new_owner = bool(CIV_RE.search(ln)) or bool(re.match(r"^(?:g[îi]te|chambre|maison\s+d)", ln, re.I))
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

    return [b for b in final_blocks if 1 <= len(PHONE_RE.findall(b)) <= 3]


def deep_find_emails_and_phones_site(url, dept_code):
    low_u = (url or "").lower()
    if not url or any(b in low_u for b in BLOCKED_SITE_DOMAINS):
        return [], [], False
    found_emails, found_phones = [], []
    try:
        r = requests.get(url, headers=HEADERS_WEB, timeout=7, allow_redirects=True)
        if r.status_code != 200 or "text/html" not in (r.headers.get("Content-Type") or "").lower():
            return [], [], False
        if any(b in r.url.lower() for b in BLOCKED_SITE_DOMAINS):
            return [], [], True
        pages_html = [r.text[:100000]]
        # Detecter sur le contenu du site s'il s'agit d'un magasin ou d'une franchise commerciale
        home_sample = strip_accents(re.sub(r"<[^>]+>", " ", r.text[:25000])).lower()
        if any(bad in home_sample for bad in ("panier d'achat", "ajouter au panier", "nos magasins", "trouver un magasin", "bailleur social")):
            return [], [], True

        base_host = urlparse(r.url).netloc.lower()
        sub_urls = []
        for href in HREF_RE.findall(r.text[:60000]):
            low = href.lower()
            if low.startswith("mailto:"):
                found_emails.extend(clean_emails(low))
            elif any(k in low for k in ("contact", "mention", "legal", "reserv", "tarif", "infos")):
                full = urljoin(r.url, href)
                if urlparse(full).netloc.lower() == base_host and full not in sub_urls:
                    sub_urls.append(full)
        for sub in sub_urls[:2]:
            rs = requests.get(sub, headers=HEADERS_WEB, timeout=6, allow_redirects=True)
            if rs.status_code == 200:
                pages_html.append(rs.text[:80000])

        for raw_h in pages_html:
            cleaned = html.unescape(re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw_h))
            found_emails.extend(clean_emails(cleaned))
            for pm in PHONE_RE.finditer(cleaned):
                pr, e164, pt = normalize_phone(pm.group(1), dept_code)
                if e164:
                    found_phones.append((pr, e164, pt))
    except Exception:
        pass
    return found_phones[:4], found_emails[:3], False


def qualify_strict_b2c(nom, addr, cp, context_txt):
    blob_low = strip_accents(f"{nom} {context_txt}").lower()
    if any(w in blob_low for w in INSOLITE_OR_PRO):
        return None
    nom_low = strip_accents(nom).lower()
    if any(w in nom_low for w in CORP_WORDS) or any(g in nom_low for g in GENERIC_TITLES):
        return None

    num_m = re.match(r"^(\d+)", str(addr or "").strip())
    num_exact = num_m.group(1) if num_m else ""
    clean_nom = re.sub(r"^(?:M\.\s*(?:et\s*Mme)?|Mme|Monsieur|Madame|Propri[ée]taire\s*—)\s+", "", nom, flags=re.I).replace("(Propriétaire)", "").strip()
    queries = []
    if clean_nom and len(clean_nom) >= 4:
        queries.append(f"{clean_nom[:40]} {cp}")
    if num_exact and addr:
        queries.append(f"{addr[:45]} {cp}")

    for q_str in queries[:2]:
        cache_k = (cp, q_str.lower())
        if cache_k in _SIRENE_CACHE:
            ents = _SIRENE_CACHE[cache_k]
        else:
            ents = []
            try:
                r = requests.get(
                    "https://recherche-entreprises.api.gouv.fr/search",
                    params={"q": q_str, "code_postal": cp, "per_page": 3},
                    timeout=8,
                )
                if r.status_code == 200:
                    ents = r.json().get("results", [])
            except Exception:
                pass
            _SIRENE_CACHE[cache_k] = ents

        for ent in ents:
            siege = ent.get("siege") or {}
            if str(siege.get("code_postal") or "") != str(cp) or str(ent.get("etat_administratif") or "") != "A":
                continue
            num_s = str(siege.get("numero_voie") or "").strip()
            ent_norm = strip_accents(ent.get("nom_complet") or "").lower()
            mots = [
                w for w in re.findall(r"[a-z]{4,}", strip_accents(clean_nom).lower())
                if w not in ("gite", "gites", "chambre", "chambres", "hote", "hotes", "maison", "meuble", "location", "tourisme", "rue", "place", "route")
                and w in ent_norm
            ]
            if (num_exact and num_s == num_exact) or len(mots) >= 1:
                nj = str(ent.get("nature_juridique") or "")
                naf = str(ent.get("activite_principale") or "")
                if nj == "1000" and naf.startswith(ALLOWED_EI_NAF):
                    return "PARTICULIER_LMNP"
                return None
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
            geo = {
                "id_ban": props.get("id"),
                "citycode": props.get("citycode"),
                "type": props.get("type"),
                "lon": coords[0],
                "lat": coords[1],
            }
    except Exception:
        pass

    if not geo:
        return None, None, "geo_commune"

    sel = "identifiant_ban,etiquette_dpe,type_energie_principale_chauffage,surface_habitable_logement"
    if geo.get("type") == "housenumber" and geo.get("id_ban"):
        r1 = requests.get(f"{ADEME_BASE}/lines", params={"size": 1, "select": sel, "qs": f'identifiant_ban:"{geo["id_ban"]}"'}, timeout=10)
        if r1.status_code == 200 and r1.json().get("results"):
            return geo, r1.json()["results"][0], "exact_ban"

    if geo.get("type") in ("housenumber", "street") and geo.get("lon") is not None:
        r2 = requests.get(
            f"{ADEME_BASE}/lines",
            params={"size": 1, "select": sel, "qs": "type_batiment:(maison OR Maison)", "geo_distance": f"{geo['lon']},{geo['lat']},120"},
            timeout=10,
        )
        if r2.status_code == 200 and r2.json().get("results"):
            return geo, r2.json()["results"][0], "rayon_120m"

    return geo, None, "pas_de_dpe_adresse"


def compute_offre_and_score(zone_clim, default_offre, ptype, email_ok, hit, mode_m, pct_efg):
    sc = 52.0 + (15.0 if ptype == "mobile" else 5.0) + (15.0 if email_ok else 0.0)
    offre = default_offre or ("PAC_ET_SSC_H1" if zone_clim == "H1" else ("PAC_ET_SOLAIRE" if zone_clim == "H2" else "SOLAIRE_AUTOCONSO"))

    if hit:
        sc += 10.0 if mode_m == "exact_ban" else 5.0
        dpe = str(hit.get("etiquette_dpe") or "").upper()
        en = strip_accents(str(hit.get("type_energie_principale_chauffage") or "")).lower()
        is_foss_or_elec = any(k in en for k in ("fioul", "gaz", "gpl", "propane", "electric"))
        if dpe in ("E", "F", "G"):
            sc += 13.0
            if zone_clim in ("H1", "H2") and is_foss_or_elec:
                offre = "PAC_AIR_EAU_PRIORITAIRE"
        else:
            sc += 4.0
            if zone_clim in ("H2", "H3") and dpe in ("A", "B", "C"):
                offre = "SOLAIRE_AUTOCONSO"
    elif pct_efg >= 45.0:
        sc += 4.0

    return offre, min(100.0, round(sc, 1))


def log_daily_observability(added_run, merged_run, credits_used, t0):
    dur = round(time.time() - t0, 1)
    summary = db_query("""
        SELECT
            COUNT(*) AS tot,
            SUM(CASE WHEN type_telephone = 'mobile' THEN 1 ELSE 0 END) AS mob,
            SUM(CASE WHEN email_trouve IS NOT NULL THEN 1 ELSE 0 END) AS em,
            SUM(CASE WHEN notes_audit ~ 'DPE [EFG]' THEN 1 ELSE 0 END) AS efg
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]

    by_src = db_query("""
        SELECT COALESCE(NULLIF(SPLIT_PART(source_matching, ':', 2), ''), source_matching) AS src, COUNT(*) AS n
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL
        GROUP BY 1 ORDER BY 2 DESC;
    """)
    src_str = ", ".join(f"{r['src']}:{r['n']}" for r in by_src)

    rem_web = int(db_query("SELECT COUNT(*) AS n FROM \"06_habitat_b2c\".\"file_requetes_s2_s3\" WHERE statut='a_faire';")[0]["n"])
    rem_cp = int(db_query("SELECT COUNT(*) AS n FROM \"06_habitat_b2c\".\"file_exploration_cp\" WHERE statut='a_faire';")[0]["n"])

    db_query(
        """
        INSERT INTO "06_habitat_b2c"."journal_collecte_quotidienne" (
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
            credits_searchapi = COALESCE("06_habitat_b2c"."journal_collecte_quotidienne".credits_searchapi, 0) + EXCLUDED.credits_searchapi,
            repartition_sources = EXCLUDED.repartition_sources,
            restant_web_queries = EXCLUDED.restant_web_queries,
            restant_cp_maps = EXCLUDED.restant_cp_maps,
            duree_sec = COALESCE("06_habitat_b2c"."journal_collecte_quotidienne".duree_sec, 0) + EXCLUDED.duree_sec,
            updated_at = CURRENT_TIMESTAMP;
        """,
        params=[
            int(summary["tot"] or 0), added_run, merged_run,
            int(summary["mob"] or 0), int(summary["em"] or 0), int(summary["efg"] or 0), credits_used,
            src_str[:240], rem_web, rem_cp, dur,
        ],
    )
    print(f"[OBSERVABILITE] Lot={summary['tot']} | Mobiles={summary['mob']} | Emails={summary['em']} | DPE_EFG={summary['efg']} | Sources=({src_str}) | Restant Web={rem_web}, Maps_CP={rem_cp}")


def main():
    t0 = time.time()
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, default=int(os.environ.get("TARGET_CONTACTS", "100")))
    parser.add_argument("--max-credits", type=int, default=int(os.environ.get("MAX_CREDITS", "110")))
    args = parser.parse_args()

    if not DB_TOKEN or not SEARCH_KEY:
        raise SystemExit("Variables CME_DB_API_TOKEN et SEARCH_API_KEY requises.")

    cur_today = int(db_query("""
        SELECT COUNT(*) AS n
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    print(f"=== COLLECTEUR INDUSTRIEL B2C V8 : {cur_today}/{args.target} particuliers sur lot_date=CURRENT_DATE ===")
    if cur_today >= args.target:
        log_daily_observability(0, 0, 0, t0)
        print("Quota journalier deja atteint, aucun credit consomme.")
        return

    # Chargement unique en RAM des 34 623 communes (code_insee exact + code_postal)
    insee_stats = {}
    valid_cps = {}
    for r in db_query("""
        SELECT z.code_insee, z.code_postal, z.code_dept, r.zone_climatique, r.offre_prioritaire,
               z.nom_commune, z.pct_dpe_efg, z.population
        FROM "06_habitat_b2c"."zones_scoring_communes" z
        JOIN "06_habitat_b2c"."ref_departements_france" r ON r.code_dept = z.code_dept
        WHERE r.urbain_dense = FALSE
        ORDER BY z.population DESC NULLS LAST;
    """):
        if r.get("code_insee"):
            insee_stats[r["code_insee"]] = (r["nom_commune"], float(r["pct_dpe_efg"] or 0))
        cp_k = r.get("code_postal")
        if cp_k and cp_k not in valid_cps:
            valid_cps[cp_k] = r

    # Indexation RAM anti-doublon et fusion multi-numeros / multi-emails
    b2c_records = {}
    phone_to_id = {}
    email_to_id = {}
    namecp_to_id = {}
    blacklisted_phones = set()

    for r in db_query("""
        SELECT id_ban, code_dept, code_postal, nom_trouve, telephone_brut, telephone_e164,
               type_telephone, telephones_secondaires, email_trouve, emails_secondaires,
               statut_cible, source_matching
        FROM "06_habitat_b2c"."poc_matching_contacts";
    """):
        dept_r = r.get("code_dept")
        p_list = []
        if r.get("telephone_e164"):
            p_list.append((r.get("telephone_brut") or "", r["telephone_e164"], r.get("type_telephone") or "fixe"))
        for sp in str(r.get("telephones_secondaires") or "").split("/"):
            pr, e164, pt = normalize_phone(sp.strip(), dept_r)
            if e164:
                p_list.append((pr, e164, pt))

        e_list = []
        if r.get("email_trouve"):
            e_list.append(r["email_trouve"].strip().lower())
        for se in str(r.get("emails_secondaires") or "").split("/"):
            if "@" in se:
                e_list.append(se.strip().lower())

        is_active = (
            r.get("statut_cible") in ("PARTICULIER_PUR", "PARTICULIER_LMNP")
            and str(r.get("source_matching") or "").startswith("piste_b_")
        )
        if not is_active:
            for _, e164, _ in p_list:
                blacklisted_phones.add(e164)
            continue

        rid = r["id_ban"]
        b2c_records[rid] = {"phones": p_list, "emails": e_list, "dept": dept_r}
        for _, e164, _ in p_list:
            phone_to_id[e164] = rid
        for em in e_list:
            email_to_id[em] = rid
        nk = make_name_key(r.get("nom_trouve"))
        if r.get("code_postal") and len(nk) >= 7 and nk not in GENERIC_NAME_KEYS:
            namecp_to_id[(r["code_postal"], nk)] = rid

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

        if has_new_p or has_new_e:
            combined_p = rec["phones"] + cand_phones
            combined_e = rec["emails"] + cand_emails
            prim_p, prim_e164, prim_pt, sec_p = organize_phones(combined_p)
            prim_em, sec_em = organize_emails(combined_e)
            mx_ok = check_dns(prim_em) if prim_em else None
            db_query(
                """
                UPDATE "06_habitat_b2c"."poc_matching_contacts"
                SET telephone_brut = %s,
                    telephone_e164 = %s,
                    type_telephone = %s,
                    telephones_secondaires = %s,
                    email_trouve = %s,
                    email_mx_valide = COALESCE(%s, email_mx_valide),
                    emails_secondaires = %s
                WHERE id_ban = %s;
                """,
                params=[prim_p, prim_e164, prim_pt, sec_p, prim_em, mx_ok, sec_em, match_id],
            )
            rec["phones"] = combined_p
            rec["emails"] = combined_e
            for _, e164, _ in cand_phones:
                phone_to_id[e164] = match_id
            for em in cand_emails:
                email_to_id[em] = match_id
            print(f"    [+] Fiche enrichie ({cp} {nom_fiche[:22]}) -> Tel={prim_p} (supp: {sec_p or '-'}) | Email={prim_em or '-'}")
        return "merged", match_id

    seen_urls = {r["url_hash"] for r in db_query('SELECT url_hash FROM "06_habitat_b2c"."urls_explorees_b2c";')}
    credits_used = 0
    added_run = 0
    merged_run = 0

    # ==========================================================================
    # PHASE 1 : S2 (HTML & PDF) + S3 (8 HEBERGEURS PERSO) + S6 (TERROIR HABITANT)
    # ==========================================================================
    s2_cap = max(6, min(32, (args.max_credits * 2) // 5))
    s2_queue = db_query("""
        SELECT req_id, canal, code_dept, zone_climatique, query_str
        FROM "06_habitat_b2c"."file_requetes_s2_s3"
        WHERE statut = 'a_faire'
        ORDER BY priorite DESC, req_id ASC
        LIMIT %s;
    """, params=[s2_cap])

    for q_row in s2_queue:
        if cur_today >= args.target or credits_used >= s2_cap:
            break
        raw_q = q_row["query_str"]
        page_num = 2 if raw_q.endswith("||PAGE2") else 1
        clean_q = raw_q.replace("||PAGE2", "").strip()

        r_serp = requests.get(
            "https://www.searchapi.io/api/v1/search",
            params={"engine": "google", "q": clean_q, "gl": "fr", "hl": "fr", "num": 10, "page": page_num, "api_key": SEARCH_KEY},
            timeout=25,
        )
        credits_used += 1
        found_for_req = 0

        if r_serp.status_code == 200:
            for item in (r_serp.json().get("organic_results") or [])[:10]:
                if cur_today >= args.target:
                    break
                link = str(item.get("link") or "").split("#")[0].strip()
                if not link or any(b in link.lower() for b in BLOCKED_SITE_DOMAINS):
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

                all_cps_page = [m.group(1) for b in blocks for m in CP_RE.finditer(b) if m.group(1) in valid_cps]
                title_cps = [m.group(1) for m in CP_RE.finditer(title + " " + str(item.get("snippet") or "")) if m.group(1) in valid_cps]
                unique_page_cp = all_cps_page[0] if len(set(all_cps_page)) == 1 else (title_cps[0] if (not all_cps_page and len(set(title_cps)) == 1) else None)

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

                    blk_phones = []
                    for pm in PHONE_RE.finditer(blk):
                        pr, e164, pt = normalize_phone(pm.group(1), dept)
                        if e164:
                            blk_phones.append((pr, e164, pt))
                    if not blk_phones:
                        continue

                    blk_emails = clean_emails(blk)
                    prim_em, sec_em = organize_emails(blk_emails)
                    addr_m = ADDR_RE.search(blk)
                    addr_street = addr_m.group(1).strip() if addr_m else ""

                    nom_fiche = extract_clean_contact_name(blk, title, addr_street, cp_info["nom_commune"], prim_em)

                    status_m, _ = try_merge_or_check_blacklist(blk_phones, blk_emails, cp, nom_fiche)
                    if status_m == "blacklisted":
                        continue
                    if status_m == "merged":
                        merged_run += 1
                        continue

                    st_b2c = qualify_strict_b2c(nom_fiche, addr_street, cp, f"{blk} {link}")
                    if not st_b2c:
                        for _, e164, _ in blk_phones:
                            blacklisted_phones.add(e164)
                        continue

                    prim_p, prim_e164, prim_pt, sec_p = organize_phones(blk_phones)
                    geo, hit, mode_m = enrich_ban_ademe(addr_street or cp_info["nom_commune"], cp)
                    mx_ok = check_dns(prim_em) if prim_em else None

                    # Commune exacte via code_insee BAN si disponible
                    if geo and geo.get("citycode") in insee_stats:
                        comm_name, pct_comm = insee_stats[geo["citycode"]]
                    else:
                        comm_name, pct_comm = cp_info["nom_commune"], float(cp_info["pct_dpe_efg"] or 0)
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
                        cp_info["zone_climatique"], cp_info["offre_prioritaire"],
                        prim_pt, bool(prim_em and mx_ok), hit, mode_m, pct_comm,
                    )
                    addr_full = f"{addr_street}, {cp} {comm_name}".strip(", ")
                    notes = f"Gite/Maison | BAN={geo['id_ban'] if geo else 'NA'} | ADEME={ademe_str} | {comm_ctx} | {link[:110]}"
                    det_id = f"B2C_{dept}_" + hashlib.md5(f"{prim_e164}|{cp}".encode("utf-8")).hexdigest()[:10]

                    db_query(
                        """
                        INSERT INTO "06_habitat_b2c"."poc_matching_contacts" (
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
                            %s, %s, %s, CURRENT_DATE, CURRENT_TIMESTAMP
                        )
                        ON CONFLICT (id_ban) DO NOTHING;
                        """,
                        params=[
                            det_id, dept, cp, addr_full[:160], nom_fiche[:60],
                            prim_p, prim_e164, prim_pt, sec_p,
                            prim_em, mx_ok, sec_em,
                            f"piste_b_v8:{q_row['canal']}", score, notes,
                            cp_info["zone_climatique"], st_b2c, offre,
                        ],
                    )

                    b2c_records[det_id] = {"phones": blk_phones, "emails": blk_emails, "dept": dept}
                    for _, e164, _ in blk_phones:
                        phone_to_id[e164] = det_id
                    for em in blk_emails:
                        email_to_id[em] = det_id
                    nk = make_name_key(nom_fiche)
                    if len(nk) >= 7 and nk not in GENERIC_NAME_KEYS:
                        namecp_to_id[(cp, nk)] = det_id

                    cur_today += 1
                    added_run += 1
                    found_for_req += 1
                    found_on_url += 1
                    sec_tag = f" (+{sec_p})" if sec_p else ""
                    print(f"  [{cur_today:>3}/{args.target}] {q_row['canal']:<19} | {cp_info['zone_climatique']} {cp} | {nom_fiche[:24]:<24} | {prim_p}{sec_tag} | {prim_em or '-'}")

                db_query(
                    'INSERT INTO "06_habitat_b2c"."urls_explorees_b2c" (url_hash, url_brute, canal, nb_contacts) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING;',
                    params=[uhash, link[:300], q_row["canal"], found_on_url],
                )

        db_query(
            'UPDATE "06_habitat_b2c"."file_requetes_s2_s3" SET statut=\'termine\', nb_contacts_trouves=%s, explored_at=CURRENT_TIMESTAMP WHERE req_id=%s;',
            params=[found_for_req, q_row["req_id"]],
        )
        time.sleep(0.22)

    # ==========================================================================
    # PHASE 2 : S1 (GOOGLE MAPS 3 VAGUES SANS MOT 'MEUBLE' + CRAWL MULTI-CONTACTS)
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
            rtype = cp_row["requete_type"]

            # Aucune occurrence du mot ambigu 'meuble' sans contexte strict -> zero magasin de meubles
            if rtype == "gite_chambre_hotes":
                q_gm = f'"gîte" OR "chambre d\'hôtes" {cp} {comm}'
            elif rtype == "maison_vacances_meuble":
                q_gm = f'"maison d\'hôtes" OR "location de vacances" {cp} {comm}'
            else:
                q_gm = f'"chambres d\'hôtes" OR "gîte rural" {cp}'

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
                    g_type = str(loc.get("type") or "") + " " + " ".join(loc.get("types") or [])
                    g_type_low = strip_accents(g_type).lower()
                    type_and_title = strip_accents(f"{title} {g_type}").lower()

                    if not title:
                        continue
                    if website and any(b in website.lower() for b in BLOCKED_SITE_DOMAINS):
                        continue
                    if any(bt in g_type_low for bt in BAD_GMAPS_TYPES):
                        continue
                    if not any(al in type_and_title for al in ALLOWED_GMAPS_LODGING):
                        continue

                    cp_m = CP_RE.search(addr)
                    cp_found = cp_m.group(1) if cp_m else cp
                    if not cp_found.startswith(cd) or cp_found not in valid_cps:
                        continue

                    pretty, e164, ptype = normalize_phone(phone_raw, cd)
                    if not e164:
                        continue

                    site_phones, site_emails, is_commercial_site = deep_find_emails_and_phones_site(website, cd)
                    if is_commercial_site:
                        blacklisted_phones.add(e164)
                        continue
                    cand_phones = [(pretty, e164, ptype)] + site_phones

                    status_m, _ = try_merge_or_check_blacklist(cand_phones, site_emails, cp_found, title)
                    if status_m == "blacklisted":
                        continue
                    if status_m == "merged":
                        merged_run += 1
                        continue

                    addr_street = addr.split(",")[0].strip()
                    st_b2c = qualify_strict_b2c(title, addr_street, cp_found, f"{addr} {g_type} {website}")
                    if not st_b2c:
                        for _, pe164, _ in cand_phones:
                            blacklisted_phones.add(pe164)
                        continue

                    prim_p, prim_e164, prim_pt, sec_p = organize_phones(cand_phones)
                    prim_em, sec_em = organize_emails(site_emails)

                    geo, hit, mode_m = enrich_ban_ademe(addr, cp_found)
                    mx_ok = check_dns(prim_em) if prim_em else None

                    if geo and geo.get("citycode") in insee_stats:
                        comm_name, pct_comm = insee_stats[geo["citycode"]]
                    else:
                        cp_inf = valid_cps.get(cp_found, {})
                        comm_name = cp_inf.get("nom_commune") or comm
                        pct_comm = float(cp_inf.get("pct_dpe_efg") or cp_row["pct_efg"] or 0)
                    comm_ctx = f"{comm_name[:18]} ({pct_comm:.1f}%)"

                    if hit:
                        dpe = str(hit.get("etiquette_dpe") or "?").upper()
                        en = str(hit.get("type_energie_principale_chauffage") or "?")[:16]
                        sf = hit.get("surface_habitable_logement")
                        sf_txt = f"{int(round(sf))}m2" if isinstance(sf, (int, float)) else "?"
                        ademe_str = f"[{mode_m}] DPE {dpe} | {en} | {sf_txt}"
                    else:
                        ademe_str = mode_m

                    zc = cp_row["zone_climatique"] or "H1"
                    offre, score = compute_offre_and_score(
                        zc, cp_row["offre_prioritaire"],
                        prim_pt, bool(prim_em and mx_ok), hit, mode_m, pct_comm,
                    )
                    notes = f"Gite/Maison | BAN={geo['id_ban'] if geo else 'NA'} | ADEME={ademe_str} | {comm_ctx}"
                    if website:
                        notes += f" | {website[:110]}"
                    det_id = f"GM_{cd}_" + hashlib.md5(f"{prim_e164}|{cp_found}".encode("utf-8")).hexdigest()[:10]

                    db_query(
                        """
                        INSERT INTO "06_habitat_b2c"."poc_matching_contacts" (
                            id_ban, code_dept, code_postal, adresse_complete, nom_trouve,
                            telephone_brut, telephone_e164, type_telephone, telephones_secondaires,
                            email_trouve, email_mx_valide, emails_secondaires,
                            source_matching, score_confiance, notes_audit,
                            zone_climatique, statut_cible, offre_prioritaire, lot_date, tested_at
                        ) VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s,
                            %s, %s, %s,
                            'piste_b_v8:S1_google_maps', %s, %s,
                            %s, %s, %s, CURRENT_DATE, CURRENT_TIMESTAMP
                        )
                        ON CONFLICT (id_ban) DO NOTHING;
                        """,
                        params=[
                            det_id, cd, cp_found, addr[:160], title[:60],
                            prim_p, prim_e164, prim_pt, sec_p,
                            prim_em, mx_ok, sec_em,
                            score, notes,
                            zc, st_b2c, offre,
                        ],
                    )

                    b2c_records[det_id] = {"phones": cand_phones, "emails": site_emails, "dept": cd}
                    for _, pe164, _ in cand_phones:
                        phone_to_id[pe164] = det_id
                    for em in site_emails:
                        email_to_id[em] = det_id
                    nk = make_name_key(title)
                    if len(nk) >= 7 and nk not in GENERIC_NAME_KEYS:
                        namecp_to_id[(cp_found, nk)] = det_id

                    cur_today += 1
                    added_run += 1
                    found_cp += 1
                    sec_tag = f" (+{sec_p})" if sec_p else ""
                    print(f"  [{cur_today:>3}/{args.target}] {'S1_google_maps':<19} | {zc} {cp_found} | {title[:24]:<24} | {prim_p}{sec_tag} | {prim_em or '-'}")

            db_query(
                'UPDATE "06_habitat_b2c"."file_exploration_cp" SET statut=\'termine\', nb_contacts_trouves=%s, derniere_exploration_at=CURRENT_TIMESTAMP WHERE code_postal=%s AND requete_type=%s;',
                params=[found_cp, cp, rtype],
            )
            time.sleep(0.22)

    log_daily_observability(added_run, merged_run, credits_used, t0)
    print(f"\n=== FIN COLLECTE V8 : total_jour={cur_today}/{args.target} (+{added_run} nouveaux, {merged_run} enrichis) | credits={credits_used} ===")


if __name__ == "__main__":
    main()
