"""Run several MuMu windows / accounts at once: one separate bot process per window.

    python run_multi.py                 # reads multi.json
    python run_multi.py -c multi.json --dry     # only print the commands that would run

Each instance has its own instances/<name>/ folder containing its config.json (the base config.json + the overriding "config" section),
debug/unknown images and bot.log. If a bot crashes it is restarted automatically (at most 5 times / 10 minutes).
"""
import argparse, collections, json, os, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))


def quickedit_off():
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, (mode.value | 0x80) & ~0x40)
    except Exception:
        pass


class Inst:
    def __init__(self, spec, opts):
        self.name = spec["name"]
        self.serial = spec["serial"]
        self.dir = os.path.join(HERE, "instances", self.name)
        os.makedirs(self.dir, exist_ok=True)
        base = json.load(open(os.path.join(HERE, opts.get("base_config", "config.json")), encoding="utf-8"))
        base.update(spec.get("config", {}))
        self.cfg_path = os.path.join(self.dir, "config.json")
        json.dump(base, open(self.cfg_path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        self.cmd = [sys.executable, "-u", os.path.join(HERE, "bot.py"), "run", "-s", self.serial,
                    "--config", self.cfg_path, "--workdir", self.dir, "--threads", str(opts.get("threads", 1))]
        self.proc = None
        self.starts = collections.deque()
        self.dead = False
        self.log = open(os.path.join(self.dir, "bot.log"), "a", encoding="utf-8", buffering=1)

    def emit(self, line):
        out = f"[{self.name}] {line}"
        print(out, flush=True)
        self.log.write(out + "\n")

    def start(self):
        if ":" in self.serial:
            try:
                subprocess.run(["adb", "connect", self.serial], capture_output=True, timeout=20)
            except (FileNotFoundError, subprocess.TimeoutExpired) as e:
                self.emit(f"!! adb connect failed ({e.__class__.__name__}): check that adb is in PATH")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        self.proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", env=env, cwd=HERE)
        self.starts.append(time.time())
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
        self.emit(f"== starting bot: {self.serial} ==")

    def _pump(self, p):
        for line in p.stdout:
            self.emit(line.rstrip())

    def check(self):
        """Called periodically: restart the bot if it crashed, give up after too many restarts."""
        if self.dead or self.proc is None or self.proc.poll() is None:
            return
        code = self.proc.returncode
        while self.starts and time.time() - self.starts[0] > 600:
            self.starts.popleft()
        if len(self.starts) >= 5:
            self.emit(f"== crashed {len(self.starts)} times in 10 minutes (code {code}) -> stopping this instance, see bot.log ==")
            self.dead = True
            return
        self.emit(f"== bot stopped (code {code}), restarting in 8s ==")
        time.sleep(8)
        self.start()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-c", "--config", default=os.path.join(HERE, "multi.json"))
    ap.add_argument("--dry", action="store_true", help="only print the commands, do not run")
    a = ap.parse_args()
    spec = json.load(open(a.config, encoding="utf-8"))
    insts = [Inst(s, spec) for s in spec["instances"]]
    if a.dry:
        for i in insts:
            print(i.name, "->", " ".join(i.cmd))
        return
    quickedit_off()
    stagger = spec.get("stagger", 5)
    try:
        for i in insts:
            i.start()
            time.sleep(stagger)           # stagger starts so they do not all hog the CPU at startup
        while True:
            time.sleep(2)
            for i in insts:
                i.check()
            if all(i.dead for i in insts):
                break
    except KeyboardInterrupt:
        pass
    finally:
        for i in insts:
            i.stop()
        print("All stopped.")


if __name__ == "__main__":
    main()
