"""AI director: topic -> full video plan (script split into scenes + title + description + hashtags)."""
import json, re, urllib.request, urllib.error

THEMES = ("auto", "rain", "day", "night")
POSES = ("normal", "question", "excited")
LANGS = {
    "English (UK)": "British English",
    "English (US)": "American English",
    "Roman Urdu (Urdu in English letters)": "Roman Urdu: Urdu written in English/Latin letters, simple spoken style",
    "Urdu (Urdu script)": "Urdu in Urdu script",
    "Roman Hindi": "Hindi written in English/Latin letters, simple spoken style",
}
STYLES = ["Educational / facts", "Funny", "Storytelling", "Motivational", "Mystery / scary", "News explainer", "Life lessons"]

SYSTEM = """You are the director and scriptwriter of short stick-figure videos for TikTok and YouTube Shorts.
You always answer with ONE valid JSON object and nothing else (no markdown, no explanation).
Writing rules: strong hook in the very first sentence, short spoken sentences (max 18 words each), no emojis, no stage directions,
original content only (never copy songs, books or articles), factual claims must be accurate and not exaggerated, end with a short call to action."""

SCHEMA = """JSON schema:
{"title": "max 4 words, shown on screen",
 "subtitle": "max 6 words",
 "scenes": [{"text": "one or two spoken sentences", "theme": "auto|rain|day|night", "pose": "normal|question|excited"}],
 "description": "YouTube/TikTok description, 2-3 sentences",
 "hashtags": ["#tag1", "#tag2"]}
Use pose "question" for questions, "excited" for surprising or energetic lines, otherwise "normal".
Use theme "auto" unless the mood clearly needs rain (sad, UK, cold), night (mystery, sleep, danger) or day (happy, success)."""

class AIError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status

def _post(url, headers, body, timeout=180):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "ignore")[:300]
        if e.code in (401, 403): raise AIError("API key rejected. Check your key in Settings.\n" + msg, e.code)
        if e.code == 429: raise AIError("Too many requests / limit reached. Wait a bit and try again.\n" + msg, e.code)
        raise AIError(f"AI error {e.code}: {msg}", e.code)
    except urllib.error.URLError as e:
        raise RuntimeError("Cannot reach the AI service (internet or Ollama not running): " + str(e.reason))

DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5"
# Retired by Anthropic: requests fail, so configs saved with these are moved to the default
RETIRED_MODELS = {"claude-sonnet-4-20250514", "claude-sonnet-4-0", "claude-sonnet-4-5-20250929", "claude-sonnet-4-5",
                  "claude-3-7-sonnet-20250219", "claude-3-5-sonnet-20241022", "claude-3-5-sonnet-20240620"}

def resolve_model(model):
    model = (model or "").strip()
    return DEFAULT_CLAUDE_MODEL if not model or model in RETIRED_MODELS else model

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_TOKEN_BUDGET = 7500  # free tier allows 8000 tokens/minute and counts the requested answer size too

_groq_next = 0  # index of the key that worked last, so a limited key is not retried first every time

def split_keys(text):
    """Several keys may be stored in one setting, separated by commas, spaces or new lines."""
    return list(dict.fromkeys(k for k in re.split(r"[\s,;]+", str(text or "")) if k))

def _post_with_keys(keys, body):
    global _groq_next
    start, last = _groq_next % len(keys), None
    for step in range(len(keys)):
        i = (start + step) % len(keys)
        try:
            # Groq sits behind Cloudflare, which rejects urllib's default User-Agent
            r = _post(GROQ_URL, {"authorization": f"Bearer {keys[i]}", "content-type": "application/json",
                                 "user-agent": "StickmanStudio/1.0"}, body)
            _groq_next = i
            return r
        except AIError as e:
            if e.status not in (401, 403, 429): raise  # another key would fail the same way
            last = e
    if len(keys) == 1: raise last
    raise AIError(f"All {len(keys)} Groq keys failed. Last error: {last}", last.status)

