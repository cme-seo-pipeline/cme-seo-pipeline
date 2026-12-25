"""
Pipeline Industriel Quotidien Habitat B2C v9 (100 particuliers verifies / jour, 7j/7).
Architecture a 2 etages pour Diversite, Qualite (M./Mme + Tel + Mail) et Durabilite :
  - Etage 1 (Collecte Multi-Sources vers Reservoir Tampon lot_date=NULL) :
      * S7_opendata_gouv : Flux CSV officiels data.gouv.fr (curseur persistant, 0 credit SearchAPI)
      * Rotation entrelacee (ROW_NUMBER PARTITION BY canal) sur 7 canaux Web & PDF :
        S2_mairies_ot, S2_mairies_pdf, S2_interco, S8_chambre_habitant, S9_rando_accueil_rural, S6_terroir_habitant, S3_sites_perso
      * S1_google_maps : Filet de completion active uniquement si le tampon ne suffit pas a atteindre 100
  - Etage 2 (Allocateur Journalier Qualite & Diversite vers lot_date=CURRENT_DATE) :
      * Priorise le Niveau Or (M./Mme + Mobile 06/07 + Email valide), puis M./Mme + Fixe + Email
      * Applique un plafond de diversite geographique (max 4/CP, max 12/dept en Passe 1) sur chaque feuille de 100 contacts
"""
import argparse
import csv
import hashlib
import html
import io
import os
import re
import socket
import time
import unicodedata
from urllib.parse import urljoin, urlparse
import requests

