"""Decide the movement direction from a Scene. Ref coordinates (400px wide), y axis pointing down.

How it works (v2): instead of summing vectors (which cancel out when surrounded), try 16 directions,
each looking ahead 3 points (35/70/105 px) and scoring:
    score = desire (circle the enemy cluster, pick up XP, go to chests...) - danger (enemies, bullets, boss, MAP EDGE)
The map edge (black area) is penalized very heavily so the bot does not run into it on its own.
"""
from dataclasses import dataclass
import heapq
import random
import cv2
import numpy as np


@dataclass
class PlanCfg:
    R_horde: float = 125        # distance kept when circling a regular enemy cluster
    R_boss: float = 150         # distance kept from the boss
    R_far: float = 230          # "go far" distance when preparing to press Next Wave
    min_pts: int = 3            # minimum number of points to count as an enemy cluster
    gem_range: float = 900      # XP/item pickup range (was 170 -> items at the screen edge were never picked up)
    gem_safe: float = 70        # XP must be at least this far from enemies
    gem_pull: float = 2.1       # pull toward items during combat
    gem_pull_free: float = 2.8  # pull when enemies are still far (free hands -> go pick up for real)
    gem_path_max: float = 1.3   # skip items whose path has danger above this level
    gem_stick: float = 45.0     # prefer keeping the old target (avoid dithering between 2 gems)
    # --- darts: danger along the flight path, not just at the point ---
    w_line: float = 2.8
    sigma_line: float = 22.0
    line_reach: float = 420.0   # only consider darts within this range
    flip_min: float = 6.0       # switch circling direction every flip_min..flip_max seconds
    flip_max: float = 12.0
    # --- danger scoring ---
    look: tuple = (35.0, 70.0, 105.0)
    look_w: tuple = (1.0, 0.7, 0.4)
    sigma_enemy: float = 42.0
    enemy_norm: float = 10.0    # divide the total density (each enemy has many points) by this
    enemy_cap: float = 3.0
    sigma_bullet: float = 26.0
    sigma_boss: float = 75.0
    w_enemy: float = 1.3
    w_bullet: float = 3.0
    w_boss: float = 3.5
    w_void: float = 9.0         # map edge
    w_chest_danger: float = 0.6 # (old, no longer used)
    chest_pull: float = 3.4         # pull toward chests (overrides circling around enemies)
    chest_path_max: float = 3.6     # still go if the path to the chest is this dangerous (XP pickup only 1.3)
    chest_danger_scale: float = 0.55  # while going for a chest, fear enemies half as much
    chest_giveup: float = 14.0      # chased for too long without reaching it -> give up (seconds)
    stick: float = 0.30         # bonus for keeping the previous direction (anti-jitter)
    w_zone: float = 7.0         # purple warning ring for boss attacks
    zone_margin: float = 1.3    # enlarge the ring by 30% for safety
    zone_keep: float = 2.0      # remember the ring for ~2s longer (spikes appear after the ring disappears)
    dash_speed: float = 60.0    # boss moves > 60px between 2 frames = it is dashing
    w_dash: float = 5.0
    panic_dens: float = 1.6     # density around the character above this = surrounded -> prioritize escaping
    # --- cost-GRID planner (used when there is a big horde / a boss / a purple ring) ---
    grid_min_pts: int = 28      # use the grid from this many enemy points upward
    grid_cell: float = 14.0
    grid_radius: float = 280.0  # only consider destinations within this range around the character
    grid_sigma_big: float = 95.0
    w_path: float = 0.35        # step cost is multiplied by (1 + w_path*danger)
    w_goal_near: float = 3.0
    w_goal_big: float = 2.5     # prefer wide OPEN areas (not just spots with a few lone enemies)
    w_wall: float = 4.0
    w_corner: float = 6.0       # corners (walls on 2 sides) are heavily penalized
    wall_margin: float = 90.0
    w_extra_path: float = 1.8   # penalty for a path that must cross dangerous areas (per 100px)
    w_dist: float = 0.12
    w_center: float = 1.5       # lean toward the map center once the edges are known
    bonus_gem: float = 1.6
    # --- dodging melee / obstacles / fast bullets (v7) ---
    w_contact: float = 2.2          # extra danger when right next to an enemy (melee range)
    sigma_contact: float = 26.0
    w_obst: float = 6.0             # obstacle we already bumped into (rock, crystal, stuck corner)
    sigma_obst: float = 26.0
    obst_radius: float = 26.0       # radius treated as a wall in grid mode
    unknown_reach: float = 200.0    # bullet with unknown flight direction: only dangerous when close (previously 420px so distant pink objects also caused panic)
    unknown_w: float = 0.45         # ...and only counts at 45% weight (bullets with a measured direction count fully)
    urgent_dist: float = 130.0      # bullet heading toward us within this range -> urgent reaction (send the joystick command immediately)
    # --- BOLD mode (low waves: weak enemies, can take a few hits) -> dare to pick up XP/items right next to the horde ---
    bold_enemy_scale: float = 0.5   # multiplier for enemy danger (bullets / boss / purple ring unchanged)
    bold_gem_safe: float = 22.0     # XP only needs to be this far from enemies (normally 80)
    bold_gem_danger: float = 2.6    # still take XP lying in danger up to this level (normally 1.0)
    bold_gem_path_max: float = 2.8  # still take the path to XP with danger up to this level (normally 1.1)
    bold_pull: float = 3.6          # pull toward XP during combat
    bold_bonus_gem: float = 3.6     # bonus for a destination cell with XP in grid mode
    bonus_chest: float = 4.5
    w_prev: float = 0.55        # keep the old destination (avoid constantly changing mind)
    # --- HP gating & smart loot gathering ---
    loot_priority: str = "balanced"   # balanced | loot_first | gold | xp | safe_only
    hp_bold_min: float = 0.65
    hp_loot_min: float = 0.40
    hp_chest_cautious: float = 0.50
    loot_cluster_r: float = 60.0
    loot_cluster_bonus: float = 42.0
    loot_giveup: float = 6.0
    grid_max_loot: int = 5
    loot_walkthrough_dist: float = 135.0
    loot_overshoot: float = 16.0
    grid_loot_stop: float = 0.55


