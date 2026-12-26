"""
Profils nationaux et adaptateurs metier B2C v11 :
  - FR : France (CEE / PAC / Solaire) -> schema "06_habitat_b2c", BAN + ADEME (dpe03existant + dpe-v2 2013-2021) + SIRENE
  - ES : Espagne (CAEs - RD 36/2023)  -> schema "07_habitat_es_cae", CartoCiudad + Catastro OVCCallejero XML + filtre CIF/SL/SA
Inclut egalement la verification DNS MX reelle (dnspython avec cache RAM par domaine).
"""
import json
import re
import socket
import time
import unicodedata
import xml.etree.ElementTree as ET

try:
    import dns.resolver
    DNS_AVAILABLE = True
except ImportError:
    DNS_AVAILABLE = False

ADEME_DPE03 = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe03existant"
ADEME_DPEV2 = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe-v2-logements-existants"
CATASTRO_DNPPP_URL = "http://ovcservweb.catastro.meh.es/ovcservweb/OVCSWLocalizacionRC/OVCCallejero.asmx/Consulta_DNPPP"
CARTOCIUDAD_URL = "https://www.cartociudad.es/geocoder/api/geocoder/findJsonp"

_MX_CACHE = {}
_BAN_CACHE = {}
_SIRENE_CACHE = {}
_LAST_SIRENE_TS = 0.0

PARKING_MX_TOKENS = ("sedoparking", "parkingcrew", "bodis.com", "afternic", "above.com", "parklogic")

DEPT_FIXE_PREFIX_FR = {
    **{d: "01" for d in ("75", "77", "78", "91", "92", "93", "94", "95")},
    **{d: "02" for d in ("14", "18", "22", "27", "28", "29", "35", "36", "37", "41", "44", "45", "49", "50", "53", "56", "61", "72", "76", "85")},
    **{d: "03" for d in ("02", "08", "10", "21", "25", "39", "51", "52", "54", "55", "57", "58", "59", "60", "62", "67", "68", "70", "71", "80", "88", "89", "90")},
    **{d: "04" for d in ("01", "03", "04", "05", "06", "07", "11", "13", "15", "26", "2A", "2B", "30", "34", "38", "42", "43", "48", "63", "66", "69", "73", "74", "83", "84")},
    **{d: "05" for d in ("09", "12", "16", "17", "19", "23", "24", "31", "32", "33", "40", "46", "47", "64", "65", "79", "81", "82", "86", "87")},
}

# Zonage climatique hivernal CTE (DB-HE) par code province espagnol (2 premiers chiffres du CP)
ES_PROV_CTE = {
    "01": ("Alava", "D"), "02": ("Albacete", "D"), "03": ("Alicante", "B"), "04": ("Almeria", "A"),
    "05": ("Avila", "E"), "06": ("Badajoz", "C"), "07": ("Illes Balears", "B"), "08": ("Barcelona", "C"),
    "09": ("Burgos", "E"), "10": ("Caceres", "C"), "11": ("Cadiz", "A"), "12": ("Castellon", "B"),
    "13": ("Ciudad Real", "D"), "14": ("Cordoba", "B"), "15": ("A Coruna", "C"), "16": ("Cuenca", "D"),
    "17": ("Girona", "C"), "18": ("Granada", "C"), "19": ("Guadalajara", "D"), "20": ("Gipuzkoa", "C"),
    "21": ("Huelva", "A"), "22": ("Huesca", "D"), "23": ("Jaen", "C"), "24": ("Leon", "E"),
    "25": ("Lleida", "D"), "26": ("La Rioja", "D"), "27": ("Lugo", "D"), "28": ("Madrid", "D"),
    "29": ("Malaga", "A"), "30": ("Murcia", "B"), "31": ("Navarra", "D"), "32": ("Ourense", "D"),
    "33": ("Asturias", "C"), "34": ("Palencia", "D"), "35": ("Las Palmas", "A"), "36": ("Pontevedra", "C"),
    "37": ("Salamanca", "D"), "38": ("Santa Cruz de Tenerife", "A"), "39": ("Cantabria", "C"), "40": ("Segovia", "E"),
    "41": ("Sevilla", "B"), "42": ("Soria", "E"), "43": ("Tarragona", "B"), "44": ("Teruel", "E"),
    "45": ("Toledo", "D"), "46": ("Valencia", "B"), "47": ("Valladolid", "D"), "48": ("Bizkaia", "C"),
    "49": ("Zamora", "D"), "50": ("Zaragoza", "D"), "51": ("Ceuta", "B"), "52": ("Melilla", "A"),
}

ES_CIF_RE = re.compile(r"\b[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]\b", re.IGNORECASE)