csv.field_size_limit(2_000_000)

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
    r"(?<![\d+])((?:\+33|0033)\s*(?:\(\s*0\s*\)\s*)?[1-79](?:[\s.\-]?\d{2}){4}|0[1-79](?:[\s.\-]?\d{2}){4})(?!\d)"
)
EMAIL_RE = re.compile(r"(?<![a-zA-Z0-9._%+\-])([a-zA-Z0-9._%+\-]{2,45}@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,8})\b")
CP_RE = re.compile(r"(?<!\d)(\d{5})(?!\d)")
CP_CITY_PAIR_RE = re.compile(r"(?<!\d)(\d{5})\s+([A-ZÀ-Ÿa-zà-ÿ][A-Za-zÀ-ÿ'’\- ]{2,38})")
ADDR_RE = re.compile(
    r"\b(\d{1,4}\s*(?:bis|ter)?\s+(?:rue|route|chemin|impasse|place|avenue|all[ée]e|boulevard|lieu[- ]dit|hameau)\s+[A-Za-zÀ-ÿ0-9'’\- ]{3,45})",
    re.IGNORECASE,
)
CIV_RE = re.compile(
    r"\b((?:M\.?\s*(?:et|&)\s*Mme|Mr\.?\s*(?:et|&)\s*Mme|Mme\s*(?:et|&)\s*M\.?|Monsieur\s+et\s+Madame|"
    r"Mmes|Mme|Mlle\.?|Mr\.?|M\.|Monsieur|Madame)\s+[A-ZÀ-Ÿ][A-Za-zÀ-ÿ'’\- ]{2,38})"
)
LABELED_OWNER_RE = re.compile(
    r"(?:propri[ée]taires?|contact|loueur|éditeur|editeur|responsable\s+de\s+publication|chez)\s*[:\-]\s*"
    r"((?:M\.?|Mr\.?|Mme|Mlle|Monsieur|Madame)?\s*[A-ZÀ-Ÿ][A-Za-zÀ-ÿ'’\-]{2,22}(?:\s+[A-ZÀ-Ÿ][A-Za-zÀ-ÿ'’\-]{2,24}){1,2})"
)
CIV_TRAILING_STOP_RE = re.compile(
    r"\s+\b(?:T[ée]l\.?|T[ée]l[ée]phone|Portable|Mobile|Fixe|Mail|E-?mail|Courriel|Adresse|Meubl[ée]s?|"
    r"Chambres?|G[îi]tes?|Capacit[ée]|Classement|Tarifs?|Site|Web|Rue|Route|Avenue|Chemin|Place|Impasse|Lieu[- ]dit)\b.*$",
    re.IGNORECASE,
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
    "manoir", "abbaye", "spa privatif", "zen spa", "avec spa", "et spa", "spa les",
    "love room", "suite & spa", "les suites", "city relax", "studio", "appartement",
    "conciergerie", "village vacances", "resort", "auberge", "relais", "peniche", "seminaire",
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
    "clinique", "syndic", "immobilier", "enchere", "brocante", "appartement",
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
    "syncbnb.com", "innfr.click", "keyfr.click", "lodgify.com", ".com.es",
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


def norm_city_slug(name):
    s = strip_accents(str(name or "")).lower()
    s = re.sub(r"\bst\b", "saint", s)
    s = re.sub(r"\bste\b", "sainte", s)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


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
    name_part = re.sub(r"^(?:M\.\s*et\s*Mme|Mme\s*et\s*M\.|Monsieur\s+et\s+Madame|M\.|Mme|Monsieur|Madame)\s+", "", s, flags=re.I).strip()
    if len(name_part) < 2 or re.search(r"\d", name_part):
        return None
    return s[:60]


def make_name_key(nom):
    clean = re.sub(r"^(?:M\.\s*(?:et\s*Mme)?|Mme\s*(?:et\s*M\.)?|Monsieur|Madame|Propri[ée]taire\s*—)\s+", "", str(nom or ""), flags=re.I)
    clean = clean.replace("(Propriétaire)", "")
    return re.sub(r"[^a-z]", "", strip_accents(clean).lower())[:26]


def has_civil_identity(nom):
    s = str(nom or "").strip()
    if s.startswith(("M. ", "Mme ", "M. et Mme ", "Mme et M. ", "Monsieur ", "Madame ")) or "(Propriétaire)" in s:
        return True
    return False


def check_dns(email_addr):
    try:
        socket.getaddrinfo(email_addr.split("@", 1)[1].strip().lower(), None)
        return True
    except Exception:
        return False


def normalize_phone(raw_p, dept_code=None):
    cleaned = re.sub(r"\(\s*0\s*\)", "", str(raw_p or ""))
    digits = re.sub(r"\D", "", cleaned)
    if digits.startswith("00330") and len(digits) == 14:
        digits = "0" + digits[5:]
    elif digits.startswith("0033") and len(digits) == 13:
        digits = "0" + digits[4:]
    elif digits.startswith("330") and len(digits) == 12:
        digits = "0" + digits[3:]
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


def derive_name_from_perso_email(prim_email):
    if not prim_email or "@" not in prim_email:
        return None
    loc, dom = prim_email.lower().split("@", 1)
    if dom not in PERSO_EMAIL_DOMAINS:
        return None
    loc_clean = re.sub(r"\d+$", "", loc)
    parts = [p for p in re.split(r"[._\-]+", loc_clean) if p]
    gen_em = {
        "gite", "gites", "contact", "info", "infos", "location", "locations", "maison",
        "chambre", "chambres", "accueil", "famille", "reservation", "reservations",
        "meuble", "tourisme", "ferme", "moulin", "chalet", "villa", "clos", "domaine", "logis",
    }
    if len(parts) == 2 and all(p.isalpha() and p not in gen_em for p in parts):
        p0, p1 = parts[0], parts[1]
        if len(p0) >= 3 and len(p1) >= 3:
            return f"{p0.capitalize()} {p1.capitalize()} (Propriétaire)"[:60]
        if 1 <= len(p0) <= 2 and len(p1) >= 4:
            return f"{p0.upper()}. {p1.capitalize()} (Propriétaire)"[:60]
        if len(p0) >= 4 and 1 <= len(p1) <= 2:
            return f"{p1.upper()}. {p0.capitalize()} (Propriétaire)"[:60]
    return None


def extract_clean_contact_name(blk, page_title, addr_street, commune, prim_email):
    civ_m = CIV_RE.search(blk or "")
    if civ_m:
        cleaned_c = clean_civility_match(civ_m.group(1))
        if cleaned_c:
            return cleaned_c

    lab_m = LABELED_OWNER_RE.search(blk or "")
    if lab_m:
        cand_l = clean_civility_match(lab_m.group(1)) or lab_m.group(1).strip()[:55]
        if cand_l and not any(g in strip_accents(cand_l).lower() for g in ("gite", "chambre", "mairie", "office", "tourisme")):
            if not cand_l.startswith(("M.", "Mme", "Monsieur", "Madame")):
                cand_l = f"{cand_l} (Propriétaire)"
            return cand_l[:60]

    em_name = derive_name_from_perso_email(prim_email)
    if em_name:
        return em_name

    for raw_ln in (blk or "").splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip(" -–|:•\t")
        if not (4 <= len(ln) <= 56):
            continue
        if PHONE_RE.search(ln) or "@" in ln or "http" in ln.lower() or CP_RE.search(ln):
            continue
        if METADATA_LINE_RE.search(strip_accents(ln)) or METADATA_LINE_RE.search(ln):
            continue
        if re.search(r"(?:–|-|,)\s*\d{1,4}\s+", ln):
            continue
        if re.match(r"^\d{1,4}\s*(?:bis|ter)?\s+(?:le|la|les|rue|route|avenue|place|chemin|impasse|boulevard)\b", strip_accents(ln), re.I):
            continue
        low = strip_accents(ln).lower()
        if any(g in low for g in GENERIC_TITLES):
            continue
        return ln[:60]

    loc_label = (addr_street or commune or "Maison individuelle").strip()
    return f"Propriétaire — {loc_label}"[:60]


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


def detect_page_commune(url, raw_html_or_text, title, cp_to_communes, slug_to_commune):
    host = urlparse(url or "").netloc.lower().replace("www.", "")
    dom_base = host.split(".")[0]
    for pref in ("ville-de-", "ville-", "mairie-de-", "mairie-", "commune-de-", "commune-", "ot-", "tourisme-"):
        if dom_base.startswith(pref):
            dom_base = dom_base[len(pref):]
            break
    dom_slug = norm_city_slug(dom_base)
    if dom_slug in slug_to_commune:
        return slug_to_commune[dom_slug]

    plain_full = html.unescape(re.sub(r"<[^>]+>", " ", (title or "") + " " + (raw_html_or_text or "")[:180000]))
    return resolve_cp_and_commune_in_text(plain_full, cp_to_communes, None)


def extract_blocks_from_pdf_bytes(raw_bytes):
    if PdfReader is None or not raw_bytes:
        return [], ""
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception:
        return [], ""
    blocks, all_txt = [], []
    for page in reader.pages[:15]:
        try:
            txt = page.extract_text() or ""
        except Exception:
            continue
        all_txt.append(txt[:8000])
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
    return [b for b in blocks if 1 <= len(PHONE_RE.findall(b)) <= 3], "\n".join(all_txt)


def fetch_structured_blocks(url):
    low_u = (url or "").lower()
    if not url or low_u.endswith((".doc", ".docx", ".xls", ".xlsx", ".zip")):
        return [], ""
    if any(b in low_u for b in BLOCKED_SITE_DOMAINS):
        return [], ""
    try:
        r = requests.get(url, headers=HEADERS_WEB, timeout=10, allow_redirects=True, stream=True)
        if r.status_code != 200:
            return [], ""
        if any(b in r.url.lower() for b in BLOCKED_SITE_DOMAINS):
            return [], ""
        ctype = (r.headers.get("Content-Type") or "").lower()
        chunks, size = [], 0
        max_bytes = 2400000 if ("application/pdf" in ctype or low_u.endswith(".pdf")) else 240000
        for ch in r.iter_content(chunk_size=32768):
            chunks.append(ch)
            size += len(ch)
            if size >= max_bytes:
                break
        raw_bytes = b"".join(chunks)
    except Exception:
        return [], ""

    if "application/pdf" in ctype or low_u.endswith(".pdf"):
        return extract_blocks_from_pdf_bytes(raw_bytes)
    if "text/html" not in ctype:
        return [], ""

    full_raw_html = raw_bytes.decode("utf-8", errors="replace")
    raw_ctx = full_raw_html[:15000] + " " + full_raw_html[-15000:]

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

    return [b for b in final_blocks if 1 <= len(PHONE_RE.findall(b)) <= 3], raw_ctx


def deep_find_site_owner_contacts(url, dept_code):
    low_u = (url or "").lower()
    if not url or any(b in low_u for b in BLOCKED_SITE_DOMAINS):
        return [], [], None, False
    found_emails, found_phones = [], []
    owner_name = None
    try:
        r = requests.get(url, headers=HEADERS_WEB, timeout=7, allow_redirects=True)
        if r.status_code != 200 or "text/html" not in (r.headers.get("Content-Type") or "").lower():
            return [], [], None, False
        if any(b in r.url.lower() for b in BLOCKED_SITE_DOMAINS):
            return [], [], None, True
        pages_html = [r.text[:100000]]
        home_sample = strip_accents(re.sub(r"<[^>]+>", " ", r.text[:25000])).lower()
        if any(bad in home_sample for bad in ("panier d'achat", "ajouter au panier", "nos magasins", "trouver un magasin", "bailleur social")):
            return [], [], None, True

        base_host = urlparse(r.url).netloc.lower()
        sub_urls = []
        for href in HREF_RE.findall(r.text[:60000]):
            low = href.lower()
            if low.startswith("mailto:"):
                found_emails.extend(clean_emails(low))
            elif any(k in low for k in ("mention", "legal", "contact", "propos", "reserv", "infos")):
                full = urljoin(r.url, href)
                if urlparse(full).netloc.lower() == base_host and full not in sub_urls:
                    sub_urls.append(full)
        for sub in sub_urls[:2]:
            rs = requests.get(sub, headers=HEADERS_WEB, timeout=6, allow_redirects=True)
            if rs.status_code == 200:
                pages_html.append(rs.text[:80000])

        for raw_h in pages_html:
            cleaned = html.unescape(re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw_h))
            plain = re.sub(r"<[^>]+>", " ", cleaned)
            found_emails.extend(clean_emails(cleaned))
            for pm in PHONE_RE.finditer(plain):
                pr, e164, pt = normalize_phone(pm.group(1), dept_code)
                if e164:
                    found_phones.append((pr, e164, pt))
            if not owner_name:
                cm = CIV_RE.search(plain)
                if cm:
                    owner_name = clean_civility_match(cm.group(1))
                if not owner_name:
                    om = LABELED_OWNER_RE.search(plain)
                    if om:
                        owner_name = clean_civility_match(om.group(1))
    except Exception:
        pass
    return found_phones[:4], found_emails[:3], owner_name, False


