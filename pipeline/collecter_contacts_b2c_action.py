#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CME Habitat B2C — Collecteur v12-RA (Rhone-Alpes Proprietaires Maisons Individuelles)
Departements : 01, 07, 26, 38, 42, 69, 73, 74
Objectif     : 100 contacts/jour PARTICULIER_PUR (hors gites/maisons d'hotes/tourisme/collectif/SIRET/syndicats)
Plafond      : 100 credits SearchAPI maximum par journee
"""

import argparse
import concurrent.futures
import datetime
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

for _pkg, _mod in [("requests", "requests"), ("beautifulsoup4", "bs4"), ("pypdf", "pypdf"), ("dnspython", "dns")]:
    try:
        __import__(_mod)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", _pkg])

import requests
from bs4 import BeautifulSoup
import pypdf
import dns.resolver

logging.getLogger("pypdf").setLevel(logging.ERROR)

PARIS_TZ = ZoneInfo("Europe/Paris")
RA_DEPTS = ("01", "07", "26", "38", "42", "69", "73", "74")
RA_SET = set(RA_DEPTS)

DEFAULT_MAX_CREDITS = 100
TARGET_DAILY_LOT = 100
BUFFER_COMFORT_STOP = 80
SOFT_RUNTIME_LIMIT_SEC = 1320

SEARCHAPI_URL = "https://www.searchapi.io/api/v1/search"
BAN_URL = "https://api-adresse.data.gouv.fr/search/"
ADEME_URL = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe03existant/lines"
SIRENE_URL = "https://recherche-entreprises.api.gouv.fr/search"

UA_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

EXCLUDED_METRO_CPS = {
    "69001", "69002", "69003", "69004", "69005", "69006", "69007", "69008", "69009",
    "69100", "69120", "69150", "69190", "69200", "69300", "69500", "69600", "69800",
    "38000", "38100", "38130", "38400", "38600",
    "42000", "42100",
}

SKIP_DOMAINS = (
    "airbnb.", "abritel.", "booking.com", "gites-de-france.", "gites.fr", "clevacances.",
    "cybevasion.", "chambres-hotes.fr", "grandsgites.com", "amivac.", "mediavacances.",
    "toploc.", "tripadvisor.", "expedia.", "accueil-paysan.", "bienvenue-a-la-ferme.",
    "leboncoin.fr", "seloger.com", "bienici.com", "logic-immo.", "orpi.com", "century21.fr",
    "iadfrance.fr", "safti.fr", "capifrance.fr", "foncia.com", "nexity.fr", "laforet.com",
    "guy-hoquet.com", "stephaneplazaimmobilier.", "era-immobilier.", "efficity.com",
    "pagesjaunes.fr", "118712.fr", "118000.fr", "mappy.com", "societe.com", "pappers.fr",
    "verif.com", "annuaire-entreprises.data.gouv.fr", "manageo.fr", "infogreffe.fr",
    "youtube.com", "linkedin.com", "instagram.com", "tiktok.com", "pinterest.",
    "legifrance.gouv.fr", "service-public.fr", "data.gouv.fr", "wikipedia.org",
)

TOURISM_PAGE_TITLE_RE = re.compile(
    r"\b(g[îi]tes?|chambres?\s+d['’\s]h[ôo]tes?|maisons?\s+d['’\s]h[ôo]tes?|tables?\s+d['’\s]h[ôo]tes?|"
    r"meubl[ée]s?\s+de\s+tourisme|h[ée]bergements?\s+touristiques?|office\s+de\s+tourisme|"
    r"taxe\s+de\s+s[ée]jour|locations?\s+saisonni[èe]res?|locations?\s+de\s+vacances|"
    r"campings?|h[ôo]tels?|b\s*&\s*b|bed\s+and\s+breakfast|villages?\s+vacances)\b",
    re.I,
)

TOURISM_BLOCK_RE = re.compile(
    r"\b(g[îi]tes?|chambres?\s+d['’\s]h[ôo]tes?|maisons?\s+d['’\s]h[ôo]tes?|tables?\s+d['’\s]h[ôo]tes?|"
    r"h[ôo]tes?\s+d['’]accueil|meubl[ée]s?\s+de\s+tourisme|touristiques?|office\s+de\s+tourisme|"
    r"taxe\s+de\s+s[ée]jour|saisonni[èe]res?|vacances|nuit[ée]es?|tarif\s+nuit|haute\s+saison|basse\s+saison|"
    r"b\s*&\s*b|bed\s+and\s+breakfast|airbnb|abritel|cl[ée]vacances|g[îi]tes\s+de\s+france|cybevasion|"
    r"[ée]pis\b|campings?|h[ôo]tels?|auberges?|chalets?\s+de\s+vacances|roulottes?|cabanes?|yourtes?|"
    r"bulles?|tipis?|spas?\s+privatif|jacuzzi|insolites?|accueil\s+paysan|ch[âa]teaux?|manoirs?|caveaux?)\b",
    re.I,
)

TOURISM_EMAIL_RE = re.compile(
    r"(gite|hote|bnb|vacance|sejour|tourisme|camping|hotel|auberge|cabane|roulotte|chalet|spa|chateau|manoir|domaine)",
    re.I,
)

COLLECTIF_RE = re.compile(
    r"\b(appartements?|apparts?|appts?|studios?|duplex|triplex|lofts?|"
    r"[tf][123]\b|[tf]1\s*bis|[tf]2\s*bis|immeubles?|copropri[ée]t[ée]s?|r[ée]sidence\s+[a-z]|"
    r"1er\s+[ée]tage|2[eè]me\s+[ée]tage|3[eè]me\s+[ée]tage|[ée]tage\s+\d|sans\s+ascenseur|avec\s+ascenseur|"
    r"rez[-\s]de[-\s]chauss[ée]e|\brdc\b|b[âa]timent\s+[a-z0-9]|escalier\s+[a-z0-9]|hlm|opac)\b",
    re.I,
)

PRO_OR_INST_BLOCK_RE = re.compile(
    r"\b(secr[ée]tariat\s+de\s+mairie|horaires\s+d['’]ouverture|h[ôo]tel\s+de\s+ville|t[ée]l\.?\s*mairie|"
    r"accueil\s+mairie|service\s+urbanisme|maison\s+des\s+associations|salle\s+des\s+f[êe]tes|"
    r"bourse\s+du\s+travail|maison\s+des\s+syndicats|centre\s+social|gendarmerie|police\s+municipale|"
    r"siret|siren|\brcs\b|\bsarl\b|\bsasu?\b|\beurl\b|\bsci\b|\bearl\b|\bgaec\b|auto[-\s]?entrepreneur|"
    r"agence\s+immobili[èe]re|honoraires\s+ttc|mandat\s+n|carte\s+pro|agent\s+commercial|notaires?|"
    r"syndic\s+professionnel|cabinet\s+|plombier|chauffagiste|[ée]lectricien|menuisier|ma[çc]on|"
    r"charpentier|couvreur|ramonage|garage\s+|carrosserie|restaurant|boulangerie|boucherie|pharmacie|coiffure|"
    r"\bcedex\b|\bbp\s+\d{2,5}\b)\b",
    re.I,
)

ASSO_OR_ORG_EMAIL_RE = re.compile(
    r"(^(mairie|contact|accueil|secretariat|urbanisme|infos?|information|communication|webmaster|"
    r"admin|dpo|rgpd|direction|reservation|syndic|agence|cabinet|etude|notaire|ccas|ecole|"
    r"bibliotheque|mediatheque|police|technique|compta|facturation|commercial|service|support|"
    r"president|bureau|tresorier|secretaire)@|"
    r"(cfdt|cgt|unsa|fsu|fnsea|fdsea|medef|syndicat|ulrtt|asso|association|amicale|comite|club|"
    r"horizon|tennis|foot|rugby|basket|hand|volley|judo|karate|cyclo|petanque|boule|chasse|acca|"
    r"peche|chorale|musique|harmonie|theatre|danse|paroisse|diocese|secours|croix-rouge|rotary|"
    r"lions|kiwanis|fcpe|apel|soudesecoles|sou-des-ecoles|mjc|foyer|pompier|rando))",
    re.I,
)

INST_EMAIL_DOMAIN_RE = re.compile(
    r"(\.gouv\.fr$|mairie|ville-|agglo|cc-|communaute|tourisme|notaires\.fr|immobilier|immo|"
    r"foncia|nexity|orpi|century21|iadfrance|safti|capifrance|laforet|guy-hoquet|ac-grenoble|ac-lyon|univ-)",
    re.I,
)

PERSONAL_EMAIL_DOMAINS = {
    "orange.fr", "wanadoo.fr", "free.fr", "sfr.fr", "neuf.fr", "club-internet.fr",
    "laposte.net", "bbox.fr", "numericable.fr", "aliceadsl.fr", "cegetel.net",
    "gmail.com", "hotmail.fr", "hotmail.com", "outlook.fr", "outlook.com",
    "yahoo.fr", "yahoo.com", "live.fr", "icloud.com", "protonmail.com", "proton.me",
}

COMMON_FR_FIRSTNAMES = {
    "alain", "alexandre", "andre", "anne", "anne-marie", "annie", "antoine", "aurelie",
    "bernard", "brigitte", "bruno", "camille", "catherine", "celine", "chantal", "christian",
    "christiane", "christine", "christophe", "claire", "claude", "corinne", "daniel", "danielle",
    "david", "denis", "didier", "dominique", "elodie", "emmanuel", "eric", "fabien", "fabrice",
    "florence", "francis", "francois", "francoise", "frederic", "gael", "georges", "gerald",
    "gerard", "gilbert", "gilles", "guillaume", "guy", "helene", "henri", "herve", "hugues",
    "isabelle", "jacqueline", "jacques", "jean", "jean-claude", "jean-francois", "jean-louis",
    "jean-luc", "jean-marc", "jean-marie", "jean-michel", "jean-paul", "jean-pierre", "jerome",
    "joel", "julie", "julien", "karine", "laurence", "laurent", "lionel", "louis", "luc",
    "marc", "marcel", "marie", "marie-christine", "marie-claire", "marie-france", "marie-therese",
    "martine", "mathieu", "maurice", "michel", "michele", "monique", "nadine", "nathalie",
    "nicolas", "nicole", "olivier", "pascal", "pascale", "patrice", "patricia", "patrick",
    "paul", "philippe", "pierre", "raymond", "regis", "remi", "rene", "richard", "robert",
    "roger", "roland", "sandrine", "sebastien", "serge", "sophie", "stephane", "stephanie",
    "sylvain", "sylvie", "thierry", "thomas", "valerie", "veronique", "vincent", "virginie",
    "xavier", "yves", "yvette",
}

BAD_NAME_WORDS = {
    "mairie", "commune", "lotissement", "association", "conseil", "municipal", "maison",
    "villa", "pavillon", "terrain", "jardin", "chauffage", "departement", "region",
    "service", "accueil", "secretariat", "urbanisme", "location", "vente", "particulier",
    "impasse", "chemin", "route", "avenue", "boulevard", "place", "allee", "saint", "sainte",
    "cfdt", "cgt", "club", "amicale", "comite", "syndicat",
}

PHONE_RE = re.compile(r"(?:(?:\+33|0033)\s*(?:\(0\)\s*)?[467]|(?<!\d)0[467])(?:[\s.\-]*\d{2}){4}(?!\d)")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]{2,45}@[A-Za-z0-9.\-]{2,50}\.[A-Za-z]{2,8}\b")
RA_CP_RE = re.compile(r"(?<!\d)((?:01|07|26|38|42|69|73|74)\d{3})(?!\d)")

STREET_RE = re.compile(
    r"\b(\d{1,4}\s*(?:bis|ter|[ab])?\s*,?\s+)?"
    r"((?:rue|chemin|route|impasse|all[ée]e|avenue|boulevard|place|mont[ée]e|passage|clos|"
    r"lotissement|hameau|lieu[-\s]dit|quartier|voie|sentier|traverse)\s+"
    r"[A-Za-zÀ-ÿ0-9'’\-\s]{3,48})",
    re.I,
)

CIV_NAME_RE = re.compile(
    r"\b(M\.\s*et\s*Mme|Mme\s*et\s*M\.|Monsieur\s+et\s+Madame|M\.|Mme|Monsieur|Madame)\s+"
    r"([A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,22}(?:\s+[A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,22}){0,2})"
)
LABEL_NAME_RE = re.compile(
    r"(?:Propri[ée]taire|Contact|Pr[ée]sident(?:\(e\))?|Vendeur|Bailleur|Chez)\s*[:\-–]\s*"
    r"([A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,22}(?:\s+[A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,22}){1,2})"
)
PAIR_CAP_RE = re.compile(
    r"\b([A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,20})\s+([A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,22})\b"
)


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c))


def norm_commune_key(s):
    return re.sub(r"[^a-z0-9]+", "", strip_accents(s).lower())


def norm_phone(raw):
    s = re.sub(r"\(\s*0\s*\)", "", str(raw or ""))
    d = re.sub(r"\D+", "", s)
    if d.startswith("0033") and len(d) == 13:
        d = "0" + d[4:]
    elif d.startswith("33") and len(d) == 11:
        d = "0" + d[2:]
    if len(d) != 10 or d[0] != "0" or d[1] not in ("4", "6", "7"):
        return None
    if d in ("0600000000", "0700000000", "0400000000", "0612345678", "0412345678") or re.search(r"(\d)\1{5,}", d):
        return None
    return {
        "digits": d,
        "pretty": " ".join(d[i : i + 2] for i in range(0, 10, 2)),
        "e164": "+33" + d[1:],
        "kind": "mobile" if d[:2] in ("06", "07") else "fixe_04",
    }


class CollectorRA:
    def __init__(self, api_base, db_token, search_key, max_credits=100, dry_run=False):
        base = api_base.rstrip("/")
        if base.endswith("/api/db/query"):
            base = base[: -len("/api/db/query")]
        self.query_url = f"{base}/api/db/query"
        self.db_token = db_token
        self.search_key = search_key
        self.max_credits = min(100, max(1, int(max_credits)))
        self.dry_run = dry_run

        self.http = requests.Session()
        self.http.headers.update({"User-Agent": UA_CHROME, "Accept-Language": "fr-FR,fr;q=0.9"})

        self.mx_cache = {}
        self.sirene_cache = {}
        self.sirene_lock = threading.Lock()
        self.sirene_last_ts = 0.0
        self.ademe_geo_fmt = "lon_lat_colon"

        self.cp_info = {}
        self.commune_info = {}
        self.pmc_cols = set()
        self.jcq_cols = set()
        self.phone_index = {}

    def db_q(self, sql_text, params=None):
        payload = {"sql": sql_text}
        if params is not None:
            payload["params"] = list(params)
        r = self.http.post(
            self.query_url,
            headers={"X-CME-Token": self.db_token, "Content-Type": "application/json", "User-Agent": UA_CHROME},
            json=payload,
            timeout=40,
        )
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "ok":
            raise RuntimeError(f"Erreur SQL api-cme: {data}")
        return data.get("rows", [])

    def bootstrap(self):
        self.pmc_cols = {
            r["column_name"]
            for r in self.db_q(
                "SELECT column_name FROM information_schema.columns WHERE table_schema='06_habitat_b2c' AND table_name='poc_matching_contacts';"
            )
        }
        self.jcq_cols = {
            r["column_name"]
            for r in self.db_q(
                "SELECT column_name FROM information_schema.columns WHERE table_schema='06_habitat_b2c' AND table_name='journal_collecte_quotidienne';"
            )
        }

        comm_rows = self.db_q(
            """
            SELECT
                z.code_dept,
                z.code_postal,
                z.nom_commune,
                COALESCE(z.population, 0) AS pop,
                COALESCE(z.nb_dpe_maisons, 0) AS maisons,
                COALESCE(z.nb_dpe_efg, 0) AS efg,
                COALESCE(r.zone_climatique, CASE WHEN z.code_dept IN ('07','26') THEN 'H2' ELSE 'H1' END) AS zone_clim,
                COALESCE(r.offre_prioritaire, CASE WHEN z.code_dept IN ('07','26') THEN 'SOLAIRE_ET_PAC_H2' ELSE 'PAC_ET_SSC_H1' END) AS offre_prio
            FROM "06_habitat_b2c"."zones_scoring_communes" z
            LEFT JOIN "06_habitat_b2c"."ref_departements_france" r ON r.code_dept = z.code_dept
            WHERE z.code_dept IN ('01','07','26','38','42','69','73','74')
              AND z.code_postal IS NOT NULL;
            """
        )

        by_cp = {}
        for r in comm_rows:
            cp = str(r["code_postal"]).strip()
            cn = str(r["nom_commune"] or "").strip()
            pop = int(r["pop"] or 0)
            maisons = int(r["maisons"] or 0)
            efg = int(r["efg"] or 0)
            ratio_c = (maisons / pop) if pop > 0 else 0.0
            pct_c = round((efg * 100.0 / maisons), 1) if maisons > 0 else 0.0
            is_c_pav = (cp not in EXCLUDED_METRO_CPS) and (pop < 26000) and (ratio_c >= 0.08 or maisons >= 150)

            self.commune_info[(cp, norm_commune_key(cn))] = {
                "nom": cn,
                "pop": pop,
                "maisons": maisons,
                "pct_efg": pct_c,
                "is_pav": is_c_pav,
            }

            agg = by_cp.setdefault(cp, {
                "dept": str(r["code_dept"]).strip(),
                "zone": str(r["zone_clim"] or "H1"),
                "offre": str(r["offre_prio"] or "PAC_ET_SSC_H1"),
                "communes": [],
                "sum_pop": 0,
                "sum_maisons": 0,
                "sum_efg": 0,
                "any_pav_commune": False,
                "max_pop": 0,
            })
            agg["communes"].append((pop, cn, is_c_pav))
            agg["sum_pop"] += pop
            agg["sum_maisons"] += maisons
            agg["sum_efg"] += efg
            agg["max_pop"] = max(agg["max_pop"], pop)
            if is_c_pav:
                agg["any_pav_commune"] = True

        for cp, agg in by_cp.items():
            agg["communes"].sort(reverse=True)
            pav_comms = [c[1] for c in agg["communes"] if c[2]]
            default_comm = pav_comms[0] if pav_comms else (agg["communes"][0][1] if agg["communes"] else "")
            pct_efg = round((agg["sum_efg"] * 100.0 / agg["sum_maisons"]), 1) if agg["sum_maisons"] > 0 else 0.0
            self.cp_info[cp] = {
                "dept": agg["dept"],
                "zone": agg["zone"],
                "offre": agg["offre"],
                "main_commune": default_comm,
                "max_pop": agg["max_pop"],
                "pct_efg": pct_efg,
                "is_pav": (cp not in EXCLUDED_METRO_CPS) and agg["any_pav_commune"],
            }

        for r in self.db_q(
            """
            SELECT telephone_e164, lot_date::text AS lot_date, COALESCE(statut_cible,'') AS st
            FROM "06_habitat_b2c"."poc_matching_contacts"
            WHERE telephone_e164 IS NOT NULL;
            """
        ):
            self.phone_index[str(r["telephone_e164"])] = r

        for fmt_name, g_str in [("lon_lat_colon", "5.25:45.75:2000m"), ("lon_lat_comma", "5.25,45.75,2000m")]:
            try:
                rg = self.http.get(ADEME_URL, params={"size": 1, "geo_distance": g_str}, timeout=6)
                if rg.status_code == 200 and rg.json().get("total", 0) > 0:
                    self.ademe_geo_fmt = fmt_name
                    break
            except Exception:
                pass

        self.ensure_ra_queue_replenished()

    def ensure_ra_queue_replenished(self):
        rem = self.db_q("SELECT COUNT(*) AS nb FROM \"06_habitat_b2c\".\"file_queries_ra_proprio\" WHERE statut = 'PENDING';")
        if int((rem[0]["nb"] if rem else 0) or 0) >= 110:
            return

        communes = self.db_q(
            """
            SELECT code_dept, code_postal, nom_commune
            FROM "06_habitat_b2c"."zones_scoring_communes"
            WHERE code_dept IN ('01','07','26','38','42','69','73','74')
              AND population BETWEEN 1200 AND 18000
              AND (nb_dpe_maisons::float / NULLIF(population, 0)) >= 0.10
            ORDER BY nb_dpe_efg DESC
            LIMIT 320;
            """
        )
        new_q = []
        for idx, c in enumerate(communes):
            cn = str(c["nom_commune"]).strip()
            cp = str(c["code_postal"] or "").strip()
            dp = str(c["code_dept"]).strip()
            if not cn or cp in EXCLUDED_METRO_CPS:
                continue
            q_txt = f'("{cn}" "{cp}") ("@orange.fr" OR "@wanadoo.fr" OR "@free.fr" OR "@gmail.com") ("06" OR "07" OR "04") ("chemin" OR "impasse" OR "route" OR "rue") -gite -hotes'
            new_q.append((6000 + idx, "R5_commune_fai_voirie", dp, q_txt, 0))

        for i in range(0, len(new_q), 80):
            chk = new_q[i : i + 80]
            ph = ", ".join(["(%s,%s,%s,%s,%s)"] * len(chk))
            flat = [x for tup in chk for x in tup]
            self.db_q(
                f"""
                INSERT INTO "06_habitat_b2c"."file_queries_ra_proprio"
                    (ordre_exec, canal, code_dept, query_text, start_offset)
                VALUES {ph}
                ON CONFLICT (query_text, start_offset) DO NOTHING;
                """,
                flat,
            )

    def is_commune_pavillonnaire(self, cp, city_name):
        if cp in EXCLUDED_METRO_CPS:
            return False, 0.0
        c_hit = self.commune_info.get((cp, norm_commune_key(city_name or "")))
        if c_hit is not None:
            return c_hit["is_pav"], c_hit["pct_efg"]
        cp_hit = self.cp_info.get(cp)
        if cp_hit is not None:
            return (cp_hit["max_pop"] < 26000 and cp_hit["is_pav"]), cp_hit["pct_efg"]
        return False, 0.0

    def check_mx(self, email):
        dom = email.split("@")[-1].lower().strip()
        if dom in PERSONAL_EMAIL_DOMAINS:
            return True
        if dom in self.mx_cache:
            return self.mx_cache[dom]
        ok = False
        try:
            ok = len(dns.resolver.resolve(dom, "MX", lifetime=3.5)) > 0
        except Exception:
            ok = False
        self.mx_cache[dom] = ok
        return ok

    def check_sirene_pro(self, query_str, cp):
        key = (strip_accents(query_str).lower().strip(), cp)
        if not key[0] or len(key[0]) < 3:
            return False
        if key in self.sirene_cache:
            return self.sirene_cache[key]

        with self.sirene_lock:
            dt = time.time() - self.sirene_last_ts
            if dt < 0.16:
                time.sleep(0.16 - dt)
            self.sirene_last_ts = time.time()

        is_pro = False
        try:
            r = self.http.get(
                SIRENE_URL,
                params={"q": query_str, "code_postal": cp, "etat_administratif": "A", "per_page": 5},
                timeout=6,
            )
            if r.status_code == 200:
                tokens = [t for t in re.split(r"\W+", key[0]) if len(t) >= 3][:3]
                for ent in r.json().get("results", []):
                    nom_ent = str(ent.get("nom_complet") or ent.get("nom_raison_sociale") or "")
                    adr_s = str((ent.get("siege") or {}).get("adresse") or "")
                    hay = strip_accents(nom_ent + " " + adr_s).lower()
                    if tokens and all(t in hay for t in tokens):
                        is_pro = True
                        break
        except Exception:
            pass

        self.sirene_cache[key] = is_pro
        return is_pro

    def geocode_ban(self, street_txt, cp, commune_hint):
        q = f"{street_txt} {cp}".strip() if street_txt else f"{cp} {commune_hint}".strip()
        try:
            r = self.http.get(BAN_URL, params={"q": q, "postcode": cp, "limit": 1}, timeout=6)
            feats = (r.json().get("features") or []) if r.status_code == 200 else []
            if not feats and street_txt and commune_hint:
                r2 = self.http.get(BAN_URL, params={"q": f"{street_txt} {commune_hint}", "limit": 1}, timeout=6)
                feats = (r2.json().get("features") or []) if r2.status_code == 200 else []
            if feats:
                f = feats[0]
                p = f.get("properties") or {}
                coords = (f.get("geometry") or {}).get("coordinates") or [None, None]
                res_cp = str(p.get("postcode") or "")
                score = float(p.get("score") or 0.0)
                if res_cp[:2] in RA_SET and score >= (0.56 if street_txt else 0.75):
                    return {
                        "id_ban": str(p.get("id") or ""),
                        "label": str(p.get("label") or ""),
                        "city": str(p.get("city") or ""),
                        "postcode": res_cp,
                        "type": str(p.get("type") or ""),
                        "lon": coords[0],
                        "lat": coords[1],
                    }
        except Exception:
            pass
        return None

    def check_ademe_maison(self, ban_info):
        if not ban_info:
            return {"mode": "pas_de_dpe", "dpe": "", "chauff": "", "surf": None}
        b_id = ban_info.get("id_ban") or ""
        b_type = ban_info.get("type") or ""
        sel = "identifiant_ban,type_batiment,etiquette_dpe,surface_habitable_logement,type_energie_principale_chauffage"

        if b_id and b_type == "housenumber":
            try:
                r = self.http.get(ADEME_URL, params={"size": 10, "select": sel, "qs": f'identifiant_ban:"{b_id}"'}, timeout=6)
                if r.status_code == 200:
                    res = r.json().get("results") or []
                    if res:
                        types = {str(x.get("type_batiment") or "").lower() for x in res}
                        if "appartement" in types or "immeuble" in types:
                            return {"mode": "collectif_exclu", "dpe": "", "chauff": "", "surf": None}
                        m = res[0]
                        sf = m.get("surface_habitable_logement")
                        return {
                            "mode": "exact_ban",
                            "dpe": str(m.get("etiquette_dpe") or ""),
                            "chauff": str(m.get("type_energie_principale_chauffage") or "?")[:36],
                            "surf": int(round(float(sf))) if isinstance(sf, (int, float)) and sf > 15 else None,
                        }
            except Exception:
                pass

        lon, lat = ban_info.get("lon"), ban_info.get("lat")
        if lon is not None and lat is not None and b_type in ("housenumber", "street", "locality"):
            g_val = f"{lon}:{lat}:80m" if self.ademe_geo_fmt == "lon_lat_colon" else f"{lon},{lat},80m"
            try:
                r = self.http.get(ADEME_URL, params={"size": 8, "select": sel, "geo_distance": g_val}, timeout=6)
                if r.status_code == 200:
                    res = r.json().get("results") or []
                    if res:
                        nb_app = sum(1 for x in res if str(x.get("type_batiment") or "").lower() in ("appartement", "immeuble"))
                        maisons = [x for x in res if str(x.get("type_batiment") or "").lower() == "maison"]
                        if nb_app > 0 and not maisons:
                            return {"mode": "collectif_exclu", "dpe": "", "chauff": "", "surf": None}
                        if maisons:
                            m = maisons[0]
                            sf = m.get("surface_habitable_logement")
                            return {
                                "mode": "rayon_120m",
                                "dpe": str(m.get("etiquette_dpe") or ""),
                                "chauff": str(m.get("type_energie_principale_chauffage") or "?")[:36],
                                "surf": int(round(float(sf))) if isinstance(sf, (int, float)) and sf > 15 else None,
                            }
            except Exception:
                pass

        return {"mode": "pas_de_dpe", "dpe": "", "chauff": "", "surf": None}

    def extract_name(self, blk_text, email_str, street_str, commune_name):
        m_civ = CIV_NAME_RE.search(blk_text)
        if m_civ:
            words = [strip_accents(w).lower() for w in re.split(r"\W+", m_civ.group(2)) if w]
            if words and not any(w in BAD_NAME_WORDS for w in words):
                return f"{m_civ.group(1).strip()} {m_civ.group(2).strip()}"[:60], " ".join(m_civ.group(2).split()[:2])

        m_lbl = LABEL_NAME_RE.search(blk_text)
        if m_lbl:
            raw_n = m_lbl.group(1).strip()
            words = [strip_accents(w).lower() for w in re.split(r"\W+", raw_n) if w]
            if words and not any(w in BAD_NAME_WORDS for w in words):
                return raw_n[:60], raw_n

        cleaned_for_pair = blk_text
        if street_str:
            cleaned_for_pair = cleaned_for_pair.replace(street_str, " ")
        if commune_name:
            cleaned_for_pair = re.sub(re.escape(commune_name), " ", cleaned_for_pair, flags=re.I)
        for m_p in PAIR_CAP_RE.finditer(cleaned_for_pair):
            w1, w2 = m_p.group(1), m_p.group(2)
            n1, n2 = strip_accents(w1).lower(), strip_accents(w2).lower()
            if n1 in BAD_NAME_WORDS or n2 in BAD_NAME_WORDS:
                continue
            if n1 in COMMON_FR_FIRSTNAMES and len(n2) >= 2:
                return f"{w1} {w2.upper()}"[:60], f"{w1} {w2}"
            if n2 in COMMON_FR_FIRSTNAMES and w1.isupper() and len(n1) >= 2:
                return f"{w2} {w1.upper()}"[:60], f"{w2} {w1}"

        if email_str and "@" in email_str:
            loc, dom = email_str.split("@", 1)
            if dom.lower() in PERSONAL_EMAIL_DOMAINS:
                loc_clean = re.sub(r"\d+$", "", loc).strip("._-")
                if "." in loc_clean:
                    p1, p2 = loc_clean.split(".", 1)
                    p2 = re.sub(r"\d+", "", p2.split(".")[0])
                    p1 = re.sub(r"\d+", "", p1)
                    w_chk = [strip_accents(x).lower() for x in (p1, p2)]
                    if len(p1) >= 2 and len(p2) >= 2 and all(x.replace("-", "").isalpha() for x in (p1, p2)):
                        if not any(w in BAD_NAME_WORDS for w in w_chk):
                            first = "-".join(s.capitalize() for s in p1.split("-"))
                            return f"{first} {p2.upper()}", f"{first} {p2}"
                elif "-" in loc_clean:
                    p1, p2 = loc_clean.split("-", 1)
                    if len(p1) == 1 and len(p2) >= 3 and p1.isalpha() and p2.isalpha():
                        if strip_accents(p2).lower() not in BAD_NAME_WORDS:
                            return f"{p1.upper()}. {p2.upper()}", p2
        return "", ""

    def fetch_blocks(self, url, serp_title="", serp_snippet=""):
        u_low = url.lower()
        if any(dom in u_low for dom in SKIP_DOMAINS):
            return []
        if TOURISM_PAGE_TITLE_RE.search(serp_title or "") or TOURISM_EMAIL_RE.search(urlparse(u_low).netloc):
            return []

        blocks = []
        if serp_snippet and PHONE_RE.search(serp_snippet):
            blocks.append(f"{serp_title} | {serp_snippet}")

        try:
            r = self.http.get(url, timeout=7, stream=True)
            if r.status_code >= 400:
                return blocks
            ctype = (r.headers.get("Content-Type") or "").lower()
            buf = bytearray()
            for chunk in r.iter_content(chunk_size=32768):
                buf.extend(chunk)
                if len(buf) > 2_600_000:
                    break
            raw_bytes = bytes(buf)
        except Exception:
            return blocks

        head_bytes = raw_bytes.lstrip()[:8]
        row_candidates = []
        full_text = ""

        if head_bytes.startswith(b"%PDF-"):
            try:
                reader = pypdf.PdfReader(io.BytesIO(raw_bytes), strict=False)
                lines_all = []
                for pg in reader.pages[:15]:
                    t = pg.extract_text() or ""
                    if t:
                        lines_all.extend(ln.strip() for ln in t.splitlines() if ln.strip())
                full_text = "\n".join(lines_all)
                for idx_l, ln in enumerate(lines_all):
                    if PHONE_RE.search(ln):
                        row_candidates.append(" | ".join(lines_all[max(0, idx_l - 1) : min(len(lines_all), idx_l + 2)])[:480])
            except Exception:
                return blocks
        elif ("html" in ctype or "text" in ctype or not ctype) and not head_bytes.startswith(b"\x89PNG"):
            html_str = raw_bytes.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html_str, "html.parser")
            if soup.title and soup.title.string and TOURISM_PAGE_TITLE_RE.search(soup.title.string):
                return []
            for tag in soup(["script", "style", "noscript", "nav", "footer", "svg"]):
                tag.decompose()
            full_text = soup.get_text("\n", strip=True)
            for elem in soup.find_all(["tr", "li", "p"]):
                txt_el = " ".join(elem.get_text(" ", strip=True).split())
                if 22 <= len(txt_el) <= 520 and PHONE_RE.search(txt_el):
                    row_candidates.append(txt_el)
        else:
            return blocks

        doc_default_cp = ""
        all_cps = [c for c in RA_CP_RE.findall(full_text[:25000]) if c in self.cp_info and self.cp_info[c]["is_pav"]]
        if all_cps:
            freq = {}
            for c in all_cps:
                freq[c] = freq.get(c, 0) + 1
            top_c, top_n = max(freq.items(), key=lambda kv: kv[1])
            if len(freq) == 1 or top_n >= max(3, int(0.72 * len(all_cps))):
                doc_default_cp = top_c

        for rc in row_candidates:
            if doc_default_cp and not RA_CP_RE.search(rc) and (STREET_RE.search(rc) or CIV_NAME_RE.search(rc)):
                blocks.append(f"{rc} [CP_DOC:{doc_default_cp}]")
            else:
                blocks.append(rc)

        clean_flat = re.sub(r"\s+", " ", full_text)
        for m_ph in PHONE_RE.finditer(clean_flat):
            win = clean_flat[max(0, m_ph.start() - 180) : min(len(clean_flat), m_ph.end() + 180)].strip()
            if doc_default_cp and not RA_CP_RE.search(win) and STREET_RE.search(win):
                win = f"{win} [CP_DOC:{doc_default_cp}]"
            blocks.append(win)

        return blocks

    def count_today_and_buffer(self, today_str):
        rows = self.db_q(
            """
            SELECT
                COUNT(*) FILTER (WHERE lot_date = %s::date) AS lot_jour,
                COUNT(*) FILTER (WHERE lot_date IS NULL) AS tampon_ra
            FROM "06_habitat_b2c"."poc_matching_contacts"
            WHERE code_dept IN ('01','07','26','38','42','69','73','74')
              AND statut_cible = 'PARTICULIER_PUR'
              AND source_matching LIKE 'piste_b_%%'
              AND telephone_e164 IS NOT NULL;
            """,
            [today_str],
        )
        r = rows[0] if rows else {}
        return int(r.get("lot_jour") or 0), int(r.get("tampon_ra") or 0)

    def save_owner(self, owner):
        tel_e164 = owner["telephone_e164"]
        if tel_e164 in self.phone_index:
            return False

        insert_map = {
            "id_ban": owner["unique_ban_key"],
            "zone_climatique": owner["zone_climatique"],
            "offre_prioritaire": owner["offre_prioritaire"],
            "statut_cible": "PARTICULIER_PUR",
            "code_dept": owner["code_dept"],
            "code_postal": owner["code_postal"],
            "nom_trouve": owner["nom_trouve"],
            "adresse_complete": owner["adresse_complete"],
            "telephone_brut": owner["telephone_brut"],
            "telephone_e164": tel_e164,
            "type_telephone": owner["type_telephone"],
            "telephones_secondaires": owner["telephones_secondaires"],
            "email_trouve": owner["email_trouve"] or None,
            "email_mx_valide": bool(owner["email_trouve"]) if owner["email_trouve"] else None,
            "emails_secondaires": owner["emails_secondaires"],
            "score_confiance": owner["score_confiance"],
            "source_matching": f"piste_b_v12_ra:{owner['canal']}",
            "notes_audit": owner["notes_audit"],
        }
        use_cols = [k for k in insert_map.keys() if k in self.pmc_cols]
        self.db_q(
            f'INSERT INTO "06_habitat_b2c"."poc_matching_contacts" ({", ".join(chr(34)+c+chr(34) for c in use_cols)}) VALUES ({", ".join(["%s"]*len(use_cols))});',
            [insert_map[c] for c in use_cols],
        )
        self.phone_index[tel_e164] = {"lot_date": None, "st": "PARTICULIER_PUR"}
        return True

    def allocate_daily_lot_and_log(self, today_str, credits_used, t_start):
        lot_now, _ = self.count_today_and_buffer(today_str)
        need = max(0, TARGET_DAILY_LOT - lot_now)

        if need > 0:
            buf_rows = self.db_q(
                """
                SELECT telephone_e164, code_dept
                FROM "06_habitat_b2c"."poc_matching_contacts"
                WHERE lot_date IS NULL
                  AND code_dept IN ('01','07','26','38','42','69','73','74')
                  AND statut_cible = 'PARTICULIER_PUR'
                  AND source_matching LIKE 'piste_b_%%'
                  AND telephone_e164 IS NOT NULL
                ORDER BY
                  CASE WHEN nom_trouve NOT LIKE 'Propriétaire —%%' THEN 0 ELSE 1 END,
                  CASE WHEN type_telephone = 'mobile' THEN 0 ELSE 1 END,
                  score_confiance DESC;
                """
            )
            by_d = {d: [] for d in RA_DEPTS}
            for r in buf_rows:
                d = str(r.get("code_dept") or "")
                if d in by_d:
                    by_d[d].append(str(r["telephone_e164"]))

            chosen = []
            while len(chosen) < need and any(by_d.values()):
                for d in RA_DEPTS:
                    if by_d[d] and len(chosen) < need:
                        chosen.append(by_d[d].pop(0))

            if chosen:
                ph = ", ".join(["%s"] * len(chosen))
                self.db_q(
                    f'UPDATE "06_habitat_b2c"."poc_matching_contacts" SET lot_date = %s::date WHERE telephone_e164 IN ({ph}) AND lot_date IS NULL;',
                    [today_str] + chosen,
                )

        st_rows = self.db_q(
            """
            SELECT
                COUNT(*) AS total_jour,
                COUNT(*) FILTER (WHERE type_telephone = 'mobile') AS nb_mobiles,
                COUNT(*) FILTER (WHERE email_trouve IS NOT NULL AND email_trouve <> '') AS nb_emails,
                COUNT(*) FILTER (WHERE notes_audit ~ 'DPE [EFG]') AS nb_dpe_efg,
                COUNT(DISTINCT code_dept) AS nb_depts
            FROM "06_habitat_b2c"."poc_matching_contacts"
            WHERE lot_date = %s::date
              AND statut_cible = 'PARTICULIER_PUR'
              AND source_matching LIKE 'piste_b_%%';
            """,
            [today_str],
        )
        st = st_rows[0] if st_rows else {}

        src_rows = self.db_q(
            """
            SELECT SPLIT_PART(source_matching, ':', 2) AS canal, COUNT(*) AS nb
            FROM "06_habitat_b2c"."poc_matching_contacts"
            WHERE lot_date = %s::date
              AND statut_cible = 'PARTICULIER_PUR'
              AND source_matching LIKE 'piste_b_%%'
            GROUP BY 1 ORDER BY 2 DESC;
            """,
            [today_str],
        )
        _, tampon_after = self.count_today_and_buffer(today_str)
        rem_q = self.db_q("SELECT COUNT(*) AS nb FROM \"06_habitat_b2c\".\"file_queries_ra_proprio\" WHERE statut = 'PENDING';")
        restant_web = int((rem_q[0]["nb"] if rem_q else 0) or 0)
        rep_str = ", ".join(f"{r['canal'] or 'RA'}:{r['nb']}" for r in src_rows) + f" | DeptsRA:{st.get('nb_depts', 0)} | TamponRA:{tampon_after}"
        duree = round(time.time() - t_start, 1)

        if not self.dry_run and "run_date" in self.jcq_cols:
            self.db_q(
                """
                INSERT INTO "06_habitat_b2c"."journal_collecte_quotidienne" (
                    run_date, total_jour, nb_mobiles, nb_emails, nb_dpe_efg,
                    credits_searchapi, repartition_sources, restant_web_queries,
                    restant_cp_maps, duree_sec, updated_at
                ) VALUES (%s::date, %s, %s, %s, %s, %s, %s, %s, 0, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (run_date) DO UPDATE SET
                    total_jour = EXCLUDED.total_jour,
                    nb_mobiles = EXCLUDED.nb_mobiles,
                    nb_emails = EXCLUDED.nb_emails,
                    nb_dpe_efg = EXCLUDED.nb_dpe_efg,
                    credits_searchapi = COALESCE("06_habitat_b2c"."journal_collecte_quotidienne".credits_searchapi, 0) + EXCLUDED.credits_searchapi,
                    repartition_sources = EXCLUDED.repartition_sources,
                    restant_web_queries = EXCLUDED.restant_web_queries,
                    duree_sec = EXCLUDED.duree_sec,
                    updated_at = CURRENT_TIMESTAMP;
                """,
                [
                    today_str,
                    int(st.get("total_jour") or 0),
                    int(st.get("nb_mobiles") or 0),
                    int(st.get("nb_emails") or 0),
                    int(st.get("nb_dpe_efg") or 0),
                    credits_used,
                    rep_str[:240],
                    restant_web,
                    duree,
                ],
            )

        print(
            f"\n=== FIN COLLECTE V12-RA ({today_str}) : Lot_Jour={st.get('total_jour', 0)}/{TARGET_DAILY_LOT} | "
            f"Mobiles={st.get('nb_mobiles', 0)} | Emails={st.get('nb_emails', 0)} | DPE_EFG={st.get('nb_dpe_efg', 0)} | "
            f"Tampon_RA={tampon_after} | Credits={credits_used}/{self.max_credits} | File_Restante={restant_web} | {duree}s ==="
        )

    def run(self):
        t_start = time.time()
        today_str = datetime.datetime.now(PARIS_TZ).strftime("%Y-%m-%d")
        self.bootstrap()

        spent_rows = self.db_q(
            'SELECT COALESCE(credits_searchapi, 0) AS cr FROM "06_habitat_b2c"."journal_collecte_quotidienne" WHERE run_date = %s::date;',
            [today_str],
        )
        already_spent = int((spent_rows[0]["cr"] if spent_rows else 0) or 0)
        if not self.dry_run and already_spent >= self.max_credits:
            print(f"[SKIP_PLAFOND_QUOTIDIEN] {already_spent}/{self.max_credits} credits deja consommes le {today_str}.")
            self.allocate_daily_lot_and_log(today_str, 0, t_start)
            return
        if not self.dry_run:
            self.max_credits = max(1, self.max_credits - already_spent)

        lot_init, buf_init = self.count_today_and_buffer(today_str)
        pending = self.db_q(
            """
            SELECT id, canal, code_dept, query_text, start_offset
            FROM "06_habitat_b2c"."file_queries_ra_proprio"
            WHERE statut = 'PENDING'
            ORDER BY ordre_exec ASC, id ASC
            LIMIT %s;
            """,
            [self.max_credits + 20],
        )
        print(
            f"[INIT V12-RA] Date={today_str} | CP_RA={len(self.cp_info)} (pav={sum(1 for v in self.cp_info.values() if v['is_pav'])}) | "
            f"Communes_RA={len(self.commune_info)} | Lot_Actuel={lot_init} | Tampon_RA={buf_init} | "
            f"Requetes_pretes={len(pending)} | Max_Credits={self.max_credits} | DryRun={self.dry_run}"
        )

        if self.dry_run:
            for q in pending[:5]:
                print(f"  [DRY-RUN APERCU] [{q['code_dept']}|{q['canal']}] {q['query_text']}")
            return

        credits_used = 0
        new_owners_total = 0
        visited_urls = set()
        q_idx = 0

        while q_idx < len(pending) and credits_used < self.max_credits:
            if (time.time() - t_start) > SOFT_RUNTIME_LIMIT_SEC:
                print("  [STOP TEMPS] Garde-fou duree atteint, allocation immediate du lot.")
                break
            if (lot_init + buf_init + new_owners_total) >= (TARGET_DAILY_LOT + BUFFER_COMFORT_STOP):
                print("  [STOP CONFORT] Lot 100 + reserve 80 atteints avant plafond credits.")
                break

            q_item = pending[q_idx]
            q_idx += 1
            q_id = q_item["id"]
            canal = str(q_item["canal"])
            q_txt = str(q_item["query_text"])
            start_off = int(q_item.get("start_offset") or 0)

            params_sa = {"engine": "google", "q": q_txt, "gl": "fr", "hl": "fr", "num": 20, "api_key": self.search_key}
            if start_off > 0:
                params_sa["start"] = start_off

            try:
                r_sa = self.http.get(SEARCHAPI_URL, params=params_sa, timeout=25)
                credits_used += 1
                if r_sa.status_code != 200:
                    continue
                org = r_sa.json().get("organic_results") or []
            except Exception as e:
                print(f"  [!] SearchAPI err: {e}")
                continue

            todo_urls = []
            for it in org:
                lnk = str(it.get("link") or "").strip()
                tit = str(it.get("title") or "").strip()
                snp = str(it.get("snippet") or "").strip()
                if not lnk:
                    continue
                if lnk in visited_urls:
                    if snp and PHONE_RE.search(snp) and not any(d in lnk.lower() for d in SKIP_DOMAINS):
                        todo_urls.append((lnk, tit, snp, True))
                    continue
                visited_urls.add(lnk)
                todo_urls.append((lnk, tit, snp, False))

            def _fetch_one(u_tup):
                lnk, tit, snp, snp_only = u_tup
                if snp_only:
                    return lnk, ([] if TOURISM_PAGE_TITLE_RE.search(tit) else [f"{tit} | {snp}"])
                return lnk, self.fetch_blocks(lnk, tit, snp)

            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
                pages_blocks = list(ex.map(_fetch_one, todo_urls[:15]))

            q_retained = 0
            for lnk, blocks in pages_blocks:
                for blk in blocks:
                    raw_phs = PHONE_RE.findall(blk)
                    if not raw_phs:
                        continue
                    if TOURISM_BLOCK_RE.search(blk) or PRO_OR_INST_BLOCK_RE.search(blk) or COLLECTIF_RE.search(blk):
                        continue

                    cps = [c for c in RA_CP_RE.findall(blk) if c in self.cp_info]
                    if not cps:
                        continue
                    cp = cps[0]
                    if cp in EXCLUDED_METRO_CPS:
                        continue
                    c_meta = self.cp_info[cp]

                    parsed_phs = []
                    seen_d = set()
                    for rp in raw_phs:
                        np = norm_phone(rp)
                        if np and np["digits"] not in seen_d:
                            seen_d.add(np["digits"])
                            parsed_phs.append(np)
                    if not parsed_phs:
                        continue
                    parsed_phs.sort(key=lambda x: 0 if x["kind"] == "mobile" else 1)
                    main_ph = parsed_phs[0]
                    if main_ph["e164"] in self.phone_index:
                        continue

                    valid_mails = []
                    bad_org_mail = False
                    for em in EMAIL_RE.findall(blk):
                        em_l = em.lower().strip(".")
                        if TOURISM_EMAIL_RE.search(em_l) or ASSO_OR_ORG_EMAIL_RE.search(em_l):
                            bad_org_mail = True
                            break
                        if INST_EMAIL_DOMAIN_RE.search(em_l.split("@")[-1]):
                            continue
                        if self.check_mx(em_l) and em_l not in valid_mails:
                            valid_mails.append(em_l)
                    if bad_org_mail:
                        continue
                    valid_mails.sort(key=lambda e: 0 if e.split("@")[-1] in PERSONAL_EMAIL_DOMAINS else 1)
                    prim_mail = valid_mails[0] if valid_mails else ""

                    blk_clean = re.sub(r"\[CP_DOC:\d{5}\]", "", blk).strip()
                    m_st = STREET_RE.search(blk_clean)
                    street_str = ""
                    if m_st:
                        street_str = re.sub(r"\s+", " ", ((m_st.group(1) or "") + m_st.group(2)).strip(" ,.-"))[:70]

                    disp_name, sirene_name_q = self.extract_name(blk_clean, prim_mail, street_str, c_meta["main_commune"])
                    if disp_name and ASSO_OR_ORG_EMAIL_RE.search(disp_name):
                        continue

                    has_res_kw = bool(re.search(r"\b(maison|villa|pavillon|lotissement|ferme|propri[ée]taire|habitant)\b", blk_clean, re.I))
                    if not street_str and not (disp_name and has_res_kw and c_meta["is_pav"] and c_meta["max_pop"] < 15000):
                        continue

                    ban = self.geocode_ban(street_str, cp, c_meta["main_commune"])
                    if street_str and not ban:
                        continue
                    if ban and ban["postcode"] in self.cp_info:
                        cp = ban["postcode"]
                        c_meta = self.cp_info[cp]
                    if cp in EXCLUDED_METRO_CPS:
                        continue

                    commune_final = (ban["city"] if ban and ban["city"] else c_meta["main_commune"]) or "Rhône-Alpes"
                    is_comm_pav, comm_pct_efg = self.is_commune_pavillonnaire(cp, commune_final)
                    pct_efg_final = comm_pct_efg if comm_pct_efg > 0 else c_meta["pct_efg"]

                    ademe = self.check_ademe_maison(ban)
                    if ademe["mode"] == "collectif_exclu":
                        continue
                    if not is_comm_pav and ademe["mode"] != "exact_ban":
                        continue

                    if street_str and self.check_sirene_pro(street_str, cp):
                        continue
                    if sirene_name_q and self.check_sirene_pro(sirene_name_q, cp):
                        continue

                    nom_final = disp_name or f"Propriétaire — {commune_final}"
                    addr_final = ban["label"] if ban else f"{cp} {commune_final}"
                    real_ban = ban["id_ban"] if ban else ""

                    score = 45.0
                    if main_ph["kind"] == "mobile":
                        score += 15.0
                    if prim_mail:
                        score += 15.0
                    if disp_name:
                        score += 12.0
                    if ban and ban["type"] == "housenumber":
                        score += 8.0
                    if ademe["dpe"] in ("E", "F", "G"):
                        score += 5.0

                    if ademe["dpe"]:
                        sf_s = f"{ademe['surf']}m2" if ademe["surf"] else "?m2"
                        ademe_str = f"ADEME=[{ademe['mode']}] DPE {ademe['dpe']} | {ademe['chauff'] or '?'} | {sf_s}"
                    else:
                        ademe_str = "ADEME=pas_de_dpe"

                    notes_audit = f"BAN={real_ban or 'NA'} | {ademe_str} | {commune_final} ({pct_efg_final}%) | {lnk[:220]}"

                    saved = self.save_owner({
                        "unique_ban_key": f"{real_ban or ('RA_' + cp)}#{main_ph['digits'][-6:]}",
                        "canal": canal,
                        "zone_climatique": c_meta["zone"],
                        "offre_prioritaire": c_meta["offre"],
                        "code_dept": c_meta["dept"],
                        "code_postal": cp,
                        "nom_trouve": nom_final,
                        "adresse_complete": addr_final,
                        "telephone_brut": main_ph["pretty"],
                        "telephone_e164": main_ph["e164"],
                        "type_telephone": main_ph["kind"],
                        "telephones_secondaires": " / ".join(p["pretty"] for p in parsed_phs[1:3]),
                        "email_trouve": prim_mail,
                        "emails_secondaires": " / ".join(valid_mails[1:3]),
                        "score_confiance": round(score, 1),
                        "notes_audit": notes_audit,
                    })
                    if saved:
                        q_retained += 1
                        new_owners_total += 1

            if q_id > 0:
                self.db_q(
                    "UPDATE \"06_habitat_b2c\".\"file_queries_ra_proprio\" SET statut='DONE', nb_retenus=%s, tested_at=CURRENT_TIMESTAMP WHERE id=%s;",
                    [q_retained, q_id],
                )

            if start_off == 0 and q_retained >= 2:
                self.db_q(
                    """
                    INSERT INTO "06_habitat_b2c"."file_queries_ra_proprio"
                        (ordre_exec, canal, code_dept, query_text, start_offset)
                    VALUES (1, %s, %s, %s, 20)
                    ON CONFLICT (query_text, start_offset) DO NOTHING;
                    """,
                    [canal, str(q_item["code_dept"]), q_txt],
                )
                pending.insert(q_idx, {
                    "id": -1,
                    "canal": canal,
                    "code_dept": q_item["code_dept"],
                    "query_text": q_txt,
                    "start_offset": 20,
                })

            if credits_used % 10 == 0 or credits_used == self.max_credits:
                print(f"  [{credits_used:3d}/{self.max_credits} cr] +{new_owners_total} nouveaux proprietaires RA qualifies en session")

        self.allocate_daily_lot_and_log(today_str, credits_used, t_start)


def main():
    parser = argparse.ArgumentParser(description="Collecteur B2C v12-RA (Rhone-Alpes Proprietaires Maisons)")
    parser.add_argument("--max-credits", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args, _ = parser.parse_known_args()

    api_url = (os.environ.get("CME_DB_API_URL") or "https://api-cme.comprendre-mon-energie.fr").strip()
    db_tok = (os.environ.get("CME_DB_API_TOKEN") or "").strip()
    sa_key = (os.environ.get("SEARCH_API_KEY") or os.environ.get("SEARCHAPI_API_KEY") or "").strip()

    max_cr = args.max_credits if args.max_credits is not None else int(os.environ.get("CME_RA_MAX_CREDITS") or DEFAULT_MAX_CREDITS)
    max_cr = min(100, max(1, max_cr))

    if not db_tok:
        raise SystemExit("CME_DB_API_TOKEN manquant.")
    if not sa_key and not args.dry_run:
        raise SystemExit("SEARCH_API_KEY manquant.")

    col = CollectorRA(api_base=api_url, db_token=db_tok, search_key=sa_key, max_credits=max_cr, dry_run=args.dry_run)
    col.run()


if __name__ == "__main__":
    main()
