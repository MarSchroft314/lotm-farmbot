"""Live online LOTM Wiki & Wikipedia research, passage clarification, and optional LLM RAG solver."""

from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from lotm_lore import PATHWAYS, _stem_toks, norm_text

LOTM_WIKI_API = "https://lordofthemysteries.fandom.com/api.php"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"

_CACHE_LOCK = threading.Lock()
_SEARCH_CACHE: Dict[Tuple[str, str], List[str]] = {}
_PAGE_CACHE: Dict[Tuple[str, str], Tuple[str, str]] = {}  # (base_url, req_title_low) -> (resolved_title, clean_text)

_NEGATE_RE = re.compile(r"\b(?:not|never|except|incorrect|false|wrong|least)\b", re.IGNORECASE)
_SEQ_NUM_RE = re.compile(r"\b(?:sequence|seq\.?)\s*([0-9])\b", re.IGNORECASE)
_SECTION_HDR_RE = re.compile(r"(={2,5})\s*([^=\n]{1,90}?)\s*\1")

_Q_STOPWORDS = {
    "what", "which", "who", "whom", "whose", "where", "when", "why", "how",
    "is", "was", "are", "were", "be", "been", "being", "the", "of", "in",
    "to", "a", "an", "did", "does", "do", "for", "and", "or", "his", "her",
    "their", "from", "with", "into", "onto", "by", "on", "at", "as", "that",
    "this", "these", "those", "following", "not", "never", "except", "incorrect",
    "false", "wrong", "least", "name", "called", "known", "associated", "strongly",
    "ability", "abilities", "owner", "often", "mainly", "belong", "belongs",
    "move", "moved", "after", "before", "use", "used", "could", "would",
    "allow", "allows", "allowed", "him", "she", "he", "it", "its", "them",
    "pathway", "pathways",
}


@dataclass
class OnlineResult:
    best_idx: int
    confidence: float
    scores: List[float]
    source: str
    page_title: str = ""
    snippet: str = ""
    negated: bool = False


def is_negated_question(question: str) -> bool:
    """Detect negative-form quiz questions (NOT / EXCEPT / FALSE / INCORRECT / NEVER)."""
    cleaned = re.sub(r"\bnot\s+only\b", " ", question or "", flags=re.IGNORECASE)
    return bool(_NEGATE_RE.search(cleaned))


def _api_get(base_url: str, params: Dict[str, Any], timeout: float = 6.5, retries: int = 1) -> Dict[str, Any]:
    url = base_url + "?" + urllib.parse.urlencode({**params, "format": "json"})
    req = urllib.request.Request(url, headers={"User-Agent": "LOTMQuizHelper/1.0 (Python urllib)"})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            if attempt < retries:
                time.sleep(0.4)
    return {}


def _clean_wikitext(raw: str) -> str:
    if not raw:
        return ""
    # Strip references, citation templates, category/file links, HTML tags while keeping headings & text
    txt = re.sub(r"<ref[^>]*>.*?</ref>", " ", raw, flags=re.DOTALL | re.IGNORECASE)
    txt = re.sub(r"<ref[^/>]*/>", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\{\{\s*Cite[^}]*\}\}", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\[\[(?:File|Image|Category):[^\]]+\]\]", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", txt)
    txt = re.sub(r"<!--.*?-->", " ", txt, flags=re.DOTALL)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"'{2,5}", "", txt)
    # Mark section headings with explicit sentinels before collapsing newlines
    txt = _SECTION_HDR_RE.sub(lambda m: f" §HDR:{m.group(2).strip()}§ ", txt)
    txt = txt.replace("{{", " ").replace("}}", " ").replace("|", " ").replace("=", ": ")
    return re.sub(r"\s+", " ", txt).strip()


