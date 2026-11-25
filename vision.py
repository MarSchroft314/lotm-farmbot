"""Recognizes the game scene from a screenshot. All parameters are in a 400px-wide reference
coordinate space (images are resized to it), so it works at any emulator resolution."""
from dataclasses import dataclass, field
import os
import cv2
import numpy as np

REF_W = 400
HERE = os.path.dirname(os.path.abspath(__file__))
_TPL = {}


# FIXED black strip at the left/right edge (emulator/device bezels, e.g. the right edge of MuMu video): not the map boundary.
# The bot usually stays far from the map boundary, so the median of recent measurements = the fixed strip width.
_STRIP = {"L": 0, "R": 0}
_HIST = {"L": [], "R": []}
_HP_MAX_W = 70.0


def reset_strip():
    global _HP_MAX_W
    _STRIP["L"] = _STRIP["R"] = 0
    _HIST["L"].clear(); _HIST["R"].clear()
    _HP_MAX_W = 70.0


def load_tpl(name):
    """Template (cropped at the 400px-wide ref scale) in templates/<name>.png, None if missing."""
    if name not in _TPL:
        p = os.path.join(HERE, "templates", name + ".png")
        _TPL[name] = cv2.imread(p) if os.path.exists(p) else None
    return _TPL[name]


def match_tpl(ref_img, name, thr, roi=None):
    """Match a template on the ref image. Returns the center (x,y) or None."""
    tpl = load_tpl(name)
    if tpl is None:
        return None
    x0, y0 = 0, 0
    img = ref_img
    if roi is not None:
        x0, y0, x1, y1 = [int(v) for v in roi]
        img = ref_img[y0:y1, x0:x1]
    if img.shape[0] < tpl.shape[0] or img.shape[1] < tpl.shape[1]:
        return None
    r = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(r)
    if mx < thr:
        return None
    return (x0 + loc[0] + tpl.shape[1] / 2, y0 + loc[1] + tpl.shape[0] / 2)


@dataclass
class VisionCfg:
    # Play area (units: px in the 400-wide image). Excludes the HUD at the top and the joystick at the bottom.
    hud_bottom: float = 215          # HUD (HP, minimap, wave) lies above this line
    bottom_margin: float = 20        # skip the bottom strip (home bar)
    skill_btn: tuple = (320, 300)    # (x_min, height from bottom) region of the skill button + skill icons stacked down the right column
    player: tuple = (0.50, 0.465)    # player position as a ratio (x/W, y/H)
    # Health bars of normal enemies (orange) and boss (red, wide)
    bar_min_w: float = 8
    bar_max_w: float = 40
    boss_bar_min_w: float = 45
    # Next Wave button: search region (x_min, y_min, x_max, y_max) in ref coordinates, and minimum size
    nextwave_roi: tuple = (200, 100, 400, 260)
    nextwave_min_w: float = 35
    nextwave_min_h: float = 12
    # Minimap (center, radius) in ref coordinates
    minimap: tuple = (53, 165, 38)
    # HP bar in HUD (x0, x1, y) in ref coordinates
    hp_bar: tuple = (115, 186, 62)
    chest_thr: float = 0.55          # chest template match threshold (lowered from 0.62: light/dark backgrounds differ)


@dataclass
class Scene:
    scale: float                      # source image px / ref px
    size: tuple                       # (w, h) ref
    player: np.ndarray
    enemies: np.ndarray               # (n,2) positions of normal-enemy health bars (ref)
    boss: np.ndarray | None           # boss body position (ref) or None
    bullets: np.ndarray               # (n,2) bullets / dangerous objects
    gems: np.ndarray                  # (n,2) green experience gems
    next_btn: tuple | None            # center of the next wave button (ref)
    minimap_dir: np.ndarray | None    # unit direction toward off-screen enemies according to the minimap
    hp_frac: float | None
    hud_ok: bool                      # HUD is visible (not a menu/death screen)
    void: np.ndarray | None = None    # mask of black area beyond the map boundary (ref image, 255 = void)
    chest: tuple | None = None        # chest center (ref) if seen
    zones: list = field(default_factory=list)   # purple rings warning of a boss attack: (cx, cy, rx, ry)
    items: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))   # dropped coins / items (ref)
    track_gray: np.ndarray | None = None        # grayscale play-area image (1/2 ref) used to measure camera shift
    gems_mem: np.ndarray | None = None          # remembered XP + drops (including off-screen), ref screen coordinates
    bullet_dirs: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))   # flight direction of each bullet (0,0 = unknown)
    chest_src: str = ""               # 'tpl' (template match, reliable) or 'color' (wood color, needs stationary confirmation)
    bounds: tuple | None = None       # (L,R,T,B) remembered map boundary in screen coordinates (None = unknown)
    bullet_core: np.ndarray = field(default_factory=lambda: np.zeros(0, bool))   # bullet has a bright core (surely a bullet) vs only a dark red streak (maybe blood)
    fire: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))   # fireball candidates: (x, y, area); the bot filters them by motion
    mm_dots: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))   # each red minimap dot = 1 enemy (ref screen coordinates, may be off-screen)
    chest_mem: np.ndarray | None = None   # remembered/confirmed chest (including off-screen), ref screen coordinates
    gems_kinds: list = field(default_factory=list)   # kind ("xp" | "gold" | "heart") aligned with gems_mem
    hearts: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))   # red heart healing pickups (ref)
    skill_charge: float | None = None # Gale Volley purple ring fill ratio (0..1)
    skill_ready: bool = False         # True when Gale Volley ring is charged >= 90%
    gems_vis: np.ndarray | None = None  # bool mask aligned with gems_mem: True = seen this frame
    skill_pos: tuple | None = None    # detected center (x, y) in ref coords for bottom-right skill ring


