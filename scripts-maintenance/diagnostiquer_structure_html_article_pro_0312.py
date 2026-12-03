"""
CME — Diagnostic lecture seule : pourquoi l'article Pro
"fournisseur-gaz-professionnel-comparatif-choix" (post_id=15055, sous-silo
Contrat Gaz Pro, 3819 mots -- largement au-dessus du seuil habituel
d'insertion du mini-formulaire inline) semble ne recevoir AUCUN
mini-formulaire, alors que le mot-comptage seul ne l'explique pas.

Reimplemente en Python, a l'identique, la logique du bloc JS de
cme-cta-progressifs.php (demarrer(), boucle de pose du mini-formulaire
"contact", lignes ~1312-1349) sur le contenu REEL stocke de cet article
(?context=edit, pas la page live/cache) : enfants effectifs de
.entry-content (BeautifulSoup, pas une regex sur du HTML imbrique -- meme
principe que partout ailleurs dans ce projet), comptage de mots par
element, seuils de pose (prochainSeuilContact), et les memes gardes
(tag qualifiant P/UL/OL/TABLE/FIGURE/BLOCKQUOTE, element suivant non vide,
>=120 mots restants). But : determiner si la structure HTML reelle de CET
article (beaucoup de <figure> de schema entre des <h2>, peu de <p> ?)
empeche structurellement toute pose, ou si au contraire des positions
valides existent (auquel cas le probleme est ailleurs -- cache, JS runtime,
timing de visite -- pas la structure du contenu).

Lecture seule integrale.
"""
import re
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
try:
    from pipeline import WP_CONFIG
except Exception as e:
    sys.exit(f"❌ Import de pipeline/pipeline.py impossible : {e}")

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError as e:
    sys.exit(f"❌ Dependance manquante : {e}")

if not WP_CONFIG.get("app_password"):
    sys.exit("❌ WP_APP_PASSWORD manquant dans l'environnement")

WP_URL = WP_CONFIG["url"]
AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])
SLUG = "fournisseur-gaz-professionnel-comparatif-choix"

MAX_FORMULAIRES_CONTACT = 7
MOTS_FIN_MIN = 120
TAGS_QUALIFIANTS = {"p", "ul", "ol", "table", "figure", "blockquote"}


def prochain_seuil_contact(poses):
    if poses < 5:
        return 300 + poses * 200
    return 1100 + (poses - 4) * 400


def mots(el):
    texte = el.get_text(" ", strip=True)
    return len([m for m in texte.split() if m.strip()])


def est_cta(el):
    # Reprend estCta() : un noeud deja marque comme notre mini-formulaire
    # (classe cme-cta60) -- jamais le cas sur du contenu fraichement
    # recupere depuis l'API (ces noeuds sont injectes cote client, jamais
    # ecrits dans post_content), gardé ici pour fidélité au JS original.
    classes = el.get("class") or []
    return "cme-cta60" in classes or "cme-comp" in classes


def est_vide(el):
    return not el.get_text(strip=True) and not el.find("img")


def enfants_effectifs(zone):
    """Reprend enfantsEffectifs() : 'déplie' les blocs Colonnes Gutenberg
    (wp-block-columns > wp-block-column) en traitant les enfants de chaque
    colonne comme des enfants directs de la liste retournée, dans l'ordre."""
    resultat = []
    for child in zone.find_all(recursive=False):
        classes = child.get("class") or []
        if "wp-block-columns" in classes:
            for col in child.find_all(recursive=False):
                col_classes = col.get("class") or []
                if "wp-block-column" in col_classes:
                    resultat.extend(col.find_all(recursive=False))
                else:
                    resultat.append(col)
        else:
            resultat.append(child)
    return resultat


def main():
    r = requests.get(
        f"{WP_URL}/wp-json/wp/v2/posts",
        params={"slug": SLUG, "context": "edit"},
        auth=AUTH,
        timeout=20,
    )
    if r.status_code != 200 or not r.json():
        sys.exit(f"❌ Impossible de recuperer l'article (HTTP {r.status_code})")
    post = r.json()[0]
    content_raw = (post.get("content") or {}).get("raw") or (post.get("content") or {}).get("rendered") or ""

    # .entry-content n'existe pas dans le contenu stocké brut (c'est une
    # classe appliquée par le thème autour de post_content au rendu) --
    # on enveloppe donc le HTML stocké dans un conteneur équivalent pour
    # appliquer exactement la même logique de parcours.
    soup = BeautifulSoup(f"<div class='entry-content'>{content_raw}</div>", "html.parser")
    zone = soup.find("div", class_="entry-content")

    enfants = enfants_effectifs(zone)
    print(f"post_id=15055, slug={SLUG}")
    print(f"Nombre d'enfants effectifs de .entry-content : {len(enfants)}")
    print("\nRépartition par tag :")
    from collections import Counter
    cpt = Counter(e.name for e in enfants)
    for tag, n in cpt.most_common():
        qualif = "QUALIFIANT" if tag in TAGS_QUALIFIANTS else ""
        print(f"  {tag:12s} x{n:3d}  {qualif}")

    # Simule la boucle de pose, à l'identique du JS.
    total_mots_vus = 0
    poses = 0
    log_poses = []
    for i, el in enumerate(enfants):
        if est_cta(el):
            continue
        total_mots_vus += mots(el)
        if poses >= MAX_FORMULAIRES_CONTACT:
            break
        seuil = prochain_seuil_contact(poses)
        if total_mots_vus < seuil:
            continue
        if el.name not in TAGS_QUALIFIANTS:
            log_poses.append((i, el.name, total_mots_vus, seuil, "REJETE : tag non qualifiant"))
            continue
        suivant = enfants[i + 1] if i + 1 < len(enfants) else None
        if suivant is None or est_cta(suivant) or est_vide(suivant):
            log_poses.append((i, el.name, total_mots_vus, seuil, "REJETE : suivant absent/CTA/vide"))
            continue
        # apres[i] : mots restants après cet élément avant la fin (approx,
        # pas de CTA déjà existant dans du contenu brut jamais encore posé).
        apres = sum(mots(e) for e in enfants[i + 1:] if not est_cta(e))
        if apres < MOTS_FIN_MIN:
            log_poses.append((i, el.name, total_mots_vus, seuil, f"REJETE : seulement {apres} mots restants (<{MOTS_FIN_MIN})"))
            continue
        poses += 1
        log_poses.append((i, el.name, total_mots_vus, seuil, f"✅ POSE #{poses} (avant <{suivant.name}>)"))

    print(f"\nTotal mots comptés par la simulation : {total_mots_vus}")
    print(f"Nombre de poses simulées : {poses}")
    print("\nJournal détaillé (slot franchis/rejetés) :")
    for idx, tag, vus, seuil, verdict in log_poses:
        print(f"  enfant#{idx:3d} <{tag:10s}> mots_vus={vus:5d} seuil={seuil:5d}  {verdict}")

    if poses == 0:
        print("\n⚠️  AUCUNE pose simulée -- la structure du contenu empêche")
        print("    structurellement toute insertion (cause probable trouvée).")
    else:
        print(f"\n✅ La simulation prédit {poses} pose(s) -- la structure du contenu")
        print("   N'EXPLIQUE PAS l'absence observée en live. Cause probable :")
        print("   cache de page, timing de visite (article très récent), ou un")
        print("   problème d'exécution JS en conditions réelles (non reproductible")
        print("   par cette simulation statique, qui ne rejoue pas le JS lui-même).")


if __name__ == "__main__":
    main()
