import json
import os
import re
import time
import requests


def _fetch_openrouter_free_models():
    cached = getattr(_fetch_openrouter_free_models, "_cache", None)
    if cached is not None:
        return cached
    models = []
    try:
        r = requests.get("https://openrouter.ai/api/v1/models", timeout=15)
        if r.status_code == 200:
            scored = []
            for m in r.json().get("data", []):
                mid = m.get("id", "")
                pricing = m.get("pricing") or {}
                is_free = mid.endswith(":free") or (
                    str(pricing.get("prompt", "")) in ("0", "0.0")
                    and str(pricing.get("completion", "")) in ("0", "0.0")
                )
                if not is_free or not mid:
                    continue
                ctx = int(m.get("context_length") or 0)
                if ctx < 8000:
                    continue
                low = mid.lower()
                if any(bad in low for bad in ("vision", "vl-", "embed", "guard", "audio", "whisper")):
                    continue
                score = 0
                if "mistral" in low:
                    score += 40
                if "llama-3.3" in low or "llama-4" in low:
                    score += 35
                if "qwen" in low:
                    score += 30
                if "deepseek" in low:
                    score += 25
                if "gemma" in low:
                    score += 20
                if any(sz in low for sz in ("70b", "72b", "large", "24b", "32b")):
                    score += 15
                scored.append((score, ctx, mid))
            scored.sort(reverse=True)
            models = [mid for _, _, mid in scored[:5]]
    except Exception:
        pass
    if "openrouter/free" not in models:
        models.insert(0, "openrouter/free")
    _fetch_openrouter_free_models._cache = models
    return models


def _build_providers(task: str):
    providers = []

    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key:
        model = os.environ.get(
            "GROQ_MODEL_WRITING" if task == "writing" else "GROQ_MODEL_REASONING",
            "llama-3.3-70b-versatile",
        )
        providers.append({
            "name": f"groq:{model}",
            "type": "openai",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "key": groq_key,
            "model": model,
            "max_tokens_cap": 8000,
        })

    mistral_key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if mistral_key:
        model = os.environ.get(
            "MISTRAL_MODEL_WRITING" if task == "writing" else "MISTRAL_MODEL_REASONING",
            "mistral-small-latest",
        )
        providers.append({
            "name": f"mistral:{model}",
            "type": "openai",
            "url": "https://api.mistral.ai/v1/chat/completions",
            "key": mistral_key,
            "model": model,
            "max_tokens_cap": 8000,
        })

    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if openrouter_key:
        custom = os.environ.get(
            "OPENROUTER_MODEL_WRITING" if task == "writing" else "OPENROUTER_MODEL_REASONING",
            "",
        ).strip()
        candidates = ([custom] if custom else []) + _fetch_openrouter_free_models()
        seen = set()
        for m in candidates:
            if m and m not in seen:
                seen.add(m)
                providers.append({
                    "name": f"openrouter:{m}",
                    "type": "openai",
                    "url": "https://openrouter.ai/api/v1/chat/completions",
                    "key": openrouter_key,
                    "model": m,
                    "max_tokens_cap": 8000,
                    "extra_headers": {
                        "HTTP-Referer": "https://www.comprendre-mon-energie.fr",
                        "X-Title": "CME SEO Pipeline",
                    },
                })

    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if anthropic_key:
        providers.append({
            "name": "anthropic-fallback",
            "type": "anthropic",
            "url": "https://api.anthropic.com/v1/messages",
            "key": anthropic_key,
            "model": os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001"),
            "max_tokens_cap": 16000,
        })

    return providers


def call_llm(prompt: str, task: str = "reasoning", max_tokens: int = 2000, json_mode: bool = False, timeout: int = 120) -> str:
    providers = _build_providers(task)
    if not providers:
        raise RuntimeError(
            "Aucune cle LLM configuree. Renseignez au moins GROQ_API_KEY, MISTRAL_API_KEY ou OPENROUTER_API_KEY."
        )

    errors = []
    for p in providers:
        eff_max_tokens = min(int(max_tokens), p["max_tokens_cap"])
        for attempt in range(2):
            try:
                if p["type"] == "openai":
                    headers = {
                        "Authorization": f"Bearer {p['key']}",
                        "Content-Type": "application/json",
                    }
                    headers.update(p.get("extra_headers", {}))
                    body = {
                        "model": p["model"],
                        "max_tokens": eff_max_tokens,
                        "temperature": 0.3 if json_mode else 0.6,
                        "messages": [{"role": "user", "content": prompt}],
                    }
                    if json_mode and not p["name"].startswith("openrouter:"):
                        body["response_format"] = {"type": "json_object"}

                    r = requests.post(p["url"], headers=headers, json=body, timeout=timeout)
                    if r.status_code == 429:
                        wait = 4 * (attempt + 1)
                        print(f"  ⏳ {p['name']} rate-limit (429), pause {wait}s...")
                        time.sleep(wait)
                        continue
                    if r.status_code >= 400:
                        detail = r.text.strip().replace("\n", " ")[:200]
                        raise RuntimeError(f"HTTP {r.status_code}: {detail}")
                    data = r.json()
                    content = (data["choices"][0]["message"]["content"] or "").strip()
                    if content:
                        time.sleep(1.2)
                        return content
                    raise RuntimeError("Reponse vide")
                else:
                    headers = {
                        "x-api-key": p["key"],
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    }
                    body = {
                        "model": p["model"],
                        "max_tokens": eff_max_tokens,
                        "messages": [{"role": "user", "content": prompt}],
                    }
                    r = requests.post(p["url"], headers=headers, json=body, timeout=timeout)
                    if r.status_code >= 400:
                        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
                    return r.json()["content"][0]["text"].strip()
            except Exception as e:
                errors.append(f"{p['name']} (try {attempt+1}): {str(e)[:220]}")
                if attempt == 0:
                    time.sleep(2)
        print(f"  ↪️ Bascule vers le fournisseur LLM suivant apres echec de {p['name']}")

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