def _components(mask, min_area=3):
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a >= min_area:
            yield x, y, w, h, a, cent[i]



def detect_hud(img, hsv, cfg):
    """Auto-detect the player's health bar and the minimap across emulators/DPIs."""
    h, w = img.shape[:2]
    hh, ss, vv = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    # health bar: solid wide red strip in the top-left corner (handles both DPI 320 and DPI 240 layouts)
    red = (((hh <= 8) | (hh >= 170)) & (ss > 110) & (vv > 110)).astype(np.uint8) * 255
    roi = np.zeros_like(red)
    roi[10:62, 52:220] = 255
    red = cv2.morphologyEx(red & roi, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 3)))
    hp = None
    for x, y, bw, bh, a, c in _components(red, 12):
        if bw >= 12 and 5 <= bh <= 26 and a >= 0.60 * bw * bh and (hp is None or bw > hp[2]):
            hp = (x, y, bw, bh)

    # minimap: circular radar in top-left corner with dark interior + centered white player dot (distinguishes from weapon circle below)
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (5, 5), 1.5)
    sub = gray[:260, :140]
    circles = cv2.HoughCircles(sub, cv2.HOUGH_GRADIENT, dp=1.2, minDist=28, param1=90, param2=20,
                               minRadius=20, maxRadius=52)
    mm = None
    if circles is not None:
        best_sc = -1e9
        best_c = None
        for cx, cy, cr in circles[0]:
            cx, cy, cr = float(cx), float(cy), float(cr)
            if not (65.0 <= cy <= 165.0 and cx < 100.0):
                continue
            r_in = max(8, int(round(cr - 4.0)))
            x0, x1 = max(0, int(cx - cr)), min(w, int(cx + cr + 1))
            y0, y1 = max(0, int(cy - cr)), min(h, int(cy + cr + 1))
            if x1 <= x0 or y1 <= y0:
                continue
            mask = np.zeros((h, w), np.uint8)
            cv2.circle(mask, (int(round(cx)), int(round(cy))), r_in, 255, -1)
            sub_m = mask[y0:y1, x0:x1] > 0
            area = int(sub_m.sum())
            if area < 50:
                continue
            sub_v = vv[y0:y1, x0:x1][sub_m]
            sub_s = ss[y0:y1, x0:x1][sub_m]
            sub_h = hh[y0:y1, x0:x1][sub_m]
            med_v = float(np.median(sub_v))
            if med_v >= 70.0:
                continue
            white_2d = (vv[y0:y1, x0:x1] > 205) & (ss[y0:y1, x0:x1] < 65) & sub_m
            n_w = int(white_2d.sum())
            if 2 <= n_w <= min(35, int(0.08 * area)):
                wys, wxs = np.nonzero(white_2d)
                wx = float(x0 + wxs.mean())
                wy = float(y0 + wys.mean())
                w_dist = float(np.hypot(wx - cx, wy - cy))
                if w_dist <= 0.45 * cr:
                    n_red = int((((sub_h <= 12) | (sub_h >= 168)) & (sub_s > 130) & (sub_v > 130)).sum())
                    sc = 20.0 * min(n_red, 8) + 15.0 * max(0.0, 1.0 - w_dist / (0.5 * cr)) + 8.0 * (1.0 - (cy - 65.0) / 100.0)
                    if sc > best_sc:
                        best_sc = sc
                        best_c = (cx, cy, cr)
        mm = best_c
    return hp, mm