def _ask_groq(cfg, system, user, max_tokens):
    keys = split_keys(cfg.get("groq_api_key"))
    if not keys: raise RuntimeError("No Groq API key. Open Settings and paste your free key from console.groq.com/keys.")
    model = (cfg.get("groq_model") or "").strip() or DEFAULT_GROQ_MODEL
    prompt_estimate = len((system + user).encode("utf-8")) // 3
    room = GROQ_TOKEN_BUDGET - prompt_estimate
    if room < 1000: raise RuntimeError("This is too long for Groq's free limit. Use a shorter video or fewer scenes.")
    body = {"model": model, "temperature": .7, "max_completion_tokens": min(max_tokens + 2000, room),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if "gpt-oss" in model: body["reasoning_effort"] = "low"  # keep thinking from eating the token budget
    if "JSON" in system: body["response_format"] = {"type": "json_object"}
    r = _post_with_keys(keys, body)
    choice = (r.get("choices") or [{}])[0]
    text = (choice.get("message") or {}).get("content") or ""
    if not text.strip(): raise RuntimeError("AI returned an empty answer. Try again or shorten the video.")
    return text

# Gemini is used for planning and prop drawings. Planning can fall back to Groq when Gemini is unavailable.
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
GEMINI_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")  # the model id goes into the URL path, so keep it plain
MAX_GEMINI_KEYS = 10

_gemini_next = 0  # index of the key that worked last, so a limited key is not retried first every time

def gemini_model_name(cfg):
    model = (cfg.get("gemini_model") or "").strip() or DEFAULT_GEMINI_MODEL
    if model.startswith("models/"): model = model[len("models/"):]
    if not GEMINI_MODEL_RE.fullmatch(model): raise RuntimeError("The Gemini model name contains invalid characters.")
    return model

def _gemini_once(key, model, system, user, max_tokens):
    # thinking tokens count toward maxOutputTokens on current Gemini models, so leave room like the Claude path does
    gen = {"temperature": .7, "maxOutputTokens": min(max_tokens + 4000, 32000)}
    if "JSON" in system: gen["responseMimeType"] = "application/json"
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": gen}
    # the key travels in a header, never in the URL, so it cannot end up in an error message or a log
    r = _post(GEMINI_URL.format(model=model), {"x-goog-api-key": key, "content-type": "application/json"}, body, timeout=300)
    cand = (r.get("candidates") or [{}])[0]
    parts = (cand.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
    if not text.strip():
        block = (r.get("promptFeedback") or {}).get("blockReason")
        if block: raise RuntimeError(f"Gemini blocked this request ({block}). Try different wording.")
        why = cand.get("finishReason")
        if why == "MAX_TOKENS": raise RuntimeError("Gemini ran out of room before it finished the answer. Try again or shorten the request.")
        if why and why != "STOP": raise RuntimeError(f"Gemini did not answer ({why}). Try different wording.")
        raise RuntimeError("AI returned an empty answer. Try again.")
    return text

def gemini_key_problem(err):
    """True when another key could fix this error: key rejected, quota/limit reached, or Gemini's 400 for a bad or expired key."""
    if not isinstance(err, AIError): return False
    if err.status in (401, 403, 429): return True
    return err.status == 400 and ("API_KEY_INVALID" in str(err) or "API key not valid" in str(err) or "API key expired" in str(err))

def ask_gemini(cfg, system, user, max_tokens=1500):
    """Ask Gemini with the saved keys (cfg["gemini_api_key"], one or many). When a key is rejected or out of quota the
    next one is used; any other error (blocked text, server error, bad request) is NOT passed on to other keys."""
    global _gemini_next
    keys = split_keys(cfg.get("gemini_api_key"))
    if not keys: raise RuntimeError("No Gemini API key. Open Settings and paste your key from aistudio.google.com/apikey.")
    model = gemini_model_name(cfg)
    start, last = _gemini_next % len(keys), None
    for step in range(len(keys)):
        i = (start + step) % len(keys)
        try:
            text = _gemini_once(keys[i], model, system, user, max_tokens)
            _gemini_next = i
            return text
        except AIError as e:
            if not gemini_key_problem(e): raise
            last = e
    if len(keys) == 1: raise last
    raise AIError(f"All {len(keys)} Gemini keys failed. Last error: {last}", last.status)

def ask(cfg, system, user, max_tokens=4096):
    if cfg.get("provider") == "gemini":
        try:
            return ask_gemini(cfg, system, user, max_tokens)
        except (AIError, RuntimeError, urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as gemini_error:
            import logging
            logging.getLogger(__name__).warning("Gemini failed; trying Groq fallback: %s", gemini_error)
            try:
                return _ask_groq(cfg, system, user, max_tokens)
            except (AIError, RuntimeError, urllib.error.URLError, TimeoutError, ValueError, KeyError) as groq_error:
                raise RuntimeError(f"Gemini failed ({gemini_error}); Groq fallback also failed ({groq_error}).") from groq_error
    if cfg.get("provider") == "groq":
        return _ask_groq(cfg, system, user, max_tokens)
    if cfg.get("provider") == "ollama":
        base = cfg.get("ollama_url", "http://localhost:11434").rstrip("/")
        r = _post(base + "/api/chat", {"content-type": "application/json"},
                  {"model": cfg.get("ollama_model", "llama3.1"), "stream": False, "format": "json", "options": {"temperature": .7},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=600)
        return r["message"]["content"]
    key = (cfg.get("api_key") or "").strip()
    if not key: raise RuntimeError("No API key. Open the Settings tab and paste your Claude API key (or choose Ollama).")
    r = _post("https://api.anthropic.com/v1/messages",
              {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
              # newer models think before answering and that counts toward max_tokens, so leave room
              {"model": resolve_model(cfg.get("model")), "max_tokens": max_tokens + 4000, "system": system,
               "messages": [{"role": "user", "content": user}]}, timeout=600)
    text = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
    if r.get("stop_reason") == "refusal": raise RuntimeError("The AI declined this request. Try a different topic.")
    if not text.strip(): raise RuntimeError("AI returned an empty answer. Try again.")
    return text

def parse_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a: raise RuntimeError("AI did not return a plan. Try again.")
    try: return json.loads(t[a:b + 1])
    except Exception: raise RuntimeError("AI returned broken JSON. Press the button again.")

def normalize(d):
    scenes = []
    for s in d.get("scenes", []):
        text = str(s.get("text", "")).strip()
        if not text: continue
        th = s.get("theme", "auto"); po = s.get("pose", "normal")
        sc = {"text": text, "theme": th if th in THEMES else "auto", "pose": po if po in POSES else "normal"}
        try:
            spk = int(s.get("speaker", 0) or 0)
        except (TypeError, ValueError):
            spk = 0
        if 0 < spk <= 2: sc["speaker"] = spk   # storybook look only; 0 (the narrator) is the default
        scenes.append(sc)
    if not scenes: raise RuntimeError("AI returned no scenes. Try again with a clearer topic.")
    tags = [("#" + str(t).lstrip("# ").replace(" ", "")) for t in d.get("hashtags", []) if str(t).strip()]
    return {"title": str(d.get("title", "")).strip(), "subtitle": str(d.get("subtitle", "")).strip(), "scenes": scenes,
            "description": str(d.get("description", "")).strip(), "hashtags": tags}

def direct(cfg, topic, minutes, language, style, notes=""):
    words = int(minutes * 150); n_sc = max(4, round(words / 22))
    user = (f"Create a stick figure video plan.\nTopic / idea: {topic}\nTarget length: {minutes} minutes = about {words} spoken words "
            f"(stay within 10%), around {n_sc} scenes.\nLanguage: {LANGS.get(language, language)}.\nStyle: {style}.\n"
            f"{('Extra instructions: ' + notes) if notes else ''}\n\n{SCHEMA}")
    return normalize(parse_json(ask(cfg, SYSTEM, user, max_tokens=min(8000, 1500 + words * 4))))

def edit(cfg, plan, instruction, language=None):
    cur = json.dumps({"title": plan.get("title", ""), "subtitle": plan.get("subtitle", ""), "scenes": plan["scenes"],
                      "description": plan.get("description", ""), "hashtags": plan.get("hashtags", [])}, ensure_ascii=False)
    user = (f"Here is the current video plan:\n{cur}\n\nChange it as follows: {instruction}\n"
            f"{('Keep the language: ' + LANGS.get(language, language)) if language else ''}\n"
            f"Return the complete updated plan.\n\n{SCHEMA}")
    return normalize(parse_json(ask(cfg, SYSTEM, user, max_tokens=8000)))

def ideas(cfg, niche, n=10, language="English (UK)"):
    user = (f"Give {n} viral-style short video ideas for the niche: {niche}. Language of titles: {LANGS.get(language, language)}.\n"
            'Return JSON only: {"ideas": [{"title": "...", "hook": "first sentence of the video"}]}')
    d = parse_json(ask(cfg, SYSTEM, user, max_tokens=2000))
    out = [{"title": str(i.get("title", "")).strip(), "hook": str(i.get("hook", "")).strip()} for i in d.get("ideas", []) if i.get("title")]
    if not out: raise RuntimeError("No ideas returned. Try again.")
    return out


def from_transcript(cfg, scenes, style="Storytelling"):
    """Enrich Whisper-transcribed scenes with title, subtitle, description, hashtags, and per-scene theme/pose."""
    items = [{"index": i, "text": sc.get("text", "")} for i, sc in enumerate(scenes) if (sc.get("text") or "").strip()]
    if not items:
        raise RuntimeError("Transcript has no text to analyze.")
    user = (
        f"Analyze this transcribed audio script (already split into {len(items)} timed caption chunks).\n"
        f"Style hint: {style}.\n"
        f"Chunks:\n{json.dumps(items, ensure_ascii=False)}\n\n"
        "Keep the exact same number of scenes and keep each scene's spoken text unchanged (only minor punctuation fixes if needed).\n"
        "Return JSON only:\n"
        '{"title": "max 4 words, shown on screen", "subtitle": "max 6 words", '
        '"scenes": [{"index": 0, "theme": "auto|rain|day|night", "pose": "normal|question|excited"}], '
        '"description": "YouTube/TikTok description, 2-3 sentences", "hashtags": ["#tag1", "#tag2"]}'
    )
    d = parse_json(ask(cfg, SYSTEM, user, max_tokens=4096))
    by_idx = {}
    for entry in d.get("scenes", []):
        if isinstance(entry, dict) and "index" in entry:
            try:
                by_idx[int(entry["index"])] = entry
            except Exception:
                pass
    merged = []
    for i, sc in enumerate(scenes):
        ai_sc = by_idx.get(i, {})
        th = ai_sc.get("theme", sc.get("theme", "auto"))
        po = ai_sc.get("pose", sc.get("pose", "normal"))
        out_sc = dict(sc)
        out_sc["theme"] = th if th in THEMES else "auto"
        out_sc["pose"] = po if po in POSES else "normal"
        merged.append(out_sc)
    tags = [("#" + str(t).lstrip("# ").replace(" ", "")) for t in d.get("hashtags", []) if str(t).strip()]
    return {
        "title": str(d.get("title", "")).strip(),
        "subtitle": str(d.get("subtitle", "")).strip(),
        "scenes": merged,
        "description": str(d.get("description", "")).strip(),
        "hashtags": tags,
    }
