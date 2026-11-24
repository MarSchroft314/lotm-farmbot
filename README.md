# LOTM farming bot (MuMu / adb)

## Setup
1. Python 3.10+, `adb` (platform-tools) and: `pip install opencv-python numpy`
2. MuMu: enable ADB, `adb connect 127.0.0.1:16384` (check with `adb devices`). Requires Android 10+ (MuMu 12 is Android 12).
3. **Set MuMu to portrait 720x1280, DPI 320, 2 CPU cores / 2 GB RAM** — high resolution is the number one cause of lag.

## Usage
```
python bot.py calibrate      # while in a match: check debug_out.png
python bot.py run -s 127.0.0.1:16384
python bot.py snap           # save a screenshot to send an unknown window to the dev
```
Stop: Ctrl+C. Do not click into the cmd window while the bot is running.

## What the bot does
- Does not pick upgrades; presses **Next Wave** automatically as soon as the green button appears (moves away from the enemy cluster first, waiting at most 5s).
- Picks up **chests** (templates/chest.png), green **XP** and orange **coins**. This version also sees items far away / at the screen edge (the map gets darker
  with distance, so they used to be missed) and **remembers the position of items that drifted off-screen** (by measuring camera drift between frames), then returns to pick them up
  when the path there is safe.
- **Dodges the mage's darts** by their *flight path* (direction taken from the dart's bright head/dark tail), not just the bullet point.
- **Avoids the map edge**: the black area beyond the edge is penalized very heavily when choosing a direction; if pinned between the edge and enemies, it slides along the edge.
- **Death**: YOU FELL window -> press GIVE UP (never presses watch-ad) -> next window -> BEGIN AT WAVE 1.
- **Boss**: dodges the purple warning ring (remembered 2s longer because spikes appear afterwards), dodges the boss's dash path, keeps R_boss distance.
- The LEAVE window (yellow button) is recognized.
- Each run prints the seconds survived and the number of Next Wave presses.

## Reducing lag
- adb commands are ack-counted: the command queue is never flooded (the old version spammed `input motionevent` 8 times/second).
- Commands are sent only when the direction changes (16 directions), at most 1 command / 0.3s. Captures ~4 frames/second (`tick` in config.json).
- Automatically disables cmd QuickEdit and lowers the process priority (Windows).
- Still heavy: raise `tick` to 0.35 and `move_interval` to 0.4.

## Play style (`"style"` in config.json)
| style | item pickup | dodging |
|---|---|---|
| `safe` | less risky | safest |
| `balanced` (default) | picks up more than the old version, gets hit less | balanced |
| `greedy` | picks up the most (goes right up to the enemy crowd to collect) | gets hit more |
In simulation (chasing enemies + mages shooting + XP drops), `balanced` picks up 84% of dropped XP versus 55% for the old version once the enemy crowd is cleared,
and the number of hits taken drops sharply. The simulation is only for relative comparison, not real game figures.

## Tuning
- `planner.py` (`PlanCfg`, `PRESETS`): `w_line` (fear of dart flight paths), `gem_pull` (eagerness to pick up items), `w_void` (fear of the edge), `R_horde`, `R_boss`, `w_enemy`, `panic_dens`.
- `unknown_*.png`: images the bot saves by itself when it meets an unknown screen.

## Chests (v3)
- Two-layer detection: the `templates/chest.png` template (reliable) + a fallback on **orange-brown wood color** (must stay still for 3 frames before it is trusted, to avoid confusing it with brown enemies).
- **Marked by world coordinates** (`ChestMemory` in tracker.py): a chest that drifts off-screen is still remembered and the bot returns to take it.
- **+CHEST** mode (shown in the log): strong pull, fears enemies ~45% less, moderately dangerous paths are still taken. If chasing for more than 14s without reaching it, gives up for 25s (`chest_giveup`).
- Tune in `PlanCfg`: `chest_pull`, `chest_path_max`, `chest_danger_scale`, `chest_giveup`. The log prints `chests=N` (a * means currently visible on screen).

