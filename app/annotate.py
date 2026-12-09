"""Adaptive subtitles: generate contextual annotations with unified IRT difficulty parameters.

One run produces user-independent annotations for a video:
  - Words get contextual Chinese glosses from the LLM, and IRT difficulty (b, a) from the local
    30k-lemma word_difficulty.json table (calibrated on British Council KVL Mandarin + ECDICT + wordfreq).
  - Phrases / idioms and non-primary word senses ("sense" with short English meaning anchors) are
    extracted by the LLM and graded 1-5 on a Chinese-learner scale, then mapped to (b, a).
  - Culturally notable proper nouns ("proper") get short background glosses (shown on first occurrence).
The browser extension and web player compute P(unknown) locally in real time for any learner profile.

    python annotate.py data/ID.en.srt --title "Video title"   # full run
    python annotate.py data/ID.en.srt --dry-run               # candidate step only, no API
    python annotate.py data/ID.en.srt --export-srt 5000       # .srt for one level, from the JSON
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import srt

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).parent          # app/: data/ next to the code
PROJECT = ROOT.parent                 # repository root: .env and the API cache when run from source
CACHE_DIR = PROJECT / ".cache"
MIN_RANK = 1500                       # fallback only if word_difficulty.json is absent
LEVELS = [1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 10000, 12000, 15000]   # shown vocabulary (70% rank)

# Chinese-learner calibrated 1-5 grade -> IRT difficulty b_p (matches vocab_test_cat.json v2)
GRADE_B = {1: 6.8, 2: 7.7, 3: 8.6, 4: 9.5, 5: 10.4}
PHRASE_A = 1.8
OOV_WORD_B = 10.3                     # ~30,000 rank fallback for rare / misspelled words not in the 30k table
PROPER_B = 9.0

SKIP_ENTS = {
    "PERSON", "ORG", "GPE", "LOC", "NORP", "FAC", "DATE", "TIME",
    "MONEY", "PERCENT", "QUANTITY", "ORDINAL", "CARDINAL", "PRODUCT", "EVENT", "WORK_OF_ART",
}
CONTENT_POS = {"NOUN", "VERB", "ADJ", "ADV"}
BASIC_ACRONYMS = {"US", "UK", "TV", "OK", "AI", "IT", "PC", "AM", "PM", "VIP", "APP", "ID", "VS", "CD", "DVD", "USB", "URL", "PDF", "GPS"}

_nlp = None


def nlp():
    global _nlp
    if _nlp is None:
        import spacy
        _nlp = spacy.load("en_core_web_sm")
    return _nlp


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def snap_level(x) -> int:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return 5000
    return min(LEVELS, key=lambda lv: abs(lv - x))


# ------------------------------------------------ local difficulty & ranks ---

DIFF_FILE = Path(__file__).parent / "data" / "word_difficulty.json"
RANKS_FILE = Path(__file__).parent / "data" / "ranks_en.txt"


@functools.lru_cache(maxsize=1)
def load_difficulty() -> tuple[dict[str, tuple[float, float]], set[str], float]:
    """Load the 30k-lemma IRT difficulty table -> ({lemma: (b, a)}, basic_floor_set, default_a)."""
    if DIFF_FILE.exists():
        d = json.loads(DIFF_FILE.read_text(encoding="utf-8"))
        words = {w: (float(v[0]), float(v[1])) for w, v in d.get("words", {}).items()}
        floor = set(d.get("basic_floor") or [])
        return words, floor, float(d.get("default_a", 2.0))
    return {}, set(), 2.0


@functools.lru_cache(maxsize=1)
def load_aliases() -> dict[str, str]:
    """Load exact inflection -> base lemma alias map exported alongside word_difficulty.json."""
    if DIFF_FILE.exists():
        d = json.loads(DIFF_FILE.read_text(encoding="utf-8"))
        return d.get("aliases") or {}
    return {}


@functools.lru_cache(maxsize=2)
def load_ranks(n: int = 100_000) -> dict[str, int]:
    if RANKS_FILE.exists():
        words = RANKS_FILE.read_text(encoding="utf-8").splitlines()[:n]
    else:
        from wordfreq import top_n_list
        words = top_n_list("en", n)
    return {w: i + 1 for i, w in enumerate(words) if w}


def lookup_word(diff_map: dict[str, tuple[float, float]], raw: str, lemma: str) -> tuple[str, tuple[float, float] | None]:
    """Resolve a single word against diff_map + inflection aliases, guarding against spaCy mis-lemmatisation
    (e.g. data->datum, politics->politic, taxes->taxis, comics->comic_strip, cookies->cooky, higher->higher)."""
    aliases = load_aliases()
    best_k: str | None = None
    best_h: tuple[float, float] | None = None
    for cand in (raw, aliases.get(raw), lemma, aliases.get(lemma)):
        if not cand:
            continue
        h = diff_map.get(cand)
        if h and (best_h is None or h[0] < best_h[0]):
            best_k, best_h = cand, h
    return (best_k, best_h) if best_h is not None else (lemma, None)


def find_candidates(texts: list[str]) -> list[list[dict]]:
    """For each cue: [{word, lemma, b}] content words above the global basic floor."""
    diff_map, basic_floor, _ = load_difficulty()
    use_diff = bool(diff_map)
    ranks = {} if use_diff else load_ranks()
    big = 10**9

    starts, pos = [], 0
    for t in texts:
        starts.append(pos)
        pos += len(t) + 1
    doc = nlp()(" ".join(texts))

    def cue_of(char_idx: int) -> int:
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= char_idx:
                lo = mid
            else:
                hi = mid - 1
        return lo

    tags = [m.span() for m in re.finditer(r"\[[^\]]*\]", doc.text)]

    out: list[list[dict]] = [[] for _ in texts]
    seen: list[set[str]] = [set() for _ in texts]
    for tok in doc:
        if not tok.is_alpha:
            continue
        if any(a <= tok.idx < b for a, b in tags):
            continue
        # Preserve non-basic ALL-CAPS acronyms (e.g. AIDS, PTSD, FDA, NATO, IPO, STEM) even though spaCy tags them PROPN
        if tok.text.isupper() and 2 <= len(tok.text) <= 6 and tok.text not in BASIC_ACRONYMS:
            i = cue_of(tok.idx)
            k = tok.text.lower()
            if k not in seen[i]:
                seen[i].add(k)
                out[i].append({"word": tok.text, "lemma": k, "b": PROPER_B, "acronym": True})
            continue
        if tok.is_stop or len(tok.text) < 3:
            continue
        if tok.ent_type_ in SKIP_ENTS or tok.pos_ == "PROPN" or tok.pos_ not in CONTENT_POS:
            continue
        lemma = tok.lemma_.lower()
        low = tok.text.lower()
        if use_diff:
            lemma, hit = lookup_word(diff_map, low, lemma)
            if lemma in basic_floor or low in basic_floor:
                continue
            b = hit[0] if hit else OOV_WORD_B
        else:
            r = min(ranks.get(lemma, big), ranks.get(low, big))
            if r <= MIN_RANK:
                continue
            b = math.log(min(r, 50_000))
        i = cue_of(tok.idx)
        if lemma in seen[i]:
            continue
        seen[i].add(lemma)
        out[i].append({"word": tok.text, "lemma": lemma, "b": round(b, 3)})
    return out


# ---------------------------------------------------------------- LLM step ---

ANNOTATE_PROMPT = """You annotate English video subtitles for Chinese learners of English.
Do NOT guess difficulty levels for ordinary single words — a local psychometric table handles single-word difficulty.
Your job is strictly contextual: give accurate contextual glosses, extract non-literal phrases, catch non-primary word senses, and briefly explain culturally notable proper nouns.