MARKET_PROFILES = {
    "FR": {
        "country": "FR",
        "schema": "06_habitat_b2c",
        "gl": "fr",
        "hl": "fr",
        "default_zone": "H1",
        "hot_zones": ("H1", "H2"),
        "solar_zones": ("H2", "H3"),
        "default_offre_by_zone": {
            "H1": "PAC_ET_SSC_H1",
            "H2": "PAC_ET_SOLAIRE",
            "H3": "SOLAIRE_AUTOCONSO",
        },
        "priority_pac_offre": "PAC_AIR_EAU_PRIORITAIRE",
        "solar_offre": "SOLAIRE_AUTOCONSO",
        "phone_re": re.compile(
            r"(?<![\d+])((?:\+33|0033)\s*(?:\(\s*0\s*\)\s*)?[1-79](?:[\s.\-]?\d{2}){4}|0[1-79](?:[\s.\-]?\d{2}){4})(?!\d)"
        ),
        "addr_re": re.compile(
            r"\b(\d{1,4}\s*(?:bis|ter)?\s+(?:rue|route|chemin|impasse|place|avenue|all[ée]e|boulevard|lieu[- ]dit|hameau)\s+[A-Za-zÀ-ÿ0-9'’\- ]{3,45})",
            re.IGNORECASE,
        ),
        "civ_re": re.compile(
            r"\b((?:M\.?\s*(?:et|&)\s*Mme|Mr\.?\s*(?:et|&)\s*Mme|Mme\s*(?:et|&)\s*M\.?|Monsieur\s+et\s+Madame|"
            r"Mmes|Mme|Mlle\.?|Mr\.?|M\.|Monsieur|Madame)\s+[A-ZÀ-Ÿ][A-Za-zÀ-ÿ'’\- ]{2,38})"
        ),
        "labeled_owner_re": re.compile(
            r"(?:propri[ée]taires?|contact|loueur|éditeur|editeur|responsable\s+de\s+publication|chez)\s*[:\-]\s*"
            r"((?:M\.?|Mr\.?|Mme|Mlle|Monsieur|Madame)?\s*[A-ZÀ-Ÿ][A-Za-zÀ-ÿ'’\-]{2,22}(?:\s+[A-ZÀ-Ÿ][A-Za-zÀ-ÿ'’\-]{2,24}){1,2})"
        ),
        "detail_link_re": re.compile(
            r"/(?:hebergements?|meubles?|chambres?(?:-d-hotes)?|gites?|logements?|hotes?|fiches?|sejours?)/[a-z0-9\-_]{4,}/?$",
            re.IGNORECASE,
        ),
        "perso_email_domains": {
            "orange.fr", "wanadoo.fr", "gmail.com", "free.fr", "hotmail.fr", "hotmail.com",
            "laposte.net", "sfr.fr", "yahoo.fr", "yahoo.com", "outlook.fr", "outlook.com",
            "icloud.com", "bbox.fr", "live.fr", "neuf.fr", "aliceadsl.fr", "aol.com",
        },
        "bad_email_domains": (
            "example.com", "sentry.io", "wixpress.com", "wix.com", "wordpress.com",
            "gites-de-france", "clevacances", "airbnb.com", "booking.com", "ovh.net", "jimdo.com",
            "solocal.com", "pagesjaunes.fr", "118000.fr", "118712.fr", "mairie", "tourisme",
            "agglo", "cc-", "departement", "gouv.fr", "wanadoo.com", "ville-", "ot-",
            "maisonsetcites", "citedeselectriciens", "magasin", "quadro", "plurial",
            "maisonsdumonde", "poltronesofa", "lincroyable", "fedepeche", ".co.uk",
        ),
        "bad_email_prefixes": (
            "mairie", "contact@mairie", "accueil@ot", "office", "urbanisme", "dpo@", "webmaster@",
            "secretariat@", "service.client@", "serviceclient@", "sav@", "magasin@", "boutique@",
            "clients@", "commercial@", "presse@", "recrutement@", "rh@", "syndic@", "cabinet@",
        ),
        "blocked_site_domains": (
            "airbnb.", "booking.com", "abritel.fr", "tripadvisor.", "gites-de-france",
            "clevacances.com", "cybevasion.fr", "facebook.com", "instagram.com",
            "pagesjaunes.fr", "118000.fr", "118712.fr", "google.com", "google.fr", "leboncoin.fr",
            "fedepeche", "federation", "chasse", "maisonsdumonde", "poltronesofa", "lincroyable",
            "quadro.fr", "magasin", "store.", "shop.", "plurial", "novilia", "maisonsetcites",
            "citedeselectriciens", "societe.com", "pappers.fr", "seloger.com", "bienici.com",
            "syncbnb.com", "innfr.click", "keyfr.click", "lodgify.com", ".com.es",
            ".co.uk", ".de/", ".nl/",
        ),
        "collectif_bureau_pro_re": re.compile(
            r"\b("
            r"appartements?|apparts?|appts?|studios?|studettes?|duplex|triplex|lofts?|t1|t2|f1|f2|"
            r"coproprietes?|immeubles?|escaliers?|ascenseurs?|digicodes?|interphones?|hlm|bailleurs?|"
            r"batiments?\s+(?:[a-z0-9]|collectifs?|industriels?|commerciaux|administratifs?)|bat\.?\s+[a-z0-9]|"
            r"(?:1er|2e|2eme|3e|3eme|4e|4eme|5e|6e|dernier)\s+etage|"
            r"residences?\s+(?!secondaires?|principales?|individuelles?)|"
            r"(?:immeubles?|locations?|plateaux?|centres?)\s+de\s+bureaux?|"
            r"bureaux?\s+(?:professionnels?|commerciaux|administratifs?|a\s+louer|equipes?)|"
            r"centre\s+d[' ]affaires|coworking|siege\s+social|"
            r"local\s+(?:commercial|professionnel|industriel|d[' ]activite)|locaux\s+(?:commerciaux|professionnels|industriels|d[' ]activites?)|"
            r"zone\s+(?:industrielle|artisanale|commerciale|d[' ]activites?)|parc\s+d[' ]activites?|"
            r"cabinets?\s+(?:medical|dentaire|comptable|infirmier|kine|avocats?|immobilier|architecture|notarial)|"
            r"sarl|sas|sasu|eurl|sci|earl|gaec|scea|snc|selarl|siret|siren|rcs|syndics?|"
            r"agences?\s+immobilieres?|mandataires?|honoraires|orpi|century\s*21|iad|safti|conciergeries?|"
            r"boutiques?|magasins?|ameublement|mobilier|literie|maisons\s+du\s+monde|poltronesof|quadro|"
            r"entrepots?|hangars?|usines?|ateliers?\s+artisanaux|salles?\s+des\s+ventes|debarras|brocantes?|"
            r"mairies?\s+de|secretariats?\s+de\s+mairie|offices?\s+de\s+tourisme|horaires\s+d[' ]ouverture|"
            r"communautes?\s+de\s+communes|federations?|fedepeche|aappma|musees?|ehpad|cliniques?|hopital|"
            r"hotels?|campings?|mobil[- ]?homes?|villages?\s+vacances|resorts?|auberges?|relais|seminaires?|"
            r"premiere\s+classe|campanile|ibis|kyriad|aparthotel|apparthotel|adagio|pierre\s+&\s+vacances|belambra|"
            r"chateaux?|manoirs?|abbayes?|spas?\s+privatifs?|zen\s+spa|avec\s+spa|et\s+spa|love\s+room|suite\s+&\s+spa|"
            r"les\s+suites|city\s+relax|cabanes?|roulottes?|yourtes?|bulles?|tiny|insolites?|tipis?|glamping|peniches?"
            r")\b",
            re.IGNORECASE,
        ),
        "house_positive_re": re.compile(
            r"\b("
            r"maisons?|pavillons?|villas?|longeres?|fermes?|corps\s+de\s+ferme|chalets?|moulins?|granges?|"
            r"proprietes?|demeures?|mas|bastides?|maisonnettes?|plain[- ]pied|"
            r"jardins?\s+(?:clos|privatifs?|prives?|arbore)|terrains?\s+clos|cours?\s+fermees?|"
            r"chambres?\s+d['’ ]hotes?|chambres?\s+chez\s+l['’ ]habitant|logements?\s+chez\s+l['’ ]habitant|"
            r"hebergements?\s+chez\s+l['’ ]habitant|gites?\s+rura(?:l|ux)|gites?\s+independants?"
            r")\b",
            re.IGNORECASE,
        ),
        "bad_gmaps_types": (
            "hotel", "motel", "auberge", "camping", "parc de vacances", "agence", "association",
            "administration", "mairie", "musee", "attraction", "organisme", "logement social",
            "entrepreneur", "service", "magasin", "meuble", "ameublement", "mobilier", "decoration",
            "article", "boutique", "centre commercial", "restaurant", "cafe", "bar", "bureau",
            "espace de coworking", "siege social", "cabinet", "institut", "beaute", "bien-etre",
            "spa", "massage", "ecole", "sante", "medecin", "clinique", "syndic", "immobilier",
            "enchere", "brocante", "appartement", "immeuble", "residence", "copropriete",
        ),
        "allowed_gmaps_lodging": (
            "gite", "chambre d'hote", "chambres d'hote", "maison d'hote", "maisons d'hote",
            "maison de vacances", "chalet", "bed & breakfast", "b&b", "guest house", "cottage",
            "ferme", "moulin", "longere", "villa",
        ),
        "muni_url_prefixes": ("ville-de-", "ville-", "mairie-de-", "mairie-", "commune-de-", "commune-", "ot-", "tourisme-"),
        "owner_fallback_label": "Propriétaire",
        "house_note_prefix": "Maison",
    },
    "ES": {
        "country": "ES",
        "schema": "07_habitat_es_cae",
        "gl": "es",
        "hl": "es",
        "default_zone": "D",
        "hot_zones": ("E", "D", "C"),
        "solar_zones": ("C", "B", "A"),
        "default_offre_by_zone": {
            "E": "AEROTERMIA_CAE_PRIORITAIRE",
            "D": "AEROTERMIA_CAE_PRIORITAIRE",
            "C": "AEROTERMIA_Y_SOLAR_CAE",
            "B": "SOLAR_AUTOCONSUMO_Y_ACS_CAE",
            "A": "SOLAR_AUTOCONSUMO_Y_ACS_CAE",
        },
        "priority_pac_offre": "AEROTERMIA_CAE_PRIORITAIRE",
        "solar_offre": "SOLAR_AUTOCONSUMO_Y_ACS_CAE",
        "phone_re": re.compile(
            r"(?<![\d+])((?:\+34|0034)\s*[6-9](?:[\s.\-]?\d){8}|[6789]\d{2}(?:[\s.\-]?\d{2,3}){2,3})(?!\d)"
        ),
        "addr_re": re.compile(
            r"\b((?:calle|c/|avenida|avda\.?|plaza|camino|carretera|ctra\.?|paseo|partida|barrio|lugar|diseminado)\s+[A-Za-zÀ-ÿ0-9'’\-., ]{3,48})",
            re.IGNORECASE,
        ),
        "civ_re": re.compile(
            r"\b((?:D\.?\s*(?:y|e)\s*D[ñn]a\.?|Sr\.?\s*y\s*Sra\.?|Don|Do[ñn]a|D[ñn]a\.|D\.|Sr\.|Sra\.)\s+[A-ZÁÉÍÓÚÑ][A-Za-záéíóúñÁÉÍÓÚÑ'’\- ]{2,38})"
        ),
        "labeled_owner_re": re.compile(
            r"(?:propietarios?|titular|contacto|anfitri[óo]n|responsable)\s*[:\-]\s*"
            r"((?:D\.?|D[ñn]a\.?|Don|Do[ñn]a|Sr\.?|Sra\.?)?\s*[A-ZÁÉÍÓÚÑ][A-Za-záéíóúñ'’\-]{2,22}(?:\s+[A-ZÁÉÍÓÚÑ][A-Za-záéíóúñ'’\-]{2,24}){1,2})"
        ),
        "detail_link_re": re.compile(
            r"/(?:alojamientos?|casas?-rurales?|turismo-rural|viviendas?|hospedajes?|fichas?)/[a-z0-9\-_]{4,}/?$",
            re.IGNORECASE,
        ),
        "perso_email_domains": {
            "gmail.com", "hotmail.com", "hotmail.es", "outlook.es", "outlook.com",
            "yahoo.es", "yahoo.com", "telefonica.net", "movistar.es", "terra.es",
            "ono.com", "orange.es", "wanadoo.es", "jazztel.com", "icloud.com", "live.com",
        },
        "bad_email_domains": (
            "example.com", "sentry.io", "wixpress.com", "airbnb.", "booking.com",
            "escapadarural.com", "toprural.com", "clubrural.com", "idealista.com", "fotocasa.es",
            "ayuntamiento", "ayto", "diputacion", "turismo", ".gob.es", "junta", "generalitat",
        ),
        "bad_email_prefixes": (
            "ayuntamiento@", "alcaldia@", "oficinaturismo@", "turismo@", "informacion@ayto",
            "dpo@", "rgpd@", "webmaster@", "atencioncliente@", "comercial@", "rrhh@", "administracion@",
        ),
        "blocked_site_domains": (
            "airbnb.", "booking.com", "vrbo.com", "tripadvisor.", "escapadarural.com",
            "toprural.com", "clubrural.com", "tuscasasrurales.com", "idealista.com",
            "fotocasa.es", "pisos.com", "habitaclia.com", "milanuncios.com", "wallapop.com",
            "paginasamarillas.es", "facebook.com", "instagram.com", "google.com", "google.es",
            "einforma.com", "axesor.es", "infocif.es",
        ),
        "collectif_bureau_pro_re": re.compile(
            r"\b("
            r"pisos?|apartamentos?|aptos?|aticos?|estudios?|duplex|lofts?|"
            r"planta\s+[1-9]|[1-9](?:a|o|ª|º)\s*planta|escaleras?|puertas?\s+[a-z0-9]|"
            r"bloques?\s+[a-z0-9]|edificios?|comunidad\s+de\s+propietarios|ascensor|portero|"
            r"oficinas?|despachos?|locales?\s+comerciales?|naves?\s+industriales?|poligonos?\s+industriales?|"
            r"coworking|centro\s+de\s+negocios|s\.l\.u\.|s\.l\.|s\.a\.u\.|s\.a\.|s\.coop|sociedad\s+limitada|"
            r"inmobiliarias?|gestorias?|administradores?\s+de\s+fincas|agencias?\s+de\s+viajes|"
            r"hoteles?|hostales?|pensiones?|albergues?\s+municipales|campings?|glamping|aparthotel|"
            r"balnearios?|spas?\s+privados?|ayuntamiento\s+de|diputacion\s+de|oficina\s+de\s+turismo"
            r")\b",
            re.IGNORECASE,
        ),
        "house_positive_re": re.compile(
            r"\b("
            r"casas?\s+(?:rurales?|unifamiliares?|independientes?|aisladas?|adosadas?|de\s+pueblo|de\s+campo|particulares?)|"
            r"viviendas?\s+unifamiliares?|chalets?|villas?|masias?|caserios?|cortijos?|pazos?|casonas?|fincas?|"
            r"jardin\s+privado|parcela\s+propia|habitaciones?\s+en\s+casa"
            r")\b",
            re.IGNORECASE,
        ),
        "bad_gmaps_types": (
            "hotel", "hostal", "pension", "camping", "agencia", "inmobiliaria", "ayuntamiento",
            "oficina", "tienda", "comercio", "restaurante", "bar", "clinica", "edificio",
            "apartamento", "bloque", "spa", "balneario",
        ),
        "allowed_gmaps_lodging": (
            "casa rural", "alojamiento rural", "vivienda rural", "chalet", "villa",
            "masia", "caserio", "cortijo", "pazo", "bed & breakfast", "b&b", "casa de huespedes",
        ),
        "muni_url_prefixes": ("ayto-", "ayuntamiento-", "ajuntament-", "concello-", "turismo-"),
        "owner_fallback_label": "Propietario",
        "house_note_prefix": "Unifamiliar",
    },
}

