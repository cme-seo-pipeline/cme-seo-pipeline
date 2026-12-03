"""
CME — Lecture seule : inspecte le HTML brut du bloc <ul> geant (3590 mots,
#5 des enfants top-level de .entry-content) trouve dans l'article Pro
post_id=15055 (fournisseur-gaz-professionnel-comparatif-choix) -- suite
du diagnostic du 03/12/2026 sur l'absence de mini-formulaire inline.
Objectif : confirmer si ce <ul> contient reellement des <h2>/<figure>/<p>
imbriques a tort a l'interieur de <li> (symptome d'un <ul> jamais ferme
cote generation de contenu, qui engloutit tout le reste de l'article), ou
si c'est un vrai contenu de liste volontaire et demesure.
"""
import sys
import os
import re

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
from pipeline import WP_CONFIG
import requests
from bs4 import BeautifulSoup

WP_URL = WP_CONFIG["url"]
AUTH = (WP_CONFIG["username"], WP_CONFIG["app_password"])
SLUG = "fournisseur-gaz-professionnel-comparatif-choix"

r = requests.get(f"{WP_URL}/wp-json/wp/v2/posts", params={"slug": SLUG, "context": "edit"}, auth=AUTH, timeout=20)
post = r.json()[0]
content_raw = (post.get("content") or {}).get("raw") or ""

soup = BeautifulSoup(f"<div id='root'>{content_raw}</div>", "html.parser")
root = soup.find("div", id="root")
enfants = root.find_all(recursive=False)
ul_geant = enfants[5]

# Compte les tags "anormaux" imbriqués à l'intérieur de ce <ul> -- des h2/
# figure/p à l'intérieur d'un <ul> sont un signe clair de mauvaise
# fermeture (un <ul>/<li> normal ne contient jamais un <h2> de section).
print(f"Tag du bloc #5 : <{ul_geant.name}>, classe={ul_geant.get('class')}")
print(f"Nombre de <li> directs : {len(ul_geant.find_all('li', recursive=False))}")
print(f"Nombre de <h2> IMBRIQUÉS dans ce <ul> : {len(ul_geant.find_all('h2'))}")
print(f"Nombre de <figure> IMBRIQUÉS dans ce <ul> : {len(ul_geant.find_all('figure'))}")
print(f"Nombre de <p> IMBRIQUÉS dans ce <ul> : {len(ul_geant.find_all('p'))}")
print(f"Nombre de <ul> IMBRIQUÉS (sous-listes) dans ce <ul> : {len(ul_geant.find_all('ul')) - 1}")

print("\n--- Les 5 premiers <h2> trouvés DANS ce <ul> (titres de section 'avalés') ---")
for h2 in ul_geant.find_all('h2')[:5]:
    print(f"  - {h2.get_text(strip=True)}")

# Localise la position brute dans le HTML source : où est le <ul> ouvrant
# qui a tout avalé, et y a-t-il un </ul> de fermeture qui le referme trop
# tard, ou jamais ?
idx_ouverture = content_raw.find("<ul")
print(f"\nPosition du 1er <ul ...> dans le HTML brut : caractère {idx_ouverture}")
print("Contexte autour de cette ouverture (200 car. avant/après) :")
print(content_raw[max(0, idx_ouverture - 50):idx_ouverture + 250])

nb_ul_ouvrants = len(re.findall(r"<ul[\s>]", content_raw))
nb_ul_fermants = content_raw.count("</ul>")
print(f"\nNombre total de '<ul' ouvrants dans le HTML brut : {nb_ul_ouvrants}")
print(f"Nombre total de '</ul>' fermants dans le HTML brut : {nb_ul_fermants}")
