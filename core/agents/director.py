"""Analyst + SceneDirector in ONE call (saves a request on Groq's free limit): script -> cast, locations, shots."""
from core.agents import llm, schemas, vocab

SYSTEM = ("You are the scene director of short cartoon videos. You answer with ONE valid JSON object and nothing else. "
          "You only use the ids you are given; never invent ids.")

RULES = """Plan the shots for this script.
Rules:
- Every line id must be in exactly one shot, in order. A shot covers 1-2 consecutive lines.
- Keep the same location for consecutive shots; change it only when the story moves somewhere else (then use a transition).
- Pick time and weather from the story's mood (night for mystery/danger, rain for sad/cold, otherwise day/evening).
- cast_present: characters visible in the shot (the speaker is added automatically).
- emotion: how the speaker feels in this shot. props: at most 3 that fit the line and the location.
JSON: {"cast":[{"id":"chacha","role":"narrator"}],"mood":"few words","shots":[{"line_ids":[1,2],"location":"street","time":"evening",
"weather":"clear","cast_present":["chacha"],"emotion":"happy","props":["prop.tree"],"camera":{"shot":"medium","move":"none"},"transition_in":"cut"}]}"""


def plan(cfg, script, ask_fn=None):
    """Returns {"analysis":..., "shots":...} (validated). `repairs` lists everything that had to be fixed."""
    lines = [{"id": ln["id"], "speaker": ln["speaker"], "text": ln["text"]} for ln in script["lines"]]
    user = f"{RULES}\n\nAllowed ids:\n{vocab.ids_prompt()}\n\nScript lines:\n{llm.dumps(lines)}"
    repairs = []

    def norm(data):
        repairs.clear()
        return schemas.normalize_shots(data, script, repairs)

    out = llm.call_json(cfg, SYSTEM, user, norm, max_tokens=min(8000, 800 + 130 * len(lines)), ask_fn=ask_fn)
    out["repairs"] = list(repairs)
    return out