STREET_STOP_FR = {
    "rue", "route", "avenue", "allee", "chemin", "impasse", "place", "boulevard",
    "lieu", "hameau", "saint", "sainte", "lotissement", "passage", "square", "quai",
}


def get_market_profile(country_code):
    code = (country_code or "FR").strip().upper()
    if code not in MARKET_PROFILES:
        raise ValueError(f"Pays non supporte : {code} (attendu: FR ou ES)")
    return MARKET_PROFILES[code]


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c))


def check_email_mx(email_addr):
    """Verifie l'existence d'un vrai serveur MX actif (rejette NXDOMAIN, domaines parques et Null MX RFC 7505)."""
    if not email_addr or "@" not in email_addr:
        return False
    dom = email_addr.split("@", 1)[1].strip().lower().rstrip(".")
    if not dom or "." not in dom:
        return False
    if dom in _MX_CACHE:
        return _MX_CACHE[dom]

    ok = False
    if DNS_AVAILABLE:
        try:
            answers = dns.resolver.resolve(dom, "MX", lifetime=4.0)
            exchanges = []
            for rdata in answers:
                exch = str(rdata.exchange).strip().lower().rstrip(".")
                if exch:
                    exchanges.append(exch)
            if exchanges and not any(any(p in ex for p in PARKING_MX_TOKENS) for ex in exchanges):
                ok = True
        except dns.resolver.NoAnswer:
            # Repli RFC 5321 sur enregistrement A uniquement si aucun MX (ni Null MX) n'est publie
            try:
                a_ans = dns.resolver.resolve(dom, "A", lifetime=3.0)
                ips = [str(r) for r in a_ans]
                if ips and not any(ip.startswith(("127.", "0.")) for ip in ips):
                    ok = True
            except Exception:
                ok = False
        except Exception:
            ok = False
    else:
        try:
            socket.getaddrinfo(dom, None)
            ok = True
        except Exception:
            ok = False

    _MX_CACHE[dom] = ok
    return ok