def _split_sections(cleaned_txt: str) -> List[Tuple[str, str]]:
    """Split cleaned text with §HDR:...§ markers into [(heading_low, text), ...]."""
    if not cleaned_txt:
        return []
    parts = re.split(r"§HDR:([^§]+)§", cleaned_txt)
    out: List[Tuple[str, str]] = []
    if parts[0].strip():
        out.append(("", parts[0].strip()))
    for i in range(1, len(parts) - 1, 2):
        hdr = parts[i].strip().lower()
        body = parts[i + 1].strip()
        if body:
            out.append((hdr, body))
    return out


def _wiki_search(base_url: str, srsearch: str, limit: int = 4, timeout: float = 6.5) -> List[str]:
    key = (base_url, srsearch.lower())
    with _CACHE_LOCK:
        if key in _SEARCH_CACHE:
            return list(_SEARCH_CACHE[key])
    j = _api_get(base_url, {"action": "query", "list": "search", "srsearch": srsearch, "srlimit": limit}, timeout=timeout)
    titles = [str(it["title"]) for it in j.get("query", {}).get("search", []) if it.get("title")]
    if j:
        with _CACHE_LOCK:
            _SEARCH_CACHE[key] = list(titles)
    return titles


def _fetch_wiki_pages(base_url: str, titles: List[str], timeout: float = 6.5) -> Dict[str, Tuple[str, str]]:
    """Fetch up to 8 wiki pages in one batched request. Returns {requested_low: (resolved_title, clean_text)}."""
    out: Dict[str, Tuple[str, str]] = {}
    need: List[str] = []
    with _CACHE_LOCK:
        for t in titles:
            tl = (t or "").strip().lower()
            if not tl:
                continue
            ckey = (base_url, tl)
            if ckey in _PAGE_CACHE:
                out[tl] = _PAGE_CACHE[ckey]
            elif t.strip() not in need:
                need.append(t.strip())

    if not need:
        return out

    batch = need[:8]
    if base_url == LOTM_WIKI_API:
        params: Dict[str, Any] = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "redirects": 1,
            "titles": "|".join(batch),
        }
    else:
        params = {
            "action": "query",
            "prop": "extracts",
            "exintro": 0,
            "explaintext": 1,
            "exchars": 4000,
            "redirects": 1,
            "titles": "|".join(batch),
        }

    j = _api_get(base_url, params, timeout=timeout)
    q_obj = j.get("query", {})
    norm_map = {n["to"]: n["from"] for n in q_obj.get("normalized", []) if "from" in n and "to" in n}
    redir_map: Dict[str, List[str]] = {}
    for rd in q_obj.get("redirects", []):
        if "from" in rd and "to" in rd:
            redir_map.setdefault(rd["to"], []).append(rd["from"])

    pages = q_obj.get("pages", {})
    with _CACHE_LOCK:
        for pid, p in pages.items():
            if int(pid) < 0:
                continue
            rtitle = str(p.get("title", "")).strip()
            if not rtitle:
                continue
            if base_url == LOTM_WIKI_API:
                revs = p.get("revisions", [])
                raw_txt = revs[0]["slots"]["main"]["*"] if revs else ""
                clean = _clean_wikitext(raw_txt)
            else:
                clean = re.sub(r"\s+", " ", str(p.get("extract", ""))).strip()
            if not clean:
                continue
            val = (rtitle, clean)
            aliases = {rtitle}
            for src in redir_map.get(rtitle, []):
                aliases.add(src)
                if src in norm_map:
                    aliases.add(norm_map[src])
            if rtitle in norm_map:
                aliases.add(norm_map[rtitle])
            for req_t in batch:
                if req_t.lower() in {a.lower() for a in aliases}:
                    aliases.add(req_t)
            for al in aliases:
                all_low = al.lower()
                _PAGE_CACHE[(base_url, all_low)] = val
                out[all_low] = val
    return out


