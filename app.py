import os, sys, threading, subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText
import engine

VOICES = {
    "English UK - Male (Ryan)": "en-GB-RyanNeural",
    "English UK - Female (Sonia)": "en-GB-SoniaNeural",
    "English US - Male (Guy)": "en-US-GuyNeural",
    "English US - Female (Jenny)": "en-US-JennyNeural",
    "Urdu - Male (Asad)": "ur-PK-AsadNeural",
    "Urdu - Female (Uzma)": "ur-PK-UzmaNeural",
    "Hindi - Male (Madhur)": "hi-IN-MadhurNeural",
    "Offline voice (Windows, no internet)": "offline",
    "No voice (silent video)": "silent",
}
DURATIONS = {"30 seconds": 30, "1 minute": 60, "1.5 minutes": 90, "2 minutes": 120, "3 minutes": 180, "5 minutes": 300, "Custom...": 0}
SIZES = {"Vertical 1080x1920 (TikTok / Shorts)": (1080, 1920), "Vertical 720x1280 (faster)": (720, 1280), "Horizontal 1920x1080 (YouTube)": (1920, 1080)}
THEMES = {"Auto (from script)": "auto", "Rainy London": "rain", "Day": "day", "Night": "night"}

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Stickman Studio - Script to Video"); self.geometry("820x760"); self.minsize(760, 700)
        pad = dict(padx=10, pady=4)
        self.audio = tk.StringVar(); self.dur = tk.StringVar(value="1 minute"); self.custom = tk.StringVar(value="75")
        self.voice = tk.StringVar(value="English UK - Male (Ryan)"); self.size = tk.StringVar(value=list(SIZES)[0])
        self.theme = tk.StringVar(value="Auto (from script)"); self.title_v = tk.StringVar(); self.sub_v = tk.StringVar()
        self.caps = tk.BooleanVar(value=True); self.out = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Desktop", "stickman_video.mp4"))

        ttk.Label(self, text="1. Your script", font=("Segoe UI", 11, "bold")).pack(anchor="w", **pad)
        self.txt = ScrolledText(self, height=11, wrap="word", font=("Segoe UI", 11)); self.txt.pack(fill="x", padx=10)
        self.txt.bind("<<Modified>>", self.on_text)
        self.info = ttk.Label(self, text="0 words (about 0 sec at normal speed)"); self.info.pack(anchor="w", padx=10)

        f = ttk.LabelFrame(self, text="2. Audio (optional)"); f.pack(fill="x", **pad)
        ttk.Entry(f, textvariable=self.audio).grid(row=0, column=0, sticky="ew", padx=6, pady=6)
        ttk.Button(f, text="Browse...", command=self.pick_audio).grid(row=0, column=1, padx=4)
        ttk.Button(f, text="Clear", command=lambda: (self.audio.set(""), self.refresh())).grid(row=0, column=2, padx=4)
        ttk.Label(f, text="If you choose audio, the video length = audio length, and the voice option is ignored.").grid(row=1, column=0, columnspan=3, sticky="w", padx=6)
        f.columnconfigure(0, weight=1)

        g = ttk.LabelFrame(self, text="3. Settings"); g.pack(fill="x", **pad)
        ttk.Label(g, text="Video length").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        self.cb_dur = ttk.Combobox(g, textvariable=self.dur, values=list(DURATIONS), state="readonly", width=22); self.cb_dur.grid(row=0, column=1, sticky="w")
        self.cb_dur.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.ent_custom = ttk.Entry(g, textvariable=self.custom, width=6); self.lbl_c = ttk.Label(g, text="seconds")
        self.ent_custom.grid(row=0, column=2, padx=4); self.lbl_c.grid(row=0, column=3, sticky="w")
        ttk.Label(g, text="Voice").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        self.cb_voice = ttk.Combobox(g, textvariable=self.voice, values=list(VOICES), state="readonly", width=38); self.cb_voice.grid(row=1, column=1, columnspan=3, sticky="w")
        ttk.Label(g, text="Format").grid(row=2, column=0, sticky="w", padx=6, pady=3)
        ttk.Combobox(g, textvariable=self.size, values=list(SIZES), state="readonly", width=38).grid(row=2, column=1, columnspan=3, sticky="w")
        ttk.Label(g, text="Scene style").grid(row=3, column=0, sticky="w", padx=6, pady=3)
        ttk.Combobox(g, textvariable=self.theme, values=list(THEMES), state="readonly", width=22).grid(row=3, column=1, sticky="w")
        ttk.Label(g, text="Title (optional)").grid(row=4, column=0, sticky="w", padx=6, pady=3); ttk.Entry(g, textvariable=self.title_v, width=40).grid(row=4, column=1, columnspan=3, sticky="w")
        ttk.Label(g, text="Subtitle (optional)").grid(row=5, column=0, sticky="w", padx=6, pady=3); ttk.Entry(g, textvariable=self.sub_v, width=40).grid(row=5, column=1, columnspan=3, sticky="w")
        ttk.Checkbutton(g, text="Show captions", variable=self.caps).grid(row=6, column=0, columnspan=2, sticky="w", padx=6, pady=3)

        h = ttk.LabelFrame(self, text="4. Save as"); h.pack(fill="x", **pad)
        ttk.Entry(h, textvariable=self.out).grid(row=0, column=0, sticky="ew", padx=6, pady=6); h.columnconfigure(0, weight=1)
        ttk.Button(h, text="Choose...", command=self.pick_out).grid(row=0, column=1, padx=4)

        self.btn = ttk.Button(self, text="Create Video", command=self.start); self.btn.pack(fill="x", padx=10, pady=6, ipady=6)
        self.pb = ttk.Progressbar(self, maximum=100); self.pb.pack(fill="x", padx=10)
        self.status = ttk.Label(self, text="Ready."); self.status.pack(anchor="w", padx=10, pady=4)
        self.open_btn = ttk.Button(self, text="Open folder", command=self.open_folder)
        self.last = None; self.refresh()

    def words(self): return len(self.txt.get("1.0", "end").split())
    def on_text(self, e=None):
        self.txt.edit_modified(False); w = self.words()
        self.info.config(text=f"{w} words (about {int(w / 155 * 60)} sec at normal speed)")
    def refresh(self):
        has = bool(self.audio.get().strip())
        self.cb_dur.config(state="disabled" if has else "readonly"); self.cb_voice.config(state="disabled" if has else "readonly")
        show = (self.dur.get() == "Custom...") and not has
        (self.ent_custom.grid if show else self.ent_custom.grid_remove)(); (self.lbl_c.grid if show else self.lbl_c.grid_remove)()
    def pick_audio(self):
        p = filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.wav *.m4a *.aac *.ogg *.flac"), ("All", "*.*")])
        if p: self.audio.set(p); self.refresh()
    def pick_out(self):
        p = filedialog.asksaveasfilename(defaultextension=".mp4", filetypes=[("MP4 video", "*.mp4")], initialfile="stickman_video.mp4")
        if p: self.out.set(p)
    def open_folder(self):
        if not self.last: return
        d = os.path.dirname(self.last)
        if sys.platform.startswith("win"): os.startfile(d)
        elif sys.platform == "darwin": subprocess.Popen(["open", d])
        else: subprocess.Popen(["xdg-open", d])

    def start(self):
        script = self.txt.get("1.0", "end").strip(); audio = self.audio.get().strip() or None
        if not script and not audio: return messagebox.showwarning("Missing", "Write a script or choose an audio file.")
        if audio and not os.path.exists(audio): return messagebox.showerror("Error", "Audio file not found.")
        try:
            secs = int(float(self.custom.get())) if self.dur.get() == "Custom..." else DURATIONS[self.dur.get()]
            assert secs >= 10 or audio
        except Exception: return messagebox.showerror("Error", "Custom length must be a number of seconds (10 or more).")
        if not audio and not script: return
        args = dict(script=script, out=self.out.get(), duration=secs, audio=audio, voice=VOICES[self.voice.get()], theme=THEMES[self.theme.get()],
                    size=SIZES[self.size.get()], fps=30, title=self.title_v.get().strip(), sub=self.sub_v.get().strip(), captions=self.caps.get())
        self.btn.config(state="disabled"); self.open_btn.pack_forget(); self.pb["value"] = 0
        threading.Thread(target=self.work, args=(args,), daemon=True).start()

    def work(self, args):
        def prog(f, m): self.after(0, lambda: (self.pb.config(value=f * 100), self.status.config(text=m)))
        try:
            out, msg = engine.generate(progress=prog, **args)
            self.last = out; self.after(0, lambda: (self.status.config(text="Done! " + msg), self.open_btn.pack(anchor="w", padx=10), messagebox.showinfo("Finished", f"Video saved:\n{out}\n\n{msg}")))
        except Exception as e:
            err = str(e); self.after(0, lambda: (self.status.config(text="Failed."), messagebox.showerror("Error", err)))
        finally: self.after(0, lambda: self.btn.config(state="normal"))

if __name__ == "__main__":
    App().mainloop()
