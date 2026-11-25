"""Visual quiz detector, Windows WinRT OCR reader, full-novel matcher, and DB self-learner for LOTM."""

from __future__ import annotations

from dataclasses import dataclass, field
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from lotm_lore import norm_text, score_canon_options
from quiz_online import explain_online_answer, is_negated_question, seek_online_answer

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_QUIZ_DB = os.path.join(HERE, "quiz_db.json")
DEFAULT_QUIZ_MISTAKES = os.path.join(HERE, "quiz_mistakes.json")

_SEQ_RE = re.compile(r"\b(?:sequence|seq\.?)\s*([0-9])\b", re.IGNORECASE)
_QUESTION_HDR_RE = re.compile(
    r"^.{0,32}?\bQUESTION\b[^?]{0,18}?\bOF\s+[A-Za-z0-9]{1,4}\b[:.\-\s]*",
    re.IGNORECASE,
)
_LEADING_NOISE_RE = re.compile(r"^[\s0oO°•·.+*—–\-~◡◠◆◇□■|]+(?=[A-Z])")
_NEW_BADGE_PREFIX_RE = re.compile(r"^\s*(?:[+*✦✧]\s*)?\bNEW\b[:.\-\s]*", re.IGNORECASE)
_CHAPTER_TAG_RE = re.compile(r"\s*\bChapter\s*\d+\b\.?\s*", re.IGNORECASE)
_ANSWER_WAS_RE = re.compile(
    r'answer\s+was\s+["\u201c\u201d\'`]?(.+?)["\u201c\u201d\'`]?\.?$',
    re.IGNORECASE,
)


def _extract_chapter_tag(q: str) -> str:
    m = re.search(r"\bChapter\s*(\d+)\b", q or "", re.IGNORECASE)
    return f"Chapter {m.group(1)}" if m else ""


def _clean_question_text(q: str) -> str:
    txt = _QUESTION_HDR_RE.sub("", q or "")
    txt = _NEW_BADGE_PREFIX_RE.sub("", txt)
    txt = _CHAPTER_TAG_RE.sub(" ", txt)
    txt = _LEADING_NOISE_RE.sub("", txt)
    txt = _NEW_BADGE_PREFIX_RE.sub("", txt)
    return " ".join(txt.split()).strip()