def _extract_queries(question: str) -> Tuple[str, List[str], List[str], List[str]]:
    """Return (search_query, exact_phrases_low, q_words_low, pathway_ability_titles)."""
    question = re.sub(r"^\s*QUESTION\s+[A-Za-z0-9\s]{1,12}?\s+OF\s+[A-Za-z0-9]{1,4}\b[:.\-\s]*", "", question or "", flags=re.IGNORECASE)
    question = re.sub(r"\s*\bChapter\s*\d+\b\.?\s*", " ", question, flags=re.IGNORECASE)
    question = " ".join(question.split()).strip()
    # Exact quoted spans or 2-4 capitalized proper-noun spans (excluding leading Wh-word if lowercase stopword)
    phrases: List[str] = []
    for m in re.findall(r'"([^"]{3,60})"|\u201c([^\u201d]{3,60})\u201d', question or ""):
        ph = (m[0] or m[1]).strip().lower()
        if ph and ph not in phrases:
            phrases.append(ph)
    for m in re.findall(r"\b([A-Z][a-z0-9'-]+(?:\s+(?:of|the|and|for|in)?\s*[A-Z0-9][a-z0-9'-]+){1,3})\b", question or ""):
        ph = " ".join(m.split()).strip().lower()
        if len(ph) >= 5 and ph not in phrases and not ph.startswith(("which ", "what ", "who ", "where ")):
            phrases.append(ph)

    # Keywords for MediaWiki search (strip possessive 's so e.g. "Ludwig's" -> "Ludwig")
    q_for_toks = re.sub(r"['\u2019]s\b", "", question or "")
    raw_toks = re.findall(r"[A-Za-z0-9'-]+", q_for_toks)
    caps = [t for t in raw_toks[1:] if t[0].isupper() and t.lower() not in _Q_STOPWORDS]
    rest = [t for t in raw_toks if t.lower() not in _Q_STOPWORDS and len(t) >= 2 and t not in caps]
    sq_toks = (caps + rest)[:5]
    if not sq_toks:
        sq_toks = [t for t in raw_toks if len(t) >= 2][:4]
    srsearch = " ".join(sq_toks)

    # Key question words for local window matching (preserve sequence numbers if present)
    qn = norm_text(question)
    q_words = [w for w in qn.split() if (len(w) >= 3 or w.isdigit()) and w not in _Q_STOPWORDS]

    # Detect referenced pathways/potions to pre-fetch <Pathway> Pathway/Abilities
    hint_titles: List[str] = []
    for pw in PATHWAYS:
        pname = str(pw["name"])
        matched = False
        for al in [pname, *pw["aliases"]]:  # type: ignore[misc]
            aln = norm_text(str(al))
            if len(aln) >= 4 and re.search(rf"\b{re.escape(aln)}\b", qn):
                matched = True
                break
        if not matched:
            for pot in pw["seqs"].values():  # type: ignore[attr-defined]
                pn = norm_text(str(pot))
                if len(pn) >= 5 and re.search(rf"\b{re.escape(pn)}\b", qn):
                    matched = True
                    break
        if matched:
            t_ab = f"{pname} Pathway/Abilities"
            if t_ab not in hint_titles:
                hint_titles.append(t_ab)

    return srsearch, phrases, q_words, hint_titles[:2]


def _make_excerpt(text: str, pos: int, span: int = 110) -> str:
    lo = max(0, pos - span)
    hi = min(len(text), pos + span)
    seg = text[lo:hi].replace("§HDR:", "").replace("§", " ").strip()
    if lo > 0:
        seg = "..." + seg
    if hi < len(text):
        seg = seg + "..."
    return re.sub(r"\s+", " ", seg)


