"""Tracks the camera + remembers the positions of dropped XP / items (even after they drift off-screen).

The camera always follows the player, so the player stays still on screen while the world drifts. Measure the background drift between 2 frames
(phase correlation) -> accumulate into the camera position C. World coordinates = screen coordinates + C.
"""
import cv2
import numpy as np


class CamTracker:
    def __init__(self):
        self.prev = None
        self.C = np.zeros(2)          # camera position (world), in ref px
        self.shift = np.zeros(2)      # how many ref px the background shifted between the 2 most recent frames
        self.ok = False               # the most recent frame's measurement is reliable
        self._win = None

    def update(self, gray):
        self.ok = False
        self.shift = np.zeros(2)
        if gray is None:
            self.prev = None
            return self.shift
        if self.prev is not None and self.prev.shape == gray.shape:
            if self._win is None or self._win.shape != gray.shape:
                self._win = cv2.createHanningWindow((gray.shape[1], gray.shape[0]), cv2.CV_32F)
            (dx, dy), resp = cv2.phaseCorrelate(self.prev, gray, self._win)
            dx, dy = dx * 2.0, dy * 2.0                       # the gray image is 1/2 ref
            if resp > 0.04 and abs(dx) < 140 and abs(dy) < 140:
                self.shift = np.array([dx, dy])
                self.ok = True
                self.C -= self.shift                          # background drifts left <=> camera moves right
        self.prev = gray
        return self.shift


_KIND_PRIO = {"xp": 0, "gold": 1, "heart": 2}


class PickupMemory:
    """Remembers XP / coins / hearts. Each entry: [world_x, world_y, missed_frames, last_seen, kind, last_sx, last_sy]."""

    def __init__(self, max_age=15.0, merge=14.0, miss_max=2, reach=10.0):
        self.items = []
        self.black = []          # [(x, y, expiry)]
        self.max_age = max_age
        self.merge = merge
        self.reach = reach
        self.miss_max = miss_max
        self.collected = 0

    @staticmethod
    def _seg_dist(ax, ay, bx, by, px, py):
        abx, aby = bx - ax, by - ay
        l2 = abx * abx + aby * aby
        if l2 <= 1e-6:
            return float(np.hypot(px - ax, py - ay))
        t = max(0.0, min(1.0, ((px - ax) * abx + (py - ay) * aby) / l2))
        return float(np.hypot(px - (ax + t * abx), py - (ay + t * aby)))

    def reset(self):
        self.items = []
        self.black = []
        self.collected = 0

    def blacklist_near(self, screen_pos, C, now, secs=20.0):
        wp = np.asarray(screen_pos, float) + C
        self.black.append((float(wp[0]), float(wp[1]), now + secs))
        self.items = [it for it in self.items if np.hypot(it[0] - wp[0], it[1] - wp[1]) >= 26.0]

    def update(self, vis, C, player, size, now, view_top=235.0, view_bottom_margin=40.0, kinds=None):
        h = size[1]
        w = size[0]
        self.black = [b for b in self.black if b[2] > now]
        used = set()
        for idx, p in enumerate(vis):
            wp = np.asarray(p, float) + C
            if any(np.hypot(wp[0] - bx, wp[1] - by) < 26.0 for bx, by, _ in self.black):
                continue
            k = kinds[idx] if kinds is not None and idx < len(kinds) else "xp"
            best, bd = None, self.merge
            for i, it in enumerate(self.items):
                d = float(np.hypot(it[0] - wp[0], it[1] - wp[1]))
                if d < bd:
                    best, bd = i, d
            if best is None:
                self.items.append([wp[0], wp[1], 0, now, k, float(p[0]), float(p[1])])
                used.add(len(self.items) - 1)
            else:
                old_k = self.items[best][4] if len(self.items[best]) > 4 else "xp"
                merged_k = k if _KIND_PRIO.get(k, 0) >= _KIND_PRIO.get(old_k, 0) else old_k
                self.items[best] = [wp[0], wp[1], 0, now, merged_k, float(p[0]), float(p[1])]
                used.add(best)
        keep = []
        for i, it in enumerate(self.items):
            sx, sy = it[0] - C[0], it[1] - C[1]
            d_now = float(np.hypot(sx - player[0], sy - player[1]))
            if i in used:
                if d_now < 8.0:
                    self.collected += 1
                    continue
                it[5], it[6] = sx, sy
            else:
                lsx, lsy = (it[5], it[6]) if len(it) >= 7 else (sx, sy)
                if d_now < 28.0 or self._seg_dist(lsx, lsy, sx, sy, player[0], player[1]) < 26.0:
                    self.collected += 1
                    continue
                in_view = 10 < sx < w - 10 and view_top < sy < h - view_bottom_margin
                if in_view:
                    it[2] += 1                                                # should have been visible but is not
                if it[2] >= self.miss_max or now - it[3] > self.max_age:
                    continue
                if len(it) >= 7:
                    it[5], it[6] = sx, sy
                else:
                    it.extend([sx, sy])
            keep.append(it)
        self.items = keep

    def screen_positions(self, C):
        if not self.items:
            return np.zeros((0, 2))
        return np.array([[it[0] - C[0], it[1] - C[1]] for it in self.items])

    def screen_items(self, C):
        """Return (screen_positions (n,2), list_of_kinds) aligned by index."""
        return self.screen_positions(C), [it[4] if len(it) > 4 else "xp" for it in self.items]

    def seen_mask(self, now):
        """Boolean mask aligned with screen_items(): True when the item was seen in the current frame."""
        return np.array([abs(it[3] - now) < 1e-6 for it in self.items], dtype=bool)