def qualify_strict_b2c(nom, addr, cp, context_txt):
    blob_low = strip_accents(f"{nom} {context_txt}").lower()
    if any(w in blob_low for w in INSOLITE_OR_PRO):
        return None
    nom_low = strip_accents(nom).lower()
    if any(w in nom_low for w in CORP_WORDS) or any(g in nom_low for g in GENERIC_TITLES):
        return None

    num_m = re.match(r"^(\d+)", str(addr or "").strip())
    num_exact = num_m.group(1) if num_m else ""
    clean_nom = re.sub(r"^(?:M\.\s*(?:et\s*Mme)?|Mme\s*(?:et\s*M\.)?|Monsieur|Madame|Propri[ée]taire\s*—)\s+", "", nom, flags=re.I).replace("(Propriétaire)", "").strip()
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


def enrich_ban_ademe(addr_or_commune, cp, citycode_hint=None):
    q_ban = re.sub(r",?\s*France\s*$", "", f"{addr_or_commune} {cp}", flags=re.I).strip()
    params = {"q": q_ban, "limit": 1}
    if citycode_hint:
        params["citycode"] = citycode_hint
    else:
        params["postcode"] = cp
    geo = None
    try:
        r = requests.get("https://api-adresse.data.gouv.fr/search/", params=params, timeout=8)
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


