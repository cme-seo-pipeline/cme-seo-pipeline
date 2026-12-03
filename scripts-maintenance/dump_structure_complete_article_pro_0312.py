"""
CME — Lecture seule : dump complet de la structure HTML top-level du
contenu stocke de l'article Pro "fournisseur-gaz-professionnel-comparatif-
choix" (post_id=15055), suite au diagnostic du meme jour qui a trouve
seulement 6 blocs top-level (1 h2, 1 figure, 3 p, 1 ul) pour 3819 mots --
anormalement peu structure pour expliquer completement pourquoi la
simulation de la logique de pose du mini-formulaire ne trouve aucun
emplacement valide. Affiche chaque bloc top-level avec son tag, sa classe,
et le nombre de mots qu'il contient, pour confirmer si c'est un vrai trait
du contenu genere (quelques tres gros blocs) ou un artefact de parsing.
"""
import sys
import os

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
print(f"Longueur totale du HTML stocke : {len(content_raw)} caracteres\n")

soup = BeautifulSoup(f"<div id='root'>{content_raw}</div>", "html.parser")
root = soup.find("div", id="root")

for i, child in enumerate(root.find_all(recursive=False)):
    texte = child.get_text(" ", strip=True)
    nb_mots = len([m for m in texte.split() if m.strip()])
    classes = " ".join(child.get("class") or [])
    apercu = texte[:90].replace("\n", " ")
    print(f"#{i:3d} <{child.name}> class=\"{classes}\"  mots={nb_mots:5d}  | {apercu}")
