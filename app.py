"""LOTM Farm Bot - multi-account manager GUI (tkinter, nothing to install beyond what the bot already needs).

Run:  python app.py      (or double-click run_app.bat)

Each account = 1 MuMu window = 1 separate `bot.py run` process with its own instances/<name>/ folder.
The app only talks to bots through files: config.json (bot reloads on change), STOP (graceful stop),
LIVE (request a screenshot), status.json (heartbeat, FPS, run count). Settings are stored in instances.json.
"""
import collections
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
BOT = os.environ.get("FARMBOT_BOT", os.path.join(HERE, "bot.py"))     # (environment variable is for testing only)
STORE = os.path.join(HERE, "instances.json")
INST_DIR = os.path.join(HERE, "instances")

STYLES = ["balanced", "safe", "greedy", "Aggresive"]
LOOT_MODES = ["balanced", "loot_first", "gold", "xp", "safe_only"]
BOOSTERS = ["health", "damage", "crit", "critdmg"]
DEFAULT_SETTINGS = {"adb_dir": "C:\\adb\\platform-tools" if os.name == "nt" else "", "tick": 0.3, "move_interval": 0.35,
                    "ram_warn_gb": 2.0, "stagger": 5, "hang_timeout": 45}
DEFAULT_ACCOUNTS = [
    {"name": "acc1", "serial": "127.0.0.1:16384", "style": "balanced", "loot_priority": "balanced", "booster": "health",
     "skill_enabled": True, "skill_min_wave": 1, "start_wave": 1},
    {"name": "acc2", "serial": "127.0.0.1:16416", "style": "balanced", "loot_priority": "balanced", "booster": "health",
     "skill_enabled": True, "skill_min_wave": 1, "start_wave": 1},
]

# ---- colors ----
BG, CARD, CARD2, LINE = "#0f1115", "#181b21", "#222731", "#2c313c"
FG, MUTED = "#e7e9ee", "#8a93a3"
GREEN, AMBER, RED, BLUE, GRAY = "#3fcf8e", "#f0b429", "#ef5b5b", "#5b9dff", "#6b7380"
STATE_TXT = {"stopped": ("Stopped", GRAY), "queued": ("Queued", AMBER), "starting": ("Starting", AMBER), "running": ("Running", GREEN),
             "restarting": ("Restarting", AMBER), "stopping": ("Stopping…", AMBER), "error": ("Error", RED)}
UI_FONT = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
MONO_FONT = "Consolas" if os.name == "nt" else "DejaVu Sans Mono"


# ============================ utilities ============================
def free_ram_gb():
    """(free, total) in GB; no psutil needed."""
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tp", ctypes.c_ulonglong),
                            ("ap", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("x", ctypes.c_ulonglong)]
            m = MS()
            m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ap / 2 ** 30, m.tp / 2 ** 30
        info = {}
        for line in open("/proc/meminfo"):
            k, v = line.split(":")
            info[k] = int(v.split()[0]) / 2 ** 20
        return info.get("MemAvailable", 0.0), info.get("MemTotal", 0.0)
    except Exception:
        return 0.0, 0.0


def load_store():
    data = {"settings": dict(DEFAULT_SETTINGS), "accounts": [dict(a) for a in DEFAULT_ACCOUNTS]}
    try:
        with open(STORE, encoding="utf-8") as f:
            d = json.load(f)
        data["settings"].update(d.get("settings", {}))
        if d.get("accounts"):
            data["accounts"] = d["accounts"]
    except (OSError, ValueError):
        pass
    return data


def save_store(data):
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, STORE)


def fmt_dur(sec):
    m = int(sec // 60)
    return "<1 min" if m < 1 else (f"{m} min" if m < 60 else f"{m // 60}h{m % 60:02d}")


def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259           # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class ProcRef:
    """Bot left running in the background by an earlier app session: only the pid is known; poll()/kill() work like Popen."""
    returncode = None

    def __init__(self, pid):
        self.pid = int(pid)

    def poll(self):
        if pid_alive(self.pid):
            return None
        self.returncode = 0
        return 0

    def kill(self):
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(self.pid), "/T", "/F"], capture_output=True, timeout=10,
                               creationflags=0x08000000)
            else:
                import signal
                os.kill(self.pid, signal.SIGKILL)
        except Exception:
            pass


