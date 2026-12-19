"""ScriptWriter: topic/idea -> script.json (lines with speaker). A person's own script skips the AI."""
from core import ai, comedy
from core.agents import llm, schemas, vocab
from core.character_profiles import load_profiles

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
    profiles = load_profiles()
    def _entry(p):
        who = {"male": "male (he/him)", "female": "female (she/her)"}.get(p["gender"], "")
        bits = [f"gender={who}" if who else "", "storyteller: also tells the story between scenes" if p["storyteller"] else "",
                f"personality={p['personality']}" if p["personality"] else "",
                f"speaking_style={p['speaking_style']}" if p["speaking_style"] else ""]
        return f"- {p['id']}: " + "; ".join(b for b in bits if b)
    bible = "\n".join(_entry(p) for p in profiles
                      if p["personality"] or p["speaking_style"] or p["storyteller"] or p["gender"] != "neutral")
    if bible:
        bible += "\nUse each character's gender in the words (male and female verb forms, address) and keep their way of speaking."
    if bible:
        bible = "\nApproved character Bible:\n" + bible + "\n"
    user = (f"Write a short video script.\nTopic / idea: {topic}\nTarget length: about {words} spoken words "
            f"(stay within 10%), around {n_lines} lines.\nLanguage: {ai.LANGS.get(language, language)}.\nStyle: {style}.\n"
            f"{('Extra instructions: ' + notes) if notes else ''}{bible}\n\n{SCHEMA}"
            + (("\n\n" + comedy.SCRIPT_GUIDE) if comedy.is_comedy(style) else ""))

    def norm(data):
        data.setdefault("language", language)
        return schemas.normalize_script(data)

    return llm.call_json(cfg, SYSTEM, user, norm, max_tokens=min(8000, 1500 + words * 4), ask_fn=ask_fn)


def from_text(text, language="", title="", roles=()):
    """Own script: no AI, speaker prefixes like 'Gulu: ...' are understood, and so are the roles of the voice map."""
    return schemas.parse_script_text(text, language=language, title=title, roles=roles)