# Play style (chosen with "style" in config.json). Measured by simulation, see README.
PRESETS = {
    "safe": dict(gem_safe=110, gem_path_max=0.7, gem_pull=1.4, w_enemy=1.9),
    "balanced": dict(gem_safe=80, gem_path_max=1.1, gem_pull=2.1, w_enemy=2.4, gem_pull_free=3.0),
    "greedy": dict(hp_bold_min=0.0, hp_loot_min=0.0, hp_chest_cautious=0.0),   # pick up most aggressively, accept taking more hits (matches original greedy)
    "Aggresive": dict(
        R_horde=96.0, R_boss=135.0,
        w_enemy=1.05, w_contact=1.85, panic_dens=2.0, grid_min_pts=38,
        flip_min=9.0, flip_max=20.0, stick=0.42,
        w_bullet=3.2, w_line=3.0, urgent_dist=140.0,
        w_center=2.2, wall_margin=105.0, w_wall=5.0, w_corner=7.5,
        gem_safe=48.0, gem_pull=2.5, gem_pull_free=3.4, gem_path_max=1.9,
        bold_enemy_scale=0.40, bold_gem_safe=18.0, bold_gem_danger=2.8, bold_gem_path_max=3.0, bold_pull=3.4,
        hp_bold_min=0.55, hp_loot_min=0.35, hp_chest_cautious=0.45,
        chest_pull=2.6, chest_giveup=10.0,
    ),
}


def norm_style(style="balanced"):
    s = str(style or "balanced").strip().lower()
    if s in ("aggresive", "aggressive"):
        return "Aggresive"
    if s in ("safe", "balanced", "greedy"):
        return s
    return "balanced"


def make_cfg(style="balanced"):
    cfg = PlanCfg()
    key = norm_style(style)
    for k, v in PRESETS.get(key, PRESETS["balanced"]).items():
        setattr(cfg, k, v)
    return cfg


N_DIR = 16
ANG = np.arange(N_DIR) * (2 * np.pi / N_DIR)
DIRS = np.stack([np.cos(ANG), np.sin(ANG)], axis=1)       # (16,2)