def _detect_skill_info(hsv, w, h, skill_btn=(0.137, 0.168)):
    """Sample bottom-right skill ring across standard (DPI 320), video/full-ring (0.142, 0.159, 0.092), and compact (DPI 240) layouts. Returns (charge, ready, (cx, cy))."""
    cands = [
        (0.142, 0.159, 0.092),                  # calibrated REWRITE FATE ring on 9:16 BlueStacks Desktop
        (skill_btn[0], skill_btn[1], 0.086),    # standard DPI 320
        (0.082, 0.101, 0.056),                  # compact DPI 240 (e.g. BlueStacks 5 900x1600)
    ]
    best_charge = -1.0
    best_pos = (w - skill_btn[0] * w, h - skill_btn[1] * w)
    for bx, by, br in cands:
        cx = w - bx * w
        cy = h - by * w
        r = br * w
        lit = 0
        for k in range(36):
            ang = k * (2.0 * np.pi / 36.0)
            px = int(round(cx + r * np.cos(ang)))
            py = int(round(cy + r * np.sin(ang)))
            if 0 <= px < w and 0 <= py < h:
                patch = hsv[max(0, py - 1):min(h, py + 2), max(0, px - 1):min(w, px + 2)]
                if ((patch[:, :, 0] >= 110) & (patch[:, :, 0] <= 155) & (patch[:, :, 1] >= 45) & (patch[:, :, 2] >= 140)).any():
                    lit += 1
        chg = lit / 36.0
        if chg > best_charge:
            best_charge = chg
            best_pos = (float(cx), float(cy))
    best_charge = max(0.0, best_charge)
    return best_charge, best_charge >= 0.86, best_pos


def detect_skill_charge(hsv, w, h, skill_btn=(0.137, 0.168)):
    """Sample 36 angles along the Gale Volley circular ring in bottom-right corner. Returns (charge 0..1, ready bool)."""
    charge, ready, _ = _detect_skill_info(hsv, w, h, skill_btn=skill_btn)
    return charge, ready


def minimap_enemies(img, hsv, mm_c, player, cfg):
    """Read enemies from the minimap: red dot = enemy, white dot = player, rectangle frame = screen extent.
    Returns (enemy points in ref screen coordinates, minimap->screen magnification factor)."""
    h, w = img.shape[:2]
    if mm_c is None:
        return np.zeros((0, 2)), None
    mx, my, mr = mm_c
    hh, ss, vv = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    inner = np.zeros((h, w), np.uint8)
    cv2.circle(inner, (int(mx), int(my)), int(mr - 5), 255, -1)
    red = ((((hh <= 10) | (hh >= 170)) & (ss > 120) & (vv > 140)).astype(np.uint8) * 255) & inner
    white = (((vv > 215) & (ss < 60)).astype(np.uint8) * 255) & inner
    wy, wx = np.nonzero(white)
    if len(wx) < 2:
        return np.zeros((0, 2)), None
    pw = np.array([wx.mean(), wy.mean()])
    # rectangle frame of the screen extent: faint gray stroke, separated from the circular border by a smaller mask
    inner2 = np.zeros((h, w), np.uint8)
    cv2.circle(inner2, (int(mx), int(my)), int(mr - 9), 255, -1)
    line = (((vv > 45) & (vv < 150) & (ss < 90)).astype(np.uint8) * 255) & inner2
    line &= ~cv2.dilate(white | red, np.ones((3, 3), np.uint8))
    k = None
    best = 0
    for x, y, bw, bh, a, c in _components(line, 18):
        if 14 <= bh <= 64 and 7 <= bw <= 40 and 0.35 <= bw / bh <= 0.7 and bw * bh > best:
            best = bw * bh
            k = 0.5 * (w / bw + h / bh)
    if k is None:
        k = 17.5
    ys, xs = np.nonzero(red)
    pts = np.stack([xs, ys], axis=1).astype(float)
    if len(pts):
        pts = player + (pts - pw) * k
    # each red dot = 1 enemy: group pixels into dots, take the centroid -> screen coordinates (to count the swarm)
    dots = [player + (np.array(c) - pw) * k for x, y, bw, bh, a, c in _components(red, 2)]
    minimap_enemies.dots = np.array(dots, dtype=float).reshape(-1, 2)
    return pts, k


def find_chest(img, hsv, hud_bottom, cfg, player):
    """Chest: (1) template match; (2) fallback by WOOD COLOR (orange-brown H9-15, S125-215, V65-160) + shape.
    Method (2) does not depend on a sample image / lighting, but may confuse brown enemies, so the caller must confirm
    'stationary for a few frames' (ChestMemory) before going to collect it. Returns ((x,y) | None, 'tpl' | 'color' | '')."""
    h, w = img.shape[:2]
    roi = (0, hud_bottom, w, h - cfg.bottom_margin)
    p = match_tpl(img, "chest", cfg.chest_thr, roi=roi)
    if p is not None:
        return p, "tpl"
    hh, ss, vv = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    m = ((hh >= 9) & (hh <= 15) & (ss >= 125) & (ss <= 215) & (vv >= 65) & (vv <= 160)).astype(np.uint8) * 255
    m[: int(hud_bottom)] = 0
    m[h - cfg.bottom_margin:] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    best, bd = None, 1e9
    for x, y, bw, bh, a, c in _components(m, 60):
        if 10 <= bw <= 34 and 7 <= bh <= 24 and a >= 0.45 * bw * bh:
            d = float(np.hypot(c[0] - player[0], c[1] - player[1]))
            if d < bd:
                best, bd = (float(c[0]), float(c[1])), d
    return (best, "color") if best is not None else (None, "")