_PS_OCR_JSON = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
function Await($op, $type) {
    $m = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0].MakeGenericMethod($type)
    $t = $m.Invoke($null, @($op))
    $t.Wait()
    return $t.Result
}
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
while ($null -ne ($p = [Console]::In.ReadLine())) {
    if ($p -eq 'EXIT') { break }
    if ($null -eq $eng -or -not (Test-Path -LiteralPath $p)) {
        [Console]::Out.WriteLine('{"w":0,"h":0,"lines":[],"words":[]}')
        [Console]::Out.Flush()
        continue
    }
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {
            $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            try {
                $res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
                $lines = New-Object System.Collections.Generic.List[object]
                $words = New-Object System.Collections.Generic.List[object]
                foreach ($ln in $res.Lines) {
                    if ($ln.Words.Count -eq 0) { continue }
                    $lx0 = 1e9; $ly0 = 1e9; $lx1 = 0.0; $ly1 = 0.0
                    foreach ($wd in $ln.Words) {
                        $r = $wd.BoundingRect
                        $wx0 = [double]$r.X; $wy0 = [double]$r.Y
                        $wx1 = $wx0 + [double]$r.Width; $wy1 = $wy0 + [double]$r.Height
                        if ($wx0 -lt $lx0) { $lx0 = $wx0 }
                        if ($wy0 -lt $ly0) { $ly0 = $wy0 }
                        if ($wx1 -gt $lx1) { $lx1 = $wx1 }
                        if ($wy1 -gt $ly1) { $ly1 = $wy1 }
                        $words.Add([ordered]@{
                            x0 = [math]::Round($wx0, 1); y0 = [math]::Round($wy0, 1);
                            x1 = [math]::Round($wx1, 1); y1 = [math]::Round($wy1, 1);
                            t  = [string]$wd.Text
                        })
                    }
                    $lines.Add([ordered]@{
                        x0 = [math]::Round($lx0, 1); y0 = [math]::Round($ly0, 1);
                        x1 = [math]::Round($lx1, 1); y1 = [math]::Round($ly1, 1);
                        t  = [string]$ln.Text
                    })
                }
                $obj = [ordered]@{
                    w = [int]$bmp.PixelWidth;
                    h = [int]$bmp.PixelHeight;
                    lines = $lines;
                    words = $words
                }
                [Console]::Out.WriteLine(($obj | ConvertTo-Json -Depth 4 -Compress))
            } finally {
                $bmp.Dispose()
            }
        } finally {
            $stream.Dispose()
        }
    } catch {
        [Console]::Out.WriteLine('{"w":0,"h":0,"lines":[],"words":[]}')
    }
    [Console]::Out.Flush()
}
"""


class QuizOcr:
    """Persistent hidden PowerShell WinRT OCR worker returning words/lines with bounding boxes."""

    def __init__(self, scale: float = 1.5) -> None:
        self.scale = scale
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._available = sys.platform == "win32"
        self._seq = 0

    def _ensure_started(self) -> bool:
        if not self._available:
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            kw: Dict[str, Any] = {}
            if os.name == "nt":
                kw["creationflags"] = 0x08000000
            self._proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", _PS_OCR_JSON],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **kw,
            )
            return True
        except Exception:
            self._available = False
            self._proc = None
            return False

    def scan(self, bgr: np.ndarray) -> Dict[str, Any]:
        """Run OCR on BGR frame (upscaled by self.scale) and rescale coordinates back to W x H."""
        empty: Dict[str, Any] = {"w": 0, "h": 0, "lines": [], "words": []}
        if bgr is None or bgr.size == 0:
            return empty
        h0, w0 = bgr.shape[:2]
        sc = float(self.scale)
        img = cv2.resize(bgr, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC) if abs(sc - 1.0) > 1e-3 else bgr
        with self._lock:
            if not self._ensure_started():
                return empty
            self._seq += 1
            tmp_path = os.path.join(tempfile.gettempdir(), f"lotm_qocr_{os.getpid()}_{self._seq}.png")
            if not cv2.imwrite(tmp_path, img):
                return empty
            try:
                assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
                self._proc.stdin.write(tmp_path + "\n")
                self._proc.stdin.flush()
                raw_line = self._proc.stdout.readline()
                if not raw_line:
                    self.close()
                    return empty
                data = json.loads(raw_line)
                for key in ("lines", "words"):
                    for box in data.get(key, []):
                        box["x0"] = float(box["x0"]) / sc
                        box["y0"] = float(box["y0"]) / sc
                        box["x1"] = float(box["x1"]) / sc
                        box["y1"] = float(box["y1"]) / sc
                data["w"] = w0
                data["h"] = h0
                return data
            except Exception:
                self.close()
                return empty
            finally:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def close(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.write("EXIT\n")
                    self._proc.stdin.flush()
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None


@dataclass
class QuizState:
    question: str = ""
    options: List[str] = field(default_factory=lambda: ["", "", "", ""])
    cys: List[float] = field(default_factory=list)
    green_idx: Optional[int] = None
    red_idx: Optional[int] = None
    reveal_answer: str = ""
    bottom_btn: Optional[Tuple[float, float]] = None
    bottom_text: str = ""
    is_revealed: bool = False
    chapter: str = ""
    reveal_explanation: str = ""


def is_quiz_screen(bgr: np.ndarray) -> Tuple[bool, List[float]]:
    """Fast OpenCV check (<2ms, no OCR) for LOTM 4-option Random Divination quiz screen."""
    if bgr is None or bgr.size == 0:
        return False, []
    h, w = bgr.shape[:2]
    if h < 400 or w < 240:
        return False, []
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    mid_gray = gray[int(0.10 * h): int(0.85 * h), int(0.05 * w): int(0.95 * w)]
    if float(np.median(mid_gray)) >= 58.0:
        return False, []

    x0 = int(0.045 * w)
    x1 = int(0.185 * w)
    y0 = int(0.22 * h)
    y1 = int(0.95 * h)
    roi = gray[y0:y1, x0:x1]
    edges = cv2.Canny(roi, 25, 80)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    cands: List[Tuple[float, float]] = []
    for c in cnts:
        bx, by, bw, bh = cv2.boundingRect(c)
        if 0.055 * w <= bw <= 0.125 * w and 0.055 * w <= bh <= 0.125 * w and 0.72 <= bw / max(1.0, float(bh)) <= 1.38:
            cx = x0 + bx + bw / 2.0
            cy = y0 + by + bh / 2.0
            cands.append((cy, cx))

    cands.sort(key=lambda t: t[0])
    merged: List[Tuple[float, float]] = []
    for cy, cx in cands:
        if not merged or abs(cy - merged[-1][0]) >= 0.06 * h:
            merged.append((cy, cx))

    if len(merged) < 3:
        return False, []

    # Find best vertically aligned run of >= 3 badges
    best_run: List[Tuple[float, float]] = []
    for i in range(len(merged)):
        run = [merged[i]]
        for j in range(i + 1, len(merged)):
            gap = merged[j][0] - run[-1][0]
            if (0.085 * h <= gap <= 0.145 * h or 0.175 * h <= gap <= 0.285 * h) and abs(merged[j][1] - run[0][1]) <= 0.045 * w:
                run.append(merged[j])
        if len(run) > len(best_run):
            best_run = run

    if len(best_run) < 3:
        return False, []
    cxs = [t[1] for t in best_run]
    cys = [t[0] for t in best_run]
    if float(np.std(cxs)) > 0.025 * w:
        return False, []

    if len(cys) >= 4:
        return True, [float(y) for y in cys[:4]]

    # Reconstruct 4 option centers when 3 aligned diamonds were detected
    gaps = [cys[k + 1] - cys[k] for k in range(len(cys) - 1)]
    unit_gaps = [g / 2.0 if g > 0.16 * h else g for g in gaps]
    step = float(np.median(unit_gaps))
    if not (0.085 * h <= step <= 0.145 * h):
        step = 0.113 * h

    # Map the 3 detected centers into 4 slots [0..3]
    y_start = cys[0]
    if gaps[0] > 0.16 * h or gaps[1] > 0.16 * h:
        # One interior slot missing
        slots = [y_start]
        cur = y_start
        for k in range(1, 4):
            cur += step
            slots.append(cur)
        # Re-anchor slots using all 3 detected points
        offsets = [round((y - y_start) / step) for y in cys]
        if offsets == [0, 2, 3]:
            base = float(np.mean([cys[0], cys[1] - 2 * step, cys[2] - 3 * step]))
            return True, [base + k * step for k in range(4)]
        if offsets == [0, 1, 3]:
            base = float(np.mean([cys[0], cys[1] - step, cys[2] - 3 * step]))
            return True, [base + k * step for k in range(4)]
    # Check whether missing one is top (k=0) or bottom (k=3); never hallucinate above cys[0] when <= 0.62*h
    if cys[2] + step <= 0.94 * h:
        return True, [cys[0], cys[1], cys[2], cys[2] + step]
    if cys[0] > 0.62 * h and (cys[0] - step) >= 0.35 * h:
        return True, [cys[0] - step, cys[0], cys[1], cys[2]]
    return True, [cys[0], cys[1], cys[2], min(0.94 * h, cys[2] + step)]


def _join_words_ordered(words: List[Dict[str, Any]], row_tol: float) -> str:
    if not words:
        return ""
    sorted_w = sorted(words, key=lambda w: ((w["y0"] + w["y1"]) * 0.5, w["x0"]))
    rows: List[List[Dict[str, Any]]] = []
    for wd in sorted_w:
        wy = (wd["y0"] + wd["y1"]) * 0.5
        if not rows:
            rows.append([wd])
        else:
            prev_y = float(np.mean([(x["y0"] + x["y1"]) * 0.5 for x in rows[-1]]))
            if abs(wy - prev_y) <= row_tol:
                rows[-1].append(wd)
            else:
                rows.append([wd])
    parts: List[str] = []
    for row in rows:
        row.sort(key=lambda w: w["x0"])
        parts.append(" ".join(str(w["t"]).strip() for w in row if str(w["t"]).strip()))
    return " ".join(p for p in parts if p).strip()


def _detect_bottom_gold_btn(bgr: np.ndarray) -> Optional[Tuple[float, float]]:
    h, w = bgr.shape[:2]
    y0 = int(0.88 * h)
    roi = bgr[y0:h, :]
    mask = cv2.inRange(roi, np.array([70, 135, 165], np.uint8), np.array([155, 220, 245], np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 13)))
    nlab, _, st, ct = cv2.connectedComponentsWithStats(mask, connectivity=8)
    best: Optional[Tuple[float, float]] = None
    best_a = 0
    for i in range(1, nlab):
        bx, by, bw, bh, area = [int(v) for v in st[i]]
        if bw >= 0.55 * w and bh >= 0.035 * h and area >= 0.45 * bw * bh and area > best_a:
            best_a = area
            best = (float(ct[i][0]), float(y0 + ct[i][1]))
    return best


def parse_quiz_state(bgr: np.ndarray, cys: List[float], ocr: QuizOcr) -> QuizState:
    """Parse question, 4 options, reveal markers, revealed answer string, and NEXT QUESTION button."""
    h, w = bgr.shape[:2]
    res = ocr.scan(bgr)
    words = res.get("words", [])
    lines = res.get("lines", [])
    row_tol = max(10.0, 0.018 * h)

    # 1. Question text: strictly below progress diamonds / QUESTION ... OF X header, excluding + NEW badge
    q_top = 0.125 * h
    for ln in lines:
        ym = (ln["y0"] + ln["y1"]) * 0.5
        if 0.08 * h <= ym <= cys[0] - 0.10 * h and re.search(r"\bQUESTION\b.*\bOF\b", str(ln.get("t", "")), re.IGNORECASE):
            q_top = max(q_top, float(ln["y1"]) + 0.014 * h)
            break

    q_words = [
        wd for wd in words
        if (q_top <= (wd["y0"] + wd["y1"]) * 0.5 <= cys[0] - 0.052 * h)
        and (0.04 * w <= (wd["x0"] + wd["x1"]) * 0.5 <= 0.96 * w)
        and not ((wd["x0"] + wd["x1"]) * 0.5 >= 0.76 * w and (wd["y0"] + wd["y1"]) * 0.5 <= 0.22 * h)
    ]
    raw_q = _join_words_ordered(q_words, row_tol)
    chapter = _extract_chapter_tag(raw_q)
    question = _clean_question_text(raw_q)

    # 2. Four option texts (excluding diamond badges < 0.17*W and right icons > 0.84*W)
    options: List[str] = []
    for k in range(4):
        cy = cys[k]
        o_words = [
            wd for wd in words
            if (0.17 * w <= (wd["x0"] + wd["x1"]) * 0.5 <= 0.84 * w)
            and abs((wd["y0"] + wd["y1"]) * 0.5 - cy) <= 0.048 * h
        ]
        options.append(_join_words_ordered(o_words, row_tol))

    # 3. Visual reveal checks (green checkmark, gold highlight border, red wrong border)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    scale_area = (w * h) / (720.0 * 1280.0)
    green_thr = 30.0 * scale_area
    border_thr = 900.0 * scale_area
    red_quiet_thr = 350.0 * scale_area

    green_counts: List[int] = []
    gold_counts: List[int] = []
    red_counts: List[int] = []
    for k in range(4):
        ry0 = max(0, int(cys[k] - 0.047 * h))
        ry1 = min(h, int(cys[k] + 0.047 * h))
        rx_icon0, rx_icon1 = int(0.83 * w), int(0.95 * w)
        bx0, bx1 = int(0.025 * w), int(0.975 * w)

        sub_icon = hsv[ry0:ry1, rx_icon0:rx_icon1]
        grn = int(((sub_icon[:, :, 0] >= 50) & (sub_icon[:, :, 0] <= 95) & (sub_icon[:, :, 1] >= 75) & (sub_icon[:, :, 2] >= 65)).sum())
        sub_box = hsv[ry0:ry1, bx0:bx1]
        gld = int(((sub_box[:, :, 0] >= 16) & (sub_box[:, :, 0] <= 28) & (sub_box[:, :, 1] >= 90) & (sub_box[:, :, 2] >= 140)).sum())
        red = int((((sub_box[:, :, 0] <= 10) | (sub_box[:, :, 0] >= 170)) & (sub_box[:, :, 1] >= 90) & (sub_box[:, :, 2] >= 115)).sum())
        green_counts.append(grn)
        gold_counts.append(gld)
        red_counts.append(red)

    green_idx: Optional[int] = None
    best_grn_i = int(np.argmax(green_counts))
    if green_counts[best_grn_i] >= green_thr:
        green_idx = best_grn_i
    else:
        best_gld_i = int(np.argmax(gold_counts))
        if gold_counts[best_gld_i] >= border_thr and red_counts[best_gld_i] < red_quiet_thr:
            green_idx = best_gld_i

    red_idx: Optional[int] = None
    best_red_i = int(np.argmax(red_counts))
    if red_counts[best_red_i] >= border_thr:
        red_idx = best_red_i

    # 4. Bottom gold button + text
    bottom_btn = _detect_bottom_gold_btn(bgr)
    bottom_lines = [ln["t"] for ln in lines if (ln["y0"] + ln["y1"]) * 0.5 >= 0.88 * h]
    bottom_text = " ".join(bottom_lines).strip()

    # 5. Reveal explanation ("The answer was "...".") including possible 2-line wrap
    mid_lines = sorted(
        [ln for ln in lines if cys[3] + 0.05 * h <= (ln["y0"] + ln["y1"]) * 0.5 <= 0.89 * h],
        key=lambda l: l["y0"],
    )
    reveal_answer = ""
    for i, ln in enumerate(mid_lines):
        txt = str(ln["t"]).strip()
        m = _ANSWER_WAS_RE.search(txt)
        if m:
            ans = m.group(1).strip().strip('"\u201c\u201d\'`.')
            # Handle wrapped quotes across 2 lines if quote didn't close on same line
            if ('"' in txt or "\u201c" in txt) and txt.count('"') == 1 and i + 1 < len(mid_lines):
                nxt = str(mid_lines[i + 1]["t"]).strip()
                if '"' in nxt or "\u201d" in nxt:
                    ans = (ans + " " + nxt.split('"', 1)[0].split("\u201d", 1)[0]).strip('"\u201c\u201d\'`. ')
            reveal_answer = ans
            break

    reveal_explanation = " ".join(str(ln["t"]).strip() for ln in mid_lines if str(ln["t"]).strip())
    is_revealed = (bottom_btn is not None) or (green_idx is not None) or (red_idx is not None) or bool(reveal_answer)
    return QuizState(
        question=question,
        options=options,
        cys=list(cys),
        green_idx=green_idx,
        red_idx=red_idx,
        reveal_answer=reveal_answer,
        bottom_btn=bottom_btn,
        bottom_text=bottom_text,
        is_revealed=is_revealed,
        chapter=chapter,
        reveal_explanation=reveal_explanation,
    )


def load_quiz_db(path: str = DEFAULT_QUIZ_DB) -> List[Dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        out: List[Dict[str, Any]] = []
        for item in data:
            if isinstance(item, dict) and item.get("q") and item.get("a"):
                row: Dict[str, Any] = {"q": str(item["q"]).strip(), "a": str(item["a"]).strip()}
                if item.get("verified"):
                    row["verified"] = True
                if isinstance(item.get("wrong_answers"), list) and item["wrong_answers"]:
                    row["wrong_answers"] = [str(x).strip() for x in item["wrong_answers"] if str(x).strip()]
                if item.get("explanation"):
                    row["explanation"] = str(item["explanation"]).strip()
                if item.get("chapter"):
                    row["chapter"] = str(item["chapter"]).strip()
                if item.get("mistakes"):
                    row["mistakes"] = int(item["mistakes"])
                out.append(row)
        return out
    except Exception:
        return []


def _atomic_save_json(data: Any, path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _append_unique_wrong(target: List[str], wrong_answer: str, correct_answer: str) -> bool:
    w_clean = " ".join((wrong_answer or "").split()).strip()
    if not w_clean:
        return False
    if correct_answer and norm_text(w_clean) == norm_text(correct_answer):
        return False
    if any(norm_text(x) == norm_text(w_clean) for x in target):
        return False
    target.append(w_clean)
    return True


def upsert_quiz_db(
    question: str,
    answer: str,
    db: List[Dict[str, Any]],
    path: str = DEFAULT_QUIZ_DB,
    verified: bool = False,
    wrong_answer: str = "",
    explanation: str = "",
    chapter: str = "",
    is_mistake: bool = False,
) -> bool:
    """Insert or refine canonical Q&A atomically in quiz_db.json. Returns True if newly added."""
    q_clean = _clean_question_text(question)
    a_clean = " ".join((answer or "").split()).strip()
    if not q_clean or not a_clean or len(q_clean) < 16 or len(q_clean.split()) < 3:
        return False
    qk = norm_text(q_clean)
    if not qk:
        return False
    expl_clean = " ".join((explanation or "").split()).strip()
    ch_clean = (chapter or "").strip() or _extract_chapter_tag(question)

    for row in db:
        if norm_text(row.get("q", "")) == qk:
            changed = False
            if norm_text(row.get("a", "")) != norm_text(a_clean):
                row["a"] = a_clean
                changed = True
            if verified and not row.get("verified"):
                row["verified"] = True
                changed = True
            wrongs = list(row.get("wrong_answers", []))
            if _append_unique_wrong(wrongs, wrong_answer, a_clean):
                row["wrong_answers"] = wrongs
                changed = True
            if is_mistake:
                row["mistakes"] = int(row.get("mistakes", 0)) + 1
                changed = True
            if expl_clean and (not row.get("explanation") or len(expl_clean) > len(str(row.get("explanation", "")))):
                row["explanation"] = expl_clean
                changed = True
            if ch_clean and not row.get("chapter"):
                row["chapter"] = ch_clean
                changed = True
            if changed:
                _atomic_save_json(db, path)
            return False

    entry: Dict[str, Any] = {"q": q_clean, "a": a_clean}
    if verified:
        entry["verified"] = True
    wrongs_new: List[str] = []
    if _append_unique_wrong(wrongs_new, wrong_answer, a_clean):
        entry["wrong_answers"] = wrongs_new
    if is_mistake:
        entry["mistakes"] = 1
    if expl_clean:
        entry["explanation"] = expl_clean
    if ch_clean:
        entry["chapter"] = ch_clean
    db.append(entry)
    _atomic_save_json(db, path)
    return True


def load_quiz_mistakes(path: str = DEFAULT_QUIZ_MISTAKES) -> List[Dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        return [dict(item) for item in data if isinstance(item, dict) and item.get("q") and item.get("correct_answer")]
    except Exception:
        return []


def record_quiz_mistake(
    question: str,
    wrong_answer: str,
    correct_answer: str,
    explanation: str = "",
    chapter: str = "",
    options: Optional[List[str]] = None,
    by: str = "bot",
    mistakes: Optional[List[Dict[str, Any]]] = None,
    path: str = DEFAULT_QUIZ_MISTAKES,
) -> Optional[Dict[str, Any]]:
    """Record or update a quiz mistake + true answer + explanation behind it atomically."""
    q_clean = _clean_question_text(question)
    a_clean = " ".join((correct_answer or "").split()).strip()
    if not q_clean or not a_clean or len(q_clean) < 16 or len(q_clean.split()) < 3:
        return None
    qk = norm_text(q_clean)
    if not qk:
        return None

    m_list = mistakes if mistakes is not None else load_quiz_mistakes(path)
    expl_clean = " ".join((explanation or "").split()).strip()
    ch_clean = (chapter or "").strip() or _extract_chapter_tag(question)
    opts_clean = [str(o).strip() for o in (options or []) if str(o).strip()]
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    w_clean = " ".join((wrong_answer or "").split()).strip()

    for rec in m_list:
        if norm_text(rec.get("q", "")) == qk:
            rec["correct_answer"] = a_clean
            wrongs = list(rec.get("wrong_answers", []))
            _append_unique_wrong(wrongs, w_clean, a_clean)
            if wrongs:
                rec["wrong_answers"] = wrongs
            if expl_clean and (not rec.get("explanation") or len(expl_clean) >= len(str(rec.get("explanation", "")))):
                rec["explanation"] = expl_clean
            if ch_clean:
                rec["chapter"] = ch_clean
            if opts_clean:
                rec["options"] = opts_clean
            rec["by"] = by
            rec["fail_count"] = int(rec.get("fail_count", 0)) + 1
            rec["mastered"] = False
            rec["last_failed_at"] = now_str
            _atomic_save_json(m_list, path)
            return rec

    rec = {
        "q": q_clean,
        "chapter": ch_clean,
        "correct_answer": a_clean,
        "wrong_answers": [w_clean] if (w_clean and norm_text(w_clean) != norm_text(a_clean)) else [],
        "options": opts_clean,
        "explanation": expl_clean,
        "by": by,
        "fail_count": 1,
        "mastered": False,
        "last_failed_at": now_str,
    }
    m_list.append(rec)
    _atomic_save_json(m_list, path)
    return rec


def mark_mistake_mastered(
    question: str,
    mistakes: List[Dict[str, Any]],
    path: str = DEFAULT_QUIZ_MISTAKES,
) -> bool:
    """Mark a previously missed question as mastered once answered correctly."""
    q_clean = _clean_question_text(question)
    qk = norm_text(q_clean)
    if not qk or not mistakes:
        return False
    for rec in mistakes:
        if norm_text(rec.get("q", "")) == qk:
            if rec.get("mastered"):
                return False
            rec["mastered"] = True
            rec["mastered_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _atomic_save_json(mistakes, path)
            return True
    return False


def _match_str(a: str, b: str) -> float:
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        shorter = min(len(na), len(nb))
        longer = max(len(na), len(nb))
        if shorter >= 4 and shorter / max(1, longer) >= 0.45:
            return 0.90
    ta, tb = set(na.split()), set(nb.split())
    inter = len(ta & tb)
    f1 = (2.0 * inter) / max(1, len(ta) + len(tb))
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    return 0.55 * f1 + 0.45 * seq


def _options_match(opts_a: List[str], opts_b: List[str]) -> bool:
    a_clean = [o for o in opts_a if norm_text(o)]
    b_clean = [o for o in opts_b if norm_text(o)]
    if len(a_clean) < 2 or len(b_clean) < 2:
        return False
    return sum(1 for oa in a_clean if any(_match_str(oa, ob) >= 0.75 for ob in b_clean)) >= 2


def pick_best_option_detailed(
    question: str,
    options: List[str],
    db: List[Dict[str, Any]],
    online: bool = True,
    online_mode: str = "auto",
    api_key: str = "",
) -> Tuple[int, float, str, str]:
    """Choose best option [0..3] via Verified DB / Mistake Recall -> Local DB+Canon -> Live Online Wiki/RAG -> Fallback.

    Returns (best_idx, confidence, source, clarify_note).
    """
    valid_idxs = [i for i, o in enumerate(options) if norm_text(o)]
    if not valid_idxs:
        return 0, 0.0, "empty_fallback", ""

    negated = is_negated_question(question)
    qn = norm_text(question)
    q_toks = set(qn.split())
    m_qseq = _SEQ_RE.search(qn)
    q_seq = m_qseq.group(1) if m_qseq else None

    # --- Wrong-Answer Blacklist (never repeat recorded mistakes for matching questions) ---
    blocked_wrong = set()
    for entry in db:
        wrongs = entry.get("wrong_answers", [])
        if not wrongs:
            continue
        eqn = norm_text(entry.get("q", ""))
        if not eqn:
            continue
        m_eseq = _SEQ_RE.search(eqn)
        e_seq = m_eseq.group(1) if m_eseq else None
        if q_seq is not None and e_seq is not None and q_seq != e_seq:
            continue
        etoks = set(eqn.split())
        tok_sc = 0.5 * (len(q_toks & etoks) / max(1, len(q_toks))) + 0.5 * (len(q_toks & etoks) / max(1, len(etoks)))
        sub_sc = 0.90 if (len(q_toks & etoks) >= 4 and min(len(qn), len(eqn)) >= 20 and (qn in eqn or eqn in qn)) else 0.0
        q_sim = max(0.55 * tok_sc + 0.45 * difflib.SequenceMatcher(None, qn, eqn).ratio(), 0.98 if qn == eqn else sub_sc)
        if q_sim < 0.72:
            continue
        for i in valid_idxs:
            if any(_match_str(options[i], w_ans) >= 0.80 for w_ans in wrongs):
                blocked_wrong.add(i)
    allowed_idxs = [i for i in valid_idxs if i not in blocked_wrong] or valid_idxs

    # --- Layer 0: Verified Fast Path & Past Mistake Recall (0ms, handles both normal & negated) ---
    best_v_idx = -1
    best_v_score = 0.0
    best_v_entry: Optional[Dict[str, Any]] = None
    for entry in db:
        if not entry.get("verified"):
            continue
        eq, ea = entry.get("q", ""), entry.get("a", "")
        eqn = norm_text(eq)
        if not eqn:
            continue
        m_eseq = _SEQ_RE.search(eqn)
        e_seq = m_eseq.group(1) if m_eseq else None
        if q_seq is not None and e_seq is not None and q_seq != e_seq:
            continue
        etoks = set(eqn.split())
        tok_sc = 0.5 * (len(q_toks & etoks) / max(1, len(q_toks))) + 0.5 * (len(q_toks & etoks) / max(1, len(etoks)))
        sub_sc = 0.90 if (len(q_toks & etoks) >= 4 and min(len(qn), len(eqn)) >= 20 and (qn in eqn or eqn in qn)) else 0.0
        q_sim = max(0.55 * tok_sc + 0.45 * difflib.SequenceMatcher(None, qn, eqn).ratio(), 0.98 if qn == eqn else sub_sc)
        if q_sim < 0.78:
            continue
        for i in allowed_idxs:
            o_sim = _match_str(options[i], ea)
            if o_sim >= 0.70:
                comb = 0.45 * q_sim + 0.55 * o_sim
                if comb > best_v_score:
                    best_v_score = comb
                    best_v_idx = i
                    best_v_entry = entry
    if best_v_idx >= 0 and online_mode != "always":
        assert best_v_entry is not None
        wrongs = [str(x) for x in best_v_entry.get("wrong_answers", []) if x]
        expl = str(best_v_entry.get("explanation", "") or "").strip()
        has_mistake = bool(best_v_entry.get("mistakes")) or bool(wrongs)
        if has_mistake:
            avoid_s = f' (avoided: {", ".join(wrongs)})' if wrongs else ""
            clarify = f'Learned from past mistake{avoid_s} -> "{options[best_v_idx]}"' + (f" | Behind it: {expl}" if expl else "")
            return best_v_idx, min(1.0, best_v_score), "db_mistake_recall", clarify
        clarify = f"Verified memory | Behind it: {expl}" if expl else ""
        return best_v_idx, min(1.0, best_v_score), "db_verified", clarify

    # --- Layer 1 & 2: Local seed DB + Full-Novel Canon Matrix ---
    db_opt_scores = [0.0] * len(options)
    for entry in db:
        eq, ea = entry.get("q", ""), entry.get("a", "")
        eqn = norm_text(eq)
        if not eqn:
            continue
        m_eseq = _SEQ_RE.search(eqn)
        e_seq = m_eseq.group(1) if m_eseq else None
        if q_seq is not None and e_seq is not None and q_seq != e_seq:
            continue
        etoks = set(eqn.split())
        tok_sc = 0.5 * (len(q_toks & etoks) / max(1, len(q_toks))) + 0.5 * (len(q_toks & etoks) / max(1, len(etoks)))
        sub_sc = 0.88 if (len(q_toks & etoks) >= 4 and min(len(qn), len(eqn)) >= 20 and (qn in eqn or eqn in qn)) else 0.0
        q_sim = max(0.55 * tok_sc + 0.45 * difflib.SequenceMatcher(None, qn, eqn).ratio(), 0.95 if qn == eqn else sub_sc)
        if q_sim < 0.68:
            continue
        for i in allowed_idxs:
            o_sim = _match_str(options[i], ea)
            if o_sim >= 0.62:
                comb = 0.45 * q_sim + 0.55 * o_sim
                if comb > db_opt_scores[i]:
                    db_opt_scores[i] = comb

    canon_results = score_canon_options(question, options)
    canon_opt_scores = [s for s, _ in canon_results]
    local_scores = [max(db_opt_scores[i], canon_opt_scores[i]) for i in range(len(options))]

    if negated and sum(1 for i in valid_idxs if local_scores[i] >= 0.45) >= 2:
        local_idx = min(allowed_idxs, key=lambda i: local_scores[i])
        top_pos = max(local_scores[i] for i in valid_idxs)
        raw_margin = top_pos - local_scores[local_idx]
        local_conf = min(1.0, max(0.70, 0.55 + 0.35 * (raw_margin / max(0.5, top_pos))))
        local_src = "canon_negated"
    else:
        local_idx = max(allowed_idxs, key=lambda i: local_scores[i])
        raw_top1 = local_scores[local_idx]
        raw_sorted = sorted([local_scores[i] for i in allowed_idxs], reverse=True)
        raw_top2 = raw_sorted[1] if len(raw_sorted) > 1 else 0.0
        raw_margin = max(0.0, raw_top1 - raw_top2)
        local_conf = min(1.0, max(0.0, raw_top1))
        if db_opt_scores[local_idx] >= 0.82 and db_opt_scores[local_idx] >= canon_opt_scores[local_idx]:
            local_src = "db_exact"
        elif canon_opt_scores[local_idx] >= db_opt_scores[local_idx] and canon_opt_scores[local_idx] >= 0.35:
            local_src = canon_results[local_idx][1]
        elif db_opt_scores[local_idx] > 0.0:
            local_src = "db_match"
        elif canon_opt_scores[local_idx] > 0.05:
            local_src = canon_results[local_idx][1]
        else:
            local_src = "fallback_first"

    # --- Layer 3: Live Online LOTM Wiki / Wikipedia / LLM Clarifier ---
    need_online = online and (
        online_mode == "always" or local_conf < 0.86 or raw_margin < 0.25 or negated
    )
    if need_online:
        on_res = seek_online_answer(question, options, api_key=api_key)
        clarify = f"Wiki ({on_res.page_title}): {on_res.snippet}" if (on_res.page_title or on_res.snippet) else ""
        on_pick = on_res.best_idx
        if on_pick in blocked_wrong and allowed_idxs:
            if on_res.source == "wiki_negated":
                on_pick = min(allowed_idxs, key=lambda i: on_res.scores[i])
            elif max(on_res.scores[i] for i in allowed_idxs) > 0.0:
                on_pick = max(allowed_idxs, key=lambda i: on_res.scores[i])
            else:
                on_pick = local_idx

        if on_res.source == "llm_rag":
            return on_pick, on_res.confidence, "llm_rag", clarify
        if on_res.source == "wiki_negated":
            return on_pick, on_res.confidence, "wiki_negated", clarify
        if on_res.confidence >= 0.45 or (local_conf < 0.35 and on_res.confidence >= 0.25 and on_res.source != "online_none"):
            if on_pick == local_idx:
                merged_conf = min(1.0, max(on_res.confidence, local_conf, 0.55 * on_res.confidence + 0.45 * local_conf))
                return on_pick, merged_conf, f"{local_src}+{on_res.source}" if local_conf >= 0.50 else on_res.source, clarify
            if local_conf < 0.78 or on_res.confidence >= local_conf:
                return on_pick, on_res.confidence, on_res.source, clarify
            return local_idx, local_conf, local_src, clarify

    return local_idx, local_conf, local_src, ""


def pick_best_option(
    question: str,
    options: List[str],
    db: List[Dict[str, Any]],
    online: bool = True,
    online_mode: str = "auto",
    api_key: str = "",
) -> Tuple[int, float, str]:
    """Choose best option index [0..3], returning backwards-compatible (idx, conf, source)."""
    idx, conf, src, _ = pick_best_option_detailed(
        question, options, db, online=online, online_mode=online_mode, api_key=api_key
    )
    return idx, conf, src


class QuizSession:
    """Stateful controller for solving Random Divination quizzes, watching manual runs, and recording mistakes."""

    def __init__(
        self,
        db_path: str = DEFAULT_QUIZ_DB,
        ocr_scale: float = 1.5,
        online: bool = True,
        online_mode: str = "auto",
        api_key: str = "",
        watch_only: bool = False,
        mistakes_path: str = DEFAULT_QUIZ_MISTAKES,
    ) -> None:
        self.db_path = db_path
        self.mistakes_path = mistakes_path
        self.db = load_quiz_db(db_path)
        self.mistakes = load_quiz_mistakes(mistakes_path)
        self.ocr = QuizOcr(scale=ocr_scale)
        self.online = online
        self.online_mode = online_mode
        self.api_key = api_key
        self.watch_only = watch_only
        self.answered = 0
        self.correct = 0
        self.learned_count = 0
        self.mistakes_recorded = 0
        self.mastered_count = 0
        self.last_tap_q = ""
        self.last_tap_ts = -99.0
        self.last_learned_q = ""
        self.last_next_ts = -99.0
        self.last_seen_quiz_ts = -99.0
        self.last_unrevealed_q = ""
        self.last_unrevealed_opts: List[str] = []
        self.last_unrevealed_chapter = ""
        self.last_picked_opt = ""
        self.last_picked_q = ""
        self.last_watched_q = ""
        self.stable_q = ""
        self.stable_q_hits = 0

    def close(self) -> None:
        self.ocr.close()

    def is_safe_post_quiz_gold(self, bgr: np.ndarray) -> bool:
        """Return False if bottom gold button looks like a Divination replay/coin-spend button."""
        h, _ = bgr.shape[:2]
        res = self.ocr.scan(bgr)
        txt = " ".join(ln["t"] for ln in res.get("lines", []) if (ln["y0"] + ln["y1"]) * 0.5 >= 0.70 * h).upper()
        if any(k in txt for k in ("COIN", "AGAIN", "DIVIN", "RETRY")):
            return False
        return True

    def step(self, adb: Any, bgr: np.ndarray, now: float, cys: Optional[List[float]] = None) -> str:
        """Process one quiz frame: learn/record mistakes on revealed state or pick/watch unrevealed state."""
        self.last_seen_quiz_ts = now
        h, w = bgr.shape[:2]
        if cys is None:
            ok, cys = is_quiz_screen(bgr)
            if not ok:
                return "not_quiz"

        state = parse_quiz_state(bgr, cys, self.ocr)

        if state.is_revealed:
            canonical_ans = ""
            if state.green_idx is not None and state.options[state.green_idx]:
                canonical_ans = state.options[state.green_idx]
            if state.reveal_answer:
                best_opt_sc = 0.0
                best_opt_txt = ""
                for opt in state.options:
                    if opt:
                        sc = _match_str(opt, state.reveal_answer)
                        if sc > best_opt_sc:
                            best_opt_sc = sc
                            best_opt_txt = opt
                if best_opt_sc >= 0.72 and best_opt_txt:
                    canonical_ans = best_opt_txt
                elif not canonical_ans:
                    canonical_ans = state.reveal_answer

            # Recover full unclipped question ONLY when reveal options match pre-tap options (zero cross-contamination)
            save_q = state.question
            save_ch = state.chapter
            if self.last_unrevealed_q and _options_match(self.last_unrevealed_opts, state.options):
                if (
                    not state.question
                    or norm_text(state.question) in norm_text(self.last_unrevealed_q)
                    or _match_str(self.last_unrevealed_q, state.question) >= 0.40
                    or len(self.last_unrevealed_q) > len(state.question)
                ):
                    save_q = self.last_unrevealed_q
                if not save_ch and self.last_unrevealed_chapter:
                    save_ch = self.last_unrevealed_chapter

            wrong_opt = ""
            if state.red_idx is not None and state.options[state.red_idx]:
                wrong_opt = state.options[state.red_idx]
            elif (
                self.last_picked_opt
                and save_q
                and norm_text(self.last_picked_q) == norm_text(save_q)
                and canonical_ans
                and _match_str(self.last_picked_opt, canonical_ans) < 0.72
            ):
                wrong_opt = self.last_picked_opt

            was_wrong = (state.red_idx is not None) or bool(wrong_opt)
            was_right = (not was_wrong) and (state.green_idx is not None)

            qk = norm_text(save_q)
            if qk and canonical_ans and qk != self.last_learned_q:
                self.last_learned_q = qk
                self.answered += 1

                # Build "answer behind it" explanation (chapter citation + game blurb + live Wiki proof on mistake)
                expl_parts: List[str] = []
                if save_ch:
                    expl_parts.append(save_ch)
                extra_ui = _ANSWER_WAS_RE.sub("", state.reveal_explanation or "")
                extra_ui = re.sub(r"\b(?:Correct|Incorrect|Wrong|Right|NEXT\s+QUESTION)\b[!.:;\-\s]*", "", extra_ui, flags=re.IGNORECASE).strip()
                if len(extra_ui) >= 15:
                    expl_parts.append(extra_ui)
                if was_wrong and self.online and len(extra_ui) < 30:
                    wiki_expl = explain_online_answer(save_q, canonical_ans, timeout=4.0)
                    if wiki_expl:
                        expl_parts.append(wiki_expl)
                explanation = " | ".join(p for p in expl_parts if p)

                added = upsert_quiz_db(
                    save_q,
                    canonical_ans,
                    self.db,
                    self.db_path,
                    verified=True,
                    wrong_answer=wrong_opt,
                    explanation=explanation,
                    chapter=save_ch,
                    is_mistake=was_wrong,
                )
                if added:
                    self.learned_count += 1

                if was_wrong:
                    by_who = "user" if (self.watch_only or norm_text(self.last_picked_q) != qk) else "bot"
                    rec = record_quiz_mistake(
                        save_q,
                        wrong_opt or "(missed)",
                        canonical_ans,
                        explanation=explanation,
                        chapter=save_ch,
                        options=state.options,
                        by=by_who,
                        mistakes=self.mistakes,
                        path=self.mistakes_path,
                    )
                    if rec is not None:
                        self.mistakes_recorded += 1
                    print(f"[{time.strftime('%H:%M:%S')}] [QUIZ MISTAKE RECORDED] Q: {save_q}")
                    print(f'    Wrong ({by_who}): "{wrong_opt or "(unknown)"}" -> Correct: "{canonical_ans}"')
                    if explanation:
                        print(f"    Behind it: {explanation}")
                else:
                    self.correct += 1
                    mastered = mark_mistake_mastered(save_q, self.mistakes, self.mistakes_path)
                    if mastered:
                        self.mastered_count += 1
                        print(f'[{time.strftime("%H:%M:%S")}] [QUIZ ✔ MASTERED] Q: {save_q} | A: {canonical_ans}')
                    else:
                        note = "saved verified to quiz_db.json" if added else "marked verified"
                        print(f"[{time.strftime('%H:%M:%S')}] [QUIZ ✔] Q: {save_q} | A: {canonical_ans} ({note})")

                self.last_unrevealed_q = ""
                self.last_unrevealed_opts = []
                self.last_unrevealed_chapter = ""
                self.last_picked_opt = ""
                self.last_picked_q = ""

            if self.watch_only:
                return "watched_reveal"

            if state.bottom_btn is not None and now - self.last_next_ts >= 1.3:
                up = state.bottom_text.upper()
                if "COIN" in up or "AGAIN" in up:
                    return "summary_guard"
                adb.tap(state.bottom_btn[0], state.bottom_btn[1])
                self.last_next_ts = now
                self.last_unrevealed_q = ""
                self.last_unrevealed_opts = []
                self.last_unrevealed_chapter = ""
                self.stable_q = ""
                self.stable_q_hits = 0
                time.sleep(0.95)
                return "next"
            return "revealed_wait"

        # Question awaiting answer
        if len(state.question) < 12 or sum(1 for o in state.options if norm_text(o)) < 3:
            return "waiting_ocr"

        self.last_unrevealed_q = state.question
        self.last_unrevealed_opts = list(state.options)
        self.last_unrevealed_chapter = state.chapter

        qk = norm_text(state.question)
        if self.watch_only:
            if qk != self.last_watched_q:
                self.last_watched_q = qk
                print(f"[{time.strftime('%H:%M:%S')}] [QUIZ WATCH] Q: {state.question}")
                idx_h, conf_h, src_h, clar_h = pick_best_option_detailed(
                    state.question, state.options, self.db, online=False
                )
                if src_h in ("db_mistake_recall", "db_verified") and conf_h >= 0.78:
                    print(f'    [QUIZ WATCH HINT] Known answer: [{idx_h + 1}] "{state.options[idx_h]}" ({src_h})')
                    if clar_h:
                        print(f"    {clar_h}")
            return "watching"

        if qk == self.last_tap_q and now - self.last_tap_ts < 2.8:
            return "waiting_reveal"

        if qk != self.stable_q:
            self.stable_q = qk
            self.stable_q_hits = 1
            return "waiting_settle"
        self.stable_q_hits += 1

        idx, conf, src, clarify = pick_best_option_detailed(
            state.question,
            state.options,
            self.db,
            online=self.online,
            online_mode=self.online_mode,
            api_key=self.api_key,
        )
        if clarify:
            print(f"[{time.strftime('%H:%M:%S')}] [QUIZ CLARIFY] {clarify}")
        adb.tap(int(0.50 * w), int(cys[idx]))
        self.last_tap_q = qk
        self.last_tap_ts = now
        self.last_picked_opt = state.options[idx]
        self.last_picked_q = state.question
        self.stable_q_hits = 0
        print(f'[{time.strftime("%H:%M:%S")}] [QUIZ PICK] Q: {state.question} -> [{idx + 1}] "{state.options[idx]}" (conf={conf:.2f}, {src})')
        time.sleep(0.65)
        return "picked"
