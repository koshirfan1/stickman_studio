"""ScriptWriter: topic/idea -> script.json (lines with speaker). A person's own script skips the AI."""
from core import ai
from core.agents import llm, schemas, vocab

SYSTEM = (ai.SYSTEM + "\nA shot can show up to three characters. Use only characters in the provided cast list.")

SCHEMA = ('JSON schema: {"title": "max 4 words", "subtitle": "max 6 words", '
          '"lines": [{"text": "one or two short spoken sentences", "speaker": "' + '|'.join(vocab.CAST) + '"}], '
          '"description": "2-3 sentences", "hashtags": ["#tag"]}\n'
          "Characters (id: description): " + "; ".join(f"{cid}: {desc}" for cid, desc in vocab.CAST_INFO.items()) + ".\n"
          'Use "chacha" as narrator. Add other characters only when a short dialogue makes the story better. '
          "Write each line exactly as it will be spoken.")


def write(cfg, topic, minutes=1.0, language="English (UK)", style="Storytelling", notes="", ask_fn=None):
    words = int(float(minutes) * 150)
    n_lines = max(4, round(words / 22))
    user = (f"Write a short video script.\nTopic / idea: {topic}\nTarget length: about {words} spoken words "
            f"(stay within 10%), around {n_lines} lines.\nLanguage: {ai.LANGS.get(language, language)}.\nStyle: {style}.\n"
            f"{('Extra instructions: ' + notes) if notes else ''}\n\n{SCHEMA}")

    def norm(data):
        data.setdefault("language", language)
        return schemas.normalize_script(data)

    return llm.call_json(cfg, SYSTEM, user, norm, max_tokens=min(8000, 1500 + words * 4), ask_fn=ask_fn)


def from_text(text, language="", title=""):
    """Own script: no AI, speaker prefixes like 'Gulu: ...' are understood."""
    return schemas.parse_script_text(text, language=language, title=title)
