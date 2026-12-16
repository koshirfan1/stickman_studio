"""ElevenLabs text-to-speech for Stickman Studio (standard library only, no extra packages).

Design notes
- Every sentence is synthesized ONCE and stored in a local cache, so re-rendering the same
  text never spends credits again. The video length is matched afterwards with ffmpeg
  (see engine.tts_eleven_build), not by asking ElevenLabs to speak again.
- Voice ids are placed in a URL path, so they are validated before use.
- Several API keys may be stored (like the Groq keys). When one key runs out of credits, is rejected,
  rate-limited, or does not own the voice, the next key is used automatically.
- Network access goes through `_request`, which tests replace with a fake.
"""
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core.ai import split_keys

BASE = "https://api.elevenlabs.io"
UA = "StickmanStudio/1.0"
DEFAULT_MODEL = "eleven_multilingual_v2"
OUTPUT_FORMAT = "mp3_44100_128"  # default format; works on every plan
ID_RE = re.compile(r"[A-Za-z0-9_-]{5,64}")
MODEL_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".stickman_studio", "tts_cache")
CACHE_LIMIT_BYTES = 400 * 1024 * 1024
_sleep = time.sleep  # replaced in tests
MAX_KEYS = 10

_last_ok = 0          # index of the key that worked last, so an empty key is not tried first every time
NOTES = []            # messages such as "key X ran out, used key Y", shown to the user after a render
_lock = threading.Lock()

# Used when the models list cannot be loaded (no key yet, or the key cannot read models)
STATIC_MODELS = [
    {"id": "eleven_multilingual_v2", "name": "Multilingual v2 (29 languages, natural)", "languages": [], "urdu": False},
    {"id": "eleven_flash_v2_5", "name": "Flash v2.5 (32 languages, fast and cheaper)", "languages": [], "urdu": False},
    {"id": "eleven_v3", "name": "Eleven v3 (70+ languages incl. Urdu, most expressive)", "languages": [], "urdu": True},
]


class ElevenError(RuntimeError):
    def __init__(self, message, status_code=None, status=""):
        super().__init__(message)
        self.status_code = status_code
        self.status = status


class VoiceBatchStopped(RuntimeError):
    """A batch of per-line voices stopped (quota, rate limit, a rejected voice...). Every line before `line` is already
    saved in the clip cache, so running the same batch again continues there without paying twice."""
    def __init__(self, line, total, reason, status_code=None):
        self.line, self.total, self.reason, self.status_code = line, total, str(reason).strip(), status_code
        self.done = list(range(1, line))
        finished = ("No line was finished yet." if not self.done else
                    f"Line {self.done[0]} is finished and saved." if len(self.done) == 1 else
                    f"Lines {self.done[0]}-{self.done[-1]} are finished and saved.")
        super().__init__(f"ElevenLabs stopped at line {line} of {total}: {self.reason.rstrip('.')}. {finished} "
                         "Run it again to continue from there; finished lines are not paid for twice.")


# ------------------------------------------------------------------ low level
def _headers(key, json_body=False, accept="application/json"):
    h = {"xi-api-key": key, "accept": accept, "user-agent": UA}
    if json_body:
        h["content-type"] = "application/json"
    return h


def _http_error(code, raw):
    """Turn an ElevenLabs error response into one clear sentence."""
    detail = None
    try:
        detail = json.loads(raw.decode("utf-8", "ignore")).get("detail")
    except Exception:
        pass
    status = msg = ""
    if isinstance(detail, dict):
        status = str(detail.get("status") or detail.get("code") or "")
        msg = str(detail.get("message") or "")
    elif isinstance(detail, str):
        msg = detail
    elif isinstance(detail, list) and detail:
        first = detail[0]
        msg = str(first.get("msg") if isinstance(first, dict) else first)
    low = f"{status} {msg}".lower()
    if code == 402 or "paid_plan_required" in low or "payment_required" in low:
        text = ("This voice needs a paid ElevenLabs plan: free plans can only use 'premade' voices through the API. "
                "Pick a premade voice or upgrade your plan.")
    elif "quota" in low:
        text = "Your ElevenLabs credits are used up. Wait for the monthly reset or upgrade your plan."
    elif code == 401:
        text = "ElevenLabs rejected the API key, or the key does not have permission for this action. " + msg
    elif code == 404 and "voice" in low:
        text = "That voice was not found in your ElevenLabs account."
    elif code == 429:
        text = "ElevenLabs is receiving too many requests at once. Wait a moment and try again."
    elif code == 422:
        text = "ElevenLabs could not process this request: " + (msg or "invalid value")
    else:
        text = f"ElevenLabs error {code}: {msg or 'unknown error'}"
    return ElevenError(text.strip(), code, status)