class Planner:
    def __init__(self, cfg: PlanCfg = PlanCfg()):
        self.cfg = cfg
        self.orbit = random.choice([-1, 1])
        self.next_flip = 0.0
        self.boss_seen_at = -99.0
        self.boss_pos = None
        self._boss = None
        self.prev = None            # previous direction index
        self.panic = False
        self.zones = []             # [(cx, cy, rx, ry, t_seen)]
        self.prev_boss = None
        self.dash = None            # (unit direction, timestamp)
        self.gem_target = None      # current pickup target (world coordinates)
        self.gem_n = 0
        self.chest_since = None
        self.goal_w = None          # current grid destination (world coordinates if there is a camera)
        self.targets = []
        self.last_grid = None
        self.chest_giveup_pos = None   # the bot reads this to add it to the blacklist
        self.chest_mode = False
        self.urgent = False         # a bullet is heading toward us / we are surrounded -> the bot ignores the joystick command spacing
        self.bold = False           # the bot sets this when wave < bold_below_wave
        self.enemy_scale = 1.0
        self._P = None
        self.loot_giveup_pos = None
        self.gem_since = None
        self.gem_best_d = 1e9
        self.loot_dist = None
        self.combat_pos = None
        self.sweep_since = None
        self.sweep_idx = 0
        self._base_vals = {
            k: getattr(cfg, k)
            for k in ("R_horde", "w_contact", "gem_safe", "w_line", "w_bullet", "urgent_dist", "R_boss", "zone_margin")
        }

    def reset_run(self):
        self.gem_target = None
        self.gem_since = None
        self.gem_best_d = 1e9
        self.goal_w = None
        self.loot_dist = None
        self.combat_pos = None
        self.sweep_since = None
        self.sweep_idx = 0
        self.prev = None

    def apply_wave_adapt(self, adj: dict, base_cfg: PlanCfg | None = None):
        """Apply bounded per-wave learned offsets cleanly without mutating global PRESETS."""
        b = base_cfg if base_cfg is not None else self._base_vals
        val = (lambda k: getattr(b, k)) if isinstance(b, PlanCfg) else (lambda k: b[k])
        c = self.cfg
        c.R_horde = val("R_horde") + float(adj.get("R_horde_add", 0.0))
        c.w_contact = val("w_contact") + float(adj.get("w_contact_add", 0.0))
        c.gem_safe = val("gem_safe") + float(adj.get("gem_safe_add", 0.0))
        c.w_line = val("w_line") + float(adj.get("w_line_add", 0.0))
        c.w_bullet = val("w_bullet") + float(adj.get("w_bullet_add", 0.0))
        c.urgent_dist = val("urgent_dist") + float(adj.get("urgent_dist_add", 0.0))
        c.R_boss = val("R_boss") + float(adj.get("R_boss_add", 0.0))
        c.zone_margin = val("zone_margin") + float(adj.get("zone_margin_add", 0.0))

    # ------------------------------------------------------------------ utilities
    @staticmethod
    def cluster_focal(E, P, spread=130.0):
        """Center of the nearest enemy cluster (points no farther from the character than d_min + spread)."""
        if len(E) == 0:
            return None
        d = np.linalg.norm(E - P, axis=1)
        sel = E[d < d.min() + spread]
        return sel.mean(axis=0)

    def flip(self, now):
        self.orbit *= -1
        self.next_flip = now + random.uniform(self.cfg.flip_min, self.cfg.flip_max)

    @staticmethod
    def _unit(v):
        n = float(np.linalg.norm(v))
        return v / n if n > 1e-6 else np.zeros(2)

    @staticmethod
    def _gauss_sum(pts, centers, sigma):
        """Sum of gaussians from each point to each center. centers (m,2), pts (n,2) -> (m,)"""
        if len(pts) == 0:
            return np.zeros(len(centers))
        d2 = ((centers[:, None, :] - pts[None, :, :]) ** 2).sum(-1)
        return np.exp(-d2 / (2 * sigma * sigma)).sum(1)

    @staticmethod
    def _void_at(void, pts):
        """1.0 if the point falls in the black area (map edge). Outside the image = 0 (unknown)."""
        if void is None:
            return np.zeros(len(pts))
        h, w = void.shape[:2]
        xs = np.clip(pts[:, 0].astype(int), 0, w - 1)
        ys = np.clip(pts[:, 1].astype(int), 0, h - 1)
        inside = (pts[:, 0] >= 0) & (pts[:, 0] < w) & (pts[:, 1] >= 0) & (pts[:, 1] < h)
        return ((void[ys, xs] > 0) & inside).astype(float)

    def _line_danger(self, sc, pts):
        """Danger along each dart's flight path. The flight direction is taken from the bullet shape (bright head/dark tail) if
        it is heading toward the character, otherwise assume it is aimed at the character. Dodging sideways off the path is the way out."""
        c = self.cfg
        out = np.zeros(len(pts))
        P = getattr(self, "_P", None)
        if P is None or len(sc.bullets) == 0:
            return out
        dirs = getattr(sc, "bullet_dirs", None)
        for i, b in enumerate(sc.bullets):
            to_p = P - b
            dist = float(np.linalg.norm(to_p))
            if dist > c.line_reach:
                continue
            has_dir = dirs is not None and i < len(dirs) and np.linalg.norm(dirs[i]) > 0.5
            if not has_dir and dist > c.unknown_reach:
                continue
            aim = to_p / dist if dist > 1e-6 else np.array([0.0, 1.0])
            u, reach = aim, min(max(dist, 50.0) + 70.0, 380.0)
            if dirs is not None and i < len(dirs) and np.linalg.norm(dirs[i]) > 0.5:
                if float(dirs[i] @ aim) > 0.2:
                    u = dirs[i]                       # flying toward us: trust the real direction
                else:
                    reach = 110.0                     # flying elsewhere: only dangerous right around it
                    u = dirs[i]
            rel = pts - b
            along = rel @ u
            perp = np.abs(rel[:, 0] * u[1] - rel[:, 1] * u[0])
            m = (along > -15.0) & (along < reach)
            out += (1.0 if has_dir else c.unknown_w) * c.w_line * np.exp(-perp ** 2 / (2 * c.sigma_line ** 2)) * m
        return np.minimum(out, 4.0)

    def danger_at(self, sc, pts, E):
        """Danger at points pts (m,2): enemies + bullets + boss."""
        c = self.cfg
        d = np.minimum(self._gauss_sum(E, pts, c.sigma_enemy) / c.enemy_norm, c.enemy_cap) * c.w_enemy * self.enemy_scale
        if len(E):
            d = d + c.w_contact * np.minimum(self._gauss_sum(E, pts, c.sigma_contact) / (c.enemy_norm * 0.4), 1.5) * self.enemy_scale
        obs = getattr(sc, "obstacles", None)
        if obs is not None and len(obs):
            d = d + c.w_obst * np.minimum(self._gauss_sum(obs, pts, c.sigma_obst), 1.5)
        d = d + c.w_bullet * np.minimum(self._gauss_sum(sc.bullets, pts, c.sigma_bullet), 2.0)
        d = d + self._line_danger(sc, pts)
        if self._boss is not None:
            d = d + c.w_boss * self._gauss_sum(self._boss[None, :], pts, c.sigma_boss)
        for zx, zy, rx, ry, _ in self.zones:
            k = ((pts[:, 0] - zx) / (rx * c.zone_margin)) ** 2 + ((pts[:, 1] - zy) / (ry * c.zone_margin)) ** 2
            d = d + c.w_zone * (k < 1.0)
        if self.dash is not None and self._boss is not None:
            u = self.dash[0]
            rel = pts - self._boss
            along = rel @ u
            perp = np.abs(rel[:, 0] * u[1] - rel[:, 1] * u[0])
            d = d + c.w_dash * ((along > -20) & (along < 380) & (perp < 38))
        return d


    # ------------------------------------------------------------------ cost grid
    def _grid_dir(self, sc, now, E, go_far=False):
        """Pick the safest destination on the grid (open area, away from walls/corners, path with few enemies, near the pickup target),
        then follow the cheapest path to it (Dijkstra). Returns (16-direction vector | None, info)."""
        c = self.cfg
        G = c.grid_cell
        w, h = sc.size
        P = sc.player
        gx0, gx1, gy0, gy1 = 0.0, float(w), 100.0, float(h) - 30.0
        nx, ny = int((gx1 - gx0) // G), int((gy1 - gy0) // G)
        xs = gx0 + (np.arange(nx) + 0.5) * G
        ys = gy0 + (np.arange(ny) + 0.5) * G
        cxg, cyg = np.meshgrid(xs, ys)
        centers = np.stack([cxg.ravel(), cyg.ravel()], 1)

        near = self.danger_at(sc, centers, E).reshape(ny, nx)
        big = np.minimum(self._gauss_sum(E, centers, c.grid_sigma_big) / (c.enemy_norm * 2.5), 3.0).reshape(ny, nx)

        # walls: black area currently seen + remembered map edge (including off-screen)
        wall = self._void_at(sc.void, centers).reshape(ny, nx) > 0
        for ob in (getattr(sc, "obstacles", None) if getattr(sc, "obstacles", None) is not None else []):
            wall |= (cxg - ob[0]) ** 2 + (cyg - ob[1]) ** 2 < c.obst_radius ** 2
        b = getattr(sc, "bounds", None)
        ctr = None
        if b is not None:
            L, R, T, B = b
            if L is not None:
                wall |= (cxg < L)
            if R is not None:
                wall |= (cxg > R)
            if T is not None:
                wall |= (cyg < T)
            if B is not None:
                wall |= (cyg > B)
            if L is not None and R is not None and T is not None and B is not None:
                ctr = ((L + R) / 2.0, (T + B) / 2.0, max(40.0, (R - L) / 2.0), max(40.0, (B - T) / 2.0))
            elif L is not None and R is not None:
                ctr = ((L + R) / 2.0, None, max(40.0, (R - L) / 2.0), None)
            elif T is not None and B is not None:
                ctr = (None, (T + B) / 2.0, None, max(40.0, (B - T) / 2.0))
        free = (~wall).astype(np.uint8)
        if free.all():
            dist = np.full((ny, nx), 999.0, np.float32)
        else:
            dist = cv2.distanceTransform(free, cv2.DIST_L2, 3) * G
        wallpen = np.clip((c.wall_margin - dist) / c.wall_margin, 0.0, 1.0) ** 2
        wb = cv2.GaussianBlur(wall.astype(np.float32), (0, 0), 3.5)          # many walls around = corner / dead end
        corner = np.clip(wb * 2.0 - 0.25, 0.0, 1.0) * (dist < 2.2 * c.wall_margin)

        # Dijkstra from the character
        sx = int(np.clip((P[0] - gx0) // G, 0, nx - 1))
        sy = int(np.clip((P[1] - gy0) // G, 0, ny - 1))
        INF = 1e18
        cost = np.full((ny, nx), INF)
        par = {}
        cost[sy, sx] = 0.0
        heap = [(0.0, sy, sx)]
        R2 = c.grid_radius ** 2
        pcx, pcy = xs[sx], ys[sy]
        nb = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
              (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414))
        while heap:
            d0, y, x = heapq.heappop(heap)
            if d0 > cost[y, x]:
                continue
            for dy, dx, m in nb:
                yy, xx = y + dy, x + dx
                if yy < 0 or xx < 0 or yy >= ny or xx >= nx or wall[yy, xx]:
                    continue
                if (xs[xx] - pcx) ** 2 + (ys[yy] - pcy) ** 2 > R2:
                    continue
                nd = d0 + G * m * (1.0 + c.w_path * near[yy, xx])
                if nd < cost[yy, xx]:
                    cost[yy, xx] = nd
                    par[(yy, xx)] = (y, x)
                    heapq.heappush(heap, (nd, yy, xx))
        reach = cost < INF / 2

        # score of each destination cell
        dd = np.hypot(cxg - P[0], cyg - P[1])
        lf_grid = (c.loot_priority == "loot_first" and len(self.targets) > 0 and not go_far)
        wbig = c.w_goal_big * (2.0 if go_far else (0.45 if lf_grid else 1.0))
        score = (-c.w_goal_near * near - wbig * big - c.w_wall * wallpen - c.w_corner * corner
                 - c.w_extra_path * np.maximum(cost - dd, 0.0) / 100.0 - c.w_dist * dd / 100.0)
        if ctr is not None:
            w_ctr = c.w_center * 0.4 if (c.loot_priority == "loot_first" and len(self.targets) > 0) else c.w_center
            if ctr[0] is not None:
                score = score - w_ctr * np.abs(cxg - ctr[0]) / ctr[2]
            if ctr[1] is not None:
                score = score - w_ctr * np.abs(cyg - ctr[1]) / ctr[3]
        for pos, wt in self.targets:
            d2_t = (cxg - pos[0]) ** 2 + (cyg - pos[1]) ** 2
            if lf_grid:
                score = score + wt * np.exp(-d2_t / (2 * 20.0 ** 2)) + 0.30 * wt * np.exp(-d2_t / (2 * 75.0 ** 2))
            else:
                score = score + wt * np.exp(-d2_t / (2 * 13.0 ** 2))
        cam = getattr(sc, "cam", None)
        if self.goal_w is not None:
            gs = self.goal_w - (cam if cam is not None else 0.0)
            score = score + c.w_prev * np.exp(-((cxg - gs[0]) ** 2 + (cyg - gs[1]) ** 2) / (2 * 30.0 ** 2))
        score = np.where(reach, score, -1e9)
        gy_, gx_ = np.unravel_index(int(np.argmax(score)), score.shape)
        goal = np.array([xs[gx_], ys[gy_]])
        self.goal_w = goal + (cam if cam is not None else 0.0)

        info = dict(goal=goal, near_goal=float(near[gy_, gx_]), big_goal=float(big[gy_, gx_]),
                    here=float(near[sy, sx]), cost=float(cost[gy_, gx_]))
        self.last_grid = info
        near_target = any(np.hypot(goal[0] - t[0], goal[1] - t[1]) < 24.0 for t, _ in self.targets)
        stop_r = (c.grid_loot_stop if near_target else 1.6) * G
        if np.hypot(goal[0] - P[0], goal[1] - P[1]) < stop_r:
            return None, info
        # path: trace back from the destination to the origin, then take the cell ~3 steps from the origin
        path = [(gy_, gx_)]
        while path[-1] != (sy, sx) and path[-1] in par:
            path.append(par[path[-1]])
        path.reverse()
        k = min(3, len(path) - 1)
        step = np.array([xs[path[k][1]] - pcx, ys[path[k][0]] - pcy])
        n = float(np.linalg.norm(step))
        if n < 1e-6:
            return None, info
        return DIRS[int(np.argmax(DIRS @ (step / n)))].copy(), info

    # ------------------------------------------------------------------ main
    def plan(self, sc, now, go_far=False, extra_target=None):
        """Returns (unit vector or None, mode description string)."""
        c = self.cfg
        P = sc.player
        self._P = P
        self.loot_dist = None
        cam = getattr(sc, "cam", None)
        hp = getattr(sc, "hp_frac", None)
        safe_only = (c.loot_priority == "safe_only")
        loot_first = (c.loot_priority == "loot_first")
        low_hp_no_bold = (hp is not None and hp < c.hp_bold_min)
        low_hp_no_loot = (hp is not None and hp < c.hp_loot_min)
        low_hp_chest = (hp is not None and hp < c.hp_chest_cautious)
        bold = self.bold and not low_hp_no_bold and not safe_only
        self.enemy_scale = c.bold_enemy_scale if bold else 1.0
        if now >= self.next_flip:
            self.flip(now)

        # boss: remember the position for 1.5s to avoid flicker when the health bar is occluded
        if sc.boss is not None:
            self.boss_pos, self.boss_seen_at = sc.boss, now
        self._boss = self.boss_pos if now - self.boss_seen_at < 1.5 else None
        boss = self._boss

        # purple ring: only treat as boss AoE warning if a boss was seen recently (ignore player's own purple swirl)
        boss_recent = (now - self.boss_seen_at) < 5.0
        if boss_recent:
            for z in sc.zones:
                self.zones.append((z[0], z[1], z[2], z[3], now))
            self.zones = [z for z in self.zones if now - z[4] < c.zone_keep][-12:]
        else:
            self.zones = []
        # boss dashing: velocity inferred from 2 consecutive frames
        if self._boss is not None and self.prev_boss is not None and sc.boss is not None:
            mv = self._boss - self.prev_boss[0]
            if np.linalg.norm(mv) > c.dash_speed and now - self.prev_boss[1] < 0.8:
                self.dash = (self._unit(mv), now)
        if self.dash is not None and now - self.dash[1] > 1.2:
            self.dash = None
        self.prev_boss = (self._boss.copy(), now) if self._boss is not None else None

        E = sc.enemies
        if cam is not None and (len(E) >= 3 or boss is not None):
            cur_w = P + cam
            self.combat_pos = cur_w.copy() if self.combat_pos is None else (0.85 * self.combat_pos + 0.15 * cur_w)
        if len(E) > 160:                      # reduce enemy points to go easy on the machine
            E = E[:: int(np.ceil(len(E) / 160))]
        has_horde = len(E) >= c.min_pts

        # compute panic / urgent state first so loot selection respects active threats
        here0 = float(self.danger_at(sc, P[None, :], E)[0])
        self.panic = here0 > c.panic_dens
        # urgent: a bullet with a flight direction heading toward us within range, or heavily surrounded
        self.urgent = here0 > c.panic_dens * 1.3
        dirs_ = getattr(sc, "bullet_dirs", None)
        if dirs_ is not None and len(dirs_) == len(sc.bullets):
            for b_, d_ in zip(sc.bullets, dirs_):
                rel = P - b_
                dist_ = float(np.linalg.norm(rel))
                if dist_ < c.urgent_dist and np.linalg.norm(d_) > 0.5 and float(d_ @ (rel / max(dist_, 1e-6))) > 0.5:
                    self.urgent = True
                    break

        self.targets = []
        # ---------- desire (want) ----------
        focal, R, mode = None, c.R_horde, "seek"
        if boss is not None:
            focal, R, mode = boss, c.R_boss, "boss"
        elif has_horde:
            focal, mode = self.cluster_focal(E, P), "horde"
        if go_far:
            R = c.R_far
        elif c.R_horde <= 105.0 and hp is not None and hp < c.hp_bold_min:
            R = R + 35.0

        want = np.zeros(2)
        if focal is not None:
            r = focal - P
            d = float(np.linalg.norm(r))
            u = self._unit(r)
            t = np.array([-u[1], u[0]]) * self.orbit
            if go_far:
                want += (-1.2 * u + 0.35 * t) if d < R else 0.4 * t
            else:
                k = max(-1.0, min(1.0, (d - R) / 60.0))
                pull_k = 1.75 * k if (c.R_horde <= 105.0 and k > 0 and (hp is None or hp >= c.hp_bold_min)) else 1.4 * k
                want += t + pull_k * u
        elif sc.minimap_dir is not None:
            want += sc.minimap_dir            # enemies off-screen: head toward the red minimap dot

        # pick up XP / dropped items / hearts (including remembered off-screen items) when the path to them is safe
        self.loot_giveup_pos = None
        G = getattr(sc, "gems_mem", None)
        kinds = list(getattr(sc, "gems_kinds", []) or [])
        vis_mask = getattr(sc, "gems_vis", None)
        if G is None:
            gems_arr = np.asarray(sc.gems, float).reshape(-1, 2) if len(sc.gems) else np.zeros((0, 2))
            items_arr = np.asarray(getattr(sc, "items", np.zeros((0, 2))), float).reshape(-1, 2)
            hearts_arr = np.asarray(getattr(sc, "hearts", np.zeros((0, 2))), float).reshape(-1, 2)
            parts = [arr_ for arr_ in (gems_arr, items_arr, hearts_arr) if len(arr_)]
            G = np.vstack(parts) if parts else np.zeros((0, 2))
            kinds = ["xp"] * len(gems_arr) + ["gold"] * len(items_arr) + ["heart"] * len(hearts_arr)
            vis_flags = [True] * len(G)
        else:
            G = np.asarray(G, float).reshape(-1, 2)
            if vis_mask is not None and len(vis_mask) == len(G):
                vis_flags = [bool(v) for v in vis_mask]
            else:
                vis_flags = [True] * len(G)
        if len(kinds) < len(G):
            kinds.extend(["xp"] * (len(G) - len(kinds)))
        elif len(kinds) > len(G):
            kinds = kinds[:len(G)]

        self.gem_n = len(G)
        allow_xp_gold = not low_hp_no_loot
        allow_heart = (hp is None or hp >= 0.15)
        loot_blocked = ((here0 > c.panic_dens * 1.45) or (self.urgent and hp is not None and hp < 0.35)) if loot_first else (self.panic or self.urgent)
        allow_loot = (not go_far) and (allow_xp_gold or allow_heart) and (not loot_blocked) and (len(self.zones) == 0)
        safe_cands = []
        bounds = getattr(sc, "bounds", None)
        if allow_loot and len(G):
            gdanger = self.danger_at(sc, G, E)
            obs = getattr(sc, "obstacles", None)
            if safe_only:
                g_safe, g_danger, g_path = max(c.gem_safe, 110.0), 0.7, min(c.gem_path_max, 0.7)
            elif bold:
                g_safe, g_danger, g_path = c.bold_gem_safe, c.bold_gem_danger, c.bold_gem_path_max
            else:
                g_safe, g_danger, g_path = c.gem_safe, 1.0, c.gem_path_max
            if loot_first:
                g_safe = 14.0 if bold else min(c.gem_safe, 36.0)
                g_danger = max(c.bold_gem_danger if bold else 2.2, 3.2 if bold else 2.2)
                g_path = max(c.bold_gem_path_max if bold else c.gem_path_max, 3.4 if bold else 2.4)

            valid_cands = []
            for g, kind, gd, vis in zip(G, kinds, gdanger, vis_flags):
                if kind == "heart":
                    if not allow_heart:
                        continue
                elif not allow_xp_gold:
                    continue
                dg = float(np.linalg.norm(g - P))
                if dg > c.gem_range or gd > g_danger:
                    continue
                if has_horde and float(np.min(np.linalg.norm(E - g, axis=1))) < g_safe:
                    continue
                if self._void_at(sc.void, g[None, :])[0] > 0:
                    continue
                if obs is not None and len(obs) and float(np.min(np.linalg.norm(obs - g, axis=1))) < c.obst_radius + 6.0:
                    continue
                if bounds is not None:
                    L_b, R_b, T_b, B_b = bounds
                    if (L_b is not None and g[0] < L_b + 10.0) or (R_b is not None and g[0] > R_b - 10.0) or \
                       (T_b is not None and g[1] < T_b + 10.0) or (B_b is not None and g[1] > B_b - 10.0):
                        continue
                # the straight line to the item must not cross enemy crowds / bullet paths
                n = int(min(dg, 360.0) // 45)
                if n >= 1:
                    path = P[None, :] + (g - P)[None, :] / max(dg, 1e-6) * (np.arange(1, n + 1) * 45.0)[:, None]
                    if float(self.danger_at(sc, path, E).max()) > g_path:
                        continue
                valid_cands.append((g, kind, dg, float(gd), vis))

            if valid_cands:
                heart_w = 2.5 if (hp is not None and hp < 0.85) else 0.5
                kw_map = {
                    "loot_first": {"gold": 1.35, "xp": 1.35, "heart": heart_w},
                    "gold": {"gold": 1.6, "xp": 0.9, "heart": heart_w},
                    "xp": {"xp": 1.6, "gold": 0.9, "heart": heart_w},
                }.get(c.loot_priority, {"gold": 1.0, "xp": 1.0, "heart": heart_w})
                pts_valid = np.array([it[0] for it in valid_cands], float)
                wts_valid = np.array([kw_map.get(it[1], 1.0) for it in valid_cands], float)
                vis_bool = np.array([bool(it[4]) for it in valid_cands], bool)
                vis_wts = np.where(vis_bool, 1.0, 0.3)
                idx_arr = np.arange(len(valid_cands))
                for idx, (g, kind, dg, gd, vis) in enumerate(valid_cands):
                    kw = kw_map.get(kind, 1.0)
                    dists_other = np.linalg.norm(pts_valid - g, axis=1)
                    cluster_val = float((wts_valid * vis_wts)[(dists_other <= c.loot_cluster_r) & (idx_arr != idx)].sum())
                    if not vis:
                        cluster_val = min(cluster_val, 1.0)
                    score = dg / kw - min(cluster_val, 5.0) * c.loot_cluster_bonus + 20.0 * gd + (0.0 if vis else 120.0)
                    if cam is not None and self.gem_target is not None and \
                            np.linalg.norm((g + cam) - self.gem_target) < 18.0:
                        score -= c.gem_stick                      # keep the old target
                    safe_cands.append((score, g, kind, dg, gd, vis))
                safe_cands.sort(key=lambda t: t[0])

        best, best_dg, best_vis = None, 1e9, True
        if safe_cands:
            _, cand_g, _, cand_dg, _, _ = safe_cands[0]
            if cam is not None and self.gem_target is not None and \
                    np.linalg.norm((cand_g + cam) - self.gem_target) < 22.0:
                if cand_dg < self.gem_best_d - 12.0:
                    self.gem_best_d = cand_dg
                    self.gem_since = now
                elif self.gem_since is not None and now - self.gem_since > c.loot_giveup:
                    self.loot_giveup_pos = cand_g.copy()
                    safe_cands.pop(0)
                    self.gem_target = None
                    self.gem_since = None
                    self.gem_best_d = 1e9
            if safe_cands:
                _, best, _, best_dg, _, best_vis = safe_cands[0]

        walkthrough = False
        direct_walk = False
        aim_pt = None
        if best is not None:
            self.loot_dist = float(best_dg)
            clump_d = float(np.linalg.norm(focal - P)) if focal is not None else 1e9
            pull = c.gem_pull_free if (boss is None and clump_d > R + 40) else c.gem_pull
            if bold:
                pull = max(pull, c.bold_pull)
            elif safe_only:
                pull *= 0.75

            aim_pt = best
            eff_overshoot = 3.0 if best_dg < 24.0 else min(c.loot_overshoot, best_dg * 0.35)
            cand_aim = best + self._unit(best - P) * eff_overshoot
            oob = False
            if self._void_at(sc.void, cand_aim[None, :])[0] > 0:
                oob = True
            elif bounds is not None:
                L_b, R_b, T_b, B_b = bounds
                if (L_b is not None and cand_aim[0] < L_b + 10.0) or (R_b is not None and cand_aim[0] > R_b - 10.0) or \
                   (T_b is not None and cand_aim[1] < T_b + 10.0) or (B_b is not None and cand_aim[1] > B_b - 10.0):
                    oob = True

            if loot_first and not go_far and not loot_blocked:
                if not oob:
                    aim_pt = cand_aim
                walkthrough = True
                want = max(pull, 4.2) * self._unit(aim_pt - P)
                direct_walk = (boss is None and not self.zones and self.dash is None
                               and best_dg <= (280.0 if best_vis else 160.0) and here0 < 1.25)
                base_wt = (c.bold_bonus_gem if bold else c.bonus_gem) * 2.6
                loot_tag = "+loot1st!"
            else:
                if focal is not None and not go_far and not self.panic:
                    r = focal - P
                    d = float(np.linalg.norm(r))
                    u = self._unit(r)
                    t_pos = np.array([-u[1], u[0]])
                    side = float((best - P) @ t_pos)
                    if abs(side) > 25.0:
                        want_sign = 1 if side > 0 else -1
                        probes = np.array([P + want_sign * t_pos * 60.0, P - want_sign * t_pos * 60.0])
                        d_want, d_other = self.danger_at(sc, probes, E)
                        v_want = float(self._void_at(sc.void, probes[:1])[0])
                        if d_want <= d_other + 0.25 and d_want < 1.5 and v_want == 0:
                            self.orbit = want_sign
                            self.next_flip = max(self.next_flip, now + 2.5)
                            k = max(-1.0, min(1.0, (d - R) / 60.0))
                            want = (t_pos * self.orbit) + 1.4 * k * u
                elif focal is None and best_dg < 260.0:
                    want = np.zeros(2)        # vacuum nearby safe loot before running toward off-screen minimap enemies

                if best_dg <= c.loot_walkthrough_dist and here0 < 0.85 and not self.panic and not self.urgent:
                    walkthrough = True
                    if not oob:
                        aim_pt = cand_aim
                    want = 0.25 * want + max(pull, 3.0) * self._unit(aim_pt - P)
                    direct_walk = (len(sc.enemies) < 80 and boss is None and not self.zones
                                   and self.dash is None and best_dg <= (105.0 if best_vis else 75.0) and here0 < 0.6)
                else:
                    want += pull * self._unit(best - P)

                base_wt = (c.bold_bonus_gem if bold else c.bonus_gem) * (0.75 if safe_only else 1.0)
                loot_tag = "+loot!" if direct_walk else ("+gem" + ("!BOLD" if bold else ""))

            added_targets = []
            for _, g_pt, _, _, _, vis_pt in safe_cands:
                if all(np.linalg.norm(g_pt - prev_t) >= 45.0 for prev_t in added_targets):
                    if vis_pt:
                        cvis = int((np.linalg.norm(pts_valid[vis_bool] - g_pt, axis=1) <= c.loot_cluster_r).sum()) if vis_bool.any() else 0
                        wt = base_wt * (1.0 + 0.15 * min(cvis, 4))
                    else:
                        wt = 0.5 * base_wt
                    if len(added_targets) > 0:
                        wt *= 0.65
                    self.targets.append((g_pt.copy(), wt))
                    added_targets.append(g_pt)
                    if len(added_targets) >= c.grid_max_loot:
                        break
            mode += loot_tag
            if cam is not None:
                new_target = best + cam
                if self.gem_target is None or np.linalg.norm(new_target - self.gem_target) >= 22.0:
                    self.gem_since = now
                    self.gem_best_d = best_dg
                self.gem_target = new_target
            else:
                self.gem_target = None
                self.gem_since = None
                self.gem_best_d = 1e9
        else:
            self.gem_target = None
            self.gem_since = None
            self.gem_best_d = 1e9

        # chest: HIGH priority. Use remembered chests (including off-screen); actively go for them, moderately
        # dangerous paths are still taken (give up only when too crowded / the boss is on top of us).
        self.chest_mode = False
        self.chest_giveup_pos = None
        CH = getattr(sc, "chest_mem", None)
        if CH is None or not len(CH):
            CH = np.array([extra_target], float) if extra_target is not None else np.zeros((0, 2))
        if len(CH) and not go_far:
            chest_path_max_eff = min(c.chest_path_max, c.gem_path_max * 1.3) if low_hp_chest else c.chest_path_max
            order = np.argsort(np.linalg.norm(CH - P, axis=1))
            for j in order:
                ch = CH[j]
                if self._void_at(sc.void, ch[None, :])[0] > 0:
                    continue
                dc = float(np.linalg.norm(ch - P))
                n = int(min(dc, 360.0) // 40)
                pm = 0.0
                if n >= 1:
                    path = P[None, :] + (ch - P)[None, :] / max(dc, 1e-6) * (np.arange(1, n + 1) * 40.0)[:, None]
                    pm = float(self.danger_at(sc, path, E).max())
                if self.chest_since is None:
                    self.chest_since = now
                if now - self.chest_since > c.chest_giveup:
                    self.chest_giveup_pos = ch.copy()
                    self.chest_since = None
                    break
                if pm <= chest_path_max_eff:
                    want = 0.3 * want + c.chest_pull * self._unit(ch - P)
                    cdg = float(self.danger_at(sc, ch[None, :], E)[0])
                    self.targets.append((ch.copy(), c.bonus_chest + 0.6 * cdg))
                    mode += "+CHEST"
                    self.chest_mode = True
                else:                                  # path too fierce: pull gently, wait for enemies to thin out
                    want += 1.0 * self._unit(ch - P)
                    mode += "+chest?"
                break
        else:
            self.chest_since = None

        if len(E) > 0 or boss is not None or best is not None or self.chest_mode:
            self.sweep_since = now
        elif sc.minimap_dir is None and not go_far and cam is not None:
            self.sweep_since = self.sweep_since or now
            ctr_s = (self.combat_pos - cam) if self.combat_pos is not None else P.copy()
            w_s, h_s = sc.size
            x_lo, x_hi = 35.0, float(w_s) - 35.0
            y_lo, y_hi = 240.0, float(h_s) - 55.0
            if bounds is not None:
                L_b, R_b, T_b, B_b = bounds
                if L_b is not None:
                    x_lo = max(x_lo, float(L_b) + 35.0)
                if R_b is not None:
                    x_hi = min(x_hi, float(R_b) - 35.0)
                if T_b is not None:
                    y_lo = max(y_lo, float(T_b) + 35.0)
                if B_b is not None:
                    y_hi = min(y_hi, float(B_b) - 35.0)
                if x_lo > x_hi:
                    x_lo = x_hi = 0.5 * (x_lo + x_hi)
                if y_lo > y_hi:
                    y_lo = y_hi = 0.5 * (y_lo + y_hi)
                if L_b is not None and R_b is not None:
                    ctr_s[0] = 0.5 * (L_b + R_b) if self.combat_pos is None else float(np.clip(ctr_s[0], x_lo, x_hi))
                if T_b is not None and B_b is not None:
                    ctr_s[1] = 0.5 * (T_b + B_b) if self.combat_pos is None else float(np.clip(ctr_s[1], y_lo, y_hi))
            if now - self.sweep_since < 12.0:
                wp = ctr_s.copy()
                for _ in range(6):
                    ang = self.sweep_idx * (np.pi / 3.0)
                    wp = np.array([
                        float(np.clip(ctr_s[0] + 120.0 * np.cos(ang), x_lo, x_hi)),
                        float(np.clip(ctr_s[1] + 120.0 * np.sin(ang), y_lo, y_hi)),
                    ])
                    if np.linalg.norm(wp - P) < 32.0 or self._void_at(sc.void, wp[None, :])[0] > 0:
                        self.sweep_idx = (self.sweep_idx + 1) % 6
                    else:
                        break
                want = 1.8 * self._unit(wp - P)
                mode += "+sweep"
            elif np.linalg.norm(ctr_s - P) > 40.0:
                want = 1.4 * self._unit(ctr_s - P)
                mode += "+center"

        # ---------- big horde / boss / purple ring: plan on the cost grid ----------
        if self.chest_mode:
            direct_walk = False
            self.loot_dist = None
        if (not direct_walk) and (len(sc.enemies) >= c.grid_min_pts or boss is not None or self.zones or self.dash is not None):
            v, info = self._grid_dir(sc, now, E, go_far)
            mode += "+grid"
            if self.panic:
                mode += "!panic"
            return v, mode

        if direct_walk and aim_pt is not None and not self.chest_mode:
            u_aim = self._unit(aim_pt - P)
            if np.linalg.norm(u_aim) > 0.5:
                probe_pts = np.array([P + u_aim * 28.0, P + u_aim * 52.0])
                v_hit = float(self._void_at(sc.void, probe_pts).max())
                d_hit = float(self.danger_at(sc, probe_pts, E).max())
                if v_hit == 0.0 and d_hit < (1.45 if loot_first else 0.90):
                    self.prev = int(np.argmax(DIRS @ u_aim))
                    return u_aim.copy(), mode

        # ---------- danger per direction ----------
        look = np.array(c.look)
        look_w = np.array(c.look_w)
        pts = (P[None, None, :] + DIRS[:, None, :] * look[None, :, None]).reshape(-1, 2)   # (48,2)
        dang = self.danger_at(sc, pts, E).reshape(N_DIR, len(look))
        void_hit = self._void_at(sc.void, pts).reshape(N_DIR, len(look))
        dang = dang + c.w_void * void_hit * np.array([1.4, 1.0, 0.7])[None, :]
        danger = (dang * look_w[None, :]).sum(1)
        if self.chest_mode and not low_hp_chest:
            danger = danger * c.chest_danger_scale
        edge_near = bool(void_hit.any())

        # ---------- scoring ----------
        wn = float(np.linalg.norm(want))
        want_u = want / wn if wn > 1e-6 else np.zeros(2)
        A = 1.0 if not self.panic else 0.25   # surrounded -> mainly worry about escaping
        score = A * (DIRS @ want_u) * min(wn, 3.4 if (self.chest_mode or walkthrough) else 2.0) - danger
        if self.prev is not None:
            score[self.prev] += c.stick
            score[(self.prev + 1) % N_DIR] += c.stick * 0.5
            score[(self.prev - 1) % N_DIR] += c.stick * 0.5
        i = int(np.argmax(score))
        self.prev = i

        if edge_near:
            mode += "!edge"
        if self.panic:
            mode += "!panic"
        if self.zones:
            mode += "!ring"
        if self.dash is not None:
            mode += "!dash"
        if wn < 1e-3 and danger[i] < 0.05:    # nothing to do, no danger: stand still
            return None, mode
        return DIRS[i].copy(), mode