def _score_evidence_pages(
    question: str,
    options: List[str],
    phrases: List[str],
    q_words: List[str],
    q_pages: Dict[str, Tuple[str, str]],
    opt_pages: Dict[str, Tuple[str, str]],
) -> Tuple[List[float], List[str], List[str], List[str]]:
    """Score options using section-aware proximity on q_pages and phrase-aware windows on opt_pages."""
    m_seq = _SEQ_NUM_RE.search(question)
    q_seq = m_seq.group(1) if m_seq else None
    q_stems = _stem_toks(question) - _Q_STOPWORDS
    target_pots = []
    qn = norm_text(question)
    for pw in PATHWAYS:
        for pot in pw["seqs"].values():  # type: ignore[attr-defined]
            pn = norm_text(str(pot))
            if len(pn) >= 5 and re.search(rf"\b{re.escape(pn)}\b", qn):
                target_pots.append(pn)

    scores = [0.0] * len(options)
    best_titles = [""] * len(options)
    best_snips = [""] * len(options)
    collected_excerpts: List[str] = []

    # Deduplicate fetched pages by resolved title for q_pages
    seen_q_pages: Dict[str, str] = {}
    for rtitle, body in q_pages.values():
        if rtitle not in seen_q_pages:
            seen_q_pages[rtitle] = body

    def upd(idx: int, val: float, title: str, snip: str) -> None:
        if val > scores[idx]:
            scores[idx] = val
            best_titles[idx] = title
            best_snips[idx] = snip
        if snip and len(collected_excerpts) < 5:
            tag = f"[{title}] {snip}"
            if tag not in collected_excerpts:
                collected_excerpts.append(tag)

    # A. Section-aware option search across query pages (search results + pathway abilities pages)
    for rtitle, body in seen_q_pages.items():
        sections = _split_sections(body) or [("", body)]
        for hdr, sec_txt in sections:
            sec_low = sec_txt.lower()
            sec_boost = 1.0
            hm = _SEQ_NUM_RE.search(hdr)
            if q_seq is not None and hm is not None:
                sec_boost = 2.6 if hm.group(1) == q_seq else 0.20
            elif target_pots and any(tp in hdr for tp in target_pots):
                sec_boost = 2.6
            elif hdr == "":
                sec_boost = 1.15

            for i, opt in enumerate(options):
                ol = (opt or "").strip().lower()
                if not ol:
                    continue
                ow_raw = [w for w in norm_text(ol).split() if len(w) >= 3]
                ow = [w for w in ow_raw if w not in _Q_STOPWORDS] or ow_raw
                pat = rf"\b{re.escape(ol)}\b" if len(ol) <= 5 else re.escape(ol)
                matches = list(re.finditer(pat, sec_low))[:8]
                if matches:
                    for m in matches:
                        wlo, whi = max(0, m.start() - 260), min(len(sec_low), m.end() + 260)
                        win = sec_low[wlo:whi]
                        ph_hits = sum(1 for ph in phrases if ph in win)
                        win_stems = _stem_toks(win)
                        w_hits = len(q_stems & win_stems) if q_stems else sum(1 for w in q_words if w in win)
                        raw_sc = (0.35 + 0.85 * ph_hits + 0.20 * w_hits) * sec_boost
                        upd(i, raw_sc, rtitle, _make_excerpt(sec_txt, m.start()))
                elif len(ow) >= 2:
                    probes: List[str] = []
                    for w in sorted(ow, key=len, reverse=True)[:2]:
                        st = min(_stem_toks(w), key=len) if len(w) >= 4 else w
                        if st not in probes:
                            probes.append(st)
                        if w not in probes:
                            probes.append(w)
                    seen_m = []
                    for pr in probes:
                        if not seen_m:
                            seen_m = list(re.finditer(re.escape(pr), sec_low))[:8]
                    for m in seen_m:
                        wlo, whi = max(0, m.start() - 240), min(len(sec_low), m.end() + 240)
                        win = sec_low[wlo:whi]
                        win_stems = _stem_toks(win)
                        oh = sum(1 for w in ow if w in win or bool(_stem_toks(w) & win_stems)) / len(ow)
                        if oh >= 0.60:
                            ph_hits = sum(1 for ph in phrases if ph in win)
                            q_cov = (len(q_stems & win_stems) / max(1, len(q_stems))) if q_stems else 0.0
                            raw_sc = 0.85 * oh * (0.40 + 0.70 * ph_hits + q_cov) * sec_boost
                            upd(i, raw_sc, rtitle, _make_excerpt(sec_txt, m.start()))

    # B. Option's own Wiki page scoring (exact phrases + key question words in intro & best window)
    for i, opt in enumerate(options):
        key = (opt or "").strip().lower()
        if not key or key not in opt_pages:
            continue
        rtitle, body = opt_pages[key]
        body_clean = body.replace("§HDR:", "").replace("§", " ")
        bl = body_clean.lower()

        # Intro boost (first 1600 chars)
        intro = bl[:1600]
        ph_intro = sum(1 for ph in phrases if ph in intro)
        intro_stems = _stem_toks(intro)
        q_intro_cov = (len(q_stems & intro_stems) / max(1, len(q_stems))) if q_stems else 0.0
        if ph_intro > 0 or q_intro_cov >= 0.25:
            upd(i, (1.10 * ph_intro + 1.05 * q_intro_cov) * 1.4, rtitle, _make_excerpt(body_clean, 0, span=140))

        # Best window around exact phrases or top question words anywhere on option page
        probes = list(phrases) + q_words[:4]
        for pr in probes:
            for m in list(re.finditer(re.escape(pr), bl))[:6]:
                wlo, whi = max(0, m.start() - 260), min(len(bl), m.end() + 260)
                win = bl[wlo:whi]
                ph_hits = sum(1 for ph in phrases if ph in win)
                win_stems = _stem_toks(win)
                w_hits = len(q_stems & win_stems) if q_stems else sum(1 for w in q_words if w in win)
                raw_sc = 1.10 * ph_hits + 0.25 * w_hits
                upd(i, raw_sc, rtitle, _make_excerpt(body_clean, m.start()))

    return scores, best_titles, best_snips, collected_excerpts


