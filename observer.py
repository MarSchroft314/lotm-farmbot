"""Per-round combat recorder, attack analyzer, and adaptive learner for LOTM Farm Bot.

Records per-second telemetry + annotated hit/new-attack keyframes under `<workdir>/rounds/`,
classifies monster/boss attacks and HP loss causes, studies every completed round, and persists
wave-level adaptation offsets in `<workdir>/learned_profile.json`.
"""
import json
import os
import shutil
import time
import cv2
import numpy as np
from vision import draw_debug


_OFFSET_CAPS = {
    "R_horde_add": 40.0,
    "w_contact_add": 1.5,
    "gem_safe_add": 35.0,
    "w_line_add": 2.0,
    "w_bullet_add": 2.0,
    "urgent_dist_add": 70.0,
    "R_boss_add": 45.0,
    "zone_margin_add": 0.35,
}


def _atomic_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _new_wave_stats():
    return {
        "frames": 0,
        "melee_hits": 0,
        "ranged_hits": 0,
        "fireball_hits": 0,
        "boss_hits": 0,
        "bold_hits": 0,
        "peak_enemies": 0,
        "peak_bullets": 0,
        "max_bullet_speed": 0.0,
        "fireballs_seen": 0,
        "boss_seen": False,
        "zones_seen": False,
        "dash_seen": False,
        "gems_seen": 0,
        "coins_seen": 0,
        "hearts_seen": 0,
        "loot_collected": 0,
        "skills_cast": 0,
        "adapted": {},
    }