Input: JSON object {"video_title": "...", "lines": [...]} where each line has id, prev, line, next, and "candidates" (non-basic single words found in the line). Use "video_title" and neighbours to understand the topic, speakers, and cultural references.

For each line, output the items worth annotating:
1. "word" (ordinary candidate words used in their normal primary sense):
   - Return EVERY candidate word, EXCEPT plain filler words / interjections (yeah, um, wow, bye, okay) and sound effects ("[laughter]").
   - If a candidate word is misspelled or garbled (auto captions), infer the intended word from context and gloss it.
   - If a candidate word is actually used in a NON-PRIMARY meaning here, mark it as "sense" instead (see #3).
   - Fields: {"span": "...", "zh": "...", "kind": "word"} (NO level/grade needed).

2. "phrase" (non-literal phrasal verbs, idioms, fixed expressions — read EVERY line, even with empty candidates):
   - Extract expressions whose meaning is NOT obvious from the individual words.
   - Skip transparent literal phrases (go away, call me back, wait a minute, sit down, go to the bathroom).
   - Rate "grade" (1 to 5) strictly for CHINESE learners (Chinese students know far fewer phrases than single words):
       1 = middle/high-school textbook staples: give up, in fact, at least, find out, make sure, look forward to, take place, deal with, on purpose
       2 = Gaokao common phrasal verbs/collocations: put off, turn down, show up, come across, carry out, break down, end up, run out of, turn out
       3 = CET-4/CET-6/Kaoyan expressions: take for granted, in the long run, figure out, make up for, keep track of, call for, rule out, boil down to, shed light on
       4 = authentic spoken/media idioms & literally misleading phrases: for good, from scratch, break even, at stake, cut corners, double down, bite the bullet, on the fence, ballpark figure, play it by ear
       5 = rare/formal idioms: beg the question, toe the line, in the doldrums, a tall order, par for the course, split hairs, to no avail
   - Fields: {"span": "...", "zh": "...", "kind": "phrase", "grade": 3}

3. "sense" (GENUINELY NON-PRIMARY meaning, unusual part-of-speech usage, OR unfamiliar colloquial slang/address terms):
   - ONLY use "sense" when a Chinese learner who already knows the word's primary schoolbook meaning would be genuinely CONFUSED or MISLED by THIS sentence's meaning!
   - Good examples: "wage a revolution" (发动 ≠ 工资, sense="conduct", grade=4), "Supreme Court justice" (大法官 ≠ 正义, sense="judge", grade=4), "cut from the team" (被淘汰 ≠ 切, sense="exclude", grade=4), "upset the order" (打乱, sense="disrupt", grade=4), "address the risks" (应对, sense="handle", grade=3), "pitch an idea" (推销, sense="promote", grade=4), "blood vessel" (血管, sense="tube", grade=4), "table a proposal" (搁置, sense="postpone", grade=4), "overcame a depression" (经济萧条 ≠ 抑郁, sense="downturn", grade=3), unfamiliar colloquial address/slang like "Buster" (小子, sense="kid", grade=3) or "pal" (伙计, sense="friend", grade=3).
   - STRICTLY DO NOT mark common textbook meanings as "sense" — even if a word has two well-known meanings! Never tag: "grade" (年级/成绩), "paper" (纸/作文/论文), "matter" (问题/要紧), "raise" (举起/抚养), "fight" (打架/抗击), "act" (行动/举止), "apply" (申请/适用), "adjust" (调整/适应), "military" (军事/军队), "single" (单个/单亲), "define" (定义/决定), "write" (写/塑造), "push" (推/督促), "folks" (大家). Treat those as ordinary "word" (if in candidates) or skip them (if basic).
   - Multi-word expressions like "tune in", "reality TV", "stand up for" belong in "phrase" (#2), NOT single-word "sense".
   - Provide:
     * "grade": 3-5 on the Chinese-learner scale (rarely 2; if a meaning is basic middle/high-school level, do NOT tag it as "sense").
     * "sense": a 1-2 word lowercase English anchor naming THIS specific meaning (e.g. "conduct", "judge", "exclude", "kid") so different meanings of the same word stay separate.
   - Fields: {"span": "...", "zh": "...", "kind": "sense", "grade": 4, "sense": "conduct"}

4. "proper" (proper nouns and acronyms that help a Chinese viewer understand the video):
   - Annotate:
     * Non-basic ALL-CAPS acronyms for diseases/medicine, agencies, economics, science, or institutions (e.g. "AIDS" → "艾滋病", "PTSD" → "创伤后应激障碍", "FDA" → "美国食药监局", "NATO" → "北约", "IPO" → "首次公开募股", "STEM" → "理工科"). Always gloss acronyms listed in candidates!
     * Famous foreign historical/public figures and fictional characters from movies/TV/books/games (e.g. "Luke Skywalker" → "天行者卢克", "Darth Vader" → "达斯·维达", "Lincoln" → "林肯").
     * Non-basic place names, states, cities, schools (e.g. "Arlington" → "阿灵顿市", "Virginia" → "弗吉尼亚州", "Wakefield High School" → "威克菲尔德中学").
     * Companies, institutions, government bodies, works, and cultural references Chinese viewers may not know (e.g. "PBS" → "美国公共电视网", "Supreme Court" → "美国最高法院", "Lockheed Martin" → "洛克希德·马丁", "Ivy League" → "常春藤盟校").
     * People mentioned in the video whose role/identity is clear from video_title or surrounding lines (e.g. a speech host introduced on stage: "Tim Spicer" → "司仪蒂姆·斯派塞"). Never invent bios for random unknown first names with no context.
   - Skip ONLY ultra-basic countries/megacities (China, America, US, UK, London, New York, Beijing, Tokyo), ultra-basic acronyms (US, UK, TV, OK, AI, AM, PM), mega-brands everyone knows (Google, Apple, YouTube, Facebook, Microsoft), and uncontextualized everyday first names (John, Mary, Tom, Sarah).
   - Fields: {"span": "...", "zh": "...", "kind": "proper"}

Formatting rules:
- "span": copied EXACTLY from "line" (same case and spelling), no extra surrounding words.
- "zh": ONE concise Simplified Chinese gloss for THIS exact sentence: 2-6 chars (up to 10 for proper nouns). No "/", "；", alternatives, or parentheses.
- Never force the same gloss across lines if a word's meaning changes.
- At most 7 items per line; lines with nothing worth annotating get an empty list.

Reply with JSON only:
{"items": [{"id": <line id>, "notes": [{"span": "...", "zh": "...", "kind": "word"}]}]}"""

GLOSS_PROMPT = """Chinese learners of English need short contextual glosses for these words from video subtitles.
Each item has id, word, and the line it appears in (with prev / next lines for context).
The word may be misspelled (auto-generated captions) or invented: infer the intended word from context and gloss it.
For each item return:
- "zh": ONE concise Simplified Chinese gloss for this context, 2-6 characters, no alternatives
- or "skip": true if the word is an ordinary person's name, a sound effect, an interjection or a filler word.
Reply with JSON only: {"items": [{"id": 0, "zh": "..."}]}"""

FALLBACK_B = math.log(4000)   # rarer candidate words skipped by the first pass get a second, focused pass


def missing_candidates(texts: list[str], ids, cands: list[list[dict]], placed: dict) -> list[tuple[int, str]]:
    """Rarer candidate words (b >= FALLBACK_B) that no annotation on their line covers."""
    out = []
    for i in ids:
        spans = [texts[i][n["s"]:n["e"]].lower() for n in placed.get(i, [])]
        for c in cands[i]:
            b = c.get("b") if "b" in c else math.log(max(1, c.get("rank", 50000)))
            if b >= FALLBACK_B and not any(c["word"].lower() in s for s in spans):
                out.append((i, c["word"]))
    return out


def gloss_missing(client, model: str, effort: str, texts: list[str], missing: list[tuple[int, str]],
                  usage: dict | None = None) -> dict[int, list[dict]]:
    """Second chance for skipped rarer words -> extra raw notes per line {line id: [note, ...]}."""
    extra: dict[int, list[dict]] = {}
    for k0 in range(0, len(missing), 40):
        chunk = missing[k0:k0 + 40]
        payload = []
        for k, (i, w) in enumerate(chunk):
            ctx = context_item(texts, i)
            payload.append({"id": k, "word": w, "prev": ctx["prev"], "line": ctx["line"], "next": ctx["next"]})
        data = call_json(client, model, effort, GLOSS_PROMPT, payload, usage=usage)
        for it in data.get("items", []):
            try:
                k = int(it["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (0 <= k < len(chunk)) or it.get("skip") or not str(it.get("zh", "")).strip():
                continue
            i, w = chunk[k]
            extra.setdefault(i, []).append({"span": w, "zh": it["zh"], "kind": "word"})
    return extra


TRANSLATE_PROMPT = """Translate English video subtitle lines into natural Simplified Chinese subtitles.
Each item has id, prev, line, next. A sentence may continue across lines: translate ONLY the words
in THIS line (not the rest of the sentence from prev/next), using the neighbours just to get the
meaning right. Be concise like real subtitles. Keep product and company names in English.
Return exactly one item per input item, same ids, same order. "src" = the first 4 words of the
line, copied exactly, so the translation can be matched to its line.

Reply with JSON only: {"items": [{"id": <line id>, "src": "first four words", "zh": "..."}]}"""


_usage_lock = threading.Lock()
USAGE_FIELDS = ("calls", "input", "cached_input", "output", "reasoning")


def record_usage(resp, model: str, effort: str, label: str, sink: dict | None) -> None:
    u = getattr(resp, "usage", None)
    if not u:
        return
    din, dout = getattr(u, "prompt_tokens_details", None), getattr(u, "completion_tokens_details", None)
    cached = getattr(din, "cached_tokens", 0) or getattr(u, "prompt_cache_hit_tokens", 0) or 0
    rec = {"calls": 1, "input": u.prompt_tokens or 0, "cached_input": cached,
           "output": u.completion_tokens or 0, "reasoning": getattr(dout, "reasoning_tokens", 0) or 0}
    with _usage_lock:
        if sink is not None:
            acc = sink.setdefault(label, dict.fromkeys(USAGE_FIELDS, 0))
            for k in USAGE_FIELDS:
                acc[k] += rec[k]
        CACHE_DIR.mkdir(exist_ok=True)
        with open(CACHE_DIR / "usage.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "model": model, "effort": effort,
                                "label": label, **rec}) + "\n")


def usage_total(sink: dict) -> dict:
    return {k: sum(v.get(k, 0) for v in sink.values()) for k in USAGE_FIELDS}


def call_json(client, model: str, effort: str, system: str, payload, usage: dict | None = None) -> dict:
    blob = json.dumps([model, effort, system, payload], ensure_ascii=False)
    cache_file = CACHE_DIR / f"{hashlib.sha256(blob.encode()).hexdigest()[:24]}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    label = {ANNOTATE_PROMPT: "annotate", TRANSLATE_PROMPT: "translate", GLOSS_PROMPT: "gloss"}.get(system, "other")
    import providers
    extra = providers.chat_options(model, effort)
    last_err = None
    for _ in range(2):
        try:
            resp = client.chat.completions.create(
                model=model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                **extra,
            )
            record_usage(resp, model, effort, label, usage)
            text = (resp.choices[0].message.content or "").strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
            data = json.loads(text)
            CACHE_DIR.mkdir(exist_ok=True)
            cache_file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            return data
        except Exception as e:
            acc = providers.account_error(e)
            if acc:                 # bad key/code, no credit left: retrying won't help, tell the user
                raise acc from None
            last_err = e
    print(f"  ! batch failed: {last_err}", flush=True)
    return {"items": []}


RUN_USAGE: dict = {}


def run_batches(label, ids, make_item, system, model, effort, batch_size, workers=8, wrap=None):
    from openai import OpenAI

    client = OpenAI()
    batches = [ids[k:k + batch_size] for k in range(0, len(ids), batch_size)]

    def run(batch):
        items = [make_item(i) for i in batch]
        payload = wrap(items) if wrap else items
        return call_json(client, model, effort, system, payload, usage=RUN_USAGE)

    results = []
    with ThreadPoolExecutor(workers) as pool:
        for n, data in enumerate(pool.map(run, batches), 1):
            results.extend(data.get("items", []))
            print(f"  {label}: batch {n}/{len(batches)}", flush=True)
    return results


def context_item(texts, i):
    return {
        "id": i,
        "prev": texts[i - 1] if i > 0 else "",
        "line": texts[i],
        "next": texts[i + 1] if i + 1 < len(texts) else "",
    }


# ------------------------------------------------------------ post-process ---

def clean_zh(zh: str) -> str:
    """Keep one gloss: drop parenthesised asides, keep the first of '/'- or '；'-separated options."""
    zh = re.sub(r"[（(][^）)]*[）)]", "", str(zh))
    zh = re.split(r"[/／;；,，、|]", zh)[0]
    return zh.strip()


def clean_anchor(s: str) -> str:
    """Normalise an English sense anchor ('blood vessel' -> 'blood_vessel', max 24 chars)."""
    a = re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")
    return a[:24]


def _clamp_grade(val, default: int) -> int:
    try:
        g = int(round(float(val)))
        return max(1, min(5, g))
    except (TypeError, ValueError):
        return default


def place_notes(text: str, notes: list[dict]) -> list[dict]:
    """Locate each span in the text -> [{s, e, zh, kind, ...}] sorted, non-overlapping.
    On overlap the longer span (usually the expression) wins."""
    found = []
    for n in notes:
        span, zh = str(n.get("span", "")).strip(), clean_zh(n.get("zh", ""))
        if not span or not zh:
            continue
        pat = r"(?<!\w)" + re.escape(span) + r"(?!\w)"
        m = re.search(pat, text) or re.search(pat, text, re.IGNORECASE)
        if not m:
            continue
        kind = n.get("kind") if n.get("kind") in ("word", "phrase", "sense", "proper") else "word"
        item = {"s": m.start(), "e": m.end(), "zh": zh, "kind": kind}
        if kind in ("phrase", "sense"):
            item["grade"] = _clamp_grade(n.get("grade"), 3 if kind == "phrase" else 4)
        if kind == "sense":
            anc = clean_anchor(n.get("sense"))
            if anc:
                item["sense"] = anc
        found.append(item)
    found.sort(key=lambda p: p["e"] - p["s"], reverse=True)
    placed = []
    for p in found:
        if not any(p["s"] < q["e"] and q["s"] < p["e"] for q in placed):
            placed.append(p)
    return sorted(placed, key=lambda p: p["s"])


def add_keys(cues: list[dict]) -> None:
    """key = lemmatised lowercase span using full cue context, guarded by diff_map for standalone forms."""
    active = [c for c in cues if c.get("notes")]
    if not active:
        return
    diff_map, _, _ = load_difficulty()
    docs = nlp().pipe(c["text"] for c in active)
    for c, doc in zip(active, docs):
        for n in c["notes"]:
            s, e = n["s"], n["e"]
            raw = c["text"][s:e].lower().strip()
            if n["kind"] == "proper":
                n["key"] = re.sub(r"\s+", " ", raw)
            else:
                toks = [
                    t.lemma_.lower()
                    for t in doc
                    if t.idx < e and t.idx + len(t) > s and not (t.is_punct or t.is_space)
                ]
                lem = " ".join(toks) or raw
                if n["kind"] == "word" and diff_map and " " not in raw:
                    lem, _ = lookup_word(diff_map, raw, lem)
                n["key"] = lem


def assign_difficulty(cues: list[dict]) -> None:
    """Assign unified IRT difficulty (b, a) and backward-compatible lv=round(exp(b)) locally."""
    diff_map, _, default_a = load_difficulty()
    ranks = {} if diff_map else load_ranks()
    for c in cues:
        for n in c["notes"]:
            kind = n["kind"]
            if kind == "word":
                raw = c["text"][n["s"]:n["e"]].lower().strip()
                best_key, hit = lookup_word(diff_map, raw, n["key"]) if diff_map else (n["key"], None)
                if hit:
                    n["key"] = best_key
                    b, a = hit
                elif ranks:
                    r = min(ranks.get(n["key"], 30_000), ranks.get(raw, 30_000), 30_000)
                    b, a = math.log(max(1, r)), default_a
                else:
                    b, a = OOV_WORD_B, default_a
            elif kind in ("phrase", "sense"):
                g = _clamp_grade(n.get("grade"), 3 if kind == "phrase" else 4)
                n["grade"] = g
                b, a = GRADE_B[g], PHRASE_A
            else:   # proper
                b, a = PROPER_B, PHRASE_A
            n["b"] = round(float(b), 3)
            n["a"] = round(float(a), 2)
            n["lv"] = int(round(math.exp(b)))


def refresh_word_difficulty(data: dict) -> dict:
    """Re-read b/a of word notes from the current word table (saved results carry the b of the day
    they were made; the table changes, e.g. when model-ranked words were lowered). In place; returns data."""
    diff_map, _, _ = load_difficulty()
    if not diff_map:
        return data
    for c in data.get("cues") or []:
        for n in c.get("notes") or []:
            if n.get("kind") == "word":
                hit = diff_map.get(str(n.get("key") or ""))
                if hit:
                    n["b"] = round(hit[0], 3)
                    n["a"] = round(hit[1], 2)
                    n["lv"] = int(round(math.exp(hit[0])))
    return data


# Keep alias for any external caller
blend_word_levels = assign_difficulty


def translate_lines(texts, model, effort) -> dict[int, str]:
    def words(s, n=3):
        return " ".join(re.findall(r"[a-z0-9']+", s.lower().replace("’", "'"))[:n])

    out: dict[int, str] = {}
    todo = list(range(len(texts)))
    for batch_size in (15, 4):
        items = run_batches("translate", todo, lambda i: context_item(texts, i), TRANSLATE_PROMPT,
                            model, effort, batch_size)
        for it in items:
            try:
                i = int(it["id"])
            except (KeyError, ValueError, TypeError):
                continue
            if 0 <= i < len(texts) and str(it.get("zh", "")).strip() and words(str(it.get("src", ""))) == words(texts[i]):
                out[i] = str(it["zh"]).strip()
        todo = [i for i in range(len(texts)) if i not in out]
        if not todo:
            break
    return out


def unify_glosses(cues: list[dict]) -> None:
    """Deprecated no-op: polysemous words now keep their per-sentence contextual gloss."""
    return


def visible_notes(cues: list[dict], level: int, max_repeat: int = 2, per_line: int = 3) -> list[list[dict]]:
    """Approximate export helper using IRT probability at theta corresponding to level."""
    import profile_store as PS
    th = PS.theta_from_display(level) - PS.DEFAULT_DELTA
    th_p = th + PS.PHRASE_PRIOR_OFFSET
    count: dict[str, int] = {}
    out = []
    for c in cues:
        cand = []
        for n in c["notes"]:
            b = n.get("b", math.log(max(100, n.get("lv", 5000))))
            a = n.get("a", 2.0)
            if n["kind"] == "proper":
                p_unk = 0.8
                cap = 1
            else:
                eff = th if n["kind"] == "word" else th_p
                p_unk = 1.0 - 1.0 / (1.0 + math.exp(-a * (eff - b)))
                cap = max_repeat
            if p_unk >= 0.5:
                cand.append((p_unk, cap, n))
        cand.sort(key=lambda x: -x[0])
        keep = []
        for _, cap, n in cand:
            mk = n["key"] if n["kind"] == "word" else f"{n['kind']}:{n['key']}"
            if len(keep) >= per_line or count.get(mk, 0) >= cap:
                continue
            count[mk] = count.get(mk, 0) + 1
            keep.append(n)
        out.append(sorted(keep, key=lambda n: n["s"]))
    return out


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def update_index(data_dir: Path, video_id: str, title: str, file: str) -> None:
    idx_path = data_dir / "index.json"
    try:
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
        if not isinstance(idx, list) or (idx and not isinstance(idx[0], dict)):
            idx = []
    except (OSError, json.JSONDecodeError):
        idx = []
    idx = [v for v in idx if v.get("id") != video_id] + [{"id": video_id, "title": title, "file": file}]
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


# -------------------------------------------------------------------- main ---

def main():
    load_dotenv(PROJECT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("srt_file")
    ap.add_argument("--title", default="")
    ap.add_argument("--model", default=os.environ.get("OPENAI_MODEL", "gpt-6-luna"))
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--dry-run", action="store_true", help="candidate step only, no API calls")
    ap.add_argument("--export-srt", type=int, metavar="LEVEL", help="write an .srt for one level from the JSON")
    args = ap.parse_args()

    src = Path(args.srt_file)
    video_id = src.name.split(".")[0]
    out_json = src.with_name(f"{video_id}.json")

    if args.export_srt:
        data = json.loads(out_json.read_text(encoding="utf-8"))
        shown = visible_notes(data["cues"], args.export_srt)
        subs = []
        for i, (c, notes) in enumerate(zip(data["cues"], shown), 1):
            t = c["text"]
            for n in sorted(notes, key=lambda n: n["e"], reverse=True):
                t = t[:n["e"]] + f"({n['zh']})" + t[n["e"]:]
            subs.append(srt.Subtitle(i, srt.timedelta(seconds=c["s"]), srt.timedelta(seconds=c["e"]), t))
        out = src.with_name(f"{video_id}.v{args.export_srt}.srt")
        out.write_text(srt.compose(subs), encoding="utf-8-sig")
        print(f"wrote {out} ({sum(map(len, shown))} annotations)")
        return

    raw = list(srt.parse(src.read_text(encoding="utf-8-sig")))
    texts = [clean(c.content) for c in raw]
    print(f"{len(raw)} cues")
    cands = find_candidates(texts)
    print(f"candidate step: {sum(map(len, cands))} candidates")

    if args.dry_run:
        notes_by_id = {i: [{"span": c["word"], "zh": "?", "kind": "word"} for c in cs]
                       for i, cs in enumerate(cands)}
        zh_by_id = {}
    else:
        if not os.environ.get("OPENAI_API_KEY"):
            sys.exit("OPENAI_API_KEY is not set. Put it in a .env file next to annotate.py, or use --dry-run.")
        print(f"model {args.model} (effort={args.effort})")

        def ann_item(i):
            it = context_item(texts, i)
            it["candidates"] = [c["word"] for c in cands[i]]
            return it

        ann = run_batches("annotate", list(range(len(texts))), ann_item, ANNOTATE_PROMPT,
                          args.model, args.effort, 25,
                          wrap=lambda lines: {"video_title": args.title or video_id, "lines": lines})
        notes_by_id = {int(it["id"]): it.get("notes", []) for it in ann if "id" in it}
        placed = {i: place_notes(texts[i], notes_by_id.get(i, [])) for i in range(len(texts))}
        missing = missing_candidates(texts, range(len(texts)), cands, placed)
        if missing:
            from openai import OpenAI
            extra = gloss_missing(OpenAI(), args.model, "low", texts, missing, usage=RUN_USAGE)
            for i, ns in extra.items():
                notes_by_id[i] = notes_by_id.get(i, []) + ns
            print(f"fallback: {len(missing)} skipped rarer words, {sum(map(len, extra.values()))} glossed")
        zh_by_id = translate_lines(texts, args.model, "low")

    cues = []
    for i, c in enumerate(raw):
        cues.append({
            "s": round(c.start.total_seconds(), 3),
            "e": round(c.end.total_seconds(), 3),
            "text": texts[i],
            "zh": zh_by_id.get(i, ""),
            "notes": place_notes(texts[i], notes_by_id.get(i, [])),
        })
    add_keys(cues)
    assign_difficulty(cues)

    data = {
        "video": {"id": video_id, "title": args.title or video_id,
                  "duration": cues[-1]["e"] if cues else 0},
        "generated": date.today().isoformat(),
        "model": None if args.dry_run else args.model,
        "schema": 2,
        "cues": cues,
    }
    out_json.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if not args.dry_run:
        update_index(src.parent, video_id, data["video"]["title"], out_json.name)

    total = sum(len(c["notes"]) for c in cues)
    kinds = {k: sum(n["kind"] == k for c in cues for n in c["notes"]) for k in ("word", "phrase", "sense", "proper")}
    missing_zh = sum(not c["zh"] for c in cues)
    print(f"annotations: {total}  {kinds}   lines without translation: {missing_zh}")
    for lv in (2000, 3000, 5000, 8000, 12000):
        shown = sum(map(len, visible_notes(cues, lv)))
        print(f"  level {lv:>5}: {shown:>4} shown ({shown / len(cues):.2f} per line)")
    if RUN_USAGE:
        t = usage_total(RUN_USAGE)
        print(f"tokens: input {t['input']:,} (cached {t['cached_input']:,}), output {t['output']:,} "
              f"(of which reasoning {t['reasoning']:,}), {t['calls']} API calls")
    print(f"wrote {out_json}")


if __name__ == "__main__":
    main()