def _call_llm_rag(question: str, options: List[str], excerpts: List[str], api_key: str, model: str = "") -> Optional[Tuple[int, str]]:
    """Optional cloud LLM clarifier grounded on retrieved Wiki excerpts (only runs when API key is provided)."""
    key = (api_key or "").strip() or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
    if not key or not excerpts:
        return None
    ctx = "\n".join(excerpts)[:2500]
    prompt = (
        "Answer the Lord of the Mysteries multiple-choice question strictly using the Wiki excerpts below. "
        'Reply ONLY with compact JSON: {"choice": <1-4>, "reason": "<short quote>"}.\n\n'
        f"Question: {question}\n"
        f"1: {options[0]}\n2: {options[1]}\n3: {options[2]}\n4: {options[3]}\n\n"
        f"Wiki Excerpts:\n{ctx}"
    )
    try:
        if key.startswith("sk-"):
            mdl = model or "gpt-4o-mini"
            payload = json.dumps({
                "model": mdl,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.0,
                "max_tokens": 120,
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=payload,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            )
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            txt = data["choices"][0]["message"]["content"]
        else:
            mdl = model or "gemini-2.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={urllib.parse.quote(key)}"
            payload = json.dumps({
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.0, "maxOutputTokens": 120},
            }).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            txt = data["candidates"][0]["content"]["parts"][0]["text"]
        m = re.search(r"\{.*\}", txt, re.DOTALL)
        parsed = json.loads(m.group(0) if m else txt)
        ch = int(parsed.get("choice", 0))
        if 1 <= ch <= len(options):
            return ch - 1, str(parsed.get("reason", ""))[:120]
    except Exception:
        return None
    return None


