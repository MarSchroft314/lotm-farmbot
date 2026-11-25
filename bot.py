#!/usr/bin/env python3
"""Idle farming bot for LOTM (survivors-like) on an Android emulator (adb + OpenCV).

  python bot.py calibrate            # take a screenshot + draw detections for checking
  python bot.py run                  # run the bot (auto Next Wave, collect chests/XP, avoid map edge, die -> replay)
  python bot.py snap                 # save one screenshot named by time (to send an unknown dialog to the dev)
  python bot.py analyze image.png      # run detection on an existing image
"""
import argparse
import collections, json, os, re, struct, subprocess, sys, threading, time

# Windows: the bot runs without a console window -> each adb child process must be hidden, otherwise cmd windows flash constantly
_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}
import cv2
import numpy as np
from vision import analyze, draw_debug, classify_screen, reset_strip
from planner import Planner, PlanCfg, make_cfg
from tracker import CamTracker, PickupMemory, ChestMemory, MapBounds, BulletFilter, ObstacleMemory
from observer import RoundObserver
from quiz_solver import QuizSession, is_quiz_screen

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = HERE                     # folder for debug / unknown / snap images (one folder per window when running multiple accounts)
cv2.setNumThreads(2)            # do not let OpenCV take all CPU cores


def setup_instance(args):
    """Multi-window mode: own OpenCV thread count, own output folder, [name] tag before each log line."""
    global WORK
    if args.threads:
        cv2.setNumThreads(args.threads)
    if args.workdir:
        WORK = os.path.abspath(args.workdir)
        os.makedirs(WORK, exist_ok=True)
    if args.name:
        import builtins
        _p = builtins.print
        tag = f"[{args.name}]"

        def _print(*a, **k):
            _p(tag, *a, **k)
        builtins.print = _print


class Hook:
    """Hook for the GUI app (app.py): everything goes through files in the work folder, zero cost when the app is not running.
       status.json (heartbeat + stats) | STOP (request graceful stop) | LIVE (request screenshot) -> live.png | reload config when it changes."""

    def __init__(self, work, cfg_path):
        self.work, self.cfg_path = work, cfg_path
        self.stop_f = os.path.join(work, "STOP")
        self.live_f = os.path.join(work, "LIVE")
        self.status_f = os.path.join(work, "status.json")
        self.live_png = os.path.join(work, "live.png")
        self.frames, self.t_fps, self.fps = 0, time.time(), 0.0
        self.t_status = self.t_live = self.t_cfg = 0.0
        self.mode, self.state = "", "start"
        self.t0 = time.time()
        try:
            os.remove(self.stop_f)
        except OSError:
            pass
        try:
            self.cfg_mtime = os.path.getmtime(cfg_path)
        except OSError:
            self.cfg_mtime = 0.0

    def _atomic(self, path, data, binary=False):
        tmp = path + ".tmp"
        with open(tmp, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"})) as f:
            f.write(data)
        os.replace(tmp, path)

    def stop_requested(self):
        return os.path.exists(self.stop_f)

    def frame(self, st, cfg, now):
        """Called for every captured frame: measure FPS, write heartbeat about every 1s."""
        self.frames += 1
        if now - self.t_fps >= 4.0:
            self.fps = self.frames / (now - self.t_fps)
            self.frames, self.t_fps = 0, now
        if now - self.t_status >= 1.0:
            self.t_status = now
            try:
                self._atomic(self.status_f, json.dumps({
                    "pid": os.getpid(), "ts": now, "t0": self.t0, "runs": st.runs, "nexts": st.nexts,
                    "skills": st.skills, "wave": int(cfg.get("start_wave", 1)) + st.nexts,
                    "fps": round(self.fps, 1), "mode": self.mode, "state": self.state}))
            except OSError:
                pass

    def reload_cfg(self, cfg):
        """Window config.json changed (edited by the app) -> reload without restart. Returns the set of changed keys."""
        now = time.time()
        if now - self.t_cfg < 2.0:
            return set()
        self.t_cfg = now
        try:
            m = os.path.getmtime(self.cfg_path)
        except OSError:
            return set()
        if m == self.cfg_mtime:
            return set()
        self.cfg_mtime = m
        try:
            new = load_cfg(self.cfg_path)
        except Exception:
            return set()
        changed = {k for k in new if new[k] != cfg.get(k)}
        cfg.update(new)
        if changed:
            print("Config reloaded:", ", ".join(sorted(changed)))
        return changed

    def live(self, img, sc=None):
        """App wants to see the screen (LIVE file exists): write live.png (with detection overlay if available), at most 1 image/second."""
        now = time.time()
        if now - self.t_live < 1.0 or not os.path.exists(self.live_f):
            return
        self.t_live = now
        try:
            out = draw_debug(img, sc) if sc is not None else img
            h, w = out.shape[:2]
            if w > 360:
                out = cv2.resize(out, (360, int(h * 360 / w)), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".png", out)
            if ok:
                self._atomic(self.live_png, buf.tobytes(), binary=True)
        except Exception:
            pass


def tune_windows():
    """Windows: disable QuickEdit (clicking in cmd makes the program hang) + lower the process priority."""
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, (mode.value | 0x80) & ~0x40)
        k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)     # BELOW_NORMAL
    except Exception:
        pass


