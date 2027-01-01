#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Garde-fous anti-duplication SEO (inter-runs, lots partiels et jumeaux intra-run) :
1. Déduction SQL par sous-silo des articles déjà publiés aujourd'hui (Europe/Paris).
2. Élargissement GSC (LIMIT 25) avec filtrage lexical entre les 2 mots-clés d'un même sous-silo.
3. Mémoire intra-run (_CME_SESSION_BRIEFS + RLock) pour que l'article (2) voie immédiatement l'article (1).
4. Détection déterministe par jetons résiduels (hors nom du sous-silo) + collision de slug,
   régénération complète du brief (titre + slug + H2 + FAQ) sur un angle orthogonal,
   et nettoyage des guillemets parasites ("Titre...).
"""
import inspect
import os
import re
import threading
import unicodedata

QUOTA_ALREADY_MET = False
_CME_BRIEF_LOCK = threading.RLock()
_CME_SESSION_BRIEFS = []
_CME_LAST_CONTEXTE = {}
_CME_HISTORY_CACHE = {}

STOP_WORDS_FR = {
    "le", "la", "les", "un", "une", "des", "de", "du", "d", "l", "et", "ou", "vs", "versus",
    "en", "au", "aux", "a", "pour", "par", "sur", "dans", "avec", "sans", "sous", "chez",
    "entre", "comment", "quel", "quelle", "quels", "quelles", "quoi", "qui", "que", "ce",
    "cet", "cette", "ces", "son", "sa", "ses", "votre", "vos", "notre", "nos", "mon", "ma",
    "mes", "tout", "tous", "toute", "toutes", "savoir", "comprendre", "guide", "complet",
    "ultime", "decryptage", "decrypter", "analyse", "analyser", "strategie", "officiel",
    "officielle", "officiels", "officielles", "vrai", "vraie", "vrais", "vraies", "bien",
    "mieux", "plus", "moins", "faut", "il", "est", "sont", "etre", "avoir", "faire",
    "maximiser", "optimiser", "obtenir", "choisir", "impact", "france",
}

INVARIANT_S_X = {
    "gaz", "bois", "mois", "choix", "prix", "taux", "frais", "refus", "recours",
    "acces", "proces", "devis", "cumul", "cesi", "pac", "plus", "moins", "hors", "vers",
}

INTENT_CANON = {
    "prime": "aide",
    "subvention": "aide",
    "mpr": "aide",
    "bareme": "cout",
    "tarif": "cout",
    "tarifaire": "cout",
    "grille": "cout",
    "montant": "cout",
    "prix": "cout",
    "devis": "cout",
    "budget": "cout",
}

ANGLES_ORTHOGONAUX = [
    ("dimensionnement", "Dimensionnement technique et calcul de puissance selon la surface (100 m², 150 m²) et le DPE"),
    ("entretien_pannes", "Entretien obligatoire, pannes fréquentes, durée de vie réelle et coûts de maintenance"),
    ("comparatif_alt", "Comparatif technique et financier chiffré face à une solution alternative concurrente"),
    ("maison_ancienne", "Contraintes techniques de pose en rénovation de maison ancienne (passoire DPE F/G, bâti existant)"),
    ("demarches_refus", "Démarches administratives, contrôle RGE, pièces du dossier et recours en cas de refus ou blocage"),
    ("rentabilite_amort", "Rentabilité réelle, temps d'amortissement chiffré et économies nettes sur la facture annuelle"),
    ("pieges_garanties", "Vérification technique avant signature, malfaçons à éviter et garanties obligatoires de l'installateur"),
    ("rendement_climat", "Rendement réel par grand froid ou faible ensoleillement (SCOP, kWc, zone climatique H1/H2) et réglages"),
]


def reset_session_state():
    global QUOTA_ALREADY_MET
    with _CME_BRIEF_LOCK:
        QUOTA_ALREADY_MET = False
        _CME_SESSION_BRIEFS.clear()
        _CME_LAST_CONTEXTE.clear()
        _CME_HISTORY_CACHE.clear()


def base_sous_silo(sous_silo: str) -> str:
    return re.sub(r"\s*\(\d+\)\s*$", "", str(sous_silo or "")).strip()


def nettoyer_champ_brief(val: str) -> str:
    """Supprime les guillemets parasites en debut/fin sans alterer MaPrimeRenov'."""
    s = str(val or "").strip()
    if not s:
        return ""
    s = re.sub(r"^\*{1,3}\s*|\s*\*{1,3}$", "", s).strip()
    # Si entoure par la meme paire d'apostrophes simples '...'
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        s = s[1:-1].strip()
    # Retirer tous guillemets doubles / chevrons / backticks en tete et en queue
    s = re.sub(r'^[\s"«»“”`]+', "", s)
    s = re.sub(r'[\s"«»“”`]+$', "", s)
    # Retirer une apostrophe simple uniquement en toute premiere position
    s = re.sub(r"^'+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _sans_accents_lower(texte: str) -> str:
    t = str(texte or "").lower().replace("œ", "oe").replace("æ", "ae")
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def _stem_fr(tok: str) -> str:
    if len(tok) <= 3 or tok in INVARIANT_S_X or tok.isdigit():
        return tok
    if tok.endswith("eaux"):
        return tok[:-1]
    if tok.endswith("aux") and tok not in ("taux", "faux", "chaux"):
        return tok[:-3] + "al"
    if tok[-1] in ("s", "x"):
        return tok[:-1]
    return tok


def _canonicaliser_expressions(t: str) -> str:
    t = re.sub(r"\bpompes?\s+a\s+chaleur\b", " pac ", t)
    t = re.sub(r"\bchauffe[\s\-]+eaux?\s+solaires?\b", " cesi ", t)
    t = re.sub(r"\bpanneaux?\s+solaires?\s+photovoltaiques?\b", " panneau solaire ", t)
    t = re.sub(r"\bphotovoltaiques?\b", " solaire ", t)
    t = re.sub(r"\bautoconsommation\b", " autoconso ", t)
    t = re.sub(r"\bmaprimerenov\b", " mpr ", t)
    return t


def extraire_jetons(texte: str) -> list:
    t = _canonicaliser_expressions(_sans_accents_lower(nettoyer_champ_brief(texte)))
    raw_toks = re.findall(r"[a-z0-9]+", t)
    out = []
    for tok in raw_toks:
        if re.fullmatch(r"202[0-9]|203[0-5]", tok):
            continue
        if re.fullmatch(r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])", tok):
            continue
        if tok in STOP_WORDS_FR or len(tok) <= 1:
            continue
        st = _stem_fr(tok)
        if st not in STOP_WORDS_FR and len(st) > 1:
            out.append(st)
    return out


def jetons_contexte_sous_silo(sous_silo: str) -> set:
    b = base_sous_silo(sous_silo)
    ctx = set(extraire_jetons(b))
    if "pac" in ctx:
        ctx.update({"pac", "pompe", "chaleur", "air", "eau"})
    if "cesi" in ctx or ("chauffe" in ctx and "solaire" in ctx):
        ctx.update({"cesi", "chauffe", "eau", "solaire"})
    if "panneau" in ctx and "solaire" in ctx:
        ctx.update({"panneau", "solaire"})
    if "euro" in ctx:
        ctx.update({"1", "un", "euro"})
    return ctx


def extraire_jetons_residuels(texte: str, sous_silo: str, map_intent: bool = False) -> set:
    ctx = jetons_contexte_sous_silo(sous_silo)
    res = set()
    for tok in extraire_jetons(texte):
        if tok in ctx:
            continue
        if map_intent:
            tok = INTENT_CANON.get(tok, tok)
            if tok in ctx:
                continue
        res.add(tok)
    return res


def extraire_slug_url(url_ou_slug: str) -> str:
    s = str(url_ou_slug or "").strip().rstrip("/")
    if not s:
        return ""
    seg = s.split("/")[-1].lower().strip()
    # Retirer un suffixe de collision de date -MMDD (ex: -0101, -1231)
    seg = re.sub(r"-(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])$", "", seg)
    return seg


def construire_slug_propre(titre: str, mot_cle: str, sous_silo: str, to_slug_fn) -> str:
    source = nettoyer_champ_brief(titre) or nettoyer_champ_brief(mot_cle)
    source = re.sub(r"\s*[:\-–—|]\s*", " ", source)
    raw_slug = to_slug_fn(source)
    raw_slug = extraire_slug_url(raw_slug)
    parts = [p for p in raw_slug.split("-") if p and p not in ("le", "la", "les", "de", "des", "du", "et", "en", "au", "aux", "un", "une", "pour", "sur", "dans")]
    if len(parts) > 8:
        parts = parts[:8]
    slug = "-".join(parts)[:68].strip("-")
    return slug or to_slug_fn(base_sous_silo(sous_silo) + "-guide")


def _metrics(a: set, b: set):
    if not a or not b:
        return 0.0, 0.0, 0
    inter = len(a & b)
    if inter == 0:
        return 0.0, 0.0, 0
    jacc = inter / float(len(a | b))
    over = inter / float(min(len(a), len(b)))
    return jacc, over, inter


def detecter_collision_sujet(cand: dict, sous_silo: str, references: list) -> tuple:
    """
    Retourne (True, raison, ref_dict) si cand chevauche une reference (intra-run ou historique 90j),
    sinon (False, "", None).
    """
    ss_base = base_sous_silo(sous_silo)
    c_titre = nettoyer_champ_brief(cand.get("titre_seo") or cand.get("titre") or "")
    c_kw = nettoyer_champ_brief(cand.get("mot_cle_principal") or cand.get("mot_cle") or "")
    c_slug = extraire_slug_url(cand.get("slug_article") or cand.get("url_wp") or cand.get("url") or "")

    c_titre_norm = " ".join(extraire_jetons(c_titre))
    c_kw_norm = " ".join(extraire_jetons(c_kw))

    c_r_kw = extraire_jetons_residuels(c_kw, ss_base, map_intent=False)
    c_r_title = extraire_jetons_residuels(c_titre, ss_base, map_intent=False)
    c_r_slug = extraire_jetons_residuels(c_slug.replace("-", " "), ss_base, map_intent=False) if c_slug else set()
    c_r_all = c_r_title | c_r_kw

    c_i_slug = extraire_jetons_residuels(c_slug.replace("-", " "), ss_base, map_intent=True) if c_slug else set()
    c_i_all = extraire_jetons_residuels(f"{c_titre} {c_kw}", ss_base, map_intent=True)

    for ref in references:
        r_titre = nettoyer_champ_brief(ref.get("titre") or ref.get("titre_seo") or "")
        r_kw = nettoyer_champ_brief(ref.get("mot_cle") or ref.get("mot_cle_principal") or "")
        r_slug = extraire_slug_url(ref.get("slug") or ref.get("slug_article") or ref.get("url_wp") or ref.get("url") or "")
        is_today = bool(ref.get("is_today") or ref.get("is_session"))

        # 1. Egalite exacte normalisee (slug, mot-cle ou titre) -> interdit sur 90j et intra-run
        if c_slug and r_slug and c_slug == r_slug:
            return True, f"collision exacte de slug '/{c_slug}/'", ref
        if c_kw_norm and r_kw and c_kw_norm == " ".join(extraire_jetons(r_kw)):
            return True, f"mot-cle identique ('{r_kw}')", ref
        if c_titre_norm and r_titre and c_titre_norm == " ".join(extraire_jetons(r_titre)):
            return True, f"titre identique ('{r_titre}')", ref

        r_r_kw = extraire_jetons_residuels(r_kw, ss_base, map_intent=False)
        r_r_title = extraire_jetons_residuels(r_titre, ss_base, map_intent=False)
        r_r_slug = extraire_jetons_residuels(r_slug.replace("-", " "), ss_base, map_intent=False) if r_slug else set()
        r_r_all = r_r_title | r_r_kw

        j_kw, o_kw, n_kw = _metrics(c_r_kw, r_r_kw)
        j_sl, o_sl, n_sl = _metrics(c_r_slug, r_r_slug)
        j_al, o_al, n_al = _metrics(c_r_all, r_r_all)

        if is_today:
            # Seuils stricts intra-run / meme journee (empeche tout article jumeau le meme jour)
            if c_r_kw and r_r_kw and (c_r_kw == r_r_kw or j_kw >= 0.50 or (min(len(c_r_kw), len(r_r_kw)) >= 2 and o_kw >= 0.75)):
                return True, f"mot-cle jumeau du jour ('{r_kw}')", ref
            if n_sl >= 2 and (j_sl >= 0.50 or o_sl >= 0.66):
                return True, f"slug jumeau du jour ('/{r_slug}/')", ref
            if n_al >= 2 and (j_al >= 0.42 or (min(len(c_r_all), len(r_r_all)) >= 3 and o_al >= 0.66)):
                return True, f"sujet jumeau du jour ('{r_titre}')", ref

            # Verification par intention canonique (ex: bareme primes vs montants aides le meme jour)
            r_i_slug = extraire_jetons_residuels(r_slug.replace("-", " "), ss_base, map_intent=True) if r_slug else set()
            r_i_all = extraire_jetons_residuels(f"{r_titre} {r_kw}", ss_base, map_intent=True)
            ji_sl, oi_sl, ni_sl = _metrics(c_i_slug, r_i_slug)
            ji_al, oi_al, ni_al = _metrics(c_i_all, r_i_all)
            if ni_sl >= 2 and (ji_sl >= 0.60 or oi_sl >= 0.99):
                return True, f"meme intention tarif/aide du jour ('{r_titre}')", ref
            if ni_al >= 2 and ji_al >= 0.50 and oi_al >= 0.75:
                return True, f"meme angle intentionnel du jour ('{r_titre}')", ref
        else:
            # Seuils historiques 90 jours (bloque les vrais doublons sans etouffer le sous-silo)
            if len(c_r_kw) >= 2 and c_r_kw == r_r_kw:
                return True, f"mot-cle residuel deja traite <90j ('{r_kw}')", ref
            if n_kw >= 2 and j_kw >= 0.75:
                return True, f"mot-cle tres proche <90j ('{r_kw}')", ref
            if n_sl >= 2 and (c_r_slug == r_r_slug or j_sl >= 0.72):
                return True, f"slug tres proche <90j ('/{r_slug}/')", ref
            if n_al >= 3 and j_al >= 0.62:
                return True, f"sujet tres proche <90j ('{r_titre}')", ref

    return False, "", None


def detecter_collision_mot_cle_gsc(kw_cand: str, sous_silo: str, references: list) -> bool:
    hit, _, _ = detecter_collision_sujet({"mot_cle_principal": kw_cand, "titre_seo": kw_cand}, sous_silo, references)
    return hit


def _charger_historique_silo_90j(client_bq, silo_name: str, fenetre_jours: int = 90) -> list:
    cache_key = (str(silo_name), int(fenetre_jours))
    with _CME_BRIEF_LOCK:
        if cache_key in _CME_HISTORY_CACHE:
            return list(_CME_HISTORY_CACHE[cache_key])

    silo_safe = str(silo_name).replace("'", "''")
    sql = f"""
        SELECT
            COALESCE(titre, '') AS titre,
            COALESCE(mot_cle, '') AS mot_cle,
            COALESCE(url_wp, '') AS url_wp,
            REGEXP_REPLACE(COALESCE(sous_silo_strategique, ''), ' \\([0-9]+\\)$', '') AS sous_silo_base,
            ((date_publication AT TIME ZONE 'Europe/Paris')::date = (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Paris')::date) AS is_today,
            COALESCE(type_publication, 'standard') AS type_publication
        FROM "04_pipeline_seo"."historique_publications"
        WHERE silo = '{silo_safe}'
          AND date_publication >= (CURRENT_TIMESTAMP - INTERVAL '{int(fenetre_jours)} days')
        ORDER BY date_publication DESC
        LIMIT 400;
    """
    rows = []
    try:
        df = client_bq.query(sql).to_dataframe()
        if not df.empty:
            for _, r in df.iterrows():
                rows.append({
                    "titre": nettoyer_champ_brief(r.get("titre", "")),
                    "mot_cle": nettoyer_champ_brief(r.get("mot_cle", "")),
                    "url_wp": str(r.get("url_wp") or ""),
                    "slug": extraire_slug_url(r.get("url_wp") or ""),
                    "sous_silo_base": str(r.get("sous_silo_base") or ""),
                    "is_today": bool(r.get("is_today", False)),
                    "is_session": False,
                    "type_publication": str(r.get("type_publication") or "standard"),
                })
    except Exception as e:
        print(f"  ⚠️ [Anti-Dup] Lecture historique 90j ignoree pour {silo_name} : {e}")

    with _CME_BRIEF_LOCK:
        _CME_HISTORY_CACHE[cache_key] = rows
    return list(rows)


def _references_actives_silo(client_bq, silo_name: str, fenetre_jours: int = 90) -> list:
    hist = _charger_historique_silo_90j(client_bq, silo_name, fenetre_jours)
    with _CME_BRIEF_LOCK:
        sess = [dict(b) for b in _CME_SESSION_BRIEFS if b.get("silo") == silo_name]
    return sess + hist


def _choisir_angle_orthogonal(sous_silo: str, refs_du_jour: list, attempt_idx: int) -> str:
    texte_pris = " ".join(
        f"{r.get('titre', '')} {r.get('mot_cle', '')} {r.get('angle', '')}"
        for r in refs_du_jour
    )
    jetons_pris = extraire_jetons_residuels(texte_pris, sous_silo, map_intent=True)
    candidats = []
    for code, desc in ANGLES_ORTHOGONAUX:
        j_desc = extraire_jetons_residuels(desc, sous_silo, map_intent=True)
        overlap = len(j_desc & jetons_pris)
        candidats.append((overlap, code, desc))
    candidats.sort(key=lambda x: x[0])
    choisi = candidats[attempt_idx % len(candidats)]
    return choisi[2]


def _assainir_brief_complet(brief: dict, silo_name: str, sous_silo: str, to_slug_fn, recompute_slug: bool = False) -> dict:
    if not isinstance(brief, dict):
        return brief
    for fld in ("titre_seo", "mot_cle_principal", "meta_description", "promesse_cta", "angle_differentiant", "angle_choisi"):
        if fld in brief and brief[fld] is not None:
            brief[fld] = nettoyer_champ_brief(brief[fld])
    if isinstance(brief.get("mots_cles_secondaires"), list):
        brief["mots_cles_secondaires"] = [nettoyer_champ_brief(x) for x in brief["mots_cles_secondaires"] if nettoyer_champ_brief(x)]

    ss_base = base_sous_silo(sous_silo or brief.get("sous_silo", ""))
    silo_propre = silo_name.split(". ")[-1] if ". " in str(silo_name) else str(silo_name)
    slug_silo = to_slug_fn(silo_propre)
    slug_ss = to_slug_fn(ss_base)

    cur_slug = extraire_slug_url(brief.get("slug_article", ""))
    if recompute_slug or not cur_slug:
        new_slug = construire_slug_propre(brief.get("titre_seo", ""), brief.get("mot_cle_principal", ""), ss_base, to_slug_fn)
        brief["slug_article"] = new_slug
    else:
        brief["slug_article"] = cur_slug
    brief["slug_complet"] = f"/{slug_silo}/{slug_ss}/{brief['slug_article']}/"
    return brief


def install_hooks(pipeline_mod):
    if getattr(pipeline_mod, "_CME_ANTI_DUP_INSTALLED", False):
        return
    pipeline_mod._CME_ANTI_DUP_INSTALLED = True

    orig_run_pipeline = pipeline_mod.run_pipeline
    orig_selectionner = pipeline_mod.selectionner_silos_a_traiter
    orig_recup_titres = pipeline_mod.recuperer_titres_existants
    orig_gen_brief = pipeline_mod.generer_brief_silo
    orig_verifier = pipeline_mod.verifier_et_differencier_sujet
    to_slug_fn = pipeline_mod.to_slug

    # 1. Hook run_pipeline : purge la memoire intra-run a chaque execution
    def wrapped_run_pipeline(*args, **kwargs):
        reset_session_state()
        return orig_run_pipeline(*args, **kwargs)

    # 2. Hook selectionner_silos_a_traiter : deduction quota SQL du jour + mots-cles GSC distincts (LIMIT 25)
    def wrapped_selectionner(*args, **kwargs):
        global QUOTA_ALREADY_MET
        import pandas as pd

        sig = inspect.signature(orig_selectionner)
        bound = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        client_bq = bound.arguments.get("client_bq")
        config = bound.arguments.get("config") or {}
        fenetre = int(config.get("fenetre_anti_doublon_jours", 90))

        df_sel = orig_selectionner(*args, **kwargs)
        if df_sel is None or df_sel.empty or client_bq is None:
            return df_sel

        publish_mode = (os.environ.get("WP_PUBLISH_STATUS") or "publish").strip().lower() == "publish"
        allow_extra = (os.environ.get("CME_ALLOW_EXTRA_PUBLISH") or "").strip() == "1"

        # Comptage PostgreSQL par sous-silo deja publie AUJOURD'HUI (Europe/Paris, hors actualite)
        today_counts = {}
        if publish_mode and not allow_extra:
            try:
                df_td = client_bq.query("""
                    SELECT REGEXP_REPLACE(COALESCE(sous_silo_strategique, ''), ' \\([0-9]+\\)$', '') AS ss_base,
                           COUNT(*) AS nb
                    FROM "04_pipeline_seo"."historique_publications"
                    WHERE (date_publication AT TIME ZONE 'Europe/Paris')::date = (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Paris')::date
                      AND COALESCE(type_publication, 'standard') != 'actualite'
                    GROUP BY 1;
                """).to_dataframe()
                for _, r in df_td.iterrows():
                    today_counts[str(r["ss_base"]).strip()] = int(r["nb"] or 0)
            except Exception as e:
                print(f"  ⚠️ [Anti-Dup] Lecture quota du jour ignoree : {e}")

        # Regrouper df_sel par (silo, sous_silo_base) pour appliquer le quota restant et dedupliquer les mots-cles GSC
        grouped_rows = []
        seen_per_ss = {}
        selected_refs_by_silo = {}

        for _, row in df_sel.iterrows():
            silo = str(row["silo"])
            ss_raw = str(row["sous_silo"])
            ss_base = base_sous_silo(ss_raw)
            key_ss = (silo, ss_base)
            seen_per_ss.setdefault(key_ss, []).append(row.copy())

        for (silo, ss_base), rows_list in seen_per_ss.items():
            quota_nominal = len(rows_list)
            deja_pub = today_counts.get(ss_base, 0) if (publish_mode and not allow_extra) else 0
            quota_restant = max(0, quota_nominal - deja_pub)
            if quota_restant == 0:
                print(f"   ⏭️ [Anti-Dup] {silo} | {ss_base} : deja {deja_pub}/{quota_nominal} publie(s) aujourd'hui -> sous-silo complet.")
                continue
            if deja_pub > 0:
                print(f"   ℹ️ [Anti-Dup] {silo} | {ss_base} : {deja_pub}/{quota_nominal} deja publie(s) aujourd'hui -> seulement {quota_restant} restant(s).")

            refs_silo = _references_actives_silo(client_bq, silo, fenetre) + selected_refs_by_silo.get(silo, [])

            # Charger un vivier elargi (LIMIT 25) dans seo_opportunities pour remplacer tout mot-cle GSC jumeau
            pool_gsc = []
            try:
                silo_safe = silo.replace("'", "''")
                ss_slug_safe = to_slug_fn(ss_base).replace("'", "''")
                df_pool = client_bq.query(f"""
                    SELECT query AS mot_cle, score_opportunite
                    FROM "03_final"."seo_opportunities"
                    WHERE silo = '{silo_safe}' AND sous_silo = '{ss_slug_safe}'
                    ORDER BY score_opportunite DESC
                    LIMIT 25;
                """).to_dataframe()
                if not df_pool.empty:
                    pool_gsc = [nettoyer_champ_brief(x) for x in df_pool["mot_cle"].tolist() if nettoyer_champ_brief(x)]
            except Exception:
                pool_gsc = []

            kept_for_ss = []
            for idx_slot in range(quota_restant):
                r_item = rows_list[idx_slot].copy()
                kw_cur = nettoyer_champ_brief(r_item.get("mot_cle", ""))

                if kw_cur and detecter_collision_mot_cle_gsc(kw_cur, ss_base, refs_silo):
                    replacement = ""
                    for cand_kw in pool_gsc:
                        if not detecter_collision_mot_cle_gsc(cand_kw, ss_base, refs_silo):
                            replacement = cand_kw
                            break
                    print(f"   🔄 [Anti-Dup GSC] '{kw_cur}' trop proche d'un sujet actif -> remplace par '{replacement or 'fallback angle orthogonal'}'")
                    kw_cur = replacement

                r_item["mot_cle"] = kw_cur
                occ_num = deja_pub + len(kept_for_ss) + 1
                r_item["sous_silo"] = ss_base if len(kept_for_ss) == 0 and occ_num == 1 else f"{ss_base} ({occ_num})"
                kept_for_ss.append(r_item)

                if kw_cur:
                    ref_entry = {"silo": silo, "sous_silo_base": ss_base, "titre": kw_cur, "mot_cle": kw_cur, "slug": "", "is_today": True, "is_session": True}
                    refs_silo.append(ref_entry)
                    selected_refs_by_silo.setdefault(silo, []).append(ref_entry)

            grouped_rows.extend(kept_for_ss)

        if not grouped_rows:
            QUOTA_ALREADY_MET = True
            print("✅ [Anti-Dup] Quota quotidien deja integralement atteint sur les 5 sous-silos aujourd'hui — arret propre sans doublon.")
            return pd.DataFrame(columns=df_sel.columns)

        df_out = pd.DataFrame(grouped_rows).reset_index(drop=True)
        print(f"✅ [Anti-Dup] Selection finale validee : {len(df_out)} article(s) distinct(s) a produire.")
        return df_out

    # 3. Hook recuperer_titres_existants : inclut les briefs deja reserves en memoire dans ce run
    def wrapped_recup_titres(silo_name, client_bq, *args, **kwargs):
        db_list = orig_recup_titres(silo_name, client_bq, *args, **kwargs) or []
        with _CME_BRIEF_LOCK:
            sess_list = [
                {"titre": f"[DÉJÀ RÉSERVÉ AUJOURD'HUI — INTERDIT] {b['titre']}", "mot_cle": b["mot_cle"]}
                for b in _CME_SESSION_BRIEFS
                if b.get("silo") == silo_name
            ]
        return sess_list + db_list

    # 4. Hook generer_brief_silo : injecte l'historique precis du sous-silo + angle distinct pour (2) + nettoie '"'
    def wrapped_gen_brief(contexte, config, titres_existants=None, mot_cle_force=None, angle_force=None):
        silo = str((contexte or {}).get("silo", ""))
        sous_silo = str((contexte or {}).get("sous_silo", ""))
        ss_base = base_sous_silo(sous_silo)

        with _CME_BRIEF_LOCK:
            _CME_LAST_CONTEXTE[(silo, sous_silo)] = contexte
            _CME_LAST_CONTEXTE[(silo, ss_base)] = contexte
            same_ss_today = [
                b for b in _CME_SESSION_BRIEFS
                if b.get("silo") == silo and b.get("sous_silo_base") == ss_base
            ]
            same_silo_today = [
                b for b in _CME_SESSION_BRIEFS
                if b.get("silo") == silo
            ]

        merged_titles = []
        seen_t = set()
        for b in same_silo_today:
            t_clean = nettoyer_champ_brief(b.get("titre", ""))
            if t_clean and t_clean.lower() not in seen_t:
                seen_t.add(t_clean.lower())
                merged_titles.append({"titre": f"[DÉJÀ PRIS DANS CE LOT — INTERDIT] {t_clean}", "mot_cle": b.get("mot_cle", "")})

        for t_obj in (titres_existants or []):
            t_clean = nettoyer_champ_brief(t_obj.get("titre", ""))
            if t_clean and t_clean.lower() not in seen_t:
                seen_t.add(t_clean.lower())
                merged_titles.append({"titre": t_clean, "mot_cle": nettoyer_champ_brief(t_obj.get("mot_cle", ""))})

        # Si un 1er article de ce meme sous-silo a deja ete genere dans ce run et qu'aucun angle n'est impose,
        # imposer automatiquement un angle orthogonal pour empecher 2 briefs jumeaux !
        effective_angle = angle_force
        if same_ss_today and not effective_angle and not mot_cle_force:
            ortho = _choisir_angle_orthogonal(ss_base, same_ss_today, len(same_ss_today) - 1)
            titres_jumeaux = " / ".join(f"'{b.get('titre')}'" for b in same_ss_today)
            effective_angle = (
                f"{ortho} — INTERDICTION ABSOLUE de traiter le même sujet ou le même angle que "
                f"{titres_jumeaux} déjà programmé aujourd'hui dans ce sous-silo."
            )
            print(f"   🧭 [Anti-Dup Intra-Run] {sous_silo} : angle orthogonal impose -> {ortho[:72]}...")

        brief = orig_gen_brief(
            contexte,
            config,
            titres_existants=merged_titles or titres_existants,
            mot_cle_force=mot_cle_force,
            angle_force=effective_angle,
        )
        if isinstance(brief, dict):
            _assainir_brief_complet(brief, silo, sous_silo, to_slug_fn, recompute_slug=False)
        return brief

    # 5. Hook verifier_et_differencier_sujet : section critique RLock + collision deterministe + regeneration complete (slug/H2/FAQ)
    def wrapped_verifier(brief, silo_name, sous_silo, client_bq, config):
        if not isinstance(brief, dict) or not brief.get("titre_seo"):
            return brief

        with _CME_BRIEF_LOCK:
            ss_base = base_sous_silo(sous_silo)
            fenetre = int((config or {}).get("fenetre_anti_doublon_jours", 90))

            titre_avant = nettoyer_champ_brief(brief.get("titre_seo", ""))
            brief = orig_verifier(brief, silo_name, sous_silo, client_bq, config)
            titre_apres = nettoyer_champ_brief(brief.get("titre_seo", ""))

            # Si orig_verifier a modifie le titre, recalculer obligatoirement slug_article pour eviter -0101 / -1231 !
            _assainir_brief_complet(
                brief,
                silo_name,
                sous_silo,
                to_slug_fn,
                recompute_slug=(titre_apres.lower() != titre_avant.lower()),
            )

            refs = _references_actives_silo(client_bq, silo_name, fenetre)
            refs_today_ss = [r for r in refs if r.get("is_today") and r.get("sous_silo_base") == ss_base]

            for attempt in range(3):
                collision, reason, ref_hit = detecter_collision_sujet(brief, ss_base, refs)
                if not collision:
                    break

                print(f"  ⛔ [Anti-Dup Deterministe #{attempt + 1}/3] {sous_silo} : {reason} -> regeneration complete du brief (titre + slug + H2 + FAQ)...")
                ortho_angle = _choisir_angle_orthogonal(ss_base, refs_today_ss + ([ref_hit] if ref_hit else []), attempt)
                ctx = _CME_LAST_CONTEXTE.get((silo_name, sous_silo)) or _CME_LAST_CONTEXTE.get((silo_name, ss_base)) or {
                    "silo": silo_name,
                    "sous_silo": sous_silo,
                    "nb_concurrents": 0,
                    "concurrents": [],
                }
                forbidden_for_regen = [
                    {"titre": r.get("titre", ""), "mot_cle": r.get("mot_cle", "")}
                    for r in refs[:35]
                    if r.get("titre")
                ]
                forbidden_for_regen.insert(0, {
                    "titre": brief.get("titre_seo", ""),
                    "mot_cle": brief.get("mot_cle_principal", ""),
                })

                directive_angle = (
                    f"{ortho_angle}. INTERDICTION STRICTE de traiter '{ref_hit.get('titre', '')}' "
                    f"ou le mot-clé '{ref_hit.get('mot_cle', '')}'. Choisis un mot-clé principal, "
                    f"un titre, un slug, des H2 et une FAQ 100% distincts."
                )
                new_brief = orig_gen_brief(
                    ctx,
                    config,
                    titres_existants=forbidden_for_regen,
                    mot_cle_force=None,
                    angle_force=directive_angle,
                )
                if isinstance(new_brief, dict) and new_brief.get("titre_seo"):
                    new_brief["sous_silo"] = sous_silo
                    _assainir_brief_complet(new_brief, silo_name, sous_silo, to_slug_fn, recompute_slug=True)
                    brief = new_brief
                else:
                    # Repli deterministe sur le slug si l'appel LLM echoue (fail-open propre)
                    _assainir_brief_complet(brief, silo_name, sous_silo, to_slug_fn, recompute_slug=True)
                    break

            # Enregistrer immediatement ce brief dans la memoire intra-run pour bloquer les occurrences suivantes !
            _CME_SESSION_BRIEFS.append({
                "silo": silo_name,
                "sous_silo_base": ss_base,
                "titre": brief.get("titre_seo", ""),
                "mot_cle": brief.get("mot_cle_principal", ""),
                "slug": brief.get("slug_article", ""),
                "angle": brief.get("angle_choisi", ""),
                "is_today": True,
                "is_session": True,
            })
            print(f"  🔒 [Anti-Dup] Sujet verrouille pour le run : [{sous_silo}] '{brief.get('titre_seo')}' -> /{brief.get('slug_article')}/")
            return brief

    pipeline_mod.run_pipeline = wrapped_run_pipeline
    pipeline_mod.selectionner_silos_a_traiter = wrapped_selectionner
    pipeline_mod.recuperer_titres_existants = wrapped_recup_titres
    pipeline_mod.generer_brief_silo = wrapped_gen_brief
    pipeline_mod.verifier_et_differencier_sujet = wrapped_verifier