def compute_offre_and_score(zone_clim, default_offre, ptype, email_ok, hit, mode_m, pct_efg, is_named_person):
    sc = 48.0 + (15.0 if ptype == "mobile" else 4.0) + (16.0 if email_ok else 0.0)
    if is_named_person:
        sc += 10.0
    offre = default_offre or ("PAC_ET_SSC_H1" if zone_clim == "H1" else ("PAC_ET_SOLAIRE" if zone_clim == "H2" else "SOLAIRE_AUTOCONSO"))

    if hit:
        sc += 8.0 if mode_m == "exact_ban" else 4.0
        dpe = str(hit.get("etiquette_dpe") or "").upper()
        en = strip_accents(str(hit.get("type_energie_principale_chauffage") or "")).lower()
        is_foss_or_elec = any(k in en for k in ("fioul", "gaz", "gpl", "propane", "electric"))
        if dpe in ("E", "F", "G"):
            sc += 11.0
            if zone_clim in ("H1", "H2") and is_foss_or_elec:
                offre = "PAC_AIR_EAU_PRIORITAIRE"
        else:
            sc += 3.0
            if zone_clim in ("H2", "H3") and dpe in ("A", "B", "C"):
                offre = "SOLAIRE_AUTOCONSO"
    elif pct_efg >= 45.0:
        sc += 3.0

    return offre, min(100.0, round(sc, 1))


def allocate_daily_lot(target_contacts):
    """Selectionne les meilleurs contacts du tampon (lot_date IS NULL) avec priorite M./Mme + Tel + Mail et diversite geographique."""
    today_rows = db_query("""
        SELECT code_dept, code_postal, COALESCE(NULLIF(SPLIT_PART(source_matching, ':', 2), ''), source_matching) AS canal
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)
    cur_n = len(today_rows)
    needed = max(0, target_contacts - cur_n)
    if needed == 0:
        return cur_n, 0

    cp_counts, dept_counts, canal_counts = {}, {}, {}
    for r in today_rows:
        cp_counts[r["code_postal"]] = cp_counts.get(r["code_postal"], 0) + 1
        dept_counts[r["code_dept"]] = dept_counts.get(r["code_dept"], 0) + 1
        canal_counts[r["canal"]] = canal_counts.get(r["canal"], 0) + 1

    buf_rows = db_query("""
        SELECT id_ban, code_dept, code_postal, nom_trouve, type_telephone, email_trouve,
               zone_climatique, score_confiance,
               COALESCE(NULLIF(SPLIT_PART(source_matching, ':', 2), ''), source_matching) AS canal
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date IS NULL
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)
    if not buf_rows:
        return cur_n, 0

    def rank_key(r):
        civ = 1 if has_civil_identity(r.get("nom_trouve")) else 0
        em = 1 if r.get("email_trouve") else 0
        mob = 1 if r.get("type_telephone") == "mobile" else 0
        if civ and em and mob:
            tier = 5
        elif civ and em:
            tier = 4
        elif (em and mob) or (civ and mob):
            tier = 3
        elif civ or em or mob:
            tier = 2
        else:
            tier = 1
        z_rank = 3 if r.get("zone_climatique") == "H1" else (2 if r.get("zone_climatique") == "H2" else 1)
        return (tier, z_rank, float(r.get("score_confiance") or 0))

    buf_rows.sort(key=rank_key, reverse=True)
    chosen_ids = []
    chosen_set = set()

    # 3 passes progressives : diversite stricte (max 4/CP, 12/dept, 40/canal) -> moderee -> completion
    for max_cp, max_dept, max_canal in [(4, 12, 40), (8, 22, 65), (999, 999, 999)]:
        for r in buf_rows:
            if len(chosen_ids) >= needed:
                break
            rid = r["id_ban"]
            if rid in chosen_set:
                continue
            cp_k, dp_k, ch_k = r["code_postal"], r["code_dept"], r["canal"]
            if cp_counts.get(cp_k, 0) >= max_cp or dept_counts.get(dp_k, 0) >= max_dept or canal_counts.get(ch_k, 0) >= max_canal:
                continue
            chosen_ids.append(rid)
            chosen_set.add(rid)
            cp_counts[cp_k] = cp_counts.get(cp_k, 0) + 1
            dept_counts[dp_k] = dept_counts.get(dp_k, 0) + 1
            canal_counts[ch_k] = canal_counts.get(ch_k, 0) + 1
        if len(chosen_ids) >= needed:
            break

    if chosen_ids:
        ph = ", ".join(["%s"] * len(chosen_ids))
        db_query(
            f'UPDATE "06_habitat_b2c"."poc_matching_contacts" SET lot_date = CURRENT_DATE WHERE id_ban IN ({ph});',
            params=chosen_ids,
        )
    return cur_n + len(chosen_ids), len(chosen_ids)


def log_daily_observability(added_buffer, merged_run, credits_used, t0):
    dur = round(time.time() - t0, 1)
    summary = db_query(r"""
        SELECT
            COUNT(*) AS tot,
            SUM(CASE WHEN type_telephone = 'mobile' THEN 1 ELSE 0 END) AS mob,
            SUM(CASE WHEN email_trouve IS NOT NULL THEN 1 ELSE 0 END) AS em,
            SUM(CASE WHEN notes_audit ~ 'DPE [EFG]' THEN 1 ELSE 0 END) AS efg,
            COUNT(DISTINCT code_dept) AS nb_depts
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]

    buf_rem = int(db_query("""
        SELECT COUNT(*) AS n
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date IS NULL
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    by_src = db_query("""
        SELECT COALESCE(NULLIF(SPLIT_PART(source_matching, ':', 2), ''), source_matching) AS src, COUNT(*) AS n
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date = CURRENT_DATE
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL
        GROUP BY 1 ORDER BY 2 DESC;
    """)
    src_str = ", ".join(f"{r['src']}:{r['n']}" for r in by_src) + f" | Depts:{summary['nb_depts']} | Tampon:{buf_rem}"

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
            int(summary["tot"] or 0), added_buffer, merged_run,
            int(summary["mob"] or 0), int(summary["em"] or 0), int(summary["efg"] or 0), credits_used,
            src_str[:240], rem_web, rem_cp, dur,
        ],
    )
    print(f"[OBSERVABILITE] Lot_Jour={summary['tot']} ({summary['nb_depts']} depts) | Mobiles={summary['mob']} | Emails={summary['em']} | Tampon_Reserve={buf_rem} | Web_Restant={rem_web}")