def select_best_verified_emails(email_list, perso_domains):
    """Trie les emails (messagerie personnelle d'abord), verifie le DNS MX et promeut le premier email MX-valide."""
    seen = []
    for em in email_list:
        c = (em or "").strip().lower().rstrip(".-_")
        if c and "@" in c and c not in seen:
            seen.append(c)
    if not seen:
        return None, None, None

    ordered = sorted(seen, key=lambda e: 0 if e.split("@", 1)[-1] in perso_domains else 1)
    mx_valid = [e for e in ordered if check_email_mx(e)]
    if mx_valid:
        prim = mx_valid[0]
        sec = " / ".join(mx_valid[1:]) if len(mx_valid) > 1 else None
        return prim, True, sec

    # Aucun MX valide : conserver le premier avec email_mx_valide = False pour trace d'audit
    return ordered[0], False, None


def normalize_phone_market(country, raw_p, dept_or_prov=None):
    if country == "ES":
        digits = re.sub(r"\D", "", str(raw_p or ""))
        if digits.startswith("0034") and len(digits) == 13:
            digits = digits[4:]
        elif digits.startswith("34") and len(digits) == 11:
            digits = digits[2:]
        if len(digits) != 9:
            return None, None, None
        if digits[0] in ("6", "7"):
            ptype = "mobile"
        elif digits[0] in ("8", "9") and not digits.startswith(("900", "901", "902", "905", "907", "800", "803", "806", "807")):
            ptype = f"fixe_{digits[:2]}"
        else:
            return None, None, None
        pretty = f"{digits[:3]} {digits[3:5]} {digits[5:7]} {digits[7:9]}"
        return pretty, "+34" + digits, ptype

    # Defaut FR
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
    elif dept_or_prov and pref == DEPT_FIXE_PREFIX_FR.get(dept_or_prov):
        ptype = f"fixe_{pref}"
    elif not dept_or_prov and pref in ("01", "02", "03", "04", "05"):
        ptype = f"fixe_{pref}"
    else:
        return None, None, None
    pretty = " ".join(digits[i : i + 2] for i in range(0, 10, 2))
    return pretty, "+33" + digits[1:], ptype


