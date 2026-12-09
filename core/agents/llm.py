"""One place that talks to the AI and insists on valid JSON: ask -> parse -> validate -> retry with the error."""
import json

from core import ai
from core.agents.schemas import SchemaError

MAX_RETRIES = 2


def ai_available(cfg):
    """True when the saved settings are enough to call the chosen provider."""
    cfg = cfg or {}
    p = cfg.get("provider", "claude")
    if p == "gemini":
        return bool(ai.split_keys(cfg.get("gemini_api_key")) or ai.split_keys(cfg.get("groq_api_key")))
    if p == "groq":
        return bool(ai.split_keys(cfg.get("groq_api_key")))
    if p == "ollama":
        return True
    return bool((cfg.get("api_key") or "").strip())


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def call_json(cfg, system, user, normalize, max_tokens=4096, retries=MAX_RETRIES, ask_fn=None):
    """Return normalize(parsed JSON). A broken answer is sent back to the AI with the error, at most `retries` times.

    Network / key / rate-limit errors are NOT retried here (another try fails the same way); they propagate.
    `ask_fn(cfg, system, user, max_tokens)` can be replaced in tests.
    """
    ask_fn = ask_fn or ai.ask
    prompt, last = user, None
    for _ in range(retries + 1):
        text = ask_fn(cfg, system, prompt, max_tokens)
        try:
            return normalize(ai.parse_json(text))
        except (SchemaError, RuntimeError, ValueError, TypeError, KeyError) as e:
            last = e
            prompt = (f"{user}\n\nYour previous answer was invalid ({e}). "
                      "Return the corrected JSON object only, nothing else.")
    raise RuntimeError(f"The AI kept returning an invalid answer: {last}")