class ChestMemory:
    """Marks chests by WORLD coordinates (using camera C) so they can be collected even after drifting off-screen.

    - Seen by template ('tpl'): confirmed immediately.
    - Seen by wood color ('color'): must stay still (same world position) for >= confirm_hits frames before it is trusted.
    - Removed from memory when: the player gets close (collected), it is in view but absent for miss_max frames,
      max_age is exceeded, or the planner gives up (stuck too long) -> blacklisted for a while.
    Each entry: dict(x, y, hits, miss, src, last, ok)
    """

    def __init__(self, max_age=120.0, merge=20.0, confirm_hits=3, miss_max=5, reach=18.0):
        self.items = []
        self.black = []          # [(x, y, expiry)]
        self.max_age, self.merge = max_age, merge
        self.confirm_hits, self.miss_max, self.reach = confirm_hits, miss_max, reach
        self.picked = 0

    def reset(self):
        self.items = []

    def update(self, sight, C, player, size, now, view_top=235.0, view_bottom_margin=150.0):
        """sight: list[(screen_pos, src)] (usually 0 or 1 elements)."""
        w, h = size
        self.black = [b for b in self.black if b[2] > now]
        seen = set()
        for pos, src in sight:
            if pos is None:
                continue
            wp = np.asarray(pos, float) + C
            if any(np.hypot(wp[0] - bx, wp[1] - by) < 40 for bx, by, _ in self.black):
                continue
            best, bd = None, self.merge
            for i, it in enumerate(self.items):
                d = float(np.hypot(it["x"] - wp[0], it["y"] - wp[1]))
                if d < bd:
                    best, bd = i, d
            if best is None:
                self.items.append(dict(x=wp[0], y=wp[1], hits=1, miss=0, src=src, last=now, ok=(src == "tpl")))
                seen.add(len(self.items) - 1)
            else:
                it = self.items[best]
                it["x"], it["y"] = wp[0], wp[1]
                it["hits"] += 1
                it["miss"] = 0
                it["last"] = now
                if src == "tpl":
                    it["src"] = "tpl"
                if it["src"] == "tpl" or it["hits"] >= self.confirm_hits:
                    it["ok"] = True
                seen.add(best)
        keep = []
        for i, it in enumerate(self.items):
            sx, sy = it["x"] - C[0], it["y"] - C[1]
            if np.hypot(sx - player[0], sy - player[1]) < self.reach and it["ok"]:
                self.picked += 1
                continue                                   # arrived = collected
            in_view = 15 < sx < w - 15 and view_top < sy < h - view_bottom_margin
            if i not in seen and in_view:
                it["miss"] += 1
            if it["miss"] >= (self.miss_max if it["ok"] else 2) or now - it["last"] > self.max_age:
                continue
            keep.append(it)
        self.items = keep

    def screen_positions(self, C):
        """Screen positions of the confirmed chests."""
        pts = [[it["x"] - C[0], it["y"] - C[1]] for it in self.items if it["ok"]]
        return np.array(pts, float).reshape(-1, 2)

    def blacklist_near(self, screen_pos, C, now, secs=25.0):
        wp = np.asarray(screen_pos, float) + C
        self.black.append((wp[0], wp[1], now + secs))
        self.items = [it for it in self.items if np.hypot(it["x"] - wp[0], it["y"] - wp[1]) > 30]