def _query_sirene_fr(q_str, cp, sess):
    global _LAST_SIRENE_TS
    cache_k = (cp, q_str.lower())
    if cache_k in _SIRENE_CACHE:
        return _SIRENE_CACHE[cache_k]
    elapsed = time.time() - _LAST_SIRENE_TS
    if elapsed < 0.15:
        time.sleep(0.15 - elapsed)
    ents = []
    for _ in range(2):
        try:
            _LAST_SIRENE_TS = time.time()
            r = sess.get(
                "https://recherche-entreprises.api.gouv.fr/search",
                params={"q": q_str, "code_postal": cp, "per_page": 5},
                timeout=8,
            )
            if r.status_code == 429:
                time.sleep(1.0)
                continue
            if r.status_code == 200:
                ents = r.json().get("results") or []
            break
        except Exception:
            break
    _SIRENE_CACHE[cache_k] = ents
    return ents


def qualify_strict_particulier_market(country, nom, addr_street, cp, context_txt, has_civil_fn, sess):
    if country == "ES":
        if ES_CIF_RE.search(context_txt or "") or ES_CIF_RE.search(nom or ""):
            return None
        low = strip_accents(f"{nom or ''} {context_txt or ''}").lower()
        if re.search(r"\b(s\.l\.u?|s\.a\.u?|s\.coop|comunidad\s+de\s+bienes|c\.b\.|registro\s+mercantil|gestion\s+turistica)\b", low):
            return None
        return "PARTICULIER_PUR"

    # FR : verification SIRENE adresse exacte + nom
    street_part = str(addr_street or "").split(",")[0].strip()
    m_num = re.match(r"^(\d{1,4})\b", street_part)
    num_exact = m_num.group(1) if m_num else ""
    street_tokens = [
        w for w in re.findall(r"[a-z]{4,}", strip_accents(street_part).lower())
        if w not in STREET_STOP_FR
    ]

    is_person_name = has_civil_fn(nom) and not str(nom or "").startswith("Propriétaire —")
    clean_nom = re.sub(
        r"^(?:M\.\s*(?:et\s*Mme)?|Mme\s*(?:et\s*M\.)?|Monsieur|Madame|Propri[ée]taire\s*—)\s*",
        "",
        str(nom or ""),
        flags=re.I,
    ).replace("(Propriétaire)", "").strip()
    name_tokens = [
        w for w in re.findall(r"[a-z]{3,}", strip_accents(clean_nom).lower())
        if w not in ("gite", "gites", "chambre", "chambres", "hote", "hotes", "maison", "villa", "meuble", "location", "tourisme", "ferme", "moulin")
        and w not in STREET_STOP_FR
    ]

    if num_exact and street_tokens:
        ents_addr = _query_sirene_fr(f"{num_exact} {' '.join(street_tokens[:3])} {cp}", cp, sess)
        for ent in ents_addr:
            if str(ent.get("etat_administratif") or "") != "A":
                continue
            siege = ent.get("siege") or {}
            if str(siege.get("code_postal") or "") == str(cp) and str(siege.get("numero_voie") or "").strip() == num_exact:
                voie_norm = strip_accents(str(siege.get("libelle_voie") or "")).lower()
                if any(tok in voie_norm for tok in street_tokens):
                    return None

    if clean_nom and len(clean_nom) >= 4 and not str(nom or "").startswith("Propriétaire —") and name_tokens:
        ents_name = _query_sirene_fr(f"{clean_nom[:40]} {cp}", cp, sess)
        for ent in ents_name:
            if str(ent.get("etat_administratif") or "") != "A":
                continue
            siege = ent.get("siege") or {}
            if str(siege.get("code_postal") or "") != str(cp):
                continue
            ent_norm = strip_accents(str(ent.get("nom_complet") or "")).lower()
            matched_toks = [t for t in name_tokens if len(t) >= 4 and t in ent_norm]
            if is_person_name:
                if len(name_tokens) >= 2 and len(matched_toks) >= 2:
                    return None
                if len(name_tokens) == 1 and len(matched_toks) == 1 and num_exact and str(siege.get("numero_voie") or "").strip() == num_exact:
                    return None
            else:
                if len(matched_toks) >= 1:
                    return None

    return "PARTICULIER_PUR"