def seek_online_answer(
    question: str,
    options: List[str],
    timeout: float = 7.0,
    api_key: str = "",
    model: str = "",
) -> OnlineResult:
    """Search LOTM Fandom Wiki (plus Wikipedia fallback) and clarify the best option online."""
    valid_idxs = [i for i, o in enumerate(options) if norm_text(o)]
    negated = is_negated_question(question)
    empty_res = OnlineResult(
        best_idx=valid_idxs[0] if valid_idxs else 0,
        confidence=0.0,
        scores=[0.0] * len(options),
        source="online_none",
        negated=negated,
    )
    if not question or not valid_idxs:
        return empty_res

    srsearch, phrases, q_words, hint_titles = _extract_queries(question)
    per_req_t = max(2.5, min(6.5, timeout))

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            f_srch = ex.submit(_wiki_search, LOTM_WIKI_API, srsearch, 4, per_req_t)
            f_optp = ex.submit(_fetch_wiki_pages, LOTM_WIKI_API, options, per_req_t)
            f_hint = ex.submit(_fetch_wiki_pages, LOTM_WIKI_API, hint_titles, per_req_t) if hint_titles else None

            srch_titles = f_srch.result(timeout=timeout)
            hint_pages = f_hint.result(timeout=timeout) if f_hint is not None else {}
            opt_pages = f_optp.result(timeout=timeout)

        # Retry with shorter 2-term search if long phrase query returned 0 hits
        if not srch_titles:
            sq_parts = srsearch.split()
            if len(sq_parts) >= 3:
                srch_titles = (
                    _wiki_search(LOTM_WIKI_API, " ".join(sq_parts[:2]), 4, per_req_t)
                    or _wiki_search(LOTM_WIKI_API, f"{sq_parts[0]} {sq_parts[-1]}", 4, per_req_t)
                    or _wiki_search(LOTM_WIKI_API, sq_parts[0], 4, per_req_t)
                )

        # Fetch top 3 search result pages (avoid re-fetching already fetched titles)
        already = {t.lower() for t in hint_pages} | {v[0].lower() for v in hint_pages.values()}
        need_srch = [t for t in srch_titles[:3] if t.lower() not in already]
        q_pages = dict(hint_pages)
        if need_srch:
            q_pages.update(_fetch_wiki_pages(LOTM_WIKI_API, need_srch, per_req_t))

        scores, titles, snips, excerpts = _score_evidence_pages(question, options, phrases, q_words, q_pages, opt_pages)
        source_tag = "wiki_evidence"

        # Wikipedia fallback if LOTM Wiki produced weak evidence (< 0.40)
        if max(scores) < 0.40:
            wp_titles = _wiki_search(WIKIPEDIA_API, srsearch, 3, per_req_t)
            wp_pages = _fetch_wiki_pages(WIKIPEDIA_API, wp_titles[:3], per_req_t) if wp_titles else {}
            wp_opt_pages = _fetch_wiki_pages(WIKIPEDIA_API, options, per_req_t)
            wp_scores, wp_titles_b, wp_snips, wp_excerpts = _score_evidence_pages(
                question, options, phrases, q_words, wp_pages, wp_opt_pages
            )
            if max(wp_scores) > max(scores):
                scores, titles, snips, excerpts = wp_scores, wp_titles_b, wp_snips, wp_excerpts
                source_tag = "wikipedia_evidence"
    except Exception:
        return empty_res

    # Optional RAG LLM clarification over top retrieved excerpts
    llm_pick = _call_llm_rag(question, options, excerpts, api_key=api_key, model=model)
    if llm_pick is not None:
        l_idx, l_reason = llm_pick
        return OnlineResult(
            best_idx=l_idx,
            confidence=0.95,
            scores=scores,
            source="llm_rag",
            page_title=titles[l_idx] or "Wiki+LLM",
            snippet=l_reason or snips[l_idx],
            negated=negated,
        )

    if negated:
        pos_strong = [s for s in scores if s >= 0.45]
        if len(pos_strong) >= 2:
            best_idx = min(valid_idxs, key=lambda i: scores[i])
            top_pos = max(pos_strong)
            margin = top_pos - scores[best_idx]
            conf = min(1.0, max(0.70, 0.55 + 0.35 * (margin / max(0.5, top_pos))))
            # Show proving title/snippet from the highest positive distractor to clarify why others ARE abilities
            proof_i = max(valid_idxs, key=lambda i: scores[i])
            return OnlineResult(
                best_idx=best_idx,
                confidence=conf,
                scores=scores,
                source="wiki_negated",
                page_title=titles[proof_i],
                snippet=snips[proof_i],
                negated=True,
            )

    best_idx = max(valid_idxs, key=lambda i: scores[i])
    raw_best = scores[best_idx]
    sorted_s = sorted(scores, reverse=True)
    second = sorted_s[1] if len(sorted_s) > 1 else 0.0
    if raw_best <= 0.0:
        return empty_res

    margin = max(0.0, raw_best - second)
    conf = min(1.0, 0.35 * min(1.0, raw_best / 1.4) + 0.45 * min(1.0, raw_best / 2.2) + 0.20 * min(1.0, margin / 0.5))
    return OnlineResult(
        best_idx=best_idx,
        confidence=conf,
        scores=scores,
        source=source_tag,
        page_title=titles[best_idx],
        snippet=snips[best_idx],
        negated=negated,
    )