def _request(method, url, headers, body=None, timeout=120):
    """Return (http_status, response_bytes). Raises ElevenError."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        raise _http_error(e.code, e.read())
    except urllib.error.URLError as e:
        raise ElevenError("Cannot reach ElevenLabs. Check your internet connection. " + str(e.reason))


def tag(key):
    """Safe label for a key in messages: only the last 4 characters."""
    key = (key or "").strip()
    return "\u2022\u2022\u2022\u2022" + key[-4:] if len(key) >= 4 else "\u2022\u2022\u2022\u2022"


def get_keys(cfg):
    keys = split_keys(cfg.get("api_key"))
    if not keys:
        raise ElevenError("No ElevenLabs API key. Open Settings and paste your key.")
    return keys


def _switchable(e):
    """Errors another key could fix: bad key, no credits, paid-only voice, voice not in this account, rate limit."""
    return e.status_code in (401, 402, 404, 429)


def _short(e):
    return str(e).split(". ")[0].rstrip(".")[:100]


def pop_notes():
    with _lock:
        notes, NOTES[:] = list(NOTES), []
    return notes


def _scrub(text, keys):
    """An API key never appears in a message: it is replaced by its short label."""
    for k in keys:
        if len(k) >= 8:
            text = text.replace(k, tag(k))
    return text


def _with_keys(cfg, fn):
    """Run fn(key, patient) with the stored keys, starting at the one that worked last."""
    try:
        return _with_keys_raw(cfg, fn)
    except ElevenError as e:
        keys = split_keys(cfg.get("api_key"))
        e.args = (_scrub(str(e), keys),)
        raise


def _with_keys_raw(cfg, fn):
    global _last_ok
    keys = get_keys(cfg)
    n, fails = len(keys), []
    start = _last_ok % n
    for step in range(n):
        i = (start + step) % n
        try:
            result = fn(keys[i], n == 1)
        except ElevenError as e:
            if n == 1 or not _switchable(e):
                raise
            fails.append((keys[i], e))
            continue
        _last_ok = i
        if fails:
            with _lock:
                NOTES.append("ElevenLabs: " + "; ".join(f"key {tag(k)}: {_short(e)}" for k, e in fails)
                             + f". Used key {tag(keys[i])} instead.")
        return result
    last = fails[-1][1]
    raise ElevenError(f"All {n} ElevenLabs keys failed:\n" + "\n".join(f"- key {tag(k)}: {e}" for k, e in fails),
                      last.status_code, last.status)


def check_voice_id(voice_id):
    voice_id = str(voice_id or "").strip()
    if not ID_RE.fullmatch(voice_id):
        raise ElevenError("Invalid ElevenLabs voice id.")
    return voice_id


def resolve_model(cfg):
    m = str(cfg.get("model") or "").strip()
    return m if MODEL_RE.fullmatch(m or "") else DEFAULT_MODEL


# ------------------------------------------------------------------ speech
def voice_settings(stability=None, style=None, speed=None):
    """Only the settings a person actually changed (defaults: stability .5, style 0, speed 1) are sent, so an
    untouched character behaves, and is cached, exactly as before. Speed is limited to ElevenLabs' 0.7-1.2."""
    out = {}
    try:
        if stability is not None and abs(float(stability) - 0.5) > 1e-6:
            out["stability"] = round(max(0.0, min(1.0, float(stability))), 2)
        if style is not None and abs(float(style)) > 1e-6:
            out["style"] = round(max(0.0, min(1.0, float(style))), 2)
        if speed is not None and abs(float(speed) - 1.0) > 1e-6:
            out["speed"] = round(max(0.7, min(1.2, float(speed))), 2)
    except (TypeError, ValueError):
        return {}
    return out


def _settings_key(settings):
    return json.dumps(settings, sort_keys=True) if settings else ""