## Card choice after wave 10/20/30 (v4)
- "WAVE n CLEARED" screen (4 cards: DAMAGE / HEALTH / CRIT CHANCE / CRIT DAMAGE): the bot recognizes the 4 cards by color and taps the chosen one.
- Default is **health**. Change it in config.json: `"booster": "health" | "damage" | "crit" | "critdmg"`. If the desired card is missing, it picks in the order health > damage > crit > critdmg.
- Unrecognized screen: captures progressively less often (1s -> 3s) to go easy on the machine, and saves `unknown_*.png`.

## Big hordes / not getting cornered (v5)
- **Map edge memory** (`MapBounds` in tracker.py): the 4 map edges in world coordinates, even after they have drifted off-screen.
- **Cost-grid planning** (`_grid_dir` in planner.py), enabled automatically when there are many enemies (`grid_min_pts`), a boss or a purple ring (the log shows `+grid`):
  picks the most open destination cell (away from the horde, away from walls, avoiding corners, leaning toward the map center), then follows the path with the fewest enemies (Dijkstra), so the old pattern of "running to a locally empty spot and cornering itself" is gone.
  Picking up XP and chests are also rewards in the same cost map.
- Simulation (growing horde, narrow map): survives ~20-30% longer and time stuck in corners drops sharply compared with the 16-direction version.
- Tune in `PlanCfg`: `w_wall`, `w_corner`, `w_goal_near`, `w_goal_big`, `w_center`, `grid_min_pts`.

## Auto skill (v6)
- The skill is the round button at the bottom right. The bot presses it when: **wave >= `skill_min_wave`** (default 9 = after wave 8), there are **>= `skill_min_enemies`** enemies
  within `skill_radius` (counting red minimap dots, each dot = 1 enemy) and **`skill_cooldown`** seconds have passed since the last press.
- The wave is estimated as `start_wave` + the number of Next Wave presses by the bot. If you start the bot mid-run, set `start_wave` to the current wave.
- The `skill_btn` position = [distance from the right edge, distance from the bottom edge] measured against the screen width. Adjust if the tap is off. Disable: `"skill_enabled": false`.
- Pressing the skill releases the joystick for ~0.7s (adb has no multi-touch).

## Fixed black strip at the screen edge (v6.1)
- Some emulators/devices have a fixed black strip on the right (or left) edge. Version v6 treated it as "void beyond the map", so the bot got pushed into corners,
  dodged wrongly and stood still. Now `vision.py` measures the width of the black strip itself (median of the last 31 frames, `reset_strip()` at the start of a run) and crops it out of the play area.

## Fixing misdetections (v6.2)
- **Blood stains on the floor were treated as bullets** -> the bot constantly panicked (`!panic`), ran to corners and ignored XP. Now dark red stains with no bright core
  that stay still in world coordinates between 2 frames are excluded (`BulletFilter` in tracker.py).
- **Skill icons in the right column** (lightning, skull) were treated as bullets: the exclusion zone was enlarged (`skill_btn` = (320, 300)) and the potion in the upper right column is excluded.
- **Blood stains were treated as a boss** (making the bot switch on grid mode + dodging): the boss health bar must be bright (V >= 130).
- Fixed black strip: take the 30th percentile of the last 60 frames (the real map edge does not skew the measurement).

## Bold mode at low waves (v6.3)
Below wave `bold_below_wave` (default 16; 0 = off) enemies are weak so the bot dares to pick up XP/items right next to the horde: enemy danger is multiplied by `bold_enemy_scale` (0.5),
XP only needs to be `bold_gem_safe` (22px) from enemies, it tolerates paths with danger up to `bold_gem_path_max`, pull `bold_pull`, bonus for a destination cell with XP `bold_bonus_gem`.
Bullets, boss and purple rings still count in full. The log shows `+gem!BOLD`. The wave is computed as for the skill: `start_wave` + number of Next Wave presses.

## Dodging and movement (v7)
Based on 3 videos of waves 18-20. Note: the orange ring, purple ripple and green streak in the videos are **the character's own skills**, not treated as danger.
- **Bullet tracking between frames** (`BulletFilter`): measures the real flight direction and speed, dodges sideways off the flight path. Stationary pink objects (hearts, corpses, dropped items) are excluded;
  bullets with unknown direction only count within `unknown_reach` = 200px and at 45% weight (`unknown_w`) -> fewer false panics (number of `!panic` frames down ~40%).
