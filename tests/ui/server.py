"""The real Flask backend with FAKE voices and a FAKE AI, for the UI tests (tests/ui/run.js). Prints one JSON line with the port, then serves.

Nothing leaves this machine: ElevenLabs is a fake (clip lengths known), the director and the drawing AI are the fakes of
tests/test_design_flow.py, and every folder (projects, library copy, saved voices, settings, cache) is temporary.
A file named by the `flag` path in the printed line makes the fake ElevenLabs answer 429 (quota) while it exists.
"""
import contextlib
import json
import os
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from backend import api, studio  # noqa: E402
from core import ai, character_profiles, tts_eleven, voice_library  # noqa: E402
from core.agents import vocab  # noqa: E402
from core.assets import ai_props, registry  # noqa: E402
from tests.test_design_flow import KEY, Director, LineNet, People  # noqa: E402
from tests.test_voice_library import DETAILS  # noqa: E402
import json as _json  # noqa: E402


class UiNet(LineNet):
    """The fake ElevenLabs of the design tests, plus voice details (GET /v1/voices/<id>) and a clip for any other text."""
    def __init__(self, flag):
        super().__init__()
        self.flag = flag
        self.default = next(iter(self.mp3s.values()))

    def __call__(self, method, url, headers, body=None, timeout=120):
        if "/v1/voices/" in url:
            vid = url.rsplit("/", 1)[1]
            if vid in DETAILS:
                return 200, _json.dumps(DETAILS[vid]).encode()
            raise tts_eleven._http_error(404, _json.dumps({"detail": {"status": "voice_not_found", "message": "no such voice"}}).encode())
        if "/v1/text-to-speech/" in url:
            if os.path.exists(self.flag):
                raise tts_eleven.ElevenError("quota exceeded", 429)
            self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
            return 200, self.mp3s.get(body["text"], self.default)
        return super(LineNet, self).__call__(method, url, headers, body, timeout)


def main():
    import logging
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    tmp = tempfile.mkdtemp(prefix="studio-ui-")
    lib = os.path.join(tmp, "library")
    shutil.copytree(registry.LIBRARY_ROOT, lib)
    flag = os.path.join(tmp, "quota")
    os.environ["STICKMAN_PROJECTS"] = os.path.join(tmp, "projects")
    with contextlib.ExitStack() as stack:
        enter = stack.enter_context
        enter(patch.object(api, "CFG_DIR", tmp))
        enter(patch.object(api, "CFG_FILE", os.path.join(tmp, "config.json")))
        enter(patch.object(tts_eleven, "_request", UiNet(flag)))
        enter(patch.object(tts_eleven, "_sleep", lambda s: None))
        enter(patch.object(tts_eleven, "CACHE_DIR", os.path.join(tmp, "cache")))
        enter(patch.object(voice_library, "LIB_FILE", os.path.join(tmp, "voices.json")))
        enter(patch.object(character_profiles, "PROFILE_DIR", tmp))
        enter(patch.object(character_profiles, "PROFILE_FILE", os.path.join(tmp, "profiles.json")))
        enter(patch.object(registry, "LIBRARY_ROOT", lib))
        enter(patch.object(studio, "LIBRARY_ROOT", lib))
        enter(patch.object(ai, "ask", Director()))
        enter(patch.object(ai_props, "props_ask_fn", lambda cfg, max_tokens=1500: People()))
        vocab._lib.library_root = lib
        vocab._lib.load(force=True)
        api.app.test_client().post("/config", json={"eleven_api_key": KEY, "eleven_model": "eleven_v3", "provider": "gemini", "gemini_api_key": "good_key_1234"})
        from werkzeug.serving import make_server
        srv = make_server("127.0.0.1", 0, api.app, threaded=True)
        print(json.dumps({"port": srv.server_port, "flag": flag, "key": KEY, "projects": os.environ["STICKMAN_PROJECTS"]}), flush=True)
        try:
            srv.serve_forever()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
