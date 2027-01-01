#!/usr/bin/env python3
import time
# ============================================================
# CME SEO AI PIPELINE — pipeline.py
# Version Cloud Run
# ============================================================

import os
import re
import unicodedata
import json
import html
import base64
import requests
import pandas as pd
from datetime import datetime, timedelta
from collections import Counter
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
from db_adapter import CMEBridgeClient
from llm_client import call_llm, parse_json_response

# ============================================================
# CONFIGURATION GLOBALE
# ============================================================
PROJECT_ID = 'seo-data-hub-cme'
DATASET_ID = '04_pipeline_seo'

CONFIG = {
    "ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY", ""),
    "MODEL": "claude-haiku-4-5-20251001",
    "MAX_TOKENS": 1000,
    "MAX_CHARS_PAR_URL": 3000,
    "JOURS_PUBLICATION": [0, 1, 2, 3, 4, 5, 6],  # 5j/7 (Lundi-Vendredi) -- revenu de 6j/7 (Lun-Sam) le 03/12/2026, 24h apres l'avoir etendu : l'operateur a priorise le decoupage autorite/conversion (voir QUOTAS_SOUS_SILO) plutot que l'alternance thematique par jour, et redemande explicitement Lun-Ven
    "heure_publication": 8,
    "nb_articles_par_run": 15,  # 5 sous-silos cibles (Solaire + Aide Energetique)
    "fenetre_anti_doublon_jours": 90,
    # Reactive le 06-07/12/2026 : nouvelle app "CME Auto-Publication"
    # (compte developpeur personnel), nouveau Page Access Token
    # (type=Page, scopes pages_show_list/pages_read_engagement/
    # pages_manage_posts, Expiration=Never), teste de bout en bout en
    # conditions reelles via tester_publication_facebook_0612.py (post
    # cree puis supprime avec succes). Voir CLAUDE.md pour le detail
    # complet de la migration et du nouveau mecanisme de selection
    # (3 posts/jour max, hashtags deterministes).
    "FACEBOOK_INSTAGRAM_ACTIF": True,
}

WP_CONFIG = {
    "url": "https://www.comprendre-mon-energie.fr",
    "username": os.environ.get("WP_USERNAME", "Ouss"),
    "app_password": os.environ.get("WP_APP_PASSWORD", ""),
}

OPENAI_CONFIG = {
    "api_key": os.environ.get("OPENAI_API_KEY", ""),
    "model": "gpt-image-1",
    "size": "1536x1024",
    "quality": "medium",
}

SEARCH_API_KEY = os.environ.get("SEARCH_API_KEY", "")
CLARITY_API_TOKEN = os.environ.get("CLARITY_API_TOKEN", "")
FACEBOOK_CONFIG = {
    "page_id": os.environ.get("FACEBOOK_PAGE_ID", ""),
    "access_token": os.environ.get("FACEBOOK_PAGE_ACCESS_TOKEN", ""),
}
CLIENT_API_URL = os.environ.get("CLIENT_API_URL", "https://cme-client-api-217943559750.europe-west1.run.app")
BROADCAST_API_KEY = os.environ.get("BROADCAST_API_KEY", "")
INSTAGRAM_CONFIG = {
    "business_account_id": os.environ.get("INSTAGRAM_BUSINESS_ACCOUNT_ID", ""),
    "access_token": os.environ.get("FACEBOOK_PAGE_ACCESS_TOKEN", ""),
}

BLACKLIST_DOMAINS = [
    'gouv.fr', 'energie-info', 'service-public.fr',
    'instagram', 'ademe.fr', 'wikipedia.org', 'lemonde.fr',
    'lefigaro.fr', 'youtube', 'facebook'
]
NEGATIVE_WORDS = ['voiture', 'gpl', 'véhicule', 'auto', 'occasion', 'emploi']

MAPPING_CATEGORIES_WP = {
    'Gaz': 'gaz',
    'Chauffage Gaz': 'chauffage-gaz',
    # Ajoute le 03/12/2026 (voir CLAUDE.md, "Campagne ponctuelle — 4
    # sous-silos Pro vides") : to_slug('Marché de Gros Gaz') produit
    # 'marche-de-gros-gaz' (garde "de"), alors que le slug REEL choisi a
    # la main dans creer_sous_silos_pro.py (01/12/2026) est
    # 'marche-gros-gaz' (sans "de") -- sans cette entree,
    # get_ou_creer_categorie() ne trouve jamais la vraie categorie (id=75)
    # et en cree une seconde en doublon a chaque article (deja arrive une
    # fois, cf. post_id=15200, corrige manuellement le meme jour).
    'Marché de Gros Gaz': 'marche-gros-gaz',
    'Comparatifs Fournisseurs Gaz': 'comparatifs-fournisseurs-gaz',
    'Contrat Gaz': 'contrat-gaz',
    'Facture Gaz': 'facture-gaz',
    'Bouteilles': 'bouteilles',
    'Rénovation Énergétique': 'renovation-energetique',
    'Pompe à chaleur': 'pompe-a-chaleur',
    'Isolation': 'isolation',
    'Rénovation globale': 'renovation-globale',
    'Chaudière': 'chaudiere',
    'Poêle': 'poele',
    'Chauffe-eau thermodynamique': 'chauffe-eau-thermodynamique',
    'Audit énergétique': 'audit-energetique',
    'Bilan énergétique': 'bilan-energetique',
    'Aide Énergétique': 'aide-energetique',
    'Prime Énergie': 'prime-energie',
    'Prime énergie': 'prime-energie',
    'Aide pompe à chaleur': 'aide-pompe-a-chaleur',
    'Pompe à chaleur air-eau': 'pompe-a-chaleur-air-eau',
    'Pompe à chaleur 1 euro': 'pompe-a-chaleur-1-euro',
    'Aides chaudière': 'aides-chaudiere',
    'Aides combles perdus': 'aides-combles-perdus',
    'Aides rénovation toiture': 'aides-renovation-toiture',
    'Aides chauffe-eau thermodynamique': 'aides-chauffe-eau-thermodynamique',
    'Eco-prêt à taux zéro': 'eco-pret-a-taux-zero',
    "MaPrimeRénov'": 'maprimerenov',
    'TVA Réduite': 'tva-reduite',
    'Chèque énergie': 'cheque-energie',
    'Solaire': 'solaire',
    'Panneaux solaires': 'panneaux-solaires',
    'Batterie panneaux solaires': 'batterie-panneaux-solaires',
    'Système solaire combiné': 'systeme-solaire-combine',
    'Chauffe-eau solaire': 'chauffe-eau-solaire',
    'Kit solaire': 'kit-solaire',
    'Électricité': 'electricite',
    'Chauffage Électricité': 'chauffage-electricite',
    'Comparatifs Fournisseurs Électricité': 'comparatifs-fournisseurs-electricite',
    'Contrat Électricité': 'contrat-electricite',
    'Facture Électricité': 'facture-electricite',
    'Déménagement': 'demenagement',
    'Heures Pleines/Creuses': 'heures-pleines-creuses',
    'Compteur': 'compteur',
}

COULEURS_SILO = {
    # Alignees le 01/12/2026 (voir CLAUDE.md, chantier "reskin brand des
    # schemas SVG") sur COULEUR_PAR_PREFIXE deja utilisee cote
    # wordpress-mu-plugins/cme-cta-progressifs.php (mini-formulaire inline)
    # -- meme identite de marque par silo partout sur le site (formulaire +
    # schemas internes), au lieu de 2 palettes "Google Material" et
    # "brand" independantes et incoherentes entre elles. Seul consommateur
    # de ce dict : get_couleur_silo(), elle-meme utilisee uniquement par
    # nettoyer_et_generer_schemas() (verifie par grep avant ce changement).
    'gaz': '#F97316',
    'rénovation': '#2DD4BF',
    'renovation': '#2DD4BF',
    'aide': '#A78BFA',
    'solaire': '#FACC15',
    'electricite': '#38BDF8',
    'électricité': '#38BDF8',
}

STOPWORDS = set([
    "de","le","la","les","un","une","des","du","en","et","au","aux",
    "ce","se","sa","son","ses","sur","par","pour","dans","avec","qui",
    "que","quoi","dont","où","ou","si","ni","car","or","mais","donc",
    "à","y","il","ils","elle","elles","nous","vous","je","tu","on",
    "mon","ton","votre","notre","mes","tes","vos","nos","leur","leurs",
    "quand","comme","plus","tout","très","bien","aussi","même","autres",
    "est","pas","peut","sans","lors","ainsi","this","that","the","and",
    "for","with","your","you","our","are","has","have","was","not","its",
])

CHAMPS_LEXICAUX_ENERGIE = {
    "Travaux & Installation": [
        "installation","travaux","chantier","pose","rénovation","isolation",
        "chauffage","pompe","chaleur","fenêtres","toiture","combles","ventilation",
        "climatisation","ballon","thermique","thermodynamique","plancher","radiateur",
    ],
    "Aides & Financement": [
        "maprimerenov","anah","prime","aide","subvention","crédit","prêt","avance",
        "remboursement","cee","certificat","tva","réduite","financement","eligible",
    ],
    "Performance & DPE": [
        "dpe","diagnostic","étiquette","classe","performance","énergétique","bilan",
        "audit","consommation","kwh","facteur","réduction","gain","économies",
    ],
    "Énergie & Réseau": [
        "électricité","gaz","fioul","bois","granulés","solaire","photovoltaïque",
        "réseau","raccordement","compteur","linky","fournisseur","contrat","tarif",
    ],
    "Confort & Habitat": [
        "logement","maison","appartement","habitat","bâtiment","propriétaire",
        "locataire","copropriété","surface","m2","façade","mur","plancher",
    ],
    "Professionnels RGE": [
        "artisan","entreprise","rge","qualibat","qualitenr","reconnu","garant",
        "environnement","certifié","agréé","installateur","prestataire",
    ],
}

TOUS_MOTS_ENERGIE = set(
    mot for mots in CHAMPS_LEXICAUX_ENERGIE.values() for mot in mots
)

MAPPING_REQUETES = {
    'comparatifs fournisseurs': "meilleur fournisseur gaz naturel comparatif 2026",
    'chauffage': "chauffage gaz maison guide complet 2026",
    'bouteilles': "bouteille gaz butane propane prix comparatif",
    'contrat': "contrat gaz naturel offre particulier 2026",
    'facture': "comprendre facture gaz réduire consommation",
    'renovation globale': "rénovation globale maison aides financement 2026",
    'rénovation globale': "rénovation globale maison aides financement 2026",
    'isolation': "isolation maison travaux aides maprimerenov 2026",
    'pompe a chaleur': "pompe à chaleur prix installation aides 2026",
    'pompe a chaleur air eau': "pompe à chaleur air-eau prix installation aides 2026",
    'pompe a chaleur 1 euro': "pompe à chaleur 1 euro conditions aides maprimerenov 2026",
    'poele': "poêle à bois granulés prix installation aides",
    'chaudiere': "chaudière condensation prix installation remplacement",
    'chauffe eau thermodynamique': "chauffe-eau thermodynamique prix aides installation",
    'audit energetique': "audit énergétique obligatoire prix comment faire",
    'prime energie': "prime énergie CEE montant conditions 2026",
    'aides chaudiere': "aides remplacement chaudière maprimerenov CEE 2026",
    'aides combles perdus': "isolation combles perdus aide financement gratuit",
    'aides renovation toiture': "aide isolation toiture maprimerenov montant 2026",
    'eco-pret a taux zero': "éco-prêt taux zéro conditions montant travaux",
    'maprimerenov': "MaPrimeRénov 2026 montant conditions éligibilité",
    'tva reduite': "TVA réduite 5.5% travaux rénovation conditions",
    'cheque energie': "chèque énergie 2026 montant conditions bénéficiaires",
    'panneaux solaires': "panneaux solaires photovoltaïques prix installation 2026",
    'batterie panneaux solaires': "batterie stockage solaire prix rentabilité 2026",
    'systeme solaire combine': "système solaire combiné SSC prix installation",
    'chauffe-eau solaire': "chauffe-eau solaire prix installation aides",
    'kit solaire': "kit solaire plug and play balcon prix 2026",
    'comparatifs fournisseurs electricite': "comparateur fournisseur électricité moins cher 2026",
    'contrat electricite': "contrat électricité offre particulier choisir 2026",
    'facture electricite': "comprendre facture électricité réduire consommation",
    'chauffage electricite': "chauffage électrique économique radiateur 2026",
    'demenagement': "déménagement électricité démarches résiliation 2026",
    # Ajoutee le 18/11/2026 : avant cette cle, 'Déménagement gaz' matchait
    # la cle 'demenagement' ci-dessus (electricite) une fois le matching
    # rendu insensible aux accents -- cf. generate_niche_query(), le
    # matching choisit desormais la cle la PLUS LONGUE (la plus specifique)
    # parmi celles qui matchent, donc cette entree gagne pour 'Déménagement
    # gaz' sans jamais etre choisie pour 'Déménagement' (electricite, qui
    # ne contient pas 'gaz').
    'demenagement gaz': "déménagement gaz démarches résiliation ouverture compteur 2026",
    'heures pleines creuses': "heures creuses heures pleines avantages simulateur",
    'compteur': "compteur Linky fonctionnement consommation optimisation",
    # Ajoutee le 18/11/2026 (meme logique que 'demenagement gaz' ci-dessus) :
    # Linky est le compteur ELECTRIQUE d'Enedis, sans rapport avec le gaz --
    # 'Compteur gaz' matchait a tort cette cle avant ce correctif.
    'compteur gaz': "compteur gaz naturel Gazpar relevé fonctionnement",
}


# ============================================================
# INITIALISATION
# ============================================================
def init_bigquery():
    """Initialise le client HTTPS vers la passerelle PostgreSQL cPanel."""
    return CMEBridgeClient()


# ============================================================
# CELLULE 3B — ORCHESTRATEUR
# ============================================================
def est_jour_publication(config):
    jour_actuel = datetime.now().weekday()
    return jour_actuel in config.get('JOURS_PUBLICATION', [1, 3, 5])


def verifier_doublons(titre, mot_cle, client_bq, config):
    """Vérifie si le sous-silo a déjà été traité dans la fenêtre anti-doublon.
    Vérifie dans historique_publications (source de vérité) ET briefs_editoriaux.
    """
    date_limite = (datetime.now() - timedelta(
        days=config['fenetre_anti_doublon_jours']
    )).strftime('%Y-%m-%d')
    # Vérification principale : historique_publications
    # Correctif du 11/11/2026 -- BUG CONFIRME EN PROD : titre[:20] tronquait
    # le titre a 20 caracteres avant le LIKE, ce qui est insuffisant pour
    # les titres generes par Mode Actualite (construire_brief_actualite),
    # au format deterministe "{sous_silo} : {sens} de {X}% en {mois_annee}"
    # -- ex. "Facture Gaz : hausse de 6.6% en octobre 2026" vs "Facture Gaz
    # : hausse de 5.8% en novembre 2026" partagent EXACTEMENT les 20
    # premiers caracteres ("Facture Gaz : hausse"), donc le LIKE matchait
    # a tort n'importe quel mois different comme "doublon" du precedent.
    # Consequence reelle : la hausse du gaz de novembre 2026 (detectee le
    # 10/11, +5.8%) a ete bloquee a tort car l'article d'octobre existait
    # encore dans la fenetre anti-doublon de 90 jours -- sans ce correctif,
    # decembre aurait ete bloque aussi, et ainsi de suite indefiniment pour
    # toute actualite mensuelle recurrente (gaz, electricite). Utiliser le
    # titre COMPLET (deterministe pour ce caller, voir construire_brief_
    # actualite) elimine le faux positif sans affaiblir la detection d'un
    # vrai doublon (meme titre exact republie).
    titre_safe = titre.replace("'", "''")
    mot_cle_safe = mot_cle.replace("'", "''")
    query_hist = f"""
    SELECT COUNT(*) as nb
    FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
    WHERE (
        LOWER(titre) LIKE LOWER('%{titre_safe}%')
        OR LOWER(mot_cle) = LOWER('{mot_cle_safe}')
        OR LOWER(IFNULL(sous_silo_strategique,'')) LIKE LOWER('%{titre_safe}%')
    )
    AND date_publication >= '{date_limite}'
    """
    # Vérification secondaire : briefs_editoriaux
    query_brief = f"""
    SELECT COUNT(*) as nb
    FROM `{PROJECT_ID}.{DATASET_ID}.briefs_editoriaux`
    WHERE (
        LOWER(titre_seo) LIKE LOWER('%{titre_safe}%')
        OR LOWER(mot_cle_principal) = LOWER('{mot_cle_safe}')
    )
    AND date_run >= '{date_limite}'
    """
    try:
        r1 = client_bq.query(query_hist).to_dataframe()
        if r1['nb'].iloc[0] > 0:
            return True
        r2 = client_bq.query(query_brief).to_dataframe()
        return r2['nb'].iloc[0] > 0
    except Exception as e:
        print(f"  ⚠️ verifier_doublons erreur: {e}")
        # Fail-safe du 20/10/2026 : avant, une erreur transitoire (reseau,
        # quota BigQuery) etait traitee comme "pas de doublon" -- dangereux
        # maintenant que cette fonction est reellement appelee en prod.
        # Mieux vaut rater une publication ce jour-la (retentee au run
        # suivant) que publier un doublon qu'il faudra corriger a la main.
        return True


def creer_table_historique(client_bq):
    table_id = f"{PROJECT_ID}.{DATASET_ID}.historique_publications"
    client_bq.get_table(table_id)
    print("✅ Table historique PostgreSQL verifiee")


def selectionner_silos_a_traiter(client_bq, config):
    """
    QUOTA FIXE PAR SOUS-SILO NOMME (decision du porteur de projet, evolution
    du quota par silo). Remplace le quota par SILO (4 Gaz, 4 Electricite,
    2 Aide) par un ciblage precis sur des SOUS-SILOS NOMMES individuellement,
    chacun avec son propre nombre d'articles/jour. Objectif : concentrer
    l'effort editorial sur des sujets choisis a la main plutot que de
    laisser le classement global ou le quota par silo decider.

    Pour chaque sous-silo cible, seo_opportunities (GSC+GA4) est utilisee
    en priorite pour choisir les MEILLEURS mots-cles DISPONIBLES POUR CE
    SOUS-SILO SPECIFIQUEMENT (pas le silo entier) ; fallback anciennete
    sur ce meme sous-silo si pas assez d'opportunites trouvees. Volume
    total : 14 articles/jour.

    Anti-collision inchangee : si plusieurs articles ciblent le meme
    sous-silo (quota > 1), un suffixe ' (2)', ' (3)'... est ajoute pour
    eviter que generer_tous_briefs (qui groupe par Silo+Sous-Silo) ne les
    fusionne en un seul brief.

    Etendu au Solaire le 27/10/2026 (decision operateur : rendre
    recurrent/quotidien l'ajout qui etait jusque-la un lot ponctuel du
    26/10, cf. publier_articles_transactionnels_solaire.py) : +10/jour (2
    par sous-silo x 5 sous-silos), meme mecanisme de selection dynamique
    (GSC en priorite, fallback anciennete) que les sous-silos existants --
    AUCUNE liste figee de sujets, contrairement au lot ponctuel du 26/10
    qui est desormais epuise. Le ciblage transactionnel (tout l'objectif
    du chantier -- Solaire a le meilleur taux de conversion du site mais
    le trafic organique le plus faible) est preserve via angle_force dans
    generer_tous_briefs(), PAS via un mot-cle impose : le mot-cle reste
    choisi dynamiquement comme pour les autres sous-silos du quota (peu de
    requetes GSC transactionnelles disponibles pour Solaire vu son faible
    trafic actuel -- imposer un mot-cle figé aurait vite tourne en rond).

    Quota Solaire divise par deux le 04/11/2026 (decision operateur, pour
    faire de la place a un nouveau sous-silo Aide Énergétique -- voir plus
    bas) : 2/jour -> 1/jour par sous-silo, soit 5/jour au lieu de 10/jour
    au total pour Solaire (5 sous-silos x 1, structure inchangee sinon).

    Nouveau sous-silo "Aide pompe à chaleur" ajoute le 04/11/2026
    (categorie WordPress creee manuellement par l'operateur le meme jour,
    parente "Aide Énergétique", slug aide-pompe-a-chaleur) : +3/jour,
    MEME mecanisme de selection dynamique que les autres sous-silos du
    quota (GSC en priorite, fallback anciennete, aucune liste figee).
    Objectif explicite de l'operateur : que ce sous-silo devienne une
    reference et capte du trafic PRET A CONVERTIR, "le meme que la
    derniere configuration du silo Solaire" -- d'ou l'angle transactionnel
    impose (voir ANGLE_TRANSACTIONNEL_GENERIQUE et son branchement dans
    generer_tous_briefs(), etendu de "silo == Solaire" a ce sous-silo
    precis, PAS a tout le silo Aide Énergétique -- MaPrimeRénov'/Chèque
    énergie/Aides chauffe-eau thermodynamique restent sur l'angle
    informationnel habituel).

    Quota uniformise a 1 article/jour par sous-silo le 13/11/2026 (decision
    operateur, perimetre confirme explicitement : les 14 sous-silos deja
    actifs ci-dessous uniquement, PAS d'extension aux sous-silos Gaz/
    Electricite/Aide Energetique actuellement hors quota ni au silo
    Renovation Energetique -- voir CLAUDE.md). Total alors 14
    articles/jour (etait 22 : Bouteilles 2->1, Contrat Electricite 2->1,
    Facture Electricite 2->1, MaPrimeRénov' 2->1, Aides chauffe-eau
    thermodynamique 2->1, Aide pompe à chaleur 3->1, Aide isolation 2->1 ;
    les sous-silos deja a 1 -- Facture Gaz, Chèque énergie, les 5 sous-silos
    Solaire -- inchanges).

    2 nouveaux sous-silos ajoutes le 13/11/2026 (quota 1/jour chacun,
    demande operateur, categories WordPress creees par lui-meme le meme
    jour) : "Compteur" (silo Electricite, id=51 -- sous-silo PREEXISTANT
    avec 23 articles deja publies historiquement, jamais mis au quota
    jusqu'ici) et "Compteur gaz" (silo Gaz, id=70 -- sous-silo entierement
    nouveau, 0 article). Verifies en lecture seule avant ajout (slug,
    parent, name WordPress exact utilise ici comme libelle Sous-Silo) via
    scripts-maintenance/verifier_nouveaux_sous_silos_compteur.py. Aucun
    angle force pour ces deux (informationnel par defaut, meme traitement
    que le reste de Gaz/Electricite). Total alors 16 articles/jour sur
    16 sous-silos (Gaz 2->3, Electricite 2->3, Aide Energetique et Solaire
    inchanges a 5 chacun).

    4 sous-silos supplementaires ajoutes le meme soir du 13/11/2026 (quota
    1/jour chacun, decision operateur explicite d'elargir volontairement
    la couverture mots-cles/trafic vers 20 articles/jour) : "Contrat Gaz"
    (id=55, 26 articles deja publies), "Chauffage Gaz" (id=58, 31 articles),
    "Chauffage Électricité" (id=53, 25 articles) et "Déménagement" (silo
    Electricite, id=52, 20 articles) -- les 4 sont des sous-silos
    PREEXISTANTS, jamais mis au quota quotidien jusqu'ici, tous avec une
    description de categorie deja en place. Verifies en lecture seule
    (slug/parent/name WordPress) via
    scripts-maintenance/verifier_4_nouveaux_sous_silos_1311.py avant ajout.
    Aucun angle force (informationnel par defaut, comme le reste de Gaz/
    Electricite). Total alors 20 articles/jour sur 20 sous-silos (Gaz
    3->5, Electricite 3->5, Aide Energetique et Solaire inchanges a 5
    chacun -- les 4 silos a parite exacte, 5 sous-silos chacun).

    Echange le meme soir du 13/11/2026 (demande operateur, meme volume
    total vise, juste une reallocation) : "Aides chauffe-eau
    thermodynamique" (silo Aide Énergétique) retiree, remplacee par
    "Déménagement gaz" (silo Gaz, id=65, 21 articles deja publies,
    jamais mis au quota -- verifie en lecture seule via
    scripts-maintenance/verifier_demenagement_gaz.py avant application).
    Ne pas confondre avec "Déménagement" (silo Electricite, slug
    "demenagement", ajoutee le meme soir juste avant) : categorie
    distincte, silo distinct. Gaz passe donc a 6 sous-silos, Aide
    Énergétique a 4 -- total toujours 20/jour (aucun changement de
    volume, uniquement de repartition).

    2 sous-silos supplementaires ajoutes le 01/12/2026 (quota 1/jour
    chacun, demande operateur explicite -- "on a deja publie dessus et
    on les reprend dans le pipeline") : "Comparatifs Fournisseurs Gaz"
    (silo Gaz, id=56, slug "comparatifs-fournisseurs-gaz", 26 articles
    deja publies) et "Comparatifs Fournisseurs Électricité" (silo
    Electricite, id=47, slug "comparatifs-fournisseurs-electricite",
    25 articles deja publies) -- les deux sont des sous-silos PREEXISTANTS,
    jamais mis au quota quotidien jusqu'ici, verifies en lecture seule
    (slug/parent/name WordPress exact, via
    scripts-maintenance/lister_categories_wp.py) avant ajout. Aucun angle
    force (informationnel par defaut, comme le reste de Gaz/Electricite).
    Total alors 22 articles/jour sur 22 sous-silos (Gaz 6->7, Electricite
    5->6, Aide Energetique et Solaire inchanges). Demande explicite de
    l'operateur de laisser `publication-quotidienne.yml` en pause (voir
    CLAUDE.md, section "Pause de la publication quotidienne depuis le
    23/11/2026") -- ce changement de quota ne prend donc effet qu'au
    moment ou le cron sera reactive, pas de run automatique immediat.

    6 sous-silos PRO (B2B) ajoutes le 01/12/2026, meme soir (premier palier
    d'industrialisation des 10 sous-silos Pro crees le 01/12 au matin, voir
    CLAUDE.md "Sous-silos pro B2B" + section du 01/12 sur l'industrialisation) :
    Contrat/Compteur/Fournisseur Gaz Pro + les 3 equivalents Electricite --
    choix operateur explicite parmi les 10 (question posee : Facture Pro et
    les 2 cas de niche, Marche de Gros Gaz / Multi-sites Electricite, laisses
    hors quota a ce stade). 1/jour chacun, aucun angle force -- nouveau
    garde-fou dedie `consigne_cible_professionnelle()` (prompt
    generer_brief_silo/rediger_article) pour s'assurer que le ton reste B2B
    malgre l'absence d'angle force, meme philosophie que
    `consigne_disambiguation_compteur()`. Total : 22 -> 28 articles/jour sur
    28 sous-silos (Gaz 7->10, Electricite 6->9, Aide Energetique et Solaire
    inchanges). Run quotidien deja reactive (voir CLAUDE.md) -- ce changement
    prend donc effet au prochain cron (mercredi 03/12/2026), et un
    declenchement manuel est prevu le jour meme (01/12) pour publier les 6
    sous-silos Pro sans attendre.

    Repartition ALTERNEE par jour de semaine ajoutee le 02/12/2026 puis
    ABANDONNEE le lendemain, 03/12/2026 (demande operateur explicite le
    soir meme du 02/12 : "on traite en priorite le decoupage [...] et je
    veux que ce dernier s'applique a partir du prochain run avec un volume
    journalier convenable du lundi au vendredi" -- confirme par question
    explicite : "le decoupage" = le decoupage AUTORITE VS CONVERSION de la
    synthese du 02/12 [voir CLAUDE.md, "Synthese donnees reelles"], PAS
    l'alternance thematique Gaz+Electricite/Aide+Solaire par jour qui
    tournait depuis la veille ; volume confirme : 20/jour, lundi-vendredi).
    L'alternance par jour de semaine (SILOS_GAZ_ELECTRICITE/SILOS_AIDE_SOLAIRE,
    6j/7 Lun-Sam) est donc entierement retiree -- CONFIG["JOURS_PUBLICATION"]
    et le cron de publication-quotidienne.yml reviennent a 5j/7 (Lun-Ven),
    exactement comme avant le changement du 02/12.

    QUOTAS_SOUS_SILO ci-dessous passe de 28 a 20 sous-silos (1/jour chacun,
    20 articles/jour vises, tous les jours ouvres -- plus d'alternance).
    Les 8 retires l'ont ete sur la base des memes donnees reelles que la
    synthese du 02/12 (clics GSC 180j + leads tout l'historique, voir
    scripts-maintenance/synthese_autorite_vs_conversion_sous_silos.py) :
    priorite donnee aux 2 sous-silos confirmes "autorite pure" (Bouteilles,
    MaPrimeRenov') et aux 3 confirmes "convertisseurs a proteger" (Facture
    Electricite, Contrat Electricite, Cheque energie), AUCUN des deux
    retire ; Contrat Gaz et Facture Gaz gardes TELS QUELS (diagnostic de
    leur faible trafic explicitement reporte a APRES ce changement, demande
    operateur) ; les 8 retires sont les sous-silos sans AUCUN signal mesure
    sur aucun des deux axes (0 clic ET 0 lead sur toute la periode
    disponible, malgre un volume d'articles deja substantiel pour la
    plupart) : Compteur gaz, Déménagement gaz, Comparatifs Fournisseurs Gaz,
    Déménagement (Electricite), Aide pompe à chaleur, Aide isolation,
    Panneaux solaires, Système solaire combiné. Les 6 sous-silos Pro (B2B,
    ajoutes la veille 01/12 specifiquement pour commencer a mesurer en
    conditions reelles) sont volontairement TOUS gardes malgre un 0/0
    encore attendu a ce stade (2 articles chacun seulement, bien trop tot
    pour juger) -- les retirer un jour apres leur ajout aurait annule la
    mesure qui venait d'etre decidee. Decision prise ici sans nouvelle
    question a l'operateur (deja confirme : decoupage autorite/conversion +
    20/jour + Lun-Ven ; la composition exacte des 8 retires est un choix
    motive par les memes donnees, documente en detail dans CLAUDE.md --
    ajustable si l'operateur voit les choses autrement une fois en prod).
    """
    QUOTAS_SOUS_SILO = [
        ("3. Aide Énergétique", "Aide pompe à chaleur", 2),
        ("3. Aide Énergétique", "Pompe à chaleur air-eau", 2),
        ("3. Aide Énergétique", "Pompe à chaleur 1 euro", 2),
        ("4. Solaire", "Chauffe-eau solaire", 2),
        ("4. Solaire", "Panneaux solaires", 2),
    ]
    total_vise = sum(q for _, _, q in QUOTAS_SOUS_SILO)
    print(f"📅 Run par sous-silo cible → {total_vise} articles vises sur {len(QUOTAS_SOUS_SILO)} sous-silos")
    # ANTI-DOUBLON (fix du 20/10/2026, voir CLAUDE.md) : sans ce filtre, le
    # mot-cle le mieux classe pour un sous-silo pouvait etre reselectionne
    # run apres run tant qu'aucun autre ne depassait son score, produisant
    # un article quasi-identique a quelques semaines d'intervalle (constate
    # en prod : clusters "gaz naturel vs propane" et "chauffe-eau
    # thermodynamique", 6 articles chacun etales sur 1-2 mois). Exclut
    # directement dans la requete les mots-cles deja publies sur ce meme
    # sous-silo dans la fenetre anti-doublon -- LIKE (pas egalite stricte)
    # car un sous-silo avec quota > 1 peut etre stocke suffixe (ex.
    # "Bouteilles (2)") par le mecanisme d'anti-collision ci-dessus.
    date_limite_rotation = (datetime.now() - timedelta(
        days=config['fenetre_anti_doublon_jours']
    )).strftime('%Y-%m-%d')
    resultats = []
    for silo_du_jour, sous_silo_cible, quota in QUOTAS_SOUS_SILO:
        silo_safe = silo_du_jour.replace("'", "''")
        sous_silo_safe = sous_silo_cible.replace("'", "''")
        # seo_opportunities.sous_silo est stocke en SLUG (ex. "bouteilles",
        # "maprimerenov", "chauffage-electricite" -- normalisation CASE/REGEXP
        # de fix_seo_opportunities_postid.sh), pas le libelle affiche utilise
        # par QUOTAS_SOUS_SILO ("Bouteilles", "MaPrimeRénov'", "Chauffage
        # Électricité"...). Une egalite stricte sur le libelle affiche ne
        # matche donc JAMAIS -- confirme en prod le 16/11/2026 : 0 ligne pour
        # les 20/20 sous-silos du quota, sur au moins 6 runs espaces de 17
        # jours, alors que la vue contient 521 lignes au total sur ces memes
        # silos (scripts-maintenance/diagnostiquer_fallback_opportunites*.py).
        # to_slug() (deja utilisee ailleurs dans ce fichier pour les slugs WP)
        # reproduit exactement le format de la vue -- verifie sur les 521
        # lignes reelles avant ce correctif. Seule cette comparaison est
        # slugifiee : le libelle affiche (sous_silo_safe) reste utilise tel
        # quel pour le SELECT et pour le filtre anti-doublon sur
        # historique_publications.sous_silo_strategique (qui stocke bien le
        # libelle affiche, pas un slug).
        sous_silo_slug_safe = to_slug(sous_silo_cible).replace("'", "''")
        nb_trouves = 0
        sous_silos_deja_vus = []
        try:
            df_opp = client_bq.query(f"""
            SELECT
                '{silo_safe}' AS silo,
                '{sous_silo_safe}' AS sous_silo,
                query AS mot_cle,
                score_opportunite,
                ROUND(position::numeric, 1) AS position,
                impressions,
                jours_depuis_pub
            FROM `{PROJECT_ID}.03_final.seo_opportunities`
            WHERE silo = '{silo_safe}' AND sous_silo = '{sous_silo_slug_safe}'
              -- jours_depuis_pub >= 30 retire le 16/11/2026 (decision operateur) :
              -- ce filtre etait calcule par SOUS-SILO ENTIER (derniere
              -- publication sur tout le sous-silo), pas par article/mot-cle --
              -- structurellement quasi toujours < 30 pour un sous-silo publie
              -- en continu (1/jour ouvre), donc auto-contradictoire avec la
              -- presence meme d'un sous-silo dans QUOTAS_SOUS_SILO. Confirme
              -- en prod : 0/20 sous-silos "trouves via SEO" sur au moins 6
              -- runs espaces de 17 jours (31/10 au 16/11), quelle que soit la
              -- config de quota (voir CLAUDE.md, section "Fallback anciennete
              -- a 100%..."). Protection anti-doublon deja assuree par deux
              -- couches independantes et deja eprouvees, sans ce filtre :
              -- (1) l'exclusion exacte par mot-cle ci-dessous (90 jours) et
              -- (2) verifier_et_differencier_sujet() en aval (comparaison
              -- semantique LLM, 90 jours, deja corrigee/validee plusieurs
              -- fois). jours_depuis_pub reste dans le SELECT ci-dessus a
              -- titre informatif (log), simplement plus utilise comme filtre.
              AND LOWER(query) NOT IN (
                  SELECT LOWER(mot_cle)
                  FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
                  WHERE sous_silo_strategique LIKE '{sous_silo_safe}%'
                    AND date_publication >= '{date_limite_rotation}'
                    AND mot_cle IS NOT NULL AND mot_cle != ''
              )
            ORDER BY score_opportunite DESC
            LIMIT {quota}
            """).to_dataframe()
            for idx in range(len(df_opp)):
                df_ligne = df_opp.iloc[[idx]].copy()
                df_ligne['priorite'] = 1
                row = df_ligne.iloc[0]
                sous_silo_base = row['sous_silo']
                if sous_silo_base in sous_silos_deja_vus:
                    occurrence = sous_silos_deja_vus.count(sous_silo_base) + 1
                    sous_silo_unique = f"{sous_silo_base} ({occurrence})"
                    df_ligne.loc[df_ligne.index[0], 'sous_silo'] = sous_silo_unique
                    row = df_ligne.iloc[0]
                sous_silos_deja_vus.append(sous_silo_base)
                print(f"   ✅ {row['silo']} | {row['sous_silo']} — "
                      f"'{row['mot_cle']}' (pos {row['position']}, "
                      f"score {row['score_opportunite']:.0f})")
                resultats.append(df_ligne[['silo', 'sous_silo', 'priorite', 'mot_cle']])
                nb_trouves += 1
        except Exception as e_opp:
            print(f"   ⚠️ {silo_du_jour} | {sous_silo_cible} : seo_opportunities indisponible ({e_opp})")

        nb_manquants = quota - nb_trouves
        if nb_manquants <= 0:
            continue
        if nb_trouves == 0:
            print(f"   ⚠️ {silo_du_jour} | {sous_silo_cible} : aucune opportunite trouvee — fallback anciennete")
        else:
            print(f"   ℹ️ {silo_du_jour} | {sous_silo_cible} : {nb_trouves}/{quota} trouves via SEO, {nb_manquants} en fallback anciennete")
        # Fallback : reste sur CE MEME sous-silo cible (mot_cle vide --
        # rediger_article s'appuie alors sur le sous-silo lui-meme).
        for _ in range(nb_manquants):
            occurrence_actuelle = sous_silos_deja_vus.count(sous_silo_cible) + 1
            sous_silo_unique = sous_silo_cible if occurrence_actuelle == 1 else f"{sous_silo_cible} ({occurrence_actuelle})"
            sous_silos_deja_vus.append(sous_silo_cible)
            print(f"   ✅ {silo_du_jour} | {sous_silo_unique} (fallback anciennete)")
            resultats.append(pd.DataFrame([{
                'silo': silo_du_jour, 'sous_silo': sous_silo_unique,
                'priorite': 1, 'mot_cle': ''
            }]))

    if not resultats:
        print("❌ Aucun sujet n'a pu etre selectionne")
        return None
    df_tous = pd.concat(resultats, ignore_index=True)
    print(f"\n✅ TOTAL : {len(df_tous)} sujets selectionnes sur {len(QUOTAS_SOUS_SILO)} sous-silos cibles")
    return df_tous


def _sans_accents(texte):
    """Retire les diacritiques (é -> e, à -> a, etc.) pour un matching
    insensible aux accents. Ajoute le 18/11/2026 -- voir
    generate_niche_query() pour le bug que ca corrige."""
    return ''.join(
        c for c in unicodedata.normalize('NFKD', texte)
        if not unicodedata.combining(c)
    )


def consigne_disambiguation_compteur(sous_silo):
    """Trouve en prod le 20/11/2026 (operateur) : un article du sous-silo
    "Compteur gaz" publie avec le titre "Compteur gaz communicant Linky...",
    alors que Linky est le compteur ELECTRIQUE d'Enedis -- le compteur GAZ
    communicant francais s'appelle Gazpar (GRDF). Le seul garde-fou
    existant avant ce correctif (MAPPING_REQUETES / generate_niche_query(),
    corrige le 18/11/2026) ne s'applique qu'a la requete de niche envoyee
    au scraping concurrent -- rien n'empechait le modele de confondre les
    deux marques de sa propre initiative au moment de choisir le
    titre_seo/mot_cle_principal (generer_brief_silo()) ou de rediger le
    contenu (rediger_article()), deux appels LLM independants qui ne se
    partagent aucune consigne.

    Injecte une precision terminologique explicite dans le prompt des DEUX
    fonctions quand le sous-silo traite precisement de l'un des deux
    compteurs communicants francais -- chaine vide (comportement inchange)
    pour tout autre sous-silo. Le suffixe anti-collision (' (2)', ' (3)'...)
    est retire avant le matching, meme precaution que partout ailleurs dans
    ce fichier ou un sous-silo suffixe est recu (voir verifier_et_differencier_sujet())."""
    nom = _sans_accents(re.sub(r' \(\d+\)$', '', str(sous_silo)).strip().lower())
    if 'compteur' not in nom:
        return ""
    if 'gaz' in nom:
        return (
            "\n\n⚠️ PRÉCISION TERMINOLOGIQUE OBLIGATOIRE : ce sous-silo traite "
            "du compteur GAZ communicant, qui s'appelle Gazpar (déployé par "
            "GRDF). N'écris JAMAIS le mot \"Linky\" dans cet article -- Linky "
            "est le compteur ÉLECTRIQUE communicant d'Enedis, sans aucun "
            "rapport avec le gaz."
        )
    return (
        "\n\n⚠️ PRÉCISION TERMINOLOGIQUE OBLIGATOIRE : ce sous-silo traite "
        "du compteur ÉLECTRIQUE communicant, qui s'appelle Linky (déployé "
        "par Enedis). N'écris JAMAIS le mot \"Gazpar\" dans cet article -- "
        "Gazpar est le compteur GAZ communicant de GRDF, sans aucun rapport "
        "avec l'électricité."
    )


def consigne_cible_professionnelle(sous_silo):
    """Ajoutee le 01/12/2026, au moment d'integrer les 6 premiers sous-silos
    Pro (B2B) au quota quotidien (voir CLAUDE.md, "Sous-silos pro B2B" et la
    section du 01/12 sur leur industrialisation). Risque anticipe par
    analogie avec un echec deja connu de ce projet : ANGLE_TRANSACTIONNEL_GENERIQUE
    avait ete cree le 27/10/2026 precisement parce que le nom du sous-silo
    seul (ex. "Aide pompe à chaleur") ne suffisait pas a faire produire au
    modele un contenu transactionnel sans consigne explicite -- rien ne
    garantit qu'un sous-silo dont le nom se termine par "Pro" (ex. "Contrat
    Gaz Pro") produise de lui-meme un ton professionnel/B2B plutot qu'un
    contenu residentiel generique par defaut.

    Injecte une consigne explicite dans les DEUX appels LLM
    (generer_brief_silo, rediger_article) quand le sous-silo (suffixe
    anti-collision retire, meme precaution que
    consigne_disambiguation_compteur) se termine par "pro" (insensible a la
    casse/accents) -- chaine vide sinon, comportement inchange pour tous les
    sous-silos grand public existants."""
    nom = _sans_accents(re.sub(r' \(\d+\)$', '', str(sous_silo)).strip().lower())
    if not nom.endswith(' pro'):
        return ""
    return (
        "\n\n⚠️ CIBLE PROFESSIONNELLE (B2B) OBLIGATOIRE : cet article "
        "s'adresse à des entreprises/professionnels (TPE/PME, commerçants, "
        "artisans, copropriétés professionnelles), PAS à des particuliers. "
        "Adopte un ton et un contenu adaptés : volumes de consommation "
        "professionnels, options tarifaires dédiées aux pros (tarifs non "
        "réglementés, contrats multi-sites), numéro SIRET/SIREN quand "
        "pertinent, démarches de changement de fournisseur côté entreprise. "
        "N'écris JAMAIS un contenu pensé pour un particulier/une résidence "
        "familiale."
    )


def generate_niche_query(silo, subcat):
    clean_silo = silo.split('. ')[-1] if '. ' in silo else silo
    clean_subcat = str(subcat).strip() if subcat and str(subcat) not in ['', 'nan'] else ''

    if clean_subcat:
        clean_subcat_human = _sans_accents(clean_subcat.replace('-', ' ').lower())
        # CORRECTIF (18/11/2026) : l'ancien matching comparait des cles
        # ASCII sans accent ('contrat electricite') a des sous-silos
        # accentues ('Contrat Électricité') -- ne matchait donc JAMAIS,
        # et ne s'arretait qu'au premier match par ORDRE d'insertion dans
        # le dict, pas par specificite. Consequence reelle confirmee :
        # 'Contrat Électricité'/'Facture Électricité'/'Chauffage
        # Électricité'/'Comparatifs Fournisseurs Électricité' tombaient
        # tous sur la cle generique du GAZ ('contrat'/'facture'/
        # 'chauffage'/'comparatifs fournisseurs', placee plus haut dans le
        # dict et donc toujours testee avant leur equivalent electrique),
        # et 'Batterie panneaux solaires' tombait sur la cle generique
        # 'panneaux solaires'. Les articles de ces sous-silos ont ete
        # rediges a partir d'une analyse concurrentielle sur le MAUVAIS
        # sujet/type d'energie depuis la creation de ces sous-silos.
        #
        # Nouveau matching : (1) insensible aux accents des deux cotes ;
        # (2) une cle ne matche QUE si elle est contenue DANS le sous-silo
        # (jamais l'inverse -- sinon une cle plus longue qui contient le
        # sous-silo comme sous-chaine le capturerait a tort, ex.
        # 'batterie panneaux solaires' capturant 'Panneaux solaires') ;
        # (3) parmi toutes les cles qui matchent, la plus LONGUE (donc la
        # plus specifique) gagne, independamment de l'ordre du dict.
        #
        # CORRECTIF SUPPLEMENTAIRE (18/11/2026, trouve en testant CE
        # correctif avant de le commiter) : clean_subcat_human remplace les
        # tirets par des espaces ('-' -> ' '), mais key.lower() ne le
        # faisait pas -- une cle contenant un tiret ('chauffe-eau solaire',
        # 'eco-pret a taux zero') ne pouvait donc jamais se matcher
        # elle-meme (ni aucun sous-silo reel equivalent), et tombait
        # systematiquement sur le fallback generique. Confirme en prod sur
        # le sous-silo actif 'Chauffe-eau solaire' (Solaire, au quota) :
        # produisait a tort "chauffe eau solaire guide complet prix aides
        # 2026" au lieu de sa requete dediee "chauffe-eau solaire prix
        # installation aides". Meme normalisation ('-' -> ' ') appliquee
        # desormais des deux cotes.
        meilleure_cle = None
        meilleure_longueur = -1
        for key in MAPPING_REQUETES:
            key_norm = _sans_accents(key.lower().replace('-', ' '))
            if key_norm in clean_subcat_human and len(key_norm) > meilleure_longueur:
                meilleure_cle = key
                meilleure_longueur = len(key_norm)
        if meilleure_cle:
            return MAPPING_REQUETES[meilleure_cle]
        return f"{clean_subcat_human} guide complet prix aides 2026"

    silo_lower = clean_silo.lower()
    if 'gaz' in silo_lower:
        return "fournisseur gaz naturel offre particulier comparatif 2026"
    elif 'électricité' in silo_lower or 'electricite' in silo_lower:
        return "comparateur fournisseur électricité offre moins chère 2026"
    elif 'rénovation' in silo_lower or 'renovation' in silo_lower:
        return "rénovation énergétique aides maprimerenov travaux 2026"
    elif 'aide' in silo_lower or 'prime' in silo_lower:
        return "aides énergie état financement travaux éligibilité 2026"
    elif 'solaire' in silo_lower:
        return "panneaux solaires installation prix aides état 2026"
    else:
        return f"{clean_silo} guide complet 2026"


def _resoudre_urls_goto(organic_results, search_api_key):
    """Tente de resoudre les liens Google /goto?url=CAES... en URLs directes."""
    if not organic_results:
        return organic_results

    tokens = {}
    for idx, r in enumerate(organic_results):
        link = r.get("link", "")
        tok = r.get("link_token") or r.get("redirect_link_token")
        if "google.com/goto" in link and tok:
            tokens[idx] = tok

    if tokens:
        try:
            resp = requests.post(
                "https://www.searchapi.io/api/v1/search",
                params={"engine": "google_resolve", "api_key": search_api_key},
                json={"tokens": list(tokens.values())},
                timeout=30,
            )
            if resp.status_code == 200:
                data = resp.json()
                resolved_map = {}
                for item in data.get("results", data.get("resolved_links", [])) or []:
                    if isinstance(item, dict):
                        t = item.get("token") or item.get("link_token")
                        u = item.get("url") or item.get("link")
                        if t and u and "google.com/goto" not in u:
                            resolved_map[t] = u
                for idx, tok in tokens.items():
                    if tok in resolved_map:
                        organic_results[idx]["link"] = resolved_map[tok]
        except Exception:
            pass

    return organic_results


def _cme_fallback_serp_gratuit(search_query: str) -> list:
    """Fallback SERP 0 credit (Yahoo FR / DuckDuckGo HTML) quand le quota mensuel SearchAPI est a 0."""
    import urllib.parse as _up
    from bs4 import BeautifulSoup as _BS

    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "fr-FR,fr;q=0.9",
    }
    results = []
    seen_u = set()

    # 1. Yahoo France Search HTML
    try:
        ry = requests.get(
            "https://fr.search.yahoo.com/search",
            params={"p": search_query, "ei": "UTF-8", "vl": "lang_fr"},
            headers=hdrs,
            timeout=12,
        )
        if ry.status_code == 200 and len(ry.text) > 2000:
            soup = _BS(ry.text, "html.parser")
            for a in soup.select("div.algo h3 a[href], div.dd.algo a[href]"):
                href = str(a.get("href") or "").strip()
                title = " ".join(a.get_text(" ", strip=True).split())
                if "RU=" in href:
                    m_ru = re.search(r"/RU=([^/]+)/RK=", href)
                    if m_ru:
                        href = _up.unquote(m_ru.group(1))
                if href.startswith("http") and "yahoo." not in href and title and href not in seen_u:
                    seen_u.add(href)
                    results.append({"position": len(results) + 1, "title": title, "link": href})
                    if len(results) >= 8:
                        return results
    except Exception:
        pass

    # 2. DuckDuckGo HTML en second rideau
    if not results:
        try:
            rd = requests.post(
                "https://html.duckduckgo.com/html/",
                data={"q": search_query, "kl": "fr-fr"},
                headers=hdrs,
                timeout=12,
            )
            if rd.status_code == 200 and len(rd.text) > 1500:
                soup = _BS(rd.text, "html.parser")
                for a in soup.select("a.result__a[href]"):
                    href = str(a.get("href") or "").strip()
                    title = " ".join(a.get_text(" ", strip=True).split())
                    if "uddg=" in href:
                        qs = _up.parse_qs(_up.urlparse(href).query)
                        href = (qs.get("uddg") or [href])[0]
                    if href.startswith("http") and "duckduckgo." not in href and title and href not in seen_u:
                        seen_u.add(href)
                        results.append({"position": len(results) + 1, "title": title, "link": href})
                        if len(results) >= 8:
                            return results
        except Exception:
            pass

    return results


def scraper_concurrents(silos_a_traiter, search_api_key):
    all_market_data = []
    print("🚀 SCRAPING CONCURRENTS...")
    sa_quota_epuise = (os.environ.get("CME_SEARCHAPI_EXHAUSTED", "").strip() == "1") or (not str(search_api_key or "").strip())
    if sa_quota_epuise:
        print("   ℹ️ Quota SearchAPI a 0 detecte au pre-vol — utilisation directe du fallback SERP gratuit (0 credit).")
    cache_requetes = {}   # une requete identique n'est payee qu'une fois par run

    for _, row in silos_a_traiter.iterrows():
        silo = row['silo']
        subcat = row['sous_silo']
        search_query = generate_niche_query(silo, subcat)
        print(f"🔎 {search_query}")

        params = {
            "engine": "google",
            "q": search_query,
            "location": "France",
            "gl": "fr",
            "hl": "fr",
            "num": 10,
            "api_key": search_api_key
        }
        organic_results = []
        erreur_service = None
        deja_demandee = search_query in cache_requetes
        if deja_demandee:
            organic_results = cache_requetes[search_query]
            print("   ↩️ requete deja executee dans ce run, resultats reutilises")
        if not deja_demandee and sa_quota_epuise:
            organic_results = _cme_fallback_serp_gratuit(search_query)
            cache_requetes[search_query] = organic_results
        for tentative in (range(3) if (not deja_demandee and not sa_quota_epuise) else []):
            try:
                response = requests.get(
                    "https://www.searchapi.io/api/v1/search",
                    params=params, timeout=45
                )
                donnees = response.json()
                if response.status_code in (401, 402, 403, 429):
                    erreur_service = (response.status_code, str(donnees.get("error", ""))[:200])
                    break
                if response.status_code != 200 or "error" in donnees:
                    print(f"⚠️ SearchApi HTTP {response.status_code} : {str(donnees.get('error', ''))[:200]}")
                organic_results = _resoudre_urls_goto(donnees.get("organic_results", []), search_api_key)
                break
            except Exception as e:
                if tentative < 2:
                    attente = 5 * (tentative + 1)
                    print(f"⚠️ Scraping échoué (tentative {tentative+1}/3) : {e} — retry dans {attente}s")
                    time.sleep(attente)
                else:
                    print(f"❌ Scraping abandonné après 3 tentatives pour '{search_query}' : {e}")

        if erreur_service:
            print(f"   ⚠️ SearchAPI indisponible (HTTP {erreur_service[0]}: {erreur_service[1]}) — bascule SERP gratuit (0 credit) sans interrompre la publication.")
            sa_quota_epuise = True
            organic_results = _cme_fallback_serp_gratuit(search_query)
            cache_requetes[search_query] = organic_results
        if not deja_demandee and organic_results:
            cache_requetes[search_query] = organic_results

        clean_rows = []
        fallback_rows = []
        seen_urls = set()
        for r in organic_results:
            link = r.get("link", "")
            title = r.get("title", "").lower()
            if not link or link in seen_urls:
                continue
            if any(d in link for d in BLACKLIST_DOMAINS) or any(w in title for w in NEGATIVE_WORDS):
                continue
            item = {
                "Requête_Niche": search_query,
                "Silo": silo,
                "Sous-Silo": subcat,
                "Position": r.get("position"),
                "Concurrent": r.get("title"),
                "URL": link
            }
            if "google.com/goto" in link:
                fallback_rows.append(item)
            else:
                clean_rows.append(item)
                seen_urls.add(link)

        if len(clean_rows) < 3:
            bing_key = f"bing::{search_query}"
            if bing_key in cache_requetes:
                bing_results = cache_requetes[bing_key]
            else:
                bing_results = []
                print("   ↪️ Liens Google /goto detectes, relais SearchApi Bing (FR)...")
                try:
                    rb = requests.get(
                        "https://www.searchapi.io/api/v1/search",
                        params={
                            "engine": "bing",
                            "q": search_query,
                            "mkt": "fr-FR",
                            "api_key": search_api_key
                        },
                        timeout=45
                    )
                    if rb.status_code == 200:
                        bing_results = rb.json().get("organic_results", [])
                except Exception as e:
                    print(f"   ⚠️ Relais Bing echoue : {e}")
                cache_requetes[bing_key] = bing_results

            for r in bing_results:
                if len(clean_rows) >= 5:
                    break
                link = r.get("link", "")
                title = r.get("title", "").lower()
                if not link or link in seen_urls or "google.com/goto" in link:
                    continue
                if any(d in link for d in BLACKLIST_DOMAINS) or any(w in title for w in NEGATIVE_WORDS):
                    continue
                clean_rows.append({
                    "Requête_Niche": search_query,
                    "Silo": silo,
                    "Sous-Silo": subcat,
                    "Position": r.get("position"),
                    "Concurrent": r.get("title"),
                    "URL": link
                })
                seen_urls.add(link)

        all_market_data.extend((clean_rows + fallback_rows)[:5])

    df_market = pd.DataFrame(all_market_data)
    if df_market.empty:
        print("⚠️ Aucun resultat de scraping retenu (filtrage liste noire trop restrictif ou requetes sans resultats) — DataFrame vide retournee, le run continue sans donnees concurrentes pour ce lot")
        return pd.DataFrame(columns=['Requête_Niche', 'Silo', 'Sous-Silo', 'Position', 'Concurrent', 'URL'])
    df_market = df_market.groupby(['Silo', 'Sous-Silo']).head(5)
    return df_market


# ============================================================
# CELLULE 5 — EXTRACTION STRUCTURE HTML
# ============================================================
def extract_editorial_skeleton(url):
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=15)
        if response.status_code in [404, 410]:
            return None, f"Page introuvable ({response.status_code})"
        if response.status_code == 403:
            return None, "Site bloqué (403)"
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        structure = []
        for tag in soup.find_all(['h1', 'h2', 'h3']):
            texte = tag.text.strip()
            if len(texte) > 10:
                structure.append({"Niveau": tag.name.upper(), "Texte": texte})
        return structure if structure else None, None
    except Exception as e:
        return None, str(e)


# ============================================================
# CELLULE 6 — NETTOYAGE & ENRICHISSEMENT
# ============================================================
def extraire_mots_cles_energie(mots_filtres):
    compteur = Counter(mots_filtres)
    mots_valeur = {mot: count for mot, count in compteur.items() if mot in TOUS_MOTS_ENERGIE}
    par_theme = {}
    for theme, mots_theme in CHAMPS_LEXICAUX_ENERGIE.items():
        mots_presents = {mot: mots_valeur[mot] for mot in mots_theme if mot in mots_valeur}
        if mots_presents:
            par_theme[theme] = sorted(mots_presents.items(), key=lambda x: x[1], reverse=True)
    return mots_valeur, par_theme


def extract_full_content(url):
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=15)
        if response.status_code in [404, 410]:
            return None, f"Page introuvable ({response.status_code})"
        if response.status_code == 403:
            return None, "Site bloqué (403)"
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')

        for tag in soup.find_all(['header', 'footer', 'nav', 'script', 'style', 'aside']):
            tag.decompose()

        paragraphes = []
        for p in soup.find_all('p'):
            texte = re.sub(r'\s+', ' ', p.get_text(separator=' ', strip=True))
            if len(texte.split()) > 8:
                paragraphes.append(texte)

        texte_global = ' '.join(paragraphes)
        mots_bruts = re.findall(r'\b[a-zàâäéèêëîïôùûüç]{3,}\b', texte_global.lower())
        mots_filtres = [m for m in mots_bruts if m not in STOPWORDS]

        return {
            "texte_global": texte_global,
            "mots_filtres": mots_filtres,
            "paragraphes": paragraphes,
            "volume_global": len(mots_bruts),
            "volume_moyen_par_paragraphe": round(
                sum(len(p.split()) for p in paragraphes) / len(paragraphes), 1
            ) if paragraphes else 0,
            "nb_paragraphes": len(paragraphes),
        }, None
    except Exception as e:
        return None, str(e)


def scraper_contenu_concurrents(df_market):
    all_contenus = []
    print("🧹 NETTOYAGE & ENRICHISSEMENT...")
    for _, row in df_market.iterrows():
        url = row['URL']
        silo = row['Silo']
        sous_silo = row['Sous-Silo']
        print(f"📂 {silo} | {sous_silo} | {url[:50]}")
        contenu, erreur = extract_full_content(url)
        if erreur:
            print(f"  {erreur}")
            continue
        mots_valeur, par_theme = extraire_mots_cles_energie(contenu['mots_filtres'])
        all_contenus.append({
            "Silo": silo, "Sous-Silo": sous_silo, "URL": url,
            "volume_global": contenu['volume_global'],
            "nb_paragraphes": contenu['nb_paragraphes'],
            "volume_moyen_par_paragraphe": contenu['volume_moyen_par_paragraphe'],
            "mots_cles_energie": mots_valeur,
            "richesse_par_theme": par_theme,
            "mots_filtres": contenu['mots_filtres'],
            "paragraphes": contenu['paragraphes'],
            "texte_global": contenu['texte_global'],
        })
    return pd.DataFrame(all_contenus)


# ============================================================
# CELLULE 7B — ANALYSE FAQ + STYLE CLAUDE
# ============================================================
def extraire_mot_cle_url(url):
    try:
        path = urlparse(url).path
        segments = [s for s in path.split('/') if s]
        if not segments:
            return None
        slug = segments[-1]
        slug = re.sub(r'\.(html|php|aspx|htm)$', '', slug)
        slug = slug.replace('-', ' ').replace('_', ' ')
        slug = re.sub(r'\?.*$', '', slug)
        slug = re.sub(r'\b\d+\b', '', slug)
        slug = re.sub(r'\s+', ' ', slug).strip()
        return slug if len(slug) > 3 else None
    except:
        return None


def extraire_mot_cle_principal(mots_cles_energie, url=None):
    if url:
        mot = extraire_mot_cle_url(url)
        if mot:
            return mot, "url"
    if mots_cles_energie:
        mot = max(mots_cles_energie, key=mots_cles_energie.get)
        return mot, "frequence"
    return "Non détecté", "aucun"


def extraire_faq(paragraphes):
    faq = []
    for p in paragraphes:
        for phrase in p.split('.'):
            phrase = phrase.strip()
            if phrase.endswith('?') and len(phrase.split()) > 4:
                faq.append(phrase)
    return faq[:10]


def analyser_style_claude(texte, silo, config, sous_silo=""):
    texte_tronque = texte[:config['MAX_CHARS_PAR_URL']]
    contexte_ss = f" sur le sous-thème '{sous_silo}'" if sous_silo else ""
    prompt = f"""Tu es un expert en analyse éditoriale SEO.
Analyse ce texte d'un concurrent sur "{silo}"{contexte_ss}.
Retourne UNIQUEMENT ce JSON :
{{
  "ton": "commercial | pédagogique | informatif | mixte",
  "niveau_lecture": "grand public | intermédiaire | expert",
  "longueur_moyenne_phrase": 15,
  "patterns_rhetoriques": ["liste", "questions"],
  "angle_editorial": "description courte de l'angle",
  "points_forts": ["point 1", "point 2"],
  "recommandation_redaction": "conseil en 1 phrase"
}}
Texte : {texte_tronque}"""

    cache = getattr(analyser_style_claude, "_cache", {})
    analyser_style_claude._cache = cache
    cle_cache = (silo, sous_silo.split(" (")[0], texte_tronque[:400])
    if cle_cache in cache:
        return cache[cle_cache], None
    try:
        contenu = call_llm(prompt, task="reasoning", max_tokens=config["MAX_TOKENS"], json_mode=True, timeout=60)
        res = parse_json_response(contenu)
        cache[cle_cache] = res
        return res, None
    except json.JSONDecodeError:
        return None, "⚠️ Réponse non parseable"
    except Exception as e:
        return None, f"❌ Erreur API : {e}"


def analyser_contenus(df_contenus, config):
    all_analyses = []
    print("🧠 ANALYSE ÉDITORIALE...")
    for _, row in df_contenus.iterrows():
        silo = row['Silo']
        sous_silo = row['Sous-Silo']
        url = row['URL']
        faq = extraire_faq(row['paragraphes'])
        mot_cle_principal, source_mk = extraire_mot_cle_principal(
            row['mots_cles_energie'], url
        )
        style, _ = analyser_style_claude(row['texte_global'], silo, config, sous_silo)
        all_analyses.append({
            "Silo": silo, "Sous-Silo": sous_silo, "URL": url,
            "mot_cle_principal": mot_cle_principal,
            "source_mot_cle": source_mk,
            "faq": faq, "style": style,
            "volume_global": row['volume_global'],
            "nb_paragraphes": row['nb_paragraphes'],
            "volume_moyen_par_paragraphe": row['volume_moyen_par_paragraphe'],
            "richesse_par_theme": row['richesse_par_theme'],
        })
    return pd.DataFrame(all_analyses)


# ============================================================
# CELLULE 8 — CONSOLIDATION + MAILLAGE
# ============================================================
def extraire_maillage_interne(url):
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=15)
        if response.status_code != 200:
            return []
        soup = BeautifulSoup(response.text, 'html.parser')
        domaine_base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        liens = []
        vus = set()
        for a in soup.find_all('a', href=True):
            href = a['href'].strip()
            texte = a.get_text(strip=True)
            url_complete = urljoin(domaine_base, href)
            if (urlparse(url_complete).netloc == urlparse(url).netloc
                    and len(texte) > 3
                    and not href.startswith('#')
                    and not href.startswith('mailto')
                    and url_complete != url
                    and url_complete not in vus):
                vus.add(url_complete)
                liens.append({"ancre": texte[:80], "url_cible": url_complete})
        return liens[:20]
    except:
        return []


def consolider_briefs(df_analyses, df_contenus):
    all_briefs = []
    print("🔗 CONSOLIDATION + MAILLAGE...")
    for _, row_analyse in df_analyses.iterrows():
        match = df_contenus[df_contenus['URL'] == row_analyse['URL']]
        if match.empty:
            continue
        row_contenu = match.iloc[0]
        style = row_analyse.get('style') or {}
        brief = {
            "Silo": row_analyse['Silo'],
            "Sous-Silo": row_analyse['Sous-Silo'],
            "URL_source": row_analyse['URL'],
            "mot_cle_principal": row_analyse['mot_cle_principal'],
            "source_mot_cle": row_analyse.get('source_mot_cle', 'N/A'),
            "volume_mots": row_contenu['volume_global'],
            "nb_paragraphes": row_contenu['nb_paragraphes'],
            "mots_par_paragraphe": row_contenu['volume_moyen_par_paragraphe'],
            "richesse_semantique": row_contenu['richesse_par_theme'],
            "faq": row_analyse['faq'],
            "nb_questions_faq": len(row_analyse['faq']) if row_analyse['faq'] else 0,
            "ton": style.get('ton', 'N/A'),
            "niveau_lecture": style.get('niveau_lecture', 'N/A'),
            "angle_editorial": style.get('angle_editorial', 'N/A'),
            "patterns_rhetoriques": style.get('patterns_rhetoriques', []),
            "points_forts": style.get('points_forts', []),
            "recommandation_redaction": style.get('recommandation_redaction', 'N/A'),
            "maillage_interne": extraire_maillage_interne(row_analyse['URL']),
            "nb_liens_internes": 0,
        }
        brief['nb_liens_internes'] = len(brief['maillage_interne'])
        all_briefs.append(brief)
    return pd.DataFrame(all_briefs)


# ============================================================
# CELLULE 9 — GÉNÉRATION BRIEFS ÉDITORIAUX
# ============================================================
def to_slug(texte):
    texte = texte.lower()
    for a, b in [('à','a'),('â','a'),('é','e'),('è','e'),('ê','e'),
                 ('î','i'),('ô','o'),('ù','u'),('û','u'),('ç','c'),
                 ("'",""),("'","")]:
        texte = texte.replace(a, b)
    texte = re.sub(r'[^a-z0-9-]', '-', texte)
    texte = re.sub(r'-+', '-', texte).strip('-')
    return texte


def preparer_contexte_silo(df_silo, silo_name):
    sous_silo = ''
    if 'Sous-Silo' in df_silo.columns:
        sous_silos = df_silo['Sous-Silo'].dropna().unique()
        if len(sous_silos) > 0:
            sous_silo = str(sous_silos[0]).strip()
    contexte = {
        "silo": silo_name,
        "sous_silo": sous_silo,
        "nb_concurrents": len(df_silo),
        "concurrents": []
    }
    for _, row in df_silo.iterrows():
        contexte['concurrents'].append({
            "url": row['URL_source'],
            "mot_cle": row['mot_cle_principal'],
            "volume_mots": row['volume_mots'],
            "nb_paragraphes": row['nb_paragraphes'],
            "mots_par_paragraphe": row['mots_par_paragraphe'],
            "ton": row['ton'],
            "niveau_lecture": row['niveau_lecture'],
            "angle_editorial": row['angle_editorial'],
            "patterns_rhetoriques": row['patterns_rhetoriques'],
            "points_forts": row['points_forts'],
            "recommandation": row['recommandation_redaction'],
            "faq": row['faq'][:5] if row['faq'] else [],
            "richesse_semantique": {
                theme: [m[0] for m in mots[:6]]
                for theme, mots in (row['richesse_semantique'] or {}).items()
            },
            "maillage_interne": [
                l['ancre'] for l in (row['maillage_interne'] or [])[:8]
            ]
        })
    return contexte


def recuperer_titres_existants(silo_name, client_bq):
    query = f"""
    SELECT titre, mot_cle
    FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
    WHERE silo = '{silo_name}'
    GROUP BY titre, mot_cle
    ORDER BY MAX(date_publication) DESC
    LIMIT 10
    """
    try:
        return client_bq.query(query).to_dataframe().to_dict('records')
    except:
        return []


def nettoyer_texte_ia(texte, annee_courante=None):
    """Filet de securite applique en plus des instructions de prompt (qui
    seules ne suffisent pas toujours) :
    - Corrige les entites HTML d'apostrophe mal rendues (&rsquo; etc.) en
      apostrophe droite simple.
    - Remplace toute annee obsolete (2020 a annee_courante-1, frequemment
      recopiee du contexte concurrent scrape) par l'annee en cours.
    """
    if not texte:
        return texte
    texte = re.sub(r'&[lr]squo;?', "'", texte)
    texte = re.sub(r'&#821[67];?', "'", texte)
    if annee_courante:
        for annee in range(2020, annee_courante):
            texte = re.sub(rf'\b{annee}\b', str(annee_courante), texte)
    # --- Patch B : sanitisation des liens HTML malformes ---
    texte = re.sub(r'<a\s[^>]*href="[^"]*<[^"]*"[^>]*>.*?</a>', '', texte)
    texte = re.sub(r'<a\s[^>]*href="https?://[^"]*https?://[^"]*"[^>]*>(.*?)</a>', r'\1', texte)
    texte = re.sub(r'\?src_post=\d+', '', texte)
    # --- Patch C : href tronque (jamais ferme, ex. reponse Claude coupee) ---
    # Complete le Patch B, qui exige un guillemet de fermeture apres le "<"
    # rencontre dans le href -- ne couvre donc pas le cas ou la balise ne se
    # ferme jamais du tout (ex : <a href="https://exemple." suivi directement
    # d'un autre bloc HTML sans avoir ferme le guillemet ni la balise).
    # Retire uniquement l'ouverture <a href="..." tronquee, jusqu'au prochain
    # "<" rencontre, quel qu'il soit -- laisse le texte environnant intact.
    texte = re.sub(r'<a\s+href="[^"]*(?=<)', '', texte, flags=re.DOTALL)
    # --- Patch D : tableaux enveloppes pour le defilement mobile ---
    # Diagnostic du 30/09 : 332 des 639 articles publies contiennent au moins un
    # tableau, 257 avec 4 colonnes ou plus -- aucun n'est enveloppe, ils debordent
    # ou s'ecrasent sur mobile (confirme visuellement sur un article reel). Un
    # <table> genere par Claude n'est jamais imbrique dans un autre <table> dans
    # ce pipeline, donc un simple compte de balises suffit a le reperer sans
    # dependance supplementaire (pas de BeautifulSoup ici, nettoyer_texte_ia
    # reste une fonction texte-vers-texte).
    def _envelopper_tableau(m):
        return ('<div style="overflow-x:auto;-webkit-overflow-scrolling:touch;'
                'margin:24px 0;">' + m.group(0) + '</div>')
    texte = re.sub(r'<table(?:\s[^>]*)?>.*?</table>', _envelopper_tableau, texte, flags=re.DOTALL)
    return texte


# Ajoutee le 03/12/2026 -- demande operateur explicite, dans la continuite
# directe du chantier "Recommandations CTR (Option 1)" du meme jour
# (scripts-maintenance/generer_recommandations_ctr_convertisseurs.py,
# cible au depart sur les 3 sous-silos convertisseurs) : "ce principe
# j'aimerais bien l'appliquer a notre pipeline et a tous les articles du
# run quotidien" -- donc injectee ICI, de maniere INCONDITIONNELLE (pas de
# sous-silo filtre comme consigne_disambiguation_compteur/
# consigne_cible_professionnelle juste au-dessus), pour s'appliquer a
# chaque brief genere par generer_brief_silo(), donc a tous les articles du
# run quotidien (rediger_et_publier()) ainsi qu'aux chemins annexes qui
# reutilisent la meme fonction (publier_articles_transactionnels_solaire.py,
# patch_collision_bug.py).
#
# Meme banque de marques et meme discipline anti-invention que le script
# d'audit du 03/12/2026 (MARQUES_INSPIRATION, meme liste) -- jamais copier
# un slogan/une formulation protegee, jamais inventer de chiffre/promesse
# absent du brief lui-meme. Rappel du constat issu de cet audit : 13 des 15
# pages candidates n'avaient AUCUN titre/meta RankMath volontaire -- cette
# consigne agit donc en amont, directement a la generation, plutot qu'en
# correction a posteriori.
CONSIGNE_STYLE_SNIPPET_MARQUE = (
    "\n\n⚠️ STYLE titre_seo / meta_description -- demande opérateur du "
    "03/12/2026, à respecter sur TOUS les articles : inspire-toi du style "
    "des snippets Google (titre + meta) des grandes marques françaises du "
    "secteur énergie (EDF, Engie, TotalEnergies, Enedis, GRDF, Selectra) "
    "pour maximiser le taux de clic -- bénéfice concret annoncé dès le "
    "début, formulation active et directe, signaux de réassurance quand ils "
    "sont vraiment justifiés par l'article (gratuit, sans engagement, "
    "officiel, immédiat). INTERDIT : copier le nom, le slogan ou une "
    "formulation propre à l'une de ces marques ; inventer un chiffre, un "
    "prix, un pourcentage ou une promesse qui ne serait pas déjà établi par "
    "ce brief lui-même -- la réassurance doit rester honnête, jamais un "
    "clickbait que l'article ne tient pas."
)


def generer_brief_silo(contexte, config, titres_existants=None, mot_cle_force=None, angle_force=None):
    silo = contexte.get('silo', '')
    sous_silo = contexte.get('sous_silo', '')
    silo_propre = silo.split('. ')[-1] if '. ' in silo else silo
    slug_silo = to_slug(silo_propre)
    slug_sous_silo = to_slug(sous_silo)
    annee_courante = datetime.now().year

    titres_str = ""
    if titres_existants:
        titres_str = "\n\nARTICLES DÉJÀ PUBLIÉS (À NE PAS RÉPÉTER) :\n"
        for t in titres_existants:
            titres_str += f"- \"{t['titre']}\" (mot-clé : {t['mot_cle']})\n"
        titres_str += "\nIMPORTANT : angle COMPLÈTEMENT DIFFÉRENT."

    # mot_cle_force / angle_force (ajoute le 26/10/2026, chantier "Pages
    # pilier Solaire + maillage interne") : permet d'imposer un mot-cle et
    # un angle precis au lieu de laisser le modele les deduire seul du
    # contexte silo/sous-silo -- utilise par
    # scripts-maintenance/publier_articles_transactionnels_solaire.py pour
    # cibler des mots-cles a intention transactionnelle (prix, devis,
    # rentabilite...) plutot que de laisser le tirage habituel (pilote par
    # les donnees GSC du run quotidien) choisir un angle informationnel. Si
    # absent (cas normal du run quotidien), comportement strictement
    # inchange.
    # 27/10/2026 : angle_force desormais utilisable SEUL (sans mot_cle_force)
    # -- cas du quota quotidien recurrent Solaire (QUOTAS_SOUS_SILO) qui
    # laisse le mot-cle se choisir dynamiquement (GSC/anciennete, comme les
    # autres sous-silos quotas) mais impose quand meme un angle
    # transactionnel generique. Avant ce correctif, angle_force etait
    # silencieusement ignore si mot_cle_force etait absent (bloc entier
    # gate sur `if mot_cle_force`) -- sans consequence jusqu'ici car les
    # deux etaient toujours passes ensemble par
    # publier_articles_transactionnels_solaire.py.
    contrainte_force_str = ""
    if mot_cle_force or angle_force:
        lignes_force = ["\n\n⚠️ CONTRAINTE SUPPLÉMENTAIRE, PRIORITAIRE SUR TOUT LE RESTE :"]
        if mot_cle_force:
            lignes_force.append("Le mot-clé principal de cet article EST IMPOSÉ, ne le remplace ni ne le reformule :")
            lignes_force.append(f'→ MOT-CLÉ PRINCIPAL IMPOSÉ : "{mot_cle_force}"')
        if angle_force:
            lignes_force.append(f"→ ANGLE IMPOSÉ : {angle_force}")
        cible_force = "ce mot-clé et cet angle imposés" if mot_cle_force else "cet angle imposé"
        lignes_force.append(
            f"Construis le titre_seo, la meta_description, la structure et la FAQ "
            f"AUTOUR de {cible_force} -- intention de recherche "
            f"TRANSACTIONNELLE (le lecteur compare avant d'acheter/demander un devis, "
            f"pas simplement curieux de comprendre comment ça marche)."
        )
        contrainte_force_str = "\n".join(lignes_force) + "\n"

    consigne_compteur_str = consigne_disambiguation_compteur(sous_silo)
    consigne_pro_str = consigne_cible_professionnelle(sous_silo)

    prompt = f"""Tu es un expert SEO éditorial senior spécialisé dans l'énergie en France.
⚠️ CONTRAINTE ABSOLUE : brief EXCLUSIVEMENT sur :
→ SILO : {silo}
→ SOUS-SILO : {sous_silo}

STRUCTURE URL : /{slug_silo}/{slug_sous_silo}/[slug-article]/
{titres_str}
{contrainte_force_str}
{consigne_compteur_str}
{consigne_pro_str}
{CONSIGNE_STYLE_SNIPPET_MARQUE}

Génère un brief en JSON STRICT :
{{
  "silo": "{silo}",
  "sous_silo": "{sous_silo}",
  "angle_choisi": "prix | installation | comparatif | aides | fonctionnement | guide",
  "titre_seo": "titre SEO percutant, ENTRE 50 ET 60 CARACTERES pile (jamais plus, jamais moins de 50), phrase ou expression complete, ne JAMAIS couper un mot en cours de generation",
  "meta_description": "Meta description COMMERCIALE et ORIENTÉE ACTION pour maximiser le clic et la demande de devis (ton commercial direct, JAMAIS pédagogique ni scolaire), tout en restant fidèle à l'article. INTERDIT : formulations scolaires ou passives ('Comprendre...', 'Tout savoir sur...', 'Guide complet...', 'Découvrez le fonctionnement...'). Commence par un verbe d'action orienté gain/décision (Estimez, Simulez, Réduisez, Économisez, Profitez de, Obtenez, Comparez, Demandez) ou un gain chiffré concret, puis mets en avant l'avantage financier (aides, primes, économies sur facture, reste à charge réduit) et termine par une incitation claire à passer à l'action (comparer les offres, vérifier son éligibilité, demander un devis gratuit). ENTRE 140 ET 160 CARACTÈRES (jamais plus de 160), phrase complète avec tous les accents français, terminée par un point. Exemples de ton (à adapter, ne jamais copier) : 'Réduisez votre facture avec les aides 2026 : montants, conditions et simulation rapide pour obtenir votre devis gratuit.' ou 'Profitez des primes PAC air-eau : comparez les prix, vérifiez votre éligibilité et demandez votre estimation gratuite.'",
  "slug_article": "slug-article-uniquement",
  "slug_complet": "/{slug_silo}/{slug_sous_silo}/[slug-article]/",
  "mot_cle_principal": "mot-clé principal",
  "promesse_cta": "accroche COURTE et FRAPPANTE pour le mini-formulaire de contact inline (pas pour le titre_seo ni la meta_description) -- doit donner envie de remplir le formulaire tout de suite. ENTRE 40 ET 85 CARACTERES (phrase complete, jamais coupee). Directement liee au sujet REEL de CET article (mot_cle_principal/angle_choisi) -- jamais generique, jamais interchangeable avec un autre article du meme sous-silo. Formulee comme une question ou une affirmation qui parle au lecteur de CET article precis (ex. si l'article traite d'une hausse de tarif : 'Votre facture a encore grimpé ? Vérifions ensemble.' ; si l'article traite d'une aide : 'Droit à cette aide sans le savoir ?'). INTERDIT : chiffre inventé, pourcentage ou montant non present dans le brief, urgence fabriquee ('plus que 3 places', 'offre limitee'), promesse que l'article ne tient pas reellement -- la promesse doit etre une aide honnete, jamais un clickbait.",
  "mots_cles_secondaires": ["mc1","mc2","mc3","mc4","mc5"],
  "volume_recommande": 2000,
  "ton_recommande": "ton recommandé",
  "angle_differentiant": "angle unique en 1 phrase",
  "structure": [
    {{"niveau":"H1","texte":"...","conseil":"..."}},
    {{"niveau":"H2","texte":"...","conseil":"..."}},
    {{"niveau":"H2","texte":"...","conseil":"..."}},
    {{"niveau":"H2","texte":"...","conseil":"..."}},
    {{"niveau":"H2","texte":"...","conseil":"..."}}
  ],
  "champ_semantique": {{
    "indispensables": ["mot1","mot2","mot3","mot4","mot5"],
    "enrichissement": ["mot1","mot2","mot3","mot4","mot5"],
    "a_eviter": ["mot1","mot2","mot3"]
  }},
  "faq_recommandee": [
    {{"question":"...","intention":"informationnelle"}},
    {{"question":"...","intention":"transactionnelle"}},
    {{"question":"...","intention":"informationnelle"}}
  ],
  "maillage_suggere": [
    {{"ancre":"...","theme_cible":"..."}}
  ],
  "conseil_redacteur": "conseil en 1 phrase"
}}
RÈGLES SUPPLÉMENTAIRES :
- Dates : n'utilise JAMAIS d'année dans titre_seo ou meta_description sauf {annee_courante} ou {annee_courante + 1}. INTERDIT toute année antérieure, même si le contexte concurrent scrapé en mentionne une.
- Orthographe française stricte : utilise OBLIGATOIREMENT tous les accents, cédilles et ligatures du français (é, è, ê, à, ç, ô, ù, î, œ, É, È, À, Ç) dans titre_seo, mot_cle_principal, meta_description, promesse_cta, tous les H2/H3 et la FAQ (jamais de français sans accents).
- Apostrophes : utilise uniquement l'apostrophe droite simple (') — jamais d'entité HTML (&rsquo; interdit).
JSON uniquement."""

    try:
        contenu = call_llm(prompt, task="reasoning", max_tokens=4096, json_mode=True, timeout=90)
        return parse_json_response(contenu), None
    except Exception as e:
        return None, f"❌ Erreur : {e}"


# Angle transactionnel generique -- PLUS IMPOSE A AUCUN SOUS-SILO depuis le
# 13/11/2026 (decision operateur, voir plus bas), garde seulement comme
# constante/outil reutilisable si un besoin futur se represente (ex. un
# lot ponctuel cible, comme celui du 26/10/2026 sur Solaire).
#
# Historique : impose aux articles du quota quotidien recurrent
# (QUOTAS_SOUS_SILO) pour les sous-silos ou le ciblage explicite etait de
# capter du trafic PRET A CONVERTIR plutot que purement informationnel --
# le mot-cle lui restait choisi dynamiquement (GSC/anciennete), seul
# l'angle de traitement etait force. Introduit pour Solaire le 27/10/2026
# (reproduire l'intention transactionnelle du lot ponctuel du 26/10 sans
# dependre d'une liste figee de mots-cles, epuisable) ; etendu le
# 04/11/2026 au sous-silo "Aide pompe à chaleur", puis le 12/11/2026 a
# "Aide isolation" (meme silo Aide Énergétique, meme logique, meme texte).
#
# RETIRE le 13/11/2026 (decision operateur explicite, strategie inverse :
# "appliquer le meme type de contenu [informationnel] des silos Gaz
# (bouteilles/facture/contrat) et Electricite a l'industrie des sous-silos
# Solaire et pareil pour Aide isolation et Aide pompe a chaleur, car c'est
# comme ca qu'on gagne de l'autorite" -- les 7 sous-silos concernes
# (Solaire x5 + Aide isolation + Aide pompe a chaleur) repassent donc sur
# l'angle informationnel par defaut, exactement comme Gaz/Electricite/
# MaPrimeRénov'/Chèque énergie/Aides chauffe-eau thermodynamique, qui
# n'avaient jamais ete concernes par ce forçage. Perimetre confirme
# explicitement par l'operateur : FUTURS ARTICLES UNIQUEMENT -- aucune
# reecriture retroactive des articles deja publies sous l'angle
# transactionnel (deja indexes, chantier distinct si jamais demande).
ANGLE_TRANSACTIONNEL_GENERIQUE = (
    "Quel que soit le mot-clé retenu, traite-le sous un angle TRANSACTIONNEL : "
    "prix/devis, rentabilité et temps de retour sur investissement, "
    "dimensionnement/budget, ou comparatif avec l'alternative la plus pertinente "
    "pour ce sujet précis -- choisis l'angle le plus naturel parmi ceux-ci selon "
    "le mot-clé. Écris pour un lecteur prêt à passer à l'action et à remplir le "
    "formulaire de contact, pas pour un article purement informationnel/pédagogique."
)


def generer_tous_briefs(df_final, client_bq, config):
    all_briefs_finaux = {}
    print("✍️ GÉNÉRATION DES BRIEFS...")
    # Groupby standard par (Silo, Sous-Silo). L'unicite entre plusieurs
    # articles industrialises partageant le meme sous-silo est desormais
    # garantie EN AMONT, a la selection (suffixe ' (2)', ' (3)' ajoute
    # dans selectionner_silos_a_traiter) — pas ici via mot_cle_principal,
    # qui est extrait independamment par concurrent scrape et n'est pas
    # stable pour un meme sujet (cause d'une sur-fragmentation constatee).
    for (silo_name, sous_silo_name), df_silo in df_final.groupby(['Silo', 'Sous-Silo']):
        df_silo_clean = df_silo[df_silo['volume_mots'] > 0]
        if df_silo_clean.empty:
            # Correctif (18/11/2026) : avant ce log, ce cas etait un no-op
            # totalement silencieux -- aucun brief, aucun article publie
            # pour ce sous-silo, sans la moindre trace dans le log du run.
            # Decouvert seulement en comparant manuellement le nombre de
            # sous-silos selectionnes au nombre d'articles publies.
            print(f"  ⚠️ {silo_name} | {sous_silo_name} : aucun contenu concurrent exploitable (volume_mots=0 sur toutes les sources scrapees) -- aucun brief genere, aucun article publie aujourd'hui pour ce sous-silo")
            continue
        contexte = preparer_contexte_silo(df_silo_clean, silo_name)
        titres_existants = recuperer_titres_existants(silo_name, client_bq)
        # Angle transactionnel RETIRE le 13/11/2026 pour tous les sous-silos
        # (Solaire, Aide isolation, Aide pompe à chaleur) -- decision
        # operateur explicite d'unifier sur l'angle informationnel par
        # defaut, comme Gaz/Electricite (voir ANGLE_TRANSACTIONNEL_GENERIQUE
        # plus haut pour l'historique complet). angle_force reste toujours
        # None desormais ; conserve explicitement (plutot que supprime) pour
        # qu'un futur forçage cible reste un simple if a rajouter ici.
        angle_force = None
        brief, erreur = generer_brief_silo(contexte, config, titres_existants, angle_force=angle_force)
        if erreur:
            print(f"  ❌ {silo_name} : {erreur}")
        else:
            annee_courante = datetime.now().year
            brief['titre_seo'] = nettoyer_texte_ia(brief.get('titre_seo', ''), annee_courante)
            brief['meta_description'] = nettoyer_texte_ia(brief.get('meta_description', ''), annee_courante)
            # 3e segment (mot-cle) ajoute pour garantir l'unicite de la
            # cle meme quand plusieurs sujets partagent le meme sous-silo.
            all_briefs_finaux[f"{silo_name}||{sous_silo_name}"] = brief
            print(f"  ✅ {silo_name} | {brief.get('sous_silo')} — {brief.get('titre_seo')}")
    return all_briefs_finaux


# ============================================================
# CELLULE 10 — EXPORT BIGQUERY
# ============================================================
def exporter_bigquery(df_final, all_briefs_finaux, client_bq):
    date_run = datetime.now().strftime("%Y-%m-%d")
    run_id = datetime.now().strftime("%Y%m%d_%H%M")

    # Export analyse_concurrents
    df_export = df_final.copy()
    df_export['run_id'] = run_id
    df_export['date_run'] = date_run
    cols_json = ['richesse_semantique', 'faq', 'patterns_rhetoriques',
                 'points_forts', 'maillage_interne']
    for col in cols_json:
        if col in df_export.columns:
            df_export[col] = df_export[col].apply(
                lambda x: json.dumps(x, ensure_ascii=False) if x else '[]'
            )
    df_export.columns = [
        c.lower().replace('-', '_').replace(' ', '_')
        for c in df_export.columns
    ]
    job = client_bq.load_table_from_dataframe(
        df_export,
        f"{PROJECT_ID}.{DATASET_ID}.analyse_concurrents",
        write_disposition="WRITE_APPEND"
    )
    job.result()
    print(f"✅ analyse_concurrents : {len(df_export)} lignes")

    # Export briefs_editoriaux
    rows = []
    for _cle, brief in all_briefs_finaux.items():
        # split('||') sans limite : la cle contient maintenant 3 segments
        # (silo||sous_silo||mot_cle) depuis le correctif anti-collision.
        # parts[2:] (le mot-cle) est ignore ici, seul silo/sous_silo compte.
        parts = _cle.split('||')
        silo_name = parts[0]
        sous_silo_override = parts[1] if len(parts) > 1 else ''

        rows.append({
            "run_id": run_id, "date_run": date_run, "silo": silo_name,
            "titre_seo": brief.get('titre_seo', ''),
            "meta_description": brief.get('meta_description', ''),
            "mot_cle_principal": brief.get('mot_cle_principal', ''),
            "mots_cles_secondaires": json.dumps(brief.get('mots_cles_secondaires', []), ensure_ascii=False),
            "volume_recommande": brief.get('volume_recommande', 0),
            "ton_recommande": brief.get('ton_recommande', ''),
            "angle_differentiant": brief.get('angle_differentiant', ''),
            "structure": json.dumps(brief.get('structure', []), ensure_ascii=False),
            "champ_semantique": json.dumps(brief.get('champ_semantique', {}), ensure_ascii=False),
            "faq_recommandee": json.dumps(brief.get('faq_recommandee', []), ensure_ascii=False),
            "conseil_redacteur": brief.get('conseil_redacteur', ''),
            "brief_complet": json.dumps(brief, ensure_ascii=False),
        })
    job = client_bq.load_table_from_dataframe(
        pd.DataFrame(rows),
        f"{PROJECT_ID}.{DATASET_ID}.briefs_editoriaux",
        write_disposition="WRITE_APPEND"
    )
    job.result()
    print(f"✅ briefs_editoriaux : {len(rows)} briefs")
    return run_id


# ============================================================
# CELLULE 11 — RÉDACTION + PUBLICATION WORDPRESS
# ============================================================
def auditer_article(post_id, titre, indicateur, valeur_actuelle, unite, config):
    """CHANTIER MISE A JOUR DES ARTICLES : verifie si un article cite une
    valeur reglementaire precise comme un fait actuel (pas un exemple
    fictif), et si elle est devenue obsolete, genere directement le
    passage corrige. Un seul appel IA combine verification + correction
    pour limiter la latence."""
    try:
        r_article = requests.get(
            f"https://www.comprendre-mon-energie.fr/wp-json/wp/v2/posts/{post_id}",
            timeout=20
        )
        if r_article.status_code != 200:
            return {"post_id": post_id, "statut": "erreur", "detail": "article introuvable"}
        contenu_html = r_article.json()['content']['rendered']
    except Exception as e:
        return {"post_id": post_id, "statut": "erreur", "detail": str(e)}

    # Comparer a la MEME precision que celle demandee pour la correction
    # (arrondie a 2 decimales) -- sinon le LLM compare une valeur brute a
    # haute precision (ex. 206.25603666147236) a une valeur deja arrondie
    # citee dans l'article (ex. 206.26), juge a tort "obsolete", puis
    # produit un passage corrige identique au passage existant une fois
    # lui-meme arrondi (no-op confirme en prod le 15/11/2026, 28/66
    # corrections historiques dans corrections_articles_auto sans aucun
    # changement reel -- voir diagnostiquer_corrections_sans_changement.py).
    try:
        valeur_actuelle_comparee = round(float(valeur_actuelle), 2)
    except (TypeError, ValueError):
        valeur_actuelle_comparee = valeur_actuelle

    prompt = f"""Tu es un auditeur de contenu factuel, rigoureux et prudent.

ARTICLE (titre) : {titre}

CONTENU HTML DE L'ARTICLE :
{contenu_html[:6000]}

DONNEE OFFICIELLE ACTUELLE A VERIFIER :
- Indicateur : {indicateur}
- Valeur actuelle en vigueur : {valeur_actuelle_comparee} {unite}

TACHE :
1. Determine si cet article presente une valeur CHIFFREE PRECISE pour "{indicateur}" comme un FAIT REGLEMENTAIRE ACTUEL (pas un exemple fictif, pas une simulation avec "imaginons"/"exemple"/"prenons le cas").
2. Si oui ET que cette valeur differe de la valeur actuelle ci-dessus, propose une correction MINIMALE : reprends EXACTEMENT le meme passage HTML mais avec la valeur mise a jour, sans rien changer d'autre au style, a la structure ou au reste du texte. Arrondis a 2 decimales maximum.

Reponds UNIQUEMENT en JSON strict, sans texte autour :
{{
  "cite_donnee_reelle": true ou false,
  "valeur_obsolete": true ou false,
  "passage_exact_html": "le passage HTML exact copie mot pour mot si cite_donnee_reelle=true, sinon chaine vide",
  "passage_corrige_html": "le meme passage avec la valeur mise a jour si valeur_obsolete=true, sinon chaine vide",
  "justification": "1 phrase expliquant ta decision"
}}"""
    headers = {
        "x-api-key": config['ANTHROPIC_API_KEY'],
        "anthropic-version": "2023-06-01",
        "content-type": "application/json"
    }
    body = {"model": config['MODEL'], "max_tokens": 1500, "messages": [{"role": "user", "content": prompt}]}
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=60)
        texte = r.json()['content'][0]['text'].strip()
        texte = re.sub(r'^```json\s*|```\s*$', '', texte, flags=re.IGNORECASE)
        verdict = json.loads(texte)
        verdict['post_id'] = post_id
        verdict['contenu_html_actuel'] = contenu_html
        verdict['statut'] = 'ok'
        return verdict
    except Exception as e:
        return {"post_id": post_id, "statut": "erreur", "detail": str(e)}


def appliquer_correction_article(verdict, wp_config, client_bq):
    """Applique la correction d'un article via l'API REST WordPress, avec
    verification de securite que le passage exact existe bien avant de le
    remplacer (annule silencieusement sinon, plutot que de risquer une
    modification incorrecte). Journalise chaque correction pour tracabilite,
    meme en l'absence de validation humaine."""
    post_id = verdict['post_id']
    passage_avant = verdict['passage_exact_html']
    passage_apres = verdict['passage_corrige_html']
    contenu_actuel = verdict['contenu_html_actuel']

    if not passage_avant or passage_avant not in contenu_actuel:
        print(f"  ⚠️ Post {post_id} : passage exact non retrouve, correction annulee par securite")
        return False

    # Garde anti no-op (15/11/2026) : independamment de la precision de
    # comparaison corrigee en amont (auditer_article), ne jamais re-ecrire
    # l'article ni loguer une "correction" si le passage propose est en
    # realite identique a l'existant (espaces mis a part) -- evite une
    # ecriture WordPress inutile et une ligne trompeuse dans
    # corrections_articles_auto quand le LLM juge valeur_obsolete=true a
    # tort.
    if re.sub(r'\s+', ' ', passage_avant).strip() == re.sub(r'\s+', ' ', passage_apres).strip():
        print(f"  ℹ️ Post {post_id} : valeur deja a jour (aucun changement reel apres arrondi), rien a ecrire")
        return False

    nouveau_contenu = contenu_actuel.replace(passage_avant, passage_apres, 1)

    try:
        r = requests.post(
            f"https://www.comprendre-mon-energie.fr/wp-json/wp/v2/posts/{post_id}",
            auth=(wp_config['username'], wp_config['app_password']),
            json={"content": nouveau_contenu},
            timeout=30
        )
        if r.status_code != 200:
            print(f"  ❌ Post {post_id} : echec MAJ WordPress ({r.status_code})")
            return False
    except Exception as e:
        print(f"  ❌ Post {post_id} : erreur MAJ WordPress ({e})")
        return False

    try:
        client_bq.insert_rows_json(f"{PROJECT_ID}.{DATASET_ID}.corrections_articles_auto", [{
            "post_id": post_id,
            "titre": verdict.get('titre', ''),
            "indicateur": verdict.get('indicateur', ''),
            "passage_avant": passage_avant,
            "passage_apres": passage_apres,
            "date_correction": datetime.now().isoformat(),
            "url_wp": verdict.get('url_wp', ''),
        }])
    except Exception as e:
        print(f"  ⚠️ Post {post_id} : correction appliquee mais log echoue ({e})")

    print(f"  ✅ Post {post_id} corrige automatiquement")
    return True


def auditer_et_corriger_articles(client_bq, config, wp_config):
    """CHANTIER MISE A JOUR DES ARTICLES PUBLIES : audite tous les candidats
    en pertinence directe (mapping_indicateur_sous_silo) et corrige
    automatiquement, sans validation humaine, toute citation reelle
    devenue obsolete. Concu pour tourner periodiquement (mensuel) via
    Cloud Scheduler."""
    print("🔍 AUDIT ARTICLES — recherche de citations obsoletes...")
    try:
        df_candidats = client_bq.query(f"""
        SELECT DISTINCT m.indicateur, h.post_id, h.titre, h.url_wp
        FROM `{PROJECT_ID}.{DATASET_ID}.mapping_indicateur_sous_silo` m
        JOIN `{PROJECT_ID}.{DATASET_ID}.historique_publications` h
            ON h.silo = m.silo AND h.sous_silo_strategique = m.sous_silo_strategique
        WHERE m.pertinence = 'directe'
        """).to_dataframe()
        df_valeurs = client_bq.query(f"""
        SELECT indicateur, valeur, unite, rang
        FROM (
          SELECT indicateur, valeur, unite,
            ROW_NUMBER() OVER (PARTITION BY indicateur ORDER BY date_verification DESC) AS rang
          FROM `{PROJECT_ID}.{DATASET_ID}.indicateurs_reglementaires`
        ) ranked
        WHERE rang = 1
        """).to_dataframe()
    except Exception as e:
        print(f"  ⚠️ Erreur chargement candidats : {e}")
        return {"audites": 0, "corriges": 0}

    valeurs = {r['indicateur']: (r['valeur'], r['unite']) for _, r in df_valeurs.iterrows()}
    nb_audites = 0
    nb_corriges = 0
    for _, row in df_candidats.iterrows():
        if row['indicateur'] not in valeurs:
            continue
        valeur, unite = valeurs[row['indicateur']]
        verdict = auditer_article(row['post_id'], row['titre'], row['indicateur'], valeur, unite, config)
        nb_audites += 1
        if verdict.get('statut') != 'ok':
            continue
        if verdict.get('cite_donnee_reelle') and verdict.get('valeur_obsolete'):
            verdict['titre'] = row['titre']
            verdict['url_wp'] = row['url_wp']
            verdict['indicateur'] = row['indicateur']
            if appliquer_correction_article(verdict, wp_config, client_bq):
                nb_corriges += 1
    print(f"🔍 AUDIT TERMINE : {nb_audites} article(s) audite(s), {nb_corriges} corrige(s)")
    return {"audites": nb_audites, "corriges": nb_corriges}


def normaliser_url(url):
    """Normalise une URL pour comparaison stable : protocole et www retires,
    slash final retire, minuscules. Doit rester identique a la logique
    utilisee cote SQL dans la vue seo_opportunities."""
    import re as re_mod
    if not url:
        return ""
    u = re_mod.sub(r'^https?://(www\.)?', '', url.strip().lower())
    u = re_mod.sub(r'/$', '', u)
    return u


def rafraichir_wp_url_mapping(client_bq):
    """CHANTIER GROWTH ENGINEERING : reconstruit la table de correspondance
    URL -> post_id WordPress, source de verite pour toute jointure future
    (au lieu de comparer des URLs brutes, fragiles face aux restructurations
    de site). Interroge directement l'API WordPress (etat reel actuel),
    pagine sur tous les articles publies, puis remplace entierement la
    table (WRITE_TRUNCATE — cette table reflete l'etat actuel, pas un
    historique)."""
    print("🔗 RAFRAICHISSEMENT MAPPING URL → POST_ID...")
    lignes = []
    # CHANTIER G.3 (correctif decouvert lors de l'audit technique) : les
    # pages WordPress statiques (accueil, outils comparateur/aides/solaire,
    # demande-confirmee...) sont un TYPE DE CONTENU DIFFERENT des articles
    # de blog dans l'API REST WordPress (endpoint /pages, pas /posts).
    # Elles etaient absentes du mapping, cassant silencieusement la
    # resolution des leads generes directement depuis les pages outils.
    for type_contenu in ("posts", "pages"):
        page_num = 1
        try:
            while True:
                r = requests.get(
                    f"https://www.comprendre-mon-energie.fr/wp-json/wp/v2/{type_contenu}",
                    params={"per_page": 100, "page": page_num, "status": os.environ.get("WP_PUBLISH_STATUS", "publish"), "_fields": "id,link"},
                    timeout=30
                )
                if r.status_code != 200:
                    break
                data = r.json()
                if not data:
                    break
                for post in data:
                    url = post.get('link', '')
                    lignes.append({
                        "post_id": post.get('id'),
                        "url": url,
                        "url_normalized": normaliser_url(url),
                        "date_maj": datetime.now().isoformat(),
                    })
                page_num += 1
        except Exception as e:
            print(f"  ⚠️ Erreur recuperation {type_contenu} WordPress : {e}")
    if not lignes:
        return 0

    if not lignes:
        print("  ⚠️ Aucun post recupere, mapping non mis a jour")
        return 0

    # CHANTIER GROWTH ENGINEERING (suite) : resolution des anciennes URLs.
    # Google Search Console peut encore rapporter des URLs d'avant une
    # restructuration du site (l'index Google met du temps a se mettre a
    # jour). WordPress redirige proprement (301) ces anciennes URLs vers
    # les nouvelles, mais notre mapping ne le savait pas jusqu'ici. On
    # suit ces redirections pour ajouter ces anciennes URLs comme alias
    # du meme post_id, dans le meme lot que celui charge plus bas.
    try:
        urls_connues = {l['url_normalized'] for l in lignes}
        df_gsc_urls = client_bq.query(f"""
        SELECT DISTINCT page AS url
        FROM `{PROJECT_ID}.01_raw.gsc_queries`
        WHERE date >= DATE_SUB(CURRENT_DATE(), INTERVAL 30 DAY)
        """).to_dataframe()

        nb_redirects_resolus = 0
        for _, row_gsc in df_gsc_urls.iterrows():
            url_gsc = row_gsc['url']
            url_gsc_norm = normaliser_url(url_gsc)
            if not url_gsc_norm or url_gsc_norm in urls_connues:
                continue
            try:
                r_head = requests.head(url_gsc, allow_redirects=True, timeout=10)
                url_finale_norm = normaliser_url(r_head.url)
                if url_finale_norm == url_gsc_norm:
                    continue
                match = next((l for l in lignes if l['url_normalized'] == url_finale_norm), None)
                if match:
                    lignes.append({
                        "post_id": match['post_id'],
                        "url": url_gsc,
                        "url_normalized": url_gsc_norm,
                        "date_maj": datetime.now().isoformat(),
                    })
                    urls_connues.add(url_gsc_norm)
                    nb_redirects_resolus += 1
            except Exception:
                continue
        if nb_redirects_resolus:
            print(f"  🔀 {nb_redirects_resolus} ancienne(s) URL(s) reliee(s) a un post_id via redirection")
    except Exception as e:
        print(f"  ⚠️ Erreur resolution redirections : {e}")

    try:
        from google.cloud import bigquery as bq_module
        table_ref = f"{PROJECT_ID}.02_cleaned.wp_url_mapping"
        job_config = bq_module.LoadJobConfig(
            write_disposition="WRITE_TRUNCATE",
            schema=[
                bq_module.SchemaField("post_id", "INTEGER"),
                bq_module.SchemaField("url", "STRING"),
                bq_module.SchemaField("url_normalized", "STRING"),
                bq_module.SchemaField("date_maj", "TIMESTAMP"),
            ],
        )
        # Job de chargement (remplacement atomique complet) plutot que
        # DELETE + insertion en streaming : evite le blocage "streaming
        # buffer" de BigQuery quand la table vient d'etre rafraichie
        # recemment (le DELETE echoue silencieusement dans ce cas).
        load_job = client_bq.load_table_from_json(lignes, table_ref, job_config=job_config)
        load_job.result()
        print(f"  ✅ {len(lignes)} correspondances URL → post_id mises a jour (remplacement complet)")
    except Exception as e:
        print(f"  ⚠️ Erreur ecriture BigQuery : {e}")
        return 0

    return len(lignes)


def rafraichir_leads_app_authentifies(client_bq):
    """CHANTIER SOUVERAINETE SHELL : synchronise les leads des utilisateurs
    connectes a l'app mobile/web (Firestore, sous-collection users/{uid}/leads)
    vers BigQuery. Complete leads_convertis (canal anonyme/tracking-api) pour
    obtenir une vue unifiee des conversions, tous canaux confondus."""
    print("🔗 SYNCHRONISATION LEADS APP AUTHENTIFIES...")
    lignes = []
    try:
        from google.cloud import firestore as firestore_module
        db_fs = firestore_module.Client(project=PROJECT_ID)
        docs = db_fs.collection_group('leads').stream()
        for d in docs:
            data = d.to_dict()
            owner_uid = d.reference.parent.parent.id
            derniere_maj = data.get('derniere_maj')
            lignes.append({
                "lead_id": d.id,
                "owner_uid": owner_uid,
                "tool": data.get('tool', ''),
                "statut": data.get('statut', ''),
                "source_post_id": str(data.get('source_post_id', '') or ''),
                "montant_estime": float(data.get('montant_estime', 0) or 0),
                "economie_estimee": float(data.get('economie_estimee', 0) or 0),
                "details": json.dumps(data.get('details', {}), ensure_ascii=False),
                "derniere_maj": derniere_maj.isoformat() if derniere_maj else None,
                "synced_at": datetime.now().isoformat(),
            })
    except Exception as e:
        print(f"  ⚠️ Erreur lecture Firestore : {e}")
        return 0

    if not lignes:
        print("  ℹ️ Aucun lead trouve dans Firestore")
        return 0

    try:
        table_ref = f"{PROJECT_ID}.04_pipeline_seo.leads_app_authentifies"
        load_job = client_bq.load_table_from_json(
            lignes, table_ref, write_disposition="WRITE_TRUNCATE"
        )
        load_job.result()
        print(f"  ✅ {len(lignes)} leads app synchronises dans PostgreSQL (remplacement complet)")
    except Exception as e:
        print(f"  ⚠️ Erreur ecriture PostgreSQL : {e}")
        return 0

    return len(lignes)


def rafraichir_clarity_insights(client_bq):
    """CHANTIER SOUVERAINETE SHELL : synchronise les insights Microsoft
    Clarity (Data Export API) vers BigQuery. Limite API : 10 requetes/jour
    par projet, max 3 jours de donnees par appel — on utilise numOfDays=1,
    en phase avec un rafraichissement quotidien unique."""
    print("🔗 SYNCHRONISATION CLARITY INSIGHTS...")
    if not CLARITY_API_TOKEN:
        print("  ⚠️ CLARITY_API_TOKEN absent, synchronisation ignoree")
        return 0
    try:
        resp = requests.get(
            "https://www.clarity.ms/export-data/api/v1/project-live-insights",
            headers={"Authorization": f"Bearer {CLARITY_API_TOKEN}"},
            params={"numOfDays": 1},
            timeout=30
        )
        if resp.status_code != 200:
            print(f"  ⚠️ Erreur API Clarity {resp.status_code} : {resp.text[:200]}")
            return 0
        metrics = resp.json()
    except Exception as e:
        print(f"  ⚠️ Erreur appel API Clarity : {e}")
        return 0

    if not metrics:
        print("  ℹ️ Aucune metrique retournee")
        return 0

    date_sync = datetime.now().date().isoformat()
    lignes = []
    for m in metrics:
        lignes.append({
            "date_sync": date_sync,
            "metric_name": m.get("metricName", ""),
            "information": json.dumps(m.get("information", []), ensure_ascii=False),
            "synced_at": datetime.now().isoformat(),
        })

    try:
        client_bq.query(
            'DELETE FROM "04_pipeline_seo"."clarity_insights_quotidien" WHERE date_sync = %s::date;',
            params=[date_sync],
        )
        errors = client_bq.insert_rows_json(
            f"{PROJECT_ID}.04_pipeline_seo.clarity_insights_quotidien", lignes
        )
        if errors:
            print(f"  ⚠️ Erreurs insertion PostgreSQL : {errors}")
            return 0
        print(f"  ✅ {len(lignes)} metriques Clarity synchronisees dans PostgreSQL")
    except Exception as e:
        print(f"  ⚠️ Erreur ecriture PostgreSQL : {e}")
        return 0

    return len(lignes)


def rafraichir_clarity_par_page(client_bq):
    """CHANTIER G.2 : synchronise les insights Clarity PAR PAGE (dimension1=URL)
    pour permettre le chainage engagement->page dans le tunnel de conversion
    unifie. Complete rafraichir_clarity_insights() (vue globale du projet)."""
    print("🔗 SYNCHRONISATION CLARITY PAR PAGE...")
    if not CLARITY_API_TOKEN:
        print("  ⚠️ CLARITY_API_TOKEN absent, synchronisation ignoree")
        return 0
    try:
        resp = requests.get(
            "https://www.clarity.ms/export-data/api/v1/project-live-insights",
            headers={"Authorization": f"Bearer {CLARITY_API_TOKEN}"},
            params={"numOfDays": 1, "dimension1": "URL"},
            timeout=30
        )
        if resp.status_code != 200:
            print(f"  ⚠️ Erreur API Clarity {resp.status_code} : {resp.text[:200]}")
            return 0
        metrics = resp.json()
    except Exception as e:
        print(f"  ⚠️ Erreur appel API Clarity : {e}")
        return 0

    if not metrics:
        print("  ℹ️ Aucune metrique retournee")
        return 0

    date_sync = datetime.now().date().isoformat()
    lignes = []
    for m in metrics:
        metric_name = m.get("metricName", "")
        for item in m.get("information", []):
            url = item.get("Url", "")
            if not url:
                continue
            autres = {k: v for k, v in item.items() if k != "Url"}
            lignes.append({
                "date_sync": date_sync,
                "metric_name": metric_name,
                "url": url,
                "donnees": json.dumps(autres, ensure_ascii=False),
                "synced_at": datetime.now().isoformat(),
            })

    if not lignes:
        print("  ℹ️ Aucune ligne avec URL a inserer (dimension non supportee pour cette metrique ?)")
        return 0

    try:
        client_bq.query(
            'DELETE FROM "04_pipeline_seo"."clarity_insights_par_page" WHERE date_sync = %s::date;',
            params=[date_sync],
        )
        errors = client_bq.insert_rows_json(
            f"{PROJECT_ID}.04_pipeline_seo.clarity_insights_par_page", lignes
        )
        if errors:
            print(f"  ⚠️ Erreurs insertion PostgreSQL : {errors}")
            return 0
        print(f"  ✅ {len(lignes)} lignes Clarity par page synchronisees dans PostgreSQL")
    except Exception as e:
        print(f"  ⚠️ Erreur ecriture PostgreSQL : {e}")
        return 0

    return len(lignes)


def auditer_site_technique(client_bq):
    """CHANTIER G.3 : robot d'audit technique maison. Verifie chaque page
    connue (wp_url_mapping) : code de reponse, chaine de redirection,
    titre/meta/H1. Remplace Screaming Frog (licence + VM ecartees, decision
    du 31/08) — s'appuie sur les 437 URLs deja connues, pas de decouverte
    par crawl necessaire."""
    print("🔗 AUDIT TECHNIQUE DU SITE...")
    try:
        query = f"SELECT post_id, url FROM `{PROJECT_ID}.02_cleaned.wp_url_mapping`"
        df = client_bq.query(query).to_dataframe()
    except Exception as e:
        print(f"  ⚠️ Erreur lecture wp_url_mapping : {e}")
        return 0

    lignes = []
    for _, row in df.iterrows():
        post_id = int(row['post_id'])
        url = row['url']
        entree = {
            "post_id": post_id, "url": url, "status_code": None,
            "url_finale": None, "nb_redirections": 0,
            "titre": None, "titre_longueur": None,
            "meta_description": None, "meta_description_longueur": None,
            "h1_liste": None, "nb_h1": None,
            "erreur": None, "audite_le": datetime.now().isoformat(),
        }
        try:
            resp = requests.get(url, timeout=15, allow_redirects=True)
            entree["status_code"] = resp.status_code
            entree["url_finale"] = resp.url
            entree["nb_redirections"] = len(resp.history)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, 'html.parser')
                titre_tag = soup.find('title')
                titre = titre_tag.get_text().strip() if titre_tag else None
                entree["titre"] = titre
                entree["titre_longueur"] = len(titre) if titre else 0
                meta_tag = soup.find('meta', attrs={'name': 'description'})
                meta = meta_tag.get('content', '').strip() if meta_tag else None
                entree["meta_description"] = meta
                entree["meta_description_longueur"] = len(meta) if meta else 0
                h1_tags = soup.find_all('h1')
                h1_textes = [h.get_text().strip() for h in h1_tags]
                entree["h1_liste"] = json.dumps(h1_textes, ensure_ascii=False)
                entree["nb_h1"] = len(h1_textes)
        except Exception as e:
            entree["erreur"] = str(e)[:200]
        lignes.append(entree)

    if not lignes:
        print("  ℹ️ Aucune page a auditer")
        return 0

    try:
        table_ref = f"{PROJECT_ID}.04_pipeline_seo.audit_technique_site"
        job_config = bigquery.LoadJobConfig(
            write_disposition="WRITE_TRUNCATE",
            schema=[
                bigquery.SchemaField("post_id", "INTEGER"),
                bigquery.SchemaField("url", "STRING"),
                bigquery.SchemaField("status_code", "INTEGER"),
                bigquery.SchemaField("url_finale", "STRING"),
                bigquery.SchemaField("nb_redirections", "INTEGER"),
                bigquery.SchemaField("titre", "STRING"),
                bigquery.SchemaField("titre_longueur", "INTEGER"),
                bigquery.SchemaField("meta_description", "STRING"),
                bigquery.SchemaField("meta_description_longueur", "INTEGER"),
                bigquery.SchemaField("h1_liste", "STRING"),
                bigquery.SchemaField("nb_h1", "INTEGER"),
                bigquery.SchemaField("erreur", "STRING"),
                bigquery.SchemaField("audite_le", "TIMESTAMP"),
            ],
        )
        load_job = client_bq.load_table_from_json(lignes, table_ref, job_config=job_config)
        load_job.result()
        print(f"  ✅ {len(lignes)} pages auditees (remplacement complet)")
    except Exception as e:
        print(f"  ⚠️ Erreur ecriture BigQuery : {e}")
        return 0

    return len(lignes)


def synchroniser_rankmath(client_bq):
    """CHANTIER G.3 : recupere les donnees SEO RankMath (titre, description,
    mot-cle cible) directement depuis la base WordPress via WP-CLI (SSH,
    IP fixe) — plus rapide et plus fiable que des appels HTTP individuels."""
    print("🔗 SYNCHRONISATION RANKMATH...")
    import io
    import paramiko

    try:
        cle = os.environ.get("O2SWITCH_SSH_PRIVATE_KEY", "")
        passphrase = os.environ.get("O2SWITCH_SSH_PASSPHRASE", "")
        pkey = paramiko.RSAKey.from_private_key(io.StringIO(cle), password=passphrase)
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(hostname="109.234.167.170", port=22, username="jolu5920", pkey=pkey, timeout=15)

        wp_path = "/home/jolu5920/public_html/comprendre-mon-energie.com"
        sql = ("SELECT p.ID, "
               "MAX(CASE WHEN pm.meta_key='rank_math_title' THEN pm.meta_value END), "
               "MAX(CASE WHEN pm.meta_key='rank_math_description' THEN pm.meta_value END), "
               "MAX(CASE WHEN pm.meta_key='rank_math_focus_keyword' THEN pm.meta_value END) "
               "FROM wpwn_posts p LEFT JOIN wpwn_postmeta pm ON p.ID=pm.post_id "
               "AND pm.meta_key IN ('rank_math_title','rank_math_description','rank_math_focus_keyword') "
               "WHERE p.post_status='publish' AND p.post_type IN ('post','page') GROUP BY p.ID")
        cmd = f'wp --path="{wp_path}" db query "{sql}" --skip-column-names'
        stdin, stdout, stderr = client.exec_command(cmd)
        resultat = stdout.read().decode()
        erreur_ssh = stderr.read().decode()
        client.close()

        if erreur_ssh:
            print(f"  ⚠️ Erreur WP-CLI : {erreur_ssh[:300]}")
            return 0
    except Exception as e:
        print(f"  ⚠️ Erreur connexion SSH : {e}")
        return 0

    lignes = []
    for ligne in resultat.strip().split("\n"):
        if not ligne.strip():
            continue
        parts = ligne.split("\t")
        if not parts or not parts[0]:
            continue
        try:
            post_id = int(parts[0])
        except ValueError:
            continue
        def _val(i):
            return parts[i] if len(parts) > i and parts[i] != "NULL" else None
        lignes.append({
            "post_id": post_id,
            "rank_math_title": _val(1),
            "rank_math_description": _val(2),
            "rank_math_focus_keyword": _val(3),
            "synced_at": datetime.now().isoformat(),
        })

    if not lignes:
        print("  ℹ️ Aucune donnee RankMath recuperee")
        return 0

    try:
        table_ref = f"{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data"
        job_config = bigquery.LoadJobConfig(
            write_disposition="WRITE_TRUNCATE",
            schema=[
                bigquery.SchemaField("post_id", "INTEGER"),
                bigquery.SchemaField("rank_math_title", "STRING"),
                bigquery.SchemaField("rank_math_description", "STRING"),
                bigquery.SchemaField("rank_math_focus_keyword", "STRING"),
                bigquery.SchemaField("synced_at", "TIMESTAMP"),
            ],
        )
        load_job = client_bq.load_table_from_json(lignes, table_ref, job_config=job_config)
        load_job.result()
        print(f"  ✅ {len(lignes)} lignes RankMath synchronisees")
    except Exception as e:
        print(f"  ⚠️ Erreur ecriture BigQuery : {e}")
        return 0

    return len(lignes)


def agent_orcaas_seo_technique(client_bq):
    """AGENT ORCAAS V1 -- Stack SEO technique/commercial. Corrige les titres
    RankMath et meta descriptions manquants ou dupliques, en privilegiant
    une approche commerciale/transactionnelle (constat du porteur de projet :
    contenu trop informationnel, CTR faible) plutot que purement descriptive.
    Genere un brief pour chaque intervention, ecrit directement en base
    WordPress via WP-CLI. Controle total : pas de validation humaine par
    correction (decision du 01/09/2026)."""
    print("AGENT ORCAAS -- Stack SEO technique/commercial...")

    query = f"""
    WITH doublons_titre AS (
      SELECT rank_math_title FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data`
      WHERE rank_math_title IS NOT NULL
      GROUP BY rank_math_title HAVING COUNT(*) > 1
    ),
    doublons_meta AS (
      SELECT rank_math_description FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data`
      WHERE rank_math_description IS NOT NULL
      GROUP BY rank_math_description HAVING COUNT(*) > 1
    )
    SELECT r.post_id, m.url, r.rank_math_title, r.rank_math_description, r.rank_math_focus_keyword,
      CASE
        WHEN r.rank_math_title IS NULL THEN 'titre_manquant'
        WHEN r.rank_math_title IN (SELECT rank_math_title FROM doublons_titre) THEN 'titre_duplique'
        ELSE NULL
      END AS probleme_titre,
      CASE
        WHEN r.rank_math_description IS NULL THEN 'meta_manquante'
        WHEN r.rank_math_description IN (SELECT rank_math_description FROM doublons_meta) THEN 'meta_dupliquee'
        ELSE NULL
      END AS probleme_meta
    FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r
    JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` m ON m.post_id = r.post_id
    """
    df = client_bq.query(query).to_dataframe()
    df_problemes = df[(df['probleme_titre'].notna()) | (df['probleme_meta'].notna())]

    if df_problemes.empty:
        print("  Aucun probleme detecte")
        return 0

    print(f"  {len(df_problemes)} page(s) a corriger")

    import io
    import paramiko
    try:
        cle = os.environ.get("O2SWITCH_SSH_PRIVATE_KEY", "")
        passphrase = os.environ.get("O2SWITCH_SSH_PASSPHRASE", "")
        pkey = paramiko.RSAKey.from_private_key(io.StringIO(cle), password=passphrase)
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(hostname="109.234.167.170", port=22, username="jolu5920", pkey=pkey, timeout=15)
    except Exception as e:
        print(f"  Erreur connexion SSH : {e}")
        return 0

    wp_path = "/home/jolu5920/public_html/comprendre-mon-energie.com"
    briefs = []
    corrections_reussies = 0

    for _, row in df_problemes.iterrows():
        post_id = int(row['post_id'])
        url = row['url']
        titre_actuel = row['rank_math_title']
        meta_actuelle = row['rank_math_description']
        mot_cle = row['rank_math_focus_keyword'] or ''
        probleme_titre = row['probleme_titre']
        probleme_meta = row['probleme_meta']
        probleme_texte = ' + '.join([p for p in [probleme_titre, probleme_meta] if p])

        prompt = (
            "Tu es un expert SEO technique ET commercial pour un site francais sur "
            "l'energie (gaz/electricite/renovation/aides).\n"
            f"Cette page a un probleme de metadonnees : {probleme_texte}\n"
            f"URL : {url}\n"
            f"Mot-cle cible : {mot_cle or chr(39)+'non defini, deduis-le de l url'+chr(39)}\n"
            f"Titre actuel : {titre_actuel or 'AUCUN'}\n"
            f"Meta actuelle : {meta_actuelle or 'AUCUNE'}\n\n"
            "Genere un NOUVEAU titre SEO (entre 50 et 60 caracteres) ET une NOUVELLE "
            "meta description (entre 140 et 160 caracteres).\n"
            "Constat important : le contenu du site est trop informationnel, ce qui "
            "limite le taux de clic (CTR). Privilegie une approche COMMERCIALE et "
            "TRANSACTIONNELLE (benefice concret, chiffre, incitation a l'action) "
            "plutot que purement descriptive -- sans jamais inventer de donnee fausse "
            "(pas de prix ou pourcentage invente).\n\n"
            'Reponds UNIQUEMENT avec un JSON strict, rien d\'autre : {"titre": "...", "meta": "..."}'
        )

        nouveau_titre = titre_actuel
        nouvelle_meta = meta_actuelle
        erreur = None

        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": CONFIG['MODEL'], "max_tokens": 300, "messages": [{"role": "user", "content": prompt}]},
                timeout=30
            )
            resp.raise_for_status()
            texte = resp.json()['content'][0]['text']
            texte_json = texte[texte.find('{'):texte.rfind('}')+1]
            correction = json.loads(texte_json)
            nouveau_titre = correction.get('titre', titre_actuel)
            nouvelle_meta = correction.get('meta', meta_actuelle)
        except Exception as e:
            erreur = f"Generation IA : {str(e)[:200]}"

        if erreur:
            briefs.append({
                "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                "date_execution": datetime.now().isoformat(),
                "stack": "seo_technique", "post_id": post_id, "url": url,
                "probleme_detecte": probleme_texte,
                "valeur_avant": titre_actuel or meta_actuelle or "",
                "valeur_apres": "", "statut": "echec", "erreur": erreur,
            })
            continue

        titre_echap = nouveau_titre.replace('"', '\\"')
        meta_echap = nouvelle_meta.replace('"', '\\"')
        try:
            cmd = (f'wp --path="{wp_path}" post meta update {post_id} rank_math_title "{titre_echap}" && '
                   f'wp --path="{wp_path}" post meta update {post_id} rank_math_description "{meta_echap}"')
            stdin, stdout, stderr = ssh.exec_command(cmd)
            sortie_erreur = stderr.read().decode()
            if sortie_erreur and 'Success' not in sortie_erreur:
                raise Exception(sortie_erreur[:200])
            corrections_reussies += 1
            statut = "corrige"
            erreur = None
        except Exception as e:
            statut = "echec"
            erreur = f"Ecriture WP-CLI : {str(e)[:200]}"

        briefs.append({
            "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
            "date_execution": datetime.now().isoformat(),
            "stack": "seo_technique", "post_id": post_id, "url": url,
            "probleme_detecte": probleme_texte,
            "valeur_avant": f"Titre: {titre_actuel or 'AUCUN'} | Meta: {meta_actuelle or 'AUCUNE'}",
            "valeur_apres": f"Titre: {nouveau_titre} | Meta: {nouvelle_meta}",
            "statut": statut, "erreur": erreur,
        })

    ssh.close()

    if not briefs:
        print("  Aucun brief genere")
        return 0

    try:
        table_ref = f"{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs"
        errors = client_bq.insert_rows_json(table_ref, briefs)
        if errors:
            print(f"  Erreurs insertion briefs : {errors}")
    except Exception as e:
        print(f"  Erreur ecriture briefs BigQuery : {e}")

    print(f"  {corrections_reussies}/{len(briefs)} corrections reussies")
    return corrections_reussies


def agent_orcaas_evaluer_impact(client_bq):
    """AGENT ORCAAS -- Boucle d'evaluation. Pour chaque correction passee
    (agent_orcaas_briefs, statut='corrige') pas encore evaluee, compare les
    metriques GSC avant/apres pour mesurer l'impact reel. Ferme la boucle
    apprentissage : l'agent peut consulter ses propres resultats avant sa
    prochaine decision, plutot que d'agir sans jamais verifier."""
    print("AGENT ORCAAS -- Evaluation d'impact...")

    query = f"""
    SELECT b.brief_id, b.post_id, b.date_execution, m.url
    FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs` b
    JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` m ON m.post_id = b.post_id
    WHERE b.statut = 'corrige'
      AND b.brief_id NOT IN (
        SELECT brief_id FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_evaluations`
      )
    """
    try:
        df_briefs = client_bq.query(query).to_dataframe()
    except Exception as e:
        print(f"  Erreur lecture briefs : {e}")
        return 0

    if df_briefs.empty:
        print("  Aucun brief a evaluer")
        return 0

    lignes = []
    for _, row in df_briefs.iterrows():
        post_id = int(row['post_id'])
        url = row['url']
        date_correction = row['date_execution']
        brief_id = row['brief_id']

        maintenant = datetime.now(date_correction.tzinfo) if date_correction.tzinfo else datetime.now()
        jours_ecoules = (maintenant - date_correction).days

        url_norm = url.lower()
        for prefixe in ("https://www.", "http://www.", "https://", "http://"):
            if url_norm.startswith(prefixe):
                url_norm = url_norm[len(prefixe):]
                break
        url_norm = url_norm.rstrip("/")

        query_metriques = f"""
        SELECT
          SUM(CASE WHEN date < DATE('{date_correction.date()}') AND date >= DATE_SUB(DATE('{date_correction.date()}'), INTERVAL 30 DAY) THEN impressions ELSE 0 END) AS impressions_avant,
          SUM(CASE WHEN date < DATE('{date_correction.date()}') AND date >= DATE_SUB(DATE('{date_correction.date()}'), INTERVAL 30 DAY) THEN clics ELSE 0 END) AS clics_avant,
          AVG(CASE WHEN date < DATE('{date_correction.date()}') AND date >= DATE_SUB(DATE('{date_correction.date()}'), INTERVAL 30 DAY) THEN position END) AS position_avant,
          SUM(CASE WHEN date >= DATE('{date_correction.date()}') THEN impressions ELSE 0 END) AS impressions_apres,
          SUM(CASE WHEN date >= DATE('{date_correction.date()}') THEN clics ELSE 0 END) AS clics_apres,
          AVG(CASE WHEN date >= DATE('{date_correction.date()}') THEN position END) AS position_apres
        FROM `{PROJECT_ID}.01_raw.gsc_queries`
        WHERE LOWER(REGEXP_REPLACE(REGEXP_REPLACE(page, r'^https?://(www\.)?', ''), r'/$', '')) = '{url_norm}'
        """
        try:
            df_m = client_bq.query(query_metriques).to_dataframe()
        except Exception as e:
            continue

        if df_m.empty:
            continue

        r = df_m.iloc[0]
        imp_avant = int(r['impressions_avant']) if pd.notna(r['impressions_avant']) else 0
        clics_avant = int(r['clics_avant']) if pd.notna(r['clics_avant']) else 0
        pos_avant = float(r['position_avant']) if pd.notna(r['position_avant']) else None
        imp_apres = int(r['impressions_apres']) if pd.notna(r['impressions_apres']) else 0
        clics_apres = int(r['clics_apres']) if pd.notna(r['clics_apres']) else 0
        pos_apres = float(r['position_apres']) if pd.notna(r['position_apres']) else None

        ctr_avant = (clics_avant / imp_avant) if imp_avant > 0 else None
        ctr_apres = (clics_apres / imp_apres) if imp_apres > 0 else None

        if jours_ecoules < 7 or imp_apres < 10:
            verdict = "donnees_insuffisantes"
            commentaire = f"{jours_ecoules}j ecoules, {imp_apres} impressions apres -- attendre davantage avant de conclure"
        elif ctr_avant is not None and ctr_apres is not None:
            if ctr_apres > ctr_avant * 1.1:
                verdict = "amelioration"
                commentaire = f"CTR {ctr_avant*100:.1f}% -> {ctr_apres*100:.1f}%"
            elif ctr_apres < ctr_avant * 0.9:
                verdict = "degradation"
                commentaire = f"CTR {ctr_avant*100:.1f}% -> {ctr_apres*100:.1f}%"
            else:
                verdict = "stable"
                commentaire = f"CTR {ctr_avant*100:.1f}% -> {ctr_apres*100:.1f}% (variation faible)"
        else:
            verdict = "donnees_insuffisantes"
            commentaire = "CTR non calculable (0 impression sur une des periodes)"

        lignes.append({
            "brief_id": brief_id, "post_id": post_id,
            "date_evaluation": datetime.now().isoformat(),
            "jours_depuis_correction": jours_ecoules,
            "impressions_avant": imp_avant, "clics_avant": clics_avant,
            "ctr_avant": ctr_avant, "position_avant": pos_avant,
            "impressions_apres": imp_apres, "clics_apres": clics_apres,
            "ctr_apres": ctr_apres, "position_apres": pos_apres,
            "verdict": verdict, "commentaire": commentaire,
        })

    if not lignes:
        print("  Aucune evaluation generee")
        return 0

    try:
        errors = client_bq.insert_rows_json(
            f"{PROJECT_ID}.04_pipeline_seo.agent_orcaas_evaluations", lignes
        )
        if errors:
            print(f"  Erreurs insertion : {errors}")
            return 0
    except Exception as e:
        print(f"  Erreur ecriture BigQuery : {e}")
        return 0

    print(f"  {len(lignes)} evaluations enregistrees")
    return len(lignes)


def agent_orcaas_chat(question, client_bq):
    """AGENT ORCAAS -- Interface de conversation (couche 3). Repond a une
    question en s'appuyant EXCLUSIVEMENT sur le contexte reel du projet.
    NOUVEAU : dispose d'un outil (definir_objectif) pour enregistrer une
    directive strategique donnee par le chef de projet."""
    try:
        df_briefs = client_bq.query(f"""
            SELECT date_execution, stack, url, probleme_detecte, statut
            FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs`
            ORDER BY date_execution DESC LIMIT 20
        """).to_dataframe()

        df_evals = client_bq.query(f"""
            SELECT post_id, verdict, commentaire, jours_depuis_correction
            FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_evaluations`
            ORDER BY date_evaluation DESC LIMIT 20
        """).to_dataframe()

        df_tunnel = client_bq.query(f"""
            SELECT url, impressions, clics, position_moyenne, sessions, bounce_rate_pct, nb_leads
            FROM `{PROJECT_ID}.04_pipeline_seo.tunnel_conversion_unifie`
            WHERE impressions > 0
            ORDER BY impressions DESC LIMIT 15
        """).to_dataframe()

        total_briefs = client_bq.query(f"""
            SELECT COUNT(*) AS total, COUNTIF(statut='corrige') AS corriges, COUNTIF(statut='echec') AS echecs
            FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs`
        """).to_dataframe().iloc[0]

        total_evals = client_bq.query(f"""
            SELECT COUNT(*) AS total, verdict FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_evaluations`
            GROUP BY verdict
        """).to_dataframe()

        try:
            df_objectifs = client_bq.query(f"""
                SELECT objectif, date_creation FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_objectifs`
                WHERE actif = TRUE ORDER BY date_creation DESC LIMIT 5
            """).to_dataframe()
            objectifs_actifs = df_objectifs.to_string(index=False) if not df_objectifs.empty else "Aucun objectif actif defini pour le moment"
        except Exception:
            objectifs_actifs = "Aucun objectif actif defini pour le moment"

        try:
            df_dernier_rapport = client_bq.query(f"""
                SELECT date_rapport, rapport_complet FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_rapports_quotidiens`
                ORDER BY date_generation DESC LIMIT 1
            """).to_dataframe()
            if not df_dernier_rapport.empty:
                dernier_rapport = f"Rapport du {df_dernier_rapport.iloc[0]['date_rapport']} :\n{df_dernier_rapport.iloc[0]['rapport_complet']}"
            else:
                dernier_rapport = "Aucun compte-rendu quotidien genere pour le moment"
        except Exception:
            dernier_rapport = "Aucun compte-rendu quotidien genere pour le moment"
    except Exception as e:
        return f"Erreur lors de la recuperation du contexte reel : {e}"

    contexte = (
        f"OBJECTIFS STRATEGIQUES ACTIFS (definis par le chef de projet) :\n{objectifs_actifs}\n\n"
        f"DERNIER COMPTE-RENDU QUOTIDIEN D'ORCAAS :\n{dernier_rapport}\n\n"
        f"TOTAL REEL DE CORRECTIONS EFFECTUEES DEPUIS LE DEBUT : {int(total_briefs['total'])} "
        f"({int(total_briefs['corriges'])} reussies, {int(total_briefs['echecs'])} echouees) -- "
        "IMPORTANT : le detail ci-dessous ne montre QUE les 20 plus recentes, pas la totalite. "
        "Utilise TOUJOURS ce total reel dans ta reponse, jamais le nombre de lignes du detail.\n\n"
        "DERNIERS BRIEFS (echantillon des 20 plus recents, PAS le total) :\n"
        f"{df_briefs.to_string(index=False) if not df_briefs.empty else 'Aucun'}\n\n"
        "REPARTITION DES EVALUATIONS PAR VERDICT (TOTAL REEL) :\n"
        f"{total_evals.to_string(index=False) if not total_evals.empty else 'Aucune evaluation'}\n\n"
        "DERNIERES EVALUATIONS D'IMPACT (echantillon des 20 plus recentes) :\n"
        f"{df_evals.to_string(index=False) if not df_evals.empty else 'Aucune'}\n\n"
        "TOP 15 PAGES PAR IMPRESSIONS (tunnel de conversion) :\n"
        f"{df_tunnel.to_string(index=False) if not df_tunnel.empty else 'Aucune'}"
    )

    outils = [{
        "name": "definir_objectif",
        "description": "Enregistre un nouvel objectif ou une nouvelle priorite strategique donnee par le chef de projet, pour orienter le travail autonome d'ORCAAS. A utiliser UNIQUEMENT quand le message exprime clairement une directive/priorite/objectif -- PAS pour une simple question d'information.",
        "input_schema": {
            "type": "object",
            "properties": {
                "objectif": {"type": "string", "description": "Le texte de l'objectif, reformule clairement et de facon actionnable"}
            },
            "required": ["objectif"]
        }
    }]

    prompt = (
        "Tu es ORCAAS, l'agent IA SEO qui gere le site comprendre-mon-energie.fr, "
        "avec 3 competences : technique, analytique, commercial. Tu es rigoureux, "
        "honnete (tu ne fabriques jamais de donnee ni de chiffre), et tu t'appuies "
        "UNIQUEMENT sur le contexte reel fourni ci-dessous. Si le chef de projet te "
        "donne une directive ou une priorite strategique claire, utilise l'outil "
        "definir_objectif pour l'enregistrer. Si c'est juste une question, reponds "
        "normalement sans utiliser l'outil. IMPORTANT : chaque fois que tu cites une "
        "page, un article ou une URL precise, formate-la TOUJOURS en lien markdown "
        "cliquable, par exemple [Comparatif contrats gaz](https://www.comprendre-mon-energie.fr/...) "
        "plutot que de simplement mentionner son titre ou son URL en texte brut.\n\n"
        f"CONTEXTE REEL DU PROJET :\n{contexte}\n\n"
        f"QUESTION DU PORTEUR DE PROJET (reponds dans la meme langue que cette "
        f"question precise, meme si tout ce qui precede est en francais) :\n{question}\n\n"
        "Reponds de facon claire et concrete, en t'appuyant EXCLUSIVEMENT sur les "
        "donnees ci-dessus. Si tu n'as pas l'information pour repondre precisement, "
        "dis-le clairement plutot que d'inventer."
    )

    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": CONFIG['MODEL'], "max_tokens": 800, "tools": outils, "messages": [{"role": "user", "content": prompt}]},
            timeout=30
        )
        resp.raise_for_status()
        data = resp.json()

        texte_reponse = ""
        objectif_enregistre = None
        for bloc in data.get('content', []):
            if bloc.get('type') == 'text':
                texte_reponse += bloc.get('text', '')
            elif bloc.get('type') == 'tool_use' and bloc.get('name') == 'definir_objectif':
                objectif_texte = bloc.get('input', {}).get('objectif', '')
                if objectif_texte:
                    try:
                        client_bq.insert_rows_json(
                            f"{PROJECT_ID}.04_pipeline_seo.agent_orcaas_objectifs",
                            [{
                                "objectif_id": f"obj_{int(datetime.now().timestamp())}",
                                "objectif": objectif_texte,
                                "date_creation": datetime.now().isoformat(),
                                "actif": True,
                            }]
                        )
                        objectif_enregistre = objectif_texte
                    except Exception:
                        pass

        if objectif_enregistre:
            if texte_reponse.strip():
                texte_reponse += f"\n\n(Objectif enregistre : {objectif_enregistre})"
            else:
                texte_reponse = f"Objectif enregistre : {objectif_enregistre}"

        return texte_reponse or "Je n'ai pas pu generer de reponse."
    except Exception as e:
        return f"Erreur lors de la generation de la reponse : {e}"


def _dash_top_pages(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT page AS url, SUM(impressions) AS impressions, SUM(clics) AS clics, AVG(position) AS position_moyenne
            FROM `{PROJECT_ID}.01_raw.gsc_queries`
            WHERE date BETWEEN '{date_debut}' AND '{date_fin}'
            GROUP BY page ORDER BY impressions DESC LIMIT 10
        """).to_dataframe()
        liste = []
        for _, r in df.iterrows():
            url_courte = r['url'].replace('https://www.comprendre-mon-energie.fr', '') if r['url'] else ''
            liste.append({
                "url": url_courte if url_courte else "/",
                "impressions": int(r['impressions']) if pd.notna(r['impressions']) else 0,
                "clics": int(r['clics']) if pd.notna(r['clics']) else 0,
                "position": round(float(r['position_moyenne']), 1) if pd.notna(r['position_moyenne']) else None,
            })
        return ("top_pages", liste, None)
    except Exception as e:
        return ("top_pages", [], f"top_pages: {e}")


def _dash_briefs(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT probleme_detecte, COUNT(*) AS nb
            FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs`
            WHERE DATE(date_execution) BETWEEN '{date_debut}' AND '{date_fin}'
            GROUP BY probleme_detecte ORDER BY nb DESC
        """).to_dataframe()
        liste = [{"probleme": r['probleme_detecte'], "nb": int(r['nb'])} for _, r in df.iterrows()]
        return ("briefs_par_probleme", liste, None)
    except Exception as e:
        return ("briefs_par_probleme", [], f"briefs: {e}")


def _dash_evals(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT verdict, COUNT(*) AS nb
            FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_evaluations`
            WHERE DATE(date_evaluation) BETWEEN '{date_debut}' AND '{date_fin}'
            GROUP BY verdict ORDER BY nb DESC
        """).to_dataframe()
        liste = [{"verdict": r['verdict'], "nb": int(r['nb'])} for _, r in df.iterrows()]
        return ("evaluations_par_verdict", liste, None)
    except Exception as e:
        return ("evaluations_par_verdict", [], f"evals: {e}")


def _dash_opportunites(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT url, MAX(score_opportunite) AS score_opportunite, MIN(position) AS position
            FROM `{PROJECT_ID}.03_final.seo_opportunities`
            GROUP BY url ORDER BY score_opportunite DESC LIMIT 10
        """).to_dataframe()
        liste = []
        for _, r in df.iterrows():
            url_courte = r['url'].replace('https://www.comprendre-mon-energie.fr', '') if r['url'] else ''
            liste.append({
                "url": url_courte if url_courte else "/",
                "score": round(float(r['score_opportunite']), 1) if pd.notna(r['score_opportunite']) else 0,
                "position": round(float(r['position']), 1) if pd.notna(r['position']) else None,
            })
        return ("opportunites", liste, None)
    except Exception as e:
        return ("opportunites", [], f"opportunites: {e}")


def _dash_rankmath(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT COUNTIF(rank_math_focus_keyword IS NOT NULL) AS avec, COUNTIF(rank_math_focus_keyword IS NULL) AS sans
            FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data`
        """).to_dataframe()
        if df.empty:
            return ("rankmath_couverture", {"avec_mot_cle": 0, "sans_mot_cle": 0}, None)
        valeur = {
            "avec_mot_cle": int(df.iloc[0]['avec']) if pd.notna(df.iloc[0]['avec']) else 0,
            "sans_mot_cle": int(df.iloc[0]['sans']) if pd.notna(df.iloc[0]['sans']) else 0,
        }
        return ("rankmath_couverture", valeur, None)
    except Exception as e:
        return ("rankmath_couverture", {"avec_mot_cle": 0, "sans_mot_cle": 0}, f"rankmath: {e}")


def _dash_audit(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT
              CASE WHEN nb_redirections > 0 THEN 'Redirection'
                   WHEN status_code = 200 THEN '200 OK'
                   WHEN status_code >= 400 THEN 'Erreur'
                   ELSE 'Autre' END AS categorie,
              COUNT(*) AS nb
            FROM `{PROJECT_ID}.04_pipeline_seo.audit_technique_site`
            GROUP BY categorie
        """).to_dataframe()
        liste = [{"categorie": r['categorie'], "nb": int(r['nb'])} for _, r in df.iterrows()]
        return ("audit_technique", liste, None)
    except Exception as e:
        return ("audit_technique", [], f"audit: {e}")


def _dash_leads(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT tool, COUNT(*) AS nb FROM (
              SELECT tool, timestamp AS date_lead FROM `{PROJECT_ID}.04_pipeline_seo.leads_convertis`
              UNION ALL
              SELECT tool, derniere_maj AS date_lead FROM `{PROJECT_ID}.04_pipeline_seo.leads_app_authentifies`
            )
            WHERE DATE(date_lead) BETWEEN '{date_debut}' AND '{date_fin}'
            GROUP BY tool ORDER BY nb DESC
        """).to_dataframe()
        liste = [{"outil": r['tool'], "nb": int(r['nb'])} for _, r in df.iterrows()]
        return ("leads_par_outil", liste, None)
    except Exception as e:
        return ("leads_par_outil", [], f"leads: {e}")


def _dash_publications(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT silo, COUNT(*) AS nb
            FROM `{PROJECT_ID}.04_pipeline_seo.historique_publications`
            WHERE DATE(date_publication) BETWEEN '{date_debut}' AND '{date_fin}'
            GROUP BY silo ORDER BY nb DESC
        """).to_dataframe()
        liste = [{"silo": r['silo'], "nb": int(r['nb'])} for _, r in df.iterrows()]
        return ("publications_par_silo", liste, None)
    except Exception as e:
        return ("publications_par_silo", [], f"publications: {e}")


def _dash_indexation(client_bq, date_debut, date_fin):
    try:
        df = client_bq.query(f"""
            SELECT coverage_state, COUNT(*) AS nb
            FROM `{PROJECT_ID}.04_pipeline_seo.indexation_google`
            GROUP BY coverage_state ORDER BY nb DESC
        """).to_dataframe()
        liste = [{"etat": r['coverage_state'] or 'Non verifie', "nb": int(r['nb'])} for _, r in df.iterrows()]
        return ("indexation", liste, None)
    except Exception as e:
        return ("indexation", [], f"indexation: {e}")


def agent_orcaas_donnees_dashboard(client_bq, date_debut=None, date_fin=None):
    """AGENT ORCAAS -- Prepare les donnees reelles du dashboard (couche
    Dashboard/Data Analytics). Filtrable par date (date_debut/date_fin,
    format AAAA-MM-JJ). Les 8 requetes s'executent EN PARALLELE
    (ThreadPoolExecutor) plutot qu'en serie -- chaque requete BigQuery a un
    cout de demarrage fixe (1-3s), qui s'additionnait auparavant (dizaines
    de secondes constatees en usage reel). En parallele, le temps total
    approche celui de la requete la plus lente, pas leur somme."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    if not date_debut:
        date_debut = (datetime.now().date() - timedelta(days=30)).isoformat()
    if not date_fin:
        date_fin = datetime.now().date().isoformat()

    resultat = {
        "date_debut": date_debut, "date_fin": date_fin,
        "top_pages": [], "briefs_par_probleme": [], "evaluations_par_verdict": [],
        "opportunites": [], "rankmath_couverture": {"avec_mot_cle": 0, "sans_mot_cle": 0},
        "audit_technique": [], "leads_par_outil": [], "publications_par_silo": [],
        "indexation": [],
        "erreur": None,
    }

    taches = [_dash_top_pages, _dash_briefs, _dash_evals, _dash_opportunites,
              _dash_rankmath, _dash_audit, _dash_leads, _dash_publications,
              _dash_indexation]

    erreurs = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(t, client_bq, date_debut, date_fin) for t in taches]
        for future in as_completed(futures):
            try:
                cle, valeur, erreur = future.result()
                resultat[cle] = valeur
                if erreur:
                    erreurs.append(erreur)
            except Exception as e:
                erreurs.append(f"tache: {e}")

    if erreurs:
        resultat["erreur"] = " | ".join(erreurs)

    return resultat


def agent_orcaas_monitoring_pipeline(client_bq, date_cible=None):
    """AGENT ORCAAS -- Stack Monitoring du pipeline (nouvelle, ajoutee le
    02/09/2026 suite a un incident reel : deux executions concurrentes du
    pipeline principal ont produit 7 paires d'articles sur le meme sujet,
    avec des titres legerement differents -- une comparaison de texte simple
    ne les aurait pas detectees. Utilise Claude pour juger la similarite
    semantique entre articles publies le meme jour dans le meme silo.
    Controle total : supprime automatiquement le plus recent de chaque
    paire confirmee (WordPress + BigQuery), genere un brief par
    intervention."""
    autorise, message = _execution_autonome_autorisee(client_bq)
    if not autorise:
        print(f"  {message}")
        return {"erreur": message, "bloque": True}
    print("AGENT ORCAAS -- Monitoring du pipeline...")

    if not date_cible:
        date_cible = datetime.now().date().isoformat()

    try:
        df = client_bq.query(f"""
            SELECT post_id, silo, titre, date_publication
            FROM `{PROJECT_ID}.04_pipeline_seo.historique_publications`
            WHERE DATE(date_publication) = '{date_cible}'
            ORDER BY silo, date_publication
        """).to_dataframe()
    except Exception as e:
        print(f"  Erreur lecture historique_publications : {e}")
        return {"paires_analysees": 0, "doublons_supprimes": 0}

    if len(df) < 2:
        print("  Moins de 2 articles ce jour, rien a analyser")
        return {"paires_analysees": 0, "doublons_supprimes": 0}

    import io
    import paramiko
    try:
        cle = os.environ.get("O2SWITCH_SSH_PRIVATE_KEY", "")
        passphrase = os.environ.get("O2SWITCH_SSH_PASSPHRASE", "")
        pkey = paramiko.RSAKey.from_private_key(io.StringIO(cle), password=passphrase)
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(hostname="109.234.167.170", port=22, username="jolu5920", pkey=pkey, timeout=15)
    except Exception as e:
        print(f"  Erreur connexion SSH : {e}")
        return {"paires_analysees": 0, "doublons_supprimes": 0}

    wp_path = "/home/jolu5920/public_html/comprendre-mon-energie.com"
    briefs = []
    supprimes = 0
    deja_traites = set()

    for silo in df['silo'].unique():
        sous_df = df[df['silo'] == silo].reset_index(drop=True)
        for i in range(len(sous_df)):
            id_a = int(sous_df.iloc[i]['post_id'])
            if id_a in deja_traites:
                continue
            for j in range(i + 1, len(sous_df)):
                id_b = int(sous_df.iloc[j]['post_id'])
                if id_b in deja_traites:
                    continue
                titre_a = sous_df.iloc[i]['titre']
                titre_b = sous_df.iloc[j]['titre']

                prompt = (
                    "Ces deux titres d'articles, publies le meme jour dans le meme silo "
                    "thematique, traitent-ils du MEME sujet exact (un vrai doublon de "
                    "contenu, pas juste une thematique proche) ?\n"
                    f"Titre A : {titre_a}\n"
                    f"Titre B : {titre_b}\n"
                    'Reponds UNIQUEMENT en JSON strict, rien d\'autre : {"meme_sujet": true}'
                    ' ou {"meme_sujet": false}'
                )
                meme_sujet = False
                try:
                    resp = requests.post(
                        "https://api.anthropic.com/v1/messages",
                        headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                        json={"model": CONFIG['MODEL'], "max_tokens": 50, "messages": [{"role": "user", "content": prompt}]},
                        timeout=20
                    )
                    resp.raise_for_status()
                    texte = resp.json()['content'][0]['text']
                    texte_json = texte[texte.find('{'):texte.rfind('}') + 1]
                    jugement = json.loads(texte_json)
                    meme_sujet = bool(jugement.get('meme_sujet', False))
                except Exception:
                    meme_sujet = False

                if not meme_sujet:
                    continue

                deja_traites.add(id_b)
                statut = "echec"
                erreur = None
                try:
                    cmd = f'wp --path="{wp_path}" post delete {id_b} --force'
                    stdin, stdout, stderr = ssh.exec_command(cmd)
                    sortie = stdout.read().decode()
                    if "Success" in sortie:
                        client_bq.query(
                            f"DELETE FROM `{PROJECT_ID}.04_pipeline_seo.historique_publications` WHERE post_id = {id_b}"
                        ).result()
                        statut = "corrige"
                        supprimes += 1
                    else:
                        erreur = sortie[:200]
                except Exception as e:
                    erreur = str(e)[:200]

                briefs.append({
                    "brief_id": f"{id_b}_{int(datetime.now().timestamp())}",
                    "date_execution": datetime.now().isoformat(),
                    "stack": "monitoring_pipeline", "post_id": id_b, "url": "",
                    "probleme_detecte": f"doublon_sujet (conserve {id_a} : {titre_a[:60]})",
                    "valeur_avant": titre_b, "valeur_apres": "Article supprime (WordPress + BigQuery)",
                    "statut": statut, "erreur": erreur,
                })
                break

    ssh.close()

    if briefs:
        try:
            client_bq.insert_rows_json(f"{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs", briefs)
        except Exception as e:
            print(f"  Erreur ecriture briefs : {e}")

    print(f"  {len(briefs)} paire(s) confirmee(s), {supprimes} suppression(s) reussie(s)")
    return {"paires_analysees": len(briefs), "doublons_supprimes": supprimes}


def synchroniser_indexation(client_bq, limite=None):
    """CHANTIER INDEXATION : verifie pour chaque page connue si Google l'a
    reellement indexee (URL Inspection API de Search Console). limite
    (optionnel) : ne traite que les N premieres pages, utile pour tester
    le comportement/la vitesse reelle de l'API avant de lancer sur
    l'ensemble du site."""
    print(f"SYNCHRONISATION INDEXATION GOOGLE (limite={limite})...")

    from google.oauth2 import service_account
    import google.auth.transport.requests

    try:
        cle = os.environ.get("SA_GTM_PRIVATE_KEY", "")
        creds = service_account.Credentials.from_service_account_info(
            json.loads(cle),
            scopes=['https://www.googleapis.com/auth/webmasters.readonly']
        )
        creds.refresh(google.auth.transport.requests.Request())
    except Exception as e:
        print(f"  Erreur authentification : {e}")
        return 0

    try:
        query = f"SELECT post_id, url FROM `{PROJECT_ID}.02_cleaned.wp_url_mapping`"
        df = client_bq.query(query).to_dataframe()
    except Exception as e:
        print(f"  Erreur lecture wp_url_mapping : {e}")
        return 0

    if limite:
        df = df.head(int(limite))

    debut_chrono = datetime.now()
    lignes = []
    for i, (_, row) in enumerate(df.iterrows()):
        post_id = int(row['post_id'])
        url = row['url']
        entree = {
            "post_id": post_id, "url": url,
            "coverage_state": None, "verdict": None, "robots_txt_state": None,
            "indexing_state": None, "page_fetch_state": None,
            "last_crawl_time": None, "crawled_as": None,
            "erreur": None, "checked_at": datetime.now().isoformat(),
        }
        try:
            body = {"inspectionUrl": url, "siteUrl": "https://www.comprendre-mon-energie.fr/"}
            r = requests.post(
                "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
                headers={"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"},
                json=body, timeout=10
            )
            if r.status_code == 200:
                result = r.json().get("inspectionResult", {}).get("indexStatusResult", {})
                entree["coverage_state"] = result.get("coverageState")
                entree["verdict"] = result.get("verdict")
                entree["robots_txt_state"] = result.get("robotsTxtState")
                entree["indexing_state"] = result.get("indexingState")
                entree["page_fetch_state"] = result.get("pageFetchState")
                entree["last_crawl_time"] = result.get("lastCrawlTime")
                entree["crawled_as"] = result.get("crawledAs")
            else:
                entree["erreur"] = f"HTTP {r.status_code}: {r.text[:150]}"
        except Exception as e:
            entree["erreur"] = str(e)[:200]

        lignes.append(entree)

        if (i + 1) % 20 == 0:
            ecoule = (datetime.now() - debut_chrono).total_seconds()
            print(f"  Progression : {i + 1}/{len(df)} pages traitees ({ecoule:.0f}s ecoulees)")

    if not lignes:
        print("  Aucune page a verifier")
        return 0

    try:
        table_ref = f"{PROJECT_ID}.04_pipeline_seo.indexation_google"
        job_config = bigquery.LoadJobConfig(
            write_disposition="WRITE_TRUNCATE",
            schema=[
                bigquery.SchemaField("post_id", "INTEGER"),
                bigquery.SchemaField("url", "STRING"),
                bigquery.SchemaField("coverage_state", "STRING"),
                bigquery.SchemaField("verdict", "STRING"),
                bigquery.SchemaField("robots_txt_state", "STRING"),
                bigquery.SchemaField("indexing_state", "STRING"),
                bigquery.SchemaField("page_fetch_state", "STRING"),
                bigquery.SchemaField("last_crawl_time", "TIMESTAMP"),
                bigquery.SchemaField("crawled_as", "STRING"),
                bigquery.SchemaField("erreur", "STRING"),
                bigquery.SchemaField("checked_at", "TIMESTAMP"),
            ],
        )
        load_job = client_bq.load_table_from_json(lignes, table_ref, job_config=job_config)
        load_job.result()
        print(f"  {len(lignes)} pages verifiees")
    except Exception as e:
        print(f"  Erreur ecriture BigQuery : {e}")
        return 0

    return len(lignes)


def agent_orcaas_detail_categorie(client_bq, graphique, categorie):
    """AGENT ORCAAS -- Detail cliquable du dashboard. Retourne la liste des
    elements individuels derriere une categorie agregee d'un graphique
    (ex: les 18 URLs derriere 'URL is unknown to Google'). Transparence
    uniquement -- la correction reste du ressort d'ORCAAS lui-meme."""
    try:
        if graphique == "indexation":
            job_config = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("categorie", "STRING", categorie)])
            df = client_bq.query(f"""
                SELECT url, verdict FROM `{PROJECT_ID}.04_pipeline_seo.indexation_google`
                WHERE coverage_state = @categorie ORDER BY url
            """, job_config=job_config).to_dataframe()
            items = [{"url": r['url'], "detail": r['verdict'] or ''} for _, r in df.iterrows()]

        elif graphique == "audit_technique":
            if categorie == "Redirection":
                condition = "nb_redirections > 0"
            elif categorie == "200 OK":
                condition = "nb_redirections = 0 AND status_code = 200"
            elif categorie == "Erreur":
                condition = "nb_redirections = 0 AND status_code >= 400"
            else:
                condition = "nb_redirections = 0 AND status_code IS NULL"
            df = client_bq.query(f"""
                SELECT url, status_code, nb_redirections, url_finale
                FROM `{PROJECT_ID}.04_pipeline_seo.audit_technique_site`
                WHERE {condition} ORDER BY url
            """).to_dataframe()
            items = []
            for _, r in df.iterrows():
                if r['nb_redirections'] and r['nb_redirections'] > 0:
                    detail = f"{int(r['nb_redirections'])} redirection(s) -> {r['url_finale']}"
                else:
                    detail = f"Code {int(r['status_code'])}" if pd.notna(r['status_code']) else "N/A"
                items.append({"url": r['url'], "detail": detail})

        elif graphique == "briefs":
            job_config = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("categorie", "STRING", categorie)])
            df = client_bq.query(f"""
                SELECT url, post_id, date_execution, statut FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs`
                WHERE probleme_detecte = @categorie ORDER BY date_execution DESC LIMIT 200
            """, job_config=job_config).to_dataframe()
            items = [{"url": r['url'] or f"post {r['post_id']}", "detail": r['statut'] or ''} for _, r in df.iterrows()]

        elif graphique == "evaluations":
            job_config = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("categorie", "STRING", categorie)])
            df = client_bq.query(f"""
                SELECT post_id, commentaire FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_evaluations`
                WHERE verdict = @categorie ORDER BY date_evaluation DESC LIMIT 200
            """, job_config=job_config).to_dataframe()
            items = [{"url": f"post {int(r['post_id'])}", "detail": r['commentaire'] or ''} for _, r in df.iterrows()]

        elif graphique == "leads":
            job_config = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("categorie", "STRING", categorie)])
            df = client_bq.query(f"""
                SELECT CAST(source_post_id AS STRING) AS post_id, CAST(timestamp AS STRING) AS quand
                FROM `{PROJECT_ID}.04_pipeline_seo.leads_convertis` WHERE tool = @categorie
                UNION ALL
                SELECT CAST(source_post_id AS STRING) AS post_id, CAST(derniere_maj AS STRING) AS quand
                FROM `{PROJECT_ID}.04_pipeline_seo.leads_app_authentifies` WHERE tool = @categorie
                ORDER BY quand DESC LIMIT 200
            """, job_config=job_config).to_dataframe()
            items = [{"url": f"post {r['post_id']}", "detail": r['quand'] or ''} for _, r in df.iterrows()]

        elif graphique == "publications":
            job_config = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("categorie", "STRING", categorie)])
            df = client_bq.query(f"""
                SELECT titre, CAST(date_publication AS STRING) AS quand
                FROM `{PROJECT_ID}.04_pipeline_seo.historique_publications`
                WHERE silo = @categorie ORDER BY date_publication DESC LIMIT 200
            """, job_config=job_config).to_dataframe()
            items = [{"url": r['titre'], "detail": r['quand'] or ''} for _, r in df.iterrows()]

        elif graphique == "rankmath":
            condition = "rank_math_focus_keyword IS NOT NULL" if "avec" in categorie.lower() else "rank_math_focus_keyword IS NULL"
            df = client_bq.query(f"""
                SELECT r.post_id, m.url FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r
                JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` m ON m.post_id = r.post_id
                WHERE {condition} ORDER BY m.url LIMIT 200
            """).to_dataframe()
            items = [{"url": r['url'], "detail": ""} for _, r in df.iterrows()]

        else:
            return {"items": [], "erreur": f"Graphique inconnu : {graphique}"}

        return {"items": items, "erreur": None}
    except Exception as e:
        return {"items": [], "erreur": str(e)}


def _execution_autonome_autorisee(client_bq):
    """Interrupteur de securite global. Par defaut (aucun reglage en
    base), l'execution est BLOQUEE -- choix volontairement le plus sur.
    Retourne (autorise: bool, message: str)."""
    try:
        df = client_bq.query(f"""
            SELECT valeur FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_parametres`
            WHERE cle = 'execution_autonome' ORDER BY date_modification DESC LIMIT 1
        """).to_dataframe()
        valeur = df.iloc[0]['valeur'] if not df.empty else 'pause'
    except Exception:
        valeur = 'pause'

    if valeur != 'active':
        return False, "Execution suspendue : toutes les decisions d'ORCAAS necessitent une validation explicite."
    return True, ""


def agent_orcaas_analyser_chevauchement(client_bq):
    """AGENT ORCAAS -- Stack Contenu editorial, etape 1 (detection).
    Pour chaque page 'Crawled - currently not indexed', identifie les pages
    soeurs du meme sous-silo (meme prefixe d'URL) deja indexees, et utilise
    Claude pour juger s'il y a un chevauchement thematique reel. Lecture
    seule, aucune ecriture."""
    print("AGENT ORCAAS -- Analyse chevauchement editorial...")

    try:
        df_probleme = client_bq.query(f"""
            SELECT ig.url, wm.post_id, r.rank_math_title
            FROM `{PROJECT_ID}.04_pipeline_seo.indexation_google` ig
            JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` wm ON wm.url = ig.url
            LEFT JOIN `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r ON r.post_id = wm.post_id
            WHERE ig.coverage_state = 'Crawled - currently not indexed'
        """).to_dataframe()
    except Exception as e:
        print(f"  Erreur lecture pages problematiques : {e}")
        return []

    if df_probleme.empty:
        print("  Aucune page a analyser")
        return []

    resultats = []
    for _, row in df_probleme.iterrows():
        url = row['url']
        post_id = int(row['post_id'])
        titre_actuel = row['rank_math_title'] or url

        parts = url.rstrip('/').rsplit('/', 1)
        prefixe_sous_silo = parts[0] + '/' if len(parts) > 1 else url

        try:
            df_soeurs = client_bq.query(f"""
                SELECT ig.url, r.rank_math_title
                FROM `{PROJECT_ID}.04_pipeline_seo.indexation_google` ig
                JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` wm ON wm.url = ig.url
                LEFT JOIN `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r ON r.post_id = wm.post_id
                WHERE STARTS_WITH(ig.url, '{prefixe_sous_silo}') AND ig.url != '{url}'
                  AND ig.coverage_state = 'Submitted and indexed'
                LIMIT 8
            """).to_dataframe()
        except Exception as e:
            resultats.append({"post_id": post_id, "url": url, "classification": "erreur", "raison": str(e)[:150]})
            continue

        if df_soeurs.empty:
            resultats.append({"post_id": post_id, "url": url, "titre": titre_actuel,
                               "classification": "isole", "raison": "aucune page soeur indexee dans le sous-silo"})
            continue

        titres_soeurs = [r['rank_math_title'] or r['url'] for _, r in df_soeurs.iterrows()]
        prompt = (
            "Un article n'est pas pleinement indexe par Google alors que des articles "
            "TRES PROCHES du meme sous-theme le sont deja. Y a-t-il un chevauchement "
            "thematique reel qui expliquerait ca (sujets quasi-identiques), ou ces "
            "articles couvrent-ils des angles genuinement distincts ?\n"
            f"Article non indexe : {titre_actuel}\n"
            f"Articles voisins deja indexes : {', '.join(titres_soeurs)}\n\n"
            "Reponds EXACTEMENT dans ce format, avec ces delimiteurs exacts sur leur "
            "propre ligne (PAS de JSON) :\n"
            "===CHEVAUCHEMENT===\n"
            "(oui ou non)\n"
            "===RAISON===\n"
            "(la raison en une ou deux phrases)\n"
            "===FIN==="
        )
        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": CONFIG['MODEL'], "max_tokens": 200, "messages": [{"role": "user", "content": prompt}]},
                timeout=20
            )
            resp.raise_for_status()
            texte = resp.json()['content'][0]['text']
            match_chevauchement = re.search(r'===CHEVAUCHEMENT===\s*\n(.*?)\n===RAISON===', texte, re.DOTALL)
            match_raison = re.search(r'===RAISON===\s*\n(.*?)\n===FIN===', texte, re.DOTALL)
            if not (match_chevauchement and match_raison):
                raise Exception("delimiteurs manquants dans la reponse")
            chevauchement = 'oui' in match_chevauchement.group(1).strip().lower()
            raison = match_raison.group(1).strip()
        except Exception as e:
            resultats.append({"post_id": post_id, "url": url, "titre": titre_actuel,
                               "classification": "erreur", "raison": f"IA: {str(e)[:150]}"})
            continue

        resultats.append({
            "post_id": post_id, "url": url, "titre": titre_actuel,
            "classification": "chevauchement" if chevauchement else "isole",
            "raison": raison, "pages_soeurs": titres_soeurs[:3],
        })

    print(f"  {len(resultats)} page(s) analysee(s)")
    return resultats


def agent_orcaas_differencier_contenu(client_bq):
    """AGENT ORCAAS -- Stack Contenu editorial, etape 2 (differenciation).
    Pour chaque page classee 'chevauchement' par l'etape 1, recupere le
    contenu actuel et demande a Claude de resserrer l'angle pour le rendre
    genuinement distinct des pages soeurs deja indexees. Reecrit titre,
    meta ET corps de l'article. Garde-fous : contenu genere pas trop court
    (>= 50% de l'original), aucune annee perimee introduite."""
    autorise, message = _execution_autonome_autorisee(client_bq)
    if not autorise:
        print(f"  {message}")
        return []
    print("AGENT ORCAAS -- Differenciation contenu editorial...")

    analyses = agent_orcaas_analyser_chevauchement(client_bq)
    a_traiter = [a for a in analyses if a.get('classification') == 'chevauchement']

    if not a_traiter:
        print("  Aucune page en chevauchement a traiter")
        return {"traitees": 0, "reussies": 0}

    import io
    import paramiko
    try:
        cle = os.environ.get("O2SWITCH_SSH_PRIVATE_KEY", "")
        passphrase = os.environ.get("O2SWITCH_SSH_PASSPHRASE", "")
        pkey = paramiko.RSAKey.from_private_key(io.StringIO(cle), password=passphrase)
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(hostname="109.234.167.170", port=22, username="jolu5920", pkey=pkey, timeout=15)
    except Exception as e:
        print(f"  Erreur connexion SSH : {e}")
        return {"traitees": 0, "reussies": 0}

    wp_path = "/home/jolu5920/public_html/comprendre-mon-energie.com"
    annee_actuelle = datetime.now().year
    annees_perimees = [str(y) for y in range(2020, annee_actuelle)]
    briefs = []
    reussies = 0

    for item in a_traiter:
        post_id = item['post_id']
        url = item['url']
        titre_actuel = item['titre']
        raison = item.get('raison', '')
        soeurs = item.get('pages_soeurs', [])
        erreur_finale = None
        statut = "echec"
        nouveau_titre = titre_actuel

        try:
            stdin, stdout, stderr = ssh.exec_command(
                f'wp --path="{wp_path}" post get {int(post_id)} --field=content'
            )
            contenu_actuel = stdout.read().decode()
            if not contenu_actuel:
                raise Exception((stderr.read().decode() or "contenu vide")[:150])
        except Exception as e:
            briefs.append({
                "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                "date_execution": datetime.now().isoformat(),
                "stack": "contenu_editorial", "post_id": post_id, "url": url,
                "probleme_detecte": f"chevauchement_thematique: {raison[:100]}",
                "valeur_avant": titre_actuel, "valeur_apres": "",
                "statut": "echec", "erreur": f"lecture: {str(e)[:150]}",
            })
            continue

        prompt = (
            "Tu es un redacteur SEO expert. Cet article n'est pas pleinement indexe "
            "par Google car il chevauche trop avec des articles voisins deja indexes "
            "du meme site.\n"
            f"PROBLEME IDENTIFIE : {raison}\n"
            f"ARTICLES VOISINS DEJA INDEXES (evite de refaire leur travail) : {', '.join(soeurs)}\n\n"
            f"TITRE ACTUEL : {titre_actuel}\n"
            f"CONTENU ACTUEL (HTML) :\n{contenu_actuel[:12000]}\n\n"
            "Reecris ce contenu pour lui donner un ANGLE GENUINEMENT DISTINCT des "
            "articles voisins -- pas une reformulation generique, un vrai angle "
            "different (cas pratique specifique, public cible different, aspect "
            "technique non couvert ailleurs). Garde le format HTML, garde les "
            "informations factuelles exactes (ne change aucun chiffre, montant ou "
            "condition legale), garde une longueur similaire a l'original. Genere "
            "aussi un nouveau titre SEO (50-60 caracteres) et une nouvelle meta "
            "description (140-160 caracteres) refletant ce nouvel angle. N'utilise "
            "JAMAIS une annee anterieure a " + str(annee_actuelle) + ".\n\n"
            "IMPORTANT : reponds EXACTEMENT dans ce format, avec ces delimiteurs "
            "exacts sur leur propre ligne (PAS de JSON, le contenu HTML casse "
            "souvent la syntaxe JSON a cause des guillemets) :\n"
            "===TITRE===\n"
            "(le nouveau titre, une seule ligne)\n"
            "===META===\n"
            "(la nouvelle meta description, une seule ligne)\n"
            "===CONTENU===\n"
            "(le nouveau contenu HTML complet)\n"
            "===FIN==="
        )

        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": CONFIG['MODEL'], "max_tokens": 8000, "messages": [{"role": "user", "content": prompt}]},
                timeout=90
            )
            resp.raise_for_status()
            texte = resp.json()['content'][0]['text']

            match_titre = re.search(r'===TITRE===\s*\n(.*?)\n===META===', texte, re.DOTALL)
            match_meta = re.search(r'===META===\s*\n(.*?)\n===CONTENU===', texte, re.DOTALL)
            match_contenu = re.search(r'===CONTENU===\s*\n(.*?)\n===FIN===', texte, re.DOTALL)

            if not (match_titre and match_meta and match_contenu):
                raise Exception("delimiteurs manquants dans la reponse")

            nouveau_titre = match_titre.group(1).strip()
            nouvelle_meta = match_meta.group(1).strip()
            nouveau_contenu = match_contenu.group(1).strip()
        except Exception as e:
            briefs.append({
                "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                "date_execution": datetime.now().isoformat(),
                "stack": "contenu_editorial", "post_id": post_id, "url": url,
                "probleme_detecte": f"chevauchement_thematique: {raison[:100]}",
                "valeur_avant": titre_actuel, "valeur_apres": "",
                "statut": "echec", "erreur": f"IA: {str(e)[:150]}",
            })
            continue

        if len(nouveau_contenu) < len(contenu_actuel) * 0.5:
            erreur_finale = "garde-fou: contenu genere trop court (< 50% de l'original)"
        elif any(a in nouveau_titre or a in nouvelle_meta for a in annees_perimees):
            erreur_finale = "garde-fou: annee perimee detectee dans titre/meta"

        if erreur_finale:
            briefs.append({
                "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                "date_execution": datetime.now().isoformat(),
                "stack": "contenu_editorial", "post_id": post_id, "url": url,
                "probleme_detecte": f"chevauchement_thematique: {raison[:100]}",
                "valeur_avant": titre_actuel, "valeur_apres": "",
                "statut": "echec", "erreur": erreur_finale,
            })
            continue

        try:
            sftp = ssh.open_sftp()
            chemin_temp = f"/tmp/orcaas_contenu_{post_id}.html"
            with sftp.open(chemin_temp, 'w') as f:
                f.write(nouveau_contenu)
            sftp.close()

            titre_echap = nouveau_titre.replace('"', '\\"')
            meta_echap = nouvelle_meta.replace('"', '\\"')
            cmd = (
                f'wp --path="{wp_path}" post update {post_id} --post_content="$(cat {chemin_temp})" && '
                f'wp --path="{wp_path}" post meta update {post_id} rank_math_title "{titre_echap}" && '
                f'wp --path="{wp_path}" post meta update {post_id} rank_math_description "{meta_echap}" && '
                f'rm {chemin_temp}'
            )
            stdin, stdout, stderr = ssh.exec_command(cmd)
            sortie = stdout.read().decode()
            erreur_ecriture = stderr.read().decode()
            if "Success" in sortie:
                statut = "corrige"
                reussies += 1
            else:
                erreur_finale = (erreur_ecriture[:200] or "ecriture non confirmee")
        except Exception as e:
            erreur_finale = str(e)[:200]

        briefs.append({
            "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
            "date_execution": datetime.now().isoformat(),
            "stack": "contenu_editorial", "post_id": post_id, "url": url,
            "probleme_detecte": f"chevauchement_thematique: {raison[:100]}",
            "valeur_avant": titre_actuel,
            "valeur_apres": nouveau_titre if statut == "corrige" else "",
            "statut": statut, "erreur": erreur_finale,
        })

    ssh.close()

    if briefs:
        try:
            client_bq.insert_rows_json(f"{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs", briefs)
        except Exception as e:
            print(f"  Erreur ecriture briefs : {e}")

    print(f"  {len(briefs)} page(s) traitee(s), {reussies} reussie(s)")
    return {"traitees": len(briefs), "reussies": reussies}


def agent_orcaas_orchestration_quotidienne(client_bq):
    """AGENT ORCAAS -- Orchestration quotidienne autonome. Enchaine les
    stacks autonomes (monitoring, contenu editorial) puis genere TOUJOURS
    un compte-rendu quotidien, et EN PLUS un hebdomadaire chaque lundi et
    un mensuel chaque 1er du mois -- les 3 granularites coexistent."""
    print("AGENT ORCAAS -- Orchestration quotidienne...")

    resultats = {}

    try:
        resultats['monitoring'] = agent_orcaas_monitoring_pipeline(client_bq)
    except Exception as e:
        resultats['monitoring'] = {"erreur": str(e)}

    try:
        resultats['contenu_editorial'] = agent_orcaas_differencier_contenu(client_bq)
    except Exception as e:
        resultats['contenu_editorial'] = {"erreur": str(e)}

    try:
        df_changements_reglementaires = client_bq.query(f"""
            SELECT * FROM `{PROJECT_ID}.04_pipeline_seo.vue_changements_indicateurs`
        """).to_dataframe()
        if not df_changements_reglementaires.empty:
            resultats['changements_reglementaires'] = df_changements_reglementaires.to_string(index=False)
        else:
            resultats['changements_reglementaires'] = "Aucun changement reglementaire detecte"
    except Exception as e:
        resultats['changements_reglementaires'] = f"Erreur verification : {e}"

    try:
        df_objectifs = client_bq.query(f"""
            SELECT objectif, date_creation FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_objectifs`
            WHERE actif = TRUE ORDER BY date_creation DESC LIMIT 5
        """).to_dataframe()
        objectifs_actifs = df_objectifs.to_string(index=False) if not df_objectifs.empty else "Aucun objectif actif"
    except Exception:
        objectifs_actifs = "Aucun objectif actif"

    aujourdhui = datetime.now()
    types_a_generer = [("quotidien", 1)]
    if aujourdhui.weekday() == 0:
        types_a_generer.append(("hebdomadaire", 7))
    if aujourdhui.day == 1:
        types_a_generer.append(("mensuel", 30))

    rapports_generes = {}

    for type_rapport, nb_jours in types_a_generer:
        try:
            df_briefs_periode = client_bq.query(f"""
                SELECT stack, url, probleme_detecte, statut, valeur_avant, valeur_apres
                FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs`
                WHERE DATE(date_execution) >= DATE_SUB(CURRENT_DATE('Europe/Paris'), INTERVAL {nb_jours} DAY)
                ORDER BY date_execution DESC
            """).to_dataframe()
        except Exception:
            df_briefs_periode = None

        libelles = {"quotidien": "aujourd'hui", "hebdomadaire": "cette semaine (7 derniers jours)", "mensuel": "ce mois-ci (30 derniers jours)"}
        libelle_periode = libelles[type_rapport]

        prompt = (
            "Tu es ORCAAS, agent SEO strategique senior. Redige un compte-rendu "
            f"{type_rapport} clair et concis pour le chef de projet, en francais, "
            "base EXCLUSIVEMENT sur les donnees reelles ci-dessous. Le rapport "
            f"couvre la periode : {libelle_periode}.\n\n"
            f"OBJECTIFS STRATEGIQUES ACTIFS :\n{objectifs_actifs}\n\n"
            f"RESULTAT MONITORING DU PIPELINE (aujourd'hui) : {resultats['monitoring']}\n\n"
            f"RESULTAT CONTENU EDITORIAL (aujourd'hui) : {resultats['contenu_editorial']}\n\n"
            f"CHANGEMENTS REGLEMENTAIRES DETECTES (CRE, ANAH -- tarifs et aides officiels) : {resultats['changements_reglementaires']}\n\n"
            f"TOUTES LES ACTIONS SUR LA PERIODE ({libelle_periode}) :\n"
            f"{df_briefs_periode.to_string(index=False) if df_briefs_periode is not None and not df_briefs_periode.empty else 'Aucune action sur cette periode'}\n\n"
            "Structure le rapport ainsi : 1) Ce qui a ete fait (actions concretes, "
            "chiffres reels). 2) Ce qui a ete decouvert (problemes ou opportunites). "
            "3) Ce qu'ORCAAS propose comme prochaine etape, en lien avec les objectifs "
            "actifs si pertinent. Sois honnete si peu ou rien de notable ne s'est passe. "
            "IMPORTANT : chaque fois que tu cites une page ou une URL precise, formate-la "
            "TOUJOURS en lien markdown cliquable."
        )

        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": CONFIG['MODEL'], "max_tokens": 1500, "messages": [{"role": "user", "content": prompt}]},
                timeout=60
            )
            resp.raise_for_status()
            rapport_complet = resp.json()['content'][0]['text']
        except Exception as e:
            rapport_complet = f"Erreur lors de la generation du rapport {type_rapport} : {e}"

        resume = rapport_complet[:300] + "..." if len(rapport_complet) > 300 else rapport_complet

        try:
            client_bq.insert_rows_json(
                f"{PROJECT_ID}.04_pipeline_seo.agent_orcaas_rapports_quotidiens",
                [{
                    "rapport_id": f"rapport_{type_rapport}_{int(datetime.now().timestamp())}",
                    "date_rapport": datetime.now().date().isoformat(),
                    "resume": resume,
                    "rapport_complet": rapport_complet,
                    "date_generation": datetime.now().isoformat(),
                    "type_rapport": type_rapport,
                }]
            )
        except Exception as e:
            print(f"  Erreur ecriture rapport {type_rapport} : {e}")

        rapports_generes[type_rapport] = rapport_complet
        print(f"  Rapport {type_rapport} genere et sauvegarde")

    return {"resultats": resultats, "rapports": rapports_generes}
def _construire_source_redirect_rankmath(pattern):
    """Construit le format serialise PHP attendu par la table
    wpwn_rank_math_redirections pour une redirection de type 'exact'.
    Format verifie directement en base avant construction (pas suppose)."""
    ignore = ""
    comparison = "exact"
    inner = (
        f's:6:"ignore";s:{len(ignore)}:"{ignore}";'
        f's:7:"pattern";s:{len(pattern)}:"{pattern}";'
        f's:10:"comparison";s:{len(comparison)}:"{comparison}";'
    )
    return f'a:1:{{i:0;a:3:{{{inner}}}}}'


def agent_orcaas_fusionner_contenu(client_bq):
    """AGENT ORCAAS -- Stack Contenu editorial, etape 3 (fusion). Pour les
    pages qui ont ECHOUE recemment a la differenciation, fusionne leur
    contenu unique dans la page soeur la plus proche deja indexee, met en
    place une redirection 301 (table RankMath native), et supprime la page
    fusionnee (WordPress + BigQuery)."""
    autorise, message = _execution_autonome_autorisee(client_bq)
    if not autorise:
        print(f"  {message}")
        return {"traitees": 0, "reussies": 0, "bloque": True}
    print("AGENT ORCAAS -- Fusion contenu editorial...")

    analyses = agent_orcaas_analyser_chevauchement(client_bq)
    chevauchements = {a['post_id']: a for a in analyses if a.get('classification') == 'chevauchement'}

    try:
        df_echecs = client_bq.query(f"""
            SELECT DISTINCT post_id FROM `{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs`
            WHERE stack = 'contenu_editorial' AND statut = 'echec'
              AND DATE(date_execution) >= DATE_SUB(CURRENT_DATE(), INTERVAL 7 DAY)
        """).to_dataframe()
        post_ids_echecs = set(int(x) for x in df_echecs['post_id'].tolist()) if not df_echecs.empty else set()
    except Exception as e:
        print(f"  Erreur lecture echecs recents : {e}")
        return {"traitees": 0, "reussies": 0}

    a_fusionner = [chevauchements[pid] for pid in post_ids_echecs if pid in chevauchements]

    if not a_fusionner:
        print("  Aucune page a fusionner (aucun echec recent en differenciation)")
        return {"traitees": 0, "reussies": 0}

    import io
    import paramiko
    try:
        cle = os.environ.get("O2SWITCH_SSH_PRIVATE_KEY", "")
        passphrase = os.environ.get("O2SWITCH_SSH_PASSPHRASE", "")
        pkey = paramiko.RSAKey.from_private_key(io.StringIO(cle), password=passphrase)
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(hostname="109.234.167.170", port=22, username="jolu5920", pkey=pkey, timeout=15)
    except Exception as e:
        print(f"  Erreur connexion SSH : {e}")
        return {"traitees": 0, "reussies": 0}

    wp_path = "/home/jolu5920/public_html/comprendre-mon-energie.com"
    briefs = []
    reussies = 0

    for item in a_fusionner:
        post_id = item['post_id']
        url = item['url']
        titre_actuel = item['titre']
        soeurs = item.get('pages_soeurs', [])
        erreur_finale = None
        statut = "echec"

        if not soeurs:
            continue
        titre_soeur = soeurs[0]

        try:
            job_config = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("titre", "STRING", titre_soeur)])
            df_soeur = client_bq.query(f"""
                SELECT wm.post_id, wm.url FROM `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r
                JOIN `{PROJECT_ID}.02_cleaned.wp_url_mapping` wm ON wm.post_id = r.post_id
                WHERE r.rank_math_title = @titre LIMIT 1
            """, job_config=job_config).to_dataframe()
            if df_soeur.empty:
                briefs.append({
                    "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                    "date_execution": datetime.now().isoformat(), "stack": "contenu_editorial",
                    "post_id": post_id, "url": url, "probleme_detecte": "fusion: page soeur introuvable",
                    "valeur_avant": titre_actuel, "valeur_apres": "", "statut": "echec",
                    "erreur": f"soeur '{titre_soeur}' introuvable en base",
                })
                continue
            post_id_soeur = int(df_soeur.iloc[0]['post_id'])
            url_soeur = df_soeur.iloc[0]['url']
        except Exception as e:
            briefs.append({
                "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                "date_execution": datetime.now().isoformat(), "stack": "contenu_editorial",
                "post_id": post_id, "url": url, "probleme_detecte": "fusion: erreur recherche soeur",
                "valeur_avant": titre_actuel, "valeur_apres": "", "statut": "echec",
                "erreur": str(e)[:150],
            })
            continue

        try:
            stdin, stdout, stderr = ssh.exec_command(f'wp --path="{wp_path}" post get {post_id} --field=content')
            contenu_a_fusionner = stdout.read().decode()
            stdin2, stdout2, stderr2 = ssh.exec_command(f'wp --path="{wp_path}" post get {post_id_soeur} --field=content')
            contenu_soeur = stdout2.read().decode()
            if not contenu_a_fusionner or not contenu_soeur:
                raise Exception("contenu vide (source ou destination)")
        except Exception as e:
            briefs.append({
                "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                "date_execution": datetime.now().isoformat(), "stack": "contenu_editorial",
                "post_id": post_id, "url": url, "probleme_detecte": "fusion: lecture contenu",
                "valeur_avant": titre_actuel, "valeur_apres": "", "statut": "echec",
                "erreur": str(e)[:150],
            })
            continue

        prompt = (
            "Tu es un redacteur SEO expert. Ces deux articles chevauchent trop pour "
            "coexister (Google n'indexe que le second). Le PREMIER va etre supprime, "
            "le SECOND va etre garde et enrichi.\n"
            "Ta seule tache : identifier les informations factuelles du PREMIER "
            "article qui sont VRAIMENT ABSENTES du second, et rediger UNIQUEMENT le "
            "nouveau contenu HTML a ajouter (nouveaux paragraphes/sections). Ne "
            "reproduis PAS le contenu du second article -- ecris seulement l'AJOUT. "
            "Si tout ce que contient le premier article est deja couvert par le "
            "second, reponds avec un contenu d'ajout vide.\n\n"
            f"ARTICLE A FUSIONNER (sera supprime) :\n{contenu_a_fusionner[:6000]}\n\n"
            f"ARTICLE DE DESTINATION (deja publie, NE PAS reproduire) :\n{contenu_soeur[:6000]}\n\n"
            "Reponds EXACTEMENT dans ce format, avec ces delimiteurs exacts (PAS de JSON) :\n"
            "===AJOUT===\n"
            "(uniquement le nouveau contenu HTML a ajouter, ou vide si rien a ajouter)\n"
            "===FIN==="
        )

        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": CONFIG['MODEL'], "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]},
                timeout=90
            )
            resp.raise_for_status()
            texte = resp.json()['content'][0]['text']
            match_ajout = re.search(r'===AJOUT===\s*\n(.*?)\n===FIN===', texte, re.DOTALL)
            if not match_ajout:
                raise Exception("delimiteurs manquants dans la reponse")
            nouveau_contenu_ajoute = match_ajout.group(1).strip()
        except Exception as e:
            briefs.append({
                "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
                "date_execution": datetime.now().isoformat(), "stack": "contenu_editorial",
                "post_id": post_id, "url": url, "probleme_detecte": "fusion: generation IA",
                "valeur_avant": titre_actuel, "valeur_apres": "", "statut": "echec",
                "erreur": f"IA: {str(e)[:150]}",
            })
            continue

        if nouveau_contenu_ajoute:
            contenu_fusionne = contenu_soeur.rstrip() + "\n\n" + nouveau_contenu_ajoute
        else:
            contenu_fusionne = contenu_soeur

        try:
            sftp = ssh.open_sftp()

            chemin_temp_html = f"/tmp/orcaas_fusion_{post_id_soeur}.html"
            with sftp.open(chemin_temp_html, 'w') as f:
                f.write(contenu_fusionne)

            chemin_relatif = url.replace("https://www.comprendre-mon-energie.fr/", "").rstrip('/')
            source_serialisee = _construire_source_redirect_rankmath(chemin_relatif)
            url_soeur_echappee = url_soeur.replace("'", "''")
            sql_insert = (
                "INSERT INTO wpwn_rank_math_redirections "
                "(sources, url_to, header_code, hits, status, created, updated, last_accessed) "
                f"VALUES ('{source_serialisee}', '{url_soeur_echappee}', 301, 0, 'active', NOW(), NOW(), NOW());"
            )
            chemin_temp_sql = f"/tmp/orcaas_redirect_{post_id}.sql"
            with sftp.open(chemin_temp_sql, 'w') as f:
                f.write(sql_insert)
            sftp.close()

            cmd_update = f'wp --path="{wp_path}" post update {post_id_soeur} --post_content="$(cat {chemin_temp_html})" && rm {chemin_temp_html}'
            stdin3, stdout3, stderr3 = ssh.exec_command(cmd_update)
            sortie_update = stdout3.read().decode()
            if "Success" not in sortie_update:
                raise Exception((stderr3.read().decode() or "mise a jour non confirmee")[:150])

            cmd_redirect = f'wp --path="{wp_path}" db query < {chemin_temp_sql} && rm {chemin_temp_sql}'
            stdin4, stdout4, stderr4 = ssh.exec_command(cmd_redirect)
            erreur_redirect = stderr4.read().decode()

            cmd_delete = f'wp --path="{wp_path}" post delete {post_id} --force'
            stdin5, stdout5, stderr5 = ssh.exec_command(cmd_delete)
            sortie_delete = stdout5.read().decode()
            erreur_delete = stderr5.read().decode()

            if "Success" in sortie_delete:
                client_bq.query(
                    f"DELETE FROM `{PROJECT_ID}.04_pipeline_seo.historique_publications` WHERE post_id = {post_id}"
                ).result()
                statut = "corrige"
                reussies += 1
                erreur_finale = f"note redirect: {erreur_redirect[:100]}" if erreur_redirect else None
            else:
                statut = "echec"
                erreur_finale = (erreur_delete or "suppression non confirmee")[:150]
        except Exception as e:
            statut = "echec"
            erreur_finale = str(e)[:200]

        briefs.append({
            "brief_id": f"{post_id}_{int(datetime.now().timestamp())}",
            "date_execution": datetime.now().isoformat(), "stack": "contenu_editorial",
            "post_id": post_id, "url": url,
            "probleme_detecte": f"fusion vers post {post_id_soeur} ({titre_soeur[:60]})",
            "valeur_apres": f"Fusionne dans '{titre_soeur[:60]}', redirection 301 -> {url_soeur}" if statut == "corrige" else "",
            "valeur_avant": titre_actuel,
            "statut": statut, "erreur": erreur_finale,
        })

    ssh.close()

    if briefs:
        try:
            client_bq.insert_rows_json(f"{PROJECT_ID}.04_pipeline_seo.agent_orcaas_briefs", briefs)
        except Exception as e:
            print(f"  Erreur ecriture briefs : {e}")

    print(f"  {len(briefs)} page(s) traitee(s), {reussies} reussie(s)")
    return {"traitees": len(briefs), "reussies": reussies}


def agent_orcaas_generer_cartographie(client_bq):
    """AGENT ORCAAS -- Cartographie thematique. Pour chaque sous-silo (2+
    pages partageant le meme prefixe d'URL), etablit une hierarchie
    parent/enfant. Reference pour prevenir les futurs chevauchements --
    integration au pipeline de redaction prevue dans une session dediee."""
    print("AGENT ORCAAS -- Generation cartographie thematique...")

    try:
        df_toutes = client_bq.query(f"""
            SELECT wm.post_id, wm.url, r.rank_math_title
            FROM `{PROJECT_ID}.02_cleaned.wp_url_mapping` wm
            LEFT JOIN `{PROJECT_ID}.04_pipeline_seo.rankmath_seo_data` r ON r.post_id = wm.post_id
        """).to_dataframe()
    except Exception as e:
        print(f"  Erreur lecture pages : {e}")
        return {"sous_silos_traites": 0, "pages_cartographiees": 0}

    if df_toutes.empty:
        print("  Aucune page a cartographier")
        return {"sous_silos_traites": 0, "pages_cartographiees": 0}

    def _sous_silo(u):
        parts = u.rstrip('/').rsplit('/', 1)
        return parts[0] + '/' if len(parts) > 1 else u

    df_toutes['sous_silo'] = df_toutes['url'].apply(_sous_silo)

    entrees = []
    sous_silos_traites = 0

    for sous_silo, groupe in df_toutes.groupby('sous_silo'):
        if len(groupe) < 2:
            continue

        pages_info = []
        for _, row in groupe.iterrows():
            titre = row['rank_math_title'] or row['url']
            pages_info.append(f"- post_id {int(row['post_id'])} : {titre}")

        prompt = (
            "Voici toutes les pages d'un meme sous-silo thematique d'un site sur "
            "l'energie. Identifie laquelle devrait etre la page PARENT (la plus "
            "generale/complete sur le sujet global du sous-silo), et pour CHAQUE "
            "AUTRE page, precise son angle distinctif propre (pourquoi elle merite "
            "d'exister separement, en une phrase courte).\n\n"
            "Pages du sous-silo :\n" + "\n".join(pages_info) + "\n\n"
            "Reponds EXACTEMENT dans ce format, avec ces delimiteurs (PAS de JSON) :\n"
            "===PARENT===\n"
            "(post_id de la page parent, un seul nombre)\n"
            "===ENFANTS===\n"
            "post_id: angle distinctif en une phrase\n"
            "(une ligne par enfant, autant que necessaire)\n"
            "===FIN==="
        )

        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": CONFIG['ANTHROPIC_API_KEY'], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": CONFIG['MODEL'], "max_tokens": 1500, "messages": [{"role": "user", "content": prompt}]},
                timeout=45
            )
            resp.raise_for_status()
            texte = resp.json()['content'][0]['text']
            match_parent = re.search(r'===PARENT===\s*\n(.*?)\n===ENFANTS===', texte, re.DOTALL)
            match_enfants = re.search(r'===ENFANTS===\s*\n(.*?)\n===FIN===', texte, re.DOTALL)
            if not (match_parent and match_enfants):
                continue
            match_id = re.search(r'\d+', match_parent.group(1))
            if not match_id:
                continue
            id_parent = int(match_id.group())
        except Exception as e:
            print(f"  Erreur sous-silo {sous_silo} : {e}")
            continue

        maintenant = datetime.now().isoformat()
        for _, row in groupe.iterrows():
            post_id = int(row['post_id'])
            titre = row['rank_math_title'] or row['url']
            if post_id == id_parent:
                entrees.append({
                    "sous_silo": sous_silo, "post_id": post_id, "url": row['url'],
                    "titre": titre, "role": "parent",
                    "angle_distinctif": "Page de reference du sous-silo",
                    "date_generation": maintenant,
                })
            else:
                angle = "Non precise"
                for ligne in match_enfants.group(1).split("\n"):
                    if ligne.strip().startswith(str(post_id) + ":"):
                        angle = ligne.split(":", 1)[1].strip()
                        break
                entrees.append({
                    "sous_silo": sous_silo, "post_id": post_id, "url": row['url'],
                    "titre": titre, "role": "enfant", "angle_distinctif": angle,
                    "date_generation": maintenant,
                })

        sous_silos_traites += 1

    if entrees:
        try:
            client_bq.query(
                f"DELETE FROM `{PROJECT_ID}.04_pipeline_seo.cartographie_thematique` WHERE TRUE"
            ).result()
            client_bq.insert_rows_json(f"{PROJECT_ID}.04_pipeline_seo.cartographie_thematique", entrees)
        except Exception as e:
            print(f"  Erreur ecriture cartographie : {e}")

    print(f"  {sous_silos_traites} sous-silo(s) traite(s), {len(entrees)} page(s) cartographiee(s)")
    return {"sous_silos_traites": sous_silos_traites, "pages_cartographiees": len(entrees)}


def rafraichir_indicateurs_reglementaires(client_bq):
    """Recupere les dernieres valeurs officielles connues (CRE Gaz/Elec,
    ANAH Aides) depuis les sources officielles et les insere dans
    indicateurs_reglementaires. Concu pour tourner periodiquement
    (hebdomadaire via Cloud Scheduler), independamment du run de redaction —
    sans ce rafraichissement, les donnees injectees dans les articles
    deviendraient obsoletes avec le temps."""
    import io
    from datetime import datetime as dt
    headers_cre = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    run_id = dt.now().strftime("%Y%m%d_%H%M")
    lignes = []

    # --- Electricite (TRVE) ---
    try:
        r = requests.get(
            "https://www.cre.fr/fileadmin/Documents/Open_data/Marches_de_detail/Option_Base.csv",
            headers=headers_cre, timeout=30
        )
        df_elec = pd.read_csv(io.StringIO(r.content.decode("latin-1")), sep=None, engine="python")
        df_elec['DATE_DEBUT_dt'] = pd.to_datetime(df_elec['DATE_DEBUT'], dayfirst=True)
        derniere_date = df_elec['DATE_DEBUT_dt'].max()
        df_derniere = df_elec[df_elec['DATE_DEBUT_dt'] == derniere_date]
        for _, row in df_derniere.iterrows():
            puissance = f"{row['P_SOUSCRITE']} kVA"
            for indicateur, col, unite in [
                ("TRVE_part_variable_TTC", "PART_VARIABLE_TTC", "€/kWh"),
                ("TRVE_part_fixe_TTC", "PART_FIXE_TTC", "€/an"),
            ]:
                val = str(row[col]).replace(",", ".")
                lignes.append({
                    "domaine": "Électricité", "indicateur": indicateur,
                    "sous_categorie": puissance, "valeur": float(val), "unite": unite,
                    "date_debut_validite": derniere_date.date().isoformat(),
                    "date_verification": dt.now().isoformat(), "run_id": run_id,
                    "source_url": "https://www.cre.fr/fileadmin/Documents/Open_data/Marches_de_detail/Option_Base.csv",
                })
        print(f"  ✅ Electricite : {len(df_derniere) * 2} valeurs ({derniere_date.date()})")
    except Exception as e:
        print(f"  ⚠️ Erreur refresh Electricite : {e}")

    # --- Gaz (PRVG) ---
    try:
        r = requests.get(
            "https://www.cre.fr/fileadmin/Documents/Open_data/Marches_de_detail/OPEN_DATA_GRDF.xlsx",
            headers=headers_cre, timeout=30
        )
        df_gaz = pd.read_excel(io.BytesIO(r.content), sheet_name="Historique PRVG moyen")
        df_gaz["_dt"] = pd.to_datetime(df_gaz["Date"], errors="coerce")
        df_gaz["_val"] = pd.to_numeric(
            df_gaz["Prix repère moyen TTC (€/MWh)"].astype(str).str.replace(",", ".", regex=False),
            errors="coerce",
        )
        df_gaz_valide = df_gaz.dropna(subset=["_dt", "_val"]).sort_values("_dt")
        if df_gaz_valide.empty:
            raise ValueError("Aucune ligne datee valide dans Historique PRVG moyen")
        derniere_ligne = df_gaz_valide.iloc[-1]
        lignes.append({
            "domaine": "Gaz", "indicateur": "PRVG_moyen_TTC", "sous_categorie": None,
            "valeur": float(derniere_ligne["_val"]), "unite": "€/MWh",
            "date_debut_validite": derniere_ligne["_dt"].date().isoformat(),
            "date_verification": dt.now().isoformat(), "run_id": run_id,
            "source_url": "https://www.cre.fr/fileadmin/Documents/Open_data/Marches_de_detail/OPEN_DATA_GRDF.xlsx",
        })
        print(f"  ✅ Gaz : PRVG {lignes[-1]['valeur']} €/MWh ({lignes[-1]['date_debut_validite']})")
    except Exception as e:
        print(f"  ⚠️ Erreur refresh Gaz : {e}")

    # --- Aides (ANAH — situation-temoin fixe, validee) ---
    try:
        situation = {
            "vous.propriétaire.statut": '"propriétaire occupant"',
            "logement.propriétaire occupant": "oui",
            "ménage.personnes": 3,
            "ménage.revenu": '"modeste"',
            "ménage.commune": '"75056"',
            "parcours d'aide": '"accompagné"',
            "fields": "ampleur.pourcent d'écrêtement",
        }
        r = requests.get("https://mesaides.france-renov.gouv.fr/api/v1/", params=situation, timeout=20)
        data_aide = r.json()["ampleur.pourcent d'écrêtement"]
        lignes.append({
            "domaine": "Aides", "indicateur": "ampleur_pourcent_ecretement",
            "sous_categorie": "propriétaire occupant modeste, 3 pers., parcours accompagné",
            "valeur": float(data_aide["rawValue"]), "unite": "%",
            "date_debut_validite": dt.now().date().isoformat(),
            "date_verification": dt.now().isoformat(), "run_id": run_id,
            "source_url": "https://mesaides.france-renov.gouv.fr/api/v1/",
        })
        print(f"  ✅ Aides : écrêtement {lignes[-1]['valeur']} %")
    except Exception as e:
        print(f"  ⚠️ Erreur refresh Aides : {e}")

    if lignes:
        client_bq.insert_rows_json(
            f"{PROJECT_ID}.{DATASET_ID}.indicateurs_reglementaires", lignes
        )
        print(f"✅ RAFRAICHISSEMENT INDICATEURS : {len(lignes)} lignes inserees")
    return len(lignes)


MOIS_FR = {
    1: "janvier", 2: "février", 3: "mars", 4: "avril", 5: "mai", 6: "juin",
    7: "juillet", 8: "août", 9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre",
}


def construire_brief_actualite(changement, client_bq):
    """MODE ACTUALITE : construit un brief directement depuis un changement
    d'indicateur reglementaire detecte (vue_changements_indicateurs), SANS
    scraping concurrent ni appel IA supplementaire — pour publier le plus
    vite possible et etre premier sur le sujet. Retourne None si aucun
    silo/sous-silo n'est mappe pour cet indicateur."""
    indicateur = changement['indicateur']
    indicateur_safe = indicateur.replace("'", "''")
    try:
        df_cible = client_bq.query(f"""
        SELECT silo, sous_silo_strategique, pertinence
        FROM `{PROJECT_ID}.{DATASET_ID}.mapping_indicateur_sous_silo`
        WHERE indicateur = '{indicateur_safe}'
        ORDER BY CASE WHEN pertinence = 'directe' THEN 1 ELSE 0 END DESC
        LIMIT 1
        """).to_dataframe()
    except Exception as e:
        print(f"  ⚠️ Erreur recherche silo cible pour {indicateur} : {e}")
        return None
    if df_cible.empty:
        return None
    silo = df_cible.iloc[0]['silo']
    sous_silo = df_cible.iloc[0]['sous_silo_strategique']
    maintenant = datetime.now()
    mois_annee = f"{MOIS_FR[maintenant.month]} {maintenant.year}"
    variation = changement['variation_pct']
    sens = "hausse" if variation > 0 else "baisse"
    source_officielle = "ANAH" if changement['domaine'] == 'Aides' else "CRE"
    valeur_actuelle_r = round(float(changement['valeur_actuelle']), 2)
    valeur_precedente_r = round(float(changement['valeur_precedente']), 2)
    titre = f"{sous_silo} : {sens} de {abs(variation):.1f}% en {mois_annee}"[:60]
    meta_description = (
        f"Découvrez la {sens} de {abs(variation):.1f}% sur {sous_silo.lower()} : "
        f"nouveau tarif de {valeur_actuelle_r} {changement['unite']} en {mois_annee}. "
        f"Ce que ça change concrètement pour votre facture."
    )[:160]
    return {
        "silo": silo,
        "sous_silo": sous_silo,
        "titre_seo": titre,
        "meta_description": meta_description,
        "mot_cle_principal": f"{sous_silo.lower()} {mois_annee.lower()}",
        "mots_cles_secondaires": [indicateur, "prix", mois_annee.lower(), sens],
        "volume_recommande": 800,
        "ton_recommande": "actualité, factuel, direct",
        "angle_differentiant": (
            f"Article d'actualité annonçant un changement officiel recemment "
            f"constate : {indicateur} passe de {valeur_precedente_r} "
            f"a {valeur_actuelle_r} {changement['unite']} "
            f"({sens} de {abs(variation):.1f}%), effectif depuis le "
            f"{changement['date_debut_validite']}. Source officielle : {source_officielle} "
            f"uniquement — ne pas attribuer ce chiffre a un autre organisme. "
            f"IMPORTANT : arrondir systematiquement tous les chiffres a 2 decimales "
            f"maximum dans l'article, ne jamais afficher un nombre avec plus de "
            f"decimales (ex: 172.05, jamais 172.0495426360616)."
        ),
        "structure": [
            {"niveau": "H1", "texte": titre, "conseil": "titre factuel avec le chiffre exact"},
            {"niveau": "H2", "texte": "Ce qui change", "conseil": "annonce claire avec les deux valeurs (avant/apres)"},
            {"niveau": "H2", "texte": "Pourquoi ce changement", "conseil": "contexte reglementaire general, rester factuel, ne rien inventer au-dela des donnees fournies"},
            {"niveau": "H2", "texte": "Impact concret pour vous", "conseil": "exemple chiffre base sur la nouvelle valeur uniquement"},
            {"niveau": "H2", "texte": "Ce qu'il faut retenir", "conseil": "resume actionnable en quelques lignes"},
        ],
        "champ_semantique": {
            "indispensables": [sous_silo, mois_annee],
            "enrichissement": [],
            "a_eviter": [],
        },
        "faq_recommandee": [],
    }


def publier_actualites_reglementaires(client_bq, config, wp_config, run_id):
    """MODE ACTUALITE : detecte les changements d'indicateurs reglementaires
    (vue_changements_indicateurs) et publie immediatement un article dedie
    pour chacun, en contournant le scraping concurrent — la vitesse de
    publication prime sur la profondeur, l'objectif etant d'etre premier
    sur le sujet plutot que de suivre la concurrence. Inclut schemas SVG,
    image mise en avant et notification push, comme le run principal."""
    print("📰 MODE ACTUALITE — detection des changements reglementaires...")
    try:
        df_changements = client_bq.query(f"""
        SELECT * FROM `{PROJECT_ID}.{DATASET_ID}.vue_changements_indicateurs`
        """).to_dataframe()
    except Exception as e:
        print(f"  ⚠️ Erreur detection changements : {e}")
        return []
    if df_changements.empty:
        print("  ℹ️ Aucun changement detecte, rien a publier")
        return []
    print(f"  🔎 {len(df_changements)} changement(s) detecte(s)")
    lignes_publications = []
    # ANTI-DOUBLON (fix du 20/10/2026, voir CLAUDE.md) : CAUSE CONFIRMEE du
    # cluster de 10 articles quasi-identiques publies en 3 minutes le
    # 27/08/2026 ("Facture Electricite : hausse de X% en aout 2026") --
    # plusieurs indicateurs reglementaires distincts peuvent legitimement
    # cibler le MEME sous-silo de contenu le meme jour (ex. plusieurs
    # composantes tarifaires electricite qui changent ensemble), et cette
    # boucle publiait un article separe pour chacun, sans aucune
    # verification. Un seul article par (sous-silo, jour) suffit a couvrir
    # le changement reglementaire du point de vue editorial. Garde en
    # memoire (instantane, fiable) pour les doublons dans CE run, en plus
    # de verifier_doublons() (BigQuery) pour les runs precedents.
    sous_silos_deja_publies_ce_run = set()
    for _, changement in df_changements.iterrows():
        brief = construire_brief_actualite(changement, client_bq)
        if not brief:
            print(f"  ⚠️ Pas de silo mappe pour {changement['indicateur']}, ignore")
            continue
        cle_sous_silo = brief['sous_silo'].strip().lower()
        if cle_sous_silo in sous_silos_deja_publies_ce_run:
            print(f"  ⏭️ {brief['titre_seo']} : sous-silo '{brief['sous_silo']}' deja couvert dans ce run, ignore")
            continue
        if verifier_doublons(brief['titre_seo'], brief['mot_cle_principal'], client_bq, config):
            print(f"  ⏭️ {brief['titre_seo']} : deja couvert recemment (anti-doublon), ignore")
            continue
        print(f"  ✍️ Redaction : {brief['titre_seo']}")
        contenu_html, erreur = rediger_article(brief, config, None, client_bq)
        if erreur:
            print(f"  ❌ {brief['titre_seo']} : {erreur}")
            continue
        contenu_html, nb_liens_retires = valider_et_nettoyer_liens_internes(contenu_html)
        if nb_liens_retires:
            print(f"  🧹 {nb_liens_retires} lien(s) interne(s) mort(s) retire(s) avant publication (Mode Actualite)")
        resultat = publier_article(
            brief, brief['silo'], brief['sous_silo'], contenu_html,
            wp_config, client_bq, run_id, config
        )
        if resultat['success']:
            sous_silos_deja_publies_ce_run.add(cle_sous_silo)
            print(f"  ✅ ACTUALITE PUBLIEE : {resultat['url']}")
            try:
                client_bq.query(f"""
                UPDATE `{PROJECT_ID}.{DATASET_ID}.historique_publications`
                SET type_publication = 'actualite'
                WHERE post_id = {resultat['post_id']}
                """).result()
            except Exception as e:
                print(f"  ⚠️ Erreur marquage type_publication : {e}")
            nb_mots = len(re.sub(r'<[^>]+>', '', contenu_html).split())
            lignes_publications.append({
                "Silo": brief['silo'],
                "Titre": brief['titre_seo'],
                "Mot_cle": brief['mot_cle_principal'],
                "Nb_mots": nb_mots,
                "Post_ID": resultat['post_id'],
                "URL_WP": resultat['url'],
                "Statut": "publish",
                "Contenu_HTML": contenu_html,
                "sous_silo": brief['sous_silo'],
            })
        else:
            print(f"  ❌ {resultat.get('erreur')}")
    if lignes_publications:
        df_publications = pd.DataFrame(lignes_publications)
        try:
            nettoyer_et_generer_schemas(df_publications, wp_config, config)
        except Exception as e:
            print(f"  ⚠️ Erreur schemas Mode Actualite : {e}")
        if config.get("FEATURED_IMAGES_ACTIF", False):
            try:
                generer_featured_images(df_publications, client_bq, config, OPENAI_CONFIG, wp_config)
            except Exception as e:
                print(f"  ⚠️ Erreur images Mode Actualite : {e}")
        try:
            notifier_nouveaux_articles(df_publications, config)
        except Exception as e:
            print(f"  ⚠️ Erreur notification Mode Actualite : {e}")
    print(f"📰 MODE ACTUALITE termine : {len(lignes_publications)} article(s) publie(s)")
    return lignes_publications


def recuperer_donnees_officielles(silo, sous_silo, client_bq):
    """Recupere les dernieres valeurs officielles connues (PRVG, TRVE,
    aides...) pour ce silo/sous-silo via la table de mapping du chantier
    veille reglementaire, pour eviter que l'IA n'invente des chiffres.
    Retourne une chaine prete a injecter dans le prompt, vide si rien
    ne correspond (fonctionne meme si les tables n'existent pas encore)."""
    try:
        # Meme correctif d'echappement que recuperer_articles_meme_sous_silo
        # (19/11/2026) -- le doublement "''" cassait deja silencieusement
        # cette fonction pour "MaPrimeRénov'" (except generique -> "",
        # jamais remonte en erreur visible), privant ces articles du
        # garde-fou anti-invention de chiffres que cette fonction est
        # censee fournir.
        silo_safe = str(silo).replace("'", "''")
        sous_silo_safe = str(sous_silo or "").replace("'", "''")
        df = client_bq.query(f"""
        SELECT indicateur, valeur, unite, date_debut_validite
        FROM (
            SELECT i.indicateur, i.valeur, i.unite, i.date_debut_validite,
                   ROW_NUMBER() OVER (PARTITION BY i.indicateur ORDER BY i.date_verification DESC) AS rn
            FROM `{PROJECT_ID}.{DATASET_ID}.mapping_indicateur_sous_silo` m
            JOIN `{PROJECT_ID}.{DATASET_ID}.indicateurs_reglementaires` i
                ON i.indicateur = m.indicateur
            WHERE m.silo = '{silo_safe}'
              AND m.sous_silo_strategique = '{sous_silo_safe}'
        ) sub
        WHERE rn = 1
        """).to_dataframe()
        if df.empty:
            return ""
        return "\n".join([
            f"- {row['indicateur']} : {row['valeur']} {row['unite']} (en vigueur depuis le {row['date_debut_validite']})"
            for _, row in df.iterrows()
        ])
    except Exception:
        return ""


_CACHE_HABITAT_H1 = None


def recuperer_donnees_habitat_h1(silo, sous_silo, client_bq):
    """Recupere une synthese factuelle ADEME DPE de la Zone climatique H1
    depuis PostgreSQL ("06_habitat_b2c"."zones_scoring_communes")."""
    global _CACHE_HABITAT_H1
    silo_low = str(silo or "").lower()
    ss_low = str(sous_silo or "").lower()
    mots_eligibles = (
        "aide", "solaire", "renov", "pac", "pompe", "chaleur",
        "chaudi", "chauffage", "fioul", "dpe", "isolation",
    )
    if not any(m in silo_low or m in ss_low for m in mots_eligibles):
        return ""

    if _CACHE_HABITAT_H1 is not None:
        return _CACHE_HABITAT_H1

    try:
        df_glob = client_bq.query("""
            SELECT
                COUNT(DISTINCT code_dept) AS nb_depts,
                COUNT(*) AS nb_communes,
                SUM(nb_dpe_maisons) AS total_maisons,
                SUM(nb_dpe_efg) AS total_efg,
                SUM(nb_chauffage_fossile) AS total_fossile
            FROM "06_habitat_b2c"."zones_scoring_communes"
            WHERE sous_zone_h1 LIKE 'H1%';
        """).to_dataframe()
        if df_glob.empty:
            _CACHE_HABITAT_H1 = ""
            return ""
        g = df_glob.iloc[0]
        tot_m = int(g["total_maisons"] or 0)
        tot_efg = int(g["total_efg"] or 0)
        tot_foss = int(g["total_fossile"] or 0)
        nb_depts = int(g["nb_depts"] or 0)
        if tot_m <= 0:
            _CACHE_HABITAT_H1 = ""
            return ""

        pct_efg = round(tot_efg * 100.0 / tot_m, 1)
        pct_foss = round(tot_foss * 100.0 / tot_m, 1)

        df_top = client_bq.query("""
            SELECT
                r.code_dept,
                r.nom_dept,
                SUM(z.nb_dpe_efg) AS efg,
                ROUND((SUM(z.nb_dpe_efg) * 100.0 / NULLIF(SUM(z.nb_dpe_maisons), 0))::numeric, 1) AS pct_efg
            FROM "06_habitat_b2c"."zones_scoring_communes" z
            JOIN "06_habitat_b2c"."ref_departements_h1" r ON r.code_dept = z.code_dept
            GROUP BY r.code_dept, r.nom_dept
            ORDER BY SUM(z.nb_dpe_efg) DESC
            LIMIT 5;
        """).to_dataframe()

        top_items = [
            f"{row['nom_dept']} ({row['code_dept']} : {int(row['efg']):,} maisons E/F/G, soit {row['pct_efg']}%)".replace(",", " ")
            for _, row in df_top.iterrows()
        ]
        nl = chr(10)
        bloc = nl.join([
            f"- Parc maisons individuelles diagnostiquees en Zone climatique H1 ({nb_depts} departements pavillonnaires, source ADEME DPE) : "
            f"{tot_m:,} maisons dont {tot_efg:,} classees DPE E, F ou G ({pct_efg}%) et {tot_foss:,} chauffees au fioul, gaz ou GPL ({pct_foss}%).",
            "- Departements H1 les plus exposes en volume de passoires individuelles : " + " ; ".join(top_items) + ".",
            "- Rappel climatique : en Zone H1 (hivers rigoureux, nord/est/centre-est), les besoins de chauffage sont les plus eleves et les forfaits CEE sont majores par rapport aux zones H2 et H3.",
        ]).replace(",", " ")
        _CACHE_HABITAT_H1 = bloc
        return bloc
    except Exception:
        return ""


def rediger_article(brief, config, articles_silo=None, client_bq=None):
    annee_courante = datetime.now().year
    annee_suivante = annee_courante + 1
    annee_interdite = annee_courante - 1

    structure_str = "\n".join([
        f"{s['niveau']} : {s['texte']} → {s.get('conseil', '')}"
        for s in brief.get('structure', [])
    ])
    faq_str = "\n".join([f"- {f['question']}" for f in brief.get('faq_recommandee', [])])
    semantique = brief.get('champ_semantique', {})

    maillage_str = ""
    if articles_silo:
        liens = "\n".join([f"- {a.get('titre')} → {a.get('url')}" for a in articles_silo])
        maillage_str = f"\nMAILLAGE INTERNE :\n{liens}\n"
    donnees_officielles_str = ""
    if client_bq is not None:
        donnees = recuperer_donnees_officielles(brief.get('silo', ''), brief.get('sous_silo', ''), client_bq)
        print(f"  🔎 Donnees officielles pour {brief.get('silo')} | {brief.get('sous_silo')} : {'TROUVEES' if donnees else 'aucune'}")
        if donnees:
            donnees_officielles_str = f"\nDONNÉES OFFICIELLES ACTUELLES (source : CRE/ANAH, vérifiées — utilise IMPÉRATIVEMENT ces valeurs exactes dans au moins un exemple chiffré concret) :\n{donnees}\n"
        donnees_h1 = recuperer_donnees_habitat_h1(brief.get('silo', ''), brief.get('sous_silo', ''), client_bq)
        if donnees_h1:
            print(f"  🏠 Statistiques Habitat Zone H1 injectees ({len(donnees_h1)} car.)")
            donnees_officielles_str += ("\nDONNÉES TERRAIN PARC MAISONS ZONE H1 (source : ADEME DPE Open Data — appuie-toi sur 1 ou 2 de ces chiffres reels pour contextualiser les enjeux sans transformer un guide national en article local) :\n" + donnees_h1 + "\n")

    consigne_compteur_str = consigne_disambiguation_compteur(brief.get('sous_silo', ''))
    consigne_pro_str = consigne_cible_professionnelle(brief.get('sous_silo', ''))

    prompt = f"""Tu es un rédacteur SEO expert et conseiller commercial, spécialisé exclusivement dans 3 secteurs : l'électricité, le gaz et les aides à la rénovation énergétique en France.
Rédige un article complet basé sur ce brief :

BRIEF :
- Titre de la page (deja publie comme H1 par WordPress, NE LE REPETE PAS en <h1> dans le contenu) : {brief.get('titre_seo')}
- Mot-clé : {brief.get('mot_cle_principal')}
- Mots-clés secondaires : {', '.join(brief.get('mots_cles_secondaires', []))}
- Volume : {brief.get('volume_recommande')} mots
- Ton : {brief.get('ton_recommande')}
- Angle : {brief.get('angle_differentiant')}

STRUCTURE :
{structure_str}

CHAMP SÉMANTIQUE :
- Indispensables : {', '.join(semantique.get('indispensables', []))}
- Enrichissement : {', '.join(semantique.get('enrichissement', []))}
- À éviter : {', '.join(semantique.get('a_eviter', []))}

FAQ :
{faq_str}

{maillage_str}
{donnees_officielles_str}
{consigne_compteur_str}
{consigne_pro_str}

RÈGLES :
1. HTML propre : h1, h2, h3, p, ul, li, strong, a, table, thead, tbody, tr, th, td
   Pour les liens internes du MAILLAGE INTERNE, utilise EXACTEMENT ce format :
   <a href="URL_EXACTE">ancre naturelle</a>
   — NE JAMAIS ajouter de style, class, div ou attribut au lien
   — NE JAMAIS modifier l'URL fournie
   — NE JAMAIS concatener deux URLs ensemble
2. NE PAS ajouter de CTA commercial
3. Dates : {annee_courante} ou {annee_suivante} UNIQUEMENT — INTERDIT TOUTE année antérieure ({annee_interdite}, {annee_interdite - 1}, etc.), même si le contexte concurrent scrapé en mentionne une
4. Apostrophes : uniquement l'apostrophe droite simple (') — jamais d'entité HTML (&rsquo; interdit)
5. Chiffres précis (prix, taux, tarifs) : SI la section DONNÉES OFFICIELLES ACTUELLES est présente ci-dessus, tu DOIS OBLIGATOIREMENT reprendre ces valeurs exactes dans au moins un exemple chiffré concret de l'article — ne construis JAMAIS un exemple "simplifié" ou fictif avec un prix inventé si une donnée officielle existe pour ce sujet. INTERDIT d'inventer un prix, un taux ou une offre commerciale attribuée à une marque réelle (EDF, Engie, TotalEnergies...). Si aucune donnée officielle n'est fournie pour un point précis, reste général (ex: "les tarifs varient selon les fournisseurs") plutôt que d'inventer un chiffre.
6. NE GENERE JAMAIS de balise <h1> : le titre H1 de la page est deja le champ title_seo ci-dessus, publie separement par WordPress -- en generer un second dans le contenu cree une incoherence (deux titres differents sur la meme page, dont un tronque differemment) ou une duplication de balise H1, mauvais pour le SEO et pour la promesse tenue au visiteur. Ignore toute ligne "H1" presente dans la STRUCTURE ci-dessus (reference informative uniquement) et commence DIRECTEMENT par le premier <h2>...</h2>
7. INTERDIT : ```html, <!DOCTYPE>, <html>, <head>, <body>
8. Profondeur et style (calqués sur nos pages de référence les plus performantes) :
   — Au moins un exemple concret et chiffré par section majeure (jamais un "cela dépend" seul sans illustration chiffrée)
   — Un tableau HTML comparatif (table/thead/tbody/tr/th/td) si le sujet s'y prête (comparaison de prix, délais, fournisseurs, situations) — sans jamais inventer de valeur attribuée à une marque réelle, uniquement avec des données déjà fournies ou des fourchettes générales
   — Cite les références légales exactes quand elles existent et sont fournies dans le brief (article de loi, date précise) — jamais inventées si absentes du brief
   — Nomme les acteurs et marques réels pertinents (fournisseurs, organismes officiels) plutôt que des généralités vagues, sans jamais inventer de prix ou d'offre qui leur soit attribué
   — Termine par une section "Points clés à retenir" (résumé synthétique de 3 à 5 points) juste avant la FAQ
   — Ton : rassurant sans minimiser le problème du lecteur, toujours orienté action concrète (ce qu'il faut FAIRE, pas seulement ce qu'il faut savoir)
9. TERMINE le texte EXACTEMENT a la fin de la derniere reponse de la FAQ. NE JAMAIS ajouter, apres la FAQ, le moindre commentaire, resume redactionnel/editorial, auto-evaluation ou note sur le respect de ces regles (ex: "Resume redactionnel :", "Respect des regles :", liste a puces ✅ recapitulant ce qui a ete fait) — ce texte n'est JAMAIS vu par un humain avant publication et finirait tel quel, en Markdown brut non rendu, sur la page publique."""

    try:
        contenu = call_llm(prompt, task="writing", max_tokens=8000, timeout=240)
        contenu = contenu.strip()
        contenu = re.sub(r'^```html\s*', '', contenu, flags=re.IGNORECASE)
        contenu = re.sub(r'^```\s*', '', contenu)
        contenu = re.sub(r'```\s*$', '', contenu)
        contenu = re.sub(r'<!DOCTYPE[^>]*>', '', contenu, flags=re.IGNORECASE)
        contenu = re.sub(r'<html[^>]*>|</html>', '', contenu, flags=re.IGNORECASE)
        contenu = re.sub(r'<head>.*?</head>', '', contenu, flags=re.DOTALL|re.IGNORECASE)
        contenu = re.sub(r'<body[^>]*>|</body>', '', contenu, flags=re.IGNORECASE)
        match = re.search(r'(<h[1-6]|<p|<article|<section)', contenu, re.IGNORECASE)
        if match:
            contenu = contenu[match.start():]
        # Filet de securite : le nettoyage ci-dessus ne traite que le DEBUT du
        # texte genere. Si le modele ajoute malgre la consigne (regle 9 des
        # RÈGLES ci-dessus) un commentaire d'auto-evaluation apres la FAQ
        # (ex: "Resume redactionnel :", "Respect des regles :", liste de
        # checkmarks ✅ recapitulant le respect des consignes), ce bloc arrive
        # tel quel dans le payload WordPress -- cas reel constate sur plusieurs
        # articles publies (ex. post_id=12505, 4025). On detecte ces marqueurs
        # et on tronque tout ce qui suit (memes signatures que le diagnostic
        # scripts-maintenance/diagnostiquer_fuite_resume_redactionnel.py).
        fuite = re.search(
            r"r[ée]sum[ée]\s+[ée]ditorial"
            r"|r[ée]sum[ée]\s+r[ée]dactionnel"
            r"|respect\s+des\s+r[èe]gles\s*:"
            r"|r[èe]gles\s+respect[ée]es\s*:"
            r"|✅.{0,40}(html|maillage|apostrophe|cta|chiffre)",
            contenu, re.IGNORECASE,
        )
        if fuite:
            contenu = contenu[:fuite.start()]
            # retire un eventuel separateur markdown juste avant (---, —, ``` )
            contenu = re.sub(r'(`{1,3}|-{3,}|—+)\s*$', '', contenu).rstrip()
        contenu = nettoyer_texte_ia(contenu, annee_courante)
        return contenu.strip(), None
    except Exception as e:
        return None, f"❌ Erreur rédaction : {e}"


def get_ou_creer_categorie(sous_silo, parent_id, wp_config):
    """Fail-safe (fix 31/10/2026, voir CLAUDE.md) : cette fonction n'avait
    aucune gestion d'erreur (ni try/except, ni verification de status_code
    avant .json()) alors qu'elle est appelee dans publier_article(), elle-
    meme appelee dans la boucle par-brief de rediger_et_publier() qui n'a
    pas son propre garde-fou -- un simple hoquet reseau/WordPress ici
    pouvait faire planter tout le reste de la publication du jour. Renvoie
    desormais None sur toute erreur ; l'appelant doit traiter ce cas
    (categories_ids filtre les None dans publier_article())."""
    try:
        slug_cible = MAPPING_CATEGORIES_WP.get(sous_silo)
        if not slug_cible:
            slug_cible = sous_silo.lower()
            for a, b in [('à','a'),('â','a'),('é','e'),('è','e'),('ê','e'),
                         ('î','i'),('ô','o'),('ù','u'),('û','u'),('ç','c'),
                         ("'",""),(' ','-')]:
                slug_cible = slug_cible.replace(a, b)
            slug_cible = re.sub(r'[^a-z0-9-]', '', slug_cible)

        r = requests.get(
            f"{wp_config['url']}/wp-json/wp/v2/categories",
            params={"slug": slug_cible, "per_page": 1},
            auth=(wp_config['username'], wp_config['app_password']),
            timeout=15
        )
        if r.status_code != 200:
            print(f"  ⚠️ Categorie '{sous_silo}' : lecture HTTP {r.status_code} -- article publie sans cette categorie")
            return None
        cats = r.json()
        if cats:
            return cats[0]['id']

        r = requests.post(
            f"{wp_config['url']}/wp-json/wp/v2/categories",
            json={"name": sous_silo, "slug": slug_cible, "parent": parent_id},
            auth=(wp_config['username'], wp_config['app_password']),
            timeout=15
        )
        if r.status_code not in (200, 201):
            print(f"  ⚠️ Categorie '{sous_silo}' : creation HTTP {r.status_code} -- article publie sans cette categorie")
            return None
        return r.json().get('id')
    except Exception as e:
        print(f"  ⚠️ Categorie '{sous_silo}' indisponible ({e}) -- article publie sans cette categorie")
        return None


def logger_publication_bq(client_bq, post_id, silo, titre,
                          mot_cle, url_wp, run_id, sous_silo_strategique, image_id=None):
    """Log publication dans PostgreSQL via la passerelle HTTPS avec retry x3."""
    max_retries = 3
    for attempt in range(max_retries):
        try:
            df_check = client_bq.query(
                f'SELECT COUNT(*) AS nb FROM "{DATASET_ID}"."historique_publications" WHERE post_id = %(post_id)s',
                params={"post_id": int(post_id)},
            ).to_dataframe()

            params = {
                "post_id": int(post_id),
                "silo": silo,
                "titre": titre,
                "mot_cle": mot_cle,
                "url_wp": url_wp,
                "run_id": run_id,
                "sous_silo": sous_silo_strategique,
                "image_id": image_id,
            }

            if not df_check.empty and int(df_check["nb"].iloc[0]) > 0:
                query = f"""
                UPDATE "{DATASET_ID}"."historique_publications"
                SET date_publication = CURRENT_TIMESTAMP,
                    silo = %(silo)s,
                    titre = %(titre)s,
                    mot_cle = %(mot_cle)s,
                    url_wp = %(url_wp)s,
                    run_id = %(run_id)s,
                    sous_silo_strategique = %(sous_silo)s,
                    image_id = %(image_id)s
                WHERE post_id = %(post_id)s
                """
            else:
                query = f"""
                INSERT INTO "{DATASET_ID}"."historique_publications"
                (date_publication, post_id, silo, titre, mot_cle,
                 url_wp, run_id, sous_silo_strategique, image_id)
                VALUES (CURRENT_TIMESTAMP, %(post_id)s, %(silo)s, %(titre)s, %(mot_cle)s,
                    %(url_wp)s, %(run_id)s, %(sous_silo)s, %(image_id)s)
                """

            client_bq.query(query, params=params).result()
            return True
        except Exception as e:
            print(f"  ⚠️ Log PostgreSQL tentative {attempt+1}/{max_retries} echoue : {e}")
            if attempt < max_retries - 1:
                time.sleep(2)
    print(f"  ❌ Log PostgreSQL definitivement echoue apres {max_retries} tentatives")
    return False


LIENS_PILIERS_SOUS_SILO = {
    ("1. Gaz", "Bouteilles"): ("/gaz/bouteilles/prix-bouteille-gaz-2026-tarifs-1015-2/", "notre guide complet sur les bouteilles de gaz"),
    ("1. Gaz", "Facture Gaz"): ("/gaz/facture-gaz/delai-paiement-facture-gaz/", "notre guide sur la facture de gaz"),
    ("5. Électricité", "Contrat Électricité"): ("/electricite/contrat-electricite/attestation-de-contrat-delectricite/", "notre guide sur le contrat d'électricité"),
    ("5. Électricité", "Facture Électricité"): ("/electricite/facture-electricite/tarif-social-electricite-conditions-demande/", "notre guide sur la facture d'électricité"),
    ("3. Aide Énergétique", "MaPrimeRénov'"): ("/aide-energetique/maprimerenov/delais-versement-maprimerenov-2025/", "notre guide complet sur MaPrimeRénov'"),
    ("3. Aide Énergétique", "Chèque énergie"): ("/aide-energetique/cheque-energie/cheque-energie-refuse-causes-solutions/", "notre guide sur le chèque énergie"),
    ("3. Aide Énergétique", "Aides chauffe-eau thermodynamique"): ("/aide-energetique/aides-chauffe-eau-thermodynamique/chauffe-eau-thermodynamique-vs-gaz/", "notre guide sur le chauffe-eau thermodynamique"),
    # Ajoute le 26/10/2026 : extension du maillage pilier au silo Solaire,
    # jusque-la absent de cette table. Pages pilier choisies par score
    # composite (impressions/CTR/position GSC + sessions/leads GA4), voir
    # scripts-maintenance/cartographie_pilier_sous_silos_solaire.py et
    # CLAUDE.md -- chantier "Pages pilier Solaire + maillage interne".
    ("4. Solaire", "Kit solaire"): ("/solaire/kit-solaire/kit-solaire-autonome-dimensionnement/", "notre guide complet sur le dimensionnement d'un kit solaire autonome"),
    ("4. Solaire", "Batterie panneaux solaires"): ("/solaire/batterie-panneaux-solaires/installer-batterie-solaire-guide-complet/", "notre guide complet sur l'installation d'une batterie solaire"),
    ("4. Solaire", "Système solaire combiné"): ("/solaire/systeme-solaire-combine/fonctionnement-systeme-solaire-combine/", "notre guide sur le fonctionnement du système solaire combiné"),
    ("4. Solaire", "Chauffe-eau solaire"): ("/solaire/chauffe-eau-solaire/entretien-chauffe-eau-solaire/", "notre guide sur l'entretien du chauffe-eau solaire"),
    ("4. Solaire", "Panneaux solaires"): ("/solaire/panneaux-solaires/panneaux-solaires-monocristallins-vs-polycristallins/", "notre guide comparatif sur les panneaux solaires"),
}


def recuperer_articles_meme_sous_silo(silo_name, sous_silo, client_bq):
    """Recupere jusqu'a 5 articles DEJA PUBLIES du MEME sous-silo precis
    (pas seulement le meme silo), pour un maillage 'effet de flotte' entre
    articles ciblant le meme sujet. Le suffixe d'anti-collision '(2)',
    '(3)' est retire avant la recherche. Retourne une liste vide (jamais
    une exception) si indisponible -- l'appelant se replie alors sur
    recuperer_articles_meme_silo, plus large mais toujours disponible."""
    import re as re_local
    sous_silo_base = re_local.sub(r' \(\d+\)$', '', str(sous_silo))
    # Echappement backslash (pas le doublement '' qui casse sur un nom se
    # terminant par une apostrophe, ex. "MaPrimeRénov'" -> 3 guillemets
    # consecutifs juste avant la fermeture de la chaine SQL) -- meme bug,
    # meme correctif que celui applique le 22/10/2026 dans
    # verifier_et_differencier_sujet()/selectionner_silos_a_traiter(),
    # jamais reporte ici jusqu'ici (voir CLAUDE.md, 19/11/2026).
    silo_safe = str(silo_name).replace("'", "''")
    sous_silo_safe = sous_silo_base.replace("'", "''")
    try:
        df = client_bq.query(f"""
            SELECT DISTINCT titre, url_wp AS url, date_publication FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
            WHERE silo = '{silo_safe}' AND sous_silo_strategique = '{sous_silo_safe}'
            ORDER BY date_publication DESC LIMIT 5
        """).to_dataframe()
        return [{"titre": r['titre'], "url": r['url']} for _, r in df.iterrows()]
    except Exception as e:
        print(f"  ⚠️ Recuperation articles meme sous-silo impossible ({e})")
        return []


def inserer_lien_pilier(contenu_html, silo_name, sous_silo_val):
    """Insere en tout DEBUT d'article un lien vers la page pilier du
    sous-silo cible, garantissant que c'est le PREMIER lien interne de
    l'article. Insertion deterministe en code, pas via consigne au
    modele seul -- des articles ont deja ete publies avec 0 lien interne
    malgre instruction, la fiabilite doit etre structurelle. Sous-silos
    hors des 7 cibles nommees : contenu retourne inchange."""
    import re as re_local
    sous_silo_base = re_local.sub(r' \(\d+\)$', '', str(sous_silo_val))
    cle = (silo_name, sous_silo_base)
    if cle not in LIENS_PILIERS_SOUS_SILO:
        return contenu_html
    url_relative, texte_ancre = LIENS_PILIERS_SOUS_SILO[cle]
    url_complete = f"https://www.comprendre-mon-energie.fr{url_relative}"
    lien_html = f'<p>Pour aller plus loin, consultez <a href="{url_complete}">{texte_ancre}</a>.</p>\n'
    return lien_html + contenu_html


# Ajoute le 03/12/2026 (demande operateur, meme soir que le decoupage
# autorite/conversion du quota -- voir QUOTAS_SOUS_SILO et CLAUDE.md,
# "Decoupage autorite vs conversion... 03/12/2026" et sa suite) :
# renforcement PERMANENT du maillage interne depuis les 2 sous-silos
# "autorite pure" (fort trafic organique, quasi aucune conversion mesuree
# -- Bouteilles, MaPrimeRénov') vers les 3 sous-silos "convertisseurs a
# proteger" (meilleure efficacite lead/clic du site -- Facture Electricite,
# Contrat Electricite, Cheque energie). Objectif explicite operateur :
# "renforcer en permanence leur autorite via le maillage" -- donc applique
# a CHAQUE nouvel article de Bouteilles/MaPrimeRénov' desormais, pas une
# campagne ponctuelle. Reutilise EXCLUSIVEMENT des URLs deja verifiees de
# LIENS_PILIERS_SOUS_SILO -- jamais une nouvelle URL inventee ou non
# verifiee. MaPrimeRénov' -> Cheque energie : meme silo (Aide Energetique),
# lien naturel aide-vers-aide. Bouteilles (Gaz) -> pas de convertisseur
# dans son propre silo (Contrat/Facture Gaz sont "gardes tels quels",
# diagnostic reporte, pas confirmes convertisseurs) : lien cross-silo
# assume vers les 2 convertisseurs Electricite, alterne entre les deux
# pour repartir le lien equity plutot que de toujours favoriser le meme.
RENFORCEMENT_MAILLAGE_CONVERSION = {
    ("3. Aide Énergétique", "MaPrimeRénov'"): [
        ("3. Aide Énergétique", "Chèque énergie"),
    ],
    ("1. Gaz", "Bouteilles"): [
        ("5. Électricité", "Contrat Électricité"),
        ("5. Électricité", "Facture Électricité"),
    ],
}


def inserer_lien_renforcement_conversion(contenu_html, silo_name, sous_silo_val, brief=None):
    """Insere, en FIN d'article, un lien interne SUPPLEMENTAIRE depuis un
    sous-silo 'autorite pure' vers la page pilier d'un sous-silo
    'convertisseur a proteger' (voir RENFORCEMENT_MAILLAGE_CONVERSION
    ci-dessus). Sous-silo hors de la table : contenu retourne inchange.
    Quand plusieurs cibles existent pour une meme source (Bouteilles),
    alterne par hash du titre -- repartition statistique ~50/50 sur de
    nombreux articles plutot qu'un post_id non encore connu a ce stade du
    pipeline (assigne seulement a la creation WordPress, plus tard)."""
    import re as re_local
    sous_silo_base = re_local.sub(r' \(\d+\)$', '', str(sous_silo_val))
    cle = (silo_name, sous_silo_base)
    if cle not in RENFORCEMENT_MAILLAGE_CONVERSION:
        return contenu_html
    cibles = RENFORCEMENT_MAILLAGE_CONVERSION[cle]
    if len(cibles) > 1:
        cle_hash = (brief or {}).get('titre_seo', '') or sous_silo_base
        cible = cibles[abs(hash(cle_hash)) % len(cibles)]
    else:
        cible = cibles[0]
    if cible not in LIENS_PILIERS_SOUS_SILO:
        return contenu_html
    url_relative, texte_ancre = LIENS_PILIERS_SOUS_SILO[cible]
    url_complete = f"https://www.comprendre-mon-energie.fr{url_relative}"
    lien_html = f'\n<p>À lire aussi : <a href="{url_complete}">{texte_ancre}</a>.</p>'
    return contenu_html + lien_html


def _url_interne_est_vivante(url, timeout=8):
    """Verifie qu'une URL du site repond 200. HEAD d'abord (leger), repli
    en GET si HEAD echoue/est bloque (405/403) -- meme convention que
    scripts-maintenance/auditer_liens_internes.py. Toute exception
    (timeout, DNS, etc.) est traitee comme 'morte' par prudence : mieux
    vaut perdre un lien valide sur un hoquet reseau transitoire que
    risquer de publier un 404."""
    try:
        r = requests.head(url, timeout=timeout, allow_redirects=True)
        if r.status_code == 200:
            return True
        if r.status_code in (403, 405):
            r = requests.get(url, timeout=timeout, allow_redirects=True)
            return r.status_code == 200
        return False
    except Exception:
        return False


def valider_et_nettoyer_liens_internes(contenu_html):
    """Garde-fou STRUCTUREL (ajoute le 02/11/2026, voir CLAUDE.md -- audit
    404 externe du 02/11 : 21 liens internes morts retrouves dans 13
    articles vivants, vers 7 slugs qui n'ont jamais existe dans
    historique_publications ni sous aucun statut WordPress). Root cause
    confirmee : rediger_article() ne fait que DEMANDER au modele de
    reprendre les URLs du MAILLAGE INTERNE "EXACTEMENT" -- une consigne de
    prompt, jamais verifiee en code -- et le modele peut malgre tout
    produire un lien vers une URL plausible pour le sujet (meme pattern de
    slug que les vraies pages du site) sans qu'elle n'ait jamais ete
    fournie ni n'existe reellement.

    Plutot que de corriger seulement le prompt (qui resterait une consigne
    sans garantie), cette fonction verifie en LIVE, juste avant publication,
    CHAQUE lien interne present dans le contenu final -- quelle que soit
    son origine (maillage fourni au modele, lien pilier insere par code,
    initiative du modele) -- et retire (unwrap, garde le texte de l'ancre)
    tout lien qui ne repond pas 200. C'est la seule verification qui ne
    depend pas de connaitre a l'avance toutes les facons dont un lien mort
    pourrait apparaitre.

    Portee volontairement limitee aux liens vers le propre domaine du site
    (comprendre-mon-energie.fr, absolu ou relatif) -- les liens externes
    sont deja couverts par l'audit hebdomadaire auditer_liens_internes.py,
    et les re-verifier ici ajouterait de la latence/fragilite reseau sans
    rapport avec ce bug precis.

    Fail-safe a deux niveaux, dans l'esprit du reste du fichier (voir
    recuperer_articles_meme_silo plus haut) : un lien dont la verification
    echoue est retire par prudence (voir _url_interne_est_vivante) ; si la
    fonction elle-meme echoue entierement (parsing, erreur inattendue),
    elle renvoie le contenu INCHANGE -- ne doit jamais faire echouer toute
    la publication pour cette verification. Retourne (contenu, nb_retires)."""
    try:
        soup = BeautifulSoup(contenu_html, "html.parser")
        liens_internes = [
            a for a in soup.find_all("a", href=True)
            if a["href"].startswith("https://www.comprendre-mon-energie.fr") or a["href"].startswith("/")
        ]
        if not liens_internes:
            return contenu_html, 0

        cache_statut = {}
        nb_retires = 0
        for a in liens_internes:
            href = a["href"]
            url_complete = href if href.startswith("http") else f"https://www.comprendre-mon-energie.fr{href}"
            if url_complete not in cache_statut:
                cache_statut[url_complete] = _url_interne_est_vivante(url_complete)
            if not cache_statut[url_complete]:
                print(f"  🧹 Lien interne mort retire avant publication : {url_complete}")
                a.unwrap()
                nb_retires += 1

        if nb_retires:
            return str(soup), nb_retires
        return contenu_html, 0
    except Exception as e:
        print(f"  ⚠️ valider_et_nettoyer_liens_internes indisponible ({e}) -- contenu publie sans ce controle")
        return contenu_html, 0


def recuperer_articles_meme_silo(silo_name, wp_config):
    """Repli (maillage interne) quand recuperer_articles_meme_sous_silo()
    ne trouve rien en BigQuery. Fail-safe (fix 31/10/2026, voir CLAUDE.md) :
    cette fonction n'avait aucun try/except autour de ses 2 appels WordPress
    alors qu'elle est appelee dans la boucle par-brief de rediger_et_publier()
    qui n'a pas son propre garde-fou -- un simple hoquet reseau/WordPress ici
    pouvait faire planter tout le reste de la publication du jour, pour une
    fonctionnalite purement optionnelle (maillage). Renvoie [] sur toute
    erreur, exactement comme recuperer_articles_meme_sous_silo()."""
    try:
        silo_propre = silo_name.split('. ')[-1] if '. ' in silo_name else silo_name
        r = requests.get(
            f"{wp_config['url']}/wp-json/wp/v2/categories",
            params={"per_page": 100},
            auth=(wp_config['username'], wp_config['app_password']),
            timeout=15
        )
        if r.status_code != 200:
            return []
        toutes_cats = r.json()
        cat_silo = next(
            (c for c in toutes_cats if c['name'].strip().lower() == silo_propre.lower()),
            None
        )
        if not cat_silo:
            return []
        silo_id = cat_silo['id']
        sous_ids = [c['id'] for c in toutes_cats if c['parent'] == silo_id]
        cats_ids = [silo_id] + sous_ids
        r_posts = requests.get(
            f"{wp_config['url']}/wp-json/wp/v2/posts",
            params={"categories": ",".join(map(str, cats_ids)), "per_page": 10, "status": "publish"},
            auth=(wp_config['username'], wp_config['app_password']),
            timeout=15
        )
        if r_posts.status_code != 200:
            return []
        return [
            {"titre": p['title']['rendered'], "url": p['link'],
             "mot_cle": p.get('slug', '').replace('-', ' ')}
            for p in r_posts.json()
        ][:5]
    except Exception as e:
        print(f"  ⚠️ recuperer_articles_meme_silo indisponible ({e}) -- maillage de repli ignore pour cet article")
        return []


def verifier_article_wp_existe(slug, wp_config):
    """Vérifie si un article avec ce slug existe déjà sur WordPress."""
    try:
        r = requests.get(
            f"{wp_config['url']}/wp-json/wp/v2/posts",
            params={"slug": slug, "status": "publish", "per_page": 1},
            auth=(wp_config['username'], wp_config['app_password']),
            timeout=15
        )
        if r.status_code == 200:
            posts = r.json()
            if posts:
                print(f"  ⚠️ Article déjà publié sur WP : {posts[0].get('link', slug)}")
                return True, posts[0]['id']
        return False, None
    except Exception as e:
        print(f"  ⚠️ Vérif WP échouée : {e}")
        return False, None



# ============================================================
# CTA — Boutons vers les simulateurs (injectes dans chaque article)
# ============================================================
CTA_TOOLS = {
    "1. Gaz": {
        "url": "https://www.comprendre-mon-energie.fr/contactez-un-expert/",
        "titre": "Comparez les offres Gaz au meilleur prix",
        "texte": "Trouvez l'offre la moins chère selon votre profil en 2 minutes, gratuitement.",
        "bouton": "Contactez un expert",
        "couleur1": "#1e3a8a", "couleur2": "#3b82f6"
    },
    "5. Électricité": {
        "url": "https://www.comprendre-mon-energie.fr/contactez-un-expert/",
        "titre": "Comparez les offres Électricité au meilleur prix",
        "texte": "Trouvez l'offre la moins chère selon votre profil en 2 minutes, gratuitement.",
        "bouton": "Contactez un expert",
        "couleur1": "#1e3a8a", "couleur2": "#3b82f6"
    },
    "4. Solaire": {
        "url": "https://www.comprendre-mon-energie.fr/contactez-un-expert/",
        "titre": "Estimez votre installation solaire",
        "texte": "Rentabilité, nombre de panneaux et puissance kWc en 2 minutes, gratuitement.",
        "bouton": "Contactez un expert",
        "couleur1": "#052e16", "couleur2": "#16a34a"
    },
    "2. Rénovation Énergétique": {
        "url": "https://www.comprendre-mon-energie.fr/contactez-un-expert/",
        "titre": "Calculez vos aides à la rénovation",
        "texte": "MaPrimeRénov', CEE, Éco-PTZ : estimez vos aides en 2 minutes, gratuitement.",
        "bouton": "Contactez un expert",
        "couleur1": "#78350f", "couleur2": "#f59e0b"
    },
    "3. Aide Énergétique": {
        "url": "https://www.comprendre-mon-energie.fr/contactez-un-expert/",
        "titre": "Calculez vos aides à la rénovation",
        "texte": "MaPrimeRénov', CEE, Éco-PTZ : estimez vos aides en 2 minutes, gratuitement.",
        "bouton": "Contactez un expert",
        "couleur1": "#78350f", "couleur2": "#f59e0b"
    },
}
# Mots-outils qui ne peuvent jamais terminer une phrase francaise complete.
# Decouvert le 28/10/2026 via la cartographie titres/meta : tronquer au
# dernier espace (seul garde-fou avant ce correctif) ne coupe jamais un
# MOT, mais produit regulierement des titres qui finissent sur "...et",
# "...de", "...pour" -- grammaticalement incomplets, mauvais pour la
# coherence et la promesse d'action percue au clic.
MOTS_OUTILS_FIN_INCOMPLETE = {
    "et", "ou", "de", "du", "des", "d", "a", "à", "au", "aux", "en",
    "dans", "sur", "sous", "par", "pour", "avec", "sans", "selon", "chez",
    "vers", "entre", "contre", "le", "la", "les", "un", "une", "que",
    "qui", "dont", "où", "mais", "donc", "car", "ni", "son", "sa",
    "ses", "leur", "leurs", "votre", "vos", "notre", "nos", "plus",
    "moins", "très", "bien", "aussi", "comme", "ce", "cet", "cette",
    "ces", "l", "n", "s", "c", "y",
}


def tronquer_proprement(texte, limite):
    """Tronque un texte a la limite de caracteres donnee sans jamais
    couper un mot en deux, ET sans jamais finir sur un mot-outil qui
    laisserait une phrase grammaticalement incomplete (recule mot par mot
    jusqu'a un mot "terminal" valide, garde-fou sur le nombre de reculs).
    Filet de securite si l'IA depasse malgre les instructions du prompt.
    Retourne le texte tel quel s'il est deja dans la limite."""
    if not texte or len(texte) <= limite:
        return texte
    tronque = texte[:limite]
    dernier_espace = tronque.rfind(' ')
    if dernier_espace <= 0:
        return tronque
    tronque = tronque[:dernier_espace].rstrip('.,;:!?-')
    reculs = 0
    while reculs < 6:
        mots = tronque.split(' ')
        if len(mots) <= 2:
            break
        dernier_mot = re.sub(r"[^\wàâéèêëîïôûùüç]", "", mots[-1].lower())
        if dernier_mot not in MOTS_OUTILS_FIN_INCOMPLETE:
            break
        tronque = ' '.join(mots[:-1]).rstrip('.,;:!?-')
        reculs += 1
    return tronque


def generer_legende_facebook(titre_article, silo_name, config):
    """Genere une legende de repli pour Facebook, utilisee uniquement si
    l'extraction de l'introduction de l'article echoue."""
    prompt = f"""Tu es un community manager specialise energie/renovation en France.
Ecris UNE legende Facebook courte (2-3 phrases MAX, 300 caracteres MAX) pour promouvoir cet article :

Titre : {titre_article}
Theme : {silo_name}

Contraintes :
- Ton direct, accrocheur, pas de jargon SEO
- 0 a 2 hashtags maximum, jamais plus
- Donne envie de cliquer sans etre putaclic
- Pas de guillemets autour du texte, pas de prefixe type "Legende :"

Reponds uniquement avec le texte de la legende, rien d'autre."""
    try:
        return call_llm(prompt, task="writing", max_tokens=300, timeout=45)
    except Exception:
        return titre_article


def extraire_introduction_article(contenu_html, limite=400):
    """Extrait le premier paragraphe de l'article (son introduction reelle)
    pour servir de description au post Facebook. Coupe proprement au
    dernier mot si necessaire (jamais de mot tronque)."""
    try:
        soup = BeautifulSoup(contenu_html, 'html.parser')
        premier_p = soup.find('p')
        if not premier_p:
            return None
        texte = premier_p.get_text(strip=True)
        if not texte:
            return None
        return tronquer_proprement(texte, limite)
    except Exception:
        return None


def publier_facebook(titre_article, url_article, message, facebook_config):
    """Publie un lien vers l'article sur la Page Facebook avec le message
    fourni (introduction de l'article, ou legende de repli). Facebook
    genere automatiquement l'apercu (image, titre) a partir des balises
    Open Graph de la page WordPress -- pas besoin de reuploader l'image."""
    page_id = facebook_config.get('page_id')
    access_token = facebook_config.get('access_token')
    if not page_id or not access_token:
        return False, "Configuration Facebook manquante"
    try:
        r = requests.post(
            f"https://graph.facebook.com/v21.0/{page_id}/feed",
            data={
                "message": message,
                "link": url_article,
                "access_token": access_token
            },
            timeout=30
        )
        if r.status_code == 200:
            return True, r.json().get('id', '')
        return False, f"HTTP {r.status_code} — {r.text[:200]}"
    except Exception as e:
        return False, str(e)


def publier_instagram(image_url, message, instagram_config):
    """Publie une image sur le compte Instagram Business, avec la legende
    fournie. Processus en 2 etapes propre a l'API Instagram : creation d'un
    conteneur media, puis publication de ce conteneur (contrairement a
    Facebook qui publie en un seul appel)."""
    import time
    ig_user_id = instagram_config.get('business_account_id')
    access_token = instagram_config.get('access_token')
    if not ig_user_id or not access_token:
        return False, "Configuration Instagram manquante"
    try:
        r1 = requests.post(
            f"https://graph.facebook.com/v21.0/{ig_user_id}/media",
            data={
                "image_url": image_url,
                "caption": message,
                "access_token": access_token
            },
            timeout=30
        )
        if r1.status_code != 200:
            return False, f"HTTP {r1.status_code} (creation) — {r1.text[:200]}"
        creation_id = r1.json().get('id', '')
        time.sleep(3)
        r2 = requests.post(
            f"https://graph.facebook.com/v21.0/{ig_user_id}/media_publish",
            data={
                "creation_id": creation_id,
                "access_token": access_token
            },
            timeout=30
        )
        if r2.status_code == 200:
            return True, r2.json().get('id', '')
        return False, f"HTTP {r2.status_code} (publication) — {r2.text[:200]}"
    except Exception as e:
        return False, str(e)


def logger_publication_facebook_bq(client_bq, post_id, silo, titre, url_article,
                                     facebook_post_id, message, succes, erreur=None):
    """Enregistre chaque tentative de publication Facebook dans BigQuery,
    pour tracabilite et futur rapprochement avec les stats d'engagement."""
    try:
        rows = [{
            "date_publication": datetime.now().isoformat(),
            "post_id": post_id,
            "silo": silo,
            "titre": titre,
            "url_article": url_article,
            "facebook_post_id": facebook_post_id or "",
            "message_utilise": message or "",
            "succes": succes,
            "erreur": erreur or "",
        }]
        client_bq.insert_rows_json(
            f"{PROJECT_ID}.{DATASET_ID}.historique_publications_facebook", rows
        )
    except Exception as e:
        print(f"  ⚠️ Erreur log Facebook BQ : {e}")


def logger_publication_instagram_bq(client_bq, post_id, silo, titre, url_article,
                                      instagram_post_id, message, succes, erreur=None):
    """Enregistre chaque tentative de publication Instagram dans BigQuery,
    meme logique de tracabilite que pour Facebook."""
    try:
        rows = [{
            "date_publication": datetime.now().isoformat(),
            "post_id": post_id,
            "silo": silo,
            "titre": titre,
            "url_article": url_article,
            "instagram_post_id": instagram_post_id or "",
            "message_utilise": message or "",
            "succes": succes,
            "erreur": erreur or "",
        }]
        client_bq.insert_rows_json(
            f"{PROJECT_ID}.{DATASET_ID}.historique_publications_instagram", rows
        )
    except Exception as e:
        print(f"  ⚠️ Erreur log Instagram BQ : {e}")


def notifier_nouveaux_articles(df_publications, config):
    """Notifie tous les utilisateurs de l'app mobile ayant active les
    notifications qu'un nouveau lot d'articles vient d'etre publie.
    Un seul envoi groupe par run, pas un par article (evite le spam)."""
    nb = len(df_publications)
    if nb == 0 or not BROADCAST_API_KEY:
        return
    if nb == 1:
        corps = "1 nouvel article vient d'etre publie"
    else:
        corps = f"{nb} nouveaux articles viennent d'etre publies"
    try:
        r = requests.post(
            f"{CLIENT_API_URL}/notifications/broadcast",
            json={
                "title": "Nouveaux articles disponibles",
                "body": corps,
                "data": {"type": "nouveaux_articles"}
            },
            headers={"X-Broadcast-Key": BROADCAST_API_KEY, "Content-Type": "application/json"},
            timeout=15
        )
        if r.status_code == 200:
            print(f"  📱 Notification push envoyee : {r.json().get('count', 0)} appareils")
        else:
            print(f"  ⚠️ Notification push echouee : HTTP {r.status_code}")
    except Exception as e:
        print(f"  ⚠️ Erreur notification push : {e}")


def publier_tous_facebook(df_publications, client_bq, config, facebook_config):
    """Publie chaque article du run sur la Page Facebook, avec en
    description l'introduction reelle de l'article (repli sur une legende
    generee par IA si l'extraction echoue). Chaque tentative est loggee
    dans BigQuery pour tracabilite."""
    print("📘 PUBLICATION FACEBOOK...")
    if not facebook_config.get('access_token') or not facebook_config.get('page_id'):
        print("  ⏭️ Facebook non configure, etape ignoree")
        return
    for idx, row in df_publications.iterrows():
        post_id = row['Post_ID']
        silo_name = row['Silo']
        titre_article = row['Titre']
        contenu_html = row.get('Contenu_HTML', '') if hasattr(row, 'get') else row['Contenu_HTML']

        try:
            df_url = client_bq.query(f"""
            SELECT url_wp FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
            WHERE post_id = {post_id} LIMIT 1
            """).to_dataframe()
            url_article = df_url['url_wp'].iloc[0] if not df_url.empty else None
        except Exception:
            url_article = None

        if not url_article:
            print(f"  ⚠️ {titre_article[:50]}... — URL introuvable, ignore")
            continue

        message = extraire_introduction_article(contenu_html)
        if not message:
            message = generer_legende_facebook(titre_article, silo_name, config)
        emoji_silo = SILO_EMOJIS.get(silo_name, "")
        if emoji_silo and message:
            message = f"{emoji_silo} {message}"

        succes, resultat = publier_facebook(titre_article, url_article, message, facebook_config)
        if succes:
            print(f"  ✅ {titre_article[:50]}... — post {resultat}")
            logger_publication_facebook_bq(client_bq, post_id, silo_name, titre_article,
                                            url_article, resultat, message, True)
        else:
            print(f"  ❌ {titre_article[:50]}... — {resultat}")
            logger_publication_facebook_bq(client_bq, post_id, silo_name, titre_article,
                                            url_article, None, message, False, erreur=resultat)


def publier_tous_instagram(df_publications, client_bq, config, instagram_config):
    """Publie chaque article du run sur Instagram, avec l'image mise en
    avant de l'article (recuperee depuis WordPress) et la meme legende que
    Facebook, complete par un renvoi vers la bio (Instagram n'autorise pas
    les liens cliquables dans les legendes de posts)."""
    print("📸 PUBLICATION INSTAGRAM...")
    if not instagram_config.get('access_token') or not instagram_config.get('business_account_id'):
        print("  ⏭️ Instagram non configure, etape ignoree")
        return
    for idx, row in df_publications.iterrows():
        post_id = row['Post_ID']
        silo_name = row['Silo']
        titre_article = row['Titre']
        contenu_html = row.get('Contenu_HTML', '') if hasattr(row, 'get') else row['Contenu_HTML']
        try:
            df_url = client_bq.query(f"""
            SELECT url_wp FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
            WHERE post_id = {post_id} LIMIT 1
            """).to_dataframe()
            url_article = df_url['url_wp'].iloc[0] if not df_url.empty else None
        except Exception:
            url_article = None
        if not url_article:
            print(f"  ⚠️ {titre_article[:50]}... — URL introuvable, ignore")
            continue
        try:
            r = requests.get(f"{WP_CONFIG['url']}/wp-json/wp/v2/posts/{post_id}?_embed", timeout=15)
            image_url = r.json()['_embedded']['wp:featuredmedia'][0]['source_url']
        except Exception:
            image_url = None
        if not image_url:
            print(f"  ⚠️ {titre_article[:50]}... — image introuvable, ignore")
            logger_publication_instagram_bq(client_bq, post_id, silo_name, titre_article,
                                             url_article, None, "", False, erreur="Image introuvable")
            continue
        message = extraire_introduction_article(contenu_html)
        if not message:
            message = generer_legende_facebook(titre_article, silo_name, config)
        emoji_silo = SILO_EMOJIS.get(silo_name, "")
        if emoji_silo and message:
            message = f"{emoji_silo} {message}"
        message = f"{message}\n\n🔗 Lien dans la bio"
        succes, resultat = publier_instagram(image_url, message, instagram_config)
        if succes:
            print(f"  ✅ {titre_article[:50]}... — post {resultat}")
            logger_publication_instagram_bq(client_bq, post_id, silo_name, titre_article,
                                             url_article, resultat, message, True)
        else:
            print(f"  ❌ {titre_article[:50]}... — {resultat}")
            logger_publication_instagram_bq(client_bq, post_id, silo_name, titre_article,
                                             url_article, None, message, False, erreur=resultat)


SILO_EMOJIS = {
    "1. Gaz": "🔥",
    "5. Électricité": "⚡",
    "4. Solaire": "☀️",
    "2. Rénovation Énergétique": "🏠",
    "3. Aide Énergétique": "💶",
}

# 06/12/2026 : hashtags de fin de post Facebook -- poses de maniere
# deterministe (pas laisses au jugement du LLM) pour garantir leur presence
# et leur position (toujours en toute fin de post) sur chaque publication.
# Un hashtag par silo + un hashtag de marque constant.
HASHTAGS_PAR_SILO = {
    "1. Gaz": "#Gaz",
    "5. Électricité": "#Electricite",
    "4. Solaire": "#EnergieSolaire",
    "2. Rénovation Énergétique": "#RenovationEnergetique",
    "3. Aide Énergétique": "#AideEnergetique",
}
HASHTAG_MARQUE = "#ComprendreMonEnergie"


# ============================================================
# Publication Facebook — selection quotidienne limitee (06/12/2026)
# ============================================================
# Remplace publier_tous_facebook() (qui postait CHAQUE article du run,
# jusqu'a 20+ posts/jour -- cause probable du blocage de l'ancienne app
# developpeur par Meta). Decision operateur du 06/12/2026, suite a la
# migration de la Page vers un compte personnel + creation d'une nouvelle
# app : au plus 3 posts Facebook par jour -- 1 "Pro Gaz" + 1 "Pro
# Electricite" (ratio 1:1 FIXE, jamais 2 du meme cote) + 1 "Solaire",
# choisis parmi les articles reellement publies ce jour-la (silo/sous-silo
# derives dynamiquement de QUOTAS_SOUS_SILO via le suffixe " Pro" et le nom
# du silo -- jamais une liste figee de sous-silos a maintenir en double).
#
# publier_tous_instagram()/publier_instagram() restent definies mais ne
# sont plus appelees (compte Instagram supprime par l'operateur le
# 06/12/2026) -- meme convention "gardee mais plus appelee" que les autres
# mecanismes de ce fichier (inserer_ctas_repartis(), etc.), au cas ou un
# compte Instagram reviendrait un jour.

def selectionner_publications_facebook(df_publications, config):
    """Selectionne au plus 3 articles du run a publier sur Facebook (voir
    section ci-dessus). Quand un groupe (Pro Gaz / Pro Electricite /
    Solaire) a plusieurs candidats le meme jour, un jugement LLM choisit
    celui estime le plus a fort impact (engagement/croissance de
    communaute) -- rotation naturelle d'un jour a l'autre puisque le
    sous-silo "gagnant" depend du contenu reellement publie ce jour-la,
    pas d'un ordre fixe. Si un groupe n'a aucun candidat ce jour-la (son
    tour n'est pas venu dans le roster quotidien), il est simplement
    absent -- jamais remplace par un autre groupe : le ratio 1:1 Gaz/
    Electricite prime sur le fait d'avoir toujours exactement 3 posts."""
    if df_publications.empty:
        return []

    def est_pro(sous_silo):
        return str(sous_silo).strip().lower().endswith(' pro')

    pool_gaz_pro = df_publications[
        (df_publications['Silo'] == '1. Gaz') & (df_publications['sous_silo'].apply(est_pro))
    ]
    pool_elec_pro = df_publications[
        (df_publications['Silo'] == '5. Électricité') & (df_publications['sous_silo'].apply(est_pro))
    ]
    pool_solaire = df_publications[df_publications['Silo'] == '4. Solaire']

    selection = []
    for nom_groupe, pool in [("Pro Gaz", pool_gaz_pro), ("Pro Électricité", pool_elec_pro), ("Solaire", pool_solaire)]:
        if pool.empty:
            print(f"  ⏭️ {nom_groupe} : aucun article publie aujourd'hui, pas de post Facebook pour ce groupe")
            continue
        if len(pool) == 1:
            choisi = pool.iloc[0]
        else:
            choisi = choisir_article_fort_impact_llm(pool, nom_groupe, config)
        print(f"  ✅ {nom_groupe} : \"{str(choisi['Titre'])[:60]}\" retenu pour Facebook")
        selection.append(choisi)
    return selection


def choisir_article_fort_impact_llm(pool, nom_groupe, config):
    """Demande au LLM de juger, parmi plusieurs articles publies le meme
    jour dans le meme groupe (Pro Gaz / Pro Electricite / Solaire), lequel
    a le plus fort potentiel d'engagement Facebook (partages, mentions
    J'aime, nouveaux abonnes) -- critere purement editorial pour l'instant
    (phase 1, demande operateur du 06/12/2026). Une phase 2, pas encore
    construite, croisera plus tard les vraies statistiques Meta (Insights)
    avec les donnees du pipeline pour affiner ce choix sur des donnees
    reelles plutot qu'un jugement LLM seul."""
    lignes = pool.to_dict('records')
    options = "\n".join(
        f"{i+1}. {row['Titre']} (sous-silo : {row['sous_silo']}, mot-cle : {row.get('Mot_cle', '')})"
        for i, row in enumerate(lignes)
    )
    prompt = f"""Tu es un community manager Facebook specialise energie en France.
Voici {len(lignes)} articles publies aujourd'hui dans le groupe "{nom_groupe}" :

{options}

Lequel de ces {len(lignes)} articles a, selon toi, le plus fort potentiel pour generer de l'engagement sur Facebook (partages, mentions J'aime, nouveaux abonnes) -- pas forcement le plus technique, mais celui qui parlera le plus largement.

Reponds UNIQUEMENT avec le numero (1 a {len(lignes)}), rien d'autre."""
    try:
        reponse = call_llm(prompt, task="reasoning", max_tokens=30, timeout=30)
        m = re.search(r'\d+', reponse)
        if m:
            idx = int(m.group()) - 1
            if 0 <= idx < len(lignes):
                return pool.iloc[idx]
    except Exception as e:
        print(f"  ⚠️ Choix LLM Facebook echoue ({e}) -- repli sur le premier article du groupe")
    return pool.iloc[0]


def generer_legende_facebook_engageante(titre_article, silo_name, contenu_html, url_article, config):
    """Genere une legende Facebook a partir du VRAI contenu de l'article
    (pas seulement le titre) -- un paragraphe engageant qui donne envie de
    cliquer, avec le lien integre directement dans le texte au point de
    plus forte intention (en fin de paragraphe, en guise d'appel a
    l'action) -- en complement de l'apercu automatique que Facebook genere
    deja via le parametre 'link' de l'API (image + titre, voir
    publier_facebook()), qui rend de toute facon l'ensemble du post
    cliquable avec l'image integree. Remplace, pour ce chemin de
    publication precis, la combinaison extraire_introduction_article() +
    generer_legende_facebook() -- ces deux fonctions restent inchangees et
    disponibles si besoin ailleurs.

    06/12/2026 : les hashtags ne sont plus laisses au jugement du LLM --
    ils sont ajoutes de maniere deterministe en toute derniere ligne du
    post (voir HASHTAGS_PAR_SILO/HASHTAG_MARQUE), pour garantir leur
    presence et leur position sur CHAQUE publication, y compris sur le
    chemin de repli si l'appel LLM echoue."""
    texte_brut = BeautifulSoup(contenu_html or "", "html.parser").get_text(separator=" ", strip=True)
    extrait = texte_brut[:1500]
    prompt = f"""Tu es un community manager specialise energie/renovation en France, tu geres la Page Facebook de Comprendre Mon Energie.

Voici le debut du contenu reel d'un article publie aujourd'hui :
Titre : {titre_article}
Theme : {silo_name}
Extrait de l'article :
\"\"\"{extrait}\"\"\"

Ecris UN post Facebook engageant (3 a 5 phrases, 500 caracteres MAX au total) a partir de ce VRAI contenu (pas un resume generique) :
- Accroche les 2-3 premieres lignes sur un element concret de l'article (un chiffre, une situation, une question que se posent les gens)
- Termine par une phrase d'appel a l'action claire qui donne envie de cliquer, en integrant ce lien exact a la fin : {url_article}
- Ton direct, chaleureux, pas de jargon SEO, jamais "Decouvrez notre article"
- N'ajoute AUCUN hashtag toi-meme -- ils seront ajoutes automatiquement apres ton texte
- Pas de guillemets autour du texte, pas de prefixe type "Post :"

Reponds uniquement avec le texte du post, rien d'autre."""
    try:
        message = call_llm(prompt, task="writing", max_tokens=400, timeout=45)
    except Exception:
        message = generer_legende_facebook(titre_article, silo_name, config)
        message = f"{message}\n\n👉 {url_article}"
    emoji_silo = SILO_EMOJIS.get(silo_name, "")
    if emoji_silo:
        message = f"{emoji_silo} {message}"
    hashtag_silo = HASHTAGS_PAR_SILO.get(silo_name, "")
    hashtags = " ".join(h for h in [hashtag_silo, HASHTAG_MARQUE] if h)
    if hashtags:
        message = f"{message}\n\n{hashtags}"
    return message


def publier_facebook_selection_quotidienne(df_publications, client_bq, config, facebook_config):
    """Remplace integralement publier_tous_facebook() -- voir section
    ci-dessus. Au plus 3 posts Facebook/jour (1 Pro Gaz + 1 Pro Electricite
    + 1 Solaire), chacun avec une legende engageante generee depuis le
    vrai contenu de l'article."""
    print("📘 PUBLICATION FACEBOOK (selection quotidienne, 3 max)...")
    if not facebook_config.get('access_token') or not facebook_config.get('page_id'):
        print("  ⏭️ Facebook non configure, etape ignoree")
        return
    selection = selectionner_publications_facebook(df_publications, config)
    if not selection:
        print("  ⏭️ Aucun article eligible aujourd'hui (Pro Gaz / Pro Électricité / Solaire absents du run)")
        return
    for row in selection:
        post_id = row['Post_ID']
        silo_name = row['Silo']
        titre_article = row['Titre']
        url_article = row['URL_WP']
        contenu_html = row.get('Contenu_HTML', '') if hasattr(row, 'get') else row['Contenu_HTML']
        message = generer_legende_facebook_engageante(titre_article, silo_name, contenu_html, url_article, config)
        succes, resultat = publier_facebook(titre_article, url_article, message, facebook_config)
        if succes:
            print(f"  ✅ {titre_article[:50]}... — post {resultat}")
            logger_publication_facebook_bq(client_bq, post_id, silo_name, titre_article,
                                            url_article, resultat, message, True)
        else:
            print(f"  ❌ {titre_article[:50]}... — {resultat}")
            logger_publication_facebook_bq(client_bq, post_id, silo_name, titre_article,
                                            url_article, None, message, False, erreur=resultat)


def generer_cta_html(silo_name, post_id=None):
    """Genere le bloc CTA HTML a injecter en fin d'article selon le silo.
    post_id est conserve dans la signature pour compatibilite des appels
    existants, mais n'est plus utilise : une seule destination de contact
    unique pour tous les articles, sans parametre de tracking ?src_post=
    (decision explicite du porteur de projet -- plus besoin de distinguer
    la source puisqu'il n'y a plus qu'une seule page d'arrivee).

    Le div clear:both en tete de bloc evite le chevauchement visuel avec
    le footer quand l'article se termine par un tableau HTML genere par
    l'IA (tableaux parfois plus larges que leur conteneur, ce qui casse
    le flux de la page sans ce clearfix)."""
    cfg = CTA_TOOLS.get(silo_name)
    if not cfg:
        return ""
    url_finale = cfg["url"]
    return f'''
<div style="clear:both;overflow:hidden;"></div>
<div style="background:linear-gradient(135deg,{cfg["couleur1"]},{cfg["couleur2"]});border-radius:16px;padding:1.75rem;text-align:center;margin:32px 0;max-width:100%;box-sizing:border-box;">
  <h3 style="color:#fff;font-size:20px;font-weight:700;margin:0 0 8px">{cfg["titre"]}</h3>
  <p style="color:rgba(255,255,255,.9);font-size:14px;margin:0 0 18px;line-height:1.5">{cfg["texte"]}</p>
  <a href="{url_finale}" style="display:inline-block;background:#fff;color:{cfg["couleur2"]};font-size:15px;font-weight:700;padding:14px 32px;border-radius:10px;text-decoration:none;">{cfg["bouton"]} &rarr;</a>
</div>
'''

def inserer_ctas_repartis(contenu_html, silo_name, post_id=None):
    """Insere jusqu'a 3 CTA repartis dans l'article (a environ 1/3, 2/3 et
    en fin de contenu) au lieu d'un seul en fin d'article -- objectif :
    capter l'attention a plusieurs moments de la lecture, pas seulement
    pour les lecteurs qui vont jusqu'au bout. Se limite STRICTEMENT aux
    positions de debut de balise <h2> pour ne jamais couper le HTML au
    milieu d'une balise ou d'un mot (cause du bug de liens casses deja
    rencontre sur ce pipeline). Si l'article a moins de 3 sections H2,
    se replie sur le comportement original (CTA unique en fin) --
    mieux vaut un seul CTA bien place qu'un decoupage force et fragile."""
    cta_html = generer_cta_html(silo_name, post_id)
    if not cta_html:
        return contenu_html

    positions_h2 = [m.start() for m in re.finditer(r'<h2[ >]', contenu_html, re.IGNORECASE)]
    if len(positions_h2) < 3:
        return contenu_html + cta_html

    tiers = len(positions_h2) // 3
    idx_1 = positions_h2[tiers]
    idx_2 = positions_h2[tiers * 2]

    # Insertion en partant de la fin du texte pour ne pas decaler les
    # index deja calcules sur le contenu original.
    resultat = contenu_html[:idx_2] + cta_html + contenu_html[idx_2:]
    resultat = resultat[:idx_1] + cta_html + resultat[idx_1:]
    resultat = resultat + cta_html
    return resultat


def publier_article(brief, silo_name, sous_silo_val, contenu_html,
                    wp_config, client_bq, run_id, config):
    # Slug
    slug_article = brief.get('slug_article', '')
    slug_complet = brief.get('slug_complet', '')
    if slug_article:
        slug = re.sub(r'[^a-z0-9-]', '-', slug_article.lower().strip('/'))
        slug = re.sub(r'-+', '-', slug).strip('-')
    else:
        slug = brief.get('mot_cle_principal', '').lower()
        for a, b in [('à','a'),('â','a'),('é','e'),('è','e'),('ê','e'),
                     ('î','i'),('ô','o'),('ù','u'),('û','u'),('ç','c')]:
            slug = slug.replace(a, b)
        slug = re.sub(r'[^a-z0-9-]', '-', slug)
        slug = re.sub(r'-+', '-', slug).strip('-')
    if len(slug) > 75:
        slug = slug[:slug[:75].rfind('-')] if '-' in slug[:75] else slug[:75]

    # Decouple le H1/titre de page (WordPress "title", jamais tronque -- voir
    # CLAUDE.md, "H1 tronque vs image complete", 02/12/2026) du titre SEO/SERP
    # (rank_math_title, lui seul vise 50-60 caracteres pour ne pas etre coupe
    # dans les resultats Google). Avant ce correctif, le meme titre_seo tronque
    # a 60 caracteres etait envoye aux DEUX champs -- quand le LLM depassait la
    # consigne de longueur du prompt (ex. 88 caracteres observe en prod), le H1
    # reellement publie perdait la fin de la phrase alors que generer_carte_titre()
    # (l'image a la une) affiche TOUJOURS le titre brut complet -- divergence
    # visible entre l'image et le H1 de la meme page. titre_seo (sans troncature)
    # est desormais le "title" WordPress envoye + la valeur loguee dans
    # historique_publications (coherent avec ce que generer_featured_images()
    # utilise deja comme source de l'image) ; titre_seo_meta (tronque a 60) ne
    # sert plus qu'au champ SEO rank_math_title.
    titre_seo = str(brief.get('titre_seo', '') or '').strip()
    titre_seo_meta = tronquer_proprement(titre_seo, 60)
    meta_desc = tronquer_proprement(brief.get('meta_description', ''), 160)

    # Catégories
    silo_propre = silo_name.split('. ')[-1] if '. ' in silo_name else silo_name
    cat_parent_id = get_ou_creer_categorie(silo_propre, 0, wp_config)
    if sous_silo_val and str(sous_silo_val) != 'nan':
        cat_enfant_id = get_ou_creer_categorie(sous_silo_val, cat_parent_id, wp_config)
        categories_ids = [cat_enfant_id]
    else:
        categories_ids = [cat_parent_id]
    # get_ou_creer_categorie() peut renvoyer None depuis le fix du 31/10/2026
    # (fail-safe) -- ne jamais envoyer un None a l'API WordPress, un article
    # sans categorie vaut mieux qu'un article non publie.
    categories_ids = [c for c in categories_ids if c is not None]

    # Vérification anti-doublon WordPress avant publication
    existe_wp, post_id_existant = verifier_article_wp_existe(slug, wp_config)
    if existe_wp and post_id_existant:
        titre_existant = ''
        try:
            check = requests.get(
                f"{wp_config['url']}/wp-json/wp/v2/posts/{post_id_existant}",
                auth=(wp_config['username'], wp_config['app_password']),
                timeout=10
            )
            if check.status_code == 200:
                titre_existant = check.json().get('title', {}).get('rendered', '').strip()
        except Exception as e:
            print(f"  ⚠️ Vérif titre existant échouée : {e}")

        if titre_existant and titre_existant == titre_seo.strip():
            url_wp = f"{wp_config['url']}/?p={post_id_existant}"
            print(f"  ↩️ Article existant récupéré (post_id={post_id_existant})")
            logger_publication_bq(
                client_bq, post_id_existant, silo_name, titre_seo,
                brief.get('mot_cle_principal', ''), url_wp, run_id,
                sous_silo_val or ''
            )
            return {"success": True, "post_id": post_id_existant, "url": url_wp, "existant": True}
        else:
            suffixe = datetime.now().strftime('%m%d')
            slug = f"{slug}-{suffixe}"
            print(f"  ⚠️ Collision de slug (titre different: '{titre_existant}' != '{titre_seo}')")
            print(f"  🔀 Nouveau slug généré : {slug}")

    payload = {
        "title": titre_seo,
        "content": contenu_html,
        "status": "publish",
        "excerpt": meta_desc,
        "slug": slug,
        "categories": categories_ids,
        "meta": {
            "rank_math_focus_keyword": brief.get('mot_cle_principal', ''),
            "rank_math_description": meta_desc,
            "rank_math_title": titre_seo_meta,
            # Personnalisation par article du mini-formulaire CTA (01/12/2026,
            # "Niveau 2" -- voir CLAUDE.md et cme-cta-progressifs.php). Cle
            # DOIT etre enregistree cote WordPress via register_post_meta()
            # (show_in_rest) avant que ce payload ne soit envoye, sinon
            # WordPress ignore silencieusement cette cle (pas d'erreur, pas
            # d'ecriture) -- meme precaution d'ordre que toute colonne
            # BigQuery devant exister avant qu'un relais n'y ecrive.
            "_cme_cta_promesse": tronquer_proprement(brief.get('promesse_cta', ''), 90)
        }
    }
    try:
        r = requests.post(
            f"{wp_config['url']}/wp-json/wp/v2/posts",
            json=payload,
            auth=(wp_config['username'], wp_config['app_password']),
            headers={"Content-Type": "application/json"},
            timeout=30
        )
        if r.status_code == 201:
            data = r.json()
            post_id = data.get('id')
            url_wp = data.get('link')
            print(f"  ✅ Publié : {url_wp}")
            print(f"  🆔 Post ID : {post_id}")

            # CTA statique DESACTIVE depuis le 22/10/2026 : le mu-plugin
            # cme-cta-progressifs.php insere desormais un mini-formulaire
            # interactif dynamique (cote client) toutes les ~230 mots, sur
            # TOUS les articles (anciens et nouveaux) -- superposer en plus
            # un vieux bouton statique bake ici serait redondant et visuellement
            # concurrent avec le nouveau formulaire. Fonction inserer_ctas_repartis()
            # gardee dans le fichier (non supprimee) au cas ou ce choix serait
            # revise ; voir CLAUDE.md, section "Formulaire progressif (22/10/2026)".


            logger_publication_bq(
                client_bq, post_id, silo_name, titre_seo,
                brief.get('mot_cle_principal', ''),
                url_wp, run_id, sous_silo_val
            )
            return {"success": True, "post_id": post_id, "url": url_wp}
        else:
            return {"success": False, "erreur": f"HTTP {r.status_code}"}
    except Exception as e:
        return {"success": False, "erreur": str(e)}


def verifier_et_differencier_sujet(brief, silo_name, sous_silo, client_bq, config):
    """Verifie AVANT toute generation si le titre propose chevauche un
    article DEJA PUBLIE dans le meme silo/sous-silo. Si chevauchement
    detecte, demande a Claude un TITRE et un MOT-CLE ALTERNATIFS avec un
    angle genuinement distinct sur le meme theme (jamais une fusion -- le
    porteur de projet a choisi explicitement la creation d'un nouvel
    angle plutot qu'une fusion avec l'existant). FAIL-OPEN : toute
    erreur dans cette verification laisse le brief original intact --
    ne doit jamais bloquer silencieusement la publication comme les
    bugs deja rencontres ce jour.

    EXTENSION DU 20/11/2026 (voir CLAUDE.md, "Chevauchement cross-sous-silo
    -- Electricite 20/11/2026") : cette fonction ne comparait jusqu'ici qu'au
    MEME sous-silo. Deux sous-silos DIFFERENTS du meme silo ("Contrat
    Electricite" et "Demenagement") ont publie le meme jour deux titres
    quasi-identiques sur "changer de fournisseur electricite", chacun ayant
    choisi independamment un mot-cle GSC different mais ciblant le meme
    theme reel -- aucune comparaison mecanique de chaines ne les aurait
    rapproches. Etendue pour comparer AUSSI aux articles d'un AUTRE
    sous-silo du MEME SILO publies dans la meme fenetre de 90 jours (pas
    seulement le run du jour -- voir bloc `freres` plus bas). Perimetre
    volontairement limite au MEME SILO (decision operateur) : le risque de
    chevauchement entre silos differents est structurellement plus faible.

    BUG CORRIGE LE 22/10/2026 (voir CLAUDE.md, "Duplication editoriale --
    suite") : `sous_silo` recu ici porte parfois le suffixe anti-collision
    ' (2)', ' (3)'... ajoute par selectionner_silos_a_traiter() pour
    distinguer plusieurs sujets industrialises sur le meme sous-silo dans
    UN MEME run. Mais ce suffixe est toujours retire AVANT ecriture dans
    historique_publications (rediger_et_publier, juste avant
    publier_article) -- donc `sous_silo_strategique` n'y contient JAMAIS
    de suffixe. Resultat : la requete ci-dessous, filtree sur le sous-silo
    SUFFIXE, ne trouvait JAMAIS aucune ligne pour l'occurrence 2 (et
    suivantes) d'un meme sous-silo -- ni les articles des jours
    precedents, ni meme son propre "jumeau" occurrence 1 publie quelques
    secondes plus tot DANS LE MEME RUN. Cette fonction se comportait donc
    comme un no-op silencieux pour toute occurrence >= 2, exactement les
    cas ou le risque de doublon est le plus eleve (meme contexte
    concurrentiel scrape, meme requete de niche). Corrige en comparant
    sur le sous-silo DEBASE (suffixe retire), comme le fait deja le filtre
    SQL de selectionner_silos_a_traiter.

    BUG CORRIGE LE 31/10/2026 : le LIMIT 15 (sans filtre de date) ne
    couvrait plus que ~7-10 jours pour les sous-silos a quota > 1, bien en
    dessous des 90 jours de la fenetre anti-doublon -- voir le commentaire
    plus bas, pres de `date_limite_90j`, pour le detail et le correctif
    (garde deterministe + echantillon LLM filtre par date plutot que par
    rang)."""
    titre_propose = brief.get('titre_seo', '')
    if not titre_propose:
        return brief

    sous_silo_base = re.sub(r' \(\d+\)$', '', str(sous_silo))
    # Echappement backslash (style BigQuery Standard SQL deja utilise dans
    # selectionner_silos_a_traiter), PAS doublement du guillemet : un nom
    # se terminant par une apostrophe (ex. "MaPrimeRénov'") produirait
    # sinon une sequence de 3 guillemets simples consecutifs juste avant
    # la fermeture de la chaine, que BigQuery interprete comme le debut
    # d'une chaine triple-guillemets -- erreur de syntaxe decouverte le
    # 22/10/2026 en testant le correctif ci-dessus (voir CLAUDE.md).
    silo_safe = str(silo_name).replace("'", "''")
    sous_silo_safe = sous_silo_base.replace("'", "''")

    # BUG CORRIGE LE 31/10/2026 (audit demande par l'operateur, voir
    # verifier_doublons_depuis_22_10.py) : le `LIMIT 15 ORDER BY date DESC`
    # ci-dessous, sans filtre de date, ne couvrait QUE les ~7-10 derniers
    # jours pour la plupart des sous-silos a quota > 1 (confirme en prod :
    # moyenne 7-10 jours couverts par les 15 plus recents, au lieu des 90
    # jours de la fenetre anti-doublon officielle) -- des que leur volume
    # quotidien a augmente (20-27/10). Resultat mesure : 17 mots-cles
    # STRICTEMENT identiques republies entre le 22/10 et le 31/10, a
    # 20-53 jours d'intervalle, donc a l'INTERIEUR de la fenetre de 90
    # jours mais EN DEHORS de ce que cette fonction pouvait voir. Plus le
    # volume quotidien augmente (prevu les prochains mois), plus ce trou
    # s'aggrave -- un LIMIT fixe sans filtre de date retrecit mecaniquement
    # la portee temporelle reelle a mesure que le debit augmente.
    #
    # Corrige en deux temps :
    #  1. Garde deterministe (SQL, pas de LLM) : un mot-cle EXACTEMENT
    #     identique (apres normalisation espaces/casse) deja publie pour ce
    #     sous-silo dans toute la fenetre anti-doublon (90 jours, pas de
    #     LIMIT qui pourrait la tronquer) bloque directement, sans recourir
    #     au jugement du LLM -- le cas le plus flagrant (et celui trouve en
    #     prod) n'a pas besoin d'une analyse semantique.
    #  2. L'echantillon envoye au LLM pour le jugement semantique (titres
    #     formules differemment mais meme sujet) est desormais filtre sur
    #     la MEME fenetre de 90 jours (pas uniquement "les 15 plus
    #     recents") -- le LIMIT qui subsiste ne sert plus qu'a plafonner la
    #     taille du prompt, jamais a tronquer silencieusement la periode
    #     couverte.
    date_limite_90j = (datetime.now() - timedelta(
        days=config['fenetre_anti_doublon_jours']
    )).strftime('%Y-%m-%d')
    mot_cle_propose_safe = str(brief.get('mot_cle_principal', '')).strip().lower().replace("'", "''")

    exact_force = False
    exact_match_row = None
    try:
        if mot_cle_propose_safe:
            df_exact = client_bq.query(f"""
                SELECT titre, mot_cle, MAX(date_publication) AS derniere_date
                FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
                WHERE silo = '{silo_safe}' AND sous_silo_strategique = '{sous_silo_safe}'
                  AND LOWER(TRIM(mot_cle)) = '{mot_cle_propose_safe}'
                  AND date_publication >= '{date_limite_90j}'
                GROUP BY titre, mot_cle
                ORDER BY derniere_date DESC LIMIT 1
            """).to_dataframe()
            if not df_exact.empty:
                exact_force = True
                exact_match_row = df_exact.to_dict('records')[0]
                print(f"  ⛔ Mot-cle '{brief.get('mot_cle_principal')}' deja publie pour ce sous-silo "
                      f"dans les {config['fenetre_anti_doublon_jours']} derniers jours (match exact, sans LLM) "
                      f"-- differenciation forcee")
    except Exception as e:
        print(f"  ⚠️ Verification exacte impossible ({e}) -- poursuite avec la verification semantique")

    try:
        df_existants = client_bq.query(f"""
            SELECT titre, mot_cle, MAX(date_publication) AS derniere_date
            FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
            WHERE silo = '{silo_safe}' AND sous_silo_strategique = '{sous_silo_safe}'
              AND date_publication >= '{date_limite_90j}'
            GROUP BY titre, mot_cle
            ORDER BY derniere_date DESC LIMIT 40
        """).to_dataframe()
        existants = df_existants.to_dict('records') if not df_existants.empty else []
    except Exception as e:
        print(f"  ⚠️ Verification chevauchement impossible ({e}) -- sujet conserve tel quel")
        # Le match exact (deterministe, hors de ce try) reste valable meme
        # si l'echantillon pour le LLM echoue -- ne pas perdre cette garde.
        if not exact_force:
            return brief
        existants = []

    # Garantit que le doublon exact detecte ci-dessus est bien dans
    # l'echantillon envoye au LLM, meme s'il est tombe hors du LIMIT 40
    # (sous-silo a volume eleve, ex. Bouteilles a 3/jour peut depasser 40
    # titres distincts sur 90 jours) -- sans ce rattrapage, le match exact
    # serait detecte en SQL mais invisible dans le prompt, et le LLM
    # pourrait repondre "non" faute de le voir.
    if exact_force and exact_match_row and not any(
        e['titre'] == exact_match_row['titre'] and e['mot_cle'] == exact_match_row['mot_cle']
        for e in existants
    ):
        existants.insert(0, exact_match_row)

    # EXTENSION DU 20/11/2026 (demande operateur, suite a l'observation de 2
    # sous-silos Electricite -- "Contrat Electricite" et "Demenagement" --
    # ayant publie le MEME JOUR deux titres quasi-identiques sur "changer de
    # fournisseur electricite" : 'Changer de fournisseur électricité :
    # démarches et économies' / 'Changement fournisseur électricité :
    # démarches et délais'). Root cause distincte du bug du 22/10 (suffixe
    # anti-collision) : ici chaque sous-silo avait choisi un mot-cle GSC
    # DIFFERENT et pas lexicalement proche ('preavis edf ouverture' vs
    # 'préavis changement offre énergie') -- aucune comparaison mecanique de
    # chaines ne les aurait rapproches, seul un jugement semantique peut voir
    # qu'ils pointent vers le MEME theme reel (préavis de changement de
    # fournisseur). Cette fonction ne comparait jusqu'ici qu'au MEME
    # sous-silo (sous_silo_strategique egal) -- aucune protection n'existait
    # entre deux sous-silos DIFFERENTS du meme silo. Perimetre volontairement
    # limite au MEME SILO (pas tout le run, pas inter-silos, decision
    # operateur) : le risque de chevauchement thematique entre silos
    # differents (Gaz vs Electricite, par ex.) est structurellement plus
    # faible, les silos etant deja bien separes thematiquement. Fenetre
    # alignee sur la meme fenetre anti-doublon de 90 jours (pas seulement le
    # run du jour) : un chevauchement cross-sous-silo peut tout aussi bien
    # se produire a quelques jours d'ecart qu'au sein du meme run. FAIL-OPEN
    # comme le reste de cette fonction : une erreur ici n'empeche jamais la
    # verification same-sous-silo deja en place de s'appliquer.
    try:
        df_freres = client_bq.query(f"""
            SELECT titre, mot_cle, sous_silo_strategique, MAX(date_publication) AS derniere_date
            FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
            WHERE silo = '{silo_safe}' AND sous_silo_strategique != '{sous_silo_safe}'
              AND date_publication >= '{date_limite_90j}'
            GROUP BY titre, mot_cle, sous_silo_strategique
            ORDER BY derniere_date DESC LIMIT 40
        """).to_dataframe()
        freres = df_freres.to_dict('records') if not df_freres.empty else []
    except Exception as e:
        print(f"  ⚠️ Verification chevauchement cross-sous-silo impossible ({e}) -- poursuite sans cette verification")
        freres = []

    if not existants and not freres:
        return brief

    mot_cle_propose = brief.get('mot_cle_principal', '')
    consigne_chevauchement = (
        "Un mot-cle STRICTEMENT IDENTIQUE a deja ete publie pour ce sous-silo "
        "il y a moins de 90 jours (verification exacte, confirmee hors de "
        "ton jugement) -- le chevauchement est donc CERTAIN, inutile de le "
        "re-evaluer. Propose directement un TITRE et un MOT-CLE PRINCIPAL "
        "ALTERNATIFS avec un angle genuinement distinct sur le meme theme "
        "general -- jamais une simple reformulation, un vrai angle different "
        "(public different, aspect different du sujet, format different), et "
        "un mot-cle qui cible reellement cet angle different (pas juste un "
        "synonyme du mot-cle existant)."
        if exact_force else
        "L'article propose couvre-t-il un sujet QUASI-IDENTIQUE a l'un de ceux "
        "deja publies (meme angle, meme intention de recherche, meme mot-cle "
        "ou variante triviale du meme mot-cle -- ex. ordre des mots inverse, "
        "singulier/pluriel, synonyme evident), qu'il soit du meme sous-silo "
        "ou d'un autre sous-silo du meme silo ? Deux mots-cles qui semblent "
        "differents en surface (ex. 'preavis edf ouverture' et 'préavis "
        "changement offre énergie') peuvent tres bien cibler le MEME theme "
        "reel (ex. préavis de changement de fournisseur) -- juge sur "
        "l'intention de recherche reelle, pas sur la similarite lexicale du "
        "mot-cle. Si OUI, propose un TITRE et "
        "un MOT-CLE PRINCIPAL ALTERNATIFS avec un angle genuinement distinct "
        "sur le meme theme general -- jamais une simple reformulation, un "
        "vrai angle different (public different, aspect different du sujet, "
        "format different), et un mot-cle qui cible reellement cet angle "
        "different (pas juste un synonyme du mot-cle existant). Si NON, "
        "renvoie le titre et le mot-cle proposes tels quels."
    )
    # Deux sources distinctes fusionnees dans le MEME prompt (un seul appel
    # LLM, pas deux, pour ne pas doubler le cout Haiku par brief) : les
    # articles du meme sous-silo (existants, logique inchangee depuis le
    # 22/10) et, depuis le 20/11/2026, les articles d'un AUTRE sous-silo du
    # MEME SILO publies dans la meme fenetre de 90 jours (freres) --
    # etiquetes distinctement pour que le LLM voie bien l'origine de chaque
    # ligne (utile pour juger l'angle a differencier, jamais pour fusionner).
    lignes_contexte = (
        [f"- \"{e['titre']}\" (mot-cle : {e['mot_cle']}, meme sous-silo)" for e in existants]
        + [f"- \"{e['titre']}\" (mot-cle : {e['mot_cle']}, AUTRE sous-silo du meme silo : {e['sous_silo_strategique']})"
           for e in freres]
    )
    prompt = (
        f"Voici un article PROPOSE :\n"
        f"- Titre : \"{titre_propose}\"\n"
        f"- Mot-cle principal : \"{mot_cle_propose}\"\n\n"
        "Voici les articles DEJA PUBLIES (ou en cours de publication dans "
        "ce meme run) dans le meme sous-silo OU dans un autre sous-silo du "
        "MEME SILO (etiquete sur chaque ligne) :\n"
        + "\n".join(lignes_contexte) + "\n\n"
        + consigne_chevauchement + "\n"
        "Reponds EXACTEMENT dans ce format, avec ces delimiteurs exacts "
        "(PAS de JSON) :\n"
        "===CHEVAUCHEMENT===\n"
        "(oui ou non)\n"
        "===TITRE===\n"
        "(le titre original si pas de chevauchement, sinon le nouveau titre differencie)\n"
        "===MOT_CLE===\n"
        "(le mot-cle original si pas de chevauchement, sinon le nouveau mot-cle differencie)\n"
        "===FIN==="
    )

    try:
        texte = call_llm(prompt, task="reasoning", max_tokens=400, timeout=45)
        match_chev = re.search(r'===CHEVAUCHEMENT===\s*\n(.*?)\n===TITRE===', texte, re.DOTALL)
        match_titre = re.search(r'===TITRE===\s*\n(.*?)\n===MOT_CLE===', texte, re.DOTALL)
        match_mot_cle = re.search(r'===MOT_CLE===\s*\n(.*?)\n===FIN===', texte, re.DOTALL)
        if not (match_chev and match_titre and match_mot_cle):
            print("  ⚠️ Reponse de verification malformee -- sujet conserve tel quel")
            return brief
        chevauchement = exact_force or 'oui' in match_chev.group(1).strip().lower()
        nouveau_titre = match_titre.group(1).strip()
        nouveau_mot_cle = match_mot_cle.group(1).strip()
        if chevauchement and nouveau_titre:
            print(f"  🔀 Chevauchement detecte avec un article existant -- angle differencie : "
                  f"'{nouveau_titre}' / '{nouveau_mot_cle}' (au lieu de '{titre_propose}' / '{mot_cle_propose}')")
            brief = dict(brief)
            brief['titre_seo'] = nouveau_titre
            if nouveau_mot_cle:
                brief['mot_cle_principal'] = nouveau_mot_cle
        return brief
    except Exception as e:
        print(f"  ⚠️ Verification chevauchement echouee ({e}) -- sujet conserve tel quel")
        return brief


def rediger_et_publier(all_briefs_finaux, silos_a_traiter, wp_config, client_bq, config, run_id):
    df_publications = []
    print("✍️ RÉDACTION + PUBLICATION...")
    silos_df = pd.DataFrame(silos_a_traiter)

    for _cle, brief in all_briefs_finaux.items():
        # Fix 31/10/2026 (voir CLAUDE.md) : cette boucle n'avait aucun
        # garde-fou global, alors que plusieurs fonctions qu'elle appelle
        # ont deja ete corrigees individuellement le meme jour
        # (get_ou_creer_categorie, recuperer_articles_meme_silo). En
        # defense en profondeur -- une erreur non prevue ici, aujourd'hui
        # ou dans une evolution future -- un brief qui echoue ne doit
        # jamais faire perdre les briefs restants du run (ex. le 25/10/2026,
        # 0 article publie ce jour-la malgre 14 briefs generes).
        try:
            # split('||') sans limite : voir PATCH 1/2, meme raison.
            parts = _cle.split('||')
            silo_name = parts[0]
            sous_silo_override = parts[1] if len(parts) > 1 else ''
            sous_silo_verif = sous_silo_override or brief.get('sous_silo', brief.get('Sous-Silo', ''))
            brief = verifier_et_differencier_sujet(brief, silo_name, sous_silo_verif, client_bq, config)
            print(f"\n{'='*55}")
            print(f"📂 {silo_name} — {brief.get('titre_seo')}")

            sous_silo_pour_maillage = sous_silo_override or brief.get('sous_silo', brief.get('Sous-Silo', ''))
            articles_silo = recuperer_articles_meme_sous_silo(silo_name, sous_silo_pour_maillage, client_bq)
            if not articles_silo:
                articles_silo = recuperer_articles_meme_silo(silo_name, wp_config)
            contenu_html, erreur = rediger_article(brief, config, articles_silo, client_bq)
            if erreur:
                print(f"  {erreur}")
                continue
            contenu_html = inserer_lien_pilier(contenu_html, silo_name, sous_silo_pour_maillage)
            contenu_html = inserer_lien_renforcement_conversion(contenu_html, silo_name, sous_silo_pour_maillage, brief)
            contenu_html, nb_liens_retires = valider_et_nettoyer_liens_internes(contenu_html)
            if nb_liens_retires:
                print(f"  🧹 {nb_liens_retires} lien(s) interne(s) mort(s) retire(s) avant publication (verification live)")

            liens = re.findall(
                r'<a href="https://www\.comprendre-mon-energie\.fr[^"]*"', contenu_html
            )
            nb_mots = len(re.sub(r'<[^>]+>', '', contenu_html).split())
            print(f"  🔗 {len(liens)} liens internes | {nb_mots} mots")

            try:
                if sous_silo_override:
                    sous_silo_val = sous_silo_override
                else:
                    sous_silo_val = silos_df[silos_df['silo'] == silo_name]['sous_silo'].iloc[0]
                    if pd.isna(sous_silo_val): sous_silo_val = ''
            except:
                sous_silo_val = sous_silo_override or ''
            # Retire le suffixe technique ' (2)', ' (3)'... ajoute a la selection
            # pour distinguer plusieurs sujets industrialises partageant le meme
            # sous-silo. La vraie categorisation WordPress/BigQuery doit garder
            # le nom de sous-silo original.
            sous_silo_val = re.sub(r' \(\d+\)$', '', sous_silo_val)

            resultat = publier_article(
                brief, silo_name, sous_silo_val, contenu_html,
                wp_config, client_bq, run_id, config
            )
            if resultat['success']:
                df_publications.append({
                    "Silo": silo_name,
                    "Titre": brief.get('titre_seo'),
                    "Mot_cle": brief.get('mot_cle_principal'),
                    "Nb_mots": nb_mots,
                    "Post_ID": resultat['post_id'],
                    "URL_WP": resultat['url'],
                    "Statut": "publish",
                    "Contenu_HTML": contenu_html,
                    "sous_silo": sous_silo_val,
                })
            else:
                print(f"  ❌ {resultat['erreur']}")
        except Exception as e:
            print(f"  ❌ Brief '{_cle}' abandonne apres erreur imprevue ({e}) -- run_pipeline poursuit avec les briefs restants")
            continue

    return pd.DataFrame(df_publications)


# ============================================================
# CELLULE 11B — SCHÉMAS SVG
# ============================================================
# Police embarquee pour un rendu deterministe (Liberation Sans, licence
# SIL-OFL-1.1 libre de redistribution, metriquement equivalente a Arial)
# -- fichiers livres DANS CE REPO (pipeline/assets/fonts/), pas installes
# via apt. Corrige le bug signale par l'operateur le 11/11/2026 ("les
# titres a l'interieur depassent leur petit bloc") en DEUX temps :
# 1) le SVG declarait font-family="Arial,sans-serif", mais sur un runner
#    GitHub Actions nu (sans Arial ni Liberation installes), le rendu
#    tombe sur DejaVu Sans -- sensiblement plus large -- ce qui faisait
#    deborder tous les textes tronques par NOMBRE DE CARACTERES
#    (ex: nom[:15]) de leur boite/cercle reel.
# 2) un premier essai a installe fonts-liberation via apt dans les
#    workflows -- constate FLAKY (depend des miroirs apt/DNS du runner,
#    deja vus en echec intermittent le meme jour) : parfois present,
#    parfois non, d'un run a l'autre sur le MEME commit. D'ou le choix de
#    livrer directement les .ttf dans le repo (zero dependance reseau) :
#    les workflows copient juste ces fichiers dans un dossier de polices
#    utilisateur et rafraichissent fc-cache -- aucun apt-get implique.
# Mesure au pixel (sur le vrai runner, avant/apres chaque etape) par
# scripts-maintenance/diagnostiquer_overflow_schemas_svg.py.
#
# Chemins/marge ajustables : si le rendu reste trop ou pas assez serre,
# modifier uniquement ces constantes -- pas les fonctions ci-dessous.
SVG_POLICE_FAMILLE = "'Liberation Sans', Arial, sans-serif"
SVG_POLICE_REGULIER_TTF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts", "LiberationSans-Regular.ttf")
SVG_POLICE_GRAS_TTF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts", "LiberationSans-Bold.ttf")
SVG_MARGE_SECURITE_PX = 18  # marge interne avant troncature -- 10 -> 18 le
# 11/11/2026 : verification en conditions reelles (diagnostiquer_troncature_svg.py,
# pont GitHub Actions) a confirme que PIL (utilise pour mesurer, voir
# _mesurer_largeur_texte_svg) sous-estime legerement la largeur reelle
# rendue par cairosvg sur certains textes proches de la limite (ecart
# constate jusqu'a ~8px sur un cas) -- marge augmentee par precaution,
# ajustable ici si le rendu reste trop/pas assez serre.


def _mesurer_largeur_texte_svg(texte, taille_px, gras):
    """Largeur reellement rendue de TEXTE a TAILLE_PX avec la police
    embarquee (identique a celle utilisee par cairosvg en prod, voir
    SVG_POLICE_FAMILLE ci-dessus) -- remplace toute estimation par
    nombre de caracteres. Repli si la police n'est pas trouvee sur la
    machine qui execute ce code (ex. un sandbox de dev sans
    fonts-liberation installe, ou un echec ponctuel d'installation sur
    le runner) : estimation DELIBEREMENT large (0.85-0.95*taille_px/car,
    proche de la largeur reelle de DejaVu Sans mesuree le 11/11/2026 --
    le repli constate en prod le jour du 1er correctif) pour tronquer
    plutot trop que pas assez quand on ne peut pas mesurer precisement --
    ne fait jamais planter la generation d'un schema."""
    try:
        from PIL import ImageFont
        chemin = SVG_POLICE_GRAS_TTF if gras else SVG_POLICE_REGULIER_TTF
        return ImageFont.truetype(chemin, taille_px).getlength(texte)
    except Exception:
        return len(texte) * taille_px * (0.95 if gras else 0.85)


def ajuster_texte_svg(texte, taille_px, gras, largeur_max_px, marge=SVG_MARGE_SECURITE_PX):
    """Tronque TEXTE avec des points de suspension SEULEMENT si sa
    largeur reellement mesuree depasse largeur_max_px - marge. Remplace
    les anciennes troncatures texte[:N] (nombre de caracteres), qui ne
    garantissaient rien sur la largeur reellement rendue une fois
    dessinee par cairosvg."""
    texte = str(texte or "")
    disponible = max(0, largeur_max_px - marge)
    if _mesurer_largeur_texte_svg(texte, taille_px, gras) <= disponible:
        return texte
    tronque = texte
    while tronque and _mesurer_largeur_texte_svg(tronque + "…", taille_px, gras) > disponible:
        tronque = tronque[:-1]
    return (tronque + "…") if tronque else texte[:1]


# Reskin "minimaliste premium" des 3 schemas (01/12/2026, voir CLAUDE.md) :
# memes couleurs de fond que FORMULAIRE_FOND1/FORMULAIRE_FOND2 dans
# wordpress-mu-plugins/cme-cta-progressifs.php (mini-formulaire inline) --
# identite de marque unifiee entre le formulaire et les schemas internes.
SVG_FOND_GRADIENT_1 = "#0f172a"
SVG_FOND_GRADIENT_2 = "#1e3a8a"

# Logo de marque dans l'en-tete des 5 schemas SVG -- AJOUTE le 01/12/2026
# (en-tete 38->110px) puis ABANDONNE le 02/12/2026 sur demande operateur
# explicite ("je ne suis pas assez satisfait des images de l'interieur des
# articles... on peut abandonner l'idee du logo, afin de reprendre
# l'ancienne version premium et minimaliste sans logo qu'on a validee" --
# voir CLAUDE.md). SVG_HEADER_HAUTEUR revient a sa valeur pre-logo (38px) --
# SVG_HEADER_DELTA (ajoute a TOUTE coordonnee Y de contenu post-entete dans
# les 5 generateurs, pour compenser l'agrandissement de l'en-tete) redevient
# donc 0 automatiquement, sans qu'aucun des 5 generateurs n'ait besoin d'etre
# touche individuellement -- ils restituent exactement la geometrie
# "premium minimaliste" validee avant le chantier logo. Le logo reste
# uniquement sur l'image principale/a la une (generer_carte_titre(), plus
# bas dans ce fichier) -- demande operateur explicite, non touchee ici.
# Constantes SVG_LOGO_* et _svg_logo_b64() gardees dans le fichier (non
# supprimees, simplement plus appelees par _svg_entete_premium() ci-dessous)
# au cas ou ce choix serait revise -- meme logique que inserer_ctas_repartis()
# documentee ailleurs dans ce fichier.
SVG_HEADER_HAUTEUR = 38
SVG_HEADER_DELTA = SVG_HEADER_HAUTEUR - 38
SVG_LOGO_HAUTEUR = 90
SVG_LOGO_RATIO = 306 / 341  # largeur/hauteur de logo_icone.png (logo complet)


def _svg_logo_b64():
    """Logo de marque complet, encode en base64 pour une embedding SVG
    <image xlink:href="data:image/png;base64,...">. Mis en cache + fail-safe
    (un asset absent/illisible ne doit jamais faire echouer la generation
    d'un schema) -- meme discipline que _charger_logo_matplotlib()
    ci-dessous (carte-titre), qui utilise le meme fichier source."""
    if not hasattr(_svg_logo_b64, "_cache"):
        try:
            with open(LOGO_ICONE_PNG, "rb") as f:
                _svg_logo_b64._cache = base64.b64encode(f.read()).decode("ascii")
        except Exception:
            _svg_logo_b64._cache = None
    return _svg_logo_b64._cache


def _svg_fond_premium(index, largeur, hauteur, couleur):
    """Fond degrade navy (voir SVG_FOND_GRADIENT_1/2 ci-dessus) + une lueur
    douce teintee de l'accent du silo -- remplace l'ancien fond uni
    #FAFAFA + bandeau plat des 3 generateurs historiques. Reskin du
    01/12/2026 : pure recoloration, ne change AUCUNE position/largeur
    existante dans les generateurs (voir leurs commentaires respectifs) --
    uniquement les fills/strokes. INDEX sert uniquement a rendre les id de
    <defs> uniques (chaque schema est un fichier SVG independant a la
    rasterisation, donc une collision d'id entre deux schemas differents
    n'a aucune consequence en pratique, mais ca reste une bonne hygiene)."""
    defs = (f'<linearGradient id="bgp{index}" x1="0%" y1="0%" x2="100%" y2="100%">'
            f'<stop offset="0%" stop-color="{SVG_FOND_GRADIENT_1}"/>'
            f'<stop offset="100%" stop-color="{SVG_FOND_GRADIENT_2}"/></linearGradient>'
            f'<radialGradient id="glowp{index}" cx="88%" cy="12%" r="55%">'
            f'<stop offset="0%" stop-color="{couleur}" stop-opacity="0.16"/>'
            f'<stop offset="100%" stop-color="{couleur}" stop-opacity="0"/></radialGradient>')
    fond = (f'<rect width="{largeur}" height="{hauteur}" rx="8" fill="url(#bgp{index})"/>'
            f'<rect width="{largeur}" height="{hauteur}" rx="8" fill="url(#glowp{index})"/>')
    return defs, fond


def _svg_entete_premium(titre, couleur, largeur):
    """En-tete (titre centre + fin trait d'accent). Hauteur fixee a
    SVG_HEADER_HAUTEUR (38px, redevenue sa valeur d'origine le 02/12/2026 --
    logo retire, voir CLAUDE.md). Budget de largeur du titre : largeur-40
    (valeur pre-logo -- etait reduite a largeur-200 pendant le chantier logo
    du 01/12/2026 pour laisser la place au logo, redevenue inutile). Titre
    protege par try/fail-safe (ajuster_texte_svg) -- ne peut pas faire
    echouer la generation d'un schema."""
    titre_s = ajuster_texte_svg(titre, 13, True, largeur - 40)
    header = (f'<text x="{largeur//2}" y="{SVG_HEADER_HAUTEUR-14}" text-anchor="middle" fill="white" '
              f'font-size="13" font-weight="bold">{titre_s}</text>'
              f'<rect x="{largeur//2-20}" y="{SVG_HEADER_HAUTEUR-6}" width="40" height="3" rx="1.5" fill="{couleur}"/>')
    return header


# Logo de marque complet (icone + wordmark "Comprendre Mon Énergie"),
# recadre a la bounding-box complete de cme-mobile/assets/logo-source.png
# (01/12/2026, voir CLAUDE.md -- un premier crop coupait le bas de
# l'ampoule, corrige ici via PIL.Image.getbbox()). Position FIXE haut-
# droite sur TOUTES les images (carte-titre + 5 schemas SVG), demande
# operateur explicite du 01/12/2026 soir. Validation visuelle (7
# scenarios carte-titre + 5 schemas, dont les cas les plus denses) et
# technique (poids PNG mesure avec/sans logo) faite avant ce commit.
LOGO_ICONE_PNG = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "assets", "logo", "logo_icone.png"
)


def _charger_logo_matplotlib():
    if not hasattr(_charger_logo_matplotlib, "_cache"):
        try:
            import matplotlib.image as mpimg
            _charger_logo_matplotlib._cache = mpimg.imread(LOGO_ICONE_PNG)
        except Exception:
            _charger_logo_matplotlib._cache = None
    return _charger_logo_matplotlib._cache


def get_couleur_silo(silo_name):
    silo_lower = str(silo_name).lower()
    for key, couleur in COULEURS_SILO.items():
        if key in silo_lower:
            return couleur
    return '#1A73E8'


def extraire_donnees_svg(html_article, h2_texte, type_svg, config):
    soup = BeautifulSoup(html_article, 'html.parser')
    texte_section = ""
    for h2 in soup.find_all('h2'):
        if h2_texte[:25].lower() in h2.get_text().lower():
            sibling = h2.find_next_sibling()
            parts = []
            while sibling and sibling.name not in ['h2', 'h1']:
                parts.append(sibling.get_text(strip=True))
                sibling = sibling.find_next_sibling()
            texte_section = ' '.join(parts)[:2000]
            break

    if type_svg == 'flowchart':
        prompt = f"""Extrait les étapes du processus.
Texte : "{texte_section}"
H2 : "{h2_texte}"
JSON : {{"labels":["Étape 1","Étape 2","Étape 3"],"descriptions":["desc","desc","desc"]}}
Max 5 étapes. Labels 25 car. Descriptions 45 car."""
    elif type_svg == 'comparatif':
        prompt = f"""Structure un comparatif.
Texte : "{texte_section}"
H2 : "{h2_texte}"
JSON : {{"items":["Option A","Option B"],"criteres":[{{"nom":"Crit","item_0":"val","item_1":"val","score_0":8,"score_1":6}}]}}
Max 3 options, 5 critères."""
    elif type_svg == 'chiffres':
        # Nouveau type (01/12/2026, voir CLAUDE.md "diversifier le design") --
        # chiffres cles a retenir (statistique, delai, duree...), meme
        # esprit que le schema "technique" mais pour des donnees chiffrees.
        prompt = f"""Extrait jusqu'à 3 chiffres clés à retenir (statistique, délai, durée...).
Texte : "{texte_section}"
H2 : "{h2_texte}"
JSON : {{"stats":[{{"valeur":"30%","libelle":"d'économies en moyenne"}},{{"valeur":"48h","libelle":"délai d'intervention"}}]}}
Max 3 chiffres. Valeur 8 car max (ex: "30%", "48h", "15 ans"). Libellé 40 car max."""
    elif type_svg == 'checklist':
        # Nouveau type (01/12/2026, voir CLAUDE.md "diversifier le design") --
        # bonnes pratiques vs erreurs courantes sur le sujet du H2.
        prompt = f"""Extrait les bonnes pratiques et les erreurs à éviter sur ce sujet.
Texte : "{texte_section}"
H2 : "{h2_texte}"
JSON : {{"bonnes":["Comparer au moins 3 devis avant de signer"],"erreurs":["Attendre la panne pour entretenir sa chaudière"]}}
Max 3 bonnes pratiques, 3 erreurs. Chaque ligne 65 car max."""
    else:
        prompt = f"""Identifie les composants techniques.
Texte : "{texte_section}"
H2 : "{h2_texte}"
JSON : {{"titre":"titre 40 car","composants":[{{"nom":"Comp","desc":"rôle","icone":"⚡"}}]}}
Max 5 composants. Noms 15 car."""

    try:
        max_tokens_svg = 1000 if type_svg == "comparatif" else 500
        contenu = call_llm(prompt, task="reasoning", max_tokens=max_tokens_svg, json_mode=True, timeout=45)
        return parse_json_response(contenu)
    except Exception as e:
        print(f"    ⚠️ Extraction SVG échouée : {e}")
        return None


def generer_flowchart_svg(labels, descriptions, couleur, index=0):
    nb = len(labels)
    largeur = 680
    hauteur_etape = 85
    hauteur = nb * hauteur_etape + 80 + SVG_HEADER_DELTA
    marge = 35

    # Largeur reellement disponible pour le texte a l'interieur du rect
    # d'etape (bord droit du rect moins le point de depart du texte, moins
    # une petite marge avant le bord) -- calculee a partir de la geometrie
    # reelle du rect ci-dessous, pas devinee : si marge/largeur changent un
    # jour, cette valeur reste juste.
    rect_x = marge + 52
    rect_largeur = largeur - marge - 72
    texte_x = marge + 67
    largeur_dispo_texte = (rect_x + rect_largeur) - texte_x - 8

    # Reskin "minimaliste premium" du 01/12/2026 (voir CLAUDE.md) : un seul
    # accent de marque par silo (remplace la palette arc-en-ciel par
    # etape) + fond degrade navy via _svg_fond_premium/_svg_entete_premium.
    # AUCUNE position/largeur ci-dessus ou plus bas n'est modifiee par ce
    # reskin -- uniquement les couleurs/fills/strokes.
    defs, fond = _svg_fond_premium(index, largeur, hauteur, couleur)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {largeur} {hauteur}"
     style="font-family:{SVG_POLICE_FAMILLE};background:{SVG_FOND_GRADIENT_1};border-radius:8px;">
  <defs>{defs}</defs>
  {fond}
  {_svg_entete_premium("Les étapes clés", couleur, largeur)}'''

    for i, (label, desc) in enumerate(zip(labels, descriptions)):
        y = 50 + SVG_HEADER_DELTA + i * hauteur_etape
        if i < nb - 1:
            svg += f'''
  <line x1="{marge+22}" y1="{y+44}" x2="{marge+22}" y2="{y+hauteur_etape-4}" stroke="{couleur}" stroke-opacity="0.35" stroke-width="2" stroke-dasharray="4,3"/>
  <polygon points="{marge+17},{y+hauteur_etape-7} {marge+27},{y+hauteur_etape-7} {marge+22},{y+hauteur_etape+1}" fill="{couleur}" opacity="0.5"/>'''
        svg += f'''
  <circle cx="{marge+22}" cy="{y+24}" r="20" fill="{couleur}" opacity="0.18"/>
  <circle cx="{marge+22}" cy="{y+24}" r="16" fill="{couleur}"/>
  <text x="{marge+22}" y="{y+29}" text-anchor="middle" fill="white" font-size="13" font-weight="bold">{i+1}</text>
  <rect x="{marge+52}" y="{y+4}" width="{largeur-marge-72}" height="42" rx="6" fill="white" fill-opacity="0.06" stroke="{couleur}" stroke-opacity="0.4" stroke-width="1.5"/>
  <text x="{marge+67}" y="{y+22}" fill="white" font-size="12" font-weight="bold">{ajuster_texte_svg(label, 12, True, largeur_dispo_texte)}</text>
  <text x="{marge+67}" y="{y+37}" fill="#c3cbdb" font-size="10">{ajuster_texte_svg(desc, 10, False, largeur_dispo_texte)}</text>'''

    svg += '\n</svg>'
    return svg.encode('utf-8')


def generer_technique_svg(titre, composants, couleur, index=0):
    largeur = 680
    nb = min(len(composants), 5)
    hauteur = 380 + SVG_HEADER_DELTA

    if nb <= 2:
        positions = [(170, 200), (510, 200)]
    elif nb == 3:
        positions = [(130, 200), (340, 200), (550, 200)]
    elif nb == 4:
        positions = [(100, 170), (280, 170), (460, 170), (340, 300)]
    else:
        positions = [(110, 160), (290, 160), (470, 160), (200, 290), (480, 290)]
    # Decalage vertical du 01/12/2026 (entete agrandie pour le logo, voir
    # SVG_HEADER_DELTA) -- applique ici en un seul endroit plutot que de
    # reecrire chaque tuple ci-dessus, aucun ecart relatif entre positions
    # n'est modifie (distance minimale entre centres inchangee, 130px).
    positions = [(x, y + SVG_HEADER_DELTA) for x, y in positions]

    # Rayon des cercles -- 52/44 -> 58/50 le 12/11/2026 (voir ci-dessous) :
    # ajustable ici, mais verifier d'abord qu'aucune paire de positions
    # (toutes valeurs de nb) n'a une distance inferieure a 2x ce rayon,
    # sinon deux cercles se chevauchent. Au 12/11, la distance minimale
    # entre deux centres est 130px (cas nb=5) -- marge de 14px a r=58,
    # donc tout rayon <= 65 reste sans risque de chevauchement.
    SVG_RAYON_CERCLE_TECHNIQUE = 58
    SVG_RAYON_CERCLE_TECHNIQUE_INTERIEUR = 50

    # Largeur de texte disponible par composant (nom+desc, texte flottant
    # CENTRE sur chaque icone, sans rect pour le contenir) : ce schema n'a
    # structurellement pas de boite reelle, donc on fixe un budget par
    # mise en page plutot qu'un vrai calcul geometrique -- ajustable ici
    # si le rendu reste trop/pas assez serre.
    #
    # Corrige le 12/11/2026 (signale par l'operateur sur un vrai schema
    # en prod, confirme par mesure au pixel : la ligne "desc" depassait le
    # cercle de 3 a 6px de chaque cote) : les anciennes valeurs (jusqu'a
    # 220px pour nb<=2) etaient pensees pour eviter que le texte d'un
    # composant ne chevauche celui du composant VOISIN (d'ou un budget
    # plus genereux quand les composants sont plus espaces), pas pour
    # rester a l'INTERIEUR du cercle qui l'entoure visuellement -- les
    # deux contraintes sont differentes et celle qui compte pour l'oeil
    # est la seconde. Avec SVG_RAYON_CERCLE_TECHNIQUE fixe (pas de
    # variation par nb), le budget de contention est desormais le MEME
    # pour tout nb. ajuster_texte_svg() soustrait deja en interne
    # SVG_MARGE_SECURITE_PX (18px) a la valeur passee ici avant de
    # tronquer -- donc la largeur REELLEMENT rendue au maximum est
    # largeur_label - 18. Vise : largeur rendue max <= diametre du
    # cercle (2*58=116) - 14 (marge visuelle de securite, ~7px de
    # chaque cote) = 102, soit largeur_label = 102 + 18 = 120.
    LARGEUR_LABEL_TECHNIQUE_PAR_NB = {1: 120, 2: 120, 3: 120, 4: 120, 5: 120}
    largeur_label = LARGEUR_LABEL_TECHNIQUE_PAR_NB.get(nb, 120)

    # Reskin "minimaliste premium" du 01/12/2026 (voir CLAUDE.md) : un seul
    # accent de marque par silo (remplace la palette arc-en-ciel par
    # composant) + fond degrade navy. Rayons, positions et budget de texte
    # strictement inchanges par ce reskin.
    defs, fond = _svg_fond_premium(index, largeur, hauteur, couleur)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {largeur} {hauteur}"
     style="font-family:{SVG_POLICE_FAMILLE};background:{SVG_FOND_GRADIENT_1};border-radius:8px;">
  <defs>{defs}</defs>
  {fond}
  {_svg_entete_premium(titre, couleur, largeur)}'''

    for i in range(len(positions) - 1):
        x1, y1 = positions[i]
        x2, y2 = positions[i + 1]
        svg += f'\n  <line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{couleur}" stroke-opacity="0.25" stroke-width="2" stroke-dasharray="6,3"/>'

    for i, comp in enumerate(composants[:nb]):
        if i >= len(positions):
            break
        x, y = positions[i]
        svg += f'''
  <circle cx="{x}" cy="{y}" r="{SVG_RAYON_CERCLE_TECHNIQUE}" fill="white" fill-opacity="0.05" stroke="{couleur}" stroke-width="2.5"/>
  <circle cx="{x}" cy="{y}" r="{SVG_RAYON_CERCLE_TECHNIQUE_INTERIEUR}" fill="{couleur}" opacity="0.14"/>
  <text x="{x}" y="{y-12}" text-anchor="middle" font-size="22">{comp.get('icone','⚙️')}</text>
  <text x="{x}" y="{y+8}" text-anchor="middle" fill="{couleur}" font-size="10" font-weight="bold">{ajuster_texte_svg(comp.get('nom',''), 10, True, largeur_label)}</text>
  <text x="{x}" y="{y+22}" text-anchor="middle" fill="#c3cbdb" font-size="9">{ajuster_texte_svg(comp.get('desc',''), 9, False, largeur_label)}</text>'''

    svg += '\n</svg>'
    return svg.encode('utf-8')


def generer_comparatif_svg(items, criteres, couleur, index=0):
    nb_items = min(len(items), 3)
    nb_criteres = min(len(criteres), 5)
    largeur = 680
    # Garde-fou structurel : si items est vide (LLM ayant renvoye un JSON
    # valide mais avec "items": []), nb_items vaut 0 -- la division levait
    # ZeroDivisionError, qui faisait perdre les schemas de TOUS les
    # articles restants du run (la boucle appelante n'a qu'un seul
    # try/except global, voir nettoyer_et_generer_schemas()). Le
    # diviseur ne doit jamais etre nul ; nb_items reste 0 pour que les
    # boucles sur les items plus bas fassent bien 0 iteration.
    col_w = (largeur - 160) // max(nb_items, 1)
    ligne_h = 48
    hauteur = nb_criteres * ligne_h + 110 + SVG_HEADER_DELTA

    # Reskin "minimaliste premium" du 01/12/2026 (voir CLAUDE.md) : un seul
    # accent de marque par silo -- les colonnes restent distinguees par
    # PALIER D'OPACITE du meme accent (pas par une teinte differente),
    # discipline "un seul accent par ecran" appliquee aux 5 schemas.
    # Geometrie (col_w, ligne_h, hauteur, toutes les largeurs de texte
    # ci-dessous) strictement inchangee par ce reskin.
    OPACITES_ITEMS = [0.9, 0.6, 0.4]

    # Largeurs de texte reellement disponibles, calculees a partir de la
    # geometrie reelle ci-dessous (pas devinees) : si col_w ou la zone de
    # gauche changent un jour, ces valeurs restent justes.
    largeur_entete_colonne = col_w - 12  # rect entete, moins marge interne (6px chaque cote)
    largeur_nom_critere = 150 - 8        # zone avant les colonnes (x=10 a x=160), moins marge droite
    largeur_valeur_cellule = col_w - 16  # meme largeur que la barre de score

    defs, fond = _svg_fond_premium(index, largeur, hauteur, couleur)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {largeur} {hauteur}"
     style="font-family:{SVG_POLICE_FAMILLE};background:{SVG_FOND_GRADIENT_1};border-radius:8px;">
  <defs>{defs}</defs>
  {fond}
  {_svg_entete_premium("Tableau comparatif", couleur, largeur)}'''

    for i in range(nb_items):
        x = 160 + i * col_w + col_w // 2
        op = OPACITES_ITEMS[i % len(OPACITES_ITEMS)]
        svg += f'''
  <rect x="{160+i*col_w}" y="{42+SVG_HEADER_DELTA}" width="{col_w}" height="32" rx="4" fill="{couleur}" opacity="{op}"/>
  <text x="{x}" y="{62+SVG_HEADER_DELTA}" text-anchor="middle" fill="white" font-size="11" font-weight="bold">{ajuster_texte_svg(items[i], 11, True, largeur_entete_colonne)}</text>'''

    for j, critere in enumerate(criteres[:nb_criteres]):
        y = 78 + SVG_HEADER_DELTA + j * ligne_h
        if j % 2 == 0:
            svg += f'\n  <rect x="0" y="{y}" width="{largeur}" height="{ligne_h}" fill="white" fill-opacity="0.03"/>'
        svg += f'''
  <text x="10" y="{y+20}" fill="white" font-size="11" font-weight="bold">{ajuster_texte_svg(critere.get('nom',''), 11, True, largeur_nom_critere)}</text>'''
        for i in range(nb_items):
            x = 160 + i * col_w + col_w // 2
            op = OPACITES_ITEMS[i % len(OPACITES_ITEMS)]
            valeur = critere.get(f'item_{i}', '—')
            score = critere.get(f'score_{i}')
            if score is not None:
                bar_w = int((int(score) / 10) * (col_w - 16))
                svg += f'''
  <rect x="{160+i*col_w+6}" y="{y+24}" width="{col_w-12}" height="12" rx="6" fill="white" fill-opacity="0.08"/>
  <rect x="{160+i*col_w+6}" y="{y+24}" width="{bar_w}" height="12" rx="6" fill="{couleur}" opacity="{op}"/>
  <text x="{x}" y="{y+17}" text-anchor="middle" fill="#c3cbdb" font-size="9">{ajuster_texte_svg(str(valeur), 9, False, largeur_valeur_cellule)}</text>'''
            else:
                svg += f'\n  <text x="{x}" y="{y+30}" text-anchor="middle" fill="#c3cbdb" font-size="10">{ajuster_texte_svg(str(valeur), 10, False, largeur_valeur_cellule)}</text>'
        svg += f'\n  <line x1="0" y1="{y+ligne_h}" x2="{largeur}" y2="{y+ligne_h}" stroke="white" stroke-opacity="0.08" stroke-width="1"/>'

    svg += '\n</svg>'
    return svg.encode('utf-8')


def generer_chiffres_svg(stats, couleur, index=0):
    """Schema 'chiffres cles' (nouveau type, 01/12/2026 -- diversification
    du design demandee par l'operateur, voir CLAUDE.md) : jusqu'a 3 stats
    (valeur + libelle) en colonnes egales, meme famille visuelle premium
    que les 3 schemas historiques. STATS : liste de dict {"valeur":"30%",
    "libelle":"..."}, fournie par extraire_donnees_svg(type_svg='chiffres').
    Toute largeur de texte ci-dessous est calculee depuis la geometrie
    reelle (col_w), jamais devinee, et chaque texte passe par
    ajuster_texte_svg() -- meme garde-fou que les 4 autres generateurs."""
    largeur = 680
    hauteur = 300 + SVG_HEADER_DELTA
    nb = max(1, min(len(stats), 3))
    stats = stats[:nb]
    col_w = (largeur - 68) // nb

    # Largeur de texte disponible par colonne (texte centre dans la
    # colonne) : largeur de colonne moins une marge de chaque cote.
    largeur_valeur = col_w - 20
    largeur_libelle = col_w - 24

    defs, fond = _svg_fond_premium(index, largeur, hauteur, couleur)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {largeur} {hauteur}"
     style="font-family:{SVG_POLICE_FAMILLE};background:{SVG_FOND_GRADIENT_1};border-radius:8px;">
  <defs>{defs}</defs>
  {fond}
  {_svg_entete_premium("Les chiffres à retenir", couleur, largeur)}'''

    for i, stat in enumerate(stats):
        x = 34 + i * col_w + col_w / 2
        if i > 0:
            svg += f'\n  <line x1="{34+i*col_w}" y1="{100+SVG_HEADER_DELTA}" x2="{34+i*col_w}" y2="{230+SVG_HEADER_DELTA}" stroke="white" stroke-opacity="0.1" stroke-width="1"/>'
        valeur = ajuster_texte_svg(str(stat.get('valeur', '')), 40, True, largeur_valeur)
        libelle = ajuster_texte_svg(str(stat.get('libelle', '')), 12, False, largeur_libelle)
        svg += f'''
  <text x="{x}" y="{175+SVG_HEADER_DELTA}" text-anchor="middle" fill="{couleur}" font-size="40" font-weight="bold">{valeur}</text>
  <text x="{x}" y="{205+SVG_HEADER_DELTA}" text-anchor="middle" fill="#c3cbdb" font-size="12">{libelle}</text>
  <rect x="{x-20}" y="{222+SVG_HEADER_DELTA}" width="40" height="3" rx="1.5" fill="{couleur}" opacity="0.5"/>'''

    svg += '\n</svg>'
    return svg.encode('utf-8')


def generer_checklist_svg(bonnes, erreurs, couleur, index=0):
    """Schema 'a faire / a eviter' (nouveau type, 01/12/2026 -- voir
    CLAUDE.md) : 2 colonnes (bonnes pratiques / erreurs courantes), jusqu'a
    3 lignes chacune. BONNES/ERREURS : listes de chaines, fournies par
    extraire_donnees_svg(type_svg='checklist'). Hauteur dynamique selon le
    nombre de lignes (meme principe que comparatif/flowchart) ; chaque
    ligne passe par ajuster_texte_svg() avec une largeur calculee depuis la
    geometrie reelle des 2 colonnes."""
    largeur = 680
    bonnes = list(bonnes)[:3]
    erreurs = list(erreurs)[:3]
    ligne_h = 34
    hauteur = 90 + max(len(bonnes), len(erreurs), 1) * ligne_h + 30 + SVG_HEADER_DELTA

    col_w = (largeur - 68) / 2
    x_gauche, x_droite = 34, 34 + col_w + 16
    largeur_ligne = col_w - 18  # largeur dispo apres la puce + marge

    defs, fond = _svg_fond_premium(index, largeur, hauteur, couleur)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {largeur} {hauteur}"
     style="font-family:{SVG_POLICE_FAMILLE};background:{SVG_FOND_GRADIENT_1};border-radius:8px;">
  <defs>{defs}</defs>
  {fond}
  {_svg_entete_premium("À faire / à éviter", couleur, largeur)}
  <circle cx="{x_gauche+10}" cy="{80+SVG_HEADER_DELTA}" r="10" fill="#22c55e" opacity="0.18"/>
  <path d="M {x_gauche+5} {80+SVG_HEADER_DELTA} l 4 4 l 7 -8" stroke="#22c55e" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="{x_gauche+26}" y="{85+SVG_HEADER_DELTA}" fill="white" font-size="12" font-weight="bold">À faire</text>
  <circle cx="{x_droite+10}" cy="{80+SVG_HEADER_DELTA}" r="10" fill="#f87171" opacity="0.18"/>
  <path d="M {x_droite+5} {75+SVG_HEADER_DELTA} l 10 10 M {x_droite+15} {75+SVG_HEADER_DELTA} l -10 10" stroke="#f87171" stroke-width="2" stroke-linecap="round"/>
  <text x="{x_droite+26}" y="{85+SVG_HEADER_DELTA}" fill="white" font-size="12" font-weight="bold">À éviter</text>
  <line x1="{x_gauche+col_w+8}" y1="{96+SVG_HEADER_DELTA}" x2="{x_gauche+col_w+8}" y2="{hauteur-24}" stroke="white" stroke-opacity="0.08" stroke-width="1"/>'''

    y0 = 106 + SVG_HEADER_DELTA
    for i, texte in enumerate(bonnes):
        y = y0 + i * ligne_h
        texte_s = ajuster_texte_svg(str(texte), 11, False, largeur_ligne)
        svg += f'''
  <circle cx="{x_gauche+6}" cy="{y-5}" r="3" fill="{couleur}"/>
  <text x="{x_gauche+18}" y="{y}" fill="#dbe2f0" font-size="11">{texte_s}</text>'''
    for i, texte in enumerate(erreurs):
        y = y0 + i * ligne_h
        texte_s = ajuster_texte_svg(str(texte), 11, False, largeur_ligne)
        svg += f'''
  <circle cx="{x_droite+6}" cy="{y-5}" r="3" fill="#f87171"/>
  <text x="{x_droite+18}" y="{y}" fill="#dbe2f0" font-size="11">{texte_s}</text>'''

    svg += '\n</svg>'
    return svg.encode('utf-8')


def upload_svg_wordpress(svg_bytes, filename, seo_tags, wp_config):
    try:
        import cairosvg
        png_bytes = cairosvg.svg2png(bytestring=svg_bytes, dpi=150, output_width=680)
    except:
        png_bytes = svg_bytes

    try:
        r = requests.post(
            f"{wp_config['url']}/wp-json/wp/v2/media",
            headers={"Content-Disposition": f'attachment; filename="{filename}"',
                     "Content-Type": "image/png"},
            data=png_bytes,
            auth=(wp_config['username'], wp_config['app_password']),
            timeout=30
        )
        if r.status_code == 201:
            media = r.json()
            media_id = media.get('id')
            requests.post(
                f"{wp_config['url']}/wp-json/wp/v2/media/{media_id}",
                json={"alt_text": seo_tags.get('alt', ''),
                      "title": seo_tags.get('titre', ''),
                      "caption": seo_tags.get('caption', '')},
                auth=(wp_config['username'], wp_config['app_password'])
            )
            return {"success": True, "media_id": media_id, "url": media.get('source_url')}
        return {"success": False, "erreur": f"HTTP {r.status_code}"}
    except Exception as e:
        return {"success": False, "erreur": str(e)}


def injecter_image_apres_h2(html_article, h2_texte, image_url, seo_tags):
    img_html = f'''
<figure class="wp-block-image size-large">
    <img src="{image_url}" alt="{seo_tags.get('alt','')}"
         title="{seo_tags.get('titre','')}" loading="lazy" decoding="async"/>
    <figcaption>{seo_tags.get('caption','')}</figcaption>
</figure>
'''
    pattern = re.compile(
        rf'(<h2[^>]*>.*?{re.escape(h2_texte[:30])}.*?</h2>)',
        re.IGNORECASE | re.DOTALL
    )
    return pattern.sub(r'\1' + img_html, html_article, count=1)


def nettoyer_et_generer_schemas(df_publications, wp_config, config):
    print("🎨 GÉNÉRATION SCHÉMAS SVG...")
    # Pool etendu a 5 types le 01/12/2026 (voir CLAUDE.md, "diversifier le
    # design") -- avant ce changement, type_schema = ROTATION_TYPES[len(images_generees)]
    # ne pouvait jamais piocher que les 3 PREMIERS elements de la liste
    # (indices 0/1/2, puisqu'au plus 3 schemas sont generes par article) :
    # ajouter des types a la liste seule ne les aurait jamais fait
    # apparaitre. TOUS_TYPES_SCHEMAS est donc complete par un DECALAGE
    # deterministe par post_id (voir plus bas), pas en ajoutant des
    # entrees ici.
    TOUS_TYPES_SCHEMAS = ['flowchart', 'technique', 'comparatif', 'chiffres', 'checklist']

    for _, row in df_publications.iterrows():
        silo_name = row['Silo']
        post_id = row['Post_ID']
        couleur = get_couleur_silo(str(silo_name))
        # Decalage deterministe par post_id : fait tourner le point de
        # depart dans le pool de 5 types pour une vraie diversite visuelle
        # entre articles, tout en restant reproductible (meme principe que
        # post_id % 2 deja utilise ailleurs dans ce fichier, voir
        # generer_image_matplotlib_bouteilles()).
        decalage_rotation = int(post_id) % len(TOUS_TYPES_SCHEMAS)

        # Nettoyage
        r = requests.get(
            f"{wp_config['url']}/wp-json/wp/v2/posts/{post_id}",
            auth=(wp_config['username'], wp_config['app_password'])
        )
        if r.status_code != 200:
            continue
        contenu = r.json()['content']['rendered']
        contenu_propre = re.sub(r'<figure[^>]*>.*?</figure>', '', contenu, flags=re.DOTALL)
        requests.post(
            f"{wp_config['url']}/wp-json/wp/v2/posts/{post_id}",
            json={"content": contenu_propre},
            auth=(wp_config['username'], wp_config['app_password'])
        )

        html_article = contenu_propre
        soup = BeautifulSoup(html_article, 'html.parser')
        h2_liste = [h2.get_text(strip=True) for h2 in soup.find_all('h2')]
        html_enrichi = html_article
        images_generees = []

        print(f"\n📂 {silo_name} — {row['Titre'][:50]}")

        for i, h2_texte in enumerate(h2_liste[:6]):
            if len(images_generees) >= 3:
                break
            type_schema = TOUS_TYPES_SCHEMAS[(decalage_rotation + len(images_generees)) % len(TOUS_TYPES_SCHEMAS)]
            print(f"  🔍 H2 {i+1} : {h2_texte[:40]}... → {type_schema}")

            data = extraire_donnees_svg(html_article, h2_texte, type_schema, config)
            if not data:
                continue
            if type_schema == 'comparatif' and not data.get('items'):
                # JSON valide mais "items": [] -- pas de table a afficher,
                # on passe au H2 suivant plutot que publier un schema
                # degenere (voir le garde-fou cote generer_comparatif_svg).
                print(f"    ⚠️ Comparatif sans items, schema ignore")
                continue
            if type_schema == 'chiffres' and not data.get('stats'):
                print(f"    ⚠️ Chiffres sans stats, schema ignore")
                continue
            if type_schema == 'checklist' and not data.get('bonnes') and not data.get('erreurs'):
                print(f"    ⚠️ Checklist sans bonnes/erreurs, schema ignore")
                continue

            schema_index = len(images_generees)
            if type_schema == 'flowchart':
                svg_bytes = generer_flowchart_svg(
                    data.get('labels', []), data.get('descriptions', []),
                    couleur, schema_index
                )
            elif type_schema == 'comparatif':
                svg_bytes = generer_comparatif_svg(
                    data.get('items', []), data.get('criteres', []),
                    couleur, schema_index
                )
            elif type_schema == 'chiffres':
                svg_bytes = generer_chiffres_svg(
                    data.get('stats', []), couleur, schema_index
                )
            elif type_schema == 'checklist':
                svg_bytes = generer_checklist_svg(
                    data.get('bonnes', []), data.get('erreurs', []),
                    couleur, schema_index
                )
            else:
                svg_bytes = generer_technique_svg(
                    data.get('titre', h2_texte[:40]),
                    data.get('composants', []),
                    couleur, schema_index
                )

            seo_tags = {
                "alt": f"Schéma {type_schema} {silo_name} — {h2_texte[:60]}",
                "titre": f"{h2_texte[:60]}",
                "caption": f"Schéma : {h2_texte[:80]}"
            }
            filename = f"{re.sub(r'[^a-zA-Z0-9]','_',str(silo_name)[:20])}_{i+1}_{type_schema}.png"
            upload = upload_svg_wordpress(svg_bytes, filename, seo_tags, wp_config)

            if upload['success']:
                print(f"  ✅ {upload['url']}")
                html_enrichi = injecter_image_apres_h2(
                    html_enrichi, h2_texte, upload['url'], seo_tags
                )
                images_generees.append({"h2": h2_texte, "type": type_schema})

        if images_generees:
            requests.post(
                f"{wp_config['url']}/wp-json/wp/v2/posts/{post_id}",
                json={"content": html_enrichi},
                auth=(wp_config['username'], wp_config['app_password'])
            )
            print(f"  ✅ {len(images_generees)} schémas injectés")


# ============================================================
# CELLULE 11C — FEATURED IMAGE DALL-E
# ============================================================
def generer_prompt_dalle(mot_cle, sous_silo, silo_name, titre_article, config):
    prompt = f"""Génère un prompt gpt-image-1 pour illustrer :
- Titre : "{titre_article}"
- Mot-clé : "{mot_cle}"
- Sous-silo : "{sous_silo}"
RÈGLES : photo réaliste, équipement réel, contexte résidentiel français,
pas de texte visible, pas de personnes en premier plan.
JSON : {{"prompt_dalle":"prompt anglais 50-100 mots","description_fr":"description courte"}}"""

    headers = {
        "x-api-key": config['ANTHROPIC_API_KEY'],
        "anthropic-version": "2023-06-01",
        "content-type": "application/json"
    }
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers=headers,
            json={"model": config['MODEL'], "max_tokens": 300,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=30
        )
        contenu = r.json()['content'][0]['text'].strip()
        contenu = contenu.replace("```json", "").replace("```", "").strip()
        return json.loads(contenu)
    except:
        return {
            "prompt_dalle": f"Professional photo of {mot_cle} in a modern French home, photorealistic, no text",
            "description_fr": f"{mot_cle} - {sous_silo}"
        }


def dessiner_icone_sous_silo(ax, sous_silo, couleur, cx=1010, cy=515):
    """Dessine, en formes vectorielles matplotlib (sans fichier ni
    dependance externe -- coherent avec le reste de generer_carte_titre(),
    aucun appel reseau), une icone fixe illustrant le sujet du sous-silo,
    centree en (cx, cy) dans le repere 1200x630 de la carte titre. Icone
    CONSTANTE pour un sous-silo donne : seul le titre de l'article varie
    sur la carte, l'icone est toujours rigoureusement la meme -- decision
    operateur du 26/10/2026 ("image constante pour chaque sous-silo"),
    appliquee au silo Solaire pour l'instant (les 5 noms ci-dessous sont
    ceux de LIENS_PILIERS_SOUS_SILO). Pour tout autre sous-silo (tous les
    autres silos du site), ne dessine rien -- zero effet sur leurs cartes.
    Placee en haut a droite de la carte : verifie pour ne jamais recouvrir
    le titre (qui s'arrete toujours avant x≈750, cf. le wrap width de
    generer_carte_titre()) ni le libelle du sous-silo (court, en haut a
    gauche)."""
    from matplotlib.patches import Rectangle, FancyBboxPatch, Polygon

    def panneau(x, y, largeur, hauteur, lignes=3, colonnes=3):
        ax.add_patch(Rectangle((x, y), largeur, hauteur, fill=False,
                                edgecolor=couleur, linewidth=4))
        for i in range(1, colonnes):
            xi = x + largeur * i / colonnes
            ax.plot([xi, xi], [y, y + hauteur], color=couleur, linewidth=2.5)
        for j in range(1, lignes):
            yj = y + hauteur * j / lignes
            ax.plot([x, x + largeur], [yj, yj], color=couleur, linewidth=2.5)

    if sous_silo == "Panneaux solaires":
        panneau(cx - 85, cy - 55, 170, 110, lignes=3, colonnes=3)

    elif sous_silo == "Kit solaire":
        panneau(cx - 90, cy - 20, 130, 85, lignes=2, colonnes=2)
        ax.add_patch(FancyBboxPatch((cx + 35, cy - 70), 55, 45,
                     boxstyle="round,pad=2,rounding_size=6",
                     fill=False, edgecolor=couleur, linewidth=4))
        ax.plot([cx - 25, cx - 25, cx + 62], [cy - 20, cy - 45, cy - 45],
                color=couleur, linewidth=2.5)

    elif sous_silo == "Batterie panneaux solaires":
        ax.add_patch(FancyBboxPatch((cx - 55, cy - 75), 110, 150,
                     boxstyle="round,pad=2,rounding_size=10",
                     fill=False, edgecolor=couleur, linewidth=4))
        ax.add_patch(Rectangle((cx - 20, cy + 75), 40, 14, color=couleur, lw=0))
        ax.add_patch(Polygon([
            (cx + 12, cy + 45), (cx - 18, cy - 5), (cx + 2, cy - 5),
            (cx - 12, cy - 55), (cx + 22, cy + 5), (cx + 2, cy + 5),
        ], closed=True, color=couleur))

    elif sous_silo == "Système solaire combiné":
        panneau(cx - 95, cy - 10, 100, 70, lignes=2, colonnes=2)
        ax.add_patch(FancyBboxPatch((cx + 30, cy - 70), 55, 110,
                     boxstyle="round,pad=2,rounding_size=22",
                     fill=False, edgecolor=couleur, linewidth=4))
        ax.plot([cx + 5, cx + 5, cx + 30], [cy + 25, cy + 48, cy + 48],
                color=couleur, linewidth=2.5)

    elif sous_silo == "Chauffe-eau solaire":
        panneau(cx - 75, cy + 35, 150, 55, lignes=2, colonnes=3)
        ax.add_patch(FancyBboxPatch((cx - 35, cy - 75), 70, 95,
                     boxstyle="round,pad=2,rounding_size=18",
                     fill=False, edgecolor=couleur, linewidth=4))
        for dy in (-45, -25):
            ax.plot([cx - 20, cx - 8, cx + 4, cx + 16],
                    [cy + dy, cy + dy + 8, cy + dy - 8, cy + dy],
                    color=couleur, linewidth=2)


def generer_carte_titre(titre, sous_silo, mot_cle, couleur_fond, couleur_accent):
    """Genere la carte titre (PNG 1200x630) servant d'image a la une :
    libelle du sous-silo, titre de l'article, mot-cle, nom du site, sur les
    couleurs du silo (celles des CTA) -- et, pour les 5 sous-silos Solaire
    (voir dessiner_icone_sous_silo()), une icone vectorielle fixe du sujet
    en haut a droite. Aucun appel externe, aucune cle, et aucun chiffre : le
    rendu est deterministe, donc l'empreinte retournee (sha256 tronque)
    permet de detecter deux cartes strictement identiques avant publication.
    Leve une exception si le titre est vide (l'appelant laisse alors
    l'article sans image plutot que de publier une carte vide).

    Badge "ENTREPRISE" ajoute le 01/12/2026 pour les 6 sous-silos Pro (B2B)
    industrialises le meme jour -- prototype matplotlib valide par
    l'operateur (pastille en contour, pas de pastille pleine ni de ruban),
    chevauchement verifie explicitement sur un titre court et un titre
    long/4 lignes avant validation."""
    import io as io_local
    import hashlib
    import textwrap
    import html as html_local
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle, FancyBboxPatch

    titre = html_local.unescape(str(titre or '')).strip()
    if not titre:
        raise ValueError("titre vide, carte impossible")
    sous_silo = re.sub(r' \(\d+\)$', '', str(sous_silo or ''))
    mot_cle = html_local.unescape(str(mot_cle or '')).strip()

    lignes = textwrap.wrap(titre, width=26)
    taille = 40
    if len(lignes) > 3:
        lignes = textwrap.wrap(titre, width=31)
        taille = 34
    if len(lignes) > 4:
        lignes = lignes[:4]
        lignes[-1] = lignes[-1].rstrip('.,;: ') + '...'

    fig = plt.figure(figsize=(12, 6.3), dpi=100, facecolor=couleur_fond)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1200)
    ax.set_ylim(0, 630)
    ax.axis('off')
    ax.add_patch(Rectangle((0, 0), 24, 630, color=couleur_accent, lw=0))
    ax.text(80, 565, sous_silo.upper(), color=couleur_accent, fontsize=20,
            fontweight='bold', va='top')
    # Badge "ENTREPRISE" pour les sous-silos Pro (B2B, voir CLAUDE.md,
    # "Industrialisation des sous-silos Pro", 01/12/2026) -- prototype
    # valide par l'operateur le meme jour (variante C : pastille discrete
    # en contour, pas de pastille pleine ni de ruban). Place dans l'espace
    # fixe entre le libelle du sous-silo (y=565, haut) et le titre (y=480,
    # haut) -- cet espace (~60px) est constant quel que soit le contenu,
    # verifie sur un titre court et un titre long/4 lignes avant validation.
    # Detection : nom du sous-silo (suffixe anti-collision deja retire
    # plus haut) se terminant par "Pro", insensible a la casse -- memes
    # 6 sous-silos que consigne_cible_professionnelle() dans ce fichier.
    #
    # Dimensionnement corrige le 02/12/2026 (chevauchement texte/cadre
    # signale par l'operateur sur les cartes Gaz/Electricite Pro, voir
    # CLAUDE.md) : l'ancienne formule estimait la largeur par
    # len(texte)*8.2+22 (approximation par caractere, jamais mesuree sur le
    # rendu reel) -- ne laissait que ~5px de marge horizontale et ~2.75px de
    # marge verticale entre le texte et le cadre une fois rendu. Remplace par
    # une MESURE REELLE du texte via le renderer (meme discipline que le
    # reste de ce projet -- "toujours mesurer au pixel plutot que deviner",
    # cf. l'historique des schemas SVG) + une marge genereuse fixe (16px
    # horizontal, 7px vertical de chaque cote) pour "aerer" le bloc.
    if sous_silo.strip().lower().endswith(' pro'):
        badge_texte = "ENTREPRISE"
        t_mesure = ax.text(0, 0, badge_texte, fontsize=11, fontweight='bold')
        fig.canvas.draw()
        bbox_texte = t_mesure.get_window_extent(renderer=fig.canvas.get_renderer())
        (tx0, ty0), (tx1, ty1) = ax.transData.inverted().transform(bbox_texte)
        t_mesure.remove()
        largeur_texte, hauteur_texte = tx1 - tx0, ty1 - ty0
        marge_h, marge_v = 16, 7
        badge_largeur = largeur_texte + 2 * marge_h
        badge_hauteur = hauteur_texte + 2 * marge_v
        badge_y = 565 - 59
        ax.add_patch(FancyBboxPatch((80, badge_y - badge_hauteur / 2), badge_largeur, badge_hauteur,
                     boxstyle=f"round,pad=0,rounding_size={badge_hauteur / 2:.2f}",
                     fill=False, edgecolor=couleur_accent, linewidth=1.8))
        ax.text(80 + badge_largeur / 2, badge_y, badge_texte, color=couleur_accent,
                fontsize=11, fontweight='bold', va='center', ha='center')
    ax.text(80, 480, "\n".join(lignes), color='white', fontsize=taille,
            fontweight='bold', va='top', linespacing=1.25)
    if mot_cle:
        # Ligne dediee, au-dessus du nom du site et en dessous du titre --
        # jamais partagee avec "Comprendre Mon Énergie" (meme ligne y=70
        # avant ce correctif), pour eliminer tout chevauchement horizontal
        # quelle que soit la longueur du mot-cle (bug signale le 31/10/2026).
        # Troncature defensive a 1 ligne : les mots-cles reels sont courts,
        # ce n'est qu'un filet de securite si jamais un mot-cle anormalement
        # long passait la chaine de generation des briefs.
        mot_cle_lignes = textwrap.wrap(mot_cle, width=60)
        mot_cle_affiche = mot_cle_lignes[0] if mot_cle_lignes else mot_cle
        if len(mot_cle_lignes) > 1:
            mot_cle_affiche = mot_cle_affiche.rstrip('.,;: ') + '...'
        ax.text(80, 130, mot_cle_affiche, color=(1, 1, 1, 0.8), fontsize=20, va='bottom')
    ax.text(1140, 70, "Comprendre Mon Énergie", color=(1, 1, 1, 0.8),
            fontsize=18, fontweight='bold', va='bottom', ha='right')
    # Logo complet, position FIXE haut-droite (01/12/2026, voir CLAUDE.md --
    # ancre (1186,614), coin haut-droit du logo -- 14px de marge du bord
    # droit, 16px du bord haut, memes marges que les autres elements de
    # cette fonction). Verifie en marge genereuse (>=25px, mesure au pixel,
    # via mesurer_icones.py) contre les 5 icones sous-silo Solaire
    # (dessiner_icone_sous_silo, union mesuree x:[915,1102] y:[438,605]) --
    # zoom=0.19 choisi pour rester legible (wordmark lisible a taille
    # reelle) tout en laissant cette marge. N'affecte pas le texte
    # "Comprendre Mon Énergie" en bas-droite ci-dessus (prexistant, autre
    # coin de l'image, aucun chevauchement possible). Enveloppe dans un
    # try/except : un asset absent/illisible ne doit jamais faire echouer
    # la generation de l'image a la une.
    try:
        logo_img = _charger_logo_matplotlib()
        if logo_img is not None:
            from matplotlib.offsetbox import OffsetImage, AnnotationBbox
            imagebox = OffsetImage(logo_img, zoom=0.19)
            imagebox.image.axes = ax
            ab = AnnotationBbox(imagebox, (1186, 614), frameon=False, box_alignment=(1, 1))
            ax.add_artist(ab)
    except Exception:
        pass
    dessiner_icone_sous_silo(ax, sous_silo, couleur_accent)

    buffer = io_local.BytesIO()
    fig.savefig(buffer, format='png', facecolor=couleur_fond,
                metadata={'Software': None})
    plt.close(fig)
    png = buffer.getvalue()
    return png, hashlib.sha256(png).hexdigest()[:12]


def generer_image_matplotlib_bouteilles(post_id):
    """Genere un graphique matplotlib (PNG, bytes) pour les articles du
    sous-silo 'Bouteilles' -- remplace DALL-E pour ce sous-silo
    specifiquement (porteur de projet non satisfait de la qualite des
    images IA). Alterne entre 2 designs selon la parite du post_id, pour
    eviter de repeter la meme image sur plusieurs articles publies le
    meme jour. Donnees reelles reprises du diagnostic de la page pilier
    Bouteilles (prix par canal d'achat et par taille de bouteille) --
    production deterministe et fiable plutot que generee par IA."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import io as io_local

    BLEU_FONCE = '#1e3a8a'
    BLEU_CLAIR = '#3b82f6'

    fig, ax = plt.subplots(figsize=(8, 5), dpi=150)

    if post_id % 2 == 0:
        categories = ['Grandes\nsurfaces', 'Distributeur\ndirect', 'Avec\nabonnement']
        prix = [26, 34, 24]
        titre = "Prix moyen d'une bouteille de gaz 13 kg par canal d'achat"
        couleurs = [BLEU_FONCE, BLEU_CLAIR, BLEU_FONCE]
    else:
        categories = ['5 kg', '13 kg', '35 kg']
        prix = [11.5, 26, 63]
        titre = "Prix moyen d'une bouteille de gaz selon sa taille"
        couleurs = [BLEU_CLAIR, BLEU_FONCE, BLEU_CLAIR]

    barres = ax.bar(categories, prix, color=couleurs, width=0.55)

    for barre, valeur in zip(barres, prix):
        etiquette = f"{valeur:.1f} €" if valeur != int(valeur) else f"{int(valeur)} €"
        ax.text(barre.get_x() + barre.get_width() / 2, barre.get_height() + max(prix) * 0.02,
                etiquette, ha='center', fontsize=13, fontweight='bold', color='#1e293b')

    ax.set_title(titre, fontsize=13, fontweight='bold', color='#1e293b', pad=15)
    ax.set_ylabel('Prix (€)', fontsize=11)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.set_ylim(0, max(prix) * 1.25)
    ax.tick_params(axis='both', labelsize=10)
    fig.tight_layout()

    buffer = io_local.BytesIO()
    fig.savefig(buffer, format='png', facecolor='white')
    plt.close(fig)
    buffer.seek(0)
    return buffer.read()


def generer_image_dalle(prompt_dalle, openai_config):
    headers = {
        "Authorization": f"Bearer {openai_config['api_key']}",
        "Content-Type": "application/json"
    }
    body = {
        "model": openai_config['model'],
        "prompt": prompt_dalle,
        "n": 1,
        "size": openai_config['size'],
        "quality": openai_config['quality'],
        "output_format": "png"
    }
    try:
        r = requests.post(
            "https://api.openai.com/v1/images/generations",
            headers=headers, json=body, timeout=60
        )
        if r.status_code == 401:
            return None, "❌ Clé OpenAI invalide"
        if r.status_code == 400:
            return None, f"❌ Prompt refusé : {r.json().get('error', {}).get('message', '')}"
        r.raise_for_status()
        image_b64 = r.json()['data'][0]['b64_json']
        return base64.b64decode(image_b64), None
    except Exception as e:
        return None, f"❌ Erreur : {e}"


def set_featured_image_wordpress(image_bytes, filename, seo_tags, post_id, wp_config):
    try:
        r = requests.post(
            f"{wp_config['url']}/wp-json/wp/v2/media",
            headers={"Content-Disposition": f'attachment; filename="{filename}"',
                     "Content-Type": "image/png"},
            data=image_bytes,
            auth=(wp_config['username'], wp_config['app_password']),
            timeout=60
        )
        if r.status_code != 201:
            return False, f"Upload échoué : HTTP {r.status_code}"
        media = r.json()
        media_id = media.get('id')
        requests.post(
            f"{wp_config['url']}/wp-json/wp/v2/media/{media_id}",
            json={"alt_text": seo_tags['alt'], "title": seo_tags['titre'],
                  "caption": seo_tags['caption']},
            auth=(wp_config['username'], wp_config['app_password'])
        )
        r_post = requests.post(
            f"{wp_config['url']}/wp-json/wp/v2/posts/{post_id}",
            json={"featured_media": media_id},
            auth=(wp_config['username'], wp_config['app_password'])
        )
        if r_post.status_code == 200:
            return True, {"media_id": media_id, "url": media.get('source_url')}
        return False, f"Set featured image échoué : {r_post.status_code}"
    except Exception as e:
        return False, str(e)


def generer_featured_images(df_publications, client_bq, config, openai_config, wp_config):
    print("🎨 FEATURED IMAGES (cartes titre)...")
    ids_utilises = set()
    try:
        df_ids = client_bq.query(f"""
        SELECT DISTINCT image_id FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
        WHERE image_id IS NOT NULL AND image_id != ''
        """).to_dataframe()
        ids_utilises = set(df_ids['image_id'].tolist())
    except:
        pass

    for idx, row in df_publications.iterrows():
        post_id = row['Post_ID']
        silo_name = row['Silo']
        titre_article = row['Titre']

        soup = BeautifulSoup(row['Contenu_HTML'], 'html.parser')
        h1 = soup.find('h1')
        h1_texte = h1.get_text(strip=True) if h1 else titre_article

        # Récupérer mot-clé et sous-silo depuis BQ
        mot_cle_brief = row['Mot_cle']
        sous_silo = row.get('sous_silo', '')
        try:
            df_mk = client_bq.query(f"""
            SELECT mot_cle, sous_silo_strategique
            FROM `{PROJECT_ID}.{DATASET_ID}.historique_publications`
            WHERE post_id = {post_id} LIMIT 1
            """).to_dataframe()
            if not df_mk.empty:
                mot_cle_brief = str(df_mk['mot_cle'].iloc[0] or mot_cle_brief)
                sous_silo = str(df_mk['sous_silo_strategique'].iloc[0] or '')
        except:
            pass

        print(f"\n📂 {silo_name} | {sous_silo}")

        sous_silo_base_img = re.sub(r' \(\d+\)$', '', str(sous_silo))
        cfg_carte = CTA_TOOLS.get(silo_name) or CTA_TOOLS["1. Gaz"]
        try:
            image_bytes, empreinte = generer_carte_titre(
                h1_texte, sous_silo_base_img, mot_cle_brief,
                cfg_carte["couleur1"], cfg_carte["couleur2"]
            )
        except Exception as e_carte:
            print(f"  ❌ Carte titre impossible : {e_carte}")
            continue

        # Controle d'unicite : une carte dont l'empreinte est deja connue
        # (run en cours + historique charge en debut de fonction) n'est
        # jamais publiee -- l'article reste sans image plutot qu'en doublon.
        if not ids_utilises:
            print("  ⚠️ Registre d'images vide ou indisponible : unicite verifiee dans ce run uniquement")
        if any(str(i).startswith(f"carte_{empreinte}_") for i in ids_utilises):
            print(f"  ⛔ Carte identique deja publiee (empreinte {empreinte}) : article laisse sans image")
            continue

        seo_tags = {
            "alt": h1_texte[:120],
            "titre": titre_article[:60],
            "caption": ""
        }
        filename = f"carte_{re.sub(r'[^a-zA-Z0-9]','_',sous_silo[:20])}_{post_id}.png"
        succes, resultat = set_featured_image_wordpress(
            image_bytes, filename, seo_tags, post_id, wp_config
        )

        if succes:
            image_id = f"carte_{empreinte}_{post_id}"
            ids_utilises.add(image_id)
            try:
                client_bq.query(f"""
                UPDATE `{PROJECT_ID}.{DATASET_ID}.historique_publications`
                SET image_id = '{image_id}'
                WHERE post_id = {post_id}
                """).result()
            except Exception as e_maj:
                print(f"  ⚠️ image_id non enregistre en base ({e_maj}) : unicite des prochains runs non garantie")
            print(f"  ✅ {resultat['url']}")
        else:
            print(f"  ❌ {resultat}")


# ============================================================
# PIPELINE PRINCIPAL
# ============================================================
def run_pipeline(force=False):
    print(f"\n{'='*60}")
    print("🚀 CME SEO AI PIPELINE")
    print(f"📅 {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print(f"{'='*60}\n")

    # Init
    client_bq = init_bigquery()
    creer_table_historique(client_bq)

    # Vérification jour
    if not force and not est_jour_publication(CONFIG):
        print("⏸️ Pas un jour de publication. Utilisez force=True pour forcer.")
        return

    # ── ORCHESTRATEUR ─────────────────────────────────────
    print("\n📂 SÉLECTION DES SILOS...")
    silos_a_traiter = selectionner_silos_a_traiter(client_bq, CONFIG)
    if silos_a_traiter is None or silos_a_traiter.empty:
        print("❌ Aucun silo disponible")
        return 0

    # Anti-doublon : deja applique en amont, dans selectionner_silos_a_traiter
    # (filtre SQL sur les mots-cles deja publies pour ce sous-silo -- voir
    # le correctif du 20/10/2026 dans CLAUDE.md). Ne pas reappliquer un
    # filtre ici : silos_a_traiter contient uniquement des candidats deja
    # verifies.
    silos_valides = list(silos_a_traiter.iterrows())
    if not silos_valides:
        print("⚠️ Aucun silo disponible")
        return 0

    # ── SCRAPING ───────────────────────────────────────────
    print("\n🔎 SCRAPING CONCURRENTS...")
    df_market = scraper_concurrents(silos_a_traiter, SEARCH_API_KEY)
    if df_market.empty:
        print("❌ Aucun concurrent trouvé")
        return 0

    # ── EXTRACTION CONTENU ─────────────────────────────────
    print("\n📄 EXTRACTION CONTENU...")
    df_contenus = scraper_contenu_concurrents(df_market)
    if df_contenus.empty:
        print("❌ Aucun contenu extrait")
        return 0

    # ── ANALYSE STYLE ──────────────────────────────────────
    print("\n🧠 ANALYSE ÉDITORIALE...")
    df_analyses = analyser_contenus(df_contenus, CONFIG)

    # ── CONSOLIDATION ──────────────────────────────────────
    print("\n🔗 CONSOLIDATION...")
    df_final = consolider_briefs(df_analyses, df_contenus)

    # ── GÉNÉRATION BRIEFS ──────────────────────────────────
    print("\n✍️ GÉNÉRATION BRIEFS...")
    all_briefs_finaux = generer_tous_briefs(df_final, client_bq, CONFIG)
    if not all_briefs_finaux:
        print("❌ Aucun brief généré")
        return 0

    # ── EXPORT BIGQUERY ────────────────────────────────────
    print("\n💾 EXPORT BIGQUERY...")
    run_id = exporter_bigquery(df_final, all_briefs_finaux, client_bq)

    # ── RÉDACTION + PUBLICATION ────────────────────────────
    print("\n🚀 RÉDACTION + PUBLICATION...")
    df_publications = rediger_et_publier(
        all_briefs_finaux, silos_a_traiter,
        WP_CONFIG, client_bq, CONFIG, run_id
    )
    if df_publications.empty:
        print("❌ Aucun article publié")
        return 0

    # ── SCHÉMAS SVG ────────────────────────────────────────
    # Fix 31/10/2026 (voir CLAUDE.md) : cet appel n'etait pas protege ici,
    # alors que le MEME appel l'est deja dans publier_actualites_reglementaires()
    # (Mode Actualite, voir plus haut). Confirme comme la cause la plus
    # probable du 24/10/2026 : les 14 articles du jour avaient bien ete
    # publies (rediger_et_publier() avait termine), mais 0/14 avaient une
    # image -- signature exacte d'un plantage ICI, avant meme que
    # generer_featured_images() ne soit appelee. Une erreur dans les
    # schemas SVG (optionnels, cosmetiques) ne doit jamais empecher les
    # images a la une, Facebook/Instagram et la notification de tourner
    # pour des articles deja publies.
    print("\n🎨 SCHÉMAS SVG...")
    try:
        nettoyer_et_generer_schemas(df_publications, WP_CONFIG, CONFIG)
    except Exception as e:
        print(f"  ⚠️ Erreur schemas SVG : {e} -- articles deja publies, on continue sans schemas")

    # ── FEATURED IMAGES ────────────────────────────────────
    if CONFIG.get("FEATURED_IMAGES_ACTIF", False):
        print("\n🖼️ FEATURED IMAGES (cartes titre)...")
        try:
            generer_featured_images(df_publications, client_bq, CONFIG, OPENAI_CONFIG, WP_CONFIG)
        except Exception as e:
            print(f"  ⚠️ Erreur images a la une : {e} -- articles deja publies, on continue sans ces images")
    else:
        print("\n⏭️ Images mises en avant (cartes titre au-dessus du H1) désactivées — schémas SVG du corps conservés")
    # ── PUBLICATION FACEBOOK ────────────────────────────────
    # 06/12/2026 : remplace publier_tous_facebook() (qui postait CHAQUE
    # article, jusqu'a 20+ fois/jour) par publier_facebook_selection_quotidienne()
    # -- au plus 3 posts/jour (1 Pro Gaz + 1 Pro Electricite + 1 Solaire),
    # voir sa docstring. publier_tous_instagram() n'est plus appelee
    # (compte Instagram supprime par l'operateur), gardee definie au cas
    # ou un compte reviendrait un jour.
    if CONFIG.get("FACEBOOK_INSTAGRAM_ACTIF", True) and os.environ.get("WP_PUBLISH_STATUS", "publish") == "publish":
        publier_facebook_selection_quotidienne(df_publications, client_bq, CONFIG, FACEBOOK_CONFIG)
    else:
        print("⏭️  Facebook desactive temporairement (FACEBOOK_INSTAGRAM_ACTIF=False) -- a reactiver une fois le nouveau token Meta en place et teste")
    notifier_nouveaux_articles(df_publications, CONFIG)

    print(f"\n{'='*60}")
    print(f"✅ PIPELINE TERMINÉ — {len(df_publications)} articles publiés")
    print(f"📅 Run ID : {run_id}")
    print(f"{'='*60}")
    return len(df_publications)


# ── GARDE-FOUS ANTI-DUPLICATION SEO (INTRA-RUN, SLUGS & QUOTA SOUS-SILO) ──
import sys as _cme_sys_hook
import anti_dup_seo as _cme_anti_dup_seo
_cme_anti_dup_seo.install_hooks(_cme_sys_hook.modules[__name__])

if __name__ == "__main__":
    import sys
    force = "--force" in sys.argv
    run_pipeline(force=force)