def synth(cfg, voice_id, text, model=None, settings=None):
    """Return mp3 bytes for `text`. One billed request per call (the next key is used if one is exhausted)."""
    voice_id = check_voice_id(voice_id)
    if not str(text or "").strip():
        raise ElevenError("Nothing to speak: the text is empty.")
    url = f"{BASE}/v1/text-to-speech/{voice_id}?output_format={OUTPUT_FORMAT}"
    body = {"text": text, "model_id": model or resolve_model(cfg)}
    if settings:
        body["voice_settings"] = dict(settings)

    def one(key, patient):
        for attempt in range(3):
            try:
                _, audio = _request("POST", url, _headers(key, True, "audio/mpeg"), body, timeout=180)
                if not audio:
                    raise ElevenError("ElevenLabs returned empty audio. Try again.")
                return audio
            except ElevenError as e:
                # server trouble is the same for every key; a rate limit is only waited out when there is no other key
                retry = e.status_code in (500, 502, 503, 504) or (patient and e.status_code == 429)
                if not retry or attempt == 2:
                    raise
                _sleep(1.5 * (attempt + 1))

    return _with_keys(cfg, one)


def _prune_cache():
    try:
        files = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.endswith(".mp3")]
        info = [(os.path.getmtime(p), os.path.getsize(p), p) for p in files]
        total = sum(s for _, s, _ in info)
        for _, size, path in sorted(info):
            if total <= CACHE_LIMIT_BYTES:
                break
            os.remove(path)
            total -= size
    except OSError:
        pass


def _cache_name(model, voice_id, text, settings=None):
    parts = [OUTPUT_FORMAT, model, voice_id, text]
    if settings:                      # only when changed, so every older cached clip stays valid
        parts.append(_settings_key(settings))
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest() + ".mp3"


def synth_cached(cfg, voice_id, text, model=None, settings=None):
    """Return (path_to_mp3, from_cache). The same text + voice + model + settings is only ever billed once."""
    model = model or resolve_model(cfg)
    voice_id = check_voice_id(voice_id)
    name = _cache_name(model, voice_id, text, settings)
    path = os.path.join(CACHE_DIR, name)
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        try:
            os.utime(path)  # remember recent use for pruning
        except OSError:
            pass
        return path, True
    audio = synth(cfg, voice_id, text, model, settings)
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        part = path + f".{os.getpid()}.part"
        with open(part, "wb") as f:
            f.write(audio)
            f.flush()
            os.fsync(f.fileno())
        os.replace(part, path)
        _prune_cache()
    except OSError:  # cache folder not writable: still work, just without caching
        fd, path = tempfile.mkstemp(suffix=".mp3")
        with os.fdopen(fd, "wb") as f:
            f.write(audio)
    return path, False


def cache_status(cfg, lines):
    """Return cache hit/new character counts for [(voice_id,text,model)] without making network requests."""
    new_chars = cached_chars = 0
    for line in lines:
        voice_id, text, model = line[:3]
        settings = line[3] if len(line) > 3 else None
        try:
            model = model or resolve_model(cfg)
            voice_id = check_voice_id(voice_id)
        except ElevenError:
            continue
        name = _cache_name(model, voice_id, text, settings)
        path = os.path.join(CACHE_DIR, name)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            cached_chars += len(text)
        else:
            new_chars += len(text)
    return {"new_characters": new_chars, "cached_characters": cached_chars}


# ------------------------------------------------------------------ account info
def _list_voices_one(key):
    out, token = [], None
    for _ in range(6):  # at most 600 voices
        url = f"{BASE}/v2/voices?page_size=100"
        if token:
            url += "&next_page_token=" + urllib.parse.quote(str(token))
        _, raw = _request("GET", url, _headers(key))
        d = json.loads(raw.decode("utf-8"))
        for v in d.get("voices", []):
            vid = str(v.get("voice_id") or "")
            if ID_RE.fullmatch(vid):
                lab = v.get("labels") if isinstance(v.get("labels"), dict) else {}
                out.append({"id": vid, "name": str(v.get("name") or vid), "category": str(v.get("category") or ""),
                            "gender": str(lab.get("gender") or "").lower(), "age": str(lab.get("age") or "").lower(),
                            "accent": str(lab.get("accent") or "").lower(),
                            "use_case": str(lab.get("use_case") or lab.get("usecase") or "").lower(),
                            "descriptive": str(lab.get("descriptive") or "").lower(),
                            "description": str(v.get("description") or "")[:160]})
        token = d.get("next_page_token")
        if not d.get("has_more") or not token:
            break
    return out


