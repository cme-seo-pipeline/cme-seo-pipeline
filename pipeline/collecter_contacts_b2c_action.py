#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CME Habitat B2C — Collecteur Industriel v14.1-RA (Rhone-Alpes Proprietaires Maisons Individuelles)
Departements : 01, 07, 26, 38, 42, 69, 73, 74 (hors villes-centres denses)
Nouveautes V14 (0 EUR) :
  - G1 : Qualification Telecom ARCEP (20 780 blocs MAJNUM -> operateur_statut + rejet VoIP B2B)
  - G2 : Cascade Thermique ADEME (facture EUR/an + annee) + API Nationale BDNB (verrou nb_log=1, rejet collectifs caches)
  - G3 : Desobfuscation statique DOM/JS in-place (Cloudflare data-cfemail, tel:/mailto:, [arobase], atob Base64)
  - G4 : Fallback OCR Tesseract FRA sur PDF scannes courts + Score Metier Priorite Appel Energie (0-100)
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
RA_DEPTS = ("01", "07", "26", "38", "42", "69", "73", "74")
RA_SET = set(RA_DEPTS)

DEFAULT_MAX_CREDITS = 100
TARGET_DAILY_LOT = 100
BUFFER_COMFORT_STOP = 90
SOFT_RUNTIME_LIMIT_SEC = 1320
BATCH_118000_PER_RUN = 150

SEARCHAPI_URL = "https://www.searchapi.io/api/v1/search"
BAN_URL = "https://api-adresse.data.gouv.fr/search/"
ADEME_URL = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe03existant/lines"
BDNB_BASE_URL = "https://api.bdnb.io/v1/bdnb/donnees"
DPE_HIST_URL = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe-france/lines"
GEODVF_BASE_URL = "https://files.data.gouv.fr/geo-dvf/latest/csv"

DEPT_WHERE_118000 = {
    "01": "Ain",
    "07": "Ardeche",
    "26": "Drome",
    "38": "Isere",
    "42": "Montbrison",
    "69": "Villefranche-sur-Saone",
    "73": "Savoie",
    "74": "Haute-Savoie",
}

SOCIAL_OR_CORP_OWNER_RE = re.compile(
    r"\b(opac|hlm|habitat|habitation|logement|logis|dynacite|alliade|pluralis|halpades|sdh|"
    r"foyer|sem\b|commune|ville\s+de|departement|region|etat\b|ccas|hopital|association|fondation|"
    r"sarl|sas|sasu|eurl|sa\b|sci\b|gaec|earl|fonciere|immobilier|syndicat|sncf|edf)\b",
    re.I,
)
SIRENE_URL = "https://recherche-entreprises.api.gouv.fr/search"
ARCEP_DATASET_API = "https://www.data.gouv.fr/api/1/datasets/ressources-en-numerotation-telephonique/"

# Dictionnaire officiel des mnemoniques ARCEP -> Operateurs Grand Public vs VoIP B2B
ARCEP_RESIDENTIAL_MNEMOS = {
    "FRTE": "Orange",
    "SFR0": "SFR",
    "UPCF": "SFR-Numericable",
    "NCUM": "SFR-Numericable",
    "9TEL": "SFR",
    "NEUF": "SFR",
    "COMP": "SFR",
    "SRRR": "SFR",
    "BOUY": "Bouygues Telecom",
    "B3G0": "Bouygues Telecom",
    "FREE": "Free",
    "FMOB": "Free Mobile",
    "FRE2": "Free",
    "EITE": "EI Telecom",
    "NRJM": "EI Telecom",
    "AUCH": "EI Telecom",
    "CICM": "EI Telecom",
    "CORI": "Coriolis",
    "LPST": "La Poste Mobile",
    "AFON": "Afone-Reglo",
    "PRIX": "Prixtel",
    "LEBA": "Lebara",
    "LYCA": "Lycamobile",
    "SYMA": "Syma Mobile",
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

EXCLUDED_URBAN_CPS = {
    "01000", "01100",
    "26000", "26100", "26200",
    "38000", "38100", "38130", "38200", "38300", "38400", "38600",
    "42000", "42100", "42300", "42400",
    "69001", "69002", "69003", "69004", "69005", "69006", "69007", "69008", "69009",
    "69100", "69120", "69150", "69190", "69200", "69300", "69400", "69500", "69600", "69800",
    "73000", "73100",
    "74000", "74100", "74200", "74300",
}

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
    "abel", "adeline", "adrien", "agathe", "agnes", "ahmed", "aimable", "aime", "alain", "albert",
    "alex", "alexandra", "alexandre", "alexia", "alexis", "alice", "aline", "alix", "alphonse", "amandine",
    "amelie", "amina", "anaelle", "anais", "andre", "andree", "ange", "angele", "angelique", "angie",
    "anissa", "anita", "anna", "anne", "annemarie", "annette", "annie", "annick", "anthony", "antoine",
    "antoinette", "antonin", "ariane", "armand", "armelle", "arnaud", "arthur", "astrid", "aubert", "aude",
    "audrey", "augustin", "aurelie", "aurelien", "aurore", "axel", "axelle", "aymeric", "baptiste", "barbara",
    "bastien", "beatrice", "bekkaye", "benedicte", "benjamin", "benoit", "bernadette", "bernard", "bertrand",
    "blandine", "boris", "brigitte", "bruno", "camille", "carine", "carla", "carlos", "carole", "caroline",
    "cassandra", "catherine", "cecile", "cedric", "celeste", "celia", "celine", "chafik", "chantal", "charles",
    "charlotte", "chloe", "christel", "christelle", "christian", "christiane", "christine", "christophe",
    "claire", "clara", "claude", "claudette", "claudine", "claudio", "clement", "clementine", "clothilde",
    "colette", "coline", "constance", "coral", "coralie", "corentin", "corinne", "cyril", "cyrille", "damien",
    "daniel", "danielle", "dany", "david", "delphine", "denis", "denise", "didier", "dimitri", "dominique",
    "dorian", "dorothee", "eddy", "edith", "edmond", "edouard", "edwige", "eleonore", "eliane", "elie",
    "elisabeth", "elise", "elodie", "eloise", "elsa", "emilie", "emilien", "emma", "emmanuel", "emmanuelle",
    "enzo", "eric", "ernest", "estelle", "etienne", "eugene", "eva", "eve", "evelyne", "fabien", "fabienne",
    "fabrice", "fanny", "farid", "fatima", "felix", "fernand", "flavie", "flavien", "flore", "florence",
    "florian", "florianne", "francis", "franck", "francois", "francoise", "fred", "frederic", "frederique",
    "gabriel", "gabrielle", "gael", "gaelle", "gaetan", "gaspard", "gaston", "gauthier", "genevieve",
    "geoffrey", "georges", "georgette", "gerald", "geraldine", "gerard", "germain", "ghislain", "ghislaine",
    "gilbert", "gilberte", "gilles", "ginette", "gisele", "gregoire", "gregory", "guillaume", "guy", "gwenael",
    "gwenaelle", "gwendoline", "hakim", "hamid", "hassan", "helene", "henri", "henriette", "herve", "hicham",
    "hubert", "hugo", "hugues", "ines", "ingrid", "irene", "iris", "isabelle", "ivan", "jacqueline", "jacques",
    "jade", "jamal", "jean", "jeanclaude", "jeanfrancois", "jeanlouis", "jeanluc", "jeanmarc", "jeanmarie",
    "jeanmichel", "jeanpaul", "jeanpierre", "jeanne", "jeannine", "jeremie", "jeremy", "jero", "jerome",
    "jessica", "joachim", "jocelyne", "joel", "joelle", "johan", "johann", "johanna", "john", "jonathan",
    "jordan", "jose", "joseph", "josephine", "josette", "josiane", "judith", "jules", "julia", "julie",
    "julien", "juliette", "justin", "justine", "amel", "kamel", "karim", "karima", "karine", "kathia", "katia",
    "kevin", "laetitia", "laura", "laure", "laurence", "laurent", "lea", "leila", "leo", "leon", "leonie",
    "lilian", "liliane", "linda", "lionel", "lise", "loic", "lois", "lola", "louis", "louise", "luc", "lucas",
    "lucette", "lucie", "lucien", "lucienne", "lucile", "ludovic", "lydie", "maeva", "magali", "magalie",
    "malik", "malika", "manon", "manuel", "marc", "marcel", "marcelle", "margaux", "marguerite", "maria",
    "mariam", "marianne", "marie", "mariechristine", "marieclaire", "mariefrance", "marielaure", "marietherese",
    "marielle", "marina", "marine", "mario", "marion", "marius", "marlene", "marthe", "martial", "martin",
    "martine", "maryline", "maryse", "maryvonne", "mateo", "mathias", "mathieu", "mathilde", "matthieu",
    "maud", "maurice", "max", "maxence", "maxime", "medhi", "mehdi", "melanie", "melissa", "michael", "michel",
    "michele", "micheline", "mickael", "milene", "mireille", "mohamed", "monique", "morgan", "morgane",
    "mourad", "muriel", "murielle", "myriam", "abil", "nadege", "nadia", "nadine", "najat", "natalie",
    "natacha", "nathalie", "nathan", "nelly", "nicolas", "nicole", "nina", "noel", "noelle", "noemie", "nora",
    "norbert", "odette", "odile", "olivier", "ophelie", "pascal", "pascale", "patrice", "patricia", "patrick",
    "paul", "paule", "paulette", "pauline", "peggy", "philippe", "pierre", "pierrealain", "pierrette",
    "pierrick", "quentin", "rachid", "rachida", "rafael", "raphael", "raphaelle", "raymond", "raymonde",
    "rebecca", "regine", "regis", "remi", "remy", "renaud", "rene", "renee", "richard", "robert", "robin",
    "rodolphe", "roger", "roland", "romain", "romuald", "rosalie", "rose", "roselyne", "roxane", "sabine",
    "sabrina", "said", "salima", "samia", "samir", "samuel", "sandra", "sandrine", "sara", "sarah", "sebastien",
    "segolene", "serge", "severine", "simon", "simone", "sofiane", "solange", "solene", "sonia", "sophie",
    "stanislas", "stephane", "stephanie", "suzanne", "sylvain", "sylvestre", "sylviane", "sylvie", "tanguy",
    "tatiana", "theo", "therese", "thibaud", "thibault", "thibaut", "thierry", "thomas", "timothee", "tristan",
    "valentin", "valentine", "valerie", "vanessa", "veronique", "victor", "victoria", "vincent", "violaine",
    "virginie", "viviane", "william", "wilfried", "xavier", "yann", "yannick", "yasmina", "yasmine", "yohan",
    "yolande", "youcef", "youssef", "yvan", "yves", "yvette", "yvonne", "zacharie", "zoe",
}