class MapBounds:
    """Remembers the 4 edges of the map (WORLD coordinates) from the visible black area, so the boundary is known even after it drifted
    off-screen -> avoids getting cornered. Each edge = None until seen."""

    def __init__(self):
        self.L = self.R = self.T = self.B = None
        self.t = {"L": 0.0, "R": 0.0, "T": 0.0, "B": 0.0}

    def reset(self):
        self.__init__()

    def update(self, void, C, size, now, y0=235, y1_margin=150):
        if void is None:
            return
        w, h = size
        y1 = h - y1_margin
        if y1 - y0 < 60:
            return
        v = void[y0:y1] > 0
        if v.mean() > 0.85 or v.mean() < 0.02:
            return                                    # whole screen is black / no boundary: skip
        cf = v.mean(0)                                # black ratio per column
        rf = v.mean(1)                                # black ratio per row
        def blend(old, new):
            return new if old is None else 0.5 * old + 0.5 * new
        if cf[:10].mean() > 0.6:                      # black touching the left edge -> left edge = end of the contiguous black area
            x = 0
            while x < w and cf[x] > 0.5:
                x += 1
            if x < w - 40:
                self.L = blend(self.L, x + C[0]); self.t["L"] = now
        if cf[-10:].mean() > 0.6:
            x = w - 1
            while x >= 0 and cf[x] > 0.5:
                x -= 1
            if x > 40:
                self.R = blend(self.R, x + C[0]); self.t["R"] = now
        if rf[:10].mean() > 0.6:
            y = 0
            while y < len(rf) and rf[y] > 0.5:
                y += 1
            if y < len(rf) - 40:
                self.T = blend(self.T, y0 + y + C[1]); self.t["T"] = now
        if rf[-10:].mean() > 0.6:
            y = len(rf) - 1
            while y >= 0 and rf[y] > 0.5:
                y -= 1
            if y > 40:
                self.B = blend(self.B, y0 + y + C[1]); self.t["B"] = now

    def screen(self, C):
        """(L, R, T, B) in screen coordinates (None if unknown)."""
        f = lambda v, k: None if v is None else v - C[k]
        return (f(self.L, 0), f(self.R, 0), f(self.T, 1), f(self.B, 1))