def list_voices(cfg, errors=None):
    """Voices of all stored keys, merged: [{id, name, category}], premade first.
    Keys that fail are skipped (reasons are appended to `errors`); it only raises when no key works."""
    keys = get_keys(cfg)
    merged, failed = {}, []
    for k in keys:
        try:
            for v in _list_voices_one(k):
                merged.setdefault(v["id"], v)
        except ElevenError as e:
            failed.append((k, e))
    if failed and len(failed) == len(keys):
        if len(keys) == 1:
            raise failed[0][1]
        raise ElevenError(f"All {len(keys)} ElevenLabs keys failed:\n" + "\n".join(f"- key {tag(k)}: {e}" for k, e in failed))
    if errors is not None:
        errors.extend(f"key {tag(k)}: {e}" for k, e in failed)
    return sorted(merged.values(), key=lambda v: (v["category"] != "premade", v["name"].lower()))


def get_voice(cfg, voice_id):
    """Details of ONE voice by id (GET /v1/voices/{voice_id}): {voice_id, name, category, labels, description,
    verified_languages, preview_url}. Only the id (in the URL) and the key (in a header) are sent. A voice of the shared
    Voice Library that the account has not added answers 404, which the caller reports plainly."""
    voice_id = check_voice_id(voice_id)

    def one(key, patient):
        _, raw = _request("GET", f"{BASE}/v1/voices/{voice_id}", _headers(key))
        d = json.loads(raw.decode("utf-8"))
        if not isinstance(d, dict):
            raise ElevenError("ElevenLabs sent an answer this app cannot read.")
        langs = [x for x in (d.get("verified_languages") or []) if isinstance(x, dict)]
        return {"voice_id": voice_id, "name": str(d.get("name") or ""), "category": str(d.get("category") or ""),
                "labels": {str(k): str(v) for k, v in (d.get("labels") or {}).items()} if isinstance(d.get("labels"), dict) else {},
                "description": str(d.get("description") or "")[:300],
                "verified_languages": [str(x.get("language") or "") for x in langs if x.get("language")],
                "preview_url": str(d.get("preview_url") or "")}
    return _with_keys(cfg, one)


def list_models(cfg):
    """Text-to-speech models with their languages (taken from the first key that works)."""
    def one(key, patient):
        _, raw = _request("GET", f"{BASE}/v1/models", _headers(key))
        arr = json.loads(raw.decode("utf-8"))
        res = []
        for m in arr if isinstance(arr, list) else []:
            mid = str(m.get("model_id") or "")
            if not MODEL_RE.fullmatch(mid) or m.get("can_do_text_to_speech") is False:
                continue
            langs = [str(x.get("name") or "") for x in (m.get("languages") or []) if isinstance(x, dict)]
            res.append({"id": mid, "name": str(m.get("name") or mid), "languages": langs,
                        "urdu": any("urdu" in x.lower() for x in langs)})
        return res
    return _with_keys(cfg, one)


def _subscription_one(key):
    _, raw = _request("GET", f"{BASE}/v1/user/subscription", _headers(key))
    d = json.loads(raw.decode("utf-8"))
    used, limit = int(d.get("character_count") or 0), int(d.get("character_limit") or 0)
    return {"tier": str(d.get("tier") or ""), "used": used, "limit": limit,
            "remaining": max(0, limit - used), "reset_unix": d.get("next_character_count_reset_unix")}


def subscription(cfg):
    """Credits of the first key that works: {tier, used, limit, remaining, reset_unix}."""
    return _with_keys(cfg, lambda key, patient: _subscription_one(key))


def subscriptions(cfg):
    """One row per stored key: {key, ok, tier, used, limit, remaining} or {key, ok: False, error}."""
    rows = []
    for k in get_keys(cfg):
        row = {"key": tag(k)}
        try:
            row.update(_subscription_one(k), ok=True)
        except ElevenError as e:
            if e.status_code == 401 and "quota" not in (e.status or "").lower():
                # a key limited to text-to-speech cannot read the balance but may still work
                try:
                    row.update(ok=True, tier="", used=0, limit=0, remaining=0, voices=len(_list_voices_one(k)),
                               note="works, but cannot read the credit balance")
                    rows.append(row)
                    continue
                except ElevenError:
                    pass
            row.update(ok=False, error=str(e))
        rows.append(row)
    return rows