- **Fireballs** (Fire Spirit): small bright orange blobs, only recognized when they **move fast** between 2 frames (stationary coins and torches are excluded).
- **Melee**: adds close-range danger around enemies (`w_contact`, `sigma_contact`) -> keeps distance from melee attacks.
- **Urgent reaction** (`pl.urgent`): a bullet heading toward us within 130px or being heavily surrounded -> sends the joystick command immediately (ignoring the `move_interval` spacing, but still waiting for the previous command to finish) and the loop runs twice as fast.
- **Anti-stuck**: if the joystick is pushed for ~1s and the background barely drifts -> remembers that spot as an obstacle for 25s (`ObstacleMemory`, treated as a wall), slides sideways for 0.9s toward the less dangerous side, log `STUCK -> remember obstacle`.

## Running several windows / accounts (v7.1)
The play logic is unchanged. Each MuMu window = 1 separate bot process (states do not mix).
1. Open several MuMu windows, all 720x1280. Serials are usually 127.0.0.1:16384, 16416, 16448... (see `adb devices`).
2. Edit `multi.json`: each instance has a `name`, a `serial` and a `config` section that overrides `config.json` (e.g. `start_wave`, `tick`).
3. `python run_multi.py` (try `--dry` first). Ctrl+C stops everything.
- Each instance has an `instances/<name>/` folder: config.json, debug/unknown images, `bot.log`. The printed log is tagged `[name]`.
- A crashed bot restarts automatically after 8s (at most 5 times / 10 minutes). Bots start staggered by 5s (`stagger`).
- Each bot uses 1 OpenCV thread (`threads`) so the bots do not compete for CPU. For 2 windows with 16 GB RAM: set each MuMu to 2 CPU / 2 GB RAM / 30 fps.
- Running each window by hand still works: `python bot.py run -s SERIAL --config file.json --workdir folder --name acc1 --threads 1`.

## GUI app (v8): `app.py` / `run_app.bat`
Manage several accounts in one window (tkinter, included with Python installed from python.org). Double-click `run_app.bat` or run `python app.py`.
- **Top bar:** free RAM (yellow when below the warning threshold), Start all (staggered start), Stop all.
- **Per-account card:** status, number of runs, FPS, running time, wave; choose the style, booster, current wave, skill on/off and the wave to start using the skill ("Use skill from wave"). Changes made while the bot is running are **applied immediately**, no restart needed.
- **Stop** is a graceful stop (the bot releases the joystick then exits); it is only killed after 6s. **View screen** opens the latest screenshot with the detection overlay (the bot must be running).
- **Auto restart** when the bot crashes or hangs (no `status.json` heartbeat for more than `hang_timeout` seconds); after 5 crashes in 10 minutes that account is stopped and shown as Error.
- **Log** has All / per-account tabs; warning lines are yellow, errors red. **Add account** (suggests the serial from `adb devices`), **Settings** (adb folder, tick, move_interval, RAM threshold, stagger, hang threshold).
- Settings are saved in `instances.json`; each account has an `instances/<name>/` folder (config.json, images, status.json).
- The bot receives commands via files, so it can still be run by hand as before (`bot.py run ...`, `run_multi.py`).

## v8.1 - closing the app, the bot keeps running
- Clicking X while a bot is running: **Yes** = stop everything then quit · **No** = close the app, bots keep running in the background · **Cancel** = stay.
- The bot writes its log to `instances/<name>/bot.log`; reopening the app reconnects to the running bots automatically (shows status, log, Stop button).
- While the app is closed there is no auto-restart supervision: a bot that crashes/hangs will not be restarted until the app is opened.

## v8.2
- Fixed the cmd window flashing constantly on Windows: all of the bot's adb commands now run hidden.
- The app finds adb.exe itself (Settings → PATH → C:\adb → MuMu folder), starts the adb server and connects all serials when the app opens and when Start is pressed; there is a "🔌 Connect adb" button.