def parse_dpe_v2_row_fr(row, num_exact=""):
    tb_raw = " ".join(
        str(row.get(k) or "")
        for k in ("tr002_type_batiment_description", "tr002_type_batiment_libelle", "type_batiment")
    ).lower()
    if any(w in tb_raw for w in ("appartement", "immeuble", "collectif")):
        btype = "collectif"
    elif "maison" in tb_raw or "individuel" in tb_raw:
        btype = "maison"
    else:
        btype = "inconnu"

    dpe = "?"
    for k in ("classe_consommation_energie", "etiquette_dpe"):
        v = str(row.get(k) or "").strip().upper()
        if v in ("A", "B", "C", "D", "E", "F", "G"):
            dpe = v
            break

    sf = None
    for k in ("surface_habitable", "surface_habitable_logement", "surface_thermique_lot"):
        val = row.get(k)
        if isinstance(val, (int, float)) and val > 0:
            sf = float(val)
            break
        if isinstance(val, str):
            try:
                fv = float(val.replace(",", "."))
                if fv > 0:
                    sf = fv
                    break
            except ValueError:
                pass

    en_blob = " ".join(
        str(v) for k, v in row.items()
        if v and ("energie" in k.lower() or "chauff" in k.lower())
        and not any(x in k.lower() for x in ("consommation", "classe", "ges"))
    )
    en_low = strip_accents(en_blob).lower()
    if "fioul" in en_low or "fuel" in en_low:
        energie = "Fioul (dpe-v2)"
    elif any(g in en_low for g in ("gaz", "gpl", "propane", "butane")):
        energie = "Gaz (dpe-v2)"
    elif any(b in en_low for b in ("bois", "granul", "buche", "biomasse")):
        energie = "Bois (dpe-v2)"
    elif "electr" in en_low:
        energie = "Elec. (dpe-v2)"
    elif "charbon" in en_low:
        energie = "Charbon (dpe-v2)"
    else:
        energie = "DPE-v2"

    addr_blob = " ".join(str(row.get(k) or "") for k in ("numero_rue", "geo_adresse", "nom_rue"))
    num_match = bool(num_exact and re.search(rf"(?<!\d){re.escape(num_exact)}(?!\d)", addr_blob))
    return {
        "btype": btype,
        "etiquette_dpe": dpe,
        "type_energie_principale_chauffage": energie,
        "surface_habitable_logement": sf,
        "num_match": num_match,
    }