# ============================ one account (one process) ============================
class Acct:
    def __init__(self, spec, app):
        self.spec, self.app = spec, app
        self.dir = os.path.join(INST_DIR, spec["name"])
        os.makedirs(self.dir, exist_ok=True)
        self.cfg_path = os.path.join(self.dir, "config.json")
        self.proc = None
        self.quiz_proc = None
        self.quiz_mode = ""
        self.state = "stopped"
        self.want = False                     # user wants it running
        self.t_start = 0.0
        self.restart_at = 0.0
        self.stop_at = 0.0
        self.starts = collections.deque()
        self.last_alive_ts = 0.0
        self.status = {}
        self.logs = collections.deque(maxlen=1500)

    @property
    def name(self):
        return self.spec["name"]

    # ---- config ----
    def write_config(self):
        """Base config.json plus this account's overrides. A running bot reloads it when the file changes."""
        s = self.app.settings
        try:
            with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            cfg = {}
        sp = self.spec
        cfg.update({"style": sp["style"], "loot_priority": sp.get("loot_priority", "balanced"),
                    "booster": sp["booster"], "skill_enabled": bool(sp["skill_enabled"]),
                    "skill_min_wave": int(sp["skill_min_wave"]), "start_wave": int(sp["start_wave"]),
                    "tick": float(s["tick"]), "move_interval": float(s["move_interval"])})
        tmp = self.cfg_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.cfg_path)

    # ---- log ----
    def log(self, line, kind=""):
        line = re.sub(r"^\[\d\d:\d\d:\d\d\]\s*", "", line)          # the bot already prefixes a timestamp; the app adds its own
        if kind:                                   # app (supervisor) message, source shown as [multi]
            entry = (time.strftime("%H:%M:%S"), "multi", f"{self.name}: {line.strip('= ').replace('!! ', '')}", kind, self.name)
        else:
            entry = (time.strftime("%H:%M:%S"), self.name, line, kind, self.name)
        self.logs.append(entry)
        self.app.log_q.put(entry)

    def _pump(self, proc, path, pos, skip_first=False):
        """Tail the bot's bot.log. The bot writes to a file, so it keeps running when the app closes."""
        buf = b""
        try:
            with open(path, "rb") as f:
                f.seek(pos)
                while True:
                    done = proc.poll() is not None
                    chunk = f.read(65536)
                    if chunk:
                        buf += chunk
                        *lines, buf = buf.split(b"\n")
                        for ln in lines:
                            if skip_first:
                                skip_first = False
                                continue
                            ln = ln.decode("utf-8", "replace").rstrip()
                            if ln:
                                self.log(ln)
                        continue
                    if done:
                        break
                    time.sleep(0.3)
        except Exception:
            pass

    @property
    def log_path(self):
        return os.path.join(self.dir, "bot.log")

    def adopt(self):
        """App reopened while the bot still runs in the background -> reattach instead of starting a duplicate."""
        try:
            with open(os.path.join(self.dir, "status.json"), encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            return False
        pid = st.get("pid")
        if not pid_alive(pid) or time.time() - float(st.get("ts", 0)) > 30:
            return False
        self.proc = ProcRef(pid)
        self.status = st
        self.want = True
        self.state = "running"
        t0 = float(st.get("t0", 0) or 0)
        self.t_start = t0 if t0 > 1e9 else time.time()
        self.last_alive_ts = float(st.get("ts", 0))
        try:
            size = os.path.getsize(self.log_path)
        except OSError:
            size = 0
        pos = max(0, size - 4000)
        threading.Thread(target=self._pump, args=(self.proc, self.log_path, pos, pos > 0), daemon=True).start()
        self.log(f"reattached to bot running in background (pid {pid})", "info")
        return True

    # ---- lifecycle ----
    def _env(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        d = self.app.settings.get("adb_dir", "")
        if d and os.path.isdir(d):
            env["PATH"] = d + os.pathsep + env.get("PATH", "")
            exe = os.path.join(d, "adb.exe" if os.name == "nt" else "adb")
            if os.path.isfile(exe):
                env["FARMBOT_ADB"] = exe
        return env

    def start(self):
        if self.proc and self.proc.poll() is None:
            return
        self.want = True
        self.write_config()
        for f in ("STOP", "status.json", "live.png"):
            try:
                os.remove(os.path.join(self.dir, f))
            except OSError:
                pass
        env = self._env()
        try:
            if ":" in self.spec["serial"]:
                subprocess.run([env.get("FARMBOT_ADB", "adb"), "connect", self.spec["serial"]], capture_output=True, timeout=15, env=env,
                               creationflags=0x08000000 if os.name == "nt" else 0)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.log(f"!! adb connect failed ({e.__class__.__name__}): check the adb folder in Settings", "warn")
        cmd = [sys.executable, "-u", BOT, "run", "-s", self.spec["serial"], "--config", self.cfg_path,
               "--workdir", self.dir, "--threads", "1"]
        try:
            if os.path.getsize(self.log_path) > 3_000_000:
                open(self.log_path, "wb").close()
        except OSError:
            pass
        try:
            pos = os.path.getsize(self.log_path) if os.path.exists(self.log_path) else 0
            kw = {"creationflags": 0x08000000 | 0x200} if os.name == "nt" else {"start_new_session": True}
            with open(self.log_path, "ab") as lf:
                self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT,
                                             env=env, cwd=HERE, **kw)
        except OSError as e:
            self.log(f"!! could not start bot: {e}", "err")
            self.state, self.want = "error", False
            return
        self.t_start = time.time()
        self.starts.append(self.t_start)
        self.state = "starting"
        self.status = {}
        threading.Thread(target=self._pump, args=(self.proc, self.log_path, pos), daemon=True).start()
        self.log(f"starting (pid {self.proc.pid})", "info")

    def request_stop(self):
        """Graceful stop: the bot releases the joystick and exits. Killed if still alive after 6s."""
        self.want = False
        self.restart_at = 0.0
        if self.proc and self.proc.poll() is None:
            try:
                open(os.path.join(self.dir, "STOP"), "w").close()
            except OSError:
                pass
            self.state = "stopping"
            self.stop_at = time.time() + 6.0
            self.log("stop requested", "info")
        else:
            self.state = "stopped"

    def unstick_touch(self):
        """Release any held evdev Slot 0 or Android motionevent touch in a short non-blocking worker."""
        serial = self.spec.get("serial")
        if not serial:
            return
        adb_exe = self._env().get("FARMBOT_ADB", "adb")
        shell_cmd = (
            "if test -w /dev/input/event4; then "
            "(sendevent -- /dev/input/event4 3 47 0 2>/dev/null || sendevent /dev/input/event4 3 47 0); "
            "(sendevent -- /dev/input/event4 3 57 -1 2>/dev/null || sendevent /dev/input/event4 3 57 -1); "
            "(sendevent -- /dev/input/event4 1 330 0 2>/dev/null || sendevent /dev/input/event4 1 330 0); "
            "(sendevent -- /dev/input/event4 0 0 0 2>/dev/null || sendevent /dev/input/event4 0 0 0); fi; "
            "sdk=$(getprop ro.build.version.sdk); "
            "if [ \"${sdk:-0}\" -ge 29 ] 2>/dev/null; then "
            "input motionevent UP 216 1024; input motionevent CANCEL 216 1024; fi"
        )

        def _do():
            try:
                kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
                subprocess.run([adb_exe, "-s", serial, "shell", shell_cmd], capture_output=True, timeout=5, **kw)
            except Exception:
                pass

        threading.Thread(target=_do, daemon=True).start()

    def kill(self):
        if self.proc and self.proc.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True, timeout=10,
                                   creationflags=0x08000000)
                else:
                    self.proc.kill()
            except Exception:
                try:
                    self.proc.kill()
                except OSError:
                    pass
        self.unstick_touch()

    def poll(self, now):
        """Called every ~0.5s: read status, detect crash / hang, restart."""
        p = self.proc
        alive = p is not None and p.poll() is None
        if alive:
            try:
                with open(os.path.join(self.dir, "status.json"), encoding="utf-8") as f:
                    self.status = json.load(f)
            except (OSError, ValueError):
                pass
            ts = self.status.get("ts", 0.0)
            self.last_alive_ts = ts or self.last_alive_ts
            if self.state == "starting" and ts > self.t_start:
                self.state = "running"
            if self.state == "stopping":
                if now > self.stop_at:
                    self.kill()
                return
            hang = float(self.app.settings["hang_timeout"])
            last_alive = max(ts, self.t_start + 30.0)          # first 30s are grace time for the bot to start
            if self.state in ("running", "starting") and now - last_alive > hang:
                self.log(f"!! hang (no heartbeat for {int(now - last_alive)}s) -> restarting in 5s", "warn")
                self.kill()
                self._schedule_restart(now, count=True)
            return
        # process is gone
        if self.state == "stopping":
            self.state = "stopped"
            self.unstick_touch()
            self.log("stopped", "info")
        elif self.state in ("running", "starting"):
            code = p.returncode if p else "?"
            self.unstick_touch()
            self.log(f"!! bot exited unexpectedly (code {code}) -> restarting in 5s", "warn")
            self._schedule_restart(now, count=True)
        elif self.state in ("restarting", "queued") and self.want and now >= self.restart_at:
            self.start()

    def _schedule_restart(self, now, count):
        while self.starts and now - self.starts[0] > 600:
            self.starts.popleft()
        if len(self.starts) >= 5:
            self.log("!! crashed 5 times in 10 minutes -> stopping this account, check the log", "err")
            self.state, self.want = "error", False
            return
        self.state = "restarting"
        self.restart_at = now + 5.0


