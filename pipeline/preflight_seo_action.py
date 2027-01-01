#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pre-vol léger pour publication-quotidienne.yml (clé unique SEARCH_API_KEY) :
1. Anti-doublon nocturne (code retour 78) si un run 'publish' complet (>= 90s) a déjà réussi il y a moins de 120 min.
2. Vérification du solde SEARCH_API_KEY via /api/v1/me (0 crédit) : si solde = 0, active directement le fallback SERP gratuit.
"""
import datetime
import json
import os
import pathlib
import sys
import urllib.request


def check_recent_publish_success() -> bool:
    if (os.environ.get("WP_PUBLISH_STATUS") or "publish").strip().lower() != "publish":
        return False
    tok = (os.environ.get("GH_TOKEN_READ") or "").strip()
    slug = (os.environ.get("GH_REPO_SLUG") or "").strip()
    cur_id = str(os.environ.get("GITHUB_RUN_ID") or "").strip()
    if not tok or not slug:
        return False
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{slug}/actions/workflows/publication-quotidienne.yml/runs?status=completed&per_page=6",
            headers={
                "Authorization": f"Bearer {tok}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        for run in data.get("workflow_runs") or []:
            if str(run.get("id")) == cur_id or run.get("conclusion") != "success":
                continue
            t_start = datetime.datetime.fromisoformat(str(run["run_started_at"]).replace("Z", "+00:00"))
            t_end = datetime.datetime.fromisoformat(str(run["updated_at"]).replace("Z", "+00:00"))
            duration_sec = (t_end - t_start).total_seconds()
            age_min = (now_utc - t_end).total_seconds() / 60.0
            if duration_sec >= 90 and 0 <= age_min <= 120:
                print(f"[SKIP_IDEMPOTENT_SEO] Publication quotidienne deja reussie il y a {age_min:.1f} min (run {run.get('id')}).")
                return True
    except Exception as e:
        print(f"[Pre-vol SEO] Info lecture historique GitHub ignoree : {e}")
    return False


def verify_single_searchapi_key() -> None:
    key = (os.environ.get("SEARCH_API_KEY") or "").strip()
    if not key:
        print("[Pre-vol SEO] SEARCH_API_KEY absente -> activation directe du fallback SERP gratuit.")
        pathlib.Path("/tmp/cme_sa_exhausted").write_text("1", encoding="utf-8")
        return

    masked = f"...{key[-4:]}" if len(key) >= 6 else "cle"
    try:
        url = f"https://www.searchapi.io/api/v1/me?api_key={key}"
        with urllib.request.urlopen(url, timeout=10) as resp:
            acc = (json.loads(resp.read().decode("utf-8")).get("account") or {})
        rem = int(acc.get("remaining_credits") or acc.get("remaining_searches") or 0)
        print(f"[Pre-vol SEO] Cle unique SEARCH_API_KEY ({masked}) : {rem} credits disponibles.")
        if rem <= 0:
            print("[Pre-vol SEO] Quota SearchAPI a 0 -> activation directe du fallback SERP gratuit (0 credit).")
            pathlib.Path("/tmp/cme_sa_exhausted").write_text("1", encoding="utf-8")
    except Exception as e:
        print(f"[Pre-vol SEO] Verification /api/v1/me ignoree ({e}) -> maintien de l'essai standard avec filet HTTP 429.")


def check_daily_pg_quota_reached() -> bool:
    if (os.environ.get("WP_PUBLISH_STATUS") or "publish").strip().lower() != "publish":
        return False
    if (os.environ.get("CME_ALLOW_EXTRA_PUBLISH") or "").strip() == "1":
        return False
    api_url = (os.environ.get("CME_DB_API_URL") or "https://api-cme.comprendre-mon-energie.fr").rstrip("/")
    db_tok = (os.environ.get("CME_DB_API_TOKEN") or "").strip()
    if not db_tok:
        return False
    try:
        sql = """
            SELECT COUNT(*) AS nb_today
            FROM "04_pipeline_seo"."historique_publications"
            WHERE (date_publication AT TIME ZONE 'Europe/Paris')::date = (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Paris')::date
              AND COALESCE(type_publication, 'standard') != 'actualite';
        """
        req = urllib.request.Request(
            f"{api_url}/api/db/query",
            data=json.dumps({"sql": sql}).encode("utf-8"),
            headers={"X-CME-Token": db_tok, "Content-Type": "application/json", "User-Agent": "CME-Preflight-SEO/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        rows = res.get("rows") or []
        nb_today = int((rows[0].get("nb_today") if rows else 0) or 0)
        if nb_today >= 10:
            print(f"[SKIP_IDEMPOTENT_SEO] Quota quotidien deja atteint en base ({nb_today} articles publies aujourd'hui) -> sortie propre.")
            return True
    except Exception as e:
        print(f"[Pre-vol SEO] Info verif quota PostgreSQL ignoree : {e}")
    return False


if __name__ == "__main__":
    if check_daily_pg_quota_reached() or check_recent_publish_success():
        sys.exit(78)
    verify_single_searchapi_key()
    sys.exit(0)