STREET_TYPES_STOP = {
    "rue", "chemin", "che", "route", "rte", "impasse", "imp", "allee", "all",
    "avenue", "av", "boulevard", "bd", "place", "pl", "montee", "mte",
    "passage", "pas", "clos", "lotissement", "lot", "hameau", "ham",
    "lieu", "dit", "lieudit", "quartier", "voie", "sentier", "traverse",
    "cours", "quai", "faubourg", "promenade", "coteau", "cote",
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

REGIONAL_SURNAMES_RA = [
    ("01", "Chanel"), ("01", "Convert"), ("01", "Janin"), ("01", "Goy"), ("01", "Prost"),
    ("01", "Gonnet"), ("01", "Vercher"), ("01", "Curtet"), ("01", "Perret"), ("01", "Poncet"),
    ("01", "Guichard"), ("01", "Joly"), ("01", "Picard"), ("01", "Colomb"), ("01", "Chapuis"),
    ("01", "Mercier"), ("01", "Pelletier"), ("01", "Renaud"), ("01", "Vallet"), ("01", "Villard"),
    ("01", "Jaillet"), ("01", "Gavand"), ("01", "Berry"), ("01", "Buisson"), ("01", "Guillermin"),
    ("01", "Perdrix"), ("01", "Charvet"), ("01", "Morel"), ("01", "Tardy"), ("01", "Roland"),
    ("01", "Billon"), ("01", "Michaud"), ("01", "Paccard"), ("01", "Jacquet"), ("01", "Guillon"),
    ("01", "Besson"), ("01", "Carron"), ("01", "Cotton"), ("01", "Ecoiffier"), ("01", "Humbert"),
    ("07", "Jouve"), ("07", "Eyraud"), ("07", "Liotard"), ("07", "Marcon"), ("07", "Therond"),
    ("07", "Rostaing"), ("07", "Bancel"), ("07", "Fournel"), ("07", "Riou"), ("07", "Serre"),
    ("07", "Chabert"), ("07", "Vernet"), ("07", "Prat"), ("07", "Eldin"), ("07", "Testud"),
    ("07", "Charre"), ("07", "Blachere"), ("07", "Chaze"), ("07", "Leynaud"), ("07", "Roche"),
    ("07", "Faure"), ("07", "Moulin"), ("07", "Vallon"), ("07", "Vidal"), ("07", "Vincent"),
    ("07", "Almeras"), ("07", "Astier"), ("07", "Boissin"), ("07", "Bouvier"), ("07", "Chalencon"),
    ("07", "Champetier"), ("07", "Charbonnier"), ("07", "Chevalier"), ("07", "Clauzel"), ("07", "Comte"),
    ("07", "Couderc"), ("07", "Croze"), ("07", "Duplan"), ("07", "Fargier"), ("07", "Garnier"),
    ("26", "Rouit"), ("26", "Reynaud"), ("26", "Combe"), ("26", "Rivier"), ("26", "Rousset"),
    ("26", "Barnier"), ("26", "Boyer"), ("26", "Brun"), ("26", "Chaix"), ("26", "Clavel"),
    ("26", "Courtois"), ("26", "Eynard"), ("26", "Favier"), ("26", "Ferrand"), ("26", "Giraud"),
    ("26", "Grange"), ("26", "Jourdan"), ("26", "Lombard"), ("26", "Martel"), ("26", "Monier"),
    ("26", "Morand"), ("26", "Ollivier"), ("26", "Pascal"), ("26", "Perrier"), ("26", "Perrin"),
    ("26", "Pichon"), ("26", "Rambaud"), ("26", "Rey"), ("26", "Richaud"), ("26", "Roux"),
    ("26", "Sauvage"), ("26", "Tournier"), ("26", "Vacher"), ("26", "Vignon"), ("26", "Vivier"),
    ("26", "Allard"), ("26", "Arnaud"), ("26", "Bellier"), ("26", "Berard"), ("26", "Bonnet"),
    ("38", "Rabilloud"), ("38", "Revol"), ("38", "Magnin"), ("38", "Guillot"), ("38", "Sibille"),
    ("38", "Vial"), ("38", "Veyret"), ("38", "Bally"), ("38", "Berthier"), ("38", "Blanc"),
    ("38", "Bret"), ("38", "Carlin"), ("38", "Carrier"), ("38", "Chuzel"), ("38", "Cottin"),
    ("38", "Drevet"), ("38", "Emery"), ("38", "Falcoz"), ("38", "Flandin"), ("38", "Gaillard"),
    ("38", "Galland"), ("38", "Genin"), ("38", "Gerbier"), ("38", "Giroud"), ("38", "Guillet"),
    ("38", "Jay"), ("38", "Jullien"), ("38", "Lacroix"), ("38", "Micolet"), ("38", "Mollard"),
    ("38", "Monnet"), ("38", "Nivelon"), ("38", "Perrot"), ("38", "Piot"), ("38", "Rajon"),
    ("38", "Repellin"), ("38", "Rivat"), ("38", "Riviere"), ("38", "Rolland"), ("38", "Simiand"),
    ("42", "Gagnaire"), ("42", "Crozet"), ("42", "Mazodier"), ("42", "Peyrard"), ("42", "Girerd"),
    ("42", "Fanget"), ("42", "Duranton"), ("42", "Sabatier"), ("42", "Terrasse"), ("42", "Vray"),
    ("42", "Badoil"), ("42", "Barou"), ("42", "Berlier"), ("42", "Bonnefoy"), ("42", "Bory"),
    ("42", "Bruyas"), ("42", "Cellier"), ("42", "Chambon"), ("42", "Chazelle"), ("42", "Chollet"),
    ("42", "Delorme"), ("42", "Deschamps"), ("42", "Dumas"), ("42", "Dupuy"), ("42", "Epalle"),
    ("42", "Fayolle"), ("42", "Forez"), ("42", "Fournier"), ("42", "Goutte"), ("42", "Grand"),
    ("42", "Granger"), ("42", "Laval"), ("42", "Levet"), ("42", "Mathevet"), ("42", "Montagnier"),
    ("42", "Montet"), ("42", "Poyet"), ("42", "Plotton"), ("42", "Thizy"), ("42", "Verney"),
    ("69", "Guigal"), ("69", "Dumoulin"), ("69", "Lapierre"), ("69", "Meunier"), ("69", "Poirier"),
    ("69", "Benoit"), ("69", "Berger"), ("69", "Bertrand"), ("69", "Blanchard"), ("69", "Bouchard"),
    ("69", "Bourgeois"), ("69", "Bretton"), ("69", "Chardigny"), ("69", "Chassagne"), ("69", "Chatelus"),
    ("69", "Chazot"), ("69", "Coillard"), ("69", "Condemine"), ("69", "Coquard"), ("69", "Cornillon"),
    ("69", "Dargaud"), ("69", "Debourg"), ("69", "Deville"), ("69", "Dufour"), ("69", "Dupuis"),
    ("69", "Duthel"), ("69", "Fontaine"), ("69", "Forest"), ("69", "Gauthier"), ("69", "Germain"),
    ("69", "Girard"), ("69", "Guerin"), ("69", "Lacour"), ("69", "Lambert"), ("69", "Large"),
    ("69", "Lassalle"), ("69", "Laurent"), ("69", "Lefebvre"), ("69", "Leroy"), ("69", "Masson"),
    ("73", "Hudry"), ("73", "Vuillermet"), ("73", "Mermet"), ("73", "Bozon"), ("73", "Mugnier"),
    ("73", "Ravier"), ("73", "Exertier"), ("73", "Trupin"), ("73", "Tissot"), ("73", "Balmain"),
    ("73", "Berard"), ("73", "Blanc-Gonnet"), ("73", "Bochet"), ("73", "Brunet"), ("73", "Burdin"),
    ("73", "Buttard"), ("73", "Carle"), ("73", "Chaboud"), ("73", "Chambre"), ("73", "Charvin"),
    ("73", "Chevallier"), ("73", "Claraz"), ("73", "Collomb"), ("73", "Costerg"), ("73", "Dufreney"),
    ("73", "Dunand"), ("73", "Favre"), ("73", "Gachet"), ("73", "Garin"), ("73", "Gay"),
    ("73", "Gros"), ("73", "Jorcin"), ("73", "Ligeon"), ("73", "Machet"), ("73", "Maitre"),
    ("73", "Perrier-Gustin"), ("73", "Quiblier"), ("73", "Rosset"), ("73", "Suiffet"), ("73", "Vibert"),
    ("74", "Dubouloz"), ("74", "Burnier"), ("74", "Baud"), ("74", "Anthoine"), ("74", "Bastian"),
    ("74", "Bosson"), ("74", "Bouvard"), ("74", "Chappaz"), ("74", "Chatel"), ("74", "Cheneval"),
    ("74", "Contat"), ("74", "Croset"), ("74", "Dechamboux"), ("74", "Deluermoz"), ("74", "Desbiolles"),
    ("74", "Duchosal"), ("74", "Ducret"), ("74", "Dupraz"), ("74", "Fillion"), ("74", "Fournier-Bidoz"),
    ("74", "Gay-Perret"), ("74", "Gex"), ("74", "Grillet"), ("74", "Jacquier"), ("74", "Laffin"),
    ("74", "Lamouille"), ("74", "Maniglier"), ("74", "Metral"), ("74", "Missillier"), ("74", "Mogenet"),
    ("74", "Montfort"), ("74", "Morand"), ("74", "Mouthon"), ("74", "Pellarin"), ("74", "Perrillat"),
    ("74", "Pinget"), ("74", "Plantaz"), ("74", "Revillard"), ("74", "Rubin"), ("74", "Vulliez"),
]

RA_CP_RE = re.compile(r"(?<!\d)((?:01|07|26|38|42|69|73|74)\d{3})(?!\d)")
PHONE_RE = re.compile(r"(?:(?:\+33|0033)\s*(?:\(0\)\s*)?[467]|(?<!\d)0[467])(?:[\s.\-]*\d{2}){4}(?!\d)")
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9][A-Za-z0-9._%+\-]{2,44}@[A-Za-z0-9.\-]{2,50}\.[A-Za-z]{2,8})\b")

