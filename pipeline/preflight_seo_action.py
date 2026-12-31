#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pre-vol léger pour publication-quotidienne.yml :
1. Anti-doublon nocturne (code retour 78) si un run 'publish' complet (>= 90s) a déjà réussi il y a < 120 min.
2. Sélection automatique entre SEARCH_API_KEY et SEARCH_API_KEY_FALLBACK (SEARCH_API_KEY_RA) via /api/v1/me (0 crédit).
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


def select_best_searchapi_key() -> None:
    keys = []
    for env_name in ("SEARCH_API_KEY", "SEARCH_API_KEY_FALLBACK", "SEARCH_API_KEY_RA"):
        val = (os.environ.get(env_name) or "").strip()
        if val and val not in keys:
            keys.append(val)
    if not keys:
        return

    chosen = ""
    fallback_positive = ""
    for idx, k in enumerate(keys, 1):
        masked = f"...{k[-4:]}" if len(k) >= 6 else f"#{idx}"
        try:
            url = f"https://www.searchapi.io/api/v1/me?api_key={k}"
            with urllib.request.urlopen(url, timeout=10) as resp:
                acc = (json.loads(resp.read().decode("utf-8")).get("account") or {})
            rem = int(acc.get("remaining_credits") or acc.get("remaining_searches") or 0)
            print(f"[Pre-vol SEO] Cle SearchAPI #{idx} ({masked}) : {rem} credits disponibles.")
            if rem >= 5 and not chosen:
                chosen = k
                break
            if rem > 0 and not fallback_positive:
                fallback_positive = k
        except Exception as e:
            print(f"[Pre-vol SEO] Test cle #{idx} ({masked}) ignore : {e}")
            if not fallback_positive:
                fallback_positive = k

    final_key = chosen or fallback_positive
    if final_key:
        out_p = pathlib.Path("/tmp/cme_active_sa_key")
        out_p.write_text(final_key, encoding="utf-8")
        try:
            os.chmod(out_p, 0o600)
        except Exception:
            pass
    else:
        print("[Pre-vol SEO] 0 credit SearchAPI sur les 2 cles -> activation du mode fallback SERP gratuit (CME_SEARCHAPI_EXHAUSTED=1).")
        pathlib.Path("/tmp/cme_sa_exhausted").write_text("1", encoding="utf-8")


if __name__ == "__main__":
    if check_recent_publish_success():
        sys.exit(78)
    select_best_searchapi_key()
    sys.exit(0)