# ============================ application ============================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("LOTM Farm Bot")
        self.geometry("1040x760")
        self.minsize(820, 560)
        self.configure(bg=BG)
        data = load_store()
        self.settings = data["settings"]
        self.log_q = queue.Queue()
        self.accts = [Acct(s, self) for s in data["accounts"]]
        for a in self.accts:
            a.adopt()
        self.cards = {}
        self.tab = "all"
        self.all_logs = collections.deque(maxlen=6000)
        self.last_ram_warn = 0.0
        self.live_win = {}
        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(200, self.tick_fast)
        self.after(500, self.tick_slow)
        self.after(900, self.connect_all)

    # ---------------- UI ----------------
    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=FG, arrowcolor=FG,
                     bordercolor=LINE, lightcolor=CARD2, darkcolor=CARD2, padding=4)
        st.map("TCombobox", fieldbackground=[("readonly", CARD2)], foreground=[("readonly", FG)],
               selectbackground=[("readonly", CARD2)], selectforeground=[("readonly", FG)])
        st.configure("Ram.Horizontal.TProgressbar", troughcolor=CARD2, background=GREEN, bordercolor=CARD2,
                     lightcolor=GREEN, darkcolor=GREEN)
        st.configure("Warn.Horizontal.TProgressbar", troughcolor=CARD2, background=AMBER, bordercolor=CARD2,
                     lightcolor=AMBER, darkcolor=AMBER)
        st.configure("Vertical.TScrollbar", background=CARD2, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED)
        self.option_add("*TCombobox*Listbox.background", CARD2)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", BLUE)
        self.option_add("*TCombobox*Listbox.font", (UI_FONT, 10))

    def btn(self, parent, text, cmd, fg=FG, bg=CARD2, width=None, bold=False):
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=LINE, activeforeground=fg,
                      relief="flat", bd=0, padx=12, pady=6, cursor="hand2", width=width,
                      font=(UI_FONT, 10, "bold" if bold else "normal"), highlightthickness=1,
                      highlightbackground=LINE, highlightcolor=LINE)
        return b

    def _build(self):
        # --- top bar ---
        top = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        top.pack(fill="x", padx=14, pady=(14, 8))
        tk.Label(top, text="🤖  LOTM Farm Bot", bg=CARD, fg=FG, font=(UI_FONT, 13, "bold")).pack(side="left", padx=14, pady=10)
        self.btn(top, "■ Stop all", self.stop_all).pack(side="right", padx=(6, 14), pady=8)
        self.btn(top, "▶ Start all", self.start_all, fg=GREEN, bold=True).pack(side="right", padx=6, pady=8)
        ramf = tk.Frame(top, bg=CARD)
        ramf.pack(side="right", padx=18)
        self.ram_lbl = tk.Label(ramf, text="Free RAM", bg=CARD, fg=MUTED, font=(UI_FONT, 9))
        self.ram_lbl.pack(side="left", padx=(0, 8))
        self.ram_bar = ttk.Progressbar(ramf, length=130, maximum=100, style="Ram.Horizontal.TProgressbar")
        self.ram_bar.pack(side="left")
        self.ram_val = tk.Label(ramf, text="-- GB", bg=CARD, fg=FG, font=(UI_FONT, 10, "bold"), width=8, anchor="w")
        self.ram_val.pack(side="left", padx=(8, 0))

        # --- account cards (scrollable) ---
        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=14)
        self.canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, height=380)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.cards_frame = tk.Frame(self.canvas, bg=BG)
        self.cwin = self.canvas.create_window((0, 0), window=self.cards_frame, anchor="nw")
        def _fit(e):
            bb = self.canvas.bbox("all")
            self.canvas.configure(scrollregion=bb, height=min(bb[3] - bb[1], 440))      # with few accounts, leave room for the log
        self.cards_frame.bind("<Configure>", _fit)
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.cwin, width=e.width))
        self.canvas.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-e.delta / 120), "units"))
        self.cards_frame.grid_columnconfigure(0, weight=1, uniform="c")
        self.cards_frame.grid_columnconfigure(1, weight=1, uniform="c")

        # --- log tabs + buttons ---
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=14, pady=(8, 4))
        self.tabs_frame = tk.Frame(bar, bg=BG)
        self.tabs_frame.pack(side="left")
        self.btn(bar, "⚙ Settings", self.open_settings).pack(side="right")
        self.btn(bar, "📋 Mistakes", self.open_mistakes).pack(side="right", padx=(0, 6))
        self.btn(bar, "🔌 Connect adb", self.connect_all).pack(side="right", padx=(0, 6))
        self.btn(bar, "+ Add account", self.add_account).pack(side="right", padx=6)

        # --- log ---
        logf = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        logf.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.text = tk.Text(logf, bg=CARD, fg="#c9ced8", font=(MONO_FONT, 9), height=11, wrap="none", bd=0,
                            highlightthickness=0, padx=10, pady=8, state="disabled", insertbackground=FG)
        lsb = ttk.Scrollbar(logf, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=lsb.set)
        lsb.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.text.tag_configure("warn", foreground=AMBER)
        self.text.tag_configure("err", foreground=RED)
        self.text.tag_configure("info", foreground=BLUE)
        self.text.tag_configure("mute", foreground=MUTED)
        self.rebuild_cards()

    def rebuild_cards(self):
        for w in self.cards_frame.winfo_children():
            w.destroy()
        self.cards.clear()
        for i, a in enumerate(self.accts):
            c = Card(self.cards_frame, self, a)
            c.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0 if i % 2 == 0 else 6, 6 if i % 2 == 0 else 0), pady=6)
            self.cards[a.name] = c
        for w in self.tabs_frame.winfo_children():
            w.destroy()
        self.tab_btns = {}
        for key, label in [("all", "All")] + [(a.name, a.name) for a in self.accts]:
            b = tk.Button(self.tabs_frame, text=label, command=lambda k=key: self.set_tab(k), relief="flat", bd=0,
                          padx=10, pady=4, cursor="hand2", font=(UI_FONT, 10), bg=BG, fg=MUTED,
                          activebackground=CARD2, activeforeground=FG)
            b.pack(side="left", padx=2)
            self.tab_btns[key] = b
        if self.tab not in self.tab_btns:
            self.tab = "all"
        self.set_tab(self.tab)

    def set_tab(self, key):
        self.tab = key
        for k, b in self.tab_btns.items():
            b.configure(bg=CARD2 if k == key else BG, fg=FG if k == key else MUTED)
        src = self.all_logs if key == "all" else [e for e in self.all_logs if e[4] == key]
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for e in list(src)[-600:]:
            self._insert(e)
        self.text.configure(state="disabled")
        self.text.see("end")

    def _insert(self, e):
        ts, name, line, kind, _acct = e
        tag = kind or ("err" if any(k in line for k in ("Traceback", "Error", "error")) else
                       "warn" if any(k in line for k in ("hang", "STUCK", "!!", "RAM")) else "")
        prefix = f"[{ts}] [{name}] " if self.tab == "all" else f"[{ts}] "
        self.text.insert("end", prefix + line + "\n", tag or ())

    # ---------------- adb ----------------
    def find_adb(self):
        """Find the folder containing adb: Settings field -> PATH -> common locations (including the adb bundled with MuMu)."""
        exe = "adb.exe" if os.name == "nt" else "adb"
        d = self.settings.get("adb_dir", "")
        if d and os.path.isfile(os.path.join(d, exe)):
            return d
        w = shutil.which("adb")
        if w:
            return os.path.dirname(w)
        cands = []
        for root in (r"C:\adb", r"D:\adb", r"C:\platform-tools", r"D:\platform-tools"):
            cands += [root, os.path.join(root, "platform-tools")]
        pf = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
        for p in pf:
            for sub in (r"Netease\MuMuPlayer-12.0\shell", r"Netease\MuMuPlayer\shell", r"Netease\MuMu Player 12\shell"):
                cands.append(os.path.join(p, sub))
        la = os.environ.get("LOCALAPPDATA")
        if la:
            cands.append(os.path.join(la, "Android", "Sdk", "platform-tools"))
        for c in cands:
            if os.path.isfile(os.path.join(c, exe)):
                return c
        return None

    def _say(self, msg, kind="info"):
        self.log_q.put((time.strftime("%H:%M:%S"), "multi", msg, kind, "all"))

    def connect_all(self):
        """Start the adb server and connect all serials (in the background, never freezes the app)."""
        d = self.find_adb()
        if d is None:
            self._say("adb.exe not found: open Settings and set the folder that contains adb.exe", "err")
            return
        if d != self.settings.get("adb_dir"):
            self.settings["adb_dir"] = d
            self.persist()
            self._say(f"adb found automatically: {d}")
        exe = os.path.join(d, "adb.exe" if os.name == "nt" else "adb")
        serials = [a.spec["serial"] for a in self.accts]
        threading.Thread(target=self._connect_worker, args=(exe, serials), daemon=True).start()

    def _connect_worker(self, exe, serials):
        flags = 0x08000000 if os.name == "nt" else 0

        def adb(*args):
            return subprocess.run([exe, *args], capture_output=True, text=True, timeout=25, creationflags=flags)
        try:
            adb("start-server")
            for sr in serials:
                if ":" in sr:
                    r = adb("connect", sr)
                    self._say(f"adb connect {sr}: {(r.stdout + r.stderr).strip() or 'ok'}")
            out = adb("devices").stdout
            ok = {l.split()[0] for l in out.splitlines()[1:] if len(l.split()) >= 2 and l.split()[1] == "device"}
            bad = [sr for sr in serials if sr not in ok]
            if bad:
                self._say("Not ready (offline / ADB not enabled in MuMu?): " + ", ".join(bad), "warn")
            else:
                self._say(f"adb ready: {len(serials)}/{len(serials)} devices", "info")
        except Exception as e:
            self._say(f"adb error: {e.__class__.__name__}: {e}", "err")

    # ---------------- controls ----------------
    def start_all(self):
        self.connect_all()
        gap = float(self.settings.get("stagger", 5))
        now, k = time.time(), 0
        for a in self.accts:
            if a.state in ("stopped", "error"):
                a.want = True
                a.state = "queued"                      # queued; staggered start so they do not all hit the CPU at once
                a.restart_at = now + k * gap
                k += 1

    def stop_all(self):
        for a in self.accts:
            a.request_stop()

    def toggle(self, a):
        if a.state in ("stopped", "error"):
            a.start()
        else:
            a.request_stop()

    def run_quiz_once(self, a, watch=False):
        qp = getattr(a, "quiz_proc", None)
        if qp is not None and qp.poll() is None:
            try:
                open(os.path.join(a.dir, "STOP"), "w").close()
            except OSError:
                pass
            a.log("stopping quiz worker...", "info")
            return
        if a.state not in ("stopped", "error"):
            return messagebox.showinfo("Running", f"Stop '{a.name}' before launching standalone {'Watch' if watch else 'Quiz'} mode.")
        a.write_config()
        try:
            os.remove(os.path.join(a.dir, "STOP"))
        except OSError:
            pass
        env = a._env()
        mode_tag = "watch" if watch else "quiz"
        cmd = [sys.executable, "-u", BOT, "quiz"]
        if watch:
            cmd.append("--watch")
        cmd += ["-s", a.spec["serial"], "--config", a.cfg_path, "--workdir", a.dir]

        def _worker():
            a.quiz_mode = mode_tag
            a.log(f"launching standalone Quiz {'Watch (record mistakes)' if watch else 'Solver'} on {a.spec['serial']}", "info")
            try:
                kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
                p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", errors="replace", bufsize=1, env=env, cwd=HERE, **kw)
                a.quiz_proc = p
                assert p.stdout is not None
                for ln in p.stdout:
                    s = ln.rstrip()
                    if s:
                        a.log(s)
                rc = p.wait()
                a.log(f"Quiz {'Watch' if watch else 'solver'} exited (code {rc})", "info")
            except Exception as e:
                a.log(f"!! quiz solver failed: {e}", "err")
            finally:
                if getattr(a, "quiz_proc", None) is p:
                    a.quiz_proc = None
                    a.quiz_mode = ""

        threading.Thread(target=_worker, daemon=True).start()

    def spec_changed(self, a):
        a.write_config()
        self.persist()

    def persist(self):
        try:
            save_store({"settings": self.settings, "accounts": [a.spec for a in self.accts]})
        except OSError as e:
            messagebox.showerror("Error", f"Could not save settings: {e}")

    def add_account(self):
        win = Dialog(self, "Add account", 420, 220)
        name = win.entry("Account name", f"acc{len(self.accts) + 1}")
        serial = win.combo("adb serial (MuMu)", self.detect_serials(), self.next_serial())

        def ok():
            n, s = name.get().strip(), serial.get().strip()
            if not n or not s:
                return messagebox.showwarning("Missing information", "Enter a name and a serial.", parent=win)
            if s.isdigit():
                s = "127.0.0.1:" + s                      # "16384" -> "127.0.0.1:16384"
            if any(a.spec["serial"] == s for a in self.accts):
                return messagebox.showwarning("Duplicate serial", f"{s} is already used by another account.", parent=win)
            if any(a.name == n for a in self.accts) or not n.replace("_", "").replace("-", "").isalnum():
                return messagebox.showwarning("Invalid name", "The name is already used or contains unsupported characters (use letters, digits, - and _).", parent=win)
            spec = {"name": n, "serial": s, "style": "balanced", "loot_priority": "balanced", "booster": "health",
                    "skill_enabled": True, "skill_min_wave": 1, "start_wave": 1}
            self.accts.append(Acct(spec, self))
            self.persist()
            self.rebuild_cards()
            win.destroy()
        win.buttons(ok)

    def next_serial(self):
        """First MuMu 12 adb port (16384, 16416, 16448, ...) not used by an existing account."""
        used = {a.spec["serial"] for a in self.accts}
        port = 16384
        while f"127.0.0.1:{port}" in used:
            port += 32
        return f"127.0.0.1:{port}"

    def remove_account(self, a):
        if a.state not in ("stopped", "error"):
            return messagebox.showinfo("Running", "Stop this account before removing it.")
        if messagebox.askyesno("Remove account", f"Remove '{a.name}' from the list? (the instances/{a.name} folder is kept)"):
            self.accts.remove(a)
            self.persist()
            self.rebuild_cards()

    def detect_serials(self):
        try:
            env = dict(os.environ)
            d = self.settings.get("adb_dir", "")
            if d and os.path.isdir(d):
                env["PATH"] = d + os.pathsep + env.get("PATH", "")
            out = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=6, env=env,
                                 creationflags=0x08000000 if os.name == "nt" else 0).stdout
            return [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device") and ":" in l]
        except Exception:
            return []

    def open_settings(self):
        win = Dialog(self, "Settings", 480, 450)
        s = self.settings
        adb = win.entry("Folder containing adb.exe", s["adb_dir"])
        tick = win.entry("tick (seconds per frame; weak PC: 0.35)", str(s["tick"]))
        mi = win.entry("move_interval (gap between joystick commands)", str(s["move_interval"]))
        ram = win.entry("Warn when free RAM is below (GB)", str(s["ram_warn_gb"]))
        stg = win.entry("Stagger between account starts (seconds)", str(s["stagger"]))
        hang = win.entry("Treat as hung after (seconds without heartbeat)", str(s["hang_timeout"]))

        def ok():
            try:
                new = {"adb_dir": adb.get().strip(), "tick": float(tick.get()), "move_interval": float(mi.get()),
                       "ram_warn_gb": float(ram.get()), "stagger": float(stg.get()), "hang_timeout": float(hang.get())}
            except ValueError:
                return messagebox.showwarning("Invalid value", "Numeric fields must contain numbers.", parent=win)
            self.settings.update(new)
            self.persist()
            for a in self.accts:
                a.write_config()          # a running bot reloads tick/move_interval by itself
            win.destroy()
        win.buttons(ok)

    def open_live(self, a):
        if a.name in self.live_win and self.live_win[a.name].winfo_exists():
            self.live_win[a.name].lift()
            return
        self.live_win[a.name] = LiveWindow(self, a)

    def open_mistakes(self):
        if getattr(self, "_mistakes_win", None) is not None and self._mistakes_win.winfo_exists():
            self._mistakes_win.refresh()
            self._mistakes_win.lift()
            return
        self._mistakes_win = MistakesWindow(self)

    # ---------------- loops ----------------
    def tick_fast(self):
        n = 0
        try:
            while n < 300:
                e = self.log_q.get_nowait()
                n += 1
                self.all_logs.append(e)
                if self.tab in ("all", e[4]):
                    self.text.configure(state="normal")
                    self._insert(e)
                    if int(self.text.index("end-1c").split(".")[0]) > 1200:
                        self.text.delete("1.0", "200.0")
                    self.text.configure(state="disabled")
                    self.text.see("end")
        except queue.Empty:
            pass
        self.after(200, self.tick_fast)

    def tick_slow(self):
        now = time.time()
        for a in self.accts:
            a.poll(now)
            c = self.cards.get(a.name)
            if c:
                c.refresh(now)
        free, total = free_ram_gb()
        warn = float(self.settings["ram_warn_gb"])
        low = total > 0 and free < warn
        self.ram_bar.configure(value=(free / total * 100) if total else 0,
                               style="Warn.Horizontal.TProgressbar" if low else "Ram.Horizontal.TProgressbar")
        self.ram_val.configure(text=f"{free:.1f} GB", fg=AMBER if low else FG)
        if low and now - self.last_ram_warn > 60:
            self.last_ram_warn = now
            e = (time.strftime("%H:%M:%S"), "multi", f"Free RAM is only {free:.1f} GB (< {warn:g} GB): expect lag, consider closing a window", "warn", "all")
            self.log_q.put(e)
        self.after(500, self.tick_slow)

    def on_close(self):
        running = [a for a in self.accts if a.proc and a.proc.poll() is None]
        if running:
            ans = messagebox.askyesnocancel(
                "Quit", f"{len(running)} account(s) running.\n\n"
                "Yes: stop all bots and quit\n"
                "No: close the app only, bots keep running in the background (reopen the app to reattach)\n"
                "Cancel: stay")
            if ans is None:
                return
            if ans:
                for a in running:
                    a.request_stop()
                t0 = time.time()
                while time.time() - t0 < 7 and any(a.proc and a.proc.poll() is None for a in running):
                    self.update()
                    time.sleep(0.1)
                for a in running:
                    a.kill()
        self.destroy()


# ============================ account card ============================
class Card(tk.Frame):
    def __init__(self, parent, app, a):
        super().__init__(parent, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        self.app, self.a = app, a
        sp = a.spec
        head = tk.Frame(self, bg=CARD)
        head.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(head, text=a.name, bg=CARD, fg=FG, font=(UI_FONT, 12, "bold")).pack(side="left")
        tk.Label(head, text=sp["serial"], bg=CARD, fg=MUTED, font=(MONO_FONT, 9)).pack(side="left", padx=8)
        self.chip = tk.Label(head, text="", bg=CARD2, fg=FG, font=(UI_FONT, 9), padx=8, pady=2)
        self.chip.pack(side="right")
        x = tk.Label(head, text="✕", bg=CARD, fg=MUTED, cursor="hand2", font=(UI_FONT, 10))
        x.pack(side="right", padx=(0, 8))
        x.bind("<Button-1>", lambda e: app.remove_account(a))

        stats = tk.Frame(self, bg=CARD)
        stats.pack(fill="x", padx=14, pady=4)
        self.vals = {}
        for i, (key, label) in enumerate([("runs", "Runs"), ("fps", "FPS"), ("time", "Uptime")]):
            f = tk.Frame(stats, bg=CARD2)
            f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            stats.grid_columnconfigure(i, weight=1, uniform="s")
            tk.Label(f, text=label, bg=CARD2, fg=MUTED, font=(UI_FONT, 8), anchor="w").pack(fill="x", padx=10, pady=(6, 0))
            v = tk.Label(f, text="–", bg=CARD2, fg=FG, font=(UI_FONT, 14, "bold"), anchor="w")
            v.pack(fill="x", padx=10, pady=(0, 6))
            self.vals[key] = v

        opts = tk.Frame(self, bg=CARD)
        opts.pack(fill="x", padx=14, pady=(8, 2))
        tk.Label(opts, text="Play style", bg=CARD, fg=MUTED, font=(UI_FONT, 9)).grid(row=0, column=0, sticky="w")
        tk.Label(opts, text="Booster", bg=CARD, fg=MUTED, font=(UI_FONT, 9)).grid(row=0, column=1, sticky="w", padx=(10, 0))
        tk.Label(opts, text="Loot", bg=CARD, fg=MUTED, font=(UI_FONT, 9)).grid(row=0, column=2, sticky="w", padx=(10, 0))
        self.style_v = tk.StringVar(value=sp["style"])
        self.boost_v = tk.StringVar(value=sp["booster"])
        self.loot_v = tk.StringVar(value=sp.get("loot_priority", "balanced"))
        cb1 = ttk.Combobox(opts, textvariable=self.style_v, values=STYLES, state="readonly", width=10)
        cb2 = ttk.Combobox(opts, textvariable=self.boost_v, values=BOOSTERS, state="readonly", width=9)
        cb3 = ttk.Combobox(opts, textvariable=self.loot_v, values=LOOT_MODES, state="readonly", width=10)
        cb1.grid(row=1, column=0, sticky="we", pady=(2, 0))
        cb2.grid(row=1, column=1, sticky="we", padx=(10, 0), pady=(2, 0))
        cb3.grid(row=1, column=2, sticky="we", padx=(10, 0), pady=(2, 0))
        opts.grid_columnconfigure(0, weight=1)
        opts.grid_columnconfigure(1, weight=1)
        opts.grid_columnconfigure(2, weight=1)
        cb1.bind("<<ComboboxSelected>>", lambda e: self.changed())
        cb2.bind("<<ComboboxSelected>>", lambda e: self.changed())
        cb3.bind("<<ComboboxSelected>>", lambda e: self.changed())

        row = tk.Frame(self, bg=CARD)
        row.pack(fill="x", padx=14, pady=(10, 12))
        self.skill_v = tk.BooleanVar(value=bool(sp["skill_enabled"]))
        self.skillw_v = tk.StringVar(value=str(sp["skill_min_wave"]))
        tk.Checkbutton(row, text="Use skill from wave", variable=self.skill_v, command=self.changed, bg=CARD, fg=FG,
                       selectcolor=CARD2, activebackground=CARD, activeforeground=FG, font=(UI_FONT, 9),
                       highlightthickness=0, bd=0).pack(side="left")
        sw = tk.Spinbox(row, from_=1, to=99, textvariable=self.skillw_v, width=3, bg=CARD2, fg=FG, relief="flat",
                        buttonbackground=CARD2, insertbackground=FG, highlightthickness=1, highlightbackground=LINE,
                        font=(UI_FONT, 10), command=self.changed)
        sw.pack(side="left", padx=4)
        sw.bind("<FocusOut>", lambda e: self.changed())
        sw.bind("<Return>", lambda e: self.changed())
        self.watch_btn = app.btn(row, "Watch", lambda: app.run_quiz_once(a, watch=True), fg=BLUE, width=6)
        self.watch_btn.pack(side="right", padx=(0, 6))
        self.quiz_btn = app.btn(row, "Quiz", lambda: app.run_quiz_once(a, watch=False), fg=AMBER, width=6)
        self.quiz_btn.pack(side="right", padx=(0, 6))
        self.run_btn = app.btn(row, "Start", lambda: app.toggle(a), fg=GREEN, bold=True, width=8)
        self.run_btn.pack(side="right", padx=(0, 6))

    def changed(self):
        sp = self.a.spec
        sp["style"], sp["booster"] = self.style_v.get(), self.boost_v.get()
        sp["loot_priority"] = self.loot_v.get()
        sp["skill_enabled"] = bool(self.skill_v.get())
        for key, var, lo in (("skill_min_wave", self.skillw_v, 1),):
            try:
                sp[key] = max(lo, int(var.get()))
            except ValueError:
                var.set(str(sp[key]))
        self.app.spec_changed(self.a)

    def refresh(self, now):
        a = self.a
        txt, col = STATE_TXT.get(a.state, (a.state, GRAY))
        self.chip.configure(text="● " + txt, fg=col)
        st = a.status if a.state in ("running", "starting", "stopping", "restarting") else {}
        self.vals["runs"].configure(text=str(st.get("runs", "–")))
        fps = 0.0 if a.state == "restarting" else st.get("fps")
        self.vals["fps"].configure(text=f"{fps:.1f}" if fps is not None else "–")
        self.vals["time"].configure(text=fmt_dur((a.last_alive_ts if a.state == "restarting" else now) - st.get("t0", a.t_start)) if st else "–")
        if a.state in ("stopped", "error"):
            self.run_btn.configure(text="Start", fg=GREEN)
        else:
            self.run_btn.configure(text="Stop", fg=RED)
        qp = getattr(a, "quiz_proc", None)
        q_alive = qp is not None and qp.poll() is None
        if q_alive and getattr(a, "quiz_mode", "") == "watch":
            self.watch_btn.configure(text="Stop W", fg=RED)
            self.quiz_btn.configure(text="Quiz", fg=AMBER)
        elif q_alive:
            self.quiz_btn.configure(text="Stop Q", fg=RED)
            self.watch_btn.configure(text="Watch", fg=BLUE)
        else:
            self.quiz_btn.configure(text="Quiz", fg=AMBER)
            self.watch_btn.configure(text="Watch", fg=BLUE)


# ============================ dialogs ============================
class Dialog(tk.Toplevel):
    def __init__(self, parent, title, w, h):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=CARD)
        self.geometry(f"{w}x{h}")
        self.transient(parent)
        self.resizable(False, False)
        self.grab_set()
        self.body = tk.Frame(self, bg=CARD)
        self.body.pack(fill="both", expand=True, padx=18, pady=14)

    def _lbl(self, text):
        tk.Label(self.body, text=text, bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w").pack(fill="x", pady=(6, 0))

    def entry(self, label, value):
        self._lbl(label)
        v = tk.StringVar(value=value)
        tk.Entry(self.body, textvariable=v, bg=CARD2, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1,
                 highlightbackground=LINE, font=(UI_FONT, 10)).pack(fill="x", ipady=4)
        return v

    def combo(self, label, values, default):
        self._lbl(label)
        v = tk.StringVar(value=default)
        ttk.Combobox(self.body, textvariable=v, values=values).pack(fill="x", ipady=2)
        return v

    def buttons(self, ok):
        f = tk.Frame(self.body, bg=CARD)
        f.pack(fill="x", side="bottom", pady=(14, 0))
        tk.Button(f, text="Save", command=ok, bg=BLUE, fg="white", relief="flat", bd=0, padx=16, pady=6,
                  font=(UI_FONT, 10, "bold"), cursor="hand2").pack(side="right")
        tk.Button(f, text="Cancel", command=self.destroy, bg=CARD2, fg=FG, relief="flat", bd=0, padx=14, pady=6,
                  font=(UI_FONT, 10), cursor="hand2").pack(side="right", padx=8)


class LiveWindow(tk.Toplevel):
    """Shows the latest screenshot of an account (with detection overlay), refreshed every second while the bot runs."""

    def __init__(self, app, a):
        super().__init__(app)
        self.a = a
        self.title(f"Screen - {a.name}")
        self.configure(bg=BG)
        self.img = None
        self.mtime = 0.0
        self.lbl = tk.Label(self, bg=BG, fg=MUTED, font=(UI_FONT, 10), text="Waiting for an image from the bot...\n(the bot must be running)")
        self.lbl.pack(padx=10, pady=10)
        self.flag = os.path.join(a.dir, "LIVE")
        try:
            open(self.flag, "w").close()
        except OSError:
            pass
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(300, self.refresh)

    def refresh(self):
        if not self.winfo_exists():
            return
        p = os.path.join(self.a.dir, "live.png")
        try:
            m = os.path.getmtime(p)
            if m != self.mtime:
                img = tk.PhotoImage(file=p)
                self.img, self.mtime = img, m
                self.lbl.configure(image=img, text="")
        except (OSError, tk.TclError):
            pass
        self.after(700, self.refresh)

    def close(self):
        try:
            os.remove(self.flag)
        except OSError:
            pass
        self.destroy()


class MistakesWindow(tk.Toplevel):
    """Displays recorded quiz mistakes, the true answer, and the explanation behind each answer."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("LOTM Quiz — Recorded Mistakes & Answers Behind Them")
        self.configure(bg=BG)
        self.geometry("820x560")
        self.minsize(640, 400)
        head = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        head.pack(fill="x", padx=12, pady=(12, 8))
        self.summary_lbl = tk.Label(head, text="Loading mistakes...", bg=CARD, fg=FG, font=(UI_FONT, 10, "bold"))
        self.summary_lbl.pack(side="left", padx=12, pady=8)
        app.btn(head, "↻ Refresh", self.refresh, fg=BLUE).pack(side="right", padx=10, pady=6)

        wrap = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        wrap.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.txt = tk.Text(wrap, bg=CARD, fg=FG, font=(MONO_FONT, 9), wrap="word", bd=0,
                           highlightthickness=0, padx=12, pady=10, state="disabled")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(fill="both", expand=True)
        self.txt.tag_configure("hdr_unm", foreground=AMBER, font=(UI_FONT, 9, "bold"))
        self.txt.tag_configure("hdr_mast", foreground=GREEN, font=(UI_FONT, 9, "bold"))
        self.txt.tag_configure("q", foreground=FG, font=(UI_FONT, 10, "bold"))
        self.txt.tag_configure("wrong", foreground=RED)
        self.txt.tag_configure("right", foreground=GREEN)
        self.txt.tag_configure("expl", foreground=BLUE)
        self.txt.tag_configure("mute", foreground=MUTED)
        self.refresh()

    def refresh(self):
        m_path = os.path.join(HERE, "quiz_mistakes.json")
        rows = []
        if os.path.isfile(m_path):
            try:
                with open(m_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    rows = [r for r in data if isinstance(r, dict) and r.get("q")]
            except Exception:
                rows = []
        n_mast = sum(1 for r in rows if r.get("mastered"))
        n_unm = len(rows) - n_mast
        self.summary_lbl.configure(
            text=f"Total Mistakes: {len(rows)}   |   Unmastered: {n_unm}   |   Mastered: {n_mast}"
        )
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        if not rows:
            self.txt.insert("end", "No mistakes recorded yet.\n\nUse Watch (play manually) or Quiz (auto) — whenever a question is missed, the mistake, correct answer, and Wiki explanation behind it will appear here automatically.\n", "mute")
        else:
            # Unmastered first, most recently failed first
            unm_sorted = sorted([r for r in rows if not r.get("mastered")], key=lambda r: r.get("last_failed_at", ""), reverse=True)
            mast_sorted = sorted([r for r in rows if r.get("mastered")], key=lambda r: r.get("last_failed_at", ""), reverse=True)
            for idx, r in enumerate(unm_sorted + mast_sorted, 1):
                mast = bool(r.get("mastered"))
                badge = "MASTERED" if mast else "UNMASTERED"
                ch = f"  [{r['chapter']}]" if r.get("chapter") else ""
                meta = f"fails={r.get('fail_count', 1)}  by={r.get('by', '?')}  last={r.get('last_failed_at', '')}{ch}"
                self.txt.insert("end", f"{idx}. [{badge}] ", "hdr_mast" if mast else "hdr_unm")
                self.txt.insert("end", meta + "\n", "mute")
                self.txt.insert("end", f"Q: {r.get('q', '')}\n", "q")
                wrongs = ", ".join(r.get("wrong_answers", []) or []) or "(none recorded)"
                self.txt.insert("end", f"   Wrong:   {wrongs}\n", "wrong")
                self.txt.insert("end", f"   Correct: {r.get('correct_answer', '')}\n", "right")
                if r.get("explanation"):
                    self.txt.insert("end", f"   Behind it: {r['explanation']}\n", "expl")
                self.txt.insert("end", "\n")
        self.txt.configure(state="disabled")


if __name__ == "__main__":
    App().mainloop()
