"""The learner's IRT profile and exception marks, shared by the player and the browser extension.

Profile (saved as profile.json next to the program's config):
  identity / field            who the learner is (used only as prior when no exam scores given)
  exams                       exam scores, e.g. {"cet4": 560, "ielts": 6.5} -> test prior only (no forced word lists)
  theta / theta_se            IRT word ability and standard error (on the ln-rank scale of word_difficulty.json)
  theta_phr / theta_phr_se    IRT phrase & uncommon-sense ability and standard error (default prior: theta - 1.0)
  delta                       watching vs reading/test discount (default 0.35)
  level                       shown vocabulary = rank where P(know) is 70% (level_scale 3); profiles
                              without theta and without level_scale hold the old V_hat(theta) instead
  test                        latest 3PL-CAT test summary (date, theta, se, theta_phr, se_phr, bands, counts)
  known / unknown             explicit exception marks made while watching (always overrides the model)

Exception key format (supports polysemy isolation):
  - primary word sense : "<lemma>"                   e.g. "pitch"
  - non-primary sense  : "sense:<lemma>:<anchor>"    e.g. "sense:pitch:promote" (legacy "sense:<lemma>" also accepted)
  - multi-word phrase  : "phrase:<phrase>"           e.g. "phrase:for good"
  - proper noun        : "proper:<key>"              e.g. "proper:pbs"
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
EXAM_FILE = DATA_DIR / "exam_words.json"           # ECDICT dictionary meanings & exam tags
DIFF_FILE = DATA_DIR / "word_difficulty.json"      # 30k-lemma IRT difficulty table (b_w, a_w)

TAGS = ["zk", "gk", "cet4", "cet6", "ky", "ielts", "toefl", "gre"]
TAG_NAMES = {"zk": "中考", "gk": "高考", "cet4": "四级", "cet6": "六级", "ky": "考研",
             "ielts": "雅思", "toefl": "托福", "gre": "GRE"}
EXAMS = {   # id: (name, min, max)
    "gaokao": ("高考英语", 0, 150), "cet4": ("大学英语四级", 0, 710), "cet6": ("大学英语六级", 0, 710),
    "kaoyan": ("考研英语", 0, 100), "ielts": ("雅思", 0, 9), "toefl": ("托福", 0, 120),
}
IDENTITIES = {"high": "高中生", "undergrad": "大学生", "grad": "研究生", "work": "已工作", "other": "其他"}
KEY_RE = re.compile(r"[a-z0-9][a-z0-9' .:/_-]{0,99}")
LEVELS = [1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 10000, 12000, 15000]   # slider stops (shown scale)
LEVEL_SCALE = 3               # profile["level"] holds display_level(theta), not the old V_hat
TEST_METHOD = 2               # adaptive test with per-person guessing (vocab test v2); older tests -> retest prompt

DEFAULT_A = 2.0
REVIEW_WEIGHT = 0.5          # marks made on the 学习 page (meaning already in view) count half
DEFAULT_DELTA = 0.50          # watching cognitive load / audio-visual discount
PHRASE_PRIOR_OFFSET = -1.0    # Chinese learners' phrase ability starts ~1 logit below single-word ability
BAND_EDGES = [(1, 1000), (1001, 2000), (2001, 3000), (3001, 4500),
              (4501, 6000), (6001, 8000), (8001, 11000), (11001, 15000), (15001, 20000)]

TEMP_UNKNOWN_INIT = 3         # auto-glossed for next 3 watched exposures without re-lookup
HALF_LIFE_SECS = 90.0 * 86400.0
MAX_EV_ITEMS = 400
MAX_EXP_VIDEOS = 40


# ------------------------------------------------ difficulty scale helpers ---

@lru_cache(maxsize=1)
def _word_diff_map() -> dict[str, tuple[float, float]]:
    """Lookup {lemma_or_alias: (b, a)} from word_difficulty.json for validating plain-word lookup evidence."""
    if DIFF_FILE.exists():
        d = json.loads(DIFF_FILE.read_text(encoding="utf-8"))
        words = {w: (float(v[0]), float(v[1])) for w, v in d.get("words", {}).items()}
        for form, base in (d.get("aliases") or {}).items():
            if form not in words and base in words:
                words[form] = words[base]
        return words
    return {}


@lru_cache(maxsize=1)
def _b_values() -> tuple[list[float], float]:
    """Sorted ln(rank) of canonical concepts (the b scale before model-ranked words were lowered) and a.
    Only the old V_hat scale (legacy profiles, exam priors) uses it."""
    if DIFF_FILE.exists():
        d = json.loads(DIFF_FILE.read_text(encoding="utf-8"))
        # Skip aligned UK duplicate variants (v[5] == 1) so expected vocab V_hat counts unique concepts once
        bs = sorted(math.log(v[2]) for v in d.get("words", {}).values() if not (len(v) >= 6 and v[5] == 1))
        if bs:
            return bs, float(d.get("default_a", DEFAULT_A))
    # Fallback synthetic ln(1..30000) scale if word_difficulty.json is absent
    return [math.log(i) for i in range(1, 30_001)], DEFAULT_A


def _sig(x: float) -> float:
    if x >= 0:
        e = math.exp(-x)
        return 1.0 / (1.0 + e)
    e = math.exp(x)
    return e / (1.0 + e)


def vhat_from_theta(theta: float) -> float:
    """Old expected vocabulary size V_hat = sum_{w in L} sigma(a * (theta - b_w)).

    No longer shown (it counts every rare word's small chance and reads high); kept to read legacy
    profiles and the exam/identity priors, which are on this scale."""
    bs, a = _b_values()
    # Subsample every 5th sorted b value for fast exact-enough integration (~0.3 ms)
    step = 5
    s = sum(_sig(a * (theta - bs[i])) for i in range(0, len(bs), step))
    return s * (len(bs) / len(range(0, len(bs), step)))


def theta_from_vhat(target_v: float) -> float:
    """Inverse of vhat_from_theta: find theta whose expected vocabulary size equals target_v."""
    target_v = max(400.0, min(26000.0, float(target_v)))
    lo, hi = 3.0, 12.0
    for _ in range(36):
        mid = 0.5 * (lo + hi)
        if vhat_from_theta(mid) < target_v:
            lo = mid
        else:
            hi = mid
    return round(0.5 * (lo + hi), 3)


# Shown vocabulary = the word rank where P(know) is 70%: "you know 70%+ of the words more common than this".
# Same rule as the standalone test page (tools/vocab_test_template.html).
K70 = math.log(0.70 / 0.30) / DEFAULT_A


def display_from_theta(theta: float) -> float:
    return min(40000.0, math.exp(theta - K70))


def theta_from_display(v: float) -> float:
    return round(math.log(max(300.0, min(40000.0, float(v)))) + K70, 3)


def display_level(theta: float) -> int:
    """Shown vocabulary rounded to 100 for the UI."""
    return max(300, int(round(display_from_theta(theta) / 100.0) * 100))


def theta_from_stored_level(p: dict) -> float:
    """theta for a profile that has no theta, from its stored level (old V_hat unless level_scale is 3)."""
    lv = float(p["level"])
    return theta_from_display(lv) if p.get("level_scale") == LEVEL_SCALE else theta_from_vhat(lv)


def bands_from_theta(theta: float) -> list[float]:
    """Predicted P(know) in each of the 9 display bands (for profile & dashboard bar chart)."""
    _, a = _b_values()
    out = []
    for lo, hi in BAND_EDGES:
        mid_b = math.log(math.sqrt(lo * hi))
        out.append(round(_sig(a * (theta - mid_b)), 3))
    return out


def phrase_tier_label(theta_phr: float, delta: float = DEFAULT_DELTA) -> str:
    """Human-readable summary of what phrase grades are glossed for this learner."""
    eff = theta_phr - delta
    if eff < 7.2:
        return "基础起步（除初中铁板短语外，其余短语均会注释）"
    if eff < 8.1:
        return "高中 / 课本短语（四六级及美剧口语短语会自动注释）"
    if eff < 9.0:
        return "四六级短语（美剧地道口语与生僻习语会自动注释）"
    if eff < 9.9:
        return "熟悉常见美剧口语（仅较生僻习语会自动注释）"
    return "高阶地道表达（仅极生僻习语会注释）"


# ------------------------------------------------------- exams -> prior ---

def _exam_prior(exam: str, score: float) -> int:
    """Rough prior from one exam score on the old V_hat scale (used ONLY as CAT prior via theta_from_vhat)."""
    if exam == "gaokao":
        if score >= 135: return 4500
        if score >= 120: return 3500
        if score >= 90:  return 2500
        return 1500
    if exam == "cet4":
        if score >= 600: return 5500
        if score >= 550: return 4500
        if score >= 425: return 3500
        return 2500
    if exam == "cet6":
        if score >= 600: return 7500
        if score >= 550: return 6500
        if score >= 425: return 5000
        return 4000
    if exam == "kaoyan":
        if score >= 75: return 6500
        if score >= 60: return 5500
        return 4000
    if exam == "ielts":
        if score >= 8:   return 10000
        if score >= 7:   return 8000
        if score >= 6.5: return 6500
        if score >= 6:   return 5500
        if score >= 5.5: return 4500
        return 3500
    if exam == "toefl":
        if score >= 110: return 10000
        if score >= 100: return 8000
        if score >= 90:  return 6500
        if score >= 80:  return 5500
        return 4000
    return 0


IDENTITY_PRIOR = {"high": 2500, "undergrad": 4000, "grad": 5500, "work": 4000, "other": 3500}


def prior_vocab(p: dict) -> int:
    prior = 0
    for exam, score in (p.get("exams") or {}).items():
        prior = max(prior, _exam_prior(exam, score))
    if not prior:
        prior = IDENTITY_PRIOR.get(p.get("identity") or "other", 3500)
    return prior


# ----------------------------------------------------------- dictionary ---

@lru_cache(maxsize=1)
def exam_words() -> dict[str, list]:
    if not EXAM_FILE.exists():
        return {}
    return json.loads(EXAM_FILE.read_text(encoding="utf-8")).get("words", {})


def define(word: str) -> dict | None:
    w = word.lower().strip()
    hit = exam_words().get(w)
    if not hit:
        return None
    mask, zh = hit
    return {"word": w, "zh": zh, "short": first_sense(zh),
            "lists": [TAG_NAMES[t] for i, t in enumerate(TAGS) if mask >> i & 1]}


def first_sense(zh: str) -> str:
    """'vt. 放弃, 遗弃 n. 放任' -> '放弃' (short enough to sit above a word in the subtitle)."""
    s = re.sub(r"^\s*([a-z]+\.\s*)+", "", zh)
    s = re.split(r"[,，;；]|\s[a-z]+\.\s", s)[0]
    s = re.sub(r"[（(][^）)]*[）)]", "", s).strip()
    return s[:10]


# ---------------------------------------- online calibration (P3 MAP) ---

def _golden_max(fn, lo: float, hi: float, iters: int = 28) -> float:
    """1D golden-section maximization on [lo, hi] — pure math, zero external deps, ~0.1 ms."""
    phi = 0.6180339887498949
    c = hi - phi * (hi - lo)
    d = lo + phi * (hi - lo)
    fc, fd = fn(c), fn(d)
    for _ in range(iters):
        if fc < fd:
            lo, c, fc = c, d, fd
            d = lo + phi * (hi - lo)
            fd = fn(d)
        else:
            hi, d, fd = d, c, fc
            c = hi - phi * (hi - lo)
            fc = fn(c)
    return 0.5 * (lo + hi)


def _clamp_p(x: float) -> float:
    return 1e-6 if x < 1e-6 else (1.0 - 1e-6 if x > 1.0 - 1e-6 else x)


def _infer_key_kind(key: str, explicit_kind: str | None = None) -> str:
    if explicit_kind in ("word", "phrase", "sense", "proper"):
        return explicit_kind
    if key.startswith("phrase:"):
        return "phrase"
    if key.startswith("sense:"):
        return "sense"
    if key.startswith("proper:"):
        return "proper"
    return "word"


def _resolve_evidence_item(key: str, kind: str, b_val, a_val) -> tuple[float, float] | None:
    """Validate & resolve (b, a) for an online evidence item. Returns None for proper nouns / OOV non-words."""
    if kind == "proper":
        return None
    if kind == "word":
        lemma = key.split(":", 1)[-1] if ":" in key else key
        wmap = _word_diff_map()
        if wmap:
            hit = wmap.get(lemma)
            if not hit:
                return None      # ASR typo / proper noun / non-word: excluded from global MAP
            return hit
        if b_val is None:
            return None
        return float(b_val), float(a_val or DEFAULT_A)
    # phrase or sense
    if b_val is None:
        return None
    try:
        return max(4.0, min(11.5, float(b_val))), max(0.5, min(4.0, float(a_val or 1.8)))
    except (TypeError, ValueError):
        return None


def _resolve_anchor(p: dict) -> tuple[float, float, float, float, float, int]:
    """Return prior anchor (th0, se_th, th_phr0, se_phr, dl0, anchor_ts) from latest CAT test / slider / exam prior."""
    test = p.get("test") if isinstance(p.get("test"), dict) else None
    if p.get("anchor_theta") is not None:
        th0 = float(p["anchor_theta"])
        se_th = float(p.get("anchor_se") or (test.get("se") if test else 0.55) or 0.55)
        th_p0 = float(p.get("anchor_theta_phr") if p.get("anchor_theta_phr") is not None else th0 + PHRASE_PRIOR_OFFSET)
        se_p = float(p.get("anchor_se_phr") or (test.get("se_phr") if test else 0.65) or 0.65)
        dl0 = float(p.get("anchor_delta") if p.get("anchor_delta") is not None else DEFAULT_DELTA)
        ts0 = int(p.get("anchor_ts") or 0)
        return th0, max(0.12, se_th), th_p0, max(0.20, se_p), dl0, ts0
    if test and test.get("theta") is not None:
        th0 = float(test["theta"])
        se_th = float(test.get("se") or 0.20)
        th_p0 = float(test.get("theta_phr") if test.get("theta_phr") is not None else th0 + PHRASE_PRIOR_OFFSET)
        se_p = float(test.get("se_phr") or 0.50)
        ts0 = int(test.get("ts") or 0)
        return th0, max(0.12, se_th), th_p0, max(0.20, se_p), DEFAULT_DELTA, ts0
    if p.get("theta") is not None:
        th0 = float(p["theta"])
    elif p.get("level"):
        th0 = theta_from_stored_level(p)
    else:
        th0 = theta_from_vhat(prior_vocab(p))
    th_p0 = float(p["theta_phr"]) if p.get("theta_phr") is not None else (th0 + PHRASE_PRIOR_OFFSET)
    return th0, 0.55, th_p0, 0.65, DEFAULT_DELTA, 0


def _run_online_map(p: dict, now: float | None = None) -> dict | None:
    """Jointly re-estimate (theta, delta, theta_phr, rho_miss, rho_fp) via observation-model MAP.

    Prevents selection-bias drift by combining explicit clicks/lookups with watched-unacted exposure bins
    and jointly fitting reporting rates (rho_miss, rho_fp). Applies 90-day half-life decay, Huber-like
    outlier down-weighting for extreme surprises (P_know > 95%), and strict polysemy isolation.
    """
    now = time.time() if now is None else float(now)
    th0, se_th, th_p0, se_p, dl0, anchor_ts = _resolve_anchor(p)
    test = p.get("test") if isinstance(p.get("test"), dict) else {}
    if p.get("anchor_theta") is None and test.get("theta") is None:
        # No test theta / slider anchor (old word-list tests, exam priors): pin the starting point now. Otherwise
        # the next run would start from this run's result (p["theta"]) and every mark would push it further.
        p["anchor_theta"], p["anchor_se"], p["anchor_theta_phr"] = round(th0, 3), se_th, round(th_p0, 3)
        p["anchor_ts"] = anchor_ts
    se_dl = 0.22
    eff0 = th0 - dl0
    var_eff = se_th * se_th + se_dl * se_dl

    ev_list = [e for e in (p.get("evidence") or []) if int(e.get("ts") or 0) >= anchor_ts]
    exp_list = [x for x in (p.get("exposures") or []) if int(x.get("ts") or 0) >= anchor_ts]

    # Build weighted word & phrase interaction tuples: (b, a, shown, act, w)
    w_evs: list[tuple[float, float, int, str, float]] = []
    p_evs: list[tuple[float, float, int, str, float]] = []
    for e in ev_list:
        kind = e.get("kind")
        if kind not in ("word", "phrase"):
            continue     # sense & proper NEVER pollute global word/phrase MAP
        b = float(e["b"])
        a = float(e.get("a", DEFAULT_A if kind == "word" else 1.8))
        if kind == "word":    # events saved before a word-table update carry the old b
            hit = _word_diff_map().get(str(e.get("key") or ""))
            if hit:
                b, a = hit
        shown = 1 if e.get("shown") else 0
        act = str(e.get("act") or "")
        age = max(0.0, now - float(e.get("ts") or now))
        wt = (0.5 ** (age / HALF_LIFE_SECS)) * (0.85 if act == "lookup" else 1.0) * float(e.get("w", 1.0))
        if kind == "word":
            # Robust outlier down-weighting: prevent an unmarked polysemous basic word (P_know > 95%) from pulling theta
            if act in ("unknown", "lookup") and _sig(a * (eff0 - b)) > 0.95:
                wt *= 0.15
            w_evs.append((b, a, shown, act, wt))
        else:
            p_evs.append((b, a, shown, act, wt))

    # Build weighted exposure bins: (b_mid, n_unglossed_unacted, n_glossed_unacted, w)
    w_bins: list[tuple[float, float, float, float]] = []
    p_bins: list[tuple[float, float, float, float]] = []
    for x in exp_list:
        age = max(0.0, now - float(x.get("ts") or now))
        wt = (0.5 ** (age / HALF_LIFE_SECS)) * 0.50
        for row in (x.get("word_bins") or []):
            if len(row) >= 3 and (row[1] > 0 or row[2] > 0):
                w_bins.append((float(row[0]), float(row[1]), float(row[2]), wt))
        for row in (x.get("phr_bins") or []):
            if len(row) >= 3 and (row[1] > 0 or row[2] > 0):
                p_bins.append((float(row[0]), float(row[1]), float(row[2]), wt))

    # Need enough signal before shifting global parameters (avoids jitter from 1-2 stray clicks)
    if len(w_evs) < 3 and not w_bins and len(p_evs) < 2 and not p_bins:
        return None

    # Beta priors on reporting rates: rho_miss ~ Beta(3, 7) (mean 0.30), rho_fp ~ Beta(1.5, 8.5) (mean 0.15)
    am, bm = 3.0, 7.0
    af, bf = 1.5, 8.5

    def word_log_post(eff: float, rm: float, rf: float) -> float:
        lp = -0.5 * ((eff - eff0) ** 2) / var_eff
        lp += (am - 1.0) * math.log(rm) + (bm - 1.0) * math.log(1.0 - rm)
        lp += (af - 1.0) * math.log(rf) + (bf - 1.0) * math.log(1.0 - rf)
        for b, a, shown, act, wt in w_evs:
            q = _clamp_p(_sig(a * (eff - b)))
            u = 1.0 - q
            if shown == 0:
                if act in ("unknown", "lookup"):
                    lp += wt * math.log(_clamp_p(u * rm))
                elif act == "known":
                    lp += wt * math.log(q)
            else:
                if act == "known":
                    lp += wt * math.log(_clamp_p(q * rf))
                elif act in ("unknown", "lookup"):
                    lp += wt * math.log(u)
        for b_mid, n_un, n_gl, wt in w_bins:
            q = _clamp_p(_sig(DEFAULT_A * (eff - b_mid)))
            u = 1.0 - q
            if n_un > 0:
                lp += wt * n_un * math.log(_clamp_p(1.0 - u * rm))
            if n_gl > 0:
                lp += wt * n_gl * math.log(_clamp_p(1.0 - q * rf))
        return lp

    eff_hat, rm_hat, rf_hat = eff0, 0.30, 0.15
    if len(w_evs) >= 3 or w_bins:
        lo_e, hi_e = max(3.5, eff0 - 1.4), min(11.2, eff0 + 1.4)
        for _ in range(3):
            eff_hat = _golden_max(lambda e: word_log_post(e, rm_hat, rf_hat), lo_e, hi_e)
            rm_hat = _golden_max(lambda r: word_log_post(eff_hat, r, rf_hat), 0.06, 0.85)
            rf_hat = _golden_max(lambda r: word_log_post(eff_hat, rm_hat, r), 0.03, 0.70)

    # Exact Bayesian variance-ratio split of Delta = eff_hat - eff0 between theta and delta
    shift = max(-1.2, min(1.2, eff_hat - eff0))
    w_th = (se_th * se_th) / var_eff
    w_dl = (se_dl * se_dl) / var_eff
    new_dl = max(0.10, min(1.10, dl0 - w_dl * shift))
    # Preserve exact effective watching ability eff_hat = new_th - new_dl
    new_th = max(3.5, min(12.0, eff0 + shift + new_dl))

    # Phrase MAP (uses calibrated rm_hat, rf_hat and new_dl)
    new_th_p = th_p0
    if len(p_evs) >= 2 or p_bins:
        eff_p0 = th_p0 - new_dl
        var_p = se_p * se_p

        def phr_log_post(eff_p: float) -> float:
            lp = -0.5 * ((eff_p - eff_p0) ** 2) / var_p
            for b, a, shown, act, wt in p_evs:
                q = _clamp_p(_sig(a * (eff_p - b)))
                u = 1.0 - q
                if shown == 0:
                    if act in ("unknown", "lookup"):
                        lp += wt * math.log(_clamp_p(u * rm_hat))
                    elif act == "known":
                        lp += wt * math.log(q)
                else:
                    if act == "known":
                        lp += wt * math.log(_clamp_p(q * rf_hat))
                    elif act in ("unknown", "lookup"):
                        lp += wt * math.log(u)
            for b_mid, n_un, n_gl, wt in p_bins:
                q = _clamp_p(_sig(1.8 * (eff_p - b_mid)))
                u = 1.0 - q
                if n_un > 0:
                    lp += wt * n_un * math.log(_clamp_p(1.0 - u * rm_hat))
                if n_gl > 0:
                    lp += wt * n_gl * math.log(_clamp_p(1.0 - q * rf_hat))
            return lp

        eff_p_hat = _golden_max(phr_log_post, max(4.0, eff_p0 - 1.4), min(11.5, eff_p0 + 1.4))
        new_th_p = max(4.5, min(12.0, eff_p_hat + new_dl))

    p["theta"] = round(new_th, 3)
    p["delta"] = round(new_dl, 3)
    p["theta_phr"] = round(new_th_p, 3)
    p["level"] = display_level(new_th)
    p["level_scale"] = LEVEL_SCALE
    calib = {
        "n_videos": len(exp_list),
        "n_events": len(ev_list),
        "theta_shift": round(new_th - th0, 3),
        "delta": round(new_dl, 3),
        "rho_miss": round(rm_hat, 2),
        "rho_fp": round(rf_hat, 2),
        "updated": int(now),
    }
    p["calib"] = calib
    return calib


# ------------------------------------------------------------- storage ---

class Store:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self._cache = None        # (rev, payload)

    def load(self) -> dict:
        try:
            p = json.loads(self.path.read_text(encoding="utf-8"))
            return p if isinstance(p, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, p: dict):
        p["rev"] = int(p.get("rev", 0)) + 1
        p["updated"] = int(time.time())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)
        self._cache = None

    def payload(self) -> dict:
        with self.lock:
            p = self.load()
            rev = p.get("rev", 0)
            if self._cache and self._cache[0] == rev:
                return self._cache[1]
            prior = prior_vocab(p)
            prior_th = theta_from_vhat(prior)

            # Resolve IRT parameters (smoothly migrates legacy profiles that only had "level")
            if p.get("theta") is not None:
                theta = float(p["theta"])
            elif p.get("level"):
                theta = theta_from_stored_level(p)
            else:
                theta = prior_th
            theta_se = float(p.get("theta_se") or 0.80)
            theta_phr = float(p["theta_phr"]) if p.get("theta_phr") is not None else round(theta + PHRASE_PRIOR_OFFSET, 3)
            theta_phr_se = float(p.get("theta_phr_se") or 0.90)
            delta = float(p.get("delta") if p.get("delta") is not None else DEFAULT_DELTA)

            vhat = max(500, min(25000, int(round(vhat_from_theta(theta) / 100.0) * 100)))   # old scale, not shown
            level = display_level(theta)

            m_known = sorted({str(x).lower() for x in (p.get("known") or []) if KEY_RE.fullmatch(str(x).lower())})
            m_unknown = sorted({str(x).lower() for x in (p.get("unknown") or []) if KEY_RE.fullmatch(str(x).lower())})
            perm_set = set(m_known) | set(m_unknown)
            raw_temp = p.get("temp_unknown") if isinstance(p.get("temp_unknown"), dict) else {}
            temp_u = {}
            for k, info in raw_temp.items():
                kl = str(k).lower().strip()
                if not KEY_RE.fullmatch(kl) or kl in perm_set or not isinstance(info, dict):
                    continue
                rem = int(info.get("rem") or 0)
                if rem > 0:
                    temp_u[kl] = {"rem": rem, "zh": str(info.get("zh") or "")[:20]}

            test = p.get("test") or None
            test_out = None
            if isinstance(test, dict) and test.get("date"):
                legacy_test = test.get("method") != TEST_METHOD
                if test.get("theta") is not None:
                    test_est = display_level(float(test["theta"]))
                elif test.get("est") and test.get("level_scale") != LEVEL_SCALE:
                    test_est = display_level(theta_from_vhat(float(test["est"])))   # legacy word-list test
                else:
                    test_est = int(test.get("est") or level)
                test_out = {
                    "date": test.get("date"),
                    "est": test_est,
                    "theta": round(float(test.get("theta", theta)), 3),
                    "se": round(float(test.get("se", theta_se)), 3),
                    "theta_phr": round(float(test.get("theta_phr", theta_phr)), 3),
                    "se_phr": round(float(test.get("se_phr", theta_phr_se)), 3),
                    "n_words": int(test.get("n_words") or 0),
                    "n_phrases": int(test.get("n_phrases") or 0),
                    "bands": test.get("bands") or bands_from_theta(theta),
                    "legacy": legacy_test,
                }

            calib = p.get("calib") if isinstance(p.get("calib"), dict) else None
            out = {
                "rev": rev,
                "version": 3,
                "setup": bool(p.get("identity") or p.get("exams") or test_out),
                "profile": {k: p.get(k) for k in ("identity", "field", "exams")},
                "level": level,
                "prior": display_level(prior_th),
                "prior_theta": prior_th,
                "irt": {
                    "theta": round(theta, 3),
                    "se": round(theta_se, 3),
                    "theta_phr": round(theta_phr, 3),
                    "se_phr": round(theta_phr_se, 3),
                    "delta": round(delta, 3),
                    "vhat": vhat,
                    "level": level,
                    "phrase_tier": phrase_tier_label(theta_phr, delta),
                    "bands": bands_from_theta(theta),
                },
                "calib": calib,
                "test": test_out,
                "lists": [],     # legacy field kept empty (exam lists no longer force-hide words)
                "stats": {
                    "known": len(m_known),
                    "unknown": len(m_unknown),
                    "temp_unknown": len(temp_u),
                    "marked_known": len(m_known),
                    "marked_unknown": len(m_unknown),
                },
                "known": m_known,
                "unknown": m_unknown,
                "temp_unknown": temp_u,
                "marks": {"known": m_known, "unknown": m_unknown, "temp_unknown": temp_u},
            }
            self._cache = (rev, out)
            return out

    def update(self, body: dict) -> str | None:
        """Update profile fields from the profile page or popup slider. Returns error or None."""
        with self.lock:
            p = self.load()
            now_ts = int(time.time())
            if body.get("reset_calib"):
                th0, se_th, th_p0, se_p, dl0, _ = _resolve_anchor(p)
                p["theta"] = round(th0, 3)
                p["theta_se"] = round(se_th, 3)
                p["theta_phr"] = round(th_p0, 3)
                p["theta_phr_se"] = round(se_p, 3)
                p["delta"] = round(dl0, 3)
                p["level"] = display_level(th0)
                p["level_scale"] = LEVEL_SCALE
                p["anchor_ts"] = now_ts
                p.pop("calib", None)
            if "identity" in body:
                ident = body.get("identity")
                if ident not in IDENTITIES and ident not in (None, ""):
                    return "身份选项不对"
                p["identity"] = ident or None
            if "field" in body:
                p["field"] = str(body.get("field") or "").strip()[:40] or None
            if "exams" in body:
                exams = {}
                for k, v in (body.get("exams") or {}).items():
                    if k not in EXAMS or v in (None, ""):
                        continue
                    try:
                        v = float(v)
                    except (TypeError, ValueError):
                        return f"{EXAMS[k][0]}的分数不是数字"
                    lo, hi = EXAMS[k][1], EXAMS[k][2]
                    if not lo <= v <= hi:
                        return f"{EXAMS[k][0]}的分数应该在 {lo}–{hi} 之间"
                    exams[k] = v
                p["exams"] = exams
            if "delta" in body:
                try:
                    p["delta"] = max(0.0, min(1.5, round(float(body["delta"]), 3)))
                    p["anchor_delta"] = p["delta"]
                except (TypeError, ValueError):
                    return "观看折扣不是数字"
            if "level" in body:
                # Popup slider adjustment (shown scale): invert -> theta, shift theta_phr in sync & set fresh anchor
                try:
                    lv = max(300, min(30000, int(body["level"])))
                except (TypeError, ValueError):
                    return "词汇量不是数字"
                old_th = float(p["theta"]) if p.get("theta") is not None else theta_from_vhat(prior_vocab(p))
                new_th = theta_from_display(lv)
                p["theta"] = new_th
                p["level"] = lv
                p["level_scale"] = LEVEL_SCALE
                if p.get("theta_phr") is not None:
                    p["theta_phr"] = round(float(p["theta_phr"]) + (new_th - old_th), 3)
                else:
                    p["theta_phr"] = round(new_th + PHRASE_PRIOR_OFFSET, 3)
                p["anchor_theta"] = new_th
                p["anchor_se"] = 0.45
                p["anchor_theta_phr"] = p["theta_phr"]
                p["anchor_se_phr"] = 0.60
                p["anchor_delta"] = float(p.get("delta") if p.get("delta") is not None else DEFAULT_DELTA)
                p["anchor_ts"] = now_ts
                p.pop("calib", None)
            if ("exams" in body or "identity" in body) and "level" not in body and not p.get("test"):
                # No CAT test yet: reset theta to follow the updated exam/identity prior
                p.pop("theta", None)
                p.pop("theta_phr", None)
                p.pop("level", None)
                p.pop("level_scale", None)
            if isinstance(body.get("test"), dict):
                t = body["test"]
                try:
                    th = float(t["theta"])
                    se = float(t.get("se", 0.16))
                    th_p = float(t.get("theta_phr", th + PHRASE_PRIOR_OFFSET))
                    se_p = float(t.get("se_phr", 0.45))
                    method = int(t.get("method") or 1)
                except (KeyError, TypeError, ValueError):
                    return "测试结果不完整"
                th = max(3.5, min(12.0, round(th, 3)))
                th_p = max(4.5, min(12.0, round(th_p, 3)))
                vhat = display_level(th)
                bands = bands_from_theta(th)
                p["theta"] = th
                p["theta_se"] = max(0.05, min(1.5, round(se, 3)))
                p["theta_phr"] = th_p
                p["theta_phr_se"] = max(0.05, min(1.5, round(se_p, 3)))
                p["delta"] = DEFAULT_DELTA
                p["level"] = vhat
                p["level_scale"] = LEVEL_SCALE
                p["anchor_theta"] = th
                p["anchor_se"] = p["theta_se"]
                p["anchor_theta_phr"] = th_p
                p["anchor_se_phr"] = p["theta_phr_se"]
                p["anchor_delta"] = DEFAULT_DELTA
                p["anchor_ts"] = now_ts
                p.pop("calib", None)
                p["test"] = {
                    "date": time.strftime("%Y-%m-%d"),
                    "ts": now_ts,
                    "est": vhat,
                    "level_scale": LEVEL_SCALE,
                    "method": method,
                    "theta": th,
                    "se": p["theta_se"],
                    "theta_phr": th_p,
                    "se_phr": p["theta_phr_se"],
                    "n_words": int(t.get("n_words") or 0),
                    "n_phrases": int(t.get("n_phrases") or 0),
                    "bands": bands,
                }
            self._save(p)
            return None

    def mark(self, key: str, state: str, meta: dict | None = None) -> str | None:
        key = str(key or "").lower().strip()
        if not KEY_RE.fullmatch(key) or state not in ("known", "unknown", "temp_unknown", "clear"):
            return "bad mark"
        with self.lock:
            p = self.load()
            now_ts = int(time.time())
            known, unknown = set(p.get("known") or []), set(p.get("unknown") or [])
            temp_u = p.get("temp_unknown") if isinstance(p.get("temp_unknown"), dict) else {}
            known.discard(key)
            unknown.discard(key)
            temp_u.pop(key, None)
            if state == "known":
                known.add(key)
            elif state == "unknown":
                unknown.add(key)
            elif state == "temp_unknown":
                zh = str((meta or {}).get("zh") or "")[:20]
                temp_u[key] = {"rem": TEMP_UNKNOWN_INIT, "ts": now_ts, "zh": zh}
            p["known"], p["unknown"], p["temp_unknown"] = sorted(known), sorted(unknown), temp_u
            if state == "clear":   # undone right after (a mis-click, 撤销): that mark is not evidence either
                ev = list(p.get("evidence") or [])
                kept = [x for x in ev if not (x.get("key") == key and now_ts - int(x.get("ts") or 0) < 300)]
                if len(kept) != len(ev):
                    p["evidence"] = kept
                    _run_online_map(p, now=now_ts)

            # Log global online-calibration evidence for explicit marks (excluding proper nouns & OOV non-words)
            if state in ("known", "unknown", "temp_unknown") and isinstance(meta, dict):
                kind = _infer_key_kind(key, meta.get("kind"))
                resolved = _resolve_evidence_item(key, kind, meta.get("b"), meta.get("a"))
                if resolved is not None:
                    b_val, a_val = resolved
                    act = "known" if state == "known" else ("lookup" if state == "temp_unknown" else "unknown")
                    ev = list(p.get("evidence") or [])
                    # Replace very recent duplicate event for same key within 5 min to prevent double-click bias
                    ev = [x for x in ev if not (x.get("key") == key and abs(now_ts - int(x.get("ts") or 0)) < 300)]
                    ev.append({
                        "ts": now_ts, "key": key, "kind": kind,
                        "b": round(b_val, 3), "a": round(a_val, 2),
                        "shown": 1 if meta.get("shown") else 0, "act": act,
                        **({"w": REVIEW_WEIGHT} if meta.get("review") else {}),
                    })
                    p["evidence"] = ev[-MAX_EV_ITEMS:]
                    _run_online_map(p, now=now_ts)
            self._save(p)
            return None

    def record_watch(self, body: dict) -> str | None:
        """Record a watching session flush: lookups -> temp_unknown, temp_seen decay, exposure bins -> MAP update."""
        vid = str(body.get("vid") or "").strip()[:80]
        if not vid:
            return "missing vid"
        with self.lock:
            p = self.load()
            now_ts = int(time.time())
            known = set(p.get("known") or [])
            unknown = set(p.get("unknown") or [])
            temp_u = p.get("temp_unknown") if isinstance(p.get("temp_unknown"), dict) else {}
            ev = list(p.get("evidence") or [])

            # 1. Process un-glossed lookups -> temporary unknown (auto-decays after TEMP_UNKNOWN_INIT watched glosses)
            looked_keys = set()
            for item in (body.get("lookups") or [])[:100]:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("key") or "").lower().strip()
                if not KEY_RE.fullmatch(key):
                    continue
                looked_keys.add(key)
                kind = _infer_key_kind(key, item.get("kind"))
                if key not in known and key not in unknown and kind != "proper":
                    zh = str(item.get("zh") or "")[:20]
                    temp_u[key] = {"rem": TEMP_UNKNOWN_INIT, "ts": now_ts, "zh": zh or (temp_u.get(key) or {}).get("zh", "")}
                resolved = _resolve_evidence_item(key, kind, item.get("b"), item.get("a"))
                if resolved is not None:
                    b_val, a_val = resolved
                    ev = [x for x in ev if not (x.get("key") == key and abs(now_ts - int(x.get("ts") or 0)) < 300)]
                    ev.append({
                        "ts": now_ts, "key": key, "kind": kind,
                        "b": round(b_val, 3), "a": round(a_val, 2),
                        "shown": 0, "act": "lookup",
                    })

            # 2. Decay temporary-unknown keys that were genuinely displayed & watched without re-lookup
            for raw_k in (body.get("temp_seen") or [])[:200]:
                kl = str(raw_k or "").lower().strip()
                if kl in temp_u and kl not in looked_keys:
                    rem = int((temp_u[kl] or {}).get("rem") or 0) - 1
                    if rem <= 0:
                        temp_u.pop(kl, None)
                    else:
                        temp_u[kl]["rem"] = rem

            # 3. Upsert this video's watched-unacted difficulty bins (replace previous checkpoint for same vid)
            def _clean_bins(raw_bins) -> list[list]:
                out = []
                for row in (raw_bins or [])[:40]:
                    if not isinstance(row, (list, tuple)) or len(row) < 3:
                        continue
                    try:
                        bm = round(max(4.0, min(11.5, float(row[0]))), 2)
                        nu = max(0, min(500, int(row[1])))
                        ng = max(0, min(500, int(row[2])))
                    except (TypeError, ValueError):
                        continue
                    if nu > 0 or ng > 0:
                        out.append([bm, nu, ng])
                return out

            wb = _clean_bins(body.get("word_bins"))
            pb = _clean_bins(body.get("phr_bins"))
            exps = [x for x in (p.get("exposures") or []) if x.get("vid") != vid]
            if wb or pb:
                exps.append({"ts": now_ts, "vid": vid, "word_bins": wb, "phr_bins": pb})
            p["exposures"] = exps[-MAX_EXP_VIDEOS:]
            p["evidence"] = ev[-MAX_EV_ITEMS:]
            p["temp_unknown"] = temp_u

            # 4. Run observation-model MAP re-estimation
            _run_online_map(p, now=now_ts)
            self._save(p)
            return None

    def reset_marks(self):
        with self.lock:
            p = self.load()
            p["known"], p["unknown"], p["temp_unknown"] = [], [], {}
            p.pop("evidence", None)
            p.pop("exposures", None)
            p.pop("calib", None)
            self._save(p)