class RoundObserver:
    """Observes active combat rounds, saves keyframes/telemetry, and learns wave adaptations."""

    def __init__(self, work_dir, style="balanced", max_rounds=10, max_frames=25):
        self.work_dir = os.path.abspath(work_dir)
        self.style = style
        self.max_rounds = max_rounds
        self.max_frames = max_frames
        self.profile_path = os.path.join(self.work_dir, "learned_profile.json")
        self.rounds_root = os.path.join(self.work_dir, "rounds")
        self.profile = self._load_profile()
        self.round_dir = None
        self.frames_dir = None
        self.tl_path = None
        self.round_t0 = 0.0
        self.waves = {}
        self.prev_hp = None
        self.last_hit_t = -99.0
        self.last_tl_t = 0.0
        self.saved_frames = 0
        self.discovered = set()
        self.last_wave = None
        self.prev_bullets = np.zeros((0, 2))
        self.prev_bullet_t = None
        self._studied = True
        self._hits = []

    def _load_profile(self):
        default = {
            "rounds_studied": 0,
            "style": self.style,
            "bold_cap_wave": 16,
            "waves": {},
            "global": {},
            "history": [],
        }
        try:
            with open(self.profile_path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                default.update(d)
        except (OSError, ValueError):
            pass
        return default

    def _prune_rounds(self):
        if not os.path.isdir(self.rounds_root):
            return
        dirs = sorted(
            [
                os.path.join(self.rounds_root, name)
                for name in os.listdir(self.rounds_root)
                if name.startswith("round_") and os.path.isdir(os.path.join(self.rounds_root, name))
            ]
        )
        while len(dirs) > self.max_rounds:
            victim = dirs.pop(0)
            shutil.rmtree(victim, ignore_errors=True)

    def start_round(self, now=None):
        """Initialize a fresh round recording folder and reset transient tracking."""
        now = time.time() if now is None else float(now)
        os.makedirs(self.rounds_root, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
        rdir = os.path.join(self.rounds_root, f"round_{stamp}")
        idx = 2
        while os.path.exists(rdir):
            rdir = os.path.join(self.rounds_root, f"round_{stamp}_{idx}")
            idx += 1
        self.round_dir = rdir
        self.frames_dir = os.path.join(rdir, "frames")
        self.tl_path = os.path.join(rdir, "timeline.jsonl")
        os.makedirs(self.frames_dir, exist_ok=True)
        self._prune_rounds()

        self.round_t0 = now
        self.waves = {}
        self.prev_hp = None
        self.last_hit_t = -99.0
        self.last_tl_t = 0.0
        self.saved_frames = 0
        self.discovered = set()
        self.last_wave = None
        self.prev_bullets = np.zeros((0, 2))
        self.prev_bullet_t = None
        self._studied = False
        self._hits = []

    def bold_cap_wave(self, default_cap=16):
        return int(min(default_cap, self.profile.get("bold_cap_wave", default_cap)))

    def _wave_bucket(self, wave):
        k = str(int(wave))
        if k not in self.waves:
            self.waves[k] = _new_wave_stats()
        return self.waves[k]

    def _save_keyframe(self, img, sc, filename, banner=None):
        if img is None or self.frames_dir is None or self.saved_frames >= self.max_frames:
            return
        try:
            vis = draw_debug(img, sc) if sc is not None else img.copy()
            if banner:
                cv2.rectangle(vis, (0, 0), (vis.shape[1], 24), (20, 20, 140), -1)
                cv2.putText(vis, banner[:54], (6, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (255, 255, 255), 1)
            cv2.imwrite(os.path.join(self.frames_dir, filename), vis)
            self.saved_frames += 1
        except Exception:
            pass

    def _classify_hit(self, sc, pl):
        P = sc.player
        boss_pos = sc.boss if sc.boss is not None else getattr(pl, "_boss", None)
        boss_dist = float(np.linalg.norm(boss_pos - P)) if boss_pos is not None else 1e9
        nb = float(np.linalg.norm(sc.bullets - P, axis=1).min()) if len(sc.bullets) else 1e9
        ne = float(np.linalg.norm(sc.enemies - P, axis=1).min()) if len(sc.enemies) else 1e9
        if getattr(pl, "zones", None) or getattr(pl, "dash", None) is not None or (boss_pos is not None and boss_dist < 95.0):
            return "boss_aoe", min(boss_dist, nb, ne)
        if getattr(sc, "n_fire", 0) > 0 and nb < 65.0:
            return "fireball", nb
        if len(sc.bullets) and nb < 65.0:
            return "ranged_dart", nb
        return "melee_swarm", ne

    @staticmethod
    def _bump(off, key, delta):
        cap = _OFFSET_CAPS[key]
        off[key] = round(min(cap, float(off.get(key, 0.0)) + delta), 4)

    def _apply_hit_learning(self, wave, cause, count=1, bold_used=False, reason=""):
        wmap = self.profile.setdefault("waves", {})
        wk = str(int(wave))
        off = wmap.setdefault(wk, {})
        if cause == "melee_swarm":
            self._bump(off, "R_horde_add", min(8.0 * count, 16.0))
            self._bump(off, "w_contact_add", min(0.3 * count, 0.6))
            self._bump(off, "gem_safe_add", min(8.0 * count, 16.0))
            if reason == "death" and bold_used and self.style != "greedy":
                self.profile["bold_cap_wave"] = max(6, int(self.profile.get("bold_cap_wave", 16)) - 1)
        elif cause in ("ranged_dart", "fireball"):
            self._bump(off, "w_line_add", min(0.4 * count, 0.8))
            self._bump(off, "w_bullet_add", min(0.4 * count, 0.8))
            self._bump(off, "urgent_dist_add", min(15.0 * count, 30.0))
        elif cause == "boss_aoe":
            self._bump(off, "R_boss_add", min(10.0 * count, 20.0))
            self._bump(off, "zone_margin_add", min(0.08 * count, 0.16))
        return off

    def _recompute_global(self):
        wmap = self.profile.get("waves", {})
        if not wmap:
            self.profile["global"] = {}
            return
        g = {}
        for k, cap in _OFFSET_CAPS.items():
            vals = [float(w.get(k, 0.0)) for w in wmap.values() if float(w.get(k, 0.0)) > 0]
            if len(vals) >= 2:
                avg = sum(vals) / len(vals)
                g[k] = round(min(cap * 0.35, 0.5 * avg), 4)
        self.profile["global"] = g

    def observe(self, img, sc, pl, wave, now, skill_cast=False, collected_delta=0, mode=""):
        """Observe one gameplay frame, detect damage causes & attacks, log telemetry, and micro-adapt."""
        if self.round_dir is None:
            self.start_round(now)
        self._studied = False
        self.last_wave = int(wave)
        w = self._wave_bucket(wave)
        w["frames"] += 1
        w["peak_enemies"] = max(w["peak_enemies"], len(sc.enemies))
        w["peak_bullets"] = max(w["peak_bullets"], len(sc.bullets))

        if len(sc.bullets):
            cur_b = np.asarray(sc.bullets, float).reshape(-1, 2)
            if self.prev_bullet_t is not None and len(self.prev_bullets):
                dt = now - self.prev_bullet_t
                if 0.05 <= dt <= 1.0:
                    dmat = np.hypot(cur_b[:, None, 0] - self.prev_bullets[None, :, 0],
                                    cur_b[:, None, 1] - self.prev_bullets[None, :, 1])
                    min_d = dmat.min(axis=1)
                    valid = min_d[(min_d > 5.0) & (min_d < 140.0)]
                    if len(valid):
                        w["max_bullet_speed"] = max(w["max_bullet_speed"], round(float(valid.max() / dt), 1))
            self.prev_bullets = cur_b
            self.prev_bullet_t = now
        else:
            self.prev_bullets = np.zeros((0, 2))
            self.prev_bullet_t = now

        n_fire = int(getattr(sc, "n_fire", 0))
        if n_fire > 0:
            w["fireballs_seen"] += n_fire
        if sc.boss is not None or getattr(pl, "_boss", None) is not None:
            w["boss_seen"] = True
        if getattr(pl, "zones", None):
            w["zones_seen"] = True
        if getattr(pl, "dash", None) is not None:
            w["dash_seen"] = True
        w["gems_seen"] += len(sc.gems)
        w["coins_seen"] += len(sc.items)
        w["hearts_seen"] += len(getattr(sc, "hearts", ()))
        w["loot_collected"] += max(0, int(collected_delta))
        if skill_cast:
            w["skills_cast"] += 1

        # First-seen attack keyframes per wave
        for flag, tag in (
            (len(sc.bullets) > 0, "ranged"),
            (n_fire > 0, "fireball"),
            (sc.boss is not None, "boss"),
            (len(getattr(pl, "zones", [])) > 0, "purple_ring"),
        ):
            if flag and (int(wave), tag) not in self.discovered:
                self.discovered.add((int(wave), tag))
                self._save_keyframe(img, sc, f"attack_w{int(wave)}_{tag}.png", f"WAVE {int(wave)} NEW ATTACK: {tag}")

        # HP damage detection + classification + mid-round micro-adaptation
        adapt_msg = ""
        if sc.hp_frac is not None:
            if self.prev_hp is not None and (self.prev_hp - sc.hp_frac) >= 0.03 and (now - self.last_hit_t) >= 0.8:
                drop = self.prev_hp - sc.hp_frac
                self.last_hit_t = now
                cause, dist = self._classify_hit(sc, pl)
                key_map = {
                    "melee_swarm": "melee_hits",
                    "ranged_dart": "ranged_hits",
                    "fireball": "fireball_hits",
                    "boss_aoe": "boss_hits",
                }
                hkey = key_map[cause]
                w[hkey] += 1
                if getattr(pl, "bold", False):
                    w["bold_hits"] += 1
                hit_n = len(self._hits) + 1
                self._hits.append({"t": round(now - self.round_t0, 2), "wave": int(wave), "cause": cause,
                                   "drop": round(drop, 3), "enemies": len(sc.enemies), "bullets": len(sc.bullets),
                                   "dist": round(dist, 1), "bold": bool(getattr(pl, "bold", False))})
                self._save_keyframe(
                    img, sc, f"hit_w{int(wave)}_{hit_n}.png",
                    f"HIT w{int(wave)}: {cause} -hp={int(round(drop * 100))}% E={len(sc.enemies)}"
                )
                if w[hkey] >= 2:
                    self._apply_hit_learning(wave, cause, count=1, bold_used=bool(getattr(pl, "bold", False)))
                    ad = w.setdefault("adapted", {})
                    ad[hkey] = int(ad.get(hkey, 0)) + 1
                    self._recompute_global()
                    base_cfg = getattr(pl, "_base_vals", None)
                    msg = self.apply_to_planner(pl, base_cfg, wave, self.style, label="ADAPT-LIVE")
                    if msg:
                        adapt_msg = msg
            self.prev_hp = sc.hp_frac

        # Per-second telemetry snapshot
        if self.tl_path and now - self.last_tl_t >= 1.0:
            self.last_tl_t = now
            row = {
                "t": round(now - self.round_t0, 2),
                "wave": int(wave),
                "hp": round(sc.hp_frac, 3) if sc.hp_frac is not None else None,
                "E": len(sc.enemies),
                "B": len(sc.bullets),
                "fire": n_fire,
                "boss": sc.boss is not None,
                "zones": len(getattr(pl, "zones", [])),
                "G": len(sc.gems),
                "C": len(sc.items),
                "H": len(getattr(sc, "hearts", ())),
                "sk": round(sc.skill_charge, 2) if sc.skill_charge is not None else None,
                "coll": w["loot_collected"],
                "mode": mode,
            }
            try:
                with open(self.tl_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
            except OSError:
                pass
        return adapt_msg

    def study_round(self, reason="death", img=None, sc=None):
        """Analyze completed round recordings, save summary.json, update learned_profile.json, and return log line."""
        if self.round_dir is None or self._studied or not self.waves:
            self._studied = True
            return ""
        self._studied = True
        last_w = self.last_wave or max(int(k) for k in self.waves)
        if img is not None:
            self._save_keyframe(img, sc, f"end_w{last_w}_{reason}.png", f"END ({reason}) WAVE {last_w}")

        tot_m = tot_r = tot_b = tot_loot = 0
        wmap = self.profile.setdefault("waves", {})
        for wk, st in self.waves.items():
            w_num = int(wk)
            mh = st["melee_hits"]
            rh = st["ranged_hits"] + st["fireball_hits"]
            bh = st["boss_hits"]
            tot_m += mh
            tot_r += rh
            tot_b += bh
            tot_loot += st["loot_collected"]
            ad = st.get("adapted", {})
            rem_m = max(0, st["melee_hits"] - int(ad.get("melee_hits", 0)))
            rem_r = max(0, st["ranged_hits"] - int(ad.get("ranged_hits", 0)))
            rem_f = max(0, st["fireball_hits"] - int(ad.get("fireball_hits", 0)))
            rem_b = max(0, st["boss_hits"] - int(ad.get("boss_hits", 0)))
            if rem_m > 0:
                self._apply_hit_learning(w_num, "melee_swarm", count=rem_m, bold_used=(st["bold_hits"] > 0), reason=reason)
            if rem_r > 0:
                self._apply_hit_learning(w_num, "ranged_dart", count=rem_r, reason=reason)
            if rem_f > 0:
                self._apply_hit_learning(w_num, "fireball", count=rem_f, reason=reason)
            if rem_b > 0:
                self._apply_hit_learning(w_num, "boss_aoe", count=rem_b, reason=reason)
            if (mh + rh + bh) == 0 and st["frames"] >= 8 and wk in wmap:
                off = wmap[wk]
                for ok in list(off.keys()):
                    v = round(float(off[ok]) * 0.85, 4)
                    if v < 0.01:
                        del off[ok]
                    else:
                        off[ok] = v
                if not off:
                    del wmap[wk]

        self._recompute_global()
        self.profile["rounds_studied"] = int(self.profile.get("rounds_studied", 0)) + 1
        self.profile["style"] = self.style
        rec = {
            "round": os.path.basename(self.round_dir),
            "reason": reason,
            "waves_seen": sorted(int(k) for k in self.waves),
            "hits": {"melee": tot_m, "ranged": tot_r, "boss": tot_b},
            "loot_collected": tot_loot,
            "frames_saved": self.saved_frames,
        }
        hist = self.profile.setdefault("history", [])
        hist.append(rec)
        del hist[:-25]

        summary = {
            **rec,
            "hit_events": self._hits,
            "waves": self.waves,
            "bold_cap_wave": self.profile.get("bold_cap_wave", 16),
        }
        try:
            _atomic_json(os.path.join(self.round_dir, "summary.json"), summary)
            _atomic_json(self.profile_path, self.profile)
        except OSError:
            pass

        wave_lo = min(rec["waves_seen"])
        wave_hi = max(rec["waves_seen"])
        w_adj = self.profile.get("waves", {}).get(str(last_w), {})
        adj_txt = ", ".join(f"{k}=+{v:g}" for k, v in w_adj.items() if v > 0) or "none (clean)"
        return (f"[{time.strftime('%H:%M:%S')}] [STUDY] round #{self.profile['rounds_studied']} ({reason}): "
                f"w{wave_lo}-{wave_hi}, hits(M/R/B)={tot_m}/{tot_r}/{tot_b}, loot={tot_loot} -> w{last_w} adapt: {adj_txt}")

    def effective_offsets(self, wave):
        gl = self.profile.get("global", {})
        wv = self.profile.get("waves", {}).get(str(int(wave)), {})
        st_low = str(self.style or "").strip().lower()
        eff = {}
        for k, cap in _OFFSET_CAPS.items():
            v = float(gl.get(k, 0.0)) + float(wv.get(k, 0.0))
            if st_low == "greedy" and k in ("R_horde_add", "gem_safe_add"):
                v *= 0.5
            elif st_low in ("aggresive", "aggressive") and k in ("R_horde_add", "gem_safe_add"):
                v *= 0.45
            v = round(min(cap, v), 4)
            if v > 0.0:
                eff[k] = v
        return eff

    def apply_to_planner(self, pl, base_cfg, wave, style=None, label="ADAPT"):
        """Apply learned offsets for `wave` onto `pl` cleanly without mutating global presets."""
        if style is not None:
            self.style = style
        eff = self.effective_offsets(wave)
        pl.apply_wave_adapt(eff, base_cfg)
        if not eff:
            return ""
        parts = ", ".join(f"{k.replace('_add', '')}+{v:g}" for k, v in eff.items())
        return f"[{time.strftime('%H:%M:%S')}] [{label}] wave {int(wave)}: {parts}"