def _verify_house_es_catastro(addr_street, c_info, full_context_txt, canal_tag, cfg, is_pav_fn, sess):
    cp = c_info["code_postal"]
    commune = c_info["nom_commune"]
    q_geo = f"{addr_street}, {cp} {commune}".strip(", ")
    geo = None
    try:
        r = sess.get(CARTOCIUDAD_URL, params={"q": q_geo, "countrycodes": "es"}, timeout=8)
        if r.status_code == 200 and r.text:
            raw_j = re.sub(r"^[^(]*\(|\)\s*;?\s*$", "", r.text.strip())
            d = json.loads(raw_j)
            if d and d.get("lat") is not None:
                geo = {
                    "id_ban": str(d.get("id") or f"ES_{cp}"),
                    "citycode": str(d.get("muniCode") or c_info.get("code_insee") or ""),
                    "type": "housenumber" if d.get("portalNumber") else "street",
                    "lon": float(d["lng"]),
                    "lat": float(d["lat"]),
                    "province": d.get("province") or "",
                    "muni": d.get("muni") or commune,
                    "tip_via": d.get("tip_via") or "CL",
                    "nom_via": d.get("address") or "",
                    "numero": str(d.get("portalNumber") or ""),
                }
    except Exception:
        pass

    # Verification XML directe sur la Sede Electronica del Catastro (OVCCallejero) si numero de voie connu
    if geo and geo.get("numero") and geo.get("nom_via") and geo.get("province"):
        try:
            rc = sess.get(
                CATASTRO_DNPPP_URL,
                params={
                    "Provincia": geo["province"],
                    "Municipio": geo["muni"],
                    "Sigla": geo["tip_via"][:2].upper(),
                    "Calle": geo["nom_via"],
                    "Numero": geo["numero"],
                },
                timeout=9,
            )
            if rc.status_code == 200 and "<" in rc.text:
                xml_clean = re.sub(r'\sxmlns="[^"]+"', "", rc.text, count=1)
                root = ET.fromstring(xml_clean)
                cudnp_el = root.find(".//cudnp")
                nb_units = int(cudnp_el.text) if (cudnp_el is not None and str(cudnp_el.text).isdigit()) else len(root.findall(".//rcdnp"))
                usos = [str(u.text or "").strip().lower() for u in root.findall(".//luso") if u.text]
                plantas = [str(p.text or "").strip() for p in root.findall(".//pt") if p.text and str(p.text).strip() not in ("00", "BJ", "SM", "")]
                if nb_units > 1 and len(plantas) >= 1:
                    return False, geo, None, "rejet_catastro_plurifamiliar", False
                if usos and not any("residencial" in u for u in usos):
                    return False, geo, None, "rejet_catastro_terciario", False
                if nb_units == 1 or (usos and all("residencial" in u for u in usos) and not plantas):
                    sfc_el = root.find(".//sfc")
                    ant_el = root.find(".//ant")
                    sf_val = float(sfc_el.text) if (sfc_el is not None and str(sfc_el.text).isdigit()) else None
                    if sf_val and (sf_val < 40 or sf_val > 480):
                        return False, geo, None, "rejet_surface_hors_unifamiliar", False
                    ant_txt = f"Catastro {ant_el.text}" if (ant_el is not None and ant_el.text) else "Unifamiliar"
                    hit_es = {
                        "etiquette_dpe": "E" if (ant_el is not None and str(ant_el.text).isdigit() and int(ant_el.text) < 2006) else "?",
                        "type_energie_principale_chauffage": ant_txt[:16],
                        "surface_habitable_logement": sf_val,
                    }
                    return True, geo, hit_es, "exact_ban", True
        except Exception:
            pass

    if not is_pav_fn(c_info):
        return False, geo, None, "rejet_ciudad_densa_sin_catastro", False
    if not cfg["house_positive_re"].search(strip_accents(full_context_txt or "").lower()):
        return False, geo, None, "rejet_sin_senal_unifamiliar", False
    return True, geo, None, "pas_de_dpe_adresse", False