def analyze(bgr: np.ndarray, cfg: VisionCfg = VisionCfg()) -> Scene:
    H0, W0 = bgr.shape[:2]
    s = W0 / REF_W
    img = cv2.resize(bgr, (REF_W, int(round(H0 / s))), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    B, G, R = [img[:, :, i].astype(np.int16) for i in range(3)]

    hp_box, mm_c = detect_hud(img, hsv, cfg)
    hud_bottom = (mm_c[1] + mm_c[2] + 6) if mm_c else cfg.hud_bottom
    hud_bottom = min(max(hud_bottom, 150), 260)
    play = np.zeros((h, w), np.uint8)
    play[int(hud_bottom): h - int(cfg.bottom_margin), :] = 255
    play[h - int(cfg.skill_btn[1]):, int(cfg.skill_btn[0]):] = 0
    play[:int(hud_bottom) + 80, 335:] = 0            # potion in the top right column
    player = np.array([cfg.player[0] * w, cfg.player[1] * h])

    # --- fixed black strip at the left/right edge: cut it out of the play area (so it is not mistaken for a map boundary / wall) ---
    black0 = ((hsv[:, :, 2] <= 20).astype(np.uint8)) & (play > 0)
    colN = np.maximum((play > 0).sum(axis=0), 1)
    colF = np.convolve(black0.sum(axis=0) / colN, np.ones(9) / 9.0, mode="same")   # smoothing: HUD icons / bright borders do not break the strip
    bR = 0
    while bR < w // 3 and colF[w - 1 - bR] >= 0.4:
        bR += 1
    bL = 0
    while bL < w // 3 and colF[bL] >= 0.4:
        bL += 1
    for key, b in (("R", bR), ("L", bL)):
        hist = _HIST[key]
        hist.append(b)
        del hist[:-60]
        _STRIP[key] = int(np.percentile(hist, 30)) if len(hist) >= 12 else 0   # 30th percentile of 60 frames: a real map boundary only RAISES the measurement so it does not skew it; noisy frames do not make it 0
    if _STRIP["R"] >= 8:
        play[:, w - _STRIP["R"] - 6:] = 0
    if _STRIP["L"] >= 8:
        play[:, : _STRIP["L"] + 6] = 0
    loot_play = play.copy()
    cv2.ellipse(loot_play, (int(player[0]), int(player[1])), (12, 18), 0, 0, 360, 0, -1)
    heart_play = loot_play.copy()
    # Mask out player's maroon hat and coat so low-HP heart scans don't chase the character's head
    cv2.ellipse(heart_play, (int(player[0]), int(player[1] - 16)), (26, 46), 0, 0, 360, 0, -1)

    # --- normal enemy health bars: bright orange ---
    hh, ss, vv = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    orange = ((hh >= 8) & (hh <= 24) & (ss > 150) & (vv > 170)).astype(np.uint8) * 255
    red = (((hh <= 8) | (hh >= 170)) & (ss > 140) & (vv > 95)).astype(np.uint8) * 255
    orange &= play
    red &= play
    kern = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1))
    orange = cv2.morphologyEx(orange, cv2.MORPH_CLOSE, kern)
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, kern)

    # In dense clusters the health bar is only 1px so bars cannot be separated: use the (noise-filtered) orange pixels directly
    # as an enemy "point cloud". Each point is offset down ~12px (the body below the health bar).
    og = cv2.morphologyEx(orange, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 1)))
    ys, xs = np.nonzero(og)
    enemies = [(x, y + 12.0) for x, y in zip(xs[::2], ys[::2])]
    # Lone enemy / nearly empty health bar: the red part is very short but the health bar background is always solid black.
    dark = ((vv < 24) & (ss < 200)).astype(np.uint8) * 255 & play
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1)))
    for x, y, bw, bh, a, c in _components(dark, 20):
        if 2 <= bh <= 6 and 14 <= bw <= 40 and a >= 0.7 * bw * bh and bw >= 3 * bh:
            for k in range(3):
                enemies.append((x + bw * (0.25 + 0.25 * k), y + bh / 2 + 12.0))
    # --- boss: red health bar (the red part shrinks as health drops) on a dark background, ~82px wide in total ---
    boss = None
    best = 0
    for x, y, bw, bh, a, c in _components(red, 6):
        if 5 <= bh <= 8 and bw >= 14 and bw >= 2 * bh and y > hud_bottom:
            x1 = min(w, x + 82)
            row = hsv[y: y + bh, x + bw: x1, 2]
            dark = (row < 130).mean() if row.size else 1.0
            bright = float(hsv[y: y + bh, x: x + bw, 2][red[y: y + bh, x: x + bw] > 0].mean())   # blood stains on the floor are darker than a real health bar
            if bright >= 130 and (bw >= cfg.boss_bar_min_w or bh >= 5 or dark > 0.35) and a > best:
                best = a
                boss = np.array([x + 41.0, y + 65.0])
    bar_enemies = enemies
    minimap_enemies.dots = np.zeros((0, 2))
    mm_pts, mm_k = minimap_enemies(img, hsv, mm_c, player, cfg)
    mm_dots = minimap_enemies.dots
    if mm_k is not None:
        enemies = [tuple(p) for p in mm_pts]
    # --- bullets: pink / dark red darts. Far from the player the map gets darker (V only 60-120) so the brightness threshold is low;
    #     in return, dark areas require very high saturation to avoid confusion with blood/red clothing. ---
    pink = ((((hh >= 156) & (hh <= 179)) & (((ss > 140) & (vv > 85)) | ((ss > 190) & (vv > 55))))
            .astype(np.uint8) * 255) & play
    pink = cv2.morphologyEx(pink, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    bullets, bullet_dirs, bullet_core = [], [], []
    core = ((vv > 175) & ((ss < 190) | (vv > 215))).astype(np.uint8)       # dart head: bright core
    nlab, lab, bst, bct = cv2.connectedComponentsWithStats(pink, connectivity=8)
    for i in range(1, nlab):
        x, y, bw, bh, a = [int(v) for v in bst[i]]
        if a < 6 or bw > 34 or bh > 34 or min(bw, bh) < 4:       # thin red health bars / large blood stains are rejected
            continue
        sub = lab[y:y + bh, x:x + bw] == i
        d = np.zeros(2)
        cm = core[y:y + bh, x:x + bw] & sub
        if cm.sum() >= 3:
            cy_, cx_ = np.nonzero(cm)
            head = np.array([x + cx_.mean(), y + cy_.mean()])
            v = head - bct[i]                                       # from dark tail to bright head = flight direction
            n = np.linalg.norm(v)
            if n > 2.0:
                d = v / n
        bullets.append(head if cm.sum() >= 3 else bct[i])
        bullet_dirs.append(d)
        bullet_core.append(bool(cm.sum() >= 3))
    # --- experience: teal-blue diamonds + merged XP piles ---
    teal = ((hh >= 66) & (hh <= 96) & (ss > 110) & (vv > 55)).astype(np.uint8) * 255
    teal &= loot_play
    gems = []
    nlab_g, lab_g, gst, gct = cv2.connectedComponentsWithStats(teal, connectivity=8)
    for i in range(1, nlab_g):
        x, y, bw, bh, a = [int(v) for v in gst[i]]
        if a < 8:
            continue
        if 3 <= bw <= 16 and 3 <= bh <= 18 and 0.5 <= bw / bh <= 2.0 and a >= 0.4 * bw * bh:
            gems.append(gct[i])
        elif bw <= 52 and bh <= 52 and (bw > 16 or bh > 18) and a >= 35 and a >= 0.25 * bw * bh:
            comp = lab_g[y:y + bh, x:x + bw] == i
            for ty in range(0, bh, 10):
                for tx in range(0, bw, 10):
                    sub = comp[ty:ty + 10, tx:tx + 10]
                    if int(sub.sum()) >= 10:
                        cy_, cx_ = np.nonzero(sub)
                        gems.append(np.array([x + tx + float(cx_.mean()), y + ty + float(cy_.mean())]))
    bar_pts = np.asarray(bar_enemies, float).reshape(-1, 2)
    # --- dropped items (gold coins: both round face-on and narrow spinning oval) ---
    coin = ((hh >= 16) & (hh <= 26) & (ss > 100) & (ss < 235) & (vv > 60) & (vv < 195)).astype(np.uint8) * 255
    coin &= loot_play
    coin = cv2.morphologyEx(coin, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2, 2)))
    items = []
    for x, y, bw, bh, a, c in _components(coin, 14):
        if 3 <= bw <= 13 and 5 <= bh <= 13 and 0.35 <= bw / bh <= 1.35 and a >= 0.62 * bw * bh:
            if len(bar_pts) and float(np.linalg.norm(bar_pts - c, axis=1).min()) < 22.0:
                continue
            items.append(c)
    # --- healing pickups (red hearts): round/compact red blocks, avoiding narrow health bars & bright darts ---
    heart_m = (((hh <= 6) | (hh >= 170)) & (ss > 140) & (ss < 235) & (vv > 70) & (vv < 195)).astype(np.uint8) * 255 & heart_play
    hearts = []
    for x, y, bw, bh, a, c in _components(heart_m, 36):
        if 8 <= bw <= 15 and 7 <= bh <= 15 and 0.75 <= bw / bh <= 1.35 and a >= 0.56 * bw * bh:
            if len(bar_pts) and float(np.linalg.norm(bar_pts - c, axis=1).min()) < 24.0:
                continue
            hearts.append(c)
    # --- fireballs (Fire Spirit...): small bright orange blobs. Candidates only: a real fireball must MOVE fast (checked by BulletFilter),
    #     coins / torches / stationary background fire are rejected there. The character's own spell glow (large orange ring) is rejected as too large. ---
    fire_m = ((((hh >= 3) & (hh <= 28) & (ss >= 100) & (vv >= 200)).astype(np.uint8)) * 255) & play
    fire_m = cv2.morphologyEx(fire_m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    fire = [(c[0], c[1], a) for x, y, bw, bh, a, c in _components(fire_m, 12) if max(bw, bh) <= 48 and a <= 560]
    fire = sorted(fire, key=lambda t: -t[2])[:14]
    # --- Next Wave button: large green block in the top right corner ---
    x0, y0, x1, y1 = 190, 60, REF_W, int(hud_bottom + 90)
    roi = np.zeros((h, w), np.uint8)
    roi[y0:y1, x0:x1] = 255
    gbtn = ((hh >= 45) & (hh <= 90) & (ss > 90) & (vv > 110)).astype(np.uint8) * 255 & roi
    gbtn = cv2.morphologyEx(gbtn, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
    next_btn = None
    bestA = 0
    for x, y, bw, bh, a, c in _components(gbtn, 50):
        if bw >= cfg.nextwave_min_w and bh >= cfg.nextwave_min_h and a > bestA:
            next_btn = (x + bw / 2, y + bh / 2)
            bestA = a
    # --- minimap: red/orange dots = enemies ---
    mx, my, mr = mm_c if mm_c else cfg.minimap
    mm = np.zeros((h, w), np.uint8)
    cv2.circle(mm, (int(mx), int(my)), int(mr - 4), 255, -1)
    dots = (((hh <= 20) | (hh >= 170)) & (ss > 140) & (vv > 140)).astype(np.uint8) * 255 & mm
    ys, xs = np.nonzero(dots)
    minimap_dir = None
    if len(xs) >= 3:
        v = np.array([xs.mean() - mx, ys.mean() - my])
        n = np.linalg.norm(v)
        if n > 3:
            minimap_dir = v / n
    # --- HP ---
    global _HP_MAX_W
    hud_ok = hp_box is not None or mm_c is not None
    hp_frac = None
    if hp_box is not None:
        if hp_box[2] <= 125:
            _HP_MAX_W = max(_HP_MAX_W, float(hp_box[2]))
        hp_frac = min(1.0, hp_box[2] / _HP_MAX_W)

    # --- map boundary: wide solid black area (V<=14). The darkest floor is still V~30 so there is no confusion. ---
    void = ((vv <= 14).astype(np.uint8) * 255) & play
    void = cv2.morphologyEx(void, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    void = cv2.dilate(void, np.ones((7, 7), np.uint8))     # also swallow the purple line at the edge
    # --- chest ---
    chest, chest_src = find_chest(img, hsv, hud_bottom, cfg, player)

    # --- purple & crimson ring warnings of a boss attack (hollow ellipse; Planner gates via boss_recent < 5s) ---
    pm = ((hh >= 128) & (hh <= 150) & (ss > 70) & (vv > 110)).astype(np.uint8) * 255 & play
    pm = cv2.dilate(pm, np.ones((3, 3), np.uint8))
    zones = []
    for x, y, bw, bh, a, c in _components(pm, 300):
        if 55 <= bw <= 160 and 38 <= bh <= 115 and 1.1 <= bw / bh <= 2.0 and 0.08 <= a / (bw * bh) <= 0.55:
            zones.append((x + bw / 2.0, y + bh / 2.0, bw / 2.0, bh / 2.0))
    rz_play = play.copy()
    cv2.ellipse(rz_play, (int(player[0]), int(player[1] - 10)), (22, 34), 0, 0, 360, 0, -1)
    rm = (((hh <= 8) | (hh >= 168)) & (ss >= 80) & (vv >= 62) & (vv <= 185)).astype(np.uint8) * 255 & rz_play
    rm = cv2.dilate(rm, np.ones((5, 5), np.uint8))
    for x, y, bw, bh, a, c in _components(rm, 350):
        if 75 <= bw <= 165 and 55 <= bh <= 125 and 0.9 <= bw / bh <= 1.8 and 0.08 <= a / (bw * bh) <= 0.48:
            zones.append((x + bw / 2.0, y + bh / 2.0, bw / 2.0, bh / 2.0))

    # --- grayscale play-area image (downscaled) to measure camera shift between 2 frames -> remember dropped item positions ---
    ty0, ty1 = int(hud_bottom) + 8, h - 150
    tg = None
    if ty1 - ty0 > 120:
        tg = cv2.resize(cv2.cvtColor(img[ty0:ty1, :], cv2.COLOR_BGR2GRAY), None, fx=0.5, fy=0.5,
                        interpolation=cv2.INTER_AREA).astype(np.float32)
        # character + skill effects stay still on screen (do not drift with the background) -> mask them out so they do not skew the measurement
        cv2.circle(tg, (int(player[0] / 2), int((player[1] - ty0) / 2)), 24, float(tg.mean()), -1)

    arr = lambda l: np.array(l, dtype=float).reshape(-1, 2)
    sc = Scene(s, (w, h), player, arr(enemies), boss, arr(bullets), arr(gems), next_btn,
               minimap_dir, hp_frac, hud_ok, void, chest, zones, arr(items), tg)
    sc.bullet_dirs = arr(bullet_dirs)
    sc.chest_src = chest_src
    sc.mm_dots = mm_dots
    sc.fire = np.array(fire, dtype=float).reshape(-1, 3)
    sc.bullet_core = np.array(bullet_core, dtype=bool)
    sc.hearts = arr(hearts)
    if hud_ok:
        sc.skill_charge, sc.skill_ready, sc.skill_pos = _detect_skill_info(hsv, w, h)
    else:
        sc.skill_charge, sc.skill_ready, sc.skill_pos = None, False, None
    return sc


def draw_debug(bgr, sc: Scene):
    out = cv2.resize(bgr, (REF_W, int(round(bgr.shape[0] / sc.scale))), interpolation=cv2.INTER_AREA)
    cv2.circle(out, tuple(int(v) for v in sc.player), 6, (255, 255, 255), 1)
    for e in sc.enemies:
        if 0 <= e[0] < out.shape[1] and 0 <= e[1] < out.shape[0]: cv2.circle(out, tuple(int(v) for v in e), 2, (0, 165, 255), -1)
    for b in sc.bullets: cv2.circle(out, tuple(int(v) for v in b), 6, (255, 0, 255), 1)
    for g in sc.gems: cv2.circle(out, tuple(int(v) for v in g), 6, (0, 255, 0), 1)
    for g in sc.items: cv2.circle(out, tuple(int(v) for v in g), 6, (0, 215, 255), 1)
    for h_pt in getattr(sc, "hearts", []): cv2.circle(out, tuple(int(v) for v in h_pt), 6, (120, 80, 255), 1)
    if sc.gems_mem is not None:                       # remembered items: blue dot at the edge if off-screen
        for g in sc.gems_mem:
            x = min(max(g[0], 4), out.shape[1] - 5); y = min(max(g[1], 230), out.shape[0] - 5)
            cv2.circle(out, (int(x), int(y)), 3, (255, 200, 0), -1)
    if sc.boss is not None: cv2.circle(out, tuple(int(v) for v in sc.boss), 25, (0, 0, 255), 2)
    if sc.next_btn: cv2.rectangle(out, (int(sc.next_btn[0]) - 25, int(sc.next_btn[1]) - 10),
                                  (int(sc.next_btn[0]) + 25, int(sc.next_btn[1]) + 10), (0, 255, 0), 2)
    if sc.void is not None and sc.void.any():
        ov = out.copy(); ov[sc.void > 0] = (180, 60, 180)
        out = cv2.addWeighted(ov, 0.45, out, 0.55, 0)
    for zx, zy, zrx, zry in sc.zones:
        cv2.ellipse(out, (int(zx), int(zy)), (int(zrx), int(zry)), 0, 0, 360, (255, 0, 255), 2)
    if sc.chest is not None:
        cv2.rectangle(out, (int(sc.chest[0]) - 20, int(sc.chest[1]) - 16),
                      (int(sc.chest[0]) + 20, int(sc.chest[1]) + 16), (0, 215, 255), 2)
    sk = "SK=RDY" if sc.skill_ready else (f"SK={int(sc.skill_charge*100)}%" if sc.skill_charge is not None else "SK=-")
    txt = f"E{len(sc.enemies)} B{len(sc.bullets)} G{len(sc.gems)} hp={sc.hp_frac and round(sc.hp_frac,2)} {sk}"
    cv2.putText(out, txt, (5, 235), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
    return out


# ---------------------------------------------------------------------------
# Windows / menus: detect wide "pill" buttons by color
# ---------------------------------------------------------------------------
def _pills(ref, lo, hi, min_w=0.55, h_rng=(0.025, 0.10)):
    """Wide buttons of the same color (BGR lo..hi). Returns a list of (cx, cy, w, h) in ref coordinates, sorted by y."""
    h, w = ref.shape[:2]
    raw = cv2.inRange(ref, np.array(lo, np.uint8), np.array(hi, np.uint8))
    m = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (31, 17)))
    out = []
    for x, y, bw, bh, a, c in _components(m, 200):
        raw_fill = float((raw[y:y + bh, x:x + bw] > 0).mean())   # real button: color fills it solidly; noisy background is sparse
        if bw >= min_w * w and h_rng[0] * h <= bh <= h_rng[1] * h and a >= 0.6 * bw * bh and raw_fill >= 0.45:
            out.append((x + bw / 2, y + bh / 2, bw, bh))
    return sorted(out, key=lambda r: r[1])


@dataclass
class Screen:
    revive: tuple | None       # green "WATCH AD TO REVIVE" button (never clicked)
    giveup: tuple | None       # brown "GIVE UP" button (or any brown button)
    gold: tuple | None         # large gold button (BEGIN AT WAVE 1 / CONTINUE ...)
    leave: tuple | None        # button matching templates/leave.png (if present)
    scale: float
    pick: tuple | None = None  # upgrade card to click on the "WAVE n CLEARED" screen (booster)
    pick_name: str = ""
    n_cards: int = 0
    @property
    def any(self):
        return any(v is not None for v in (self.revive, self.giveup, self.gold, self.leave, self.pick)) or self.n_cards >= 3


CARD_KINDS = ("health", "damage", "crit", "critdmg")


def _card_kind(hue):
    """Classify a card by its dominant color: health red, damage orange, crit yellow, critdmg purple."""
    if hue >= 155 or hue <= 4:
        return "health"
    if 5 <= hue <= 15:
        return "damage"
    if 16 <= hue <= 32:
        return "crit"
    if 105 <= hue <= 152:
        return "critdmg"
    return "?"


def find_booster(ref, prefer=("health",)):
    """Screen to choose 1 of 4 cards (2x2) after clearing wave 10/20/...:
    HEALTH red / DAMAGE orange / CRIT CHANCE yellow / CRIT DAMAGE purple. A card = large saturated block on a nearly black background.
    Returns (center of the chosen card, name, number of cards). Fewer than 3 cards => (None, '', n)."""
    h, w = ref.shape[:2]
    hsv = cv2.cvtColor(ref, cv2.COLOR_BGR2HSV)
    m = ((hsv[:, :, 1] > 90) & (hsv[:, :, 2] > 55) & (hsv[:, :, 2] < 215)).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cards = []
    for x, y, bw, bh, a, c in _components(m, int(0.02 * w * h)):
        if 0.30 * w <= bw <= 0.52 * w and 0.12 * h <= bh <= 0.30 * h and a >= 0.55 * bw * bh:
            sub = hsv[y + bh // 5: y + 4 * bh // 5, x + bw // 6: x + 5 * bw // 6].reshape(-1, 3)
            sub = sub[sub[:, 1] > 90]
            if len(sub) == 0:
                continue
            red = float(np.mean((sub[:, 0] >= 155) | (sub[:, 0] <= 4)))
            hue = np.median(np.where(sub[:, 0] > 150, sub[:, 0] - 180, sub[:, 0])) % 180
            kind = "health" if red > 0.5 else _card_kind(hue)
            cards.append((x + bw / 2.0, y + bh / 2.0, kind))
    if len(cards) < 3:
        return None, "", len(cards)
    order = list(prefer) + [k for k in CARD_KINDS if k not in prefer]
    for k in order:
        for cx, cy, kind in cards:
            if kind == k:
                return (cx, cy), kind, len(cards)
    cx, cy, kind = sorted(cards, key=lambda t: (t[1], t[0]))[0]
    return (cx, cy), "first card", len(cards)


def classify_screen(bgr, cfg: VisionCfg = VisionCfg(), prefer=("health",)) -> Screen:
    H0, W0 = bgr.shape[:2]
    s = W0 / REF_W
    ref = cv2.resize(bgr, (REF_W, int(round(H0 / s))), interpolation=cv2.INTER_AREA)
    rev = _pills(ref, (106, 131, 117), (166, 191, 177))           # gray-green (136,161,147)
    brown = _pills(ref, (15, 30, 38), (42, 52, 64))               # dark brown RGB(48,40,27); gray floor has B>R so it is not matched
    gold = [g for g in _pills(ref, (80, 140, 170), (140, 200, 228), h_rng=(0.025, 0.135)) if g[1] > 0.5 * ref.shape[0]]
    revive = rev[0][:2] if rev else None
    giveup = None
    if brown:
        if revive is not None:   # the brown button sits right above the green button
            hh_ = ref.shape[0]
            above = [b for b in brown if 0.04 * hh_ < revive[1] - b[1] < 0.12 * hh_]
            giveup = above[-1][:2] if above else None
        else:
            giveup = brown[-1][:2]
    if revive is not None and giveup is None:
        giveup = (revive[0], revive[1] - 0.075 * ref.shape[0])   # fallback based on the layout ratio
    leave = match_tpl(ref, "leave", 0.7)
    pick, pname, ncards = find_booster(ref, prefer)
    if pick is not None:                      # card selection screen: ignore all other buttons
        return Screen(None, None, None, None, s, pick, pname, ncards)
    return Screen(revive, giveup, gold[-1][:2] if gold else None, leave, s, None, "", ncards)
