import json
import os
import re
import time
import requests

_DISABLED_PROVIDERS = set()
_COOLDOWN_UNTIL = {}
_LAST_CALL_TS = {}
_LAST_ACTIVE_PROVIDER = None
_GEMINI_RAW_MODELS = None
_FRENCH_ORTHOGRAPHY_RULE = (
    "RÈGLE D'ORTHOGRAPHE FRANÇAISE STRICTE : rédige systématiquement tout texte en français "
    "avec tous les accents, cédilles et ligatures obligatoires (é, è, ê, ë, à, â, ç, î, ï, ô, ù, û, œ, É, È, À, Ç) — "
    "y compris dans les titres SEO, H1, H2, H3, méta descriptions, mots-clés, FAQ, schémas et paragraphes "
    "(ex. « chaudière », « système solaire combiné », « économies », « éligibilité », « étapes », « État »). "
    "Ne supprime JAMAIS les accents par commodité, sauf dans les noms de clés JSON techniques ou les slugs d'URL."
)


def _respect_rate_limit(name: str, min_interval: float = 4.0):
    now = time.time()
    last = _LAST_CALL_TS.get(name, 0.0)
    wait = min_interval - (now - last)
    if wait > 0:
        time.sleep(wait)
    _LAST_CALL_TS[name] = time.time()


def _get_gemini_catalog(api_key: str):
    global _GEMINI_RAW_MODELS
    if _GEMINI_RAW_MODELS is not None:
        return _GEMINI_RAW_MODELS
    catalog = []
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            timeout=15,
        )
        if r.status_code == 200:
            for m in r.json().get("models", []):
                methods = m.get("supportedGenerationMethods") or []
                if "generateContent" not in methods:
                    continue
                mid = (m.get("name") or "").replace("models/", "").strip()
                out_cap = int(m.get("outputTokenLimit") or 8192)
                in_cap = int(m.get("inputTokenLimit") or 32768)
                if mid and in_cap >= 8192:
                    catalog.append((mid, out_cap))
    except Exception:
        pass
    if not catalog:
        catalog = [
            ("gemini-2.5-flash-lite", 16384),
            ("gemini-2.5-flash", 16384),
            ("gemma-3-27b-it", 8192),
        ]
    _GEMINI_RAW_MODELS = catalog
    return catalog


def _select_gemini_models(api_key: str, task: str):
    catalog = _get_gemini_catalog(api_key)
    excluded = (
        "tts", "image", "imagen", "veo", "embedding", "aqa", "audio",
        "live", "robotics", "computer-use", "deep-research", "customtools",
        "1.0", "1.5", "vision", "-pro", "-2b", "-4b", "-1b", "-e2b", "-e4b",
        "nano", "learnlm", "thinking",
    )
    scored = []
    for mid, out_cap in catalog:
        low = mid.lower()
        if not (low.startswith("gemini-") or low.startswith("gemma-")):
            continue
        if any(bad in low for bad in excluded):
            continue
        if re.search(r"(-\d{3}|-\d{2}-\d{4}|-\d{4}-\d{2}|-\d{8}|-latest)$", low):
            continue

        score = 0
        if task == "writing":
            if "flash" in low and "lite" not in low:
                score += 55
            elif "flash-lite" in low:
                score += 48
            elif low.startswith("gemma-") and any(sz in low for sz in ("31b", "27b")):
                score += 38
            elif low.startswith("gemma-") and any(sz in low for sz in ("26b", "12b")):
                score += 26
            else:
                continue
        else:
            if "flash-lite" in low:
                score += 55
            elif "flash" in low:
                score += 48
            elif low.startswith("gemma-") and any(sz in low for sz in ("31b", "27b")):
                score += 40
            elif low.startswith("gemma-") and any(sz in low for sz in ("26b", "12b")):
                score += 28
            else:
                continue

        if "3.5" in low:
            score += 25
        elif "3.1" in low or "3-" in low or "3.0" in low:
            score += 22
        elif "2.5" in low or "gemma-4" in low:
            score += 20
        elif "gemma-3" in low:
            score += 16
        elif "2.0" in low:
            score += 8

        if "preview" not in low and "exp" not in low:
            score += 6

        scored.append((score, mid, min(max(out_cap, 4096), 16384)))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    selected = [(mid, cap) for _, mid, cap in scored[:5]]
    if not selected:
        selected = [("gemini-flash-lite-latest", 16384), ("gemini-flash-latest", 16384)]
    return selected