def explain_online_answer(question: str, correct_answer: str, timeout: float = 4.5) -> str:
    """Retrieve a concise LOTM Wiki excerpt explaining why `correct_answer` is right."""
    ans = (correct_answer or "").strip()
    if not question or not ans:
        return ""
    try:
        srsearch, phrases, q_words, hint_titles = _extract_queries(question)
        per_req_t = max(2.0, min(5.0, timeout))
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            f_srch = ex.submit(_wiki_search, LOTM_WIKI_API, srsearch, 2, per_req_t) if srsearch else None
            f_optp = ex.submit(_fetch_wiki_pages, LOTM_WIKI_API, [ans], per_req_t)
            f_hint = ex.submit(_fetch_wiki_pages, LOTM_WIKI_API, hint_titles[:1], per_req_t) if hint_titles else None

            srch_titles = f_srch.result(timeout=timeout) if f_srch is not None else []
            hint_pages = f_hint.result(timeout=timeout) if f_hint is not None else {}
            opt_pages = f_optp.result(timeout=timeout)

        already = {t.lower() for t in hint_pages} | {v[0].lower() for v in hint_pages.values()}
        need_srch = [t for t in srch_titles[:2] if t.lower() not in already]
        q_pages = dict(hint_pages)
        if need_srch:
            q_pages.update(_fetch_wiki_pages(LOTM_WIKI_API, need_srch, per_req_t))

        scores, titles, snips, excerpts = _score_evidence_pages(question, [ans], phrases, q_words, q_pages, opt_pages)
        title = titles[0] if titles else ""
        snip = snips[0] if snips else ""
        if not snip and excerpts:
            raw_ex = excerpts[0]
            if raw_ex.startswith("[") and "] " in raw_ex:
                title, snip = raw_ex[1:].split("] ", 1)
            else:
                snip = raw_ex
        if not snip:
            kws = sorted(
                {w for w in (q_words + norm_text(ans).split()) if len(w) >= 4 and w not in _Q_STOPWORDS},
                key=len,
                reverse=True,
            )
            for rtitle, body in list(q_pages.values()) + list(opt_pages.values()):
                bl = body.lower()
                for kw in kws[:5]:
                    pos = bl.find(kw)
                    if pos >= 0:
                        title = rtitle
                        snip = _make_excerpt(body, pos, span=115)
                        break
                if snip:
                    break
        if not snip:
            # Fallback: try direct Wikipedia extract on answer if LOTM Wiki had no snippet
            wp_pages = _fetch_wiki_pages(WIKIPEDIA_API, [ans], per_req_t)
            if ans.lower() in wp_pages:
                wt, wb = wp_pages[ans.lower()]
                return f"Wikipedia ({wt}): {wb[:200].strip()}"
            return ""
        clean_snip = re.sub(r"[*#;]+", " ", snip)
        clean_snip = re.sub(r"\s+", " ", clean_snip).strip()
        if len(clean_snip) > 220:
            clean_snip = clean_snip[:217].rstrip() + "..."
        return f"Wiki ({title}): {clean_snip}" if title else clean_snip
    except Exception:
        return ""
