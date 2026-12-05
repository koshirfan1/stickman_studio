"""python -m core.agents my_video --topic "Why cats purr" [--step shots] [--offline]
   python -m core.agents my_video --script-file script.txt      (own script, no AI needed)"""
import argparse
import json
import os
import sys

from core.agents import pipeline


def _cfg():
    try:
        with open(os.path.join(os.path.expanduser("~"), ".stickman_studio", "config.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def main(argv=None):
    p = argparse.ArgumentParser(prog="core.agents", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("dir", help="project folder (created if missing)")
    p.add_argument("--topic", default="")
    p.add_argument("--script-file", help="text file with your own script")
    p.add_argument("--language", default="English (UK)")
    p.add_argument("--style", default="Storytelling")
    p.add_argument("--minutes", type=float, default=1.0)
    p.add_argument("--notes", default="")
    p.add_argument("--step", default="all", choices=("all",) + pipeline.STEPS)
    p.add_argument("--force", action="store_true", help="re-run even if nothing changed")
    p.add_argument("--offline", action="store_true", help="never call an AI")
    a = p.parse_args(argv)
    script = ""
    if a.script_file:
        with open(a.script_file, encoding="utf-8") as f:
            script = f.read()
    if a.topic or script:
        pipeline.init_project(a.dir, topic=a.topic, script=script, language=a.language, style=a.style,
                              minutes=a.minutes, notes=a.notes, use_ai=not a.offline)
    elif pipeline.read(a.dir, "brief.json") is None:
        p.error("new project: give --topic or --script-file")
    cfg = _cfg()
    results = pipeline.run_all(a.dir, cfg, a.force) if a.step == "all" else {a.step: pipeline.run_step(a.dir, a.step, cfg, a.force)}
    for r in results.values():
        print(f"{r['step']:7} {r['status']:7} {r['source']}")
        for w in r["warnings"]:
            print("   -", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