def _fetch_openrouter_free_models():
    cached = getattr(_fetch_openrouter_free_models, "_cache", None)
    if cached is not None:
        return cached
    models = ["openrouter/free"]
    try:
        r = requests.get("https://openrouter.ai/api/v1/models", timeout=12)
        if r.status_code == 200:
            scored = []
            for m in r.json().get("data", []):
                mid = m.get("id", "")
                if not mid.endswith(":free"):
                    continue
                ctx = int(m.get("context_length") or 0)
                low = mid.lower()
                if ctx < 16000 or any(b in low for b in ("vision", "vl-", "embed", "guard", "audio")):
                    continue
                score = 20 if any(k in low for k in ("llama-3.3", "gemma", "qwen", "mistral")) else 5
                scored.append((score, ctx, mid))
            scored.sort(reverse=True)
            for _, _, mid in scored[:2]:
                if mid not in models:
                    models.append(mid)
    except Exception:
        pass
    _fetch_openrouter_free_models._cache = models
    return models


def _build_providers(task: str):
    providers = []

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        custom_gemini = os.environ.get(
            "GEMINI_MODEL_WRITING" if task == "writing" else "GEMINI_MODEL_REASONING",
            "",
        ).strip()
        candidates = ([(custom_gemini, 16384)] if custom_gemini else []) + _select_gemini_models(gemini_key, task)
        seen = set()
        for mid, cap in candidates:
            if mid and mid not in seen:
                seen.add(mid)
                providers.append({
                    "name": f"gemini:{mid}",
                    "type": "gemini",
                    "url": f"https://generativelanguage.googleapis.com/v1beta/models/{mid}:generateContent",
                    "key": gemini_key,
                    "model": mid,
                    "max_tokens_cap": cap,
                    "min_interval": 4.0,
                })

    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key:
        model = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
        providers.append({
            "name": f"groq:{model}",
            "type": "openai",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "key": groq_key,
            "model": model,
            "max_tokens_cap": 8000,
            "min_interval": 2.5,
        })

    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if openrouter_key:
        for m in _fetch_openrouter_free_models():
            providers.append({
                "name": f"openrouter:{m}",
                "type": "openai",
                "url": "https://openrouter.ai/api/v1/chat/completions",
                "key": openrouter_key,
                "model": m,
                "max_tokens_cap": 8000,
                "min_interval": 3.0,
                "extra_headers": {
                    "HTTP-Referer": "https://www.comprendre-mon-energie.fr",
                    "X-Title": "CME SEO Pipeline",
                },
            })

    return providers


def _is_daily_or_zero_quota(detail: str) -> bool:
    low = (detail or "").lower()
    markers = (
        "perday",
        "per_day",
        "per-day",
        "requests_per_day",
        "free-models-per-day",
        "limit: 0",
        "insufficient credits",
        "billing_no_api_budget",
    )
    return any(m in low for m in markers)


