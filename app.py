import json, os, queue, subprocess, sys, threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText
from PIL import ImageTk
import engine, ai

CFG_DIR = os.path.join(os.path.expanduser("~"), ".stickman_studio"); CFG_FILE = os.path.join(CFG_DIR, "config.json")
VOICES = {"English UK - Male (Ryan)": "en-GB-RyanNeural", "English UK - Female (Sonia)": "en-GB-SoniaNeural",
          "English US - Male (Guy)": "en-US-GuyNeural", "English US - Female (Jenny)": "en-US-JennyNeural",
          "Urdu - Male (Asad)": "ur-PK-AsadNeural", "Urdu - Female (Uzma)": "ur-PK-UzmaNeural", "Hindi - Male (Madhur)": "hi-IN-MadhurNeural",
          "Offline voice (Windows, no internet)": "offline", "No voice (silent video)": "silent"}
DURATIONS = {"30 seconds": .5, "1 minute": 1, "1.5 minutes": 1.5, "2 minutes": 2, "3 minutes": 3, "5 minutes": 5, "Custom (seconds)": 0}
SIZES = {"Vertical 1080x1920 (TikTok / Shorts)": (1080, 1920), "Vertical 720x1280 (faster)": (720, 1280), "Horizontal 1920x1080 (YouTube)": (1920, 1080)}
COLORS = {"Black": "#0f0f0f", "Navy blue": "#1a237e", "Dark red": "#8b1a1a", "Dark green": "#1b5e20", "Brown": "#5d4037"}
HATS = {"None": "none", "Top hat": "top", "Red cap": "cap", "Party hat": "party"}
CAPS = {"Small": .8, "Medium": 1.0, "Large": 1.25}
THEME_LABELS = ["auto", "rain", "day", "night"]; POSE_LABELS = list(ai.POSES)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Stickman Studio AI"); self.geometry("1020x800"); self.minsize(940, 740)
        self.q = queue.Queue(); self.after(100, self.poll)
        self.scenes = []; self.sel = None; self.last = None; self.photo = None
        self.cfg = {"provider": "claude", "api_key": "", "model": "claude-sonnet-5-5", "ollama_model": "llama3.1", "ollama_url": "http://localhost:11434"}
        try: self.cfg.update(json.load(open(CFG_FILE, encoding="utf-8")))
        except Exception: pass
        V = tk.StringVar
        self.v = dict(topic=V(), lang=V(value=list(ai.LANGS)[0]), style=V(value=ai.STYLES[0]), dur=V(value="1 minute"), custom=V(value="75"),
                      title=V(), sub=V(), audio=V(), voice=V(value="English UK - Male (Ryan)"), size=V(value=list(SIZES)[0]),
                      color=V(value="Black"), hat=V(value="None"), cap=V(value="Medium"), music=V(), out=V(value=os.path.join(os.path.expanduser("~"), "Desktop", "stickman_video.mp4")),
                      instr=V(), niche=V(), provider=V(value=self.cfg["provider"]), key=V(value=self.cfg["api_key"]), model=V(value=self.cfg["model"]),
                      omodel=V(value=self.cfg["ollama_model"]), ourl=V(value=self.cfg["ollama_url"]))
        self.glasses = tk.BooleanVar(); self.captions = tk.BooleanVar(value=True); self.mvol = tk.DoubleVar(value=15)
        self.build_menu()
        nb = ttk.Notebook(self); nb.pack(fill="both", expand=True, padx=6, pady=6); self.nb = nb
        self.tab_ai(nb); self.tab_scenes(nb); self.tab_out(nb); self.tab_settings(nb)
        self.status = ttk.Label(self, text="Ready."); self.status.pack(anchor="w", padx=10, pady=(0, 6))

    # ------------------------------------------------------------ plumbing
    def bg(self, fn, ok, msg=None):
        if msg: self.status.config(text=msg)
        def run():
            try: self.q.put(("ok", ok, fn()))
            except Exception as e: self.q.put(("err", None, str(e)))
        threading.Thread(target=run, daemon=True).start()
    def poll(self):
        try:
            while True:
                kind, cb, val = self.q.get_nowait()
                if kind == "ok": cb(val)
                elif kind == "prog": self.pb.config(value=val[0] * 100); self.status.config(text=val[1])
                else: self.status.config(text="Failed."); self.busy(False); messagebox.showerror("Error", val)
        except queue.Empty: pass
        self.after(100, self.poll)
    def busy(self, on):
        for b in getattr(self, "busy_btns", []): b.config(state="disabled" if on else "normal")

    def build_menu(self):
        m = tk.Menu(self); f = tk.Menu(m, tearoff=0)
        f.add_command(label="New project", command=self.new_project); f.add_command(label="Open project...", command=self.open_project)
        f.add_command(label="Save project...", command=self.save_project); f.add_separator(); f.add_command(label="Exit", command=self.destroy)
        m.add_cascade(label="File", menu=f); self.config(menu=m)

    # ------------------------------------------------------------ tab 1: AI
    def tab_ai(self, nb):
        t = ttk.Frame(nb); nb.add(t, text="  1. AI Director  "); P = dict(padx=10, pady=3)
        ttk.Label(t, text="Topic / idea of your video", font=("Segoe UI", 10, "bold")).pack(anchor="w", **P)
        self.topic = tk.Text(t, height=4, wrap="word", font=("Segoe UI", 11)); self.topic.pack(fill="x", padx=10)
        r = ttk.Frame(t); r.pack(fill="x", **P)
        for i, (lab, key, vals, w) in enumerate([("Length", "dur", list(DURATIONS), 16), ("Language", "lang", list(ai.LANGS), 34), ("Style", "style", ai.STYLES, 20)]):
            ttk.Label(r, text=lab).grid(row=0, column=i * 2, padx=(0, 4), sticky="w")
            ttk.Combobox(r, textvariable=self.v[key], values=vals, state="readonly", width=w).grid(row=0, column=i * 2 + 1, padx=(0, 14))
        self.b_gen = ttk.Button(t, text="Generate full video plan with AI (script + scenes + title + hashtags)", command=self.ai_generate)
        self.b_gen.pack(fill="x", padx=10, pady=6, ipady=5)
        ideas = ttk.LabelFrame(t, text="Need ideas? Type a niche (e.g. 'UK history facts') and get 10 ideas"); ideas.pack(fill="x", **P)
        ttk.Entry(ideas, textvariable=self.v["niche"]).grid(row=0, column=0, sticky="ew", padx=6, pady=4); ideas.columnconfigure(0, weight=1)
        self.b_ideas = ttk.Button(ideas, text="Get ideas", command=self.ai_ideas); self.b_ideas.grid(row=0, column=1, padx=6)
        self.idea_list = tk.Listbox(ideas, height=5); self.idea_list.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 6))
        self.idea_list.bind("<Double-Button-1>", self.use_idea); self.ideas_data = []
        ttk.Label(ideas, text="Double-click an idea to use it as the topic.").grid(row=2, column=0, sticky="w", padx=6)
        ed = ttk.LabelFrame(t, text="Tell the AI what to change in the current plan (e.g. 'make it funnier', 'shorten to 1 minute', 'translate to Roman Urdu')"); ed.pack(fill="x", **P)
        ttk.Entry(ed, textvariable=self.v["instr"]).grid(row=0, column=0, sticky="ew", padx=6, pady=6); ed.columnconfigure(0, weight=1)
        self.b_edit = ttk.Button(ed, text="Apply change", command=self.ai_edit); self.b_edit.grid(row=0, column=1, padx=6)
        ttk.Label(t, text="Description + hashtags (copy for YouTube / TikTok)").pack(anchor="w", **P)
        self.desc = ScrolledText(t, height=6, wrap="word"); self.desc.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.busy_btns = [self.b_gen, self.b_ideas, self.b_edit]

    def cfg_ok(self): return {**self.cfg, "provider": self.v["provider"].get(), "api_key": self.v["key"].get().strip(), "model": self.v["model"].get().strip() or "claude-sonnet-5-5",
                              "ollama_model": self.v["omodel"].get().strip(), "ollama_url": self.v["ourl"].get().strip()}
    def minutes(self):
        m = DURATIONS[self.v["dur"].get()]
        if m == 0:
            try: m = float(self.v["custom"].get()) / 60
            except Exception: m = 1
        return m
    def plan_in(self, p):
        self.scenes = p["scenes"]; self.v["title"].set(p["title"]); self.v["sub"].set(p["subtitle"])
        self.desc.delete("1.0", "end"); self.desc.insert("1.0", p["description"] + "\n\n" + " ".join(p["hashtags"]))
        self.refresh_tree(); self.busy(False); w = sum(len(s["text"].split()) for s in self.scenes)
        self.status.config(text=f"Plan ready: {len(self.scenes)} scenes, about {int(w / 150 * 60)} seconds. Review it in the Scenes tab.")
        self.nb.select(1)
    def plan_out(self):
        return {"title": self.v["title"].get(), "subtitle": self.v["sub"].get(), "scenes": self.scenes,
                "description": self.desc.get("1.0", "end").strip(), "hashtags": []}
    def ai_generate(self):
        topic = self.topic.get("1.0", "end").strip()
        if not topic: return messagebox.showwarning("Topic", "Write the topic or idea first.")
        cfg, mins, lang, style = self.cfg_ok(), self.minutes(), self.v["lang"].get(), self.v["style"].get(); self.busy(True)
        self.bg(lambda: ai.direct(cfg, topic, mins, lang, style), self.plan_in, "AI is writing your video plan... (10-40 seconds)")
    def ai_edit(self):
        if not self.scenes: return messagebox.showwarning("No plan", "Create or add scenes first.")
        ins = self.v["instr"].get().strip()
        if not ins: return
        cfg, plan = self.cfg_ok(), self.plan_out(); self.busy(True)
        self.bg(lambda: ai.edit(cfg, plan, ins), self.plan_in, "AI is changing your plan...")
    def ai_ideas(self):
        n = self.v["niche"].get().strip()
        if not n: return
        cfg, lang = self.cfg_ok(), self.v["lang"].get(); self.busy(True)
        def done(items):
            self.ideas_data = items; self.idea_list.delete(0, "end"); self.busy(False)
            for i in items: self.idea_list.insert("end", i["title"])
            self.status.config(text="Ideas ready. Double-click one to use it.")
        self.bg(lambda: ai.ideas(cfg, n, 10, lang), done, "AI is thinking of ideas...")
    def use_idea(self, e=None):
        s = self.idea_list.curselection()
        if s:
            i = self.ideas_data[s[0]]; self.topic.delete("1.0", "end"); self.topic.insert("1.0", f"{i['title']}. Start with this hook: {i['hook']}")

    # ------------------------------------------------------------ tab 2: scenes
    def tab_scenes(self, nb):
        t = ttk.Frame(nb); nb.add(t, text="  2. Scenes (full control)  ")
        R = ttk.Frame(t, width=300); R.pack(side="right", fill="y", padx=6); R.pack_propagate(True)
        L = ttk.Frame(t); L.pack(side="left", fill="both", expand=True)
        self.tree = ttk.Treeview(L, columns=("n", "th", "po", "tx"), show="headings", height=11, selectmode="browse")
        for c, h, w in [("n", "#", 32), ("th", "Theme", 60), ("po", "Pose", 75), ("tx", "Text", 420)]: self.tree.heading(c, text=h); self.tree.column(c, width=w, anchor="w", stretch=(c == "tx"))
        self.tree.pack(fill="both", expand=True, padx=8, pady=6); self.tree.bind("<<TreeviewSelect>>", self.on_pick)
        ttk.Label(L, text="Edit selected scene").pack(anchor="w", padx=8)
        self.etxt = tk.Text(L, height=4, wrap="word", font=("Segoe UI", 11)); self.etxt.pack(fill="x", padx=8)
        row = ttk.Frame(L); row.pack(fill="x", padx=8, pady=4)
        self.eth = tk.StringVar(value="auto"); self.epo = tk.StringVar(value="normal")
        ttk.Label(row, text="Theme").pack(side="left"); ttk.Combobox(row, textvariable=self.eth, values=THEME_LABELS, state="readonly", width=8).pack(side="left", padx=(4, 12))
        ttk.Label(row, text="Pose").pack(side="left"); ttk.Combobox(row, textvariable=self.epo, values=POSE_LABELS, state="readonly", width=10).pack(side="left", padx=4)
        b = ttk.Frame(L); b.pack(fill="x", padx=8, pady=2)
        for txt, cmd in [("Save changes", self.sc_update), ("Add scene", self.sc_add), ("Delete", self.sc_del), ("Up", lambda: self.sc_move(-1)), ("Down", lambda: self.sc_move(1)), ("Preview", self.sc_preview)]:
            ttk.Button(b, text=txt, command=cmd).pack(side="left", padx=2)
        ttk.Button(L, text="Paste a script and split into scenes...", command=self.paste_script).pack(anchor="w", padx=10, pady=6)
        self.total = ttk.Label(L, text=""); self.total.pack(anchor="w", padx=10)
        ttk.Label(R, text="Preview").pack(pady=(8, 2)); self.prev = ttk.Label(R); self.prev.pack(padx=6)

    def refresh_tree(self, keep=None):
        self.tree.delete(*self.tree.get_children())
        for i, s in enumerate(self.scenes):
            self.tree.insert("", "end", iid=str(i), values=(i + 1, s["theme"], s["pose"], s["text"].replace("\n", " ")))
        w = sum(len(s["text"].split()) for s in self.scenes)
        self.total.config(text=f"{len(self.scenes)} scenes, {w} words, about {int(w / 150 * 60)} seconds at normal speed")
        if keep is not None and 0 <= keep < len(self.scenes): self.tree.selection_set(str(keep)); self.tree.see(str(keep))
    def on_pick(self, e=None):
        s = self.tree.selection()
        if not s: return
        self.sel = int(s[0]); sc = self.scenes[self.sel]
        self.etxt.delete("1.0", "end"); self.etxt.insert("1.0", sc["text"]); self.eth.set(sc["theme"]); self.epo.set(sc["pose"]); self.sc_preview()
    def sc_update(self):
        if self.sel is None or self.sel >= len(self.scenes): return
        tx = self.etxt.get("1.0", "end").strip()
        if not tx: return messagebox.showwarning("Empty", "Scene text cannot be empty. Use Delete instead.")
        self.scenes[self.sel] = {"text": tx, "theme": self.eth.get(), "pose": self.epo.get()}; self.refresh_tree(self.sel)
    def sc_add(self):
        at = (self.sel + 1) if self.sel is not None else len(self.scenes)
        self.scenes.insert(at, {"text": "New scene text.", "theme": "auto", "pose": "normal"}); self.refresh_tree(at); self.on_pick()
    def sc_del(self):
        if self.sel is None: return
        del self.scenes[self.sel]; self.sel = None; self.refresh_tree()
    def sc_move(self, d):
        i = self.sel
        if i is None or not (0 <= i + d < len(self.scenes)): return
        self.scenes[i], self.scenes[i + d] = self.scenes[i + d], self.scenes[i]; self.sel = i + d; self.refresh_tree(i + d)
    def style(self): return {"color": COLORS[self.v["color"].get()], "hat": HATS[self.v["hat"].get()], "glasses": self.glasses.get()}
    def sc_preview(self):
        tx = self.etxt.get("1.0", "end").strip() or "Preview text"
        horiz = SIZES[self.v["size"].get()][0] > SIZES[self.v["size"].get()][1]
        img = engine.preview(tx, self.eth.get(), self.epo.get(), (480, 270) if horiz else (270, 480), self.style(), self.v["title"].get(), self.v["sub"].get(), self.captions.get(), CAPS[self.v["cap"].get()])
        self.photo = ImageTk.PhotoImage(img); self.prev.config(image=self.photo)
    def paste_script(self):
        w = tk.Toplevel(self); w.title("Paste your script"); w.geometry("640x420")
        t = ScrolledText(w, wrap="word", font=("Segoe UI", 11)); t.pack(fill="both", expand=True, padx=8, pady=8)
        def go():
            ss = engine.split_script(t.get("1.0", "end"))
            if not ss: return
            self.scenes = [{"text": s, "theme": "auto", "pose": "question" if s.endswith(("?", "\u061f")) else "excited" if s.endswith("!") else "normal"} for s in ss]
            self.refresh_tree(); w.destroy()
        ttk.Button(w, text="Split into scenes", command=go).pack(pady=6)

    # ------------------------------------------------------------ tab 3: output
    def tab_out(self, nb):
        t = ttk.Frame(nb); nb.add(t, text="  3. Make video  "); P = dict(padx=10, pady=4)
        def row(parent, lab, widget_fn, r):
            ttk.Label(parent, text=lab).grid(row=r, column=0, sticky="w", padx=8, pady=3); w = widget_fn(parent); w.grid(row=r, column=1, sticky="w", pady=3); return w
        g = ttk.LabelFrame(t, text="Voice and length"); g.pack(fill="x", **P)
        a = ttk.Frame(g); row(g, "Your audio (optional)", lambda p: a, 0)
        ttk.Entry(a, textvariable=self.v["audio"], width=46).pack(side="left"); ttk.Button(a, text="Browse", command=lambda: self.pick(self.v["audio"], [("Audio", "*.mp3 *.wav *.m4a *.aac *.ogg *.flac")])).pack(side="left", padx=3)
        ttk.Button(a, text="Clear", command=lambda: self.v["audio"].set("")).pack(side="left")
        ttk.Label(g, text="With audio: video length = audio length.  Without audio: the AI voice reads the scenes and its speed is fitted to the length.", foreground="#555").grid(row=1, column=0, columnspan=2, sticky="w", padx=8)
        d = ttk.Frame(g); row(g, "Video length", lambda p: d, 2)
        ttk.Combobox(d, textvariable=self.v["dur"], values=list(DURATIONS), state="readonly", width=18).pack(side="left"); ttk.Entry(d, textvariable=self.v["custom"], width=6).pack(side="left", padx=4); ttk.Label(d, text="(seconds, only for Custom)").pack(side="left")
        row(g, "Voice", lambda p: ttk.Combobox(p, textvariable=self.v["voice"], values=list(VOICES), state="readonly", width=40), 3)
        row(g, "Format", lambda p: ttk.Combobox(p, textvariable=self.v["size"], values=list(SIZES), state="readonly", width=40), 4)
        c = ttk.LabelFrame(t, text="Look"); c.pack(fill="x", **P)
        x = ttk.Frame(c); row(c, "Character", lambda p: x, 0)
        for lab, key, vals in [("Colour", "color", list(COLORS)), ("Hat", "hat", list(HATS))]:
            ttk.Label(x, text=lab).pack(side="left"); ttk.Combobox(x, textvariable=self.v[key], values=vals, state="readonly", width=11).pack(side="left", padx=(3, 10))
        ttk.Checkbutton(x, text="Glasses", variable=self.glasses).pack(side="left")
        y = ttk.Frame(c); row(c, "Captions", lambda p: y, 1)
        ttk.Checkbutton(y, text="Show", variable=self.captions).pack(side="left"); ttk.Label(y, text="  Size").pack(side="left"); ttk.Combobox(y, textvariable=self.v["cap"], values=list(CAPS), state="readonly", width=9).pack(side="left", padx=4)
        row(c, "Title on screen", lambda p: ttk.Entry(p, textvariable=self.v["title"], width=44), 2)
        row(c, "Subtitle", lambda p: ttk.Entry(p, textvariable=self.v["sub"], width=44), 3)
        m = ttk.Frame(c); row(c, "Background music", lambda p: m, 4)
        ttk.Entry(m, textvariable=self.v["music"], width=34).pack(side="left"); ttk.Button(m, text="Browse", command=lambda: self.pick(self.v["music"], [("Audio", "*.mp3 *.wav *.m4a *.ogg")])).pack(side="left", padx=3)
        ttk.Label(m, text="Volume %").pack(side="left", padx=(8, 2)); ttk.Scale(m, from_=0, to=50, variable=self.mvol, length=90).pack(side="left")
        ttk.Label(c, text="Use only music you own or that is royalty-free, or the platform may block your video.", foreground="#555").grid(row=5, column=0, columnspan=2, sticky="w", padx=8)
        o = ttk.LabelFrame(t, text="Save as"); o.pack(fill="x", **P)
        ttk.Entry(o, textvariable=self.v["out"], width=70).pack(side="left", padx=8, pady=6); ttk.Button(o, text="Choose...", command=self.pick_out).pack(side="left")
        self.b_make = ttk.Button(t, text="CREATE VIDEO", command=self.make); self.b_make.pack(fill="x", padx=10, pady=8, ipady=8)
        self.pb = ttk.Progressbar(t, maximum=100); self.pb.pack(fill="x", padx=10)
        self.open_btn = ttk.Button(t, text="Open folder", command=self.open_folder)
        self.busy_btns += [self.b_make]
    def pick(self, var, types):
        p = filedialog.askopenfilename(filetypes=types + [("All", "*.*")])
        if p: var.set(p)
    def pick_out(self):
        p = filedialog.asksaveasfilename(defaultextension=".mp4", filetypes=[("MP4 video", "*.mp4")], initialfile="stickman_video.mp4")
        if p: self.v["out"].set(p)
    def open_folder(self):
        if not self.last: return
        d = os.path.dirname(self.last)
        if sys.platform.startswith("win"): os.startfile(d)
        elif sys.platform == "darwin": subprocess.Popen(["open", d])
        else: subprocess.Popen(["xdg-open", d])
    def make(self):
        audio = self.v["audio"].get().strip() or None
        if not self.scenes: return messagebox.showwarning("No scenes", "Create a plan with AI (tab 1) or add scenes (tab 2) first.")
        if audio and not os.path.exists(audio): return messagebox.showerror("Error", "Audio file not found.")
        secs = max(10, self.minutes() * 60)
        music = self.v["music"].get().strip() or None
        a = dict(script="", out=self.v["out"].get(), duration=secs, audio=audio, voice=VOICES[self.v["voice"].get()], theme="auto", size=SIZES[self.v["size"].get()],
                 fps=30, title=self.v["title"].get().strip(), sub=self.v["sub"].get().strip(), captions=self.captions.get(), scenes=[dict(s) for s in self.scenes],
                 style=self.style(), music=music, music_vol=round(self.mvol.get() / 100, 2), cap_scale=CAPS[self.v["cap"].get()])
        self.busy(True); self.pb["value"] = 0; self.open_btn.pack_forget()
        def prog(f, m): self.q.put(("prog", None, (f, m)))
        def done(res):
            self.last, msg = res; self.busy(False); self.status.config(text="Done! " + msg); self.open_btn.pack(anchor="w", padx=10, pady=4)
            messagebox.showinfo("Finished", f"Video saved:\n{self.last}\n\n{msg}")
        self.bg(lambda: engine.generate(progress=prog, **a), done, "Creating video...")

    # ------------------------------------------------------------ tab 4: settings
    def tab_settings(self, nb):
        t = ttk.Frame(nb); nb.add(t, text="  Settings  "); P = dict(padx=12, pady=5)
        ttk.Label(t, text="Which AI should write your scripts?", font=("Segoe UI", 10, "bold")).pack(anchor="w", **P)
        ttk.Radiobutton(t, text="Claude API (best quality, needs API key from console.anthropic.com, pay per use)", variable=self.v["provider"], value="claude").pack(anchor="w", padx=20)
        ttk.Radiobutton(t, text="Ollama on this PC (free, offline, needs Ollama installed and a model downloaded)", variable=self.v["provider"], value="ollama").pack(anchor="w", padx=20)
        f = ttk.LabelFrame(t, text="Claude API"); f.pack(fill="x", **P)
        ttk.Label(f, text="API key").grid(row=0, column=0, padx=8, pady=4, sticky="w"); ttk.Entry(f, textvariable=self.v["key"], show="*", width=60).grid(row=0, column=1, sticky="w")
        ttk.Label(f, text="Model").grid(row=1, column=0, padx=8, pady=4, sticky="w"); ttk.Entry(f, textvariable=self.v["model"], width=30).grid(row=1, column=1, sticky="w")
        ttk.Label(f, text="The key is saved only on this PC (in your user folder, as plain text). Never share it.", foreground="#555").grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=3)
        g = ttk.LabelFrame(t, text="Ollama"); g.pack(fill="x", **P)
        ttk.Label(g, text="Model name").grid(row=0, column=0, padx=8, pady=4, sticky="w"); ttk.Entry(g, textvariable=self.v["omodel"], width=30).grid(row=0, column=1, sticky="w")
        ttk.Label(g, text="Address").grid(row=1, column=0, padx=8, pady=4, sticky="w"); ttk.Entry(g, textvariable=self.v["ourl"], width=30).grid(row=1, column=1, sticky="w")
        b = ttk.Frame(t); b.pack(anchor="w", padx=12, pady=8)
        ttk.Button(b, text="Save settings", command=self.save_cfg).pack(side="left", padx=4); self.b_test = ttk.Button(b, text="Test AI connection", command=self.test_ai); self.b_test.pack(side="left", padx=4)
        self.busy_btns += [self.b_test]
    def save_cfg(self):
        self.cfg = self.cfg_ok(); os.makedirs(CFG_DIR, exist_ok=True)
        json.dump(self.cfg, open(CFG_FILE, "w", encoding="utf-8")); self.status.config(text="Settings saved.")
    def test_ai(self):
        cfg = self.cfg_ok(); self.busy(True)
        self.bg(lambda: ai.ask(cfg, "Reply with the single word OK.", "Test", 20), lambda r: (self.busy(False), messagebox.showinfo("AI works", "Connection OK. Reply: " + r.strip()[:60])), "Testing AI...")

    # ------------------------------------------------------------ projects
    def collect(self):
        return {"scenes": self.scenes, "description": self.desc.get("1.0", "end").strip(), "title": self.v["title"].get(), "sub": self.v["sub"].get(),
                "topic": self.topic.get("1.0", "end").strip(), "opts": {k: self.v[k].get() for k in ("lang", "style", "dur", "custom", "voice", "size", "color", "hat", "cap", "music", "out")},
                "glasses": self.glasses.get(), "captions": self.captions.get(), "mvol": self.mvol.get()}
    def save_project(self):
        p = filedialog.asksaveasfilename(defaultextension=".stk", filetypes=[("Stickman project", "*.stk")])
        if p: json.dump(self.collect(), open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1); self.status.config(text="Project saved.")
    def open_project(self):
        p = filedialog.askopenfilename(filetypes=[("Stickman project", "*.stk")])
        if not p: return
        try: d = json.load(open(p, encoding="utf-8"))
        except Exception: return messagebox.showerror("Error", "Cannot read this project file.")
        self.load(d)
    def load(self, d):
        self.scenes = d.get("scenes", []); self.v["title"].set(d.get("title", "")); self.v["sub"].set(d.get("sub", ""))
        self.topic.delete("1.0", "end"); self.topic.insert("1.0", d.get("topic", "")); self.desc.delete("1.0", "end"); self.desc.insert("1.0", d.get("description", ""))
        for k, val in d.get("opts", {}).items():
            if k in self.v: self.v[k].set(val)
        self.glasses.set(d.get("glasses", False)); self.captions.set(d.get("captions", True)); self.mvol.set(d.get("mvol", 15)); self.sel = None; self.refresh_tree()
    def new_project(self):
        if self.scenes and not messagebox.askyesno("New project", "Discard the current scenes?"): return
        self.load({})

if __name__ == "__main__":
    App().mainloop()
