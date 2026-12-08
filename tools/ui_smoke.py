"""Drive the Studio UI in headless Chromium against the real Python backend and save screenshots.

Electron's IPC bridge is replaced by a tiny shim (window.api -> urllib), everything else is the real renderer code.
Needs:  pip install playwright && playwright install chromium
Usage:  python tools/ui_smoke.py [outdir]      (VIEWPORT=980x700 to check the smallest window)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), "studio_ui")
PORT = 5057
SCRIPT = ("Chacha: Assalam o alaikum doston! Aaj hum bazaar ki sair karenge.\n"
          "Gulu: Chacha, yeh aam kitne ke hain?\n"
          "Chacha: Bete, yeh sab se meethay aam hain!\n"
          "Khala: Raat ko baarish shuru ho gayi, ghar chalo.\n"
          "Gulu: Kya tum dar gaye?")


URDU = ("چاچا: السلام علیکم دوستو! آج ہم بازار کی سیر کریں گے۔\n"
        "گلو: چاچا، یہ آم کتنے کے ہیں؟\n"
        "چاچا: بیٹے، یہ سب سے میٹھے آم ہیں!")


def bridge(endpoint, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{endpoint}", data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return {"status": r.status, "data": json.loads(r.read())}
    except urllib.error.HTTPError as e:
        try:
            return {"status": e.code, "data": json.loads(e.read())}
        except ValueError:
            return {"status": e.code, "data": {}}


SHIM = """
window.api = {
  pythonRequest: (e, m, b) => window.__py(e, m || 'POST', b === undefined ? null : b),
  health: () => window.__py('/health', 'GET', null),
  openFileDialog: async () => null,
  openFolder: async () => true,
};
"""


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    home = tempfile.mkdtemp()
    env = dict(os.environ, HOME=home, USERPROFILE=home, STICKMAN_PROJECTS=os.path.join(home, "projects"))
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "backend", "api.py"), "--port", str(PORT)], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    for _ in range(60):
        try:
            if bridge("/health")["status"] == 200:
                break
        except Exception:
            time.sleep(.25)
    problems = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            vw, vh = (int(x) for x in os.environ.get("VIEWPORT", "1240x860").split("x"))
            ctx = b.new_context(viewport={"width": vw, "height": vh})
            page = ctx.new_page()
            page.on("console", lambda m: problems.append(f"console {m.type}: {m.text}") if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
            page.expose_function("__py", lambda e, m, bd: bridge(e, m, bd))
            page.add_init_script(SHIM)
            page.add_init_script("localStorage.setItem('studio.render', JSON.stringify({voice:'silent', size:'720x1280', fps:24}));")
            page.goto("file://" + os.path.join(ROOT, "electron", "renderer", "index.html"))
            shot = lambda name: page.screenshot(path=os.path.join(OUT, name + ".png"))

            page.wait_for_selector("textarea.big")
            page.wait_for_timeout(400)
            shot("01_home")
            page.fill("textarea.big", SCRIPT)
            page.click("text=Start project")
            page.wait_for_selector(".line")
            page.wait_for_timeout(300)
            shot("02_script")
            page.locator(".line-text").nth(1).fill("Chacha, yeh mithay aam kitne ke hain?")
            page.wait_for_selector(".save-badge[data-state='saved']", timeout=8000)

            page.click(".rail-item:has-text('Scenes')")
            page.click("text=Plan scenes")
            page.wait_for_selector(".frame-img[src^='data:']", timeout=30000)
            page.wait_for_selector(".stage-img[src^='data:']", timeout=30000)
            page.wait_for_timeout(500)
            shot("03_scenes")
            page.locator(".frame").nth(3).click()
            page.click(".chip:has-text('Night')")
            page.select_option(".editor select >> nth=1", "scared")
            page.wait_for_selector(".save-badge[data-state='saved']", timeout=8000)
            page.wait_for_timeout(600)
            shot("04_scenes_edited")

            page.click(".rail-item:has-text('Assets')")
            page.wait_for_selector(".asset-group")
            page.fill("input[type=search]", "ped")
            page.wait_for_timeout(700)
            shot("05_assets")

            page.click(".rail-item:has-text('Audio')")
            page.wait_for_selector(".cast-voices")
            shot("06_audio")

            page.click(".rail-item:has-text('Preview')")
            page.click("text=Render video")
            page.wait_for_selector("video.player", timeout=120000)
            page.wait_for_timeout(500)
            shot("07_preview")

            page.click(".rail-item:has-text('Export')")
            page.wait_for_selector(".export-file")
            shot("08_export")

            page.click("#btn-settings")
            page.wait_for_selector("dialog.drawer[open]")
            shot("09_settings")
            page.keyboard.press("Escape")

            page.click("text=All videos")
            page.wait_for_selector(".recent-row")
            shot("10_home_with_project")

            # keyboard editing: Enter adds a line below, Backspace on an empty line removes it
            page.click(".recent-open")
            page.click(".rail-item:has-text('Script')")
            page.wait_for_selector(".line")
            n = page.locator(".line").count()
            page.locator(".line-text").last.click()
            page.keyboard.press("End")
            page.keyboard.press("Enter")
            page.keyboard.type("Ek nayi line.")
            assert page.locator(".line").count() == n + 1, "Enter should add a line"
            page.wait_for_selector(".save-badge[data-state='saved']", timeout=8000)
            page.keyboard.press("Control+a")
            page.keyboard.press("Backspace")
            page.keyboard.press("Backspace")
            assert page.locator(".line").count() == n, "Backspace on an empty line should remove it"
            page.wait_for_selector(".save-badge[data-state='saved']", timeout=8000)

            # Auto mode with an Urdu-script script: one click from script to finished video
            page.click("text=All videos")
            page.click("#mode >> text=Auto")
            page.fill("textarea.big", URDU)
            page.click("text=Make video")
            try:
                page.wait_for_selector("video.player", timeout=120000)
            except Exception:
                shot("99_auto_failed")
                print("dialog text:", page.locator("dialog").first.inner_text() if page.locator("dialog").count() else "(no dialog)")
                raise
            shot("11_auto_done")
            page.click(".rail-item:has-text('Script')")
            page.wait_for_selector(".line")
            shot("12_urdu_script")
            assert page.locator(".line").count() >= 3, "Urdu script should split into lines"
            b.close()
    finally:
        srv.terminate()
        shutil.rmtree(home, ignore_errors=True)
    print("screenshots:", OUT)
    print("problems:", problems or "none")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