def call_llm(prompt: str, task: str = "reasoning", max_tokens: int = 2000, json_mode: bool = False, timeout: int = 120) -> str:
    global _LAST_ACTIVE_PROVIDER
    providers = _build_providers(task)
    if not providers:
        raise RuntimeError(
            "Aucune cle LLM configuree. Renseignez GEMINI_API_KEY (recommande) ou OPENROUTER_API_KEY."
        )

    now = time.time()
    active_providers = [
        p for p in providers
        if p["name"] not in _DISABLED_PROVIDERS and _COOLDOWN_UNTIL.get(p["name"], 0) <= now
    ]
    # Si tous les modeles actifs sont en pause minute (cooldown), liberer celui dont la pause expire le plus tot
    if not active_providers:
        recoverable = [p for p in providers if p["name"] not in _DISABLED_PROVIDERS]
        if recoverable:
            soonest = min(recoverable, key=lambda p: _COOLDOWN_UNTIL.get(p["name"], 0))
            wait_cd = max(0.0, _COOLDOWN_UNTIL.get(soonest["name"], 0) - time.time())
            if wait_cd > 0:
                print(f"  ⏳ Pause quota minute ({int(wait_cd)}s) avant reprise sur {soonest['name']}...")
                time.sleep(min(wait_cd, 35.0))
            active_providers = [soonest]

    errors = []
    for p in active_providers:
        if p["name"] in _DISABLED_PROVIDERS:
            continue

        for attempt in range(2):
            try:
                _respect_rate_limit(p["name"], p.get("min_interval", 3.5))

                if p["type"] == "gemini":
                    desired = max(int(max_tokens) + 2048, 2048)
                    eff_max_tokens = min(desired, p["max_tokens_cap"])
                    headers = {
                        "x-goog-api-key": p["key"],
                        "Content-Type": "application/json",
                    }
                    gen_config = {
                        "maxOutputTokens": eff_max_tokens,
                        "temperature": 0.3 if json_mode else 0.6,
                    }
                    if json_mode and p["model"].lower().startswith("gemini-"):
                        gen_config["responseMimeType"] = "application/json"

                    if p["model"].lower().startswith("gemini-"):
                        body = {
                            "systemInstruction": {"parts": [{"text": _FRENCH_ORTHOGRAPHY_RULE}]},
                            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                            "generationConfig": gen_config,
                        }
                    else:
                        eff_prompt = f"{_FRENCH_ORTHOGRAPHY_RULE}\n\n{prompt}" if len(prompt) > 60 else prompt
                        body = {
                            "contents": [{"role": "user", "parts": [{"text": eff_prompt}]}],
                            "generationConfig": gen_config,
                        }
                    r = requests.post(p["url"], headers=headers, json=body, timeout=timeout)
                    if r.status_code == 400 and "responseMimeType" in gen_config:
                        gen_config.pop("responseMimeType", None)
                        r = requests.post(p["url"], headers=headers, json=body, timeout=timeout)

                    if r.status_code == 429:
                        detail = r.text.strip().replace("\n", " ")[:260]
                        if _is_daily_or_zero_quota(detail):
                            _DISABLED_PROVIDERS.add(p["name"])
                            print(f"  🚫 {p['name']} quota journalier atteint, bascule immediate.")
                            break
                        _COOLDOWN_UNTIL[p["name"]] = time.time() + 62.0
                        print(f"  ⏳ {p['name']} limite minute (429), mise en pause 60s et relais modele suivant...")
                        break

                    if r.status_code in (401, 402, 403, 404):
                        detail = r.text.strip().replace("\n", " ")[:220]
                        _DISABLED_PROVIDERS.add(p["name"])
                        raise RuntimeError(f"HTTP {r.status_code}: {detail}")

                    if r.status_code >= 400:
                        detail = r.text.strip().replace("\n", " ")[:220]
                        raise RuntimeError(f"HTTP {r.status_code}: {detail}")

                    data = r.json()
                    candidates = data.get("candidates") or []
                    if not candidates:
                        reason = (data.get("promptFeedback") or {}).get("blockReason", "aucun_candidat")
                        raise RuntimeError(f"Reponse sans candidat ({reason})")
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                    texts = [pt.get("text", "") for pt in parts if not pt.get("thought") and pt.get("text")]
                    content = "".join(texts).strip()
                    if content:
                        if _LAST_ACTIVE_PROVIDER != p["name"]:
                            print(f"  🤖 Modele LLM actif : {p['name']}")
                            _LAST_ACTIVE_PROVIDER = p["name"]
                        return content
                    finish = candidates[0].get("finishReason", "inconnu")
                    raise RuntimeError(f"Reponse vide (finishReason={finish})")

                else:
                    eff_max_tokens = min(int(max_tokens), p["max_tokens_cap"])
                    headers = {
                        "Authorization": f"Bearer {p['key']}",
                        "Content-Type": "application/json",
                    }
                    headers.update(p.get("extra_headers", {}))
                    body = {
                        "model": p["model"],
                        "max_tokens": eff_max_tokens,
                        "temperature": 0.3 if json_mode else 0.6,
                        "messages": [{"role": "system", "content": _FRENCH_ORTHOGRAPHY_RULE}, {"role": "user", "content": prompt}],
                    }
                    r = requests.post(p["url"], headers=headers, json=body, timeout=timeout)
                    if r.status_code == 429:
                        detail = r.text.strip().replace("\n", " ")[:240]
                        if _is_daily_or_zero_quota(detail):
                            _DISABLED_PROVIDERS.add(p["name"])
                            if p["name"].startswith("openrouter:") and "free-models-per-day" in detail.lower():
                                for other in providers:
                                    if other["name"].startswith("openrouter:"):
                                        _DISABLED_PROVIDERS.add(other["name"])
                            break
                        _COOLDOWN_UNTIL[p["name"]] = time.time() + 60.0
                        break

                    if r.status_code in (401, 402, 403, 404):
                        detail = r.text.strip().replace("\n", " ")[:220]
                        _DISABLED_PROVIDERS.add(p["name"])
                        raise RuntimeError(f"HTTP {r.status_code}: {detail}")

                    if r.status_code >= 400:
                        detail = r.text.strip().replace("\n", " ")[:220]
                        raise RuntimeError(f"HTTP {r.status_code}: {detail}")

                    data = r.json()
                    content = (data["choices"][0]["message"]["content"] or "").strip()
                    if content:
                        if _LAST_ACTIVE_PROVIDER != p["name"]:
                            print(f"  🤖 Modele LLM actif : {p['name']}")
                            _LAST_ACTIVE_PROVIDER = p["name"]
                        return content
                    raise RuntimeError("Reponse vide")

            except Exception as e:
                errors.append(f"{p['name']} (try {attempt+1}): {str(e)[:220]}")
                if p["name"] in _DISABLED_PROVIDERS:
                    break
                if attempt == 0:
                    time.sleep(2)

    raise RuntimeError("Tous les fournisseurs LLM ont echoue : " + " | ".join(errors))


def parse_json_response(texte: str):
    cleaned = (texte or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)
