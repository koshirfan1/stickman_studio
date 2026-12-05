"""ElevenLabs text-to-speech for Stickman Studio (standard library only, no extra packages).

Design notes
- Every sentence is synthesized ONCE and stored in a local cache, so re-rendering the same
  text never spends credits again. The video length is matched afterwards with ffmpeg
  (see engine.tts_eleven_build), not by asking ElevenLabs to speak again.
- Voice ids are placed in a URL path, so they are validated before use.
- Network access goes through `_request`, which tests replace with a fake.
"""
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://api.elevenlabs.io"
UA = "StickmanStudio/1.0"
DEFAULT_MODEL = "eleven_multilingual_v2"
OUTPUT_FORMAT = "mp3_44100_128"  # default format; works on every plan
ID_RE = re.compile(r"[A-Za-z0-9_-]{5,64}")
MODEL_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".stickman_studio", "tts_cache")
CACHE_LIMIT_BYTES = 400 * 1024 * 1024
_sleep = time.sleep  # replaced in tests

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


def _key(cfg):
    key = (cfg.get("api_key") or "").strip()
    if not key:
        raise ElevenError("No ElevenLabs API key. Open Settings and paste your key.")
    return key


def check_voice_id(voice_id):
    voice_id = str(voice_id or "").strip()
    if not ID_RE.fullmatch(voice_id):
        raise ElevenError("Invalid ElevenLabs voice id.")
    return voice_id


def resolve_model(cfg):
    m = str(cfg.get("model") or "").strip()
    return m if MODEL_RE.fullmatch(m or "") else DEFAULT_MODEL


# ------------------------------------------------------------------ speech
def synth(cfg, voice_id, text, model=None):
    """Return mp3 bytes for `text`. One billed request per call."""
    key = _key(cfg)
    voice_id = check_voice_id(voice_id)
    if not str(text or "").strip():
        raise ElevenError("Nothing to speak: the text is empty.")
    url = f"{BASE}/v1/text-to-speech/{voice_id}?output_format={OUTPUT_FORMAT}"
    body = {"text": text, "model_id": model or resolve_model(cfg)}
    last = None
    for attempt in range(3):
        try:
            _, audio = _request("POST", url, _headers(key, True, "audio/mpeg"), body, timeout=180)
            if not audio:
                raise ElevenError("ElevenLabs returned empty audio. Try again.")
            return audio
        except ElevenError as e:
            last = e
            if e.status_code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            _sleep(1.5 * (attempt + 1))
    raise last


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


def synth_cached(cfg, voice_id, text, model=None):
    """Return (path_to_mp3, from_cache). The same text + voice + model is only ever billed once."""
    model = model or resolve_model(cfg)
    voice_id = check_voice_id(voice_id)
    name = hashlib.sha256("\x1f".join([OUTPUT_FORMAT, model, voice_id, text]).encode("utf-8")).hexdigest() + ".mp3"
    path = os.path.join(CACHE_DIR, name)
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        try:
            os.utime(path)  # remember recent use for pruning
        except OSError:
            pass
        return path, True
    audio = synth(cfg, voice_id, text, model)
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        part = path + f".{os.getpid()}.part"
        with open(part, "wb") as f:
            f.write(audio)
        os.replace(part, path)
        _prune_cache()
    except OSError:  # cache folder not writable: still work, just without caching
        fd, path = tempfile.mkstemp(suffix=".mp3")
        with os.fdopen(fd, "wb") as f:
            f.write(audio)
    return path, False


# ------------------------------------------------------------------ account info
def list_voices(cfg):
    """Voices available to this account: [{id, name, category}], premade first."""
    key = _key(cfg)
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
                out.append({"id": vid, "name": str(v.get("name") or vid), "category": str(v.get("category") or "")})
        token = d.get("next_page_token")
        if not d.get("has_more") or not token:
            break
    out.sort(key=lambda v: (v["category"] != "premade", v["name"].lower()))
    return out


def list_models(cfg):
    """Text-to-speech models of this account with their languages."""
    key = _key(cfg)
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


def subscription(cfg):
    """Credits information: {tier, used, limit, remaining, reset_unix}."""
    key = _key(cfg)
    _, raw = _request("GET", f"{BASE}/v1/user/subscription", _headers(key))
    d = json.loads(raw.decode("utf-8"))
    used, limit = int(d.get("character_count") or 0), int(d.get("character_limit") or 0)
    return {"tier": str(d.get("tier") or ""), "used": used, "limit": limit,
            "remaining": max(0, limit - used), "reset_unix": d.get("next_character_count_reset_unix")}