def verify_individual_house_market(country, addr_street, c_info, full_context_txt, canal_tag, is_pav_fn, sess):
    cfg = get_market_profile(country)
    if country == "ES":
        return _verify_house_es_catastro(addr_street, c_info, full_context_txt, canal_tag, cfg, is_pav_fn, sess)

    # FR : BAN + ADEME dpe03existant (post-2021) + ADEME dpe-v2 (2013-2021) + morphologie communale
    cp = c_info["code_postal"]
    commune = c_info["nom_commune"]
    q_ban = re.sub(r",?\s*France\s*$", "", f"{addr_street or commune} {cp}", flags=re.I).strip()
    ban_key = (cp, c_info.get("code_insee") or "", q_ban.lower())

    if ban_key in _BAN_CACHE:
        geo = _BAN_CACHE[ban_key]
    else:
        params = {"q": q_ban, "limit": 1}
        if c_info.get("code_insee"):
            params["citycode"] = c_info["code_insee"]
        else:
            params["postcode"] = cp
        geo = None
        try:
            r = sess.get("https://api-adresse.data.gouv.fr/search/", params=params, timeout=8)
            feats = r.json().get("features") or [] if r.status_code == 200 else []
            if not feats and "citycode" in params:
                r = sess.get("https://api-adresse.data.gouv.fr/search/", params={"q": q_ban, "postcode": cp, "limit": 1}, timeout=8)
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
        _BAN_CACHE[ban_key] = geo

    sel03 = "identifiant_ban,type_batiment,etiquette_dpe,type_energie_principale_chauffage,surface_habitable_logement"

    # 1. ADEME dpe03existant exact_ban
    if geo and geo.get("type") == "housenumber" and geo.get("id_ban"):
        try:
            r1 = sess.get(
                f"{ADEME_DPE03}/lines",
                params={"size": 15, "select": sel03, "qs": f'identifiant_ban:"{geo["id_ban"]}"'},
                timeout=9,
            )
            if r1.status_code == 200:
                res1 = r1.json().get("results") or []
                if res1:
                    types1 = {str(x.get("type_batiment") or "").strip().lower() for x in res1}
                    if "appartement" in types1 or "immeuble" in types1:
                        return False, geo, None, "rejet_ademe_collectif", False
                    maisons1 = [x for x in res1 if str(x.get("type_batiment") or "").strip().lower() == "maison"]
                    if maisons1:
                        hit = maisons1[0]
                        sf = hit.get("surface_habitable_logement")
                        if isinstance(sf, (int, float)) and (sf < 40 or sf > 380):
                            return False, geo, None, "rejet_surface_hors_maison", False
                        return True, geo, hit, "exact_ban", True
        except Exception:
            pass

    # 2. ADEME dpe03existant rayon immediat 35m
    if geo and geo.get("type") in ("housenumber", "street") and geo.get("lon") is not None:
        try:
            r2 = sess.get(
                f"{ADEME_DPE03}/lines",
                params={"size": 10, "select": sel03, "geo_distance": f"{geo['lon']},{geo['lat']},35"},
                timeout=9,
            )
            if r2.status_code == 200:
                res2 = r2.json().get("results") or []
                if res2:
                    nb_appts = sum(1 for x in res2 if str(x.get("type_batiment") or "").strip().lower() in ("appartement", "immeuble"))
                    maisons2 = [x for x in res2 if str(x.get("type_batiment") or "").strip().lower() == "maison"]
                    if nb_appts > 0 and (len(maisons2) == 0 or nb_appts >= 2):
                        return False, geo, None, "rejet_ilot_collectif_35m", False
                    if maisons2:
                        hit = maisons2[0]
                        sf = hit.get("surface_habitable_logement")
                        if not (isinstance(sf, (int, float)) and (sf < 40 or sf > 380)):
                            return True, geo, hit, "rayon_120m", True
        except Exception:
            pass

    # 3. NOUVEAU V11 : Rattrapage ADEME historique dpe-v2 (2013-2021, 0 credit)
    m_num = re.match(r"^(\d{1,4})\b", str(addr_street or "").strip())
    num_exact = m_num.group(1) if m_num else ""
    v2_rows = []
    if geo and geo.get("type") in ("housenumber", "street") and geo.get("lon") is not None:
        try:
            rv2 = sess.get(
                f"{ADEME_DPEV2}/lines",
                params={"size": 10, "geo_distance": f"{geo['lon']},{geo['lat']},35"},
                timeout=9,
            )
            if rv2.status_code == 200:
                v2_rows = rv2.json().get("results") or []
        except Exception:
            pass

    if not v2_rows and num_exact and addr_street:
        st_toks = [w for w in re.findall(r"[a-z]{4,}", strip_accents(addr_street).lower()) if w not in STREET_STOP_FR]
        if st_toks:
            try:
                rv2_txt = sess.get(
                    f"{ADEME_DPEV2}/lines",
                    params={"size": 6, "q": f"{num_exact} {' '.join(st_toks[:2])} {cp}"},
                    timeout=8,
                )
                if rv2_txt.status_code == 200:
                    for cand_r in rv2_txt.json().get("results") or []:
                        blob_r = strip_accents(" ".join(str(v or "") for v in cand_r.values())).lower()
                        if cp in blob_r and any(t in blob_r for t in st_toks):
                            v2_rows.append(cand_r)
            except Exception:
                pass

    if v2_rows:
        parsed_v2 = [parse_dpe_v2_row_fr(x, num_exact=num_exact) for x in v2_rows]
        nb_col_v2 = sum(1 for p in parsed_v2 if p["btype"] == "collectif")
        maisons_v2 = [p for p in parsed_v2 if p["btype"] == "maison"]
        if nb_col_v2 > 0 and (len(maisons_v2) == 0 or nb_col_v2 >= 2):
            return False, geo, None, "rejet_dpev2_collectif", False
        valid_m_v2 = [
            p for p in maisons_v2
            if not (isinstance(p["surface_habitable_logement"], (int, float)) and (p["surface_habitable_logement"] < 40 or p["surface_habitable_logement"] > 380))
        ]
        if maisons_v2 and not valid_m_v2:
            return False, geo, None, "rejet_surface_hors_maison", False
        if valid_m_v2:
            valid_m_v2.sort(key=lambda p: (1 if p["num_match"] else 0, 1 if p["etiquette_dpe"] != "?" else 0), reverse=True)
            best_v2 = valid_m_v2[0]
            mode_v2 = "exact_ban" if (geo and geo.get("type") == "housenumber" and best_v2["num_match"]) else "rayon_120m"
            return True, geo, best_v2, mode_v2, True

    # 4. Sans DPE direct post-2021 ni 2013-2021 : filtre morphologique communal + signal maison
    if not is_pav_fn(c_info):
        return False, geo, None, "rejet_ville_dense_sans_dpe_maison", False

    norm_ctx = strip_accents(re.sub(r"https?://\S+", " ", full_context_txt or "")).lower()
    has_house_signal = bool(cfg["house_positive_re"].search(norm_ctx)) or canal_tag in (
        "S8_chambre_habitant", "S9_rando_accueil_rural", "S6_terroir_habitant", "S10_maisons_particuliers",
    )
    pop_c = int(c_info.get("population") or 0)
    ratio_c = (int(c_info.get("nb_dpe_maisons") or 0) / pop_c) if pop_c > 0 else 0.20
    is_rural_village = pop_c <= 5000 and ratio_c >= 0.15

    if not has_house_signal and not is_rural_village:
        return False, geo, None, "rejet_meuble_sans_preuve_maison", False

    if geo and geo.get("type") in ("housenumber", "street") and geo.get("lon") is not None:
        try:
            r3 = sess.get(
                f"{ADEME_DPE03}/lines",
                params={"size": 1, "select": sel03, "qs": "type_batiment:(maison OR Maison)", "geo_distance": f"{geo['lon']},{geo['lat']},90"},
                timeout=8,
            )
            if r3.status_code == 200 and r3.json().get("results"):
                hit3 = r3.json()["results"][0]
                sf3 = hit3.get("surface_habitable_logement")
                if not (isinstance(sf3, (int, float)) and (sf3 < 40 or sf3 > 380)):
                    return True, geo, hit3, "rayon_120m", False
        except Exception:
            pass

    return True, geo, None, "pas_de_dpe_adresse", False
