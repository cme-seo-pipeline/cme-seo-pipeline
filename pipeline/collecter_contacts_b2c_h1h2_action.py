#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CME Habitat B2C — Prototype R&D v14.2-H1H2-Lab (Couverture Nationale Zones H1 + H2 : 83 departements)
Mode Strict :
  - LECTURE SEULE (SELECT uniquement) sur "06_habitat_b2c" (referentiel communes + anti-doublon RA)
  - ECRITURE ISOLEE sur "06_habitat_b2c_ra" (lie au classeur CME_Habitat_B2C_Full_H1_H2)
  - Qualification parallele async (Semaphore 8) + Benchmark complet (Open Source 83 depts + 100 credits SearchAPI)
"""

import argparse
import asyncio
import base64
import csv
import datetime
import html
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

for _pkg, _mod in [
    ("curl_cffi>=0.7.0", "curl_cffi"),
    ("PyMuPDF>=1.24.0", "pymupdf"),
    ("selectolax>=0.3.21", "selectolax"),
    ("orjson>=3.10.0", "orjson"),
    ("dnspython>=2.6.0", "dns"),
]:
    try:
        __import__(_mod)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", _pkg])

import dns.asyncresolver
import orjson
import pymupdf
from selectolax.lexbor import LexborHTMLParser
from curl_cffi.requests import AsyncSession

PARIS_TZ = ZoneInfo("Europe/Paris")
TARGET_SCHEMA = "06_habitat_b2c_ra"
READONLY_SCHEMA = "06_habitat_b2c"

TARGET_DAILY_LOT = 100
MAX_118000_CANDIDATES_PER_RUN = 340

SEARCHAPI_URL = "https://www.searchapi.io/api/v1/search"
BAN_URL = "https://api-adresse.data.gouv.fr/search/"
ADEME_URL = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe03existant/lines"
DPE_HIST_URL = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe-france/lines"
BDNB_BASE_URL = "https://api.bdnb.io/v1/bdnb/donnees"
GEODVF_BASE_URL = "https://files.data.gouv.fr/geo-dvf/latest/csv"
SIRENE_URL = "https://recherche-entreprises.api.gouv.fr/search"
ARCEP_DATASET_API = "https://www.data.gouv.fr/api/1/datasets/ressources-en-numerotation-telephonique/"

RA_8_DEPTS = {"01", "07", "26", "38", "42", "69", "73", "74"}
EXCLUDED_DENSE_DEPTS = {"75", "92", "93", "94"}
ALSACE_MOSELLE_NO_DVF = {"57", "67", "68"}

# Grandes metropoles / prefectures denses H1+H2 exclues d'office (en plus du filtre dynamique pop >= 20000)
EXCLUDED_URBAN_CPS = {
    "01000", "06000", "10000", "14000", "17000", "18000", "21000", "25000", "26000", "29000", "29200",
    "31000", "31100", "31200", "31300", "31400", "31500",
    "33000", "33100", "33200", "33300", "33800",
    "35000", "35200", "35700", "37000", "37100", "37200",
    "38000", "38100", "42000", "42100", "44000", "44100", "44200", "44300",
    "45000", "45100", "49000", "49100", "51100", "54000", "57000",
    "59000", "59100", "59140", "59200", "59800",
    "63000", "63100", "64000", "67000", "67100", "67200", "68100", "68200",
    "69001", "69002", "69003", "69004", "69005", "69006", "69007", "69008", "69009",
    "69100", "69120", "69150", "69200", "69300", "69600", "69800",
    "72000", "73000", "74000", "76000", "76100", "76600", "80000", "86000", "87000", "87100",
}

ARCEP_RESIDENTIAL_MNEMOS = {
    "FRTE": "Orange", "SFR0": "SFR", "UPCF": "SFR-Numericable", "NCUM": "SFR-Numericable",
    "9TEL": "SFR", "NEUF": "SFR", "COMP": "SFR", "SRRR": "SFR",
    "BOUY": "Bouygues Telecom", "B3G0": "Bouygues Telecom",
    "FREE": "Free", "FMOB": "Free Mobile", "FRE2": "Free",
    "EITE": "EI Telecom", "NRJM": "EI Telecom", "AUCH": "EI Telecom", "CICM": "EI Telecom",
    "CORI": "Coriolis", "LPST": "La Poste Mobile", "AFON": "Afone-Reglo",
    "PRIX": "Prixtel", "LEBA": "Lebara", "LYCA": "Lycamobile", "SYMA": "Syma Mobile",
}

ARCEP_B2B_VOIP_MNEMOS = {
    "OVH0", "OVHT", "ONOF", "RING", "AIRC", "KEYY", "SEWA", "COLT", "VOXB", "BAND",
    "TWIL", "KAVK", "AXIA", "OPEN", "UNYC", "DSTN", "LINK", "JAGU", "CELE", "ADIS",
    "ALTI", "OBSF", "EQNT", "VERI", "BTFR", "PLIV", "VONA", "NEXM", "SINH", "DIDW",
    "WAZO", "NERI", "PROX", "TRAT", "3CX0",
}

B2B_VOIP_CARRIER_KEYWORDS = (
    "ovh", "keyyo", "ringover", "aircall", "sewan", "colt", "voxbone", "bandwidth",
    "twilio", "onoff", "kavkom", "axialys", "transatel", "unyc", "openip", "dstny",
    "3cx", "avaya", "verizon", "bt france", "equant", "altitude", "celeste", "jaguar",
    "linkt", "adista", "nerim", "wazo", "didww", "plivo", "vonage", "nexmo", "infobip", "sinch",
)

SKIP_DOMAINS = (
    "airbnb.", "abritel.", "booking.com", "gites-de-france.", "gites.fr", "clevacances.",
    "cybevasion.", "chambres-hotes.fr", "grandsgites.com", "amivac.", "mediavacances.",
    "toploc.", "tripadvisor.", "expedia.", "accueil-paysan.", "bienvenue-a-la-ferme.",
    "leboncoin.fr", "seloger.com", "bienici.com", "logic-immo.", "orpi.com", "century21.fr",
    "iadfrance.fr", "safti.fr", "capifrance.fr", "foncia.com", "nexity.com", "laforet.com",
    "guy-hoquet.com", "stephaneplazaimmobilier.", "era-immobilier.", "efficity.com",
    "pagesjaunes.fr", "118712.fr", "118000.fr", "mappy.com", "societe.com", "pappers.fr",
    "verif.com", "annuaire-entreprises.data.gouv.fr", "manageo.fr", "infogreffe.fr",
    "net1901.org", "assoce.fr", "helloasso.com", "journal-officiel.gouv.fr",
    "huiles-et-olives.fr", "cbd07.fr", "cbddrome.com", "ffsb.", "ffpjp.",
    "youtube.com", "linkedin.com", "facebook.com", "instagram.com", "tiktok.com", "pinterest.",
    "legifrance.gouv.fr", "service-public.fr", "data.gouv.fr", "wikipedia.org",
)

URL_VETO_RE = re.compile(
    r"(google\.com/goto|producloire|cbd\d+|bouliste|petanque|twirling|"
    r"(?:^|[/\-_.])(commerces?|entreprises?|artisans?|professionnels?|annuaire[-_]?pro|annuaire[-_]?econom\w*|"
    r"producteurs?|fermiers?|agriculteurs?|gaec|earl|associations?|vie[-_]?associative|annuaire[-_]?asso\w*|"
    r"liste[-_]?asso\w*|clubs?|syndicats?|conseil[-_]?municipal|elus|mentions[-_]?legales|"
    r"politique[-_]?de[-_]?confidentialite|rgpd|cgv|cgu|gites?|chambres?[-_]?d?[-_]?hotes?|"
    r"maisons?[-_]?d?[-_]?hotes?|meubles?[-_]?de?[-_]?tourisme|office[-_]?de?[-_]?tourisme|"
    r"campings?|chalets?|hebergements?[-_]?touristiques?|locations?[-_]?saisonnieres?|vacances)(?:$|[/\-_.\d]))",
    re.I,
)

PAGE_TITLE_VETO_RE = re.compile(
    r"\b(g[îi]tes?|chambres?\s+d['’\s]h[ôo]tes?|maisons?\s+d['’\s]h[ôo]tes?|meubl[ée]s?\s+de\s+tourisme|"
    r"office\s+de\s+tourisme|campings?|h[ôo]tels?|locations?\s+saisonni[èe]res?|locations?\s+de\s+vacances|"
    r"annuaire\s+des\s+associations|vie\s+associative|liste\s+des\s+associations|associations?\s+communales?|"
    r"annuaire\s+des\s+commer[çc]ants|commerces?\s+et\s+services|commerces?\s+et\s+artisans|"
    r"commerces?\s*,?\s*services?\s+et\s+entreprises|annuaire\s+des\s+entreprises|annuaire\s+[ée]conomique|"
    r"producteurs?\s+locaux|vente\s+directe\s+[àa]\s+la\s+ferme|conseil\s+municipal|mentions\s+l[ée]gales|"
    r"comit[ée]\s+bouliste|clubs?\s+sportifs?|taxis?\b)\b",
    re.I,
)

BLOCK_VETO_RE = re.compile(
    r"\b(g[îi]tes?|chambres?\s+d['’\s]h[ôo]tes?|maisons?\s+d['’\s]h[ôo]tes?|tables?\s+d['’\s]h[ôo]tes?|"
    r"meubl[ée]s?\s+de\s+tourisme|touristiques?|taxe\s+de\s+s[ée]jour|saisonni[èe]res?|vacances|nuit[ée]es?|"
    r"b\s*&\s*b|airbnb|abritel|cl[ée]vacances|campings?|h[ôo]tels?|auberges?|chalets?|roulottes?|cabanes?|yourtes?|"
    r"spas?\s+privatif|jacuzzi|taxis?\b|vtc\b|"
    r"appartements?|apparts?|appts?|studios?|duplex|triplex|lofts?|[tf][123]\b|immeubles?|copropri[ée]t[ée]s?|"
    r"1er\s+[ée]tage|2[eè]me\s+[ée]tage|3[eè]me\s+[ée]tage|[ée]tage\s+\d|rez[-\s]de[-\s]chauss[ée]e|\brdc\b|"
    r"b[âa]timent\s+[a-z0-9]|escalier\s+[a-z0-9]|hlm|opac|"
    r"si[èe]ge\s+social|si[èe]ge\s*:|\bpdte?\b|pr[ée]sident(?:e|s|\(e\))?\b|vice[-\s]pr[ée]sident|tr[ée]sorier|"
    r"association\s+loi\s+1901|amicale\s+|comit[ée]\s+des\s+f[êe]tes|comit[ée]\s+bouliste|cotisation|adh[ée]sion|"
    r"entra[îi]nement|b[ée]n[ée]vole|p[ée]tanque|twirling|aviron|chorale|fanfare|secourisme|ssuap|"
    r"secr[ée]tariat\s+de\s+mairie|horaires\s+d['’]ouverture|h[ôo]tel\s+de\s+ville|t[ée]l\.?\s*mairie|"
    r"accueil\s+mairie|service\s+urbanisme|ccas|gendarmerie|police\s+municipale|maison\s+des\s+associations|"
    r"siret|siren|\brcs\b|\btva\s+intra|\bsarl\b|\bsasu?\b|\beurl\b|\bsci\b|\bgaec\b|\bearl\b|\bscea\b|\bscop\b|"
    r"auto[-\s]?entrepreneur|micro[-\s]?entreprise|clinique\s+v[ée]t[ée]rinaire|cabinet\s+m[ée]dical|"
    r"agence\s+immobili[èe]re|honoraires\s+ttc|mandat\s+n|carte\s+pro|syndic\s+professionnel|"
    r"exploitation\s+agricole|vente\s+[àa]\s+la\s+ferme|\bcedex\b|\bbp\s+\d{2,5}\b)\b",
    re.I,
)

SOCIAL_OR_CORP_OWNER_RE = re.compile(
    r"\b(opac|hlm|habitat|habitation|logement|logis|dynacite|alliade|pluralis|halpades|sdh|sia\b|lmh\b|partenord|"
    r"foyer|sem\b|commune|ville\s+de|departement|region|etat\b|ccas|hopital|association|fondation|"
    r"sarl|sas|sasu|eurl|sa\b|sci\b|gaec|earl|fonciere|immobilier|syndicat|sncf|edf)\b",
    re.I,
)

FAI_RESIDENTIAL_DOMAINS = {
    "orange.fr", "wanadoo.fr", "free.fr", "sfr.fr", "neuf.fr", "club-internet.fr",
    "laposte.net", "bbox.fr", "numericable.fr", "aliceadsl.fr", "cegetel.net",
}
GLOBAL_WEBMAIL_DOMAINS = {
    "gmail.com", "hotmail.fr", "hotmail.com", "outlook.fr", "outlook.com",
    "yahoo.fr", "yahoo.com", "live.fr", "icloud.com", "protonmail.com", "proton.me",
}
PERSONAL_DOMAINS = FAI_RESIDENTIAL_DOMAINS | GLOBAL_WEBMAIL_DOMAINS

ORG_EMAIL_SUBSTR_RE = re.compile(
    r"((?:^|[._\-])(pro|asso|assos|club|mairie|contact|accueil|secretariat|urbanisme|infos?|admin|"
    r"president|bureau|tresorier|secretaire|syndic|agence|cabinet|ccas|ecole|service|support|"
    r"boutique|atelier|ferme|chalet|gite|hotes?|taxi|vtc|immo|auto|moto|deco|photo|coach|yoga|spa|te|mel|tel)(?:$|[._\-\d])|"
    r"(mairie|ville-|agglo|tourisme|gite|chambrehote|maisonhote|chalet|camping|hotel|auberge|cabane|roulotte|"
    r"fermede|laferme|fromag|mieller|rucher|verger|brebi|chevr|maraich|biopilat|bioferme|elevage|vigneron|"
    r"traiteur|boulanger|patisser|resto|pizza|snack|alpitaxi|taxi|vtc|ambulance|transport|garage|carross|"
    r"depann|artisan|plomberie|menuiserie|maconnerie|electric|chauffag|renov|paysag|elagage|nettoyage|"
    r"coiff|esthet|beaute|massage|therap|sophro|hypno|naturo|osteo|kine|infirm|clinique|veterin|avocat|"
    r"notaire|architect|consult|ethique|rythme|cfdt|cgt|unsa|fsu|fnsea|syndicat|ulrtt|ssuap|secours|pompier|"
    r"association|amicale|comite|twirling|nordique|aviron|potier|rayonvert|horizon|tennis|foot|rugby|basket|"
    r"hand|volley|judo|karate|cyclo|petanque|bouliste|chasse|acca|peche|chorale|musique|harmonie|theatre|"
    r"danse|paroisse|diocese|rotary|lions|fcpe|apel|soudesecoles|mjc|foyer|rando|velo|gym|sport|festival|gaec|earl|sarl|sasu?))",
    re.I,
)

ROLE_OR_PRO_NAME_RE = re.compile(
    r"(\b(Pdte?|Si[èe]ge|Pr[ée]sident(?:e|s|es)?|Pr[ée]sid\w*|Tr[ée]sori(?:er|[èe]re)|Secr[ée]taire|Contact|Mairie|Association|Club|"
    r"SARL|SAS|SASU|EURL|SCI|GAEC|EARL|ETS|[ÉE]tablissements?|Cabinet|Clinique|Docteur|Dr\.?|"
    r"Atelier|Garage|Restaurant|Boulangerie|Boucherie|Pharmacie|Ferme|Domaine|Ch[âa]teau|G[îi]te|Chalet|"
    r"Taxi|VTC|Transport|Secours|Auratec|A\s+la\s+|Aux\s+|Chez\s+la\s+|Boutique|Salon|Agence|Syndic|Notaire|Avocat|Artisan)\b|"
    r"\s+(?:Pr|Pd|Pdt|Pdte|Pr[ée]s\w*)$|"
    r"\b[A-Za-zÀ-ÿ]{3,}(?:tech|elec|immo|renov|telecom|services|concept|systeme?s?|assur|compta|transports)\b)",
    re.I,
)

HUMAN_FIRSTNAMES = {
    "abel", "adeline", "adrien", "agathe", "agnes", "ahmed", "aime", "alain", "albert", "alex", "alexandra",
    "alexandre", "alexia", "alexis", "alice", "aline", "alix", "alphonse", "amandine", "amelie", "amina",
    "anais", "andre", "andree", "ange", "angele", "angelique", "angie", "anita", "anna", "anne", "annick",
    "annie", "anthony", "antoine", "antoinette", "antonin", "ariane", "armand", "armelle", "arnaud", "arthur",
    "astrid", "aude", "audrey", "augustin", "aurelie", "aurelien", "aurore", "axel", "axelle", "aymeric",
    "baptiste", "barbara", "bastien", "beatrice", "bekkaye", "benedicte", "benjamin", "benoit", "bernadette",
    "bernard", "bertrand", "blandine", "boris", "brigitte", "bruno", "camille", "carine", "carole", "caroline",
    "catherine", "cecile", "cedric", "celia", "celine", "chantal", "charles", "charlotte", "chloe", "christel",
    "christelle", "christian", "christiane", "christine", "christophe", "claire", "clara", "claude", "claudine",
    "clement", "clementine", "colette", "coline", "coralie", "corentin", "corinne", "cyril", "cyrille", "damien",
    "daniel", "danielle", "david", "delphine", "denis", "denise", "didier", "dimitri", "dominique", "dorian",
    "edith", "edmond", "edouard", "eliane", "elisabeth", "elise", "elodie", "elsa", "emilie", "emilien", "emma",
    "emmanuel", "emmanuelle", "enzo", "eric", "estelle", "etienne", "eugene", "eva", "evelyne", "fabien",
    "fabienne", "fabrice", "fanny", "farid", "fatima", "felix", "fernand", "florence", "florian", "francis",
    "franck", "francois", "francoise", "frederic", "frederique", "gabriel", "gabrielle", "gael", "gaelle",
    "gaetan", "gaston", "gauthier", "genevieve", "geoffrey", "georges", "gerald", "geraldine", "gerard",
    "germain", "ghislaine", "gilbert", "gilles", "gisele", "gregoire", "gregory", "guillaume", "guy", "helene",
    "henri", "herve", "hubert", "hugo", "hugues", "ines", "ingrid", "irene", "isabelle", "jacqueline", "jacques",
    "jean", "jeanclaude", "jeanfrancois", "jeanlouis", "jeanluc", "jeanmarc", "jeanmarie", "jeanmichel",
    "jeanpaul", "jeanpierre", "jeanne", "jeannine", "jeremie", "jeremy", "jero", "jerome", "jessica", "jocelyne",
    "joel", "joelle", "johan", "johann", "jonathan", "jordan", "jose", "joseph", "josette", "josiane", "jules",
    "julia", "julie", "julien", "juliette", "justine", "kamel", "karim", "karine", "kathia", "katia", "kevin",
    "laetitia", "laura", "laure", "laurence", "laurent", "lea", "leo", "leon", "liliane", "linda", "lionel",
    "lise", "loic", "louis", "louise", "luc", "lucas", "lucette", "lucie", "lucien", "ludovic", "lydie",
    "magali", "malik", "manon", "manuel", "marc", "marcel", "margaux", "marguerite", "maria", "marianne",
    "marie", "marine", "marion", "marius", "marthe", "martial", "martin", "martine", "maryline", "maryse",
    "maryvonne", "mathias", "mathieu", "mathilde", "matthieu", "maud", "maurice", "max", "maxence", "maxime",
    "mehdi", "melanie", "melissa", "melodie", "melody", "michael", "michel", "michele", "micheline", "mickael", "mireille",
    "mohamed", "monique", "morgan", "morgane", "muriel", "myriam", "nadege", "nadia", "nadine", "nathalie",
    "nathan", "nelly", "nicolas", "nicole", "noel", "noemie", "norbert", "odette", "odile", "olivier", "pascal",
    "pascale", "patrice", "patricia", "patrick", "paul", "paulette", "pauline", "philippe", "pierre",
    "pierrealain", "pierrick", "quentin", "rachid", "raphael", "raymond", "regine", "regis", "remi", "remy",
    "renaud", "rene", "richard", "robert", "robin", "rodolphe", "roger", "roland", "romain", "roselyne",
    "sabine", "sabrina", "samuel", "sandra", "sandrine", "sarah", "sebastien", "serge", "severine", "simon",
    "simone", "solange", "solene", "sonia", "sophie", "stephane", "stephanie", "suzanne", "sylvain", "sylviane",
    "sylvie", "theo", "therese", "thibault", "thibaut", "thierry", "thomas", "tristan", "valentin", "valerie",
    "vanessa", "veronique", "victor", "vincent", "virginie", "viviane", "william", "xavier", "yann", "yannick",
    "yohan", "yolande", "youssef", "yvan", "yves", "yvette", "yvonne", "zoe",
}

STREET_TYPES_STOP = {
    "rue", "chemin", "che", "route", "rte", "impasse", "imp", "allee", "all",
    "avenue", "av", "boulevard", "bd", "place", "pl", "montee", "mte",
    "passage", "pas", "clos", "lotissement", "lot", "hameau", "ham",
    "lieu", "dit", "lieudit", "quartier", "voie", "sentier", "traverse",
    "cours", "quai", "faubourg", "promenade", "coteau", "cote", "venelle", "ruelle",
    "grande", "grand", "petite", "petit", "vieux", "vieille",
    "des", "les", "aux", "sur", "sous", "du", "de", "la", "le", "l", "d",
}

BAD_NAME_WORDS = {
    "mairie", "commune", "lotissement", "association", "conseil", "municipal", "maison",
    "villa", "pavillon", "terrain", "jardin", "chauffage", "departement", "region",
    "service", "accueil", "secretariat", "urbanisme", "location", "vente", "particulier",
    "impasse", "chemin", "route", "avenue", "boulevard", "place", "allee", "saint", "sainte",
    "pdt", "pdte", "siege", "contact", "president", "presidente", "tresorier", "club", "amicale",
    "syndicat", "sarl", "sas", "gaec", "earl", "ferme", "atelier", "garage", "domaine", "commerce", "chalet", "taxi",
}

# Patronymes nationaux & regionaux couvrant Nord, Grand Est, Ouest/Bretagne/Normandie, Centre, Sud-Ouest et AURA
NATIONAL_H1H2_SURNAMES = [
    "Lefebvre", "Dubois", "Lambert", "Fontaine", "Caron", "Delattre", "Leclercq", "fournier",
    "Dumont", "Verhaeghe", "Vandamme", "Lemaire", "Carpentier", "renard", "Dupont", "Moreau",
    "Muller", "Schmitt", "Schneider", "Meyer", "Weber", "Klein", "Fischer", "Wagner",
    "Marchal", "Collin", "Pierron", "Jacquot", "Humbert", "Simon", "Thierry", "Aubert",
    "Le Gall", "Le Goff", "Morvan", "Tanguy", "Prigent", "Guillemot", "Hamon", "Ollivier",
    "legros", "Lebrun", "Hebert", "Lemoine", "Marie", "lefevre", " Letellier", "Picard",
    "girault", " Moreau", "Garnier", "Chevalier", "Rousseau", "Mercier", "Blanc", "Guichard",
    "Texier", "Giraud", "Chauveau", "Pelletier", "Robin", "Bodin", "Poirier", "Morin",
    "Lacombe", "Delmas", "Laborde", "Dufour", "Dupuy", "castaing", "Laffitte", "Abadie",
    "Vidal", "Marty", "Fabre", "Cazaux", "carrere", "Barriere", "Lafont", "Maurel",
    "Chabert", "Faure", "Perrin", "Vial", "Magnin", "Reynaud", "Boyer", "Roux",
    "Gauthier", "Girard", "Bonnet", "Morand", "Masson", "Perrot", "Meunier", "guerin",
]

# Regex nationale France metropolitaine : CP 01xxx..95xxx & Telephones 01..05 (fixes) + 06/07 (mobiles)
H1H2_CP_RE = re.compile(r"(?<!\d)(0[1-9]\d{3}|[1-8]\d{4}|9[0-5]\d{3})(?!\d)")
PHONE_RE = re.compile(r"(?:(?:\+33|0033)\s*(?:\(0\)\s*)?[1-7]|(?<!\d)0[1-7])(?:[\s.\-]?\d{2}){4}(?!\d)")
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9][A-Za-z0-9._%+\-]{2,44}@[A-Za-z0-9.\-]{2,50}\.[A-Za-z]{2,8})\b")

STREET_RE = re.compile(
    r"\b(\d{1,4}\s*(?:bis|ter|[ab])?\s*,?\s+)?"
    r"((?:rue|chemin|route|impasse|all[ée]e|avenue|boulevard|place|mont[ée]e|passage|clos|"
    r"lotissement|hameau|lieu[\s\-]dit|quartier|voie|sentier|traverse|cours|quai|faubourg|coteau|venelle|ruelle)\s+"
    r"[A-Za-zÀ-ÿ0-9'’\-\s]{3,46})",
    re.I,
)

CIV_NAME_RE = re.compile(
    r"\b(M\.\s*et\s*Mme|Mme\s*et\s*M\.|Monsieur\s+et\s+Madame|M\.|Mme|Monsieur|Madame)\s+"
    r"([A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,20}(?:\s+[A-ZÉÈÊËÀÂÎÏÔÙÛÇ][A-Za-zÀ-ÿ'\-]{1,20}){0,2})"
)


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c))


def norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", strip_accents(s).lower())


def node_txt(node) -> str:
    if not node:
        return ""
    return " ".join(node.text(separator=" ", strip=True).split())


def _decode_cfemail_hex(hex_str: str) -> str:
    try:
        raw = bytes.fromhex(hex_str.strip())
        if len(raw) < 3:
            return ""
        key = raw[0]
        dec = bytes(b ^ key for b in raw[1:]).decode("utf-8", errors="ignore")
        return dec if "@" in dec else ""
    except Exception:
        return ""


def deobfuscate_html_inline(raw_html: str) -> str:
    if not raw_html:
        return ""
    s = html.unescape(raw_html)
    if "cfemail" in s or "email-protection#" in s:
        s = re.sub(r'<a\b[^>]*data-cfemail=["\']([0-9a-fA-F]{10,160})["\'][^>]*>.*?</a>', lambda m: f" {_decode_cfemail_hex(m.group(1))} ", s, flags=re.I | re.S)
        s = re.sub(r'data-cfemail=["\']([0-9a-fA-F]{10,160})["\']', lambda m: f'data-decoded=" {_decode_cfemail_hex(m.group(1))} "', s, flags=re.I)
        s = re.sub(r'/cdn-cgi/l/email-protection#([0-9a-fA-F]{10,160})', lambda m: f" {_decode_cfemail_hex(m.group(1))} ", s, flags=re.I)
    if "tel:" in s or "mailto:" in s:
        s = re.sub(r'(<a\b[^>]*href=["\']tel:([+0-9\s.\-()]{8,22})["\'][^>]*>)', r"\1 \2 ", s, flags=re.I)
        s = re.sub(r'(<a\b[^>]*href=["\']mailto:([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,8})[^"\']*["\'][^>]*>)', r"\1 \2 ", s, flags=re.I)
    if "atob(" in s:
        def _rep_atob(m):
            try:
                dec = base64.b64decode(m.group(1)).decode("utf-8", errors="ignore")
                if "@" in dec or re.search(r"0[1-7]", dec):
                    return f" {dec} "
            except Exception:
                pass
            return m.group(0)
        s = re.sub(r'atob\(\s*["\']([A-Za-z0-9+/=]{12,140})["\']\s*\)', _rep_atob, s)
    return s


def normalize_obfuscated_text_unit(txt: str) -> str:
    if not txt:
        return ""
    if any(k in txt.lower() for k in ("arobase", "[at]", "(at)", "[point]", "(point)", "[dot]")):
        t = re.sub(r"\s*(?:\[\s*(?:at|arobase)\s*\]|\(\s*(?:at|arobase)\s*\))\s*", "@", txt, flags=re.I)
        t = re.sub(r"\s*(?:\[\s*(?:point|dot)\s*\]|\(\s*(?:point|dot)\s*\))\s*", ".", t, flags=re.I)
        return t
    return txt


class ArcepRegistry:
    def __init__(self):
        self.prefix_map = {}
        self.loaded = False

    async def load(self, session: AsyncSession):
        cache_dir = pathlib.Path("/app/data_cache") if pathlib.Path("/app/data_cache").exists() else pathlib.Path("/tmp")
        maj_file = cache_dir / "arcep_majnum.csv"
        if not maj_file.exists() or maj_file.stat().st_size < 50_000:
            try:
                r_ds = await session.get(ARCEP_DATASET_API, timeout=12, allow_redirects=True)
                if r_ds.status_code == 200:
                    for res in (orjson.loads(r_ds.content).get("resources") or []):
                        u = str(res.get("url") or "")
                        if u.lower().endswith(".csv"):
                            rm = await session.get(u, timeout=20, allow_redirects=True)
                            if rm.status_code == 200 and len(rm.content) > 50_000:
                                maj_file.write_bytes(rm.content)
                                break
            except Exception:
                pass

        if maj_file.exists() and maj_file.stat().st_size > 50_000:
            raw_b = maj_file.read_bytes()
            txt = ""
            for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
                try:
                    txt = raw_b.decode(enc)
                    break
                except Exception:
                    continue
            delim = ";" if (txt.splitlines()[0] if txt else "").count(";") >= 2 else ","
            for row in csv.DictReader(io.StringIO(txt), delimiter=delim):
                kl = {strip_accents(k).lower().strip(): (v or "").strip() for k, v in row.items() if k}
                mn = next((v for k, v in kl.items() if "mnemo" in k or "operateur" in k), "").upper()
                pref = next((v for k, v in kl.items() if k in ("ezabpqm", "ezabpq", "tranche", "prefixe", "bloc")), "")
                if pref and pref.isdigit() and mn:
                    self.prefix_map[pref if pref.startswith("0") else ("0" + pref)] = mn
            self.loaded = len(self.prefix_map) > 1000

    def classify(self, digits_10: str):
        if not self.loaded or len(digits_10) != 10:
            return True, "Non_verifie", "UNVERIFIED"
        mn = ""
        for plen in range(8, 2, -1):
            if digits_10[:plen] in self.prefix_map:
                mn = self.prefix_map[digits_10[:plen]]
                break
        if not mn:
            return False, "Bloc_non_attribue_ARCEP", "UNALLOCATED"
        if mn in ARCEP_B2B_VOIP_MNEMOS:
            return False, f"VoIP_B2B ({mn})", "VOIP_B2B"
        if mn in ARCEP_RESIDENTIAL_MNEMOS:
            return True, f"{ARCEP_RESIDENTIAL_MNEMOS[mn]} ({mn})", "RESIDENTIAL"
        return True, f"Operateur_{mn}", "TIER_OTHER"


def norm_phone(raw: str):
    d = re.sub(r"\D+", "", re.sub(r"\(\s*0\s*\)", "", str(raw or "")))
    if d.startswith("0033") and len(d) == 13:
        d = "0" + d[4:]
    elif d.startswith("33") and len(d) == 11:
        d = "0" + d[2:]
    if len(d) != 10 or d[0] != "0" or d[1] not in ("1", "2", "3", "4", "5", "6", "7"):
        return None
    if d in ("0600000000", "0700000000", "0400000000", "0100000000", "0200000000", "0300000000", "0500000000", "0612345678", "0123456789"):
        return None
    if re.search(r"(\d)\1{4,}", d) or len(set(d[2:])) <= 2 or re.search(r"(\d)\1{3}.*(\d)\2{3}", d):
        return None
    return {
        "digits": d,
        "pretty": " ".join(d[i:i+2] for i in range(0, 10, 2)),
        "e164": "+33" + d[1:],
        "kind": "mobile" if d[:2] in ("06", "07") else "fixe",
    }


def parse_address_for_sirene(addr_full: str, cp: str):
    clean = strip_accents(addr_full).lower()
    if cp:
        clean = clean.split(cp.lower())[0]
    m_num = re.match(r"^\s*(\d{1,4})\b", clean)
    num_s = m_num.group(1) if m_num else ""
    words = [w for w in re.split(r"[^a-z0-9]+", clean) if len(w) >= 3 and not w.isdigit() and w not in STREET_TYPES_STOP]
    return num_s, words[:3]


def match_concat_firstname(alpha_token: str):
    low = strip_accents(alpha_token).lower()
    if len(low) < 7 or low in HUMAN_FIRSTNAMES:
        return None
    for flen in range(min(13, len(low) - 3), 3, -1):
        pref, rem = low[:flen], low[flen:]
        if pref in HUMAN_FIRSTNAMES and len(rem) >= 3 and rem not in BAD_NAME_WORDS:
            return pref.capitalize(), rem.upper()
    return None


def validate_personal_email(email_raw: str, has_civility_in_block: bool = False):
    em = str(email_raw or "").lower().strip(".,;:<>()[] ")
    if not em or "@" not in em:
        return True, "", "empty"
    loc, dom = em.split("@", 1)
    if len(loc) <= 2:
        return False, "", "email_tronque"
    if dom not in PERSONAL_DOMAINS:
        return False, "", "email_domaine_pro"
    if ORG_EMAIL_SUBSTR_RE.search(loc):
        return False, "", "email_activite_pro_asso"

    loc_alpha = re.sub(r"\d+", "", loc).strip("._-")
    segs = [strip_accents(p).lower() for p in re.split(r"[._\-]+", loc_alpha) if p]
    if not segs:
        return False, "", "email_pseudonyme"

    if dom in GLOBAL_WEBMAIL_DOMAINS:
        if len(segs) >= 3:
            if (segs[0] + segs[1]) not in HUMAN_FIRSTNAMES:
                return False, "", "email_webmail_3segments_pro"
        elif len(segs) == 2:
            if not has_civility_in_block and segs[0] not in HUMAN_FIRSTNAMES and segs[1] not in HUMAN_FIRSTNAMES:
                return False, "", "email_webmail_sans_prenom"
        elif len(segs) == 1:
            if not has_civility_in_block and not match_concat_firstname(segs[0]):
                return False, "", "email_webmail_pseudonyme"
    return True, em, "ok"


def clean_person_name(blk_text: str, email_str: str):
    m_civ = CIV_NAME_RE.search(blk_text)
    if m_civ:
        cand = m_civ.group(2).strip()
        if not ROLE_OR_PRO_NAME_RE.search(cand):
            words = [strip_accents(w).lower() for w in re.split(r"\W+", cand) if w]
            if words and not any(w in BAD_NAME_WORDS for w in words):
                return f"{m_civ.group(1).strip()} {cand}"[:58], " ".join(cand.split()[:2])

    if email_str and "@" in email_str:
        loc, dom = email_str.split("@", 1)
        if dom in PERSONAL_DOMAINS:
            loc_c = re.sub(r"\d+$", "", loc).strip("._-")
            if "." in loc_c:
                parts = [p for p in loc_c.split(".") if p]
                if len(parts) == 2 and all(x.replace("-", "").isalpha() for x in parts):
                    p1, p2 = parts[0], parts[1]
                    w_chk = [strip_accents(x).lower() for x in (p1, p2)]
                    if len(p1) >= 2 and len(p2) >= 2 and not any(w in BAD_NAME_WORDS for w in w_chk):
                        first = "-".join(s.capitalize() for s in p1.split("-"))
                        return f"{first} {p2.upper()}", f"{first} {p2}"
            elif "-" in loc_c:
                p1, p2 = loc_c.split("-", 1)
                if len(p1) == 1 and len(p2) >= 3 and p1.isalpha() and p2.isalpha():
                    if strip_accents(p2).lower() not in BAD_NAME_WORDS:
                        return f"{p1.upper()}. {p2.upper()}", p2
            elif loc_c.isalpha():
                sp = match_concat_firstname(loc_c)
                if sp:
                    return f"{sp[0]} {sp[1]}", f"{sp[0]} {sp[1]}"
    return "", ""


def compute_energy_priority_score(
    tel_kind: str, arcep_cat: str, has_email: bool, has_named_owner: bool,
    dpe_letter: str, chauff_raw: str, cout_eur, annee_bati, exact_1log: bool
) -> float:
    pts = 30.0
    if arcep_cat == "RESIDENTIAL":
        pts += 10.0
    pts += 18.0 if tel_kind == "mobile" else 6.0
    if has_email:
        pts += 12.0
    if has_named_owner:
        pts += 8.0
    dl = (dpe_letter or "").upper()
    if dl in ("F", "G"):
        pts += 20.0
    elif dl == "E":
        pts += 14.0
    elif dl == "D":
        pts += 8.0
    elif isinstance(annee_bati, int) and annee_bati < 1988:
        pts += 8.0

    ch_low = strip_accents(chauff_raw or "").lower()
    if any(k in ch_low for k in ("fioul", "gaz", "propane", "gpl", "charbon")) or (isinstance(cout_eur, (int, float)) and cout_eur >= 1500):
        pts += 10.0
    elif "electri" in ch_low or "bois" in ch_low:
        pts += 5.0
    if exact_1log:
        pts += 6.0
    return float(min(100.0, round(pts, 1)))


class CollectorV142H1H2Lab:
    def __init__(self, api_base: str, db_token: str, candidate_keys: list, max_credits: int = 100, reset_schema: bool = False, dry_run: bool = False, force_run: bool = False):
        base = api_base.rstrip("/")
        if base.endswith("/api/db/query"):
            base = base[: -len("/api/db/query")]
        self.query_url = f"{base}/api/db/query"
        self.db_token = db_token
        self.candidate_keys = [k for k in dict.fromkeys(candidate_keys) if k]
        self.search_key = self.candidate_keys[0] if self.candidate_keys else ""
        self.max_credits = min(100, max(0, int(max_credits)))
        self.reset_schema = reset_schema
        self.dry_run = dry_run
        self.force_run = force_run

        self.resolver = dns.asyncresolver.Resolver()
        self.resolver.nameservers = ["1.1.1.1", "8.8.8.8"]
        self.mx_cache = {}
        self.sirene_cache = {}
        self.bdnb_cache = {}
        self.dpe_hist_cache = {}
        self.dvf_commune_cache = {}

        # Semaphores de parallelisation controlees (corrige le goulot de 20 min du run sequentiel)
        self.qual_sem = asyncio.Semaphore(6)
        self.bdnb_sem = asyncio.Semaphore(6)
        self.sirene_sem = asyncio.Semaphore(4)
        self.has_tesseract = bool(shutil.which("tesseract"))
        self.arcep = ArcepRegistry()

        self.cp_info = {}
        self.commune_info = {}
        self.h1h2_depts = []
        self.dept_where_label = {}
        self.pmc_cols = set()
        self.jcq_cols = set()

        self.phone_index = set()
        self.ban_root_index = set()
        self.in_flight_phones = set()

        self.funnel = Counter()
        self.api_errors = Counter()
        self.saved_118000 = []
        self.saved_searchapi = []

    async def db_q(self, sql_text: str, params=None):
        # GARDE-FOU LOGICIEL STRICT : LECTURE SEULE ABSOLUE SUR "06_habitat_b2c"
        up_sql = sql_text.lstrip().upper()
        if not up_sql.startswith("SELECT"):
            if re.search(r'"06_habitat_b2c"\s*\.', sql_text):
                raise RuntimeError("SECURITE LECTURE SEULE : Ecriture interdite sur 06_habitat_b2c !")

        payload = {"sql": sql_text}
        if params is not None:
            payload["params"] = list(params)
        body = orjson.dumps(payload)
        for attempt in range(4):
            try:
                async with AsyncSession(impersonate="chrome") as s_db:
                    r = await s_db.post(
                        self.query_url,
                        headers={"X-CME-Token": self.db_token, "Content-Type": "application/json", "Connection": "close"},
                        data=body,
                        timeout=40,
                    )
                    data = orjson.loads(r.content)
                    if data.get("status") == "ok":
                        return data.get("rows", [])
                    if attempt == 3:
                        raise RuntimeError(f"Erreur SQL api-cme: {data}")
            except Exception as e:
                if attempt == 3:
                    raise
                self.api_errors[f"db_retry_{type(e).__name__}"] += 1
                await asyncio.sleep(1.2 * (attempt + 1))
        return []

    async def bootstrap(self, session: AsyncSession):
        await self.arcep.load(session)

        if self.reset_schema:
            print("=== 1. NETTOYAGE DU SCHEMA SECONDAIRE '06_habitat_b2c_ra' (06_habitat_b2c INTACT EN LECTURE SEULE) ===")
            await self.db_q(f'TRUNCATE TABLE "{TARGET_SCHEMA}"."poc_matching_contacts";')
            await self.db_q(f'TRUNCATE TABLE "{TARGET_SCHEMA}"."journal_collecte_quotidienne";')
            await self.db_q(f'DROP TABLE IF EXISTS "{TARGET_SCHEMA}"."file_queries_h1h2_proprio";')
            await self.db_q(f'DROP TABLE IF EXISTS "{TARGET_SCHEMA}"."file_118000_h1h2";')
            print("  [OK] Anciennes donnees Pilote B purgees dans 06_habitat_b2c_ra.")

        self.pmc_cols = {
            r["column_name"]
            for r in await self.db_q(
                f"SELECT column_name FROM information_schema.columns WHERE table_schema='{TARGET_SCHEMA}' AND table_name='poc_matching_contacts';"
            )
        }
        self.jcq_cols = {
            r["column_name"]
            for r in await self.db_q(
                f"SELECT column_name FROM information_schema.columns WHERE table_schema='{TARGET_SCHEMA}' AND table_name='journal_collecte_quotidienne';"
            )
        }

        # Lecture seule du referentiel national H1 + H2 (83 departements) depuis 06_habitat_b2c
        comm_rows = await self.db_q(
            f"""
            SELECT
                z.code_dept,
                COALESCE(r.nom_dept, z.code_dept) AS nom_dept,
                z.code_postal,
                z.nom_commune,
                COALESCE(z.population, 0) AS pop,
                COALESCE(z.nb_dpe_maisons, 0) AS maisons,
                COALESCE(z.nb_dpe_efg, 0) AS efg,
                COALESCE(r.zone_climatique, SUBSTR(COALESCE(z.sous_zone_h1, ''), 1, 2), 'H1') AS zone_clim,
                COALESCE(
                    r.offre_prioritaire,
                    CASE WHEN COALESCE(r.zone_climatique, SUBSTR(COALESCE(z.sous_zone_h1, ''), 1, 2)) = 'H2'
                         THEN 'SOLAIRE_ET_PAC_H2' ELSE 'PAC_ET_SSC_H1' END
                ) AS offre_prio
            FROM "{READONLY_SCHEMA}"."zones_scoring_communes" z
            LEFT JOIN "{READONLY_SCHEMA}"."ref_departements_france" r ON r.code_dept = z.code_dept
            WHERE z.code_postal IS NOT NULL
              AND z.code_dept NOT IN ('75','92','93','94')
              AND COALESCE(r.zone_climatique, SUBSTR(COALESCE(z.sous_zone_h1, ''), 1, 2)) IN ('H1', 'H2');
            """
        )

        by_cp = {}
        dept_efg_totals = Counter()
        dept_best_town = {}

        for r in comm_rows:
            dp = str(r["code_dept"]).strip()
            cp = str(r["code_postal"]).strip()
            cn = str(r["nom_commune"] or "").strip()
            pop = int(r["pop"] or 0)
            maisons = int(r["maisons"] or 0)
            efg = int(r["efg"] or 0)
            z_clim = str(r["zone_clim"] or "H1")
            offre = str(r["offre_prio"] or "PAC_ET_SSC_H1")
            ratio_c = (maisons / pop) if pop > 0 else 0.0
            pct_c = round((efg * 100.0 / maisons), 1) if maisons > 0 else 0.0
            is_c_pav = (cp not in EXCLUDED_URBAN_CPS) and (pop < 20000) and (ratio_c >= 0.09 or maisons >= 150)

            self.commune_info[(cp, norm_key(cn))] = {"nom": cn, "pop": pop, "maisons": maisons, "pct_efg": pct_c, "is_pav": is_c_pav}
            dept_efg_totals[dp] += efg

            # Choisir une commune pavillonnaire de 5000..18000 hab comme ancre 118000.fr sans ambiguite (evite 'Nord', 'Lot', 'Cher'...)
            if is_c_pav and 4500 <= pop <= 18500:
                prev_best = dept_best_town.get(dp)
                if not prev_best or efg > prev_best[0]:
                    dept_best_town[dp] = (efg, strip_accents(cn))
            elif dp not in self.dept_where_label and r["nom_dept"]:
                self.dept_where_label[dp] = strip_accents(str(r["nom_dept"]))

            agg = by_cp.setdefault(cp, {
                "dept": dp, "zone": z_clim, "offre": offre, "communes": [],
                "sum_maisons": 0, "sum_efg": 0, "any_pav": False, "max_pop": 0,
            })
            agg["communes"].append((pop, cn, is_c_pav))
            agg["sum_maisons"] += maisons
            agg["sum_efg"] += efg
            agg["max_pop"] = max(agg["max_pop"], pop)
            if is_c_pav:
                agg["any_pav"] = True

        for dp, (_, town_nm) in dept_best_town.items():
            self.dept_where_label[dp] = town_nm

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
                "sum_efg": agg["sum_efg"],
                "pct_efg": pct_efg,
                "is_pav": (cp not in EXCLUDED_URBAN_CPS) and (agg["max_pop"] < 22000) and agg["any_pav"],
            }

        # Ordonner les 83 departements H1+H2 : les 75 hors-RA classes par densite E/F/G d'abord, puis les 8 RA
        non_ra = [d for d, _ in dept_efg_totals.most_common() if d not in RA_8_DEPTS and d not in EXCLUDED_DENSE_DEPTS]
        ra_ord = [d for d, _ in dept_efg_totals.most_common() if d in RA_8_DEPTS]
        self.h1h2_depts = non_ra + ra_ord

        # Deduplication croisee : lecture seule des numeros deja presents dans 06_habitat_b2c (RA) + 06_habitat_b2c_ra
        sql_ra_dedup = f"""
            SELECT telephone_e164, SPLIT_PART(COALESCE(id_ban, ''), '#', 1) AS br
            FROM "{READONLY_SCHEMA}"."poc_matching_contacts"
            WHERE telephone_e164 IS NOT NULL;
        """
        sql_h12_dedup = f"""
            SELECT telephone_e164, SPLIT_PART(COALESCE(id_ban, ''), '#', 1) AS br
            FROM "{TARGET_SCHEMA}"."poc_matching_contacts"
            WHERE telephone_e164 IS NOT NULL;
        """
        ra_rows = await self.db_q(sql_ra_dedup)
        h1h2_rows = await self.db_q(sql_h12_dedup)
        self.phone_index = {str(r["telephone_e164"]) for r in (ra_rows + h1h2_rows) if r.get("telephone_e164")}
        self.ban_root_index = {
            str(r["br"]) for r in (ra_rows + h1h2_rows)
            if r.get("br") and not str(r["br"]).startswith(("RA_", "H12_", "NA"))
        }

        await self.ensure_queues_ready()

    async def ensure_queues_ready(self):
        await self.db_q(
            f"""
            CREATE TABLE IF NOT EXISTS "{TARGET_SCHEMA}"."file_118000_h1h2" (
                id SERIAL PRIMARY KEY,
                ordre_exec INTEGER NOT NULL,
                dept_hint TEXT NOT NULL,
                where_hint TEXT NOT NULL,
                who_query TEXT NOT NULL,
                statut TEXT NOT NULL DEFAULT 'PENDING',
                nb_retenus INTEGER NOT NULL DEFAULT 0,
                tested_at TIMESTAMPTZ,
                UNIQUE (who_query, where_hint)
            );
            """
        )
        await self.db_q(
            f"""
            CREATE TABLE IF NOT EXISTS "{TARGET_SCHEMA}"."file_queries_h1h2_proprio" (
                id SERIAL PRIMARY KEY,
                ordre_exec INTEGER NOT NULL,
                canal TEXT NOT NULL,
                code_dept TEXT NOT NULL,
                query_text TEXT NOT NULL,
                start_offset INTEGER NOT NULL DEFAULT 0,
                statut TEXT NOT NULL DEFAULT 'PENDING',
                nb_retenus INTEGER NOT NULL DEFAULT 0,
                tested_at TIMESTAMPTZ,
                UNIQUE (query_text, start_offset)
            );
            """
        )

        rem_118 = await self.db_q(f'SELECT COUNT(*) AS nb FROM "{TARGET_SCHEMA}"."file_118000_h1h2" WHERE statut = \'PENDING\';')
        if int((rem_118[0]["nb"] if rem_118 else 0) or 0) < 100:
            entries_118 = []
            ordre = 10
            clean_sn = [s.strip().title() for s in NATIONAL_H1H2_SURNAMES if s.strip()]
            # Entrelacer les 83 departements H1+H2 avec rotation des patronymes
            for wave in range(12):
                for idx_d, dp in enumerate(self.h1h2_depts):
                    sn = clean_sn[(idx_d + wave * 7) % len(clean_sn)]
                    wh = self.dept_where_label.get(dp, "France")
                    entries_118.append((ordre, dp, wh, sn))
                    ordre += 1
            for i in range(0, len(entries_118), 100):
                chk = entries_118[i:i+100]
                ph = ", ".join(["(%s,%s,%s,%s)"] * len(chk))
                await self.db_q(
                    f'INSERT INTO "{TARGET_SCHEMA}"."file_118000_h1h2" (ordre_exec, dept_hint, where_hint, who_query) VALUES {ph} ON CONFLICT (who_query, where_hint) DO NOTHING;',
                    [x for t in chk for x in t],
                )

        rem_serp = await self.db_q(f'SELECT COUNT(*) AS nb FROM "{TARGET_SCHEMA}"."file_queries_h1h2_proprio" WHERE statut = \'PENDING\';')
        if int((rem_serp[0]["nb"] if rem_serp else 0) or 0) < 120:
            cps_by_d = {d: [] for d in self.h1h2_depts}
            sorted_cps = sorted(
                [(cp, meta) for cp, meta in self.cp_info.items() if meta["is_pav"]],
                key=lambda kv: kv[1]["sum_efg"],
                reverse=True,
            )
            for cp, meta in sorted_cps:
                if meta["dept"] in cps_by_d:
                    cps_by_d[meta["dept"]].append(cp)

            # Paquets de 5 CP pavillonnaires par departement + inclusion de "rue" (cle pour H1a/H1b/H2) sous 26 tokens Google
            batches = {d: [cps_by_d[d][i:i+5] for i in range(0, len(cps_by_d[d]), 5) if cps_by_d[d][i:i+5]] for d in self.h1h2_depts}
            fams = [
                ("V142_H1H2_FAI_orange_free", lambda c: f'("@orange.fr" OR "@wanadoo.fr" OR "@free.fr") ("rue" OR "chemin" OR "route" OR "impasse") ("06" OR "07") ({c}) -gite -association'),
                ("V142_H1H2_FAI_sfr_laposte", lambda c: f'("@sfr.fr" OR "@laposte.net" OR "@neuf.fr") ("rue" OR "chemin" OR "allée" OR "impasse") ("06" OR "07") ({c}) -gite -association'),
            ]
            q_list, seen_q, ordre = [], set(), 10
            max_b = max((len(v) for v in batches.values()), default=0)
            for bi in range(min(12, max_b)):
                for fn, ffn in fams:
                    for d in self.h1h2_depts:
                        if bi < len(batches[d]):
                            cp_or = " OR ".join(f'"{x}"' for x in batches[d][bi])
                            qt = ffn(cp_or)
                            if qt not in seen_q:
                                seen_q.add(qt)
                                q_list.append((ordre, fn, d, qt, 0))
                                ordre += 1

            for i in range(0, len(q_list), 80):
                chk = q_list[i:i+80]
                ph = ", ".join(["(%s,%s,%s,%s,%s)"] * len(chk))
                await self.db_q(
                    f'INSERT INTO "{TARGET_SCHEMA}"."file_queries_h1h2_proprio" (ordre_exec, canal, code_dept, query_text, start_offset) VALUES {ph} ON CONFLICT (query_text, start_offset) DO NOTHING;',
                    [x for t in chk for x in t],
                )

    def is_commune_pav(self, cp: str, city_name: str):
        if cp in EXCLUDED_URBAN_CPS:
            return False, 0.0
        hit = self.commune_info.get((cp, norm_key(city_name or "")))
        if hit is not None:
            return hit["is_pav"], hit["pct_efg"]
        cp_h = self.cp_info.get(cp)
        if cp_h is not None:
            return cp_h["is_pav"], cp_h["pct_efg"]
        return False, 0.0

    async def check_mx(self, email: str) -> bool:
        dom = email.split("@")[-1].lower().strip()
        if dom in PERSONAL_DOMAINS:
            return True
        if dom in self.mx_cache:
            return self.mx_cache[dom]
        try:
            ans = await self.resolver.resolve(dom, "MX", lifetime=3.0)
            ok = len(ans) > 0
        except Exception:
            ok = False
        self.mx_cache[dom] = ok
        return ok

    async def fetch_bdnb_by_ban(self, session: AsyncSession, ban_id: str) -> dict:
        if not ban_id:
            return {}
        if ban_id in self.bdnb_cache:
            return self.bdnb_cache[ban_id]
        info = {}
        async with self.bdnb_sem:
            try:
                r1 = await session.get(f"{BDNB_BASE_URL}/rel_batiment_groupe_adresse", params={"cle_interop_adr": f"eq.{ban_id}", "limit": "2"}, timeout=6)
                if r1.status_code == 200 and r1.content.lstrip().startswith(b"["):
                    rels = orjson.loads(r1.content)
                    if rels and rels[0].get("batiment_groupe_id"):
                        bg_id = rels[0]["batiment_groupe_id"]
                        r2 = await session.get(f"{BDNB_BASE_URL}/batiment_groupe_complet", params={"batiment_groupe_id": f"eq.{bg_id}", "limit": "1"}, timeout=6)
                        if r2.status_code == 200 and r2.content.lstrip().startswith(b"["):
                            bgs = orjson.loads(r2.content)
                            if bgs:
                                bg = bgs[0]
                                nb_log = bg.get("ffo_bat_nb_log") or bg.get("nb_log")
                                nb_rnc = bg.get("nb_log_rnc") or 0
                                nb_tert = bg.get("nb_lot_tertiaire_rnc") or 0
                                pdl_gaz_pro = bg.get("nb_pdl_pro_dle_gaz_2020") or 0
                                conso_gaz_pro = bg.get("conso_pro_dle_gaz_2020") or 0
                                pdl_gaz_res = bg.get("nb_pdl_res_dle_gaz_2020") or 0
                                pm_owner = str(bg.get("l_denomination_proprietaire") or "").strip()
                                an_c = bg.get("annee_construction_dpe") or bg.get("ffo_bat_annee_construction") or bg.get("annee_construction")
                                mur = str(bg.get("ffo_bat_mat_mur_txt") or bg.get("mat_mur_txt") or "").strip()
                                dpe_b = str(bg.get("dpe_mix_arrete_classe_bilan_dpe") or bg.get("dpe_representatif_logement_classe_bilan_dpe") or "").strip().upper()
                                if dpe_b not in ("A", "B", "C", "D", "E", "F", "G"):
                                    dpe_b = ""
                                nrj_b = str(bg.get("dpe_mix_arrete_type_energie_chauffage") or bg.get("type_energie_chauffage") or "").strip()
                                s_geom = bg.get("ffo_bat_s_hab") or bg.get("s_geom_groupe") or bg.get("surface_emprise_sol")
                                sol_prod = bg.get("batenr_potentiel_prod_solaire_thermique_annuelle")

                                info = {
                                    "nb_log": int(nb_log) if isinstance(nb_log, (int, float)) else None,
                                    "nb_rnc": int(nb_rnc) if isinstance(nb_rnc, (int, float)) else 0,
                                    "is_pro_or_tert": (
                                        (isinstance(nb_tert, (int, float)) and nb_tert >= 1)
                                        or (isinstance(pdl_gaz_pro, (int, float)) and pdl_gaz_pro >= 1)
                                        or (isinstance(conso_gaz_pro, (int, float)) and conso_gaz_pro > 500)
                                    ),
                                    "is_social_or_pm": bool(pm_owner and SOCIAL_OR_CORP_OWNER_RE.search(pm_owner)),
                                    "has_res_gas": bool(isinstance(pdl_gaz_res, (int, float)) and pdl_gaz_res >= 1),
                                    "annee": int(an_c) if isinstance(an_c, (int, float)) and 1000 < an_c < 2030 else None,
                                    "mur": re.sub(r"[|%]+", " ", mur)[:20],
                                    "dpe": dpe_b,
                                    "nrj": re.sub(r"[|%]+", " ", nrj_b)[:22],
                                    "surf_est": int(round(float(s_geom))) if isinstance(s_geom, (int, float)) and 25 <= float(s_geom) <= 550 else None,
                                    "solaire_mwh": round(float(sol_prod), 1) if isinstance(sol_prod, (int, float)) and sol_prod > 0 else None,
                                }
            except Exception as e:
                self.api_errors[f"bdnb_{type(e).__name__}"] += 1
        self.bdnb_cache[ban_id] = info
        return info

    async def fetch_pre2021_dpe(self, session: AsyncSession, ban_label: str, cp: str) -> dict:
        if not ban_label or not cp:
            return {}
        adr_part = ban_label.split(cp)[0].strip(" ,;-")
        cache_k = (strip_accents(adr_part).lower(), cp)
        if cache_k in self.dpe_hist_cache:
            return self.dpe_hist_cache[cache_k]

        m_num = re.match(r"^(\d{1,4})\b\s*(.*)$", adr_part)
        num_s = m_num.group(1) if m_num else ""
        rest_s = m_num.group(2) if m_num else adr_part
        words = [w for w in re.split(r"\W+", strip_accents(rest_s).lower()) if len(w) >= 4 and w not in STREET_TYPES_STOP]
        res_h = {}
        if words:
            q_str = f'"{cp}" "{words[0]}"' + (f' "{num_s}"' if num_s else "")
            try:
                rh = await session.get(DPE_HIST_URL, params={"size": 5, "q": q_str}, timeout=6)
                if rh.status_code == 200:
                    for hit in orjson.loads(rh.content).get("results", []):
                        addr_hay = strip_accents(" ".join(
                            str(v) for k, v in hit.items()
                            if v is not None and not any(x in k.lower() for x in ("numero_dpe", "conso", "surface", "date", "coord", "score", "ges"))
                        )).lower()
                        if cp in addr_hay and words[0] in addr_hay and (not num_s or re.search(rf"(?<!\d){re.escape(num_s)}(?!\d)", addr_hay)):
                            bat_t = str(hit.get("tr002_type_batiment_description") or "").lower()
                            if "appartement" in bat_t or "immeuble" in bat_t or "collectif" in bat_t:
                                res_h = {"collectif": True}
                                break
                            cl = str(hit.get("classe_consommation_energie") or "").strip().upper()
                            sf = hit.get("surface_thermique_lot") or hit.get("surface_habitable")
                            an = hit.get("annee_construction")
                            if cl in ("A", "B", "C", "D", "E", "F", "G"):
                                res_h = {
                                    "dpe": cl,
                                    "surf": int(round(float(sf))) if isinstance(sf, (int, float)) and 20 <= sf <= 600 else None,
                                    "annee": int(an) if isinstance(an, (int, float)) and 1000 < an < 2025 else None,
                                }
                                break
            except Exception as e:
                self.api_errors[f"dpe_hist_{type(e).__name__}"] += 1
        self.dpe_hist_cache[cache_k] = res_h
        return res_h

    async def fetch_geodvf_mutation(self, session: AsyncSession, ban_id: str, ban_label: str, cp: str) -> dict:
        m_insee = re.match(r"^(\d{2}[0-9AB]\d{2})_", str(ban_id or ""))
        if not m_insee or not ban_label or not cp:
            return {}
        insee_c = m_insee.group(1)
        dept_c = insee_c[:2]
        if dept_c in ALSACE_MOSELLE_NO_DVF:
            return {}
        adr_part = ban_label.split(cp)[0].strip()
        m_n = re.match(r"^(\d{1,4})\b", adr_part)
        if not m_n:
            return {}
        target_num = m_n.group(1)
        voie_words = [w for w in re.split(r"\W+", strip_accents(adr_part).lower()) if len(w) >= 4 and not w.isdigit() and w not in STREET_TYPES_STOP]
        if not voie_words:
            return {}

        if insee_c not in self.dvf_commune_cache:
            async def _get_yr(yr: str):
                try:
                    rc = await session.get(f"{GEODVF_BASE_URL}/{yr}/communes/{dept_c}/{insee_c}.csv", timeout=4)
                    if rc.status_code == 200 and "id_mutation" in rc.text[:200]:
                        return list(csv.DictReader(io.StringIO(rc.text)))
                except Exception:
                    pass
                return []
            y24, y23 = await asyncio.gather(_get_yr("2024"), _get_yr("2023"))
            self.dvf_commune_cache[insee_c] = y24 + y23

        for d_row in self.dvf_commune_cache[insee_c]:
            if d_row.get("type_local") == "Maison" and str(d_row.get("adresse_numero") or "").strip() == target_num:
                nom_voie = strip_accents(str(d_row.get("adresse_nom_voie") or "")).lower()
                if any(w in nom_voie for w in voie_words):
                    sb = d_row.get("surface_reelle_bati")
                    st = d_row.get("surface_terrain")
                    return {
                        "date_vente": str(d_row.get("date_mutation") or "")[:10],
                        "surf_bati": int(round(float(sb))) if sb and sb.replace(".", "").isdigit() and float(sb) >= 25 else None,
                        "terrain_m2": int(round(float(st))) if st and st.replace(".", "").isdigit() and float(st) >= 50 else None,
                    }
        return {}

    async def check_thermal_cascade_v14(self, session: AsyncSession, ban_info: dict) -> dict:
        if not ban_info:
            return {"mode": "pas_de_dpe_post2021", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}

        b_id = ban_info.get("id_ban") or ""
        b_type = ban_info.get("type") or ""
        b_label = ban_info.get("label") or ""
        b_cp = ban_info.get("postcode") or ""

        bdnb = await self.fetch_bdnb_by_ban(session, b_id) if (b_id and b_type == "housenumber") else {}
        if (bdnb.get("nb_log") is not None and bdnb["nb_log"] >= 2) or bdnb.get("nb_rnc", 0) >= 2:
            return {"mode": "bdnb_collectif_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
        if bdnb.get("is_pro_or_tert"):
            return {"mode": "bdnb_pro_tertiaire_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
        if bdnb.get("is_social_or_pm"):
            return {"mode": "bdnb_hlm_social_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}

        is_1log_bdnb = (bdnb.get("nb_log") == 1)
        sol_tag = "Sol+" if (bdnb.get("solaire_mwh") and bdnb["solaire_mwh"] >= 10.0) else ""
        sel = "identifiant_ban,type_batiment,etiquette_dpe,surface_habitable_logement,type_energie_principale_chauffage,cout_chauffage,annee_construction,periode_construction"

        async def _finalize_house(mode_lbl: str, dpe_l: str, nrj_txt: str, surf_val, cout_val, an_val, is_exact: bool):
            if dpe_l in ("A", "B"):
                return {"mode": "dpe_ab_performant_exclu", "dpe": dpe_l, "chauff": "", "surf": None, "cout": None, "annee": an_val, "exact_1log": False, "recent_sale": False}
            if (not dpe_l or dpe_l == "?") and isinstance(an_val, int) and an_val >= 2013:
                return {"mode": "maison_neuve_rt2012_exclue", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": an_val, "exact_1log": False, "recent_sale": False}

            dvf = await self.fetch_geodvf_mutation(session, b_id, b_label, b_cp) if b_id else {}
            final_surf = surf_val or dvf.get("surf_bati") or bdnb.get("surf_est")
            recent_sale = bool(dvf.get("date_vente") and dvf["date_vente"] >= "2023-01-01")

            extras = []
            if cout_val:
                extras.append(f"~{cout_val} EUR/an")
            if an_val:
                extras.append(str(an_val)[:11])
            if dvf.get("terrain_m2"):
                extras.append(f"Jardin {dvf['terrain_m2']}m2")
            elif sol_tag:
                extras.append(sol_tag)
            if recent_sale:
                extras.append(f"Vente {dvf['date_vente'][:4]}")
            elif is_1log_bdnb:
                extras.append("1log")

            base_nrj = nrj_txt or ("Gaz res." if bdnb.get("has_res_gas") else (bdnb.get("nrj") or "Maison 1log"))
            base_nrj = re.sub(r"[|%]+", " ", base_nrj).strip()[:24]
            kept_ex = []
            for ex_item in extras:
                cand_str = f"{base_nrj} ({', '.join(kept_ex + [ex_item])})"
                if len(cand_str) <= 62:
                    kept_ex.append(ex_item)
            chauff_rich = re.sub(r"[|%]+", " ", f"{base_nrj} ({', '.join(kept_ex)})" if kept_ex else base_nrj)
            return {
                "mode": mode_lbl, "dpe": dpe_l or "?", "chauff": chauff_rich,
                "surf": final_surf, "cout": cout_val,
                "annee": an_val if isinstance(an_val, int) else None,
                "exact_1log": is_exact or is_1log_bdnb, "recent_sale": recent_sale,
            }

        if b_id and b_type == "housenumber":
            try:
                r = await session.get(ADEME_URL, params={"size": 8, "select": sel, "qs": f'identifiant_ban:"{b_id}"'}, timeout=6)
                if r.status_code == 200:
                    res = orjson.loads(r.content).get("results") or []
                    if res:
                        types = {str(x.get("type_batiment") or "").lower() for x in res}
                        if "appartement" in types or "immeuble" in types:
                            return {"mode": "collectif_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
                        m = res[0]
                        sf = m.get("surface_habitable_logement")
                        cout = m.get("cout_chauffage")
                        an_raw = m.get("annee_construction") or bdnb.get("annee") or m.get("periode_construction")
                        return await _finalize_house(
                            "exact_ban", str(m.get("etiquette_dpe") or "").strip().upper(),
                            str(m.get("type_energie_principale_chauffage") or "?"),
                            int(round(float(sf))) if isinstance(sf, (int, float)) and sf > 15 else None,
                            int(round(float(cout))) if isinstance(cout, (int, float)) and 100 <= cout <= 25000 else None,
                            int(an_raw) if isinstance(an_raw, (int, float)) else an_raw, True,
                        )
            except Exception as e:
                self.api_errors[f"ademe21_{type(e).__name__}"] += 1

        if b_type == "housenumber" and b_label and b_cp:
            hist = await self.fetch_pre2021_dpe(session, b_label, b_cp)
            if hist.get("collectif"):
                return {"mode": "collectif_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
            if hist.get("dpe"):
                nrj_h = bdnb.get("nrj") or ("Gaz res." if bdnb.get("has_res_gas") else "DPE pre-2021")
                return await _finalize_house("exact_ban", hist["dpe"], nrj_h, hist.get("surf"), None, hist.get("annee") or bdnb.get("annee"), True)

        if bdnb and (bdnb.get("dpe") or bdnb.get("annee") or is_1log_bdnb or bdnb.get("surf_est")):
            nrj_b = bdnb.get("nrj") or ("Gaz res." if bdnb.get("has_res_gas") else "")
            if not nrj_b and bdnb.get("mur") and bdnb["mur"].upper() not in ("INDETERMINE", "AUTRES"):
                nrj_b = f"Murs {bdnb['mur'].title()}"
            return await _finalize_house("exact_ban", bdnb.get("dpe") or "?", nrj_b, bdnb.get("surf_est"), None, bdnb.get("annee"), is_1log_bdnb)

        lon, lat = ban_info.get("lon"), ban_info.get("lat")
        if lon is not None and lat is not None and b_type in ("housenumber", "street", "locality"):
            try:
                r = await session.get(ADEME_URL, params={"size": 8, "select": sel, "geo_distance": f"{lon}:{lat}:45m"}, timeout=6)
                if r.status_code == 200:
                    res = orjson.loads(r.content).get("results") or []
                    if res:
                        types = {str(x.get("type_batiment") or "").lower() for x in res}
                        if "appartement" in types or "immeuble" in types:
                            return {"mode": "collectif_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
                        m = res[0]
                        sf = m.get("surface_habitable_logement")
                        cout = m.get("cout_chauffage")
                        an_raw = m.get("annee_construction") or m.get("periode_construction")
                        return await _finalize_house(
                            "rayon_120m", str(m.get("etiquette_dpe") or "").strip().upper(),
                            str(m.get("type_energie_principale_chauffage") or "?"),
                            int(round(float(sf))) if isinstance(sf, (int, float)) and sf > 15 else None,
                            int(round(float(cout))) if isinstance(cout, (int, float)) and 100 <= cout <= 25000 else None,
                            int(an_raw) if isinstance(an_raw, (int, float)) else an_raw, False,
                        )
            except Exception:
                pass

        return {"mode": "pas_de_dpe_post2021", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": is_1log_bdnb, "recent_sale": False}

    async def check_sirene_v13_is_pro(self, session: AsyncSession, addr_full: str, cp: str, person_name: str = ""):
        num_s, core_words = parse_address_for_sirene(addr_full, cp)
        clean_nm = re.sub(r"\b(M\.|Mme|Monsieur|Madame|et|Propriétaire)\b", "", person_name or "", flags=re.I).strip()
        if "—" in clean_nm:
            clean_nm = ""
        cache_k = (num_s, tuple(core_words[:2]), cp, strip_accents(clean_nm).lower()[:24])
        if cache_k in self.sirene_cache:
            return self.sirene_cache[cache_k]

        res_pro = (False, "")
        async with self.sirene_sem:
            if core_words:
                try:
                    r = await session.get(SIRENE_URL, params={"q": f"{num_s} {' '.join(core_words)}".strip(), "code_postal": cp, "per_page": 10}, timeout=7)
                    if r.status_code == 200:
                        for ent in orjson.loads(r.content).get("results", []):
                            if str(ent.get("etat_administratif") or "") != "A":
                                continue
                            for et in [ent.get("siege") or {}] + (ent.get("matching_etablissements") or []):
                                if str(et.get("code_postal") or "") != cp or str(et.get("etat_administratif") or "A") != "A":
                                    continue
                                et_num = str(et.get("numero_voie") or "").strip()
                                et_adr = strip_accents(f"{et.get('libelle_voie') or ''} {et.get('adresse') or ''}").lower()
                                if all(w in et_adr for w in core_words[:2]) and (not num_s or not et_num or et_num == num_s):
                                    res_pro = (True, f"ADR:{ent.get('nom_complet','')[:25]}")
                                    break
                            if res_pro[0]:
                                break
                except Exception as e:
                    self.api_errors[f"sirene_{type(e).__name__}"] += 1

            if not res_pro[0] and clean_nm:
                nm_toks = [strip_accents(t).lower() for t in re.split(r"\W+", clean_nm) if len(t) >= 3]
                if nm_toks:
                    surname = nm_toks[-1]
                    try:
                        r2 = await session.get(SIRENE_URL, params={"q": clean_nm, "code_postal": cp, "per_page": 6}, timeout=7)
                        if r2.status_code == 200:
                            for ent in orjson.loads(r2.content).get("results", []):
                                if str(ent.get("etat_administratif") or "") != "A":
                                    continue
                                hay_nom = strip_accents(str(ent.get("nom_complet") or "")).lower()
                                dirs = " ".join(strip_accents(f"{d.get('prenoms','')} {d.get('nom','')}").lower() for d in (ent.get("dirigeants") or []))
                                if len(nm_toks) >= 2 and all(t in (hay_nom + " " + dirs) for t in nm_toks[:2]):
                                    res_pro = (True, "NOM_PRO")
                                    break
                                if len(nm_toks) == 1 and len(surname) >= 4 and surname in hay_nom:
                                    if str(ent.get("nature_juridique") or "") == "1000" or ent.get("est_association"):
                                        res_pro = (True, "EI_ASSO")
                                        break
                    except Exception:
                        pass
            await asyncio.sleep(0.08)

        self.sirene_cache[cache_k] = res_pro
        return res_pro

    async def geocode_ban(self, session: AsyncSession, street_txt: str, cp: str, commune_hint: str):
        r = None
        for attempt in range(2):
            try:
                r = await session.get(BAN_URL, params={"q": f"{street_txt} {cp}".strip(), "postcode": cp, "limit": 1}, timeout=7 + attempt * 3)
                break
            except Exception as e:
                if attempt == 1:
                    self.api_errors[f"ban_{type(e).__name__}"] += 1
                    return None
                await asyncio.sleep(0.4)
        try:
            feats = (orjson.loads(r.content).get("features") or []) if (r and r.status_code == 200) else []
            if not feats and commune_hint:
                r2 = await session.get(BAN_URL, params={"q": f"{street_txt} {commune_hint}", "limit": 1}, timeout=6)
                feats = (orjson.loads(r2.content).get("features") or []) if r2.status_code == 200 else []
            if feats:
                f0 = feats[0]
                p = f0.get("properties") or {}
                coords = (f0.get("geometry") or {}).get("coordinates") or [None, None]
                res_cp = str(p.get("postcode") or "")
                score = float(p.get("score") or 0.0)
                if res_cp in self.cp_info and res_cp not in EXCLUDED_URBAN_CPS and score >= 0.56:
                    return {
                        "id_ban": str(p.get("id") or ""),
                        "label": str(p.get("label") or ""),
                        "city": str(p.get("city") or ""),
                        "postcode": res_cp,
                        "type": str(p.get("type") or ""),
                        "lon": coords[0],
                        "lat": coords[1],
                    }
        except Exception as e:
            self.api_errors[f"ban_{type(e).__name__}"] += 1
        return None

    async def resolve_redirect_url(self, session: AsyncSession, url: str) -> str:
        low = url.lower()
        if "google.com/goto" not in low and "google.fr/url" not in low and "google.com/url" not in low:
            return url
        try:
            r = await session.get(url, timeout=6, allow_redirects=False)
            loc = r.headers.get("location") or ""
            if loc.startswith("http"):
                return loc
        except Exception:
            pass
        return url

    def extract_units_dom(self, html_str: str):
        deobf_html = deobfuscate_html_inline(html_str)
        tr = LexborHTMLParser(deobf_html)
        head_txt = f"{node_txt(tr.css_first('title'))} | {node_txt(tr.css_first('h1'))}"
        if PAGE_TITLE_VETO_RE.search(head_txt):
            self.funnel["rej_page_titre_b2b_tour"] += 1
            return []
        for bad in tr.css("script, style, noscript, nav, footer, svg, header"):
            bad.decompose()
        body_txt = tr.body.text(separator="\n", strip=True) if tr.body else ""
        all_cps = [c for c in H1H2_CP_RE.findall(body_txt[:22000]) if c in self.cp_info and self.cp_info[c]["is_pav"]]
        doc_cp = ""
        if all_cps:
            top_c, top_n = Counter(all_cps).most_common(1)[0]
            if len(set(all_cps)) == 1 or top_n >= max(3, int(0.75 * len(all_cps))):
                doc_cp = top_c

        units, seen = [], set()
        for sel in ("tr", "li", "article", "dd", "p", "div"):
            for node in tr.css(sel):
                txt = normalize_obfuscated_text_unit(node_txt(node))
                if 24 <= len(txt) <= 420 and PHONE_RE.search(txt) and len(PHONE_RE.findall(txt)) <= 2:
                    if doc_cp and not H1H2_CP_RE.search(txt) and STREET_RE.search(txt):
                        txt = f"{txt} [{doc_cp}]"
                    if txt[:110] not in seen:
                        seen.add(txt[:110])
                        units.append(txt)
        return units

    def extract_units_pdf(self, raw_bytes: bytes):
        units = []
        try:
            doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
            nb_pages = len(doc)
            if nb_pages == 0:
                doc.close()
                return []
            if PAGE_TITLE_VETO_RE.search(doc[0].get_text("text")[:800]):
                self.funnel["rej_page_titre_b2b_tour"] += 1
                doc.close()
                return []
            sample_txt = "\n".join(doc[i].get_text("text") for i in range(min(nb_pages, 10)))
            if len(sample_txt.strip()) < 50 and nb_pages <= 4 and self.has_tesseract:
                ocr_lines = []
                for pno in range(min(nb_pages, 3)):
                    pix = doc[pno].get_pixmap(dpi=180)
                    proc = subprocess.run(["tesseract", "stdin", "stdout", "-l", "fra", "--psm", "6"], input=pix.tobytes("png"), capture_output=True, timeout=12)
                    page_ocr = proc.stdout.decode("utf-8", errors="replace")
                    if pno == 0 and PAGE_TITLE_VETO_RE.search(page_ocr[:800]):
                        doc.close()
                        return []
                    ocr_lines.extend(ln.strip() for ln in page_ocr.splitlines() if ln.strip())
                    self.funnel["ocr_pages_lues"] += 1
                full_ocr = "\n".join(ocr_lines)
                all_cps_o = [c for c in H1H2_CP_RE.findall(full_ocr) if c in self.cp_info and self.cp_info[c]["is_pav"]]
                doc_cp_o = Counter(all_cps_o).most_common(1)[0][0] if len(set(all_cps_o)) == 1 else ""
                for idx_l, ln in enumerate(ocr_lines):
                    if PHONE_RE.search(ln):
                        win = normalize_obfuscated_text_unit(" | ".join(ocr_lines[max(0, idx_l - 1):min(len(ocr_lines), idx_l + 2)])[:440])
                        if len(PHONE_RE.findall(win)) <= 2:
                            if doc_cp_o and not H1H2_CP_RE.search(win) and STREET_RE.search(win):
                                win = f"{win} [{doc_cp_o}]"
                            units.append(win)
                doc.close()
                return units

            all_cps = [c for c in H1H2_CP_RE.findall(sample_txt) if c in self.cp_info and self.cp_info[c]["is_pav"]]
            doc_cp = ""
            if all_cps:
                top_c, top_n = Counter(all_cps).most_common(1)[0]
                if len(set(all_cps)) == 1 or top_n >= max(3, int(0.75 * len(all_cps))):
                    doc_cp = top_c
            for pno in range(min(nb_pages, 25)):
                blocks = [b for b in doc[pno].get_text("blocks") if b[6] == 0 and b[4].strip()]
                blocks.sort(key=lambda b: (round(b[1] / 12.0), b[0]))
                for idx, b in enumerate(blocks):
                    txt = normalize_obfuscated_text_unit(" ".join(b[4].split()))
                    if PHONE_RE.search(txt):
                        if len(txt) < 38 and idx > 0 and abs(blocks[idx - 1][1] - b[1]) < 14:
                            txt = normalize_obfuscated_text_unit(" ".join(blocks[idx - 1][4].split()) + " | " + txt)
                        if 22 <= len(txt) <= 440 and len(PHONE_RE.findall(txt)) <= 2:
                            if doc_cp and not H1H2_CP_RE.search(txt) and STREET_RE.search(txt):
                                txt = f"{txt} [{doc_cp}]"
                            units.append(txt)
            doc.close()
        except Exception:
            return []
        return units

    async def save_owner(self, owner: dict, origin_bucket: str) -> bool:
        tel_e164 = owner["telephone_e164"]
        if tel_e164 in self.phone_index:
            return False
        self.phone_index.add(tel_e164)
        ban_root = str(owner.get("unique_ban_key") or "").split("#")[0]
        if ban_root and not ban_root.startswith(("RA_", "H12_", "NA")):
            self.ban_root_index.add(ban_root)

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
            "operateur_statut": owner["operateur_statut"],
            "telephones_secondaires": owner["telephones_secondaires"],
            "email_trouve": owner["email_trouve"] or None,
            "email_mx_valide": bool(owner["email_trouve"]) if owner["email_trouve"] else None,
            "emails_secondaires": owner["emails_secondaires"],
            "score_confiance": owner["score_confiance"],
            "source_matching": f"piste_b_v142_h1h2:{owner['canal']}",
            "notes_audit": owner["notes_audit"],
        }
        use_cols = [k for k in insert_map.keys() if k in self.pmc_cols]
        await self.db_q(
            f'INSERT INTO "{TARGET_SCHEMA}"."poc_matching_contacts" ({", ".join(chr(34)+c+chr(34) for c in use_cols)}) VALUES ({", ".join(["%s"]*len(use_cols))}) ON CONFLICT (id_ban) DO NOTHING;',
            [insert_map[c] for c in use_cols],
        )
        if origin_bucket == "118000":
            self.saved_118000.append(owner)
        else:
            self.saved_searchapi.append(owner)
        return True

    async def qualify_and_save_candidate(
        self, session: AsyncSession, origin_bucket: str, canal: str, main_ph: dict, sec_phones: str,
        prim_mail: str, sec_mails: str, street_str: str, cp: str,
        disp_name: str, sirene_nm_q: str, final_url: str,
        require_housenumber: bool = False, has_civility: bool = False
    ) -> bool:
        e164 = main_ph["e164"]
        if e164 in self.phone_index or e164 in self.in_flight_phones:
            self.funnel["dej_en_base_ou_ra"] += 1
            return False
        self.in_flight_phones.add(e164)

        async with self.qual_sem:
            try:
                arcep_ok, op_statut, arcep_cat = self.arcep.classify(main_ph["digits"])
                if not arcep_ok:
                    self.funnel["rej_arcep_voip_ou_invalide"] += 1
                    return False

                if disp_name and ROLE_OR_PRO_NAME_RE.search(disp_name):
                    self.funnel["rej_nom_pro_asso"] += 1
                    return False

                if prim_mail:
                    ok_m, prim_mail, rsn_m = validate_personal_email(prim_mail, has_civility_in_block=has_civility)
                    if not ok_m:
                        self.funnel[f"rej_{rsn_m}"] += 1
                        return False
                    if not await self.check_mx(prim_mail):
                        self.funnel["rej_mx_invalide"] += 1
                        return False

                c_meta = self.cp_info.get(cp)
                if not c_meta:
                    self.funnel["rej_cp_hors_h1h2"] += 1
                    return False

                ban = await self.geocode_ban(session, street_str, cp, c_meta["main_commune"])
                if not ban:
                    self.funnel["rej_ban_introuvable"] += 1
                    return False
                if ban["id_ban"] and ban["id_ban"] in self.ban_root_index:
                    self.funnel["dej_batiment_id_ban_connu"] += 1
                    return False
                if require_housenumber and ban["type"] != "housenumber":
                    self.funnel["rej_sans_numero_rue"] += 1
                    return False

                cp_f = ban["postcode"]
                if cp_f not in self.cp_info or cp_f in EXCLUDED_URBAN_CPS:
                    self.funnel["rej_ville_dense"] += 1
                    return False
                c_meta = self.cp_info[cp_f]
                commune_f = ban["city"] or c_meta["main_commune"] or "France"
                is_pav_c, pct_efg_c = self.is_commune_pav(cp_f, commune_f)
                pct_efg = pct_efg_c if pct_efg_c > 0 else c_meta["pct_efg"]

                therm = await self.check_thermal_cascade_v14(session, ban)
                if therm["mode"].endswith("_exclu") or therm["mode"].endswith("_exclue"):
                    self.funnel[f"rej_{therm['mode']}"] += 1
                    return False
                if not is_pav_c and not therm["exact_1log"]:
                    self.funnel["rej_ville_dense"] += 1
                    return False

                is_pro, _ = await self.check_sirene_v13_is_pro(session, ban["label"], cp_f, sirene_nm_q or disp_name)
                if is_pro:
                    self.funnel["rej_sirene_v13_pro"] += 1
                    return False

                nom_final = disp_name or f"Propriétaire — {commune_f}"
                score = compute_energy_priority_score(
                    tel_kind=main_ph["kind"], arcep_cat=arcep_cat, has_email=bool(prim_mail),
                    has_named_owner=bool(disp_name), dpe_letter=therm["dpe"], chauff_raw=therm["chauff"],
                    cout_eur=therm["cout"], annee_bati=therm["annee"], exact_1log=therm["exact_1log"],
                )
                if therm.get("recent_sale"):
                    if main_ph["kind"] != "mobile" and not prim_mail:
                        score = max(25.0, round(score - 14.0, 1))
                    elif main_ph["kind"] == "mobile":
                        score = min(100.0, round(score + 5.0, 1))

                if therm["dpe"]:
                    sf_s = f"{therm['surf']}m2" if therm["surf"] else "?m2"
                    ademe_str = f"ADEME=[{therm['mode']}] DPE {therm['dpe']} | {therm['chauff'] or '?'} | {sf_s}"
                else:
                    ademe_str = "ADEME=pas_de_dpe_post2021"

                notes_audit = f"BAN={ban['id_ban'] or 'NA'} | {ademe_str} | {commune_f} ({pct_efg}%) | {final_url[:260]}"
                saved = await self.save_owner({
                    "unique_ban_key": f"{ban['id_ban'] or ('H12_' + cp_f)}#{main_ph['digits'][-6:]}",
                    "canal": canal,
                    "zone_climatique": c_meta["zone"],
                    "offre_prioritaire": c_meta["offre"],
                    "code_dept": c_meta["dept"],
                    "code_postal": cp_f,
                    "nom_trouve": nom_final,
                    "adresse_complete": ban["label"],
                    "telephone_brut": main_ph["pretty"],
                    "telephone_e164": main_ph["e164"],
                    "type_telephone": main_ph["kind"],
                    "operateur_statut": op_statut,
                    "telephones_secondaires": sec_phones,
                    "email_trouve": prim_mail,
                    "emails_secondaires": sec_mails,
                    "score_confiance": score,
                    "notes_audit": notes_audit,
                    "ademe_str": ademe_str,
                }, origin_bucket)
                if saved:
                    self.funnel[f"retenus_{origin_bucket}"] += 1
                return saved
            finally:
                self.in_flight_phones.discard(e164)

    async def run_open_source_118000_h1h2(self, session: AsyncSession) -> float:
        """Passe Open Source 118000.fr sur les 83 departements H1+H2 (1 requete localisee par departement = 83 appels a 0 credit)."""
        t0 = time.perf_counter()
        todo = await self.db_q(
            f"""
            SELECT id, dept_hint, where_hint, who_query
            FROM "{TARGET_SCHEMA}"."file_118000_h1h2"
            WHERE statut = 'PENDING'
            ORDER BY ordre_exec ASC, id ASC
            LIMIT %s;
            """,
            [len(self.h1h2_depts)],
        )
        sem_118 = asyncio.Semaphore(8)

        async def _fetch_who(row_q):
            qid = row_q["id"]
            async with sem_118:
                try:
                    r = await session.get(
                        "https://www.118000.fr/search",
                        params={"who": row_q["who_query"], "where": row_q["where_hint"], "part": "1"},
                        timeout=8,
                        allow_redirects=True,
                    )
                    if r.status_code != 200:
                        return qid, []
                    tr = LexborHTMLParser(r.text)
                    found = []
                    for sc in tr.css('script[type="application/ld+json"]'):
                        raw_j = sc.text(strip=True)
                        if "ItemList" not in raw_j:
                            continue
                        data = orjson.loads(raw_j)
                        for g in data.get("@graph", [data]):
                            if isinstance(g, dict) and g.get("@type") == "ItemList":
                                for el in g.get("itemListElement", []):
                                    item = (el.get("item") if isinstance(el, dict) else None) or {}
                                    if item.get("@type") != "Person":
                                        continue
                                    adr = item.get("address") or {}
                                    cp = str(adr.get("postalCode") or "").strip()
                                    if cp not in self.cp_info or not self.cp_info[cp]["is_pav"]:
                                        continue
                                    st = str(adr.get("streetAddress") or "").strip()
                                    nm = str(item.get("name") or "").strip()
                                    tel = str(item.get("telephone") or "").strip()
                                    if st and tel and re.match(r"^\d{1,4}\s+", st):
                                        found.append((nm, tel, st, cp, str(item.get("@id") or "https://www.118000.fr")))
                    await asyncio.sleep(0.12)
                    return qid, found
                except Exception as e:
                    self.api_errors[f"118000_{type(e).__name__}"] += 1
                    return qid, []

        fetched = await asyncio.gather(*[_fetch_who(rq) for rq in todo])

        # Selection diversifiee sur les 83 departements : 100% des mobiles 06/07 en priorite, puis round-robin par departement sur les fixes
        mobiles_118 = []
        fixes_by_dept = {d: [] for d in self.h1h2_depts}
        seen_raw_e164 = set()
        done_ids = []

        for qid, hits in fetched:
            done_ids.append(qid)
            for nm, tel, st, cp, ref_url in hits:
                np = norm_phone(tel)
                if not np or np["e164"] in seen_raw_e164 or np["e164"] in self.phone_index:
                    continue
                if not nm or len(nm) < 3 or (re.match(r"^[A-Z]{4,}$", nm) and not re.search(r"[AEIOUY]", nm)):
                    continue
                if ROLE_OR_PRO_NAME_RE.search(nm) or BLOCK_VETO_RE.search(nm + " " + st):
                    self.funnel["rej_118000_pro_nom"] += 1
                    continue
                seen_raw_e164.add(np["e164"])
                nm_pretty = " ".join(w.capitalize() if len(w) > 2 else w.upper() for w in nm.split()) if nm.isupper() else nm
                cand_obj = (np, nm_pretty[:55], nm, st, cp, ref_url)
                if np["kind"] == "mobile":
                    mobiles_118.append(cand_obj)
                else:
                    dp = self.cp_info[cp]["dept"]
                    fixes_by_dept.setdefault(dp, []).append(cand_obj)

        selected_cands = list(mobiles_118)
        while len(selected_cands) < MAX_118000_CANDIDATES_PER_RUN and any(fixes_by_dept.values()):
            for dp in self.h1h2_depts:
                if fixes_by_dept.get(dp) and len(selected_cands) < MAX_118000_CANDIDATES_PER_RUN:
                    selected_cands.append(fixes_by_dept[dp].pop(0))

        print(
            f"  [Open Source 118000.fr] {len(todo)} depts H1+H2 interroges -> {len(seen_raw_e164)} candidats bruts "
            f"(dont {len(mobiles_118)} mobiles 06/07) -> Qualification parallele BDNB/ADEME/SIRENE sur {len(selected_cands)} candidats..."
        )

        await asyncio.gather(*[
            self.qualify_and_save_candidate(
                session=session, origin_bucket="118000", canal="V142_118000_H1H2",
                main_ph=c[0], sec_phones="", prim_mail="", sec_mails="",
                street_str=c[3], cp=c[4], disp_name=c[1], sirene_nm_q=c[2],
                final_url=c[5], require_housenumber=True, has_civility=True,
            )
            for c in selected_cands
        ])

        if done_ids:
            ph = ", ".join(["%s"] * len(done_ids))
            await self.db_q(f'UPDATE "{TARGET_SCHEMA}"."file_118000_h1h2" SET statut = \'DONE\', tested_at = CURRENT_TIMESTAMP WHERE id IN ({ph});', done_ids)

        return round(time.perf_counter() - t0, 1)

    async def order_searchapi_keys(self, session: AsyncSession) -> list:
        """Ne retient que les cles avec solde reel > 0 et sanctuarise 25 credits SEO sur la cle de secours."""
        seo_primary_key = (os.environ.get("SEARCH_API_KEY_FALLBACK") or "").strip()
        usable_keys = []
        max_usable_total = 0
        for idx, k in enumerate(self.candidate_keys, 1):
            masked = f"...{k[-4:]}" if len(k) >= 6 else "cle"
            reserve_floor = 25 if (seo_primary_key and k == seo_primary_key) else 0
            try:
                r = await session.get("https://www.searchapi.io/api/v1/me", params={"api_key": k}, timeout=8)
                if r.status_code == 200:
                    acc = (orjson.loads(r.content).get("account") or {})
                    rem = int(acc.get("remaining_credits") or acc.get("remaining_searches") or 0)
                    avail = max(0, rem - reserve_floor)
                    print(f"  [SearchAPI] Cle #{idx} ({masked}) : solde={rem} | reserve_SEO={reserve_floor} -> utilisable_H1H2={avail}")
                    if avail > 0:
                        usable_keys.append(k)
                        max_usable_total += avail
                elif r.status_code not in (401, 403, 429):
                    usable_keys.append(k)
                    max_usable_total += self.max_credits
            except Exception:
                usable_keys.append(k)
                max_usable_total += self.max_credits
        if usable_keys:
            self.max_credits = min(self.max_credits, max_usable_total)
        else:
            print("  [SearchAPI] Solde utilisable = 0 -> mode 100% Open Source 118000.fr (file SERP preservee).")
        return usable_keys

    async def run_searchapi_prod_h1h2(self, session: AsyncSession, initial_pool: int) -> tuple:
        t0 = time.perf_counter()
        ordered_keys = await self.order_searchapi_keys(session)
        if not ordered_keys or self.max_credits <= 0:
            return 0, 0, 0, 0.0

        active_key = ordered_keys.pop(0)
        pending = await self.db_q(
            f"""
            SELECT id, canal, code_dept, query_text, start_offset
            FROM "{TARGET_SCHEMA}"."file_queries_h1h2_proprio"
            WHERE statut = 'PENDING'
            ORDER BY ordre_exec ASC, id ASC
            LIMIT %s;
            """,
            [self.max_credits + 15],
        )

        credits_used = 0
        productive_queries = 0
        visited_urls = set()
        fetch_sem = asyncio.Semaphore(14)
        q_idx = 0
        comfort_pool_target = TARGET_DAILY_LOT + 85

        while q_idx < len(pending) and credits_used < self.max_credits:
            current_pool = initial_pool + len(self.saved_118000) + len(self.saved_searchapi)
            if credits_used >= 25 and current_pool >= comfort_pool_target:
                print(f"  [STOP CONFORT H1+H2] Pool={current_pool} (>= {comfort_pool_target}) atteint en {credits_used} credits.")
                break

            q_item = pending[q_idx]
            q_idx += 1
            q_id = q_item["id"]
            canal = str(q_item["canal"])
            q_txt = str(q_item["query_text"])
            start_off = int(q_item.get("start_offset") or 0)

            params_sa = {"engine": "google", "q": q_txt, "gl": "fr", "hl": "fr", "num": 20, "api_key": active_key}
            if start_off > 0:
                params_sa["start"] = start_off

            try:
                r_sa = await session.get(SEARCHAPI_URL, params=params_sa, timeout=25)
                if r_sa.status_code == 429:
                    await asyncio.sleep(2.0)
                    r_sa = await session.get(SEARCHAPI_URL, params=params_sa, timeout=25)
                if r_sa.status_code in (401, 402, 403, 429):
                    self.api_errors[f"searchapi_http_{r_sa.status_code}"] += 1
                    if ordered_keys:
                        active_key = ordered_keys.pop(0)
                        print(f"  [SearchAPI] Bascule automatique sur cle de secours (...{active_key[-4:]})...")
                        q_idx -= 1
                        await asyncio.sleep(1.0)
                        continue
                    print(f"  [STOP SEARCHAPI] Quota/Limite atteint (HTTP {r_sa.status_code}) -> file PENDING preservee.")
                    break
                if r_sa.status_code != 200:
                    self.api_errors[f"searchapi_http_{r_sa.status_code}"] += 1
                    continue
                credits_used += 1
                org = orjson.loads(r_sa.content).get("organic_results") or []
            except Exception as e:
                self.api_errors[f"searchapi_{type(e).__name__}"] += 1
                continue

            async def _prep_and_fetch(item):
                raw_lnk = str(item.get("link") or "").strip()
                tit = str(item.get("title") or "").strip()
                snp = str(item.get("snippet") or "").strip()
                if not raw_lnk:
                    return "", []
                resolved_u = await self.resolve_redirect_url(session, raw_lnk)
                ul = resolved_u.lower()
                if any(sd in ul for sd in SKIP_DOMAINS) or URL_VETO_RE.search(ul) or PAGE_TITLE_VETO_RE.search(tit):
                    self.funnel["rej_url_b2b_asso_tour"] += 1
                    return resolved_u, []
                snp_norm = normalize_obfuscated_text_unit(f"{tit} | {snp}")
                if resolved_u in visited_urls:
                    return resolved_u, ([snp_norm] if snp and PHONE_RE.search(snp_norm) else [])
                visited_urls.add(resolved_u)

                units = [snp_norm] if snp and PHONE_RE.search(snp_norm) else []
                final_u = resolved_u
                async with fetch_sem:
                    try:
                        rf = await session.get(resolved_u, timeout=7, allow_redirects=True)
                        final_u = str(rf.url)
                        fl = final_u.lower()
                        if any(sd in fl for sd in SKIP_DOMAINS) or URL_VETO_RE.search(fl):
                            self.funnel["rej_url_b2b_asso_tour"] += 1
                            return final_u, []
                        if rf.status_code < 400 and rf.content:
                            raw_b = rf.content[:2_600_000]
                            ctype = (rf.headers.get("content-type") or "").lower()
                            if raw_b.lstrip()[:6].startswith(b"%PDF-"):
                                units.extend(self.extract_units_pdf(raw_b))
                            elif "html" in ctype or "text" in ctype or not ctype:
                                units.extend(self.extract_units_dom(raw_b.decode("utf-8", errors="replace")))
                    except Exception:
                        self.funnel["crawl_timeout_ou_403"] += 1
                return final_u, units

            pages_out = await asyncio.gather(*[_prep_and_fetch(it) for it in org[:14]])

            cands_to_qualify = []
            seen_q_phones = set()
            for final_u, units in pages_out:
                if not final_u or not units:
                    continue
                for blk in units:
                    raw_phs = PHONE_RE.findall(blk)
                    if not raw_phs:
                        continue
                    if BLOCK_VETO_RE.search(blk):
                        self.funnel["rej_bloc_b2b_asso_tour_coll"] += 1
                        continue
                    cps = [c for c in H1H2_CP_RE.findall(blk) if c in self.cp_info]
                    if not cps or cps[0] in EXCLUDED_URBAN_CPS:
                        self.funnel["rej_cp_hors_h1h2_ou_dense"] += 1
                        continue
                    cp = cps[0]

                    parsed_phs, seen_d = [], set()
                    for rp in raw_phs:
                        np = norm_phone(rp)
                        if np and np["digits"] not in seen_d:
                            seen_d.add(np["digits"])
                            parsed_phs.append(np)
                    if not parsed_phs:
                        continue
                    parsed_phs.sort(key=lambda x: 0 if x["kind"] == "mobile" else 1)
                    main_ph = parsed_phs[0]
                    if main_ph["e164"] in self.phone_index or main_ph["e164"] in seen_q_phones:
                        continue

                    blk_clean = re.sub(r"\[\d{5}\]", "", blk).strip()
                    m_st = STREET_RE.search(blk_clean)
                    if not m_st:
                        self.funnel["rej_sans_rue"] += 1
                        continue
                    street_str = re.sub(r"\s+", " ", ((m_st.group(1) or "") + m_st.group(2)).strip(" ,.-"))[:68]
                    has_civ = bool(CIV_NAME_RE.search(blk_clean))

                    raw_mails = EMAIL_RE.findall(blk_clean)
                    valid_mails = []
                    bad_mail = False
                    for em in raw_mails:
                        ok_m, clean_m, rsn_m = validate_personal_email(em, has_civility_in_block=has_civ)
                        if not ok_m:
                            self.funnel[f"rej_{rsn_m}"] += 1
                            bad_mail = True
                            break
                        if clean_m and clean_m not in valid_mails:
                            valid_mails.append(clean_m)
                    if bad_mail:
                        continue
                    prim_mail = valid_mails[0] if valid_mails else ""
                    disp_name, sirene_nm = clean_person_name(blk_clean, prim_mail)

                    seen_q_phones.add(main_ph["e164"])
                    cands_to_qualify.append((
                        main_ph, " / ".join(p["pretty"] for p in parsed_phs[1:3]),
                        prim_mail, " / ".join(valid_mails[1:3]),
                        street_str, cp, disp_name, sirene_nm, final_u, has_civ
                    ))

            qual_results = await asyncio.gather(*[
                self.qualify_and_save_candidate(
                    session=session, origin_bucket="searchapi", canal=canal,
                    main_ph=cq[0], sec_phones=cq[1], prim_mail=cq[2], sec_mails=cq[3],
                    street_str=cq[4], cp=cq[5], disp_name=cq[6], sirene_nm_q=cq[7],
                    final_url=cq[8], require_housenumber=False, has_civility=cq[9],
                )
                for cq in cands_to_qualify
            ]) if cands_to_qualify else []

            q_retained = sum(1 for ok in qual_results if ok)
            if q_retained > 0:
                productive_queries += 1

            if q_id > 0:
                await self.db_q(
                    f"""UPDATE "{TARGET_SCHEMA}"."file_queries_h1h2_proprio" SET statut = 'DONE', nb_retenus = %s, tested_at = CURRENT_TIMESTAMP WHERE id = %s;""",
                    [q_retained, q_id],
                )
            if start_off == 0 and q_retained >= 2:
                await self.db_q(
                    f"""
                    INSERT INTO "{TARGET_SCHEMA}"."file_queries_h1h2_proprio"
                        (ordre_exec, canal, code_dept, query_text, start_offset)
                    VALUES (1, %s, %s, %s, 20)
                    ON CONFLICT (query_text, start_offset) DO NOTHING;
                    """,
                    [canal, str(q_item["code_dept"]), q_txt],
                )
                pending.insert(q_idx, {"id": -1, "canal": canal, "code_dept": q_item["code_dept"], "query_text": q_txt, "start_offset": 20})

            if credits_used % 10 == 0:
                print(f"  [{credits_used:3d}/{self.max_credits} cr SearchAPI] +{len(self.saved_searchapi)} maisons SERP | Cumul={len(self.saved_118000)+len(self.saved_searchapi)}")
            await asyncio.sleep(0.35)

        return credits_used, productive_queries, len(visited_urls), round(time.perf_counter() - t0, 1)

    async def count_today_and_buffer(self, today_str: str):
        rows = await self.db_q(
            f"""
            SELECT
                COUNT(*) FILTER (WHERE lot_date = %s::date) AS lot_jour,
                COUNT(*) FILTER (WHERE lot_date IS NULL) AS tampon_h1h2
            FROM "{TARGET_SCHEMA}"."poc_matching_contacts"
            WHERE statut_cible = 'PARTICULIER_PUR'
              AND telephone_e164 IS NOT NULL;
            """,
            [today_str],
        )
        r = rows[0] if rows else {}
        return int(r.get("lot_jour") or 0), int(r.get("tampon_h1h2") or 0)

    async def allocate_daily_lot_and_log(self, today_str: str, credits_used: int, t_start: float):
        lot_now, _ = await self.count_today_and_buffer(today_str)
        need = max(0, TARGET_DAILY_LOT - lot_now)

        if need > 0:
            buf_rows = await self.db_q(
                f"""
                SELECT telephone_e164, code_dept
                FROM "{TARGET_SCHEMA}"."poc_matching_contacts"
                WHERE lot_date IS NULL
                  AND statut_cible = 'PARTICULIER_PUR'
                  AND telephone_e164 IS NOT NULL
                ORDER BY score_confiance DESC, CASE WHEN type_telephone = 'mobile' THEN 0 ELSE 1 END;
                """
            )
            by_d = {}
            for r in buf_rows:
                by_d.setdefault(str(r["code_dept"]), []).append(str(r["telephone_e164"]))

            chosen = []
            dept_keys = list(by_d.keys())
            while len(chosen) < need and any(by_d.values()):
                for d in dept_keys:
                    if by_d[d] and len(chosen) < need:
                        chosen.append(by_d[d].pop(0))

            if chosen:
                ph = ", ".join(["%s"] * len(chosen))
                await self.db_q(
                    f"""UPDATE "{TARGET_SCHEMA}"."poc_matching_contacts" SET lot_date = %s::date WHERE telephone_e164 IN ({ph}) AND lot_date IS NULL;""",
                    [today_str] + chosen,
                )

        st = (await self.db_q(
            f"""
            SELECT
                COUNT(*) FILTER (WHERE lot_date = %s::date) AS total_jour,
                COUNT(*) FILTER (WHERE lot_date = %s::date AND type_telephone = 'mobile') AS nb_mobiles,
                COUNT(*) FILTER (WHERE lot_date = %s::date AND email_trouve IS NOT NULL AND email_trouve <> '') AS nb_emails,
                COUNT(*) FILTER (WHERE lot_date = %s::date AND notes_audit ~ 'DPE [EFG]') AS nb_dpe_efg,
                COUNT(DISTINCT code_dept) FILTER (WHERE lot_date = %s::date) AS nb_depts_lot,
                COUNT(*) FILTER (WHERE lot_date IS NULL) AS tampon_restant
            FROM "{TARGET_SCHEMA}"."poc_matching_contacts"
            WHERE statut_cible = 'PARTICULIER_PUR';
            """,
            [today_str, today_str, today_str, today_str, today_str],
        ))[0]

        rem_q = await self.db_q(
            f"""SELECT COUNT(*) AS nb FROM "{TARGET_SCHEMA}"."file_queries_h1h2_proprio" WHERE statut = 'PENDING';"""
        )
        restant_web = int((rem_q[0]["nb"] if rem_q else 0) or 0)
        duree = round(time.time() - t_start, 1)
        rep_str = (
            f"SERP:{len(self.saved_searchapi)}, 118000:{len(self.saved_118000)} | "
            f"Depts:{st['nb_depts_lot']} | Tampon:{st['tampon_restant']}"
        )

        if "run_date" in self.jcq_cols:
            await self.db_q(
                f"""
                INSERT INTO "{TARGET_SCHEMA}"."journal_collecte_quotidienne" (
                    run_date, total_jour, nb_mobiles, nb_emails, nb_dpe_efg,
                    credits_searchapi, repartition_sources, restant_web_queries,
                    restant_cp_maps, duree_sec, updated_at
                ) VALUES (%s::date, %s, %s, %s, %s, %s, %s, %s, 0, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (run_date) DO UPDATE SET
                    total_jour = EXCLUDED.total_jour,
                    nb_mobiles = EXCLUDED.nb_mobiles,
                    nb_emails = EXCLUDED.nb_emails,
                    nb_dpe_efg = EXCLUDED.nb_dpe_efg,
                    credits_searchapi = COALESCE("{TARGET_SCHEMA}"."journal_collecte_quotidienne".credits_searchapi, 0) + EXCLUDED.credits_searchapi,
                    repartition_sources = EXCLUDED.repartition_sources,
                    restant_web_queries = EXCLUDED.restant_web_queries,
                    duree_sec = EXCLUDED.duree_sec,
                    updated_at = CURRENT_TIMESTAMP;
                """,
                [
                    today_str, int(st["total_jour"] or 0), int(st["nb_mobiles"] or 0),
                    int(st["nb_emails"] or 0), int(st["nb_dpe_efg"] or 0),
                    credits_used, rep_str[:240], restant_web, duree,
                ],
            )
        print(
            f"\n=== FIN COLLECTE FULL H1+H2 V14.2 ({today_str}) : Lot_Jour={st['total_jour']}/100 | "
            f"Mobiles={st['nb_mobiles']} | Emails={st['nb_emails']} | DPE_EFG={st['nb_dpe_efg']} | "
            f"Depts={st['nb_depts_lot']} | Tampon={st['tampon_restant']} | Credits={credits_used} | File={restant_web} | {duree}s ==="
        )

    async def run(self):
        t_start = time.time()
        today_str = datetime.datetime.now(PARIS_TZ).strftime("%Y-%m-%d")

        async with AsyncSession(impersonate="chrome") as session:
            await self.bootstrap(session)
            lot_init, buf_init = await self.count_today_and_buffer(today_str)

            if not self.dry_run and not self.force_run:
                j_today = await self.db_q(
                    f"""SELECT COALESCE(total_jour, 0) AS tj, COALESCE(credits_searchapi, 0) AS cr FROM "{TARGET_SCHEMA}"."journal_collecte_quotidienne" WHERE run_date = %s::date;""",
                    [today_str],
                )
                if j_today and int(j_today[0].get("tj") or 0) >= TARGET_DAILY_LOT:
                    print(f"[SKIP_IDEMPOTENT_H1H2] Lot du {today_str} deja complet ({j_today[0]['tj']}/100 | Tampon={buf_init}).")
                    return
                already_spent = int((j_today[0]["cr"] if j_today else 0) or 0)
                self.max_credits = max(0, self.max_credits - already_spent)

            print(
                f"[INIT FULL H1+H2 V14.2] Date={today_str} | Depts={len(self.h1h2_depts)} | "
                f"Lot_Actuel={lot_init} | Tampon={buf_init} | AntiDoublon_Tel={len(self.phone_index)} | "
                f"AntiDoublon_BAN={len(self.ban_root_index)} | Max_Credits={self.max_credits}"
            )
            if self.dry_run:
                await self.order_searchapi_keys(session)
                print("  [DRY-RUN OK] Syntaxe AST, SQL, ARCEP et lecture seule 06_habitat_b2c valides.")
                return

            dt_118 = await self.run_open_source_118000_h1h2(session)
            print(f"  [0 cr | Open Source 118000.fr #1] +{len(self.saved_118000)} maisons 1-log en {dt_118}s")

            cr_used, _, _, dt_sa = await self.run_searchapi_prod_h1h2(session, lot_init + buf_init)
            print(f"  [{cr_used} cr | SearchAPI H1+H2] +{len(self.saved_searchapi)} maisons 1-log en {dt_sa}s")

            # Si SearchAPI est a 0 credit et que le stock (lot + tampon) est sous 135, completer gratuitement via 118000.fr
            extra_wave = 2
            while cr_used == 0 and extra_wave <= 3 and (lot_init + buf_init + len(self.saved_118000) + len(self.saved_searchapi)) < 135:
                before_n = len(self.saved_118000)
                dt_w = await self.run_open_source_118000_h1h2(session)
                print(f"  [0 cr | Open Source 118000.fr #{extra_wave}] +{len(self.saved_118000) - before_n} maisons 1-log en {dt_w}s")
                extra_wave += 1

            await self.allocate_daily_lot_and_log(today_str, cr_used, t_start)


def main():
    parser = argparse.ArgumentParser(description="Collecteur Quotidien B2C Full H1+H2 v14.2 (83 departements)")
    parser.add_argument("--max-credits", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force-run", action="store_true")
    parser.add_argument("--reset-schema", action="store_true")
    args, _ = parser.parse_known_args()

    api_url = (os.environ.get("CME_DB_API_URL") or "https://api-cme.comprendre-mon-energie.fr").strip()
    db_tok = (os.environ.get("CME_DB_API_TOKEN") or "").strip()
    cand_keys = [
        (os.environ.get("SEARCH_API_KEY") or "").strip(),
        (os.environ.get("SEARCH_API_KEY_FALLBACK") or "").strip(),
        (os.environ.get("SEARCH_API_KEY_RA") or "").strip(),
        (os.environ.get("SEARCHAPI_API_KEY") or "").strip(),
    ]
    max_cr = args.max_credits if args.max_credits is not None else int(os.environ.get("CME_H1H2_MAX_CREDITS") or 100)

    if not db_tok:
        raise SystemExit("CME_DB_API_TOKEN manquant.")

    col = CollectorV142H1H2Lab(
        api_base=api_url,
        db_token=db_tok,
        candidate_keys=cand_keys,
        max_credits=max_cr,
        reset_schema=args.reset_schema,
        dry_run=args.dry_run,
        force_run=args.force_run,
    )
    asyncio.run(col.run())


if __name__ == "__main__":
    main()