def main():
    t0 = time.time()
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, default=int(os.environ.get("TARGET_CONTACTS", "100")))
    parser.add_argument("--prefetch-buffer", type=int, default=int(os.environ.get("PREFETCH_BUFFER", "50")))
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

    cur_buffer = int(db_query("""
        SELECT COUNT(*) AS n
        FROM "06_habitat_b2c"."poc_matching_contacts"
        WHERE lot_date IS NULL
          AND statut_cible IN ('PARTICULIER_PUR', 'PARTICULIER_LMNP')
          AND source_matching LIKE 'piste_b_%'
          AND telephone_e164 IS NOT NULL;
    """)[0]["n"])

    needed_today = max(0, args.target - cur_today)
    pool_goal = needed_today + max(0, args.prefetch_buffer)

    print(f"=== COLLECTEUR INDUSTRIEL B2C V9 : Lot_Jour={cur_today}/{args.target} | Tampon_Reserve={cur_buffer} (cible tampon avant allocation={pool_goal}) ===")

    insee_stats = {}
    cp_to_communes = {}
    slug_counts, slug_first = {}, {}

    for r in db_query("""
        SELECT z.code_insee, z.code_postal, z.code_dept, r.zone_climatique, r.offre_prioritaire,
               z.nom_commune, z.pct_dpe_efg, z.population
        FROM "06_habitat_b2c"."zones_scoring_communes" z
        JOIN "06_habitat_b2c"."ref_departements_france" r ON r.code_dept = z.code_dept
        WHERE r.urbain_dense = FALSE
        ORDER BY z.population DESC NULLS LAST;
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

    for r in db_query("""
        SELECT id_ban, code_dept, code_postal, nom_trouve, telephone_brut, telephone_e164,
               type_telephone, telephones_secondaires, email_trouve, emails_secondaires,
               statut_cible, source_matching
        FROM "06_habitat_b2c"."poc_matching_contacts";
    """):
        seen_det_ids.add(r["id_ban"])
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
        b2c_records[rid] = {"phones": p_list, "emails": e_list, "dept": dept_r, "nom": r.get("nom_trouve") or ""}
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
        upgrade_name = (not has_civil_identity(rec["nom"])) and has_civil_identity(nom_fiche)

        if has_new_p or has_new_e or upgrade_name:
            combined_p = rec["phones"] + cand_phones
            combined_e = rec["emails"] + cand_emails
            prim_p, prim_e164, prim_pt, sec_p = organize_phones(combined_p)
            prim_em, sec_em = organize_emails(combined_e)
            mx_ok = check_dns(prim_em) if prim_em else None
            new_nom = nom_fiche[:60] if upgrade_name else rec["nom"][:60]
            db_query(
                """
                UPDATE "06_habitat_b2c"."poc_matching_contacts"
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
            print(f"    [+] Fiche enrichie ({cp} {new_nom[:24]}) -> Tel={prim_p} (supp: {sec_p or '-'}) | Mail={prim_em or '-'}")
        return "merged", match_id

    def save_to_buffer(canal_tag, c_info, addr_street, nom_fiche, cand_phones, cand_emails, link_ref):
        nonlocal cur_buffer, added_buffer
        cp = c_info["code_postal"]
        dept = c_info["code_dept"]
        prim_p, prim_e164, prim_pt, sec_p = organize_phones(cand_phones)
        prim_em, sec_em = organize_emails(cand_emails)
        det_id = f"B2C_{dept}_" + hashlib.md5(f"{prim_e164}|{cp}".encode("utf-8")).hexdigest()[:10]
        if det_id in seen_det_ids:
            return False

        geo, hit, mode_m = enrich_ban_ademe(addr_street or c_info["nom_commune"], cp, citycode_hint=c_info.get("code_insee"))
        if hit and isinstance(hit.get("surface_habitable_logement"), (int, float)) and hit["surface_habitable_logement"] > 380:
            return False

        st_b2c = qualify_strict_b2c(nom_fiche, addr_street, cp, f"{addr_street} {link_ref}")
        if not st_b2c:
            for _, pe164, _ in cand_phones:
                blacklisted_phones.add(pe164)
            return False

        mx_ok = check_dns(prim_em) if prim_em else None
        if geo and geo.get("citycode") in insee_stats:
            exact_c = insee_stats[geo["citycode"]]
            comm_name, pct_comm = exact_c["nom_commune"], float(exact_c["pct_dpe_efg"] or 0)
        else:
            comm_name, pct_comm = c_info["nom_commune"], float(c_info["pct_dpe_efg"] or 0)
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
            c_info["zone_climatique"], c_info["offre_prioritaire"],
            prim_pt, bool(prim_em and mx_ok), hit, mode_m, pct_comm, has_civil_identity(nom_fiche),
        )
        addr_full = f"{addr_street}, {cp} {comm_name}".strip(", ")
        notes = f"Gite/Maison | BAN={geo['id_ban'] if geo else 'NA'} | ADEME={ademe_str} | {comm_ctx}"
        if link_ref:
            notes += f" | {link_ref[:110]}"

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
                %s, %s, %s, NULL, CURRENT_TIMESTAMP
            )
            ON CONFLICT (id_ban) DO NOTHING;
            """,
            params=[
                det_id, dept, cp, addr_full[:160], nom_fiche[:60],
                prim_p, prim_e164, prim_pt, sec_p,
                prim_em, mx_ok, sec_em,
                f"piste_b_v9:{canal_tag}", score, notes,
                c_info["zone_climatique"], st_b2c, offre,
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
        print(f"  [Tampon {cur_buffer:>3}] {canal_tag:<21} | {c_info['zone_climatique']} {cp} | {nom_fiche[:26]:<26} | {prim_p}{sec_tag} | {prim_em or '-'}")
        return True

    credits_used = 0
    added_buffer = 0
    merged_run = 0

    # ==========================================================================
    # ETAGE 1A : S7 OPEN DATA DATA.GOUV.FR (0 CREDIT SEARCHAPI — PRIORITE TEL+MAIL)
    # ==========================================================================
    if cur_buffer < pool_goal:
        s7_feeds = db_query("""
            SELECT resource_id, dataset_title, resource_url, curseur_ligne, nb_contacts_extraits
            FROM "06_habitat_b2c"."file_opendata_s7"
            WHERE statut = 'a_faire'
            ORDER BY last_run_at ASC NULLS FIRST, resource_id ASC
            LIMIT 3;
        """)
        s7_added_total = 0
        for feed in s7_feeds:
            if cur_buffer >= pool_goal or s7_added_total >= 30:
                break
            rurl = feed["resource_url"]
            start_idx = int(feed["curseur_ligne"] or 0)
            try:
                resp = requests.get(rurl, headers=HEADERS_WEB, timeout=25, stream=True)
                if resp.status_code != 200 or "text/html" in (resp.headers.get("Content-Type") or "").lower():
                    resp.close()
                    db_query("UPDATE \"06_habitat_b2c\".\"file_opendata_s7\" SET statut='invalide', last_run_at=CURRENT_TIMESTAMP WHERE resource_id=%s;", params=[feed["resource_id"]])
                    continue
                chunks, sz = [], 0
                truncated = False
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

            cp_cols = [c for c in fnames if re.search(r"(?i)(code[_\s\-]*postal|codepostal|\bcp\b|postcode)", strip_accents(c))]
            addr_cols = [c for c in fnames if re.search(r"(?i)(adresse|voie|rue|lieu[_\s\-]*dit)", strip_accents(c)) and not re.search(r"(?i)(mail|courriel|web|site)", c)]
            type_cols = [c for c in fnames if re.search(r"(?i)(type|categ|nature|filiere|classem)", strip_accents(c))]
            civ_cols = [c for c in fnames if re.search(r"(?i)(civilite)", strip_accents(c))]
            owner_cols = [c for c in fnames if re.search(r"(?i)(proprietaire|nom[_\s\-]*contact|prenom[_\s\-]*contact|loueur|exploitant)", strip_accents(c))]
            name_cols = [c for c in fnames if re.search(r"(?i)(^(nom|intitule|titre|libelle)$|nom[_\s\-]*offre|syndicobjectname|raison[_\s\-]*sociale)", strip_accents(c))]
            tel_cols = [c for c in fnames if re.search(r"(?i)(tel|phone|mobile|portable|communication)", strip_accents(c))]

            cur_idx = 0
            scanned_new = 0
            added_feed = 0
            eof_reached = True

            for row in reader:
                cur_idx += 1
                if cur_idx <= start_idx:
                    continue
                scanned_new += 1
                if scanned_new > 450 or added_feed >= 14 or s7_added_total >= 30 or cur_buffer >= pool_goal:
                    eof_reached = False
                    break

                # Filtre categorie hebergement
                t_val = strip_accents(" ".join(str(row.get(c) or "") for c in type_cols)).lower()
                if any(bad in t_val for bad in ("hotel", "camping", "residence de tourisme", "village vacances", "auberge de jeunesse", "aire de")):
                    continue

                # Extraction CP (avec restauration du 0 initial sur les depts 01..09)
                cp_found = None
                for c in cp_cols:
                    v = re.sub(r"\.0$", "", str(row.get(c) or "").strip())
                    if re.fullmatch(r"\d{4}", v):
                        v = "0" + v
                    if v in cp_to_communes:
                        cp_found = v
                        break
                if not cp_found:
                    row_blob_cp = " ".join(str(v or "") for v in row.values())
                    for m in CP_RE.finditer(row_blob_cp):
                        if m.group(1) in cp_to_communes:
                            cp_found = m.group(1)
                            break
                if not cp_found:
                    continue

                c_info = cp_to_communes[cp_found][0]
                dept = c_info["code_dept"]

                # Extraction telephones & emails sur la ligne CSV
                row_blob = " | ".join(str(v or "") for v in row.values() if v)
                row_phones = []
                for pm in PHONE_RE.finditer(row_blob):
                    pr, e164, pt = normalize_phone(pm.group(1), dept)
                    if e164:
                        row_phones.append((pr, e164, pt))
                for tc in tel_cols:
                    for chunk_p in re.split(r"[;/|#,\n]+", str(row.get(tc) or "")):
                        pr, e164, pt = normalize_phone(chunk_p, dept)
                        if e164:
                            row_phones.append((pr, e164, pt))
                if not row_phones:
                    continue

                row_emails = clean_emails(row_blob)
                prim_em, _ = organize_emails(row_emails)

                # Nom du proprietaire M. / Mme
                civ_str = " ".join(str(row.get(c) or "").strip() for c in civ_cols if row.get(c)).strip()
                own_str = " ".join(str(row.get(c) or "").strip() for c in owner_cols if row.get(c)).strip()
                offer_str = next((str(row.get(c)).strip() for c in name_cols if row.get(c) and str(row.get(c)).strip()), "")

                nom_fiche = None
                if own_str:
                    raw_comb = f"{civ_str} {own_str}".strip() if civ_str else own_str
                    nom_fiche = clean_civility_match(raw_comb) or (f"{raw_comb[:45]} (Propriétaire)" if not re.search(r"\d", raw_comb) else None)
                if not nom_fiche:
                    cm = CIV_RE.search(row_blob)
                    if cm:
                        nom_fiche = clean_civility_match(cm.group(1))
                if not nom_fiche:
                    nom_fiche = derive_name_from_perso_email(prim_em)
                if not nom_fiche:
                    nom_fiche = offer_str[:58] if offer_str else f"Propriétaire — {c_info['nom_commune']}"

                # Sur S7 (gratuit), exiger au moins un email OU une identite civile M./Mme pour maintenir un haut standard
                if not prim_em and not has_civil_identity(nom_fiche):
                    continue

                status_m, _ = try_merge_or_check_blacklist(row_phones, row_emails, cp_found, nom_fiche)
                if status_m in ("blacklisted", "merged"):
                    if status_m == "merged":
                        merged_run += 1
                    continue

                addr_street = " ".join(str(row.get(c) or "").strip() for c in addr_cols if row.get(c)).strip()[:80]
                if save_to_buffer("S7_opendata_gouv", c_info, addr_street, nom_fiche, row_phones, row_emails, rurl):
                    added_feed += 1
                    s7_added_total += 1

            new_statut = "termine" if (eof_reached and cur_idx > start_idx) or cur_idx == 0 else "a_faire"
            db_query(
                """
                UPDATE "06_habitat_b2c"."file_opendata_s7"
                SET curseur_ligne = %s,
                    nb_contacts_extraits = nb_contacts_extraits + %s,
                    statut = %s,
                    last_run_at = CURRENT_TIMESTAMP
                WHERE resource_id = %s;
                """,
                params=[cur_idx, added_feed, new_statut, feed["resource_id"]],
            )

    # ==========================================================================
    # ETAGE 1B : ROTATION ENTRELACEE SUR LES 7 CANAUX WEB & PDF (M./MME + TEL/MAIL)
    # ==========================================================================
    seen_urls = {r["url_hash"] for r in db_query('SELECT url_hash FROM "06_habitat_b2c"."urls_explorees_b2c";')}
    s2_cap = max(6, min(85, (args.max_credits * 4) // 5))

    if cur_buffer < pool_goal and credits_used < s2_cap:
        s2_queue = db_query("""
            SELECT req_id, canal, code_dept, zone_climatique, query_str
            FROM (
                SELECT req_id, canal, code_dept, zone_climatique, query_str, priorite,
                       ROW_NUMBER() OVER (PARTITION BY canal ORDER BY priorite DESC, req_id ASC) AS rn
                FROM "06_habitat_b2c"."file_requetes_s2_s3"
                WHERE statut = 'a_faire'
            ) sub
            ORDER BY rn ASC, priorite DESC
            LIMIT %s;
        """, params=[s2_cap])

        for q_row in s2_queue:
            if cur_buffer >= pool_goal or credits_used >= s2_cap:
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
                    link = str(item.get("link") or "").split("#")[0].strip()
                    if not link or any(b in link.lower() for b in BLOCKED_SITE_DOMAINS):
                        continue
                    uhash = hashlib.md5(link.lower().encode("utf-8")).hexdigest()
                    if uhash in seen_urls:
                        continue
                    seen_urls.add(uhash)

                    title = str(item.get("title") or "").strip()
                    blocks, raw_ctx = fetch_structured_blocks(link)
                    if not blocks:
                        db_query(
                            'INSERT INTO "06_habitat_b2c"."urls_explorees_b2c" (url_hash, url_brute, canal, nb_contacts) VALUES (%s,%s,%s,0) ON CONFLICT DO NOTHING;',
                            params=[uhash, link[:300], q_row["canal"]],
                        )
                        continue

                    page_commune = detect_page_commune(link, raw_ctx, title + " " + str(item.get("snippet") or ""), cp_to_communes, slug_to_unique_commune)
                    found_on_url = 0

                    # On extrait jusqu'a 25 proprietaires valides d'une meme liste vers le tampon (sans inonder la feuille du jour !)
                    for blk in blocks:
                        if found_on_url >= 25:
                            break
                        c_info = resolve_cp_and_commune_in_text(blk, cp_to_communes, page_commune)
                        if not c_info or not c_info.get("code_postal"):
                            continue
                        cp = c_info["code_postal"]
                        dept = c_info["code_dept"]

                        blk_phones = []
                        for pm in PHONE_RE.finditer(blk):
                            pr, e164, pt = normalize_phone(pm.group(1), dept)
                            if e164:
                                blk_phones.append((pr, e164, pt))
                        if not blk_phones:
                            continue

                        blk_emails = clean_emails(blk)
                        prim_em, _ = organize_emails(blk_emails)
                        addr_m = ADDR_RE.search(blk)
                        addr_street = addr_m.group(1).strip() if addr_m else ""
                        nom_fiche = extract_clean_contact_name(blk, title, addr_street, c_info["nom_commune"], prim_em)

                        status_m, _ = try_merge_or_check_blacklist(blk_phones, blk_emails, cp, nom_fiche)
                        if status_m in ("blacklisted", "merged"):
                            if status_m == "merged":
                                merged_run += 1
                            continue

                        if save_to_buffer(q_row["canal"], c_info, addr_street, nom_fiche, blk_phones, blk_emails, link):
                            found_for_req += 1
                            found_on_url += 1

                    db_query(
                        'INSERT INTO "06_habitat_b2c"."urls_explorees_b2c" (url_hash, url_brute, canal, nb_contacts) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING;',
                        params=[uhash, link[:300], q_row["canal"], found_on_url],
                    )
                    if cur_buffer >= pool_goal + 15:
                        break

            db_query(
                'UPDATE "06_habitat_b2c"."file_requetes_s2_s3" SET statut=\'termine\', nb_contacts_trouves=%s, explored_at=CURRENT_TIMESTAMP WHERE req_id=%s;',
                params=[found_for_req, q_row["req_id"]],
            )
            time.sleep(0.22)

    # ==========================================================================
    # ETAGE 1C (FILET DE SECURITE UNIQUEMENT SI TAMPON < BESOIN DU JOUR) : S1 MAPS
    # ==========================================================================
    rem_credits = max(0, args.max_credits - credits_used)
    if (cur_today + cur_buffer) < args.target and rem_credits > 0:
        cp_queue = db_query("""
            SELECT code_postal, requete_type, code_dept, zone_climatique, offre_prioritaire, commune_principale, pct_efg
            FROM "06_habitat_b2c"."file_exploration_cp"
            WHERE statut = 'a_faire'
            ORDER BY CASE zone_climatique WHEN 'H1' THEN 1 WHEN 'H2' THEN 2 ELSE 3 END,
                     score_priorite DESC
            LIMIT %s;
        """, params=[rem_credits])

        for cp_row in cp_queue:
            if (cur_today + cur_buffer) >= args.target or credits_used >= args.max_credits:
                break
            cp = cp_row["code_postal"]
            cd = cp_row["code_dept"]
            comm = cp_row["commune_principale"] or ""
            rtype = cp_row["requete_type"]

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
                    if (cur_today + cur_buffer) >= args.target + 5:
                        break
                    title = str(loc.get("title") or "").strip()
                    addr = str(loc.get("address") or "").strip()
                    phone_raw = str(loc.get("phone") or "").strip()
                    website = str(loc.get("website") or "").strip()
                    g_type = str(loc.get("type") or "") + " " + " ".join(loc.get("types") or [])
                    g_type_low = strip_accents(g_type).lower()
                    type_and_title = strip_accents(f"{title} {g_type}").lower()

                    if not title or (website and any(b in website.lower() for b in BLOCKED_SITE_DOMAINS)):
                        continue
                    if any(bt in g_type_low for bt in BAD_GMAPS_TYPES) or not any(al in type_and_title for al in ALLOWED_GMAPS_LODGING):
                        continue

                    cp_m = CP_RE.search(addr)
                    cp_found = cp_m.group(1) if cp_m else cp
                    if not cp_found.startswith(cd) or cp_found not in cp_to_communes:
                        continue

                    pretty, e164, ptype = normalize_phone(phone_raw, cd)
                    if not e164:
                        continue

                    site_phones, site_emails, owner_civ, is_commercial_site = deep_find_site_owner_contacts(website, cd)
                    if is_commercial_site:
                        blacklisted_phones.add(e164)
                        continue
                    cand_phones = [(pretty, e164, ptype)] + site_phones
                    prim_em, _ = organize_emails(site_emails)

                    display_name = title
                    if owner_civ:
                        display_name = f"{owner_civ} ({title})"[:60]
                    else:
                        em_nm = derive_name_from_perso_email(prim_em)
                        if em_nm:
                            display_name = em_nm

                    status_m, _ = try_merge_or_check_blacklist(cand_phones, site_emails, cp_found, display_name)
                    if status_m in ("blacklisted", "merged"):
                        if status_m == "merged":
                            merged_run += 1
                        continue

                    addr_street = addr.split(",")[0].strip()
                    c_info = cp_to_communes[cp_found][0]
                    if save_to_buffer("S1_google_maps", c_info, addr_street, display_name, cand_phones, site_emails, website):
                        found_cp += 1

            db_query(
                'UPDATE "06_habitat_b2c"."file_exploration_cp" SET statut=\'termine\', nb_contacts_trouves=%s, derniere_exploration_at=CURRENT_TIMESTAMP WHERE code_postal=%s AND requete_type=%s;',
                params=[found_cp, cp, rtype],
            )
            time.sleep(0.22)

    # ==========================================================================
    # ETAGE 2 : ALLOCATION JOURNALIERE (QUALITE M./MME+TEL+MAIL & DIVERSITE DEPTS)
    # ==========================================================================
    final_today, newly_allocated = allocate_daily_lot(args.target)
    log_daily_observability(added_buffer, merged_run, credits_used, t0)
    print(f"\n=== FIN COLLECTE V9 : Lot_Jour={final_today}/{args.target} (+{newly_allocated} alloues aujourd'hui) | +{added_buffer} verses au tampon | {merged_run} enrichis | credits={credits_used} ===")


if __name__ == "__main__":
    main()