class BulletFilter:
    """1) Blood stains on the floor look like dark darts but stay still in the world -> rejected.
    2) Track bullets across frames (world coordinates) to get their real DIRECTION and SPEED -> the planner dodges perpendicular to the flight path.
    3) Fireballs: a bright orange candidate counts as a bullet only when it moves fast between 2 frames."""

    def __init__(self, tol=6.0, min_speed=45.0, max_speed=900.0, match=130.0):
        self.prev = np.zeros((0, 2))        # non-core streaks of the previous frame (to reject blood stains)
        self.prev_all = np.zeros((0, 2))    # all bullets of the previous frame
        self.prev_fire = np.zeros((0, 2))
        self.t_prev = None
        self.tol, self.min_speed, self.max_speed, self.match = tol, min_speed, max_speed, match

    def _vel(self, world, prev, dt):
        """For each point: (unit direction, speed px/s) if it matches a point in the previous frame, otherwise (0,0,0)."""
        out = np.zeros((len(world), 3))
        if len(prev) == 0 or dt <= 0:
            return out
        for i, w in enumerate(world):
            d = np.hypot(prev[:, 0] - w[0], prev[:, 1] - w[1])
            j = int(d.argmin())
            if d[j] < self.match and d[j] / dt >= self.min_speed:
                disp = w - prev[j]
                n = float(np.hypot(*disp))
                if n > 1e-6 and n / dt <= self.max_speed:
                    out[i] = (disp[0] / n, disp[1] / n, n / dt)
        return out

    def filter(self, sc, C, cam_ok, now=None):
        dt = (now - self.t_prev) if (now is not None and self.t_prev is not None) else 0.25
        dt = min(max(dt, 0.08), 1.0)
        self.t_prev = now if now is not None else self.t_prev
        b = np.asarray(sc.bullets, float).reshape(-1, 2)
        dirs = np.asarray(sc.bullet_dirs, float).reshape(-1, 2) if len(sc.bullet_dirs) == len(b) else np.zeros((len(b), 2))
        core = sc.bullet_core if len(sc.bullet_core) == len(b) else np.ones(len(b), bool)
        world = b + C
        keep = np.ones(len(b), bool)
        if cam_ok and len(self.prev):
            for i in range(len(b)):
                if not core[i]:
                    d = np.hypot(self.prev[:, 0] - world[i, 0], self.prev[:, 1] - world[i, 1])
                    if d.min() < self.tol:
                        keep[i] = False
        self.prev = world[~core] if len(core) else np.zeros((0, 2))
        b, dirs, world = b[keep], dirs[keep], world[keep]

        # real flight direction from motion (preferred over guessing from shape); pink objects that STAY STILL between 2 frames
        # (hearts, corpses, dropped items, patterns) are not bullets -> rejected, avoiding false panic
        world_all = world.copy() if len(world) else np.zeros((0, 2))
        if cam_ok and len(b) and len(self.prev_all):
            vel = self._vel(world, self.prev_all, dt)
            static = np.zeros(len(b), bool)
            for i in range(len(b)):
                if vel[i, 2] > 0:
                    dirs[i] = vel[i, :2]
                else:
                    d = np.hypot(self.prev_all[:, 0] - world[i, 0], self.prev_all[:, 1] - world[i, 1])
                    if d.min() < 8.0:
                        static[i] = True
            b, dirs, world = b[~static], dirs[~static], world[~static]
        self.prev_all = world_all

        # fireballs: accept only the ones flying fast
        fire = np.asarray(getattr(sc, "fire", np.zeros((0, 3))), float).reshape(-1, 3)
        if len(fire):
            fw = fire[:, :2] + C
            if cam_ok:
                vel = self._vel(fw, self.prev_fire, dt)
                mv = vel[:, 2] > 0
                if mv.any():
                    b = np.vstack([b, fire[mv, :2]]) if len(b) else fire[mv, :2].copy()
                    dirs = np.vstack([dirs, vel[mv, :2]]) if len(dirs) else vel[mv, :2].copy()
                    sc.n_fire = int(mv.sum())
            self.prev_fire = fw
        else:
            self.prev_fire = np.zeros((0, 2))
        sc.bullets, sc.bullet_dirs = b, dirs


class ObstacleMemory:
    """Obstacle we ran into (rock, crystal, stuck corner): remembered by world coordinates for a few tens of seconds to avoid hitting it again."""

    def __init__(self, ttl=25.0, merge=22.0):
        self.items = []     # [wx, wy, t_added]
        self.ttl, self.merge = ttl, merge

    def reset(self):
        self.items = []

    def add(self, screen_pt, C, now):
        w = np.asarray(screen_pt, float) + C
        for it in self.items:
            if np.hypot(it[0] - w[0], it[1] - w[1]) < self.merge:
                it[2] = now
                return
        self.items.append([w[0], w[1], now])
        self.items = self.items[-12:]

    def screen_positions(self, C, now):
        self.items = [it for it in self.items if now - it[2] < self.ttl]
        if not self.items:
            return np.zeros((0, 2))
        return np.array([[it[0] - C[0], it[1] - C[1]] for it in self.items])