STREET_RE = re.compile(
    r"\b(\d{1,4}\s*(?:bis|ter|[ab])?\s*,?\s+)?"
    r"((?:rue|chemin|route|impasse|all[ée]e|avenue|boulevard|place|mont[ée]e|passage|clos|"
    r"lotissement|hameau|lieu[\s\-]dit|quartier|voie|sentier|traverse|cours|quai|faubourg|coteau)\s+"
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


def ensure_tesseract_available() -> bool:
    if shutil.which("tesseract"):
        return True
    if sys.platform.startswith("linux"):
        try:
            subprocess.run(
                ["sudo", "-n", "apt-get", "update", "-qq"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25, check=False,
            )
            subprocess.run(
                ["sudo", "-n", "apt-get", "install", "-y", "-qq", "tesseract-ocr", "tesseract-ocr-fra"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45, check=False,
            )
        except Exception:
            pass
    return bool(shutil.which("tesseract"))


# ==============================================================================
# MODULE G3 : DESOBFUSCATION DOM / JS IN-PLACE (0 EUR, < 3 MS)
# ==============================================================================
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
    """Remplace in-place dans le DOM les emails/tels masques pour conserver l'alignement de ligne."""
    if not raw_html:
        return ""
    s = html.unescape(raw_html)

    # 1. Cloudflare data-cfemail & /cdn-cgi/l/email-protection#
    if "cfemail" in s or "email-protection#" in s:
        s = re.sub(
            r'<a\b[^>]*data-cfemail=["\']([0-9a-fA-F]{10,160})["\'][^>]*>.*?</a>',
            lambda m: f" {_decode_cfemail_hex(m.group(1))} ",
            s,
            flags=re.I | re.S,
        )
        s = re.sub(
            r'data-cfemail=["\']([0-9a-fA-F]{10,160})["\']',
            lambda m: f'data-decoded=" {_decode_cfemail_hex(m.group(1))} "',
            s,
            flags=re.I,
        )
        s = re.sub(
            r'/cdn-cgi/l/email-protection#([0-9a-fA-F]{10,160})',
            lambda m: f" {_decode_cfemail_hex(m.group(1))} ",
            s,
            flags=re.I,
        )

    # 2. Injecter la cible des boutons <a href="tel:..."> et <a href="mailto:..."> dans le texte du noeud
    if "tel:" in s or "mailto:" in s:
        s = re.sub(
            r'(<a\b[^>]*href=["\']tel:([+0-9\s.\-()]{8,22})["\'][^>]*>)',
            r"\1 \2 ",
            s,
            flags=re.I,
        )
        s = re.sub(
            r'(<a\b[^>]*href=["\']mailto:([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,8})[^"\']*["\'][^>]*>)',
            r"\1 \2 ",
            s,
            flags=re.I,
        )

    # 3. Decodage inline Base64 atob('...')
    if "atob(" in s:
        def _rep_atob(m):
            try:
                dec = base64.b64decode(m.group(1)).decode("utf-8", errors="ignore")
                if "@" in dec or re.search(r"0[467]", dec):
                    return f" {dec} "
            except Exception:
                pass
            return m.group(0)
        s = re.sub(r'atob\(\s*["\']([A-Za-z0-9+/=]{12,140})["\']\s*\)', _rep_atob, s)

    return s


def normalize_obfuscated_text_unit(txt: str) -> str:
    """Reconstitue jean.dupont [arobase] orange [point] fr sur une cellule texte."""
    if not txt:
        return ""
    if any(k in txt.lower() for k in ("arobase", "[at]", "(at)", "[point]", "(point)", "[dot]")):
        t = re.sub(r"\s*(?:\[\s*(?:at|arobase)\s*\]|\(\s*(?:at|arobase)\s*\))\s*", "@", txt, flags=re.I)
        t = re.sub(r"\s*(?:\[\s*(?:point|dot)\s*\]|\(\s*(?:point|dot)\s*\))\s*", ".", t, flags=re.I)
        return t
    return txt


# ==============================================================================
# MODULE G1 : REGISTRE ARCEP (TRANCHES MAJNUM EN MEMOIRE)
# ==============================================================================
class ArcepRegistry:
    def __init__(self):
        self.prefix_map = {}
        self.mnemo_names = dict(ARCEP_RESIDENTIAL_MNEMOS)
        self.loaded = False

    async def load(self, session: AsyncSession):
        cache_dir = pathlib.Path("/app/data_cache") if pathlib.Path("/app/data_cache").exists() else pathlib.Path("/tmp")
        maj_file = cache_dir / "arcep_majnum.csv"
        now_ts = time.time()

        if not maj_file.exists() or maj_file.stat().st_size < 50_000 or (now_ts - maj_file.stat().st_mtime) > 7 * 86400:
            try:
                r_ds = await session.get(ARCEP_DATASET_API, timeout=12, allow_redirects=True)
                if r_ds.status_code == 200:
                    resources = orjson.loads(r_ds.content).get("resources") or []
                    maj_url = ""
                    for res in resources:
                        tit = str(res.get("title") or "").lower()
                        u = str(res.get("url") or "")
                        if (u.lower().endswith(".csv") or str(res.get("format", "")).lower() == "csv") and any(
                            k in tit for k in ("majnum", "tranche", "numerotation", "ressource")
                        ):
                            maj_url = u
                            break
                    if not maj_url:
                        for res in resources:
                            u = str(res.get("url") or "")
                            if u.lower().endswith(".csv"):
                                maj_url = u
                                break
                    if maj_url:
                        rm = await session.get(maj_url, timeout=20, allow_redirects=True)
                        if rm.status_code == 200 and len(rm.content) > 50_000:
                            maj_file.write_bytes(rm.content)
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
            first_ln = txt.splitlines()[0] if txt else ""
            delim = ";" if first_ln.count(";") >= first_ln.count(",") else ","
            for row in csv.DictReader(io.StringIO(txt), delimiter=delim):
                kl = {strip_accents(k).lower().strip(): (v or "").strip() for k, v in row.items() if k}
                mn = next((v for k, v in kl.items() if "mnemo" in k or "operateur" in k), "").upper()
                pref = next((v for k, v in kl.items() if k in ("ezabpqm", "ezabpq", "tranche", "prefixe", "bloc")), "")
                if pref and pref.isdigit() and mn:
                    p_norm = pref if pref.startswith("0") else ("0" + pref)
                    self.prefix_map[p_norm] = mn
            self.loaded = len(self.prefix_map) > 1000

    def classify(self, digits_10: str):
        """Retourne (is_allowed_bool, operateur_statut_str, category_code)."""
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
            op_lbl = ARCEP_RESIDENTIAL_MNEMOS[mn]
            return True, f"{op_lbl} ({mn})", "RESIDENTIAL"
        low_nm = self.mnemo_names.get(mn, "").lower()
        if low_nm and any(k in low_nm for k in B2B_VOIP_CARRIER_KEYWORDS):
            return False, f"VoIP_B2B ({mn})", "VOIP_B2B"
        return True, f"Operateur_{mn}", "TIER_OTHER"


def norm_phone(raw: str):
    d = re.sub(r"\D+", "", re.sub(r"\(\s*0\s*\)", "", str(raw or "")))
    if d.startswith("0033") and len(d) == 13:
        d = "0" + d[4:]
    elif d.startswith("33") and len(d) == 11:
        d = "0" + d[2:]
    if len(d) != 10 or d[0] != "0" or d[1] not in ("4", "6", "7"):
        return None
    if d in ("0600000000", "0700000000", "0400000000", "0612345678", "0412345678", "0123456789"):
        return None
    if re.search(r"(\d)\1{4,}", d) or len(set(d[2:])) <= 2 or re.search(r"(\d)\1{3}.*(\d)\2{3}", d):
        return None
    return {
        "digits": d,
        "pretty": " ".join(d[i:i+2] for i in range(0, 10, 2)),
        "e164": "+33" + d[1:],
        "kind": "mobile" if d[:2] in ("06", "07") else "fixe_04",
    }


def parse_address_for_sirene(addr_full: str, cp: str):
    clean = strip_accents(addr_full).lower()
    if cp:
        clean = clean.split(cp.lower())[0]
    m_num = re.match(r"^\s*(\d{1,4})\b", clean)
    num_s = m_num.group(1) if m_num else ""
    words = [
        w for w in re.split(r"[^a-z0-9]+", clean)
        if len(w) >= 3 and not w.isdigit() and w not in STREET_TYPES_STOP
    ]
    return num_s, words[:3]


def match_concat_firstname(alpha_token: str):
    low = strip_accents(alpha_token).lower()
    if len(low) < 7:
        return None
    for flen in range(min(13, len(low) - 3), 3, -1):
        pref = low[:flen]
        rem = low[flen:]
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
                        first = "Pierre-Alain" if strip_accents(p1).lower() == "pierrealain" else "-".join(s.capitalize() for s in p1.split("-"))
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
    """Score Metier V14 (0-100) triant le haut des feuilles Google Sheets sur le potentiel PAC/Solaire."""
    pts = 30.0
    if arcep_cat == "RESIDENTIAL":
        pts += 10.0
    if tel_kind == "mobile":
        pts += 18.0
    else:
        pts += 6.0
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
    has_high_bill = isinstance(cout_eur, (int, float)) and cout_eur >= 1500
    if any(k in ch_low for k in ("fioul", "gaz", "propane", "gpl", "charbon")) or has_high_bill:
        pts += 10.0
    elif "electri" in ch_low or "bois" in ch_low:
        pts += 5.0

    if exact_1log:
        pts += 6.0

    return float(min(100.0, round(pts, 1)))


class CollectorV14RA:
    def __init__(self, api_base, db_token, search_key, max_credits=100, preview_run=False, dry_run=False, ignore_daily_spent=False, only_118000=False):
        base = api_base.rstrip("/")
        if base.endswith("/api/db/query"):
            base = base[: -len("/api/db/query")]
        self.query_url = f"{base}/api/db/query"
        self.db_token = db_token
        self.search_key = search_key
        self.max_credits = min(100, max(0, int(max_credits)))
        self.preview_run = preview_run
        self.dry_run = dry_run
        self.ignore_daily_spent = ignore_daily_spent
        self.only_118000 = only_118000

        self.resolver = dns.asyncresolver.Resolver()
        self.resolver.nameservers = ["1.1.1.1", "8.8.8.8"]
        self.mx_cache = {}
        self.sirene_cache = {}
        self.bdnb_cache = {}
        self.dpe_hist_cache = {}
        self.dvf_commune_cache = {}
        self.sirene_sem = asyncio.Semaphore(4)
        self.bdnb_sem = asyncio.Semaphore(6)
        self.ademe_geo_fmt = "lon_lat_colon"
        self.has_tesseract = ensure_tesseract_available()
        self.arcep = ArcepRegistry()

        self.cp_info = {}
        self.commune_info = {}
        self.pmc_cols = set()
        self.jcq_cols = set()
        self.phone_index = set()

        self.funnel = Counter()
        self.session_saved = []

    async def db_q(self, sql_text: str, params=None):
        payload = {"sql": sql_text}
        if params is not None:
            payload["params"] = list(params)
        body = orjson.dumps(payload)
        for attempt in range(4):
            try:
                async with AsyncSession(impersonate="chrome") as s_db:
                    r = await s_db.post(
                        self.query_url,
                        headers={
                            "X-CME-Token": self.db_token,
                            "Content-Type": "application/json",
                            "Connection": "close",
                        },
                        data=body,
                        timeout=40,
                    )
                    data = orjson.loads(r.content)
                    if data.get("status") == "ok":
                        return data.get("rows", [])
                    if attempt == 3:
                        raise RuntimeError(f"Erreur SQL api-cme: {data}")
            except Exception:
                if attempt == 3:
                    raise
                await asyncio.sleep(1.2 * (attempt + 1))
        return []

    async def bootstrap(self, session: AsyncSession):
        await self.arcep.load(session)

        self.pmc_cols = {
            r["column_name"]
            for r in await self.db_q(
                "SELECT column_name FROM information_schema.columns WHERE table_schema='06_habitat_b2c' AND table_name='poc_matching_contacts';"
            )
        }
        self.jcq_cols = {
            r["column_name"]
            for r in await self.db_q(
                "SELECT column_name FROM information_schema.columns WHERE table_schema='06_habitat_b2c' AND table_name='journal_collecte_quotidienne';"
            )
        }

        comm_rows = await self.db_q(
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
            is_c_pav = (cp not in EXCLUDED_URBAN_CPS) and (pop < 20000) and (ratio_c >= 0.09 or maisons >= 150)

            self.commune_info[(cp, norm_key(cn))] = {
                "nom": cn, "pop": pop, "maisons": maisons, "pct_efg": pct_c, "is_pav": is_c_pav,
            }

            agg = by_cp.setdefault(cp, {
                "dept": str(r["code_dept"]).strip(),
                "zone": str(r["zone_clim"] or "H1"),
                "offre": str(r["offre_prio"] or "PAC_ET_SSC_H1"),
                "communes": [],
                "sum_maisons": 0,
                "sum_efg": 0,
                "any_pav": False,
                "max_pop": 0,
            })
            agg["communes"].append((pop, cn, is_c_pav))
            agg["sum_maisons"] += maisons
            agg["sum_efg"] += efg
            agg["max_pop"] = max(agg["max_pop"], pop)
            if is_c_pav:
                agg["any_pav"] = True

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
                "is_pav": (cp not in EXCLUDED_URBAN_CPS) and agg["any_pav"],
            }

        self.phone_index = {
            str(r["telephone_e164"])
            for r in await self.db_q(
                'SELECT telephone_e164 FROM "06_habitat_b2c"."poc_matching_contacts" WHERE telephone_e164 IS NOT NULL;'
            )
        }

        for fmt_name, g_str in [("lon_lat_colon", "5.25:45.75:2000m"), ("lon_lat_comma", "5.25,45.75,2000m")]:
            try:
                rg = await session.get(ADEME_URL, params={"size": 1, "geo_distance": g_str}, timeout=6)
                if rg.status_code == 200 and orjson.loads(rg.content).get("total", 0) > 0:
                    self.ademe_geo_fmt = fmt_name
                    break
            except Exception:
                pass

        await self.ensure_118000_queue_ready()
        if not self.only_118000:
            await self.ensure_v14_queue_ready()

    async def ensure_118000_queue_ready(self):
        await self.db_q(
            """
            CREATE TABLE IF NOT EXISTS "06_habitat_b2c"."file_118000_ra" (
                id SERIAL PRIMARY KEY,
                ordre_exec INTEGER NOT NULL,
                dept_hint TEXT NOT NULL,
                who_query TEXT NOT NULL UNIQUE,
                statut TEXT NOT NULL DEFAULT 'PENDING',
                nb_retenus INTEGER NOT NULL DEFAULT 0,
                tested_at TIMESTAMPTZ
            );
            """
        )
        rem = await self.db_q("SELECT COUNT(*) AS nb FROM \"06_habitat_b2c\".\"file_118000_ra\" WHERE statut = 'PENDING';")
        if int((rem[0]["nb"] if rem else 0) or 0) >= 180:
            return

        by_d = {d: [] for d in RA_DEPTS}
        for dp, sn in REGIONAL_SURNAMES_RA:
            s_clean = sn.strip().capitalize()
            if s_clean and s_clean not in by_d[dp]:
                by_d[dp].append(s_clean)

        entries = []
        ordre = 10
        max_len = max(len(v) for v in by_d.values())
        for idx in range(max_len):
            for dp in RA_DEPTS:
                if idx < len(by_d[dp]):
                    entries.append((ordre, dp, by_d[dp][idx]))
                    ordre += 1

        top_prenoms = ["Jean", "Pierre", "Michel", "Alain", "Philippe", "Patrick", "Bernard", "Christian", "Laurent", "Daniel"]
        for pr in top_prenoms:
            for idx in range(min(12, max_len)):
                for dp in RA_DEPTS:
                    if idx < len(by_d[dp]):
                        entries.append((ordre, dp, f"{pr} {by_d[dp][idx]}"))
                        ordre += 1

        for i in range(0, len(entries), 100):
            chk = entries[i : i + 100]
            ph = ", ".join(["(%s,%s,%s)"] * len(chk))
            flat = [x for t in chk for x in t]
            await self.db_q(
                f'INSERT INTO "06_habitat_b2c"."file_118000_ra" (ordre_exec, dept_hint, who_query) VALUES {ph} ON CONFLICT (who_query) DO NOTHING;',
                flat,
            )

    async def ensure_v14_queue_ready(self):
        rem = await self.db_q(
            "SELECT COUNT(*) AS nb FROM \"06_habitat_b2c\".\"file_queries_ra_proprio\" WHERE statut = 'PENDING';"
        )
        if int((rem[0]["nb"] if rem else 0) or 0) >= 110:
            return

        cp_rows = await self.db_q(
            """
            SELECT z.code_dept, z.code_postal, MAX(z.population) AS max_p,
                   SUM(z.nb_dpe_maisons) AS maisons, SUM(z.nb_dpe_efg) AS efg,
                   ROUND((SUM(z.nb_dpe_maisons)::numeric / NULLIF(SUM(z.population), 0)), 3) AS ratio_m
            FROM "06_habitat_b2c"."zones_scoring_communes" z
            WHERE z.code_dept IN ('01','07','26','38','42','69','73','74')
              AND z.code_postal IS NOT NULL
            GROUP BY z.code_dept, z.code_postal
            ORDER BY SUM(z.nb_dpe_efg) DESC;
            """
        )
        cps_by_d = {d: [] for d in RA_DEPTS}
        for r in cp_rows:
            cp = str(r["code_postal"]).strip()
            d = str(r["code_dept"]).strip()
            if cp in EXCLUDED_URBAN_CPS:
                continue
            if int(r["max_p"] or 0) < 19000 and (float(r["ratio_m"] or 0) >= 0.09 or int(r["maisons"] or 0) >= 180):
                cps_by_d[d].append(cp)

        batches = {d: [cps_by_d[d][i:i+6] for i in range(0, len(cps_by_d[d]), 6) if cps_by_d[d][i:i+6]] for d in RA_DEPTS}
        fams = [
            ("V14_FAI_orange_free", lambda c: f'("@orange.fr" OR "@wanadoo.fr" OR "@free.fr") ("chemin" OR "impasse" OR "route" OR "lotissement") ("06" OR "07") ({c}) -gite -hotes -association'),
            ("V14_FAI_sfr_laposte", lambda c: f'("@sfr.fr" OR "@laposte.net" OR "@neuf.fr") ("chemin" OR "impasse" OR "allée" OR "rue") ("06" OR "07") ({c}) -gite -hotes -association'),
            ("V14_FAI_rue_allee",   lambda c: f'("@orange.fr" OR "@wanadoo.fr" OR "@free.fr") ("rue" OR "allée" OR "montée" OR "clos") ("06" OR "07") ({c}) -gite -hotes -association'),
        ]

        q_list, seen_q, ordre = [], set(), 500
        max_b = max(len(v) for v in batches.values())
        for fn, ffn in fams:
            for bi in range(max_b):
                for d in RA_DEPTS:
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
            flat = [x for t in chk for x in t]
            await self.db_q(
                f'INSERT INTO "06_habitat_b2c"."file_queries_ra_proprio" (ordre_exec, canal, code_dept, query_text, start_offset) VALUES {ph} ON CONFLICT (query_text, start_offset) DO NOTHING;',
                flat,
            )

    def is_commune_pav(self, cp: str, city_name: str):
        if cp in EXCLUDED_URBAN_CPS:
            return False, 0.0
        hit = self.commune_info.get((cp, norm_key(city_name or "")))
        if hit is not None:
            return hit["is_pav"], hit["pct_efg"]
        cp_h = self.cp_info.get(cp)
        if cp_h is not None:
            return (cp_h["max_pop"] < 20000 and cp_h["is_pav"]), cp_h["pct_efg"]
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

    # ==========================================================================
    # MODULE G2 + G5 + G6 : CASCADE THERMIQUE 4 ETAGES (ADEME 2021+ -> DPE-FRANCE
    # PRE-2021 -> BDNB PROPRIETAIRE/SOLAIRE/SURFACE -> GEO-DVF JARDIN & MUTATION)
    # ==========================================================================
    async def fetch_bdnb_by_ban(self, session: AsyncSession, ban_id: str) -> dict:
        if not ban_id:
            return {}
        if ban_id in self.bdnb_cache:
            return self.bdnb_cache[ban_id]
        info = {}
        async with self.bdnb_sem:
            try:
                r1 = await session.get(
                    f"{BDNB_BASE_URL}/rel_batiment_groupe_adresse",
                    params={"cle_interop_adr": f"eq.{ban_id}", "limit": "2"},
                    timeout=6,
                )
                if r1.status_code == 200 and r1.content.lstrip().startswith(b"["):
                    rels = orjson.loads(r1.content)
                    if rels and rels[0].get("batiment_groupe_id"):
                        bg_id = rels[0]["batiment_groupe_id"]
                        r2 = await session.get(
                            f"{BDNB_BASE_URL}/batiment_groupe_complet",
                            params={"batiment_groupe_id": f"eq.{bg_id}", "limit": "1"},
                            timeout=6,
                        )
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
                                dpe_b = str(
                                    bg.get("dpe_mix_arrete_classe_bilan_dpe")
                                    or bg.get("dpe_representatif_logement_classe_bilan_dpe")
                                    or ""
                                ).strip().upper()
                                if dpe_b not in ("A", "B", "C", "D", "E", "F", "G"):
                                    dpe_b = ""
                                nrj_b = str(
                                    bg.get("dpe_mix_arrete_type_energie_chauffage")
                                    or bg.get("type_energie_chauffage")
                                    or ""
                                ).strip()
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
                                    "surf_est": int(round(float(s_geom))) if isinstance(s_geom, (int, float)) and 30 <= s_geom <= 380 else None,
                                    "solaire_mwh": round(float(sol_prod), 1) if isinstance(sol_prod, (int, float)) and sol_prod > 0 else None,
                                }
            except Exception:
                pass
        self.bdnb_cache[ban_id] = info
        return info

    async def fetch_pre2021_dpe(self, session: AsyncSession, ban_label: str, cp: str) -> dict:
        """G6A : Rattrapage dans les 10.7M de DPE historiques (2013-2021 'dpe-france')."""
        if not ban_label or not cp:
            return {}
        adr_part = ban_label.split(cp)[0].strip(" ,;-")
        cache_k = (strip_accents(adr_part).lower(), cp)
        if cache_k in self.dpe_hist_cache:
            return self.dpe_hist_cache[cache_k]

        m_num = re.match(r"^(\d{1,4})\s*(.*)$", adr_part)
        num_s = m_num.group(1) if m_num else ""
        rest_s = m_num.group(2) if m_num else adr_part
        words = [
            w for w in re.split(r"\W+", strip_accents(rest_s).lower())
            if len(w) >= 4 and w not in STREET_TYPES_STOP
        ]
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
            except Exception:
                pass
        self.dpe_hist_cache[cache_k] = res_h
        return res_h

    async def fetch_geodvf_mutation(self, session: AsyncSession, ban_id: str, ban_label: str, cp: str) -> dict:
        """G6B : Lecture legere en cache communal Geo-DVF (2023-2024) sur les seules maisons retenues."""
        m_insee = re.match(r"^(\d{5})_", str(ban_id or ""))
        if not m_insee or not ban_label or not cp:
            return {}
        insee_c = m_insee.group(1)
        dept_c = insee_c[:2]
        adr_part = ban_label.split(cp)[0].strip()
        m_n = re.match(r"^(\d{1,4})", adr_part)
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
                    dt_m = str(d_row.get("date_mutation") or "")[:10]
                    return {
                        "date_vente": dt_m,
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

        # Verrous G5 : Collectifs BDNB/RNC, Compteurs Gaz Pros/Tertiaire, Bailleurs sociaux HLM/OPAC
        if (bdnb.get("nb_log") is not None and bdnb["nb_log"] >= 2) or bdnb.get("nb_rnc", 0) >= 2:
            return {"mode": "bdnb_collectif_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
        if bdnb.get("is_pro_or_tert"):
            return {"mode": "bdnb_pro_tertiaire_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
        if bdnb.get("is_social_or_pm"):
            return {"mode": "bdnb_hlm_social_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}

        is_1log_bdnb = (bdnb.get("nb_log") == 1)
        sol_tag = "Sol+" if (bdnb.get("solaire_mwh") and bdnb["solaire_mwh"] >= 10.0) else ""

        sel = (
            "identifiant_ban,type_batiment,etiquette_dpe,surface_habitable_logement,"
            "type_energie_principale_chauffage,cout_chauffage,annee_construction,periode_construction"
        )

        async def _finalize_house(mode_lbl: str, dpe_l: str, nrj_txt: str, surf_val, cout_val, an_val, is_exact: bool):
            # Verrou Eligibilite Travaux : exclure les logements deja DPE A ou B, ou neufs RT2012/RE2020 (>= 2013 sans DPE C..G)
            if dpe_l in ("A", "B"):
                return {"mode": "dpe_ab_performant_exclu", "dpe": dpe_l, "chauff": "", "surf": None, "cout": None, "annee": an_val, "exact_1log": False, "recent_sale": False}
            if not dpe_l or dpe_l == "?":
                if isinstance(an_val, int) and an_val >= 2013:
                    return {"mode": "maison_neuve_rt2012_exclue", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": an_val, "exact_1log": False, "recent_sale": False}

            # Post-enrichissement Geo-DVF (jardin m2 + date vente recente)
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
            base_nrj = re.sub(r"[|%]+", " ", base_nrj).strip()[:26]
            chauff_rich = f"{base_nrj} ({', '.join(extras)})" if extras else base_nrj
            chauff_rich = re.sub(r"[|%]+", " ", chauff_rich)[:56]

            return {
                "mode": mode_lbl,
                "dpe": dpe_l or "?",
                "chauff": chauff_rich,
                "surf": final_surf,
                "cout": cout_val,
                "annee": an_val if isinstance(an_val, int) else None,
                "exact_1log": is_exact or is_1log_bdnb,
                "recent_sale": recent_sale,
            }

        # ETAGE 1 : ADEME post-2021 exact_ban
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
                        dpe_l = str(m.get("etiquette_dpe") or "").strip().upper()
                        nrj = str(m.get("type_energie_principale_chauffage") or "?")
                        sf = m.get("surface_habitable_logement")
                        surf_i = int(round(float(sf))) if isinstance(sf, (int, float)) and sf > 15 else None
                        cout = m.get("cout_chauffage")
                        cout_i = int(round(float(cout))) if isinstance(cout, (int, float)) and 100 <= cout <= 25000 else None
                        an_raw = m.get("annee_construction") or bdnb.get("annee") or m.get("periode_construction")
                        an_val = int(an_raw) if isinstance(an_raw, (int, float)) else an_raw
                        return await _finalize_house("exact_ban", dpe_l, nrj, surf_i, cout_i, an_val, True)
            except Exception:
                pass

        # ETAGE 2 : ADEME pre-2021 ('dpe-france' 2013-2021) AVANT fallback BDNB 'DPE ?'
        if b_type == "housenumber" and b_label and b_cp:
            hist = await self.fetch_pre2021_dpe(session, b_label, b_cp)
            if hist.get("collectif"):
                return {"mode": "collectif_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
            if hist.get("dpe"):
                nrj_h = bdnb.get("nrj") or ("Gaz res." if bdnb.get("has_res_gas") else "DPE pre-2021")
                an_h = hist.get("annee") or bdnb.get("annee")
                return await _finalize_house("exact_ban", hist["dpe"], nrj_h, hist.get("surf"), None, an_h, True)

        # ETAGE 3 : BDNB (Maison 1 logement certifiee avec annee / surface / solaire / gaz)
        if bdnb and (bdnb.get("dpe") or bdnb.get("annee") or is_1log_bdnb or bdnb.get("surf_est")):
            nrj_b = bdnb.get("nrj") or ("Gaz res." if bdnb.get("has_res_gas") else "")
            if not nrj_b and bdnb.get("mur") and bdnb["mur"].upper() not in ("INDETERMINE", "AUTRES"):
                nrj_b = f"Murs {bdnb['mur'].title()}"
            return await _finalize_house("exact_ban", bdnb.get("dpe") or "?", nrj_b, bdnb.get("surf_est"), None, bdnb.get("annee"), is_1log_bdnb)

        # ETAGE 4 : Fallback ADEME rayon strict 45m (0 collectif dans les 45m)
        lon, lat = ban_info.get("lon"), ban_info.get("lat")
        if lon is not None and lat is not None and b_type in ("housenumber", "street", "locality"):
            g_val = f"{lon}:{lat}:45m" if self.ademe_geo_fmt == "lon_lat_colon" else f"{lon},{lat},45m"
            try:
                r = await session.get(ADEME_URL, params={"size": 8, "select": sel, "geo_distance": g_val}, timeout=6)
                if r.status_code == 200:
                    res = orjson.loads(r.content).get("results") or []
                    if res:
                        types = {str(x.get("type_batiment") or "").lower() for x in res}
                        if "appartement" in types or "immeuble" in types:
                            return {"mode": "collectif_exclu", "dpe": "", "chauff": "", "surf": None, "cout": None, "annee": None, "exact_1log": False, "recent_sale": False}
                        m = res[0]
                        dpe_l = str(m.get("etiquette_dpe") or "").strip().upper()
                        nrj = str(m.get("type_energie_principale_chauffage") or "?")
                        sf = m.get("surface_habitable_logement")
                        surf_i = int(round(float(sf))) if isinstance(sf, (int, float)) and sf > 15 else None
                        cout = m.get("cout_chauffage")
                        cout_i = int(round(float(cout))) if isinstance(cout, (int, float)) and 100 <= cout <= 25000 else None
                        an_raw = m.get("annee_construction") or m.get("periode_construction")
                        an_val = int(an_raw) if isinstance(an_raw, (int, float)) else an_raw
                        return await _finalize_house("rayon_120m", dpe_l, nrj, surf_i, cout_i, an_val, False)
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
                q_adr = f"{num_s} {' '.join(core_words)}".strip()
                try:
                    r = await session.get(SIRENE_URL, params={"q": q_adr, "code_postal": cp, "per_page": 10}, timeout=7)
                    if r.status_code == 200:
                        for ent in orjson.loads(r.content).get("results", []):
                            if str(ent.get("etat_administratif") or "") != "A":
                                continue
                            etabs = [ent.get("siege") or {}] + (ent.get("matching_etablissements") or [])
                            for et in etabs:
                                if str(et.get("code_postal") or "") != cp or str(et.get("etat_administratif") or "A") != "A":
                                    continue
                                et_num = str(et.get("numero_voie") or "").strip()
                                et_adr = strip_accents(f"{et.get('libelle_voie') or ''} {et.get('adresse') or ''}").lower()
                                if all(w in et_adr for w in core_words[:2]) and (not num_s or not et_num or et_num == num_s):
                                    res_pro = (True, f"ADR:{ent.get('nom_complet','')[:25]}")
                                    break
                            if res_pro[0]:
                                break
                except Exception:
                    pass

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
                                dirs = " ".join(
                                    strip_accents(f"{d.get('prenoms','')} {d.get('nom','')}").lower()
                                    for d in (ent.get("dirigeants") or [])
                                )
                                if len(nm_toks) >= 2 and all(t in (hay_nom + " " + dirs) for t in nm_toks[:2]):
                                    res_pro = (True, f"NOM:{ent.get('nom_complet','')[:25]}")
                                    break
                                if len(nm_toks) == 1 and len(surname) >= 4 and surname in hay_nom:
                                    if str(ent.get("nature_juridique") or "") == "1000" or ent.get("est_association"):
                                        res_pro = (True, f"EI:{ent.get('nom_complet','')[:25]}")
                                        break
                    except Exception:
                        pass
            await asyncio.sleep(0.12)

        self.sirene_cache[cache_k] = res_pro
        return res_pro

    async def geocode_ban(self, session: AsyncSession, street_txt: str, cp: str, commune_hint: str):
        q = f"{street_txt} {cp}".strip()
        try:
            r = await session.get(BAN_URL, params={"q": q, "postcode": cp, "limit": 1}, timeout=6)
            feats = (orjson.loads(r.content).get("features") or []) if r.status_code == 200 else []
            if not feats and commune_hint:
                r2 = await session.get(BAN_URL, params={"q": f"{street_txt} {commune_hint}", "limit": 1}, timeout=6)
                feats = (orjson.loads(r2.content).get("features") or []) if r2.status_code == 200 else []
            if feats:
                f0 = feats[0]
                p = f0.get("properties") or {}
                coords = (f0.get("geometry") or {}).get("coordinates") or [None, None]
                res_cp = str(p.get("postcode") or "")
                score = float(p.get("score") or 0.0)
                if res_cp[:2] in RA_SET and res_cp not in EXCLUDED_URBAN_CPS and score >= 0.56:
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
        # G3 : Desobfuscation statique in-place avant construction de l'arbre Lexbor
        deobf_html = deobfuscate_html_inline(html_str)
        tr = LexborHTMLParser(deobf_html)
        head_txt = f"{node_txt(tr.css_first('title'))} | {node_txt(tr.css_first('h1'))}"
        if PAGE_TITLE_VETO_RE.search(head_txt):
            self.funnel["rej_page_titre_b2b_tour"] += 1
            return []
        for bad in tr.css("script, style, noscript, nav, footer, svg, header"):
            bad.decompose()
        body_txt = tr.body.text(separator="\n", strip=True) if tr.body else ""
        all_cps = [c for c in RA_CP_RE.findall(body_txt[:22000]) if c in self.cp_info and self.cp_info[c]["is_pav"]]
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
                    if doc_cp and not RA_CP_RE.search(txt) and STREET_RE.search(txt):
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

            p0_txt = doc[0].get_text("text")[:800]
            if PAGE_TITLE_VETO_RE.search(p0_txt):
                self.funnel["rej_page_titre_b2b_tour"] += 1
                doc.close()
                return []

            sample_txt = "\n".join(doc[i].get_text("text") for i in range(min(nb_pages, 10)))

            # G4 : Fallback OCR Tesseract FRA si PDF scanne image-only (<= 5 pages et < 50 caracteres natifs)
            if len(sample_txt.strip()) < 50 and nb_pages <= 5 and self.has_tesseract:
                ocr_lines = []
                for pno in range(min(nb_pages, 4)):
                    try:
                        pix = doc[pno].get_pixmap(dpi=180)
                        proc = subprocess.run(
                            ["tesseract", "stdin", "stdout", "-l", "fra", "--psm", "6"],
                            input=pix.tobytes("png"),
                            capture_output=True,
                            timeout=12,
                        )
                        page_ocr = proc.stdout.decode("utf-8", errors="replace")
                        if pno == 0 and PAGE_TITLE_VETO_RE.search(page_ocr[:800]):
                            doc.close()
                            return []
                        ocr_lines.extend(ln.strip() for ln in page_ocr.splitlines() if ln.strip())
                        self.funnel["ocr_pages_lues"] += 1
                    except Exception:
                        break

                full_ocr = "\n".join(ocr_lines)
                all_cps_ocr = [c for c in RA_CP_RE.findall(full_ocr) if c in self.cp_info and self.cp_info[c]["is_pav"]]
                doc_cp_ocr = Counter(all_cps_ocr).most_common(1)[0][0] if len(set(all_cps_ocr)) == 1 else ""
                for idx_l, ln in enumerate(ocr_lines):
                    if PHONE_RE.search(ln):
                        win = normalize_obfuscated_text_unit(" | ".join(ocr_lines[max(0, idx_l - 1) : min(len(ocr_lines), idx_l + 2)])[:440])
                        if len(PHONE_RE.findall(win)) <= 2:
                            if doc_cp_ocr and not RA_CP_RE.search(win) and STREET_RE.search(win):
                                win = f"{win} [{doc_cp_ocr}]"
                            units.append(win)
                doc.close()
                return units

            all_cps = [c for c in RA_CP_RE.findall(sample_txt) if c in self.cp_info and self.cp_info[c]["is_pav"]]
            doc_cp = ""
            if all_cps:
                top_c, top_n = Counter(all_cps).most_common(1)[0]
                if len(set(all_cps)) == 1 or top_n >= max(3, int(0.75 * len(all_cps))):
                    doc_cp = top_c
            for pno in range(min(nb_pages, 30)):
                blocks = [b for b in doc[pno].get_text("blocks") if b[6] == 0 and b[4].strip()]
                blocks.sort(key=lambda b: (round(b[1] / 12.0), b[0]))
                for idx, b in enumerate(blocks):
                    txt = normalize_obfuscated_text_unit(" ".join(b[4].split()))
                    if PHONE_RE.search(txt):
                        if len(txt) < 38 and idx > 0 and abs(blocks[idx - 1][1] - b[1]) < 14:
                            txt = normalize_obfuscated_text_unit(" ".join(blocks[idx - 1][4].split()) + " | " + txt)
                        if 22 <= len(txt) <= 440 and len(PHONE_RE.findall(txt)) <= 2:
                            if doc_cp and not RA_CP_RE.search(txt) and STREET_RE.search(txt):
                                txt = f"{txt} [{doc_cp}]"
                            units.append(txt)
            doc.close()
        except Exception:
            return []
        return units

    async def save_owner(self, owner: dict) -> bool:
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
            "operateur_statut": owner["operateur_statut"],
            "telephones_secondaires": owner["telephones_secondaires"],
            "email_trouve": owner["email_trouve"] or None,
            "email_mx_valide": bool(owner["email_trouve"]) if owner["email_trouve"] else None,
            "emails_secondaires": owner["emails_secondaires"],
            "score_confiance": owner["score_confiance"],
            "source_matching": f"piste_b_v14_ra:{owner['canal']}",
            "notes_audit": owner["notes_audit"],
        }
        use_cols = [k for k in insert_map.keys() if k in self.pmc_cols]
        await self.db_q(
            f'INSERT INTO "06_habitat_b2c"."poc_matching_contacts" ({", ".join(chr(34)+c+chr(34) for c in use_cols)}) VALUES ({", ".join(["%s"]*len(use_cols))}) ON CONFLICT (id_ban) DO NOTHING;',
            [insert_map[c] for c in use_cols],
        )
        self.phone_index.add(tel_e164)
        self.session_saved.append(owner)
        return True

    async def qualify_and_save_candidate(
        self, session: AsyncSession, canal: str, main_ph: dict, sec_phones: str,
        prim_mail: str, sec_mails: str, street_str: str, cp: str,
        disp_name: str, sirene_nm_q: str, final_url: str,
        require_housenumber: bool = False, has_civility: bool = False
    ) -> bool:
        if main_ph["e164"] in self.phone_index:
            self.funnel["dej_en_base"] += 1
            return False

        # Verrou G1 : ARCEP Telecom (rejet VoIP B2B / blocs non attribues)
        arcep_ok, op_statut, arcep_cat = self.arcep.classify(main_ph["digits"])
        if not arcep_ok:
            self.funnel["rej_arcep_voip_b2b"] += 1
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
            self.funnel["rej_cp_hors_ra"] += 1
            return False

        ban = await self.geocode_ban(session, street_str, cp, c_meta["main_commune"])
        if not ban:
            self.funnel["rej_ban_introuvable"] += 1
            return False
        if require_housenumber and ban["type"] != "housenumber":
            self.funnel["rej_sans_numero_rue"] += 1
            return False

        cp_f = ban["postcode"]
        if cp_f not in self.cp_info or cp_f in EXCLUDED_URBAN_CPS:
            self.funnel["rej_ville_dense"] += 1
            return False
        c_meta = self.cp_info[cp_f]
        commune_f = ban["city"] or c_meta["main_commune"] or "Rhône-Alpes"
        is_pav_c, pct_efg_c = self.is_commune_pav(cp_f, commune_f)
        pct_efg = pct_efg_c if pct_efg_c > 0 else c_meta["pct_efg"]

        # Verrou G2 : Cascade Thermique ADEME + BDNB (rejet nb_log >= 2 & immeubles)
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
            tel_kind=main_ph["kind"],
            arcep_cat=arcep_cat,
            has_email=bool(prim_mail),
            has_named_owner=bool(disp_name),
            dpe_letter=therm["dpe"],
            chauff_raw=therm["chauff"],
            cout_eur=therm["cout"],
            annee_bati=therm["annee"],
            exact_1log=therm["exact_1log"],
        )
        if therm.get("recent_sale"):
            if main_ph["kind"] == "fixe_04" and not prim_mail:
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
            "unique_ban_key": f"{ban['id_ban'] or ('RA_' + cp_f)}#{main_ph['digits'][-6:]}",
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
            "final_url": final_url,
        })
        if saved:
            self.funnel["retenus_v14"] += 1
        return saved

    async def run_rotating_118000_booster(self, session: AsyncSession, batch_size: int = BATCH_118000_PER_RUN) -> int:
        todo = await self.db_q(
            """
            SELECT id, dept_hint, who_query
            FROM "06_habitat_b2c"."file_118000_ra"
            WHERE statut = 'PENDING'
            ORDER BY ordre_exec ASC, id ASC
            LIMIT %s;
            """,
            [batch_size],
        )
        if not todo:
            return 0

        sem_118 = asyncio.Semaphore(6)

        async def _fetch_who(row_q):
            qid = row_q["id"]
            who_q = str(row_q["who_query"]).strip()
            async with sem_118:
                try:
                    r = await session.get(
                        "https://www.118000.fr/search",
                        params={"who": who_q, "where": DEPT_WHERE_118000.get(str(row_q.get("dept_hint") or ""), "Isere"), "part": "1"},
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
                        graphs = data.get("@graph", [data]) if isinstance(data, dict) else []
                        for g in graphs:
                            if isinstance(g, dict) and g.get("@type") == "ItemList":
                                for el in g.get("itemListElement", []):
                                    item = (el.get("item") if isinstance(el, dict) else None) or {}
                                    if item.get("@type") != "Person":
                                        continue
                                    adr = item.get("address") or {}
                                    cp = str(adr.get("postalCode") or "").strip()
                                    if cp[:2] not in RA_SET or cp in EXCLUDED_URBAN_CPS:
                                        continue
                                    st = str(adr.get("streetAddress") or "").strip()
                                    nm = str(item.get("name") or "").strip()
                                    tel = str(item.get("telephone") or "").strip()
                                    if st and tel and re.match(r"^\d{1,4}\s+", st):
                                        found.append((nm, tel, st, cp, str(item.get("@id") or "https://www.118000.fr")))
                    await asyncio.sleep(0.18)
                    return qid, found
                except Exception:
                    return qid, []

        fetched = await asyncio.gather(*[_fetch_who(rq) for rq in todo])

        added_total = 0
        seen_local = set()
        done_ids = []
        all_118_hits = []
        for qid, hits in fetched:
            done_ids.append(qid)
            all_118_hits.extend(hits)
        # Prioriser les mobiles 06/07 avant les fixes 04
        all_118_hits.sort(key=lambda x: 0 if str(x[1]).startswith(("+336", "+337", "06", "07")) else 1)
        for nm, tel, st, cp, ref_url in all_118_hits:
                np = norm_phone(tel)
                if not np or np["e164"] in seen_local or np["e164"] in self.phone_index:
                    continue
                seen_local.add(np["e164"])
                if not nm or len(nm) < 3 or (re.match(r"^[A-Z]{4,}$", nm) and not re.search(r"[AEIOUY]", nm)):
                    continue
                if ROLE_OR_PRO_NAME_RE.search(nm) or BLOCK_VETO_RE.search(nm + " " + st):
                    self.funnel["rej_118000_pro_nom"] += 1
                    continue
                nm_pretty = " ".join(w.capitalize() if len(w) > 2 else w.upper() for w in nm.split()) if nm.isupper() else nm
                ok = await self.qualify_and_save_candidate(
                    session=session,
                    canal="V14_118000_particulier",
                    main_ph=np,
                    sec_phones="",
                    prim_mail="",
                    sec_mails="",
                    street_str=st,
                    cp=cp,
                    disp_name=nm_pretty[:55],
                    sirene_nm_q=nm,
                    final_url=ref_url,
                    require_housenumber=True,
                    has_civility=True,
                )
                if ok:
                    added_total += 1

        if done_ids:
            ph = ", ".join(["%s"] * len(done_ids))
            await self.db_q(
                f'UPDATE "06_habitat_b2c"."file_118000_ra" SET statut = \'DONE\', tested_at = CURRENT_TIMESTAMP WHERE id IN ({ph});',
                done_ids,
            )
        return added_total

    async def count_today_and_buffer(self, today_str: str):
        rows = await self.db_q(
            """
            SELECT
                COUNT(*) FILTER (WHERE lot_date = %s::date) AS lot_jour,
                COUNT(*) FILTER (WHERE lot_date IS NULL) AS tampon_ra
            FROM "06_habitat_b2c"."poc_matching_contacts"
            WHERE code_dept IN ('01','07','26','38','42','69','73','74')
              AND statut_cible = 'PARTICULIER_PUR'
              AND SUBSTR(COALESCE(source_matching, ''), 1, 8) = 'piste_b_'
              AND telephone_e164 IS NOT NULL;
            """,
            [today_str],
        )
        r = rows[0] if rows else {}
        return int(r.get("lot_jour") or 0), int(r.get("tampon_ra") or 0)

    async def allocate_daily_lot_and_log(self, today_str: str, credits_used: int, t_start: float):
        lot_now, _ = await self.count_today_and_buffer(today_str)
        need = max(0, TARGET_DAILY_LOT - lot_now)

        if need > 0:
            buf_rows = await self.db_q(
                """
                SELECT telephone_e164, code_dept
                FROM "06_habitat_b2c"."poc_matching_contacts"
                WHERE lot_date IS NULL
                  AND code_dept IN ('01','07','26','38','42','69','73','74')
                  AND statut_cible = 'PARTICULIER_PUR'
                  AND SUBSTR(COALESCE(source_matching, ''), 1, 8) = 'piste_b_'
                  AND telephone_e164 IS NOT NULL
                ORDER BY score_confiance DESC, CASE WHEN type_telephone = 'mobile' THEN 0 ELSE 1 END;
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
                await self.db_q(
                    f'UPDATE "06_habitat_b2c"."poc_matching_contacts" SET lot_date = %s::date WHERE telephone_e164 IN ({ph}) AND lot_date IS NULL;',
                    [today_str] + chosen,
                )

        st_rows = await self.db_q(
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
              AND SUBSTR(COALESCE(source_matching, ''), 1, 8) = 'piste_b_';
            """,
            [today_str],
        )
        st = st_rows[0] if st_rows else {}

        src_rows = await self.db_q(
            """
            SELECT SPLIT_PART(source_matching, ':', 2) AS canal, COUNT(*) AS nb
            FROM "06_habitat_b2c"."poc_matching_contacts"
            WHERE lot_date = %s::date
              AND statut_cible = 'PARTICULIER_PUR'
              AND SUBSTR(COALESCE(source_matching, ''), 1, 8) = 'piste_b_'
            GROUP BY 1 ORDER BY 2 DESC;
            """,
            [today_str],
        )
        _, tampon_after = await self.count_today_and_buffer(today_str)
        rem_q = await self.db_q("SELECT COUNT(*) AS nb FROM \"06_habitat_b2c\".\"file_queries_ra_proprio\" WHERE statut = 'PENDING';")
        restant_web = int((rem_q[0]["nb"] if rem_q else 0) or 0)
        rep_str = ", ".join(f"{r['canal'] or 'RA'}:{r['nb']}" for r in src_rows) + f" | DeptsRA:{st.get('nb_depts', 0)} | TamponRA:{tampon_after}"
        duree = round(time.time() - t_start, 1)

        if "run_date" in self.jcq_cols:
            await self.db_q(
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
            f"\n=== FIN COLLECTE V14.1-RA ({today_str}) : Lot_Jour={st.get('total_jour', 0)}/{TARGET_DAILY_LOT} | "
            f"Mobiles={st.get('nb_mobiles', 0)} | Emails={st.get('nb_emails', 0)} | DPE_EFG={st.get('nb_dpe_efg', 0)} | "
            f"Tampon_RA={tampon_after} | Credits_Run={credits_used} | File_SERP={restant_web} | {duree}s ==="
        )
        print(f"  Entonnoir V14.0 : {dict(self.funnel)}")

    async def run(self):
        t_start = time.time()
        today_str = datetime.datetime.now(PARIS_TZ).strftime("%Y-%m-%d")

        async with AsyncSession(impersonate="chrome") as session:
            await self.bootstrap(session)

            if self.only_118000:
                added_118 = await self.run_rotating_118000_booster(session, batch_size=80)
                print(f"  [0 cr | File rotative 118000.fr + BDNB + ARCEP] +{added_118} maisons individuelles 1-log qualifiees")
                await self.allocate_daily_lot_and_log(today_str, 0, t_start)
                return

            if not self.dry_run and not self.preview_run and not self.ignore_daily_spent:
                spent_rows = await self.db_q(
                    'SELECT COALESCE(credits_searchapi, 0) AS cr FROM "06_habitat_b2c"."journal_collecte_quotidienne" WHERE run_date = %s::date;',
                    [today_str],
                )
                already_spent = int((spent_rows[0]["cr"] if spent_rows else 0) or 0)
                if already_spent >= self.max_credits:
                    print(f"[SKIP_PLAFOND_QUOTIDIEN] {already_spent}/{self.max_credits} credits deja consommes le {today_str}.")
                    await self.allocate_daily_lot_and_log(today_str, 0, t_start)
                    return
                self.max_credits = max(1, self.max_credits - already_spent)

            lot_init, buf_init = await self.count_today_and_buffer(today_str)
            pending = await self.db_q(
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
                f"[INIT V14.1-RA] Date={today_str} | ARCEP={len(self.arcep.prefix_map)} blocs | OCR_Tesseract={self.has_tesseract} | "
                f"CP_pav={sum(1 for v in self.cp_info.values() if v['is_pav'])} | Lot={lot_init} | Tampon={buf_init} | Max_Cr={self.max_credits}"
            )
            if self.dry_run:
                return

            added_118 = await self.run_rotating_118000_booster(session, batch_size=BATCH_118000_PER_RUN)
            print(f"  [0 cr | File rotative 118000.fr] +{added_118} maisons individuelles qualifiees gratuitement")

            credits_used = 0
            visited_urls = set()
            fetch_sem = asyncio.Semaphore(12)
            q_idx = 0

            while q_idx < len(pending) and credits_used < self.max_credits:
                if (time.time() - t_start) > SOFT_RUNTIME_LIMIT_SEC:
                    print("  [STOP TEMPS] Garde-fou duree atteint.")
                    break
                if not self.preview_run and (lot_init + buf_init + len(self.session_saved)) >= (TARGET_DAILY_LOT + BUFFER_COMFORT_STOP):
                    print("  [STOP CONFORT] Lot 100 + reserve 90 atteints avant plafond credits.")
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
                    r_sa = await session.get(SEARCHAPI_URL, params=params_sa, timeout=25)
                    if r_sa.status_code == 429:
                        await asyncio.sleep(2.0)
                        r_sa = await session.get(SEARCHAPI_URL, params=params_sa, timeout=25)
                    if r_sa.status_code in (401, 402, 403, 429):
                        fb_k = (os.environ.get("SEARCH_API_KEY_FALLBACK") or os.environ.get("SEARCH_API_KEY_RA") or "").strip()
                        if fb_k and fb_k != self.search_key:
                            print("  [SearchAPI RA] Bascule automatique sur SEARCH_API_KEY_RA de secours...")
                            self.search_key = fb_k
                            q_idx -= 1
                            await asyncio.sleep(1.0)
                            continue
                        print(f"  [SearchAPI RA] Stop propre HTTP {r_sa.status_code} (file PENDING preservee).")
                        break
                    if r_sa.status_code != 200:
                        continue
                    credits_used += 1
                    org = orjson.loads(r_sa.content).get("organic_results") or []
                except Exception:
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
                                raw_b = rf.content[:2_800_000]
                                ctype = (rf.headers.get("content-type") or "").lower()
                                if raw_b.lstrip()[:6].startswith(b"%PDF-"):
                                    units.extend(self.extract_units_pdf(raw_b))
                                elif "html" in ctype or "text" in ctype or not ctype:
                                    units.extend(self.extract_units_dom(raw_b.decode("utf-8", errors="replace")))
                        except Exception:
                            pass
                    return final_u, units

                pages_out = await asyncio.gather(*[_prep_and_fetch(it) for it in org[:14]])

                q_retained = 0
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

                        cps = [c for c in RA_CP_RE.findall(blk) if c in self.cp_info]
                        if not cps or cps[0] in EXCLUDED_URBAN_CPS:
                            self.funnel["rej_cp_hors_ra_ou_dense"] += 1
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
                        if main_ph["e164"] in self.phone_index:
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
                        bad_block_mail = False
                        for em in raw_mails:
                            ok_m, clean_m, rsn_m = validate_personal_email(em, has_civility_in_block=has_civ)
                            if not ok_m:
                                self.funnel[f"rej_{rsn_m}"] += 1
                                bad_block_mail = True
                                break
                            if clean_m and clean_m not in valid_mails:
                                valid_mails.append(clean_m)
                        if bad_block_mail:
                            continue
                        prim_mail = valid_mails[0] if valid_mails else ""

                        disp_name, sirene_nm = clean_person_name(blk_clean, prim_mail)
                        ok_save = await self.qualify_and_save_candidate(
                            session=session,
                            canal=canal,
                            main_ph=main_ph,
                            sec_phones=" / ".join(p["pretty"] for p in parsed_phs[1:3]),
                            prim_mail=prim_mail,
                            sec_mails=" / ".join(valid_mails[1:3]),
                            street_str=street_str,
                            cp=cp,
                            disp_name=disp_name,
                            sirene_nm_q=sirene_nm,
                            final_url=final_u,
                            require_housenumber=False,
                            has_civility=has_civ,
                        )
                        if ok_save:
                            q_retained += 1

                if q_id > 0:
                    await self.db_q(
                        "UPDATE \"06_habitat_b2c\".\"file_queries_ra_proprio\" SET statut='DONE', nb_retenus=%s, tested_at=CURRENT_TIMESTAMP WHERE id=%s;",
                        [q_retained, q_id],
                    )
                if start_off == 0 and q_retained >= 2:
                    await self.db_q(
                        """
                        INSERT INTO "06_habitat_b2c"."file_queries_ra_proprio"
                            (ordre_exec, canal, code_dept, query_text, start_offset)
                        VALUES (1, %s, %s, %s, 20)
                        ON CONFLICT (query_text, start_offset) DO NOTHING;
                        """,
                        [canal, str(q_item["code_dept"]), q_txt],
                    )
                    pending.insert(q_idx, {"id": -1, "canal": canal, "code_dept": q_item["code_dept"], "query_text": q_txt, "start_offset": 20})

                if credits_used % 10 == 0 or credits_used == self.max_credits:
                    print(f"  [{credits_used:3d}/{self.max_credits} cr] +{len(self.session_saved)} proprietaires V14.0 qualifies (dont 118000={added_118})")

            await self.allocate_daily_lot_and_log(today_str, credits_used, t_start)


def main():
    parser = argparse.ArgumentParser(description="Collecteur B2C v14.1-RA (Rhone-Alpes Proprietaires Maisons)")
    parser.add_argument("--max-credits", type=int, default=None)
    parser.add_argument("--preview-run", action="store_true")
    parser.add_argument("--ignore-daily-spent", action="store_true")
    parser.add_argument("--only-118000", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args, _ = parser.parse_known_args()

    api_url = (os.environ.get("CME_DB_API_URL") or "https://api-cme.comprendre-mon-energie.fr").strip()
    db_tok = (os.environ.get("CME_DB_API_TOKEN") or "").strip()
    sa_key = (os.environ.get("SEARCH_API_KEY") or os.environ.get("SEARCHAPI_API_KEY") or "").strip()

    max_cr = args.max_credits if args.max_credits is not None else int(os.environ.get("CME_RA_MAX_CREDITS") or DEFAULT_MAX_CREDITS)
    max_cr = min(100, max(0, max_cr))

    if not db_tok:
        raise SystemExit("CME_DB_API_TOKEN manquant.")
    if not sa_key and not args.dry_run and not args.only_118000:
        raise SystemExit("SEARCH_API_KEY manquant.")

    col = CollectorV14RA(
        api_base=api_url,
        db_token=db_tok,
        search_key=sa_key,
        max_credits=max_cr,
        preview_run=args.preview_run,
        dry_run=args.dry_run,
        ignore_daily_spent=args.ignore_daily_spent,
        only_118000=args.only_118000,
    )
    asyncio.run(col.run())


if __name__ == "__main__":
    main()