class Adb:
    """adb with one persistent shell. Each command is sent with 'echo @' to count finished commands -> the
    command queue never balloons (the main cause of MuMu and cmd hangs in the old version)."""

    def __init__(self, serial=None, touch="motionevent", move_interval=0.30):
        self.serial = serial
        self.base = [os.environ.get("FARMBOT_ADB") or "adb"] + (["-s", serial] if serial else [])
        self.touch_mode = touch
        self.ev_dev = None
        self.ev_prefix = ""
        self.ev_max = (32767, 32767)
        self.ev_orient = 0
        self.W = 720
        self.H = 1280
        self.move_interval = move_interval
        self.sh = None
        self.sent = 0
        self.acked = 0
        self.pend_since = 0.0
        self.down = False
        self.last = None             # joystick point currently held
        self.last_send = 0.0
        self.swipe_end = 0.0
        self._tid = 10
        self._cap_fails = 0
        self._hold_since = 0.0
        self._need_repress = False
        self._open_shell()
        if self.touch_mode == "motionevent":
            try:
                sdk_out = self.run("shell", "getprop", "ro.build.version.sdk", timeout=6.0).stdout.decode(errors="ignore").strip()
            except subprocess.TimeoutExpired:
                sdk_out = ""
            if sdk_out.isdigit() and int(sdk_out) < 29:
                if self._probe_evdev():
                    self.touch_mode = "evdev"
                    print(
                        f"Android SDK {sdk_out} (< 29) -> using continuous hardware touch "
                        f"({self.ev_dev}, max={self.ev_max[0]}x{self.ev_max[1]}, orient={self.ev_orient})"
                    )
                else:
                    self.touch_mode = "swipe"
                    print(f"Android SDK {sdk_out} (< 29) does not support input motionevent -> auto-switching touch mode to swipe")
        self.unstick()

    def _open_shell(self):
        old = self.sh
        if old is not None:
            try:
                if old.stdin:
                    old.stdin.close()
            except Exception:
                pass
            try:
                if old.poll() is None:
                    old.terminate()
            except Exception:
                pass
        self.sh = subprocess.Popen(
            self.base + ["shell"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            start_new_session=(os.name != "nt"),
            **_NOWIN,
        )     # Ctrl+C does not kill the shell, so UP can still be sent
        self.sent = 0
        self.acked = 0
        self.pend_since = 0.0
        threading.Thread(target=self._reader, daemon=True).start()

    def _next_tid(self):
        self._tid = 1 if self._tid >= 60000 else self._tid + 1
        return self._tid

    def _probe_evdev(self):
        """Find a writable multitouch evdev node + max raw axes + SurfaceOrientation for Android < 10."""
        try:
            pl = self.run("shell", "getevent", "-pl", timeout=6.0).stdout.decode(errors="ignore")
        except subprocess.TimeoutExpired:
            return False
        parts = re.split(r"(?=add device \d+:)", pl)
        for blk in parts:
            m_dev = re.search(r"add device \d+:\s*(/dev/input/event\d+)", blk)
            if not m_dev:
                continue
            if "ABS_MT_POSITION_X" not in blk or "ABS_MT_POSITION_Y" not in blk or "BTN_TOUCH" not in blk:
                continue
            dev = m_dev.group(1).strip()
            try:
                chk = self.run("shell", f"test -w {dev} && echo OK", timeout=5.0).stdout.decode(errors="ignore")
            except subprocess.TimeoutExpired:
                continue
            if "OK" not in chk:
                continue
            mx_m = re.search(r"ABS_MT_POSITION_X[^\n]*\bmax\s+(\d+)", blk)
            my_m = re.search(r"ABS_MT_POSITION_Y[^\n]*\bmax\s+(\d+)", blk)
            mx = int(mx_m.group(1)) if mx_m else 32767
            my = int(my_m.group(1)) if my_m else 32767
            try:
                di = self.run("shell", "dumpsys", "input", timeout=6.0).stdout.decode(errors="ignore")
            except subprocess.TimeoutExpired:
                di = ""
            mo = re.search(r"SurfaceOrientation:\s*([0-3])", di) or re.search(r"Viewport:[^\n]*\borientation=([0-3])", di)
            try:
                dd_chk = self.run(
                    "shell",
                    f"sendevent -- {dev} 0 0 0 2>/dev/null && sendevent -- {dev} 3 57 -1 2>/dev/null && echo DD || echo NODD",
                    timeout=4.0,
                ).stdout.decode(errors="ignore")
                self.ev_prefix = f"sendevent -- {dev}" if "DD" in dd_chk else f"sendevent {dev}"
            except subprocess.TimeoutExpired:
                self.ev_prefix = f"sendevent {dev}"
            self.ev_dev = dev
            self.ev_max = (mx, my)
            self.ev_orient = int(mo.group(1)) if mo else 0
            return True
        return False

    def _ev_xy(self, x, y):
        """Map logical screen (x, y) to raw evdev coordinates inverting SurfaceOrientation."""
        u = max(0.0, min(1.0, float(x) / max(1, self.W)))
        v = max(0.0, min(1.0, float(y) / max(1, self.H)))
        mx, my = self.ev_max
        o = self.ev_orient
        if o == 1:
            return int(round((1.0 - v) * mx)), int(round(u * my))
        if o == 2:
            return int(round((1.0 - u) * mx)), int(round((1.0 - v) * my))
        if o == 3:
            return int(round(v * mx)), int(round((1.0 - u) * my))
        return int(round(u * mx)), int(round(v * my))

    def _reader(self):
        try:
            for line in self.sh.stdout:
                if line.strip() == "@":
                    self.acked += 1
        except Exception:
            pass

    @property
    def pending(self):
        p = self.sent - self.acked
        if p > 0:
            if self.pend_since == 0.0:
                self.pend_since = time.time()
            elif time.time() - self.pend_since > 2.0:       # lost ack -> treat as done, force clean re-press
                self.acked = self.sent
                self.pend_since = 0.0
                self._need_repress = True
                if self.sh is None or self.sh.poll() is not None:
                    self._open_shell()
                p = 0
        else:
            self.pend_since = 0.0
        return p

    def run(self, *a, timeout=10.0, **kw):
        return subprocess.run(self.base + list(a), capture_output=True, timeout=timeout, **_NOWIN, **kw)

    def size(self):
        img = self.screencap()
        if img is not None:
            self.W, self.H = int(img.shape[1]), int(img.shape[0])
            return self.W, self.H
        try:
            out = self.run("shell", "wm", "size", timeout=6.0).stdout.decode(errors="ignore")
        except subprocess.TimeoutExpired:
            out = ""
        toks = out.strip().split()
        if not toks or "x" not in toks[-1]:
            raise SystemExit("Could not read screen size from ADB — check device connection")
        w, h = toks[-1].split("x")
        self.W, self.H = int(w), int(h)
        return self.W, self.H

    def screencap(self):
        try:
            r_raw = self.run("exec-out", "screencap", timeout=6.0)
            out = r_raw.stdout
            if len(out) > 12:
                w, h, _ = struct.unpack("<III", out[:12])
                if len(out) >= w * h * 4 + 12 and 0 < w < 10000 and 0 < h < 10000:
                    a = np.frombuffer(out[-w * h * 4:], np.uint8).reshape(h, w, 4)
                    self._cap_fails = 0
                    return cv2.cvtColor(a, cv2.COLOR_RGBA2BGR)
        except subprocess.TimeoutExpired:
            pass
        try:
            r = self.run("exec-out", "screencap", "-p", timeout=6.0)        # PNG fallback
            if len(r.stdout) >= 100:
                img = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    self._cap_fails = 0
                    return img
        except subprocess.TimeoutExpired:
            pass

        self._cap_fails += 1
        if self._cap_fails >= 2:
            try:
                self.release()
            except Exception:
                pass
            if self.serial and ":" in self.serial:
                try:
                    subprocess.run([self.base[0], "connect", self.serial], capture_output=True, timeout=5, **_NOWIN)
                except Exception:
                    pass
        if self._cap_fails >= 6:
            try:
                self.unstick()
            except Exception:
                pass
            raise SystemExit("screen capture stalled repeatedly")
        return None

    def _w(self, cmd):
        for attempt in range(2):
            if self.sh is None or self.sh.poll() is not None:
                self._open_shell()
                self._need_repress = True
            try:
                self.sh.stdin.write(cmd + "; echo @\n")
                self.sh.stdin.flush()
                self.sent += 1
                self.last_send = time.time()
                return
            except (BrokenPipeError, ValueError, OSError):
                if attempt == 0:
                    self._open_shell()
                    self._need_repress = True
                    continue
                raise SystemExit("adb connection lost")

    def drain(self, timeout=2.0):
        t = time.time()
        while self.pending > 0 and time.time() - t < timeout:
            time.sleep(0.02)

    def tap(self, x, y):
        self.release()
        self.drain(1.0)
        self._w(f"input tap {int(x)} {int(y)}")
        time.sleep(0.35)
        self.drain(1.5)

    def hold(self, ax, ay, tx, ty, dur=0.6, urgent=False):
        """Hold the joystick: press at (ax,ay), drag to (tx,ty). Only sends a command when the direction changes, at most
        1 command per move_interval and only when the previous command has finished."""
        tgt = (int(tx), int(ty))
        if self._need_repress:
            self.release()
            self._need_repress = False
        if self.touch_mode == "motionevent":
            if self.pending >= 1:
                return
            if not self.down:
                self._w(f"input motionevent DOWN {int(ax)} {int(ay)}; input motionevent MOVE {tgt[0]} {tgt[1]}")
                self.down = True
                self.last = tgt
                self._hold_since = time.time()
                return
            if tgt == self.last or time.time() - self.last_send < (0.08 if urgent else self.move_interval):
                return
            self._w(f"input motionevent MOVE {tgt[0]} {tgt[1]}")
            self.last = tgt
        elif self.touch_mode == "evdev":
            if self.pending >= 1:
                return
            se = self.ev_prefix or f"sendevent {self.ev_dev}"
            if not self.down:
                tid = self._next_tid()
                rx0, ry0 = self._ev_xy(ax, ay)
                rx1, ry1 = self._ev_xy(tgt[0], tgt[1])
                self._w(
                    f"{se} 3 47 0; {se} 3 57 {tid}; {se} 3 53 {rx0}; {se} 3 54 {ry0}; "
                    f"{se} 1 330 1; {se} 0 0 0; "
                    f"{se} 3 53 {rx1}; {se} 3 54 {ry1}; {se} 0 0 0"
                )
                self.down = True
                self.last = tgt
                self._hold_since = time.time()
                return
            if tgt == self.last or time.time() - self.last_send < (0.08 if urgent else self.move_interval):
                return
            rx1, ry1 = self._ev_xy(tgt[0], tgt[1])
            self._w(f"{se} 3 47 0; {se} 3 53 {rx1}; {se} 3 54 {ry1}; {se} 0 0 0")
            self.last = tgt
        else:   # swipe: old Android, the joystick is lifted between commands
            now = time.time()
            if self.pending == 0 and now >= self.swipe_end - 0.05:
                d_eff = 0.30 if urgent else min(dur, 0.45)
                ms = max(80, int(d_eff * 1000))
                self._w(f"input swipe {int(ax)} {int(ay)} {tgt[0]} {tgt[1]} {ms}")
                self.swipe_end = now + d_eff

    def release(self):
        lx, ly = self.last if self.last else (int(self.W * 0.30), int(self.H * 0.80))
        if self.touch_mode == "motionevent" and self.down:
            self.drain(0.8)
            self._w(f"input motionevent UP {int(lx)} {int(ly)}")
            self.down = False
            self.last = None
            self._hold_since = 0.0
        elif self.touch_mode == "evdev" and self.down:
            self.drain(0.8)
            se = self.ev_prefix or f"sendevent {self.ev_dev}"
            self._w(f"{se} 3 47 0; {se} 3 57 -1; {se} 1 330 0; {se} 0 0 0")
            self.down = False
            self.last = None
            self._hold_since = 0.0

    def unstick(self):
        """Force-release any lingering evdev Slot 0 or Android motionevent touch state."""
        lx, ly = self.last if self.last else (int(self.W * 0.30), int(self.H * 0.80))
        parts = []
        if self.ev_dev:
            se = self.ev_prefix or f"sendevent {self.ev_dev}"
            parts.append(f"{se} 3 47 0; {se} 3 57 -1; {se} 1 330 0; {se} 0 0 0")
        else:
            parts.append(
                "if test -w /dev/input/event4; then "
                "(sendevent -- /dev/input/event4 3 47 0 2>/dev/null || sendevent /dev/input/event4 3 47 0); "
                "(sendevent -- /dev/input/event4 3 57 -1 2>/dev/null || sendevent /dev/input/event4 3 57 -1); "
                "(sendevent -- /dev/input/event4 1 330 0 2>/dev/null || sendevent /dev/input/event4 1 330 0); "
                "(sendevent -- /dev/input/event4 0 0 0 2>/dev/null || sendevent /dev/input/event4 0 0 0); fi"
            )
        if self.touch_mode == "motionevent":
            parts.append(f"input motionevent UP {int(lx)} {int(ly)}; input motionevent CANCEL {int(lx)} {int(ly)}")
        try:
            self.run("shell", "; ".join(parts), timeout=4.0)
        except Exception:
            pass
        self.down = False
        self.last = None
        self._hold_since = 0.0
        self._need_repress = False


def load_cfg(path):
    cfg = {"stick_anchor": [0.30, 0.80], "stick_radius": 0.10, "tick": 0.25, "move_interval": 0.30,
           "restart_tap": None, "far_timeout": 5.0, "tap_next_wave": False, "next_cooldown": 4.0, "next_loot_grace": 8.0,
           "menu_timeout": 10.0, "dialog_cooldown": 1.6, "style": "balanced", "loot_priority": "balanced",
           "quiz_enabled": True, "quiz_online": True, "quiz_online_mode": "auto", "quiz_api_key": "",
           "booster": "health",
           # bottom-right skill (Gale Volley): tap when visually charged, enemies near, from wave `skill_min_wave`
           "skill_enabled": True, "skill_btn": [0.137, 0.168],   # distance from right / bottom edge, as a fraction of screen WIDTH
           "skill_min_wave": 1, "start_wave": 1, "skill_min_enemies": 3, "skill_radius": 260,
           "skill_cooldown": 4.0,
           # low waves (< bold_below_wave) have weak enemies -> dare to pick up XP/items close to the swarm; 0 = off
           "bold_below_wave": 16}
    if os.path.exists(path):
        cfg.update(json.load(open(path)))
    return cfg


def cmd_analyze(args):
    img = cv2.imread(args.image)
    sc = analyze(img)
    out = os.path.join(WORK, "debug_out.png")
    cv2.imwrite(out, draw_debug(img, sc))
    s = classify_screen(img)
    print("enemy_pts", len(sc.enemies), "bullets", len(sc.bullets), "gems", len(sc.gems),
          "boss", sc.boss, "next_btn", sc.next_btn, "chest", sc.chest, "hud_ok", sc.hud_ok)
    print("dialogs: revive", s.revive, "giveup", s.giveup, "gold", s.gold, "leave", s.leave)
    print("saved", out)


def cmd_calibrate(args):
    adb = Adb(args.serial)
    img = adb.screencap()
    cv2.imwrite(os.path.join(WORK, "screen.png"), img)
    sc = analyze(img)
    cv2.imwrite(os.path.join(WORK, "debug_out.png"), draw_debug(img, sc))
    print("Resolution:", img.shape[1], "x", img.shape[0], "(720x1280 recommended)")
    print("Saved screen.png (original) and debug_out.png (detections).")
    print("Check: white circle = player, orange dot = enemy, purple = bullet, green = XP, red = boss, "
          "faint purple area = map edge, yellow box = chest.")


def cmd_snap(args):
    adb = Adb(args.serial)
    fn = os.path.join(WORK, time.strftime("snap_%H%M%S.png"))
    cv2.imwrite(fn, adb.screencap())
    print("saved", fn)


def cmd_quiz(args):
    tune_windows()
    cfg = load_cfg(args.config or os.path.join(HERE, "config.json"))
    adb = Adb(args.serial, args.touch, cfg["move_interval"])
    watch_only = bool(getattr(args, "watch", False))
    quiz = QuizSession(
        online=bool(cfg.get("quiz_online", True)),
        online_mode=str(cfg.get("quiz_online_mode", "auto")),
        api_key=str(cfg.get("quiz_api_key", "")),
        watch_only=watch_only,
    )
    hook = Hook(WORK, args.config or os.path.join(HERE, "config.json"))
    seen_quiz = False
    non_quiz_streak = 0
    wait_start = time.time()
    warned_wait = False
    if watch_only:
        print(
            f"[{time.strftime('%H:%M:%S')}] [QUIZ WATCH] Passive mistake-recorder ready "
            f"(mistakes={len(quiz.mistakes)}, db={len(quiz.db)}). Play the quiz normally — "
            f"mistakes & answers behind them are recorded automatically!"
        )
    else:
        print(f"[{time.strftime('%H:%M:%S')}] Quiz solver ready ({len(quiz.db)} entries in quiz_db.json, mistakes={len(quiz.mistakes)}). Scanning {args.serial or 'default device'}...")
    try:
        while True:
            if hook.stop_requested():
                print("Stop requested by app.")
                break
            img = adb.screencap()
            if img is None:
                time.sleep(0.35)
                continue
            now = time.time()
            ok_q, cys = is_quiz_screen(img)
            if ok_q:
                seen_quiz = True
                non_quiz_streak = 0
                quiz.step(adb, img, now, cys=cys)
            elif seen_quiz:
                non_quiz_streak += 1
                if non_quiz_streak >= 8:
                    res = quiz.ocr.scan(img)
                    scr_txt = " | ".join(ln["t"] for ln in res.get("lines", []) if ln.get("t"))
                    print(f"[{time.strftime('%H:%M:%S')}] [QUIZ COMPLETE] Screen: {scr_txt or '(no text)'}")
                    out_fn = os.path.join(WORK, "quiz_done_last.png")
                    cv2.imwrite(out_fn, img)
                    print(f"[{time.strftime('%H:%M:%S')}] Saved summary screenshot: {out_fn}")
                    if watch_only:
                        seen_quiz = False
                        non_quiz_streak = 0
                        print(f"[{time.strftime('%H:%M:%S')}] [QUIZ WATCH] Waiting for next quiz pack...")
                    else:
                        break
            else:
                if not watch_only:
                    if not warned_wait and now - wait_start > 15.0:
                        print(f"[{time.strftime('%H:%M:%S')}] Waiting for RANDOM DIVINATION quiz screen...")
                        warned_wait = True
                    if now - wait_start > 20.0:
                        print(f"[{time.strftime('%H:%M:%S')}] No quiz screen detected within 20s; exiting.")
                        break
            time.sleep(0.35)
    except KeyboardInterrupt:
        pass
    finally:
        quiz.close()
        try:
            adb.release()
        except BaseException:
            pass
        try:
            adb.unstick()
        except BaseException:
            pass
        print(
            f"[{time.strftime('%H:%M:%S')}] Quiz finished: answered={quiz.answered}, "
            f"correct={quiz.correct}, newly_learned={quiz.learned_count}, "
            f"mistakes_recorded={quiz.mistakes_recorded}, mastered={quiz.mastered_count}, db_total={len(quiz.db)}"
        )


class Stat:
    def __init__(self):
        self.t0 = time.time()
        self.run_t0 = time.time()
        self.runs = 0
        self.nexts = 0           # wave advances in the current run
        self.next_armed = False
        self.next_seen_n = 0
        self.next_gone_n = 0
        self.last_wave_adv = time.time()
        self.last_pick_wave_ts = -99.0
        self.last_giveup = -99.0
        self.last_dialog = 0.0
        self.unknown_saved = 0
        self.last_skill = -999.0
        self.skills = 0

    def reset_wave_state(self, now=None):
        self.nexts = 0
        self.next_armed = False
        self.next_seen_n = 0
        self.next_gone_n = 0
        self.last_wave_adv = time.time() if now is None else now
        self.last_pick_wave_ts = -99.0


def handle_screen(adb, scr, W, H, st, cfg, now, obs=None, img=None):
    """Death / leave / menu dialogs. Returns True if handled (or waiting for cooldown)."""
    if now - st.last_dialog < cfg["dialog_cooldown"]:
        return True
    k = scr.scale

    def tap(p, what):
        adb.tap(p[0] * k, p[1] * k)
        st.last_dialog = time.time()
        print(f"[{time.strftime('%H:%M:%S')}] tap {what}")

    if scr.pick is not None:                        # screen to pick 1 of 4 cards after wave 10/20/...
        tap(scr.pick, f"card {scr.pick_name.upper()} ({scr.n_cards} cards)")
        if now - st.last_pick_wave_ts > 20.0:
            st.nexts += 1
            st.next_armed = False
            st.next_seen_n = 0
            st.next_gone_n = 0
            st.last_wave_adv = now
            st.last_pick_wave_ts = now
        return True
    if scr.revive is not None:                      # "YOU FELL" dialog: do NOT tap watch-ad
        if scr.giveup is not None:
            if obs is not None:
                smsg = obs.study_round(reason="death", img=img)
                if smsg:
                    print(smsg)
            tap(scr.giveup, "GIVE UP")
            st.last_giveup = time.time()
            st.runs += 1
            waves_done = st.nexts
            print(f"    run #{st.runs} ended after {int(time.time() - st.run_t0)}s, waves cleared: {waves_done}")
            st.reset_wave_state(now)
            st.last_skill = -999.0
        return True
    if scr.leave is not None:
        tap(scr.leave, "LEAVE")
        return True
    if scr.gold is not None:                        # BEGIN AT WAVE 1 / large gold button
        if obs is not None:
            obs.start_round(time.time())
        tap(scr.gold, "gold button (BEGIN / continue)")
        st.run_t0 = time.time()
        st.reset_wave_state(now)
        st.last_skill = -999.0
        return True
    if scr.giveup is not None and now - st.last_giveup < 40:    # dialog after GIVE UP (brown button)
        tap(scr.giveup, "brown button after GIVE UP (LEAVE?)")
        return True
    return False


def cmd_run(args):
    tune_windows()
    cfg = load_cfg(args.config or os.path.join(HERE, "config.json"))
    adb = Adb(args.serial, args.touch, cfg["move_interval"])
    W, H = adb.size()
    print(f"Device {W}x{H}, touch={adb.touch_mode}. Starting in 3 seconds (Ctrl+C to stop, do NOT click in this window)...")
    if W != 720:
        print("  (hint: set MuMu to 720x1280 for the lightest load)")
    time.sleep(3)
    base_cfg = make_cfg(cfg.get("style", "balanced"))
    base_cfg.loot_priority = cfg.get("loot_priority", "balanced")
    pl = Planner(make_cfg(cfg.get("style", "balanced")))
    pl.cfg.loot_priority = cfg.get("loot_priority", "balanced")
    print(f"Play style: {cfg.get('style', 'balanced')} | Loot: {pl.cfg.loot_priority} (safe / balanced / greedy in config.json)")
    st = Stat()
    ax, ay = cfg["stick_anchor"][0] * W, cfg["stick_anchor"][1] * H
    rad = cfg["stick_radius"] * W
    last_next, far_since, next_seen_since = 0.0, None, None
    no_hud_since = None
    still = 0
    cam, mem, bad_cam = CamTracker(), PickupMemory(), 0
    cmem = ChestMemory()
    mb = MapBounds()
    bf = BulletFilter()
    om = ObstacleMemory()
    obs = RoundObserver(WORK, style=cfg.get("style", "balanced"))
    obs.start_round(time.time())
    quiz = QuizSession(
        online=bool(cfg.get("quiz_online", True)),
        online_mode=str(cfg.get("quiz_online_mode", "auto")),
        api_key=str(cfg.get("quiz_api_key", "")),
    )
    prev_collected = 0
    last_adapt_wave = None
    last_img, last_sc = None, None
    last_v = None
    mh = collections.deque()
    last_stuck = 0.0
    esc_v, esc_until = None, 0.0
    no_hud_streak = 0
    last_repress = 0.0
    no_cam_hits = 0
    def _prefer_tuple(b):
        return ("damage", "critdmg", "crit", "health") if b == "damage" else (b,)
    _is_aggr = str(cfg.get("style", "")).strip().lower() in ("aggresive", "aggressive")
    prefer = _prefer_tuple(cfg.get("booster", "health"))      # health | damage | crit | critdmg
    print(f"Card pick after wave 10/20/30: {prefer[0]}")
    nohud_sleep = 1.0
    last_log = 0.0
    reset_strip()
    hook = Hook(WORK, args.config or os.path.join(HERE, "config.json"))
    try:
        while True:
            if hook.stop_requested():
                print("Stop requested by app.")
                break
            t0 = time.time()
            img = adb.screencap()
            if img is None:
                time.sleep(0.25)
                continue
            last_img = img
            now = time.time()
            hook.frame(st, cfg, now)
            ch = hook.reload_cfg(cfg)
            if "style" in ch:
                base_cfg = make_cfg(cfg.get("style", "balanced"))
                base_cfg.loot_priority = cfg.get("loot_priority", "balanced")
                pl = Planner(make_cfg(cfg.get("style", "balanced")))
                pl.cfg.loot_priority = cfg.get("loot_priority", "balanced")
                _is_aggr = str(cfg.get("style", "")).strip().lower() in ("aggresive", "aggressive")
                last_adapt_wave = None
                print("New play style:", cfg.get("style"))
            if "loot_priority" in ch:
                base_cfg.loot_priority = cfg.get("loot_priority", "balanced")
                pl.cfg.loot_priority = base_cfg.loot_priority
                print("New loot priority:", pl.cfg.loot_priority)
            if "booster" in ch:
                prefer = _prefer_tuple(cfg.get("booster", "health"))
                print("New card pick:", prefer[0])

            # --- Random Divination quiz (handle before classify_screen so NEXT QUESTION gold pill is never misclicked) ---
            if cfg.get("quiz_enabled", True):
                ok_q, cys = is_quiz_screen(img)
                if ok_q:
                    hook.state, hook.mode = "quiz", "divination"
                    hook.live(img)
                    adb.release()
                    no_hud_since = None
                    no_hud_streak = 0
                    no_cam_hits = 0
                    cam.update(None); mem.reset(); cmem.reset(); mb.reset(); om.reset(); pl.reset_run()
                    prev_collected = 0
                    last_adapt_wave = None
                    quiz.step(adb, img, now, cys=cys)
                    time.sleep(0.35)
                    continue

            # --- death / leave / menu dialogs (check first, since the HUD is still faintly visible behind) ---
            scr = classify_screen(img, prefer=prefer)
            if scr.gold is not None and now - quiz.last_seen_quiz_ts < 25.0:
                if not quiz.is_safe_post_quiz_gold(img):
                    hook.state, hook.mode = "quiz", "divination summary (coin guard)"
                    hook.live(img)
                    adb.release()
                    quiz.last_seen_quiz_ts = now
                    no_hud_streak = 0
                    if now - quiz.last_next_ts > 5.0:
                        print(f"[{time.strftime('%H:%M:%S')}] [QUIZ] Divination finished — waiting on summary screen to protect coins")
                        quiz.last_next_ts = now
                    time.sleep(1.5)
                    continue
            if scr.any:
                hook.state, hook.mode = "menu", "dialog/menu"
                hook.live(img)
                adb.release()
                no_hud_since = None
                no_hud_streak = 0
                no_cam_hits = 0
                cam.update(None); mem.reset(); cmem.reset(); mb.reset(); om.reset(); pl.reset_run()
                prev_collected = 0
                last_adapt_wave = None
                if not handle_screen(adb, scr, W, H, st, cfg, now, obs=obs, img=img):
                    time.sleep(0.5)
                time.sleep(0.4)
                continue

            sc = analyze(img)
            last_sc = sc
            hook.live(img, sc)
            if not sc.hud_ok:
                no_hud_streak += 1
                if no_hud_streak < 3:
                    time.sleep(0.18)
                    continue
                hook.state, hook.mode = "menu", "no HUD"
                no_hud_since = no_hud_since or now
                adb.release()
                no_cam_hits = 0
                cam.update(None); mem.reset(); cmem.reset(); mb.reset(); om.reset(); pl.reset_run()
                prev_collected = 0
                if now - no_hud_since > cfg["menu_timeout"]:
                    if st.unknown_saved < 6:
                        fn = os.path.join(WORK, f"unknown_{int(now)}.png")
                        cv2.imwrite(fn, img)
                        st.unknown_saved += 1
                        print("No game HUD and no dialog recognized. Saved", fn, "(send this image to the dev)")
                    if cfg["restart_tap"]:
                        adb.tap(cfg["restart_tap"][0] * W, cfg["restart_tap"][1] * H)
                    no_hud_since = now
                time.sleep(nohud_sleep)
                nohud_sleep = min(3.0, nohud_sleep + 0.5)   # unknown screen: capture less and less often to go easy on the machine
                continue
            no_hud_streak = 0
            no_hud_since = None
            nohud_sleep = 1.0

            # --- camera + remember dropped XP/items/hearts (even those that drifted off screen) ---
            cam.update(sc.track_gray)
            is_moving = adb.down or (adb.touch_mode == "swipe" and now < adb.swipe_end)
            if is_moving and not cam.ok:
                bad_cam += 1
                no_cam_hits += 1
                if no_cam_hits >= 4 and now - last_repress > 2.5:
                    adb.release()
                    no_cam_hits = 0
                    last_repress = now
                if bad_cam >= 8:                 # camera tracking failed for too long -> remembered positions are no longer reliable
                    mem.reset()
                    prev_collected = 0
                    cmem.reset(); mb.reset(); om.reset(); pl.reset_run()
                    bad_cam = 0
            elif cam.ok:
                bad_cam = 0
                no_cam_hits = 0
            else:
                no_cam_hits = 0
            hearts = getattr(sc, "hearts", np.zeros((0, 2)))
            vis_parts = [arr_ for arr_ in (sc.gems, sc.items, hearts) if len(arr_)]
            vis = np.vstack(vis_parts) if vis_parts else np.zeros((0, 2))
            kinds = ["xp"] * len(sc.gems) + ["gold"] * len(sc.items) + ["heart"] * len(hearts)
            mem.update(vis, cam.C, sc.player, sc.size, now, kinds=kinds)
            d_coll = max(0, mem.collected - prev_collected)
            prev_collected = mem.collected
            sc.cam = cam.C.copy()
            sc.gems_mem, sc.gems_kinds = mem.screen_items(cam.C)
            sc.gems_vis = mem.seen_mask(now)
            cmem.update([(sc.chest, sc.chest_src)] if sc.chest is not None else [], cam.C, sc.player, sc.size, now)
            sc.chest_mem = cmem.screen_positions(cam.C)
            if cam.ok or not is_moving:
                mb.update(sc.void, cam.C, sc.size, now)
            sc.bounds = mb.screen(cam.C)
            bf.filter(sc, cam.C, cam.ok, now)
            sc.obstacles = om.screen_positions(cam.C, now)

            # --- Next Wave: Aggressive mode actively taps Continue +N after brief loot sweep ---
            go_far = False
            eff_tap_next = bool(cfg.get("tap_next_wave", False)) or _is_aggr
            if eff_tap_next:
                if sc.next_btn and now - last_next > cfg["next_cooldown"]:
                    next_seen_since = next_seen_since or now
                    sweep_nearby = False
                    is_lf = (pl.cfg.loot_priority == "loot_first")
                    grace = 3.5 if _is_aggr else (max(cfg["next_loot_grace"], 12.0) if is_lf else cfg["next_loot_grace"])
                    sweep_r = 380.0 if is_lf else 260.0
                    max_gd = 0.9 if is_lf else 0.8
                    if (now - next_seen_since < grace
                            and (sc.hp_frac is None or sc.hp_frac >= pl.cfg.hp_bold_min)
                            and len(vis)):
                        dists_v = np.linalg.norm(vis - sc.player, axis=1)
                        near_v = vis[dists_v < sweep_r]
                        if len(near_v):
                            min_gd = float(pl.danger_at(sc, near_v, sc.enemies).min())
                            min_ed = float(np.linalg.norm(sc.enemies - sc.player, axis=1).min()) if len(sc.enemies) else 1e9
                            if (len(sc.enemies) < 10 or min_ed > 110.0) and min_gd < max_gd:
                                sweep_nearby = True
                    if sweep_nearby:
                        far_since = None
                    else:
                        far_since = far_since or now
                        P = sc.player
                        cl = Planner.cluster_focal(sc.enemies, P) if len(sc.enemies) >= 3 else None
                        far_enough = cl is None or np.linalg.norm(cl - P) >= pl.cfg.R_far * 0.9
                        far_lim = 3.0 if _is_aggr else cfg["far_timeout"]
                        if far_enough or now - far_since > far_lim:
                            adb.tap(sc.next_btn[0] * sc.scale, sc.next_btn[1] * sc.scale)
                            st.nexts += 1
                            print(f"[{time.strftime('%H:%M:%S')}] tap Next Wave (#{st.nexts})")
                            last_next, far_since, next_seen_since = now, None, None
                            continue
                        go_far = True
                else:
                    far_since = None
                    next_seen_since = None
            else:
                far_since = None
                next_seen_since = None
                if sc.next_btn is not None:
                    st.next_seen_n += 1
                    st.next_gone_n = 0
                    if st.next_seen_n >= 3:
                        st.next_armed = True
                else:
                    st.next_seen_n = 0
                    if st.next_armed:
                        st.next_gone_n += 1
                        if st.next_gone_n >= 3 and now - st.last_wave_adv > 8.0:
                            st.nexts += 1
                            st.next_armed = False
                            st.next_gone_n = 0
                            st.last_wave_adv = now
                            print(f"[{time.strftime('%H:%M:%S')}] wave -> {int(cfg['start_wave']) + st.nexts} (auto-continued)")

            wave = int(cfg["start_wave"]) + st.nexts
            if wave != last_adapt_wave:
                last_adapt_wave = wave
                amsg = obs.apply_to_planner(pl, base_cfg, wave, cfg.get("style", "balanced"))
                if amsg:
                    print(amsg)

            # --- stuck: pushing the joystick for ~1s but the background barely moves (rock, crystal, corner, blocked by enemies) ---
            if is_moving and cam.ok and last_v is not None:
                mh.append((now, float(np.hypot(*cam.shift))))
            else:
                mh.clear()
            while mh and now - mh[0][0] > 1.2:
                mh.popleft()
            if (len(mh) >= 4 and mh[-1][0] - mh[0][0] >= 0.85 and sum(s_ for _, s_ in mh) < 5.0
                    and now - last_stuck > 1.5):
                last_stuck = now
                mh.clear()
                adb.release()
                last_repress = now
                om.add(sc.player + last_v * 30.0, cam.C, now)      # remember the spot we just hit as an obstacle
                sc.obstacles = om.screen_positions(cam.C, now)
                side = np.array([-last_v[1], last_v[0]])
                dg_ = pl.danger_at(sc, np.array([sc.player + side * 55.0, sc.player - side * 55.0]), sc.enemies)
                esc_v = side if dg_[0] <= dg_[1] else -side          # slide sideways toward the less dangerous side
                esc_until = now + 0.9
                pl.prev = None
                pl.flip(now)
                print(f"[{time.strftime('%H:%M:%S')}] STUCK -> remembering obstacle, sliding sideways")

            # --- bottom-right skill (Gale Volley / Rewrite Fate): tap when visually ready + enemies/boss near + off cooldown ---
            sk_cd = min(cfg["skill_cooldown"], 2.5) if _is_aggr else cfg["skill_cooldown"]
            sk_min_e = min(cfg["skill_min_enemies"], 2) if _is_aggr else cfg["skill_min_enemies"]
            if cfg["skill_enabled"] and now - st.last_skill >= sk_cd and wave >= cfg["skill_min_wave"]:
                d = sc.mm_dots
                near = int((np.hypot(d[:, 0] - sc.player[0], d[:, 1] - sc.player[1]) <= cfg["skill_radius"]).sum()) if len(d) else 0
                low_hp_trig = (sc.hp_frac is not None and sc.hp_frac < (0.75 if _is_aggr else 0.65) and near >= (1 if _is_aggr else 2))
                if sc.skill_ready and (near >= sk_min_e or sc.boss is not None or low_hp_trig):
                    if getattr(sc, "skill_pos", None) is not None:
                        adb.tap(sc.skill_pos[0] * sc.scale, sc.skill_pos[1] * sc.scale)
                    else:
                        adb.tap(W - cfg["skill_btn"][0] * W, H - cfg["skill_btn"][1] * W)
                    st.last_skill = time.time()
                    st.skills += 1
                    chg = int(round((sc.skill_charge or 0.0) * 100))
                    print(f"[{time.strftime('%H:%M:%S')}] tap GALE VOLLEY (#{st.skills}) wave~{wave}, near={near}, charge={chg}%")
                    lmsg = obs.observe(img, sc, pl, wave, now, skill_cast=True, collected_delta=d_coll, mode=hook.mode)
                    if lmsg:
                        print(lmsg)
                    continue

            hook.state = "game"
            bold_cap = (max(cfg["bold_below_wave"], 20) if _is_aggr
                        else (cfg["bold_below_wave"] if cfg.get("style") == "greedy"
                              else min(cfg["bold_below_wave"], obs.bold_cap_wave(cfg["bold_below_wave"]))))
            pl.bold = cfg["bold_below_wave"] > 0 and wave < bold_cap
            v, mode = pl.plan(sc, now, go_far=go_far)
            if pl.loot_giveup_pos is not None:
                mem.blacklist_near(pl.loot_giveup_pos, cam.C, now)
            if pl.chest_giveup_pos is not None:
                cmem.blacklist_near(pl.chest_giveup_pos, cam.C, now)
                print(f"[{time.strftime('%H:%M:%S')}] giving up chest (chased over {pl.cfg.chest_giveup:.0f}s without reaching it)")
            if v is not None and now < esc_until and not pl.urgent:
                v = esc_v                                   # sliding out of the stuck spot
                mode += "!slide"
            hook.mode = mode
            lmsg = obs.observe(img, sc, pl, wave, now, skill_cast=False, collected_delta=d_coll, mode=mode)
            if lmsg:
                print(lmsg)
            last_v = None if v is None else np.asarray(v, float)
            if v is None:
                adb.release()
            else:
                close_loot = (pl.loot_dist is not None and pl.loot_dist < 32.0 and not pl.panic and not pl.urgent and len(sc.enemies) < 15)
                fine_loot = (pl.loot_dist is not None and pl.loot_dist < 48.0 and not pl.panic)
                rad_eff = rad * max(0.45, pl.loot_dist / 32.0) if close_loot else rad
                adb.hold(ax, ay, ax + v[0] * rad_eff, ay + v[1] * rad_eff, urgent=pl.urgent or fine_loot)
            if now - last_log > 6:
                sk_s = "RDY" if sc.skill_ready else (f"{int(round(sc.skill_charge * 100))}%" if sc.skill_charge is not None else "-")
                print(f"[{time.strftime('%H:%M:%S')}] {mode:18s} enemies={len(sc.enemies):3d} bullets={len(sc.bullets)} "
                      f"items={len(sc.gems) + len(sc.items) + len(hearts)}/{pl.gem_n} sk={sk_s} "
                      f"chests={len(sc.chest_mem) if sc.chest_mem is not None else 0}{'*' if sc.chest is not None else ''} boss={'Y' if sc.boss is not None else '-'} "
                      f"pending={adb.pending}")
                last_log = now
            time.sleep(max(0.0, cfg["tick"] * (0.5 if pl.urgent else 1.0) - (time.time() - t0)))
    except KeyboardInterrupt:
        pass
    finally:
        try:
            smsg = obs.study_round(reason="stop", img=last_img, sc=last_sc)
            if smsg:
                print(smsg)
        except Exception:
            pass
        try:
            quiz.close()
        except Exception:
            pass
        try:
            adb.release()
        except BaseException:
            pass
        try:
            adb.unstick()
        except BaseException:
            pass
        print(f"Stopped. {st.runs} runs in {int((time.time() - st.t0) / 60)} minutes.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "calibrate", "analyze", "snap", "quiz"])
    ap.add_argument("image", nargs="?")
    ap.add_argument("-s", "--serial", help="adb device serial (e.g. 127.0.0.1:16384)")
    ap.add_argument("--touch", choices=["motionevent", "swipe"], default="motionevent")
    ap.add_argument("--config", help="separate config file for this window (default config.json)")
    ap.add_argument("--workdir", help="separate folder for debug/unknown/snap images")
    ap.add_argument("--name", help="label placed before each log line")
    ap.add_argument("--threads", type=int, help="OpenCV thread count (multi-window: 1)")
    ap.add_argument("--watch", action="store_true", help="watch quiz passively and record mistakes without tapping")
    a = ap.parse_args()
    setup_instance(a)
    {"run": cmd_run, "calibrate": cmd_calibrate, "analyze": cmd_analyze, "snap": cmd_snap, "quiz": cmd_quiz}[a.cmd](a)
