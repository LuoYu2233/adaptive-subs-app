"""Build app/data/word_difficulty.json: 30,000-lemma English word difficulty table for Chinese learners.

Uses:
  - tools/raw_data/bea2026st/     British Council KVL Mandarin (cn) psychometric difficulty scores
  - tools/raw_data/words-cefr/    Words-CEFR-Dataset (MIT): lemma/POS, Google Books freq, CEFR-J + CEFR levels
  - app/data/exam_words.json      ECDICT (MIT): Chinese exam word lists (zk/gk/cet4/cet6/ky/ielts/toefl/gre)
  - wordfreq                      English corpus frequency (includes subtitles, web, Wikipedia, news)

Model:
  Ridge regression (captures smooth monotonic frequency extrapolation into the 10k-30k tail)
  + shallow GBDT fitted on Ridge residuals (captures nonlinear exam/corpus interactions).

Run:
    .venv/Scripts/python tools/make_word_difficulty.py
"""
from __future__ import annotations

import collections
import csv
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from wordfreq import top_n_list, word_frequency

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "tools" / "raw_data"
EXAM_FILE = ROOT / "app" / "data" / "exam_words.json"
OUT_FILE = ROOT / "app" / "data" / "word_difficulty.json"

N_LEMMAS = 30_000
DEFAULT_A = 2.0
WORD_RE = re.compile(r"^[a-z]{2,}$")

VALID_2_LETTER = {
    "ad", "ah", "am", "an", "as", "at", "ax", "be", "by", "do", "ex", "go",
    "ha", "he", "hi", "id", "if", "in", "is", "it", "ma", "me", "my", "no",
    "of", "oh", "ok", "on", "or", "ox", "pa", "pi", "so", "to", "uh", "um",
    "up", "us", "we", "yo",
}

TAG_TO_POS = {
    "NN": "noun", "NNS": "noun",
    "NNP": "proper", "NNPS": "proper",
    "VB": "verb", "VBD": "verb", "VBG": "verb", "VBN": "verb", "VBP": "verb", "VBZ": "verb",
    "JJ": "adjective", "JJR": "adjective", "JJS": "adjective",
    "RB": "adverb", "RBR": "adverb", "RBS": "adverb", "WRB": "adverb",
    "IN": "preposition", "TO": "preposition", "RP": "preposition",
    "DT": "determiner", "PDT": "determiner", "WDT": "determiner",
    "CD": "number",
}
INFLECTED_TAGS = {"NNS", "VBD", "VBG", "VBN", "VBP", "VBZ", "JJR", "JJS", "RBR", "RBS"}

EXAM_TAGS = ["zk", "gk", "cet4", "cet6", "ky", "ielts", "toefl", "gre"]
TAG_STAGE = {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 4, 6: 4, 7: 5}
STAGE_NAMES = ["zk", "gk", "cet4", "cet6/ky", "ielts/toefl", "gre", "none"]

# Strictly high-transparency derivational affixes only (avoids meaning shifts like re-wind / mental-ist)
TRANS_SUFFIXES = [
    ("ily", "y"), ("iness", "y"), ("iful", "y"), ("iless", "y"),
    ("ably", "able"), ("ibly", "ible"), ("ally", "al"),
    ("ative", ""), ("ative", "e"), ("ive", ""), ("ive", "e"),
    ("ly", ""), ("ness", ""), ("ment", ""), ("ful", ""), ("less", ""),
    ("able", ""), ("able", "e"), ("ible", ""), ("ible", "e"),
    ("ization", "ize"), ("isation", "ise"),
]
TRANS_PARTICIPLE_SUFFIXES = [("ing", ""), ("ing", "e"), ("ed", ""), ("ed", "e")]
TRANS_PREFIXES = ["un", "non", "dis", "mis", "anti"]
TRANS_COMPOUND_TAILS = (
    "work", "maker", "room", "book", "mate", "shop", "store",
    "woman", "man", "boy", "girl", "clothes", "nail", "mail",
    "watch", "fall", "cage", "wide", "free", "proof", "friendly",
)
NON_TRANSPARENT = {
    "department", "apartment", "government", "instrument", "document", "moment", "comment",
    "element", "segment", "garment", "fragment", "pigment", "torment", "ornament", "parliament",
    "business", "witness", "harness", "only", "early", "family", "apply", "reply", "supply",
    "multiply", "butterfly", "rally", "ally", "belly", "bully", "chilly", "daily", "deadly",
    "friendly", "holy", "jelly", "jolly", "likely", "lively", "lonely", "lovely", "nightly",
    "oily", "silly", "ugly", "really", "discover", "discuss", "disease", "display", "dispose",
    "dispute", "distance", "distinct", "distress", "district", "disturb", "union", "unique",
    "unit", "unite", "unity", "universe", "university", "unless", "until", "unwind", "mistake",
    "mission", "missile", "table", "cable", "fable", "stable", "enable", "unable", "capable",
    "notable", "portable", "probable", "suitable", "valuable", "variable", "vegetable",
    "available", "terrible", "horrible", "possible", "visible", "sensible", "flexible",
    "audible", "edible", "eligible", "tangible", "awful", "careful", "grateful", "faithful",
    "graceful", "handful", "mindful", "mouthful", "peaceful", "powerful", "useful", "wonderful",
    "bless", "dress", "guess", "press", "stress", "manliness", "hardly", "barely", "scarcely",
    "merely", "shortly", "lately", "nearly", "fairly", "rarely", "badly", "grossly", "solely",
    # Non-transparent -ive / -ing / -ed words
    "effective", "objective", "relative", "native", "positive", "negative", "active", "passive",
    "sensitive", "massive", "expensive", "exclusive", "executive", "alternative", "competitive",
    "conservative", "representative", "comprehensive", "detective", "narrative", "perspective",
    "incentive", "initiative", "motive", "captive", "primitive", "collective", "selective",
    "directive", "prospective", "respective", "substantive", "consecutive", "productive",
    "building", "meaning", "morning", "evening", "ceiling", "wedding", "pudding", "sibling",
    "darling", "nothing", "something", "everything", "anything", "during", "spring", "string",
    "briefing", "outing", "footing", "heading", "setting", "clearing", "hearing", "bearing",
    "stocking", "blessing", "drawing", "painting", "clothing", "timing", "standing", "landing",
    "ruling", "railing", "ranking", "rating", "funding", "housing", "lighting", "staffing",
    "wicked", "naked", "sacred", "crooked", "ragged", "beloved", "wretched", "rugged", "jagged",
    "blessed", "learned", "aged", "dogged", "spirited", "grounded", "seasoned", "reserved",
}


def est_syllables(w: str) -> int:
    s = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    s = re.sub(r"^y", "", s)
    return max(1, len(re.findall(r"[aeiouy]{1,2}", s)))


def exam_stage_and_count(mask: int) -> tuple[int, int]:
    if not mask:
        return 6, 0
    earliest, cnt = 6, 0
    for i in range(len(EXAM_TAGS)):
        if mask >> i & 1:
            cnt += 1
            earliest = min(earliest, TAG_STAGE[i])
    return earliest, cnt


def find_transparent_root(w: str, vocab_set: set[str], wf_rank_map: dict[str, int]) -> str | None:
    if w in NON_TRANSPARENT or len(w) < 6:
        return None
    my_r = wf_rank_map.get(w, 10**9)
    best, best_r = None, my_r
    for suf, rep in TRANS_SUFFIXES:
        min_root = 5 if suf in ("ive", "ative") else 4
        if w.endswith(suf) and len(w) - len(suf) + len(rep) >= min_root:
            cand = w[:-len(suf)] + rep
            if cand != w and cand in vocab_set and wf_rank_map.get(cand, 10**9) < best_r * 0.6:
                best, best_r = cand, wf_rank_map[cand]
            if not rep and len(cand) >= min_root + 1 and cand[-1] == cand[-2]:
                cand2 = cand[:-1]
                if cand2 in vocab_set and wf_rank_map.get(cand2, 10**9) < best_r * 0.6:
                    best, best_r = cand2, wf_rank_map[cand2]
    for suf, rep in TRANS_PARTICIPLE_SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) + len(rep) >= 5:
            cand = w[:-len(suf)] + rep
            if cand != w and cand in vocab_set and wf_rank_map.get(cand, 10**9) <= 2500 and wf_rank_map.get(cand, 10**9) < best_r * 0.5:
                best, best_r = cand, wf_rank_map[cand]
    for pre in TRANS_PREFIXES:
        if w.startswith(pre) and len(w) - len(pre) >= 4:
            cand = w[len(pre):]
            if cand in vocab_set and wf_rank_map.get(cand, 10**9) < best_r * 0.6:
                best, best_r = cand, wf_rank_map[cand]
    for tail in TRANS_COMPOUND_TAILS:
        if w.endswith(tail) and len(w) - len(tail) >= 4 and tail in vocab_set:
            left = w[:-len(tail)]
            if left in vocab_set:
                harder_part = left if wf_rank_map.get(left, 10**9) >= wf_rank_map.get(tail, 10**9) else tail
                hr = wf_rank_map.get(harder_part, 10**9)
                if hr < best_r * 0.6:
                    best, best_r = harder_part, hr
            elif left.endswith("s") and len(left) >= 5 and left[:-1] in vocab_set:
                lbase = left[:-1]
                harder_part = lbase if wf_rank_map.get(lbase, 10**9) >= wf_rank_map.get(tail, 10**9) else tail
                hr = wf_rank_map.get(harder_part, 10**9)
                if hr < best_r * 0.6:
                    best, best_r = harder_part, hr
    return best


def load_words_cefr():
    wdir = RAW / "words-cefr"
    id2tag = {}
    with (wdir / "csv/pos_tags.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            id2tag[r["tag_id"]] = r["tag"]

    id2w = {}
    with (wdir / "csv/words.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            id2w[r["word_id"]] = r["word"].lower()

    gb_total = collections.defaultdict(int)
    gb_nnp = collections.defaultdict(int)
    gb_self = collections.defaultdict(int)
    gb_infl = collections.defaultdict(lambda: collections.defaultdict(int))
    pos_freq = collections.defaultdict(lambda: collections.defaultdict(int))
    wcefr_entries = collections.defaultdict(list)

    with (wdir / "csv/word_pos.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            w = id2w.get(r["word_id"], "")
            if not w or not WORD_RE.fullmatch(w):
                continue
            tag = id2tag.get(r["pos_tag_id"], "")
            pos = TAG_TO_POS.get(tag, "other")
            fc = int(r["frequency_count"]) if r["frequency_count"] else 0
            lm = id2w.get(r["lemma_word_id"], "") if r["lemma_word_id"] else w
            if not WORD_RE.fullmatch(lm):
                lm = w
            lv = float(r["level"]) if r["level"] else None

            gb_total[w] += fc
            if pos == "proper":
                gb_nnp[w] += fc
            else:
                pos_freq[w][pos] += fc
                if lm == w or tag not in INFLECTED_TAGS:
                    gb_self[w] += fc
                else:
                    gb_infl[w][lm] += fc
            if lv is not None and pos != "proper":
                wcefr_entries[w].append((lv, fc))

    cefrj = {}
    lv_map = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}
    with (wdir / "datasets/word_list_cefr.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            w = r["headword"].strip().lower()
            lv = lv_map.get(r["CEFR"].strip())
            if WORD_RE.fullmatch(w) and lv and (w not in cefrj or lv < cefrj[w]):
                cefrj[w] = lv

    return gb_total, gb_nnp, gb_self, gb_infl, pos_freq, wcefr_entries, cefrj


KVL_DIRTY_PROMPT_RE = re.compile(
    r"不是\s*[a-zA-Z]|不以\s*[a-zA-Z]|（常与|\(常与|（体育|（歌曲|（军事|（法律|（宗教|（医学"
    r"|（计算机|（商业|（地质|（化学|（生物|（数学|（语音|轮空晋级"
)


def load_kvl_cn():
    splits = {}
    dropped = 0
    for split in ("train", "dev", "test"):
        p = RAW / "bea2026st" / "data" / split / "cn" / f"kvl_shared_task_cn_{split}.csv"
        rows = []
        with p.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                w = r["en_target_word"].strip().lower()
                zh = r["L1_source_word"]
                # Drop forced synonym-exclusion prompts, niche domain senses, and known label bugs (e.g. false="真的")
                if KVL_DIRTY_PROMPT_RE.search(zh) or (w == "false" and "真" in zh):
                    dropped += 1
                    continue
                rows.append({
                    "word": w,
                    "pos": r["en_target_pos"].strip().lower(),
                    "diff": -float(r["GLMM_score"]),
                    "zh": zh,
                })
        splits[split] = rows
    print(f"  KVL cn loaded (filtered {dropped} dirty/niche-sense prompts)")
    return splits


# ----------------------------------------------------------- models (numpy) ---

def pearson(y, p) -> float:
    return float(np.corrcoef(y, p)[0, 1])


def spearman(y, p) -> float:
    ry = np.argsort(np.argsort(y)).astype(float)
    rp = np.argsort(np.argsort(p)).astype(float)
    return float(np.corrcoef(ry, rp)[0, 1])


def rmse(y, p) -> float:
    return float(np.sqrt(np.mean((y - p) ** 2)))


def fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float = 10.0):
    mu = X.mean(0)
    sd = np.where(X.std(0) > 1e-8, X.std(0), 1.0)
    Xs = (X - mu) / sd
    Xa = np.hstack([np.ones((len(X), 1)), Xs])
    reg = np.eye(Xa.shape[1]) * alpha
    reg[0, 0] = 0.0
    w = np.linalg.solve(Xa.T @ Xa + reg, Xa.T @ y)
    return w, mu, sd


def pred_ridge(model, X: np.ndarray) -> np.ndarray:
    w, mu, sd = model
    Xs = (X - mu) / sd
    Xa = np.hstack([np.ones((len(X), 1)), Xs])
    return Xa @ w


class RegTree:
    def __init__(self, max_depth=3, min_leaf=30, l2=15.0):
        self.max_depth = max_depth
        self.min_leaf = min_leaf
        self.l2 = l2
        self.tree = None

    def _fit_node(self, X, g, idx, depth, thresholds):
        n = len(idx)
        val = g[idx].sum() / (n + self.l2)
        if depth >= self.max_depth or n < 2 * self.min_leaf:
            return ("leaf", float(val))
        best_gain = 1e-6
        best_split = None
        g_sub = g[idx]
        g_tot = g_sub.sum()
        parent_score = (g_tot * g_tot) / (n + self.l2)
        for j in range(X.shape[1]):
            ths = thresholds[j]
            if len(ths) == 0:
                continue
            xj = X[idx, j]
            for th in ths:
                left_mask = xj <= th
                nl = int(left_mask.sum())
                nr = n - nl
                if nl < self.min_leaf or nr < self.min_leaf:
                    continue
                gl = float(g_sub[left_mask].sum())
                gr = g_tot - gl
                gain = (gl * gl) / (nl + self.l2) + (gr * gr) / (nr + self.l2) - parent_score
                if gain > best_gain:
                    best_gain = gain
                    best_split = (j, float(th), left_mask)
        if best_split is None:
            return ("leaf", float(val))
        j, th, left_mask = best_split
        left = self._fit_node(X, g, idx[left_mask], depth + 1, thresholds)
        right = self._fit_node(X, g, idx[~left_mask], depth + 1, thresholds)
        return ("node", j, th, left, right)

    def fit(self, X, g, thresholds):
        self.tree = self._fit_node(X, g, np.arange(len(X)), 0, thresholds)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        out = np.empty(len(X), dtype=float)
        def walk(node, mask):
            if not mask.any():
                return
            if node[0] == "leaf":
                out[mask] = node[1]
                return
            _, j, th, left, right = node
            go_l = mask & (X[:, j] <= th)
            walk(left, go_l)
            walk(right, mask & (~go_l))
        walk(self.tree, np.ones(len(X), dtype=bool))
        return out


def fit_gbdt(X: np.ndarray, y: np.ndarray, n_trees=120, lr=0.04, max_depth=3, min_leaf=30, l2=15.0,
             X_val=None, y_val=None):
    thresholds = []
    for j in range(X.shape[1]):
        u = np.unique(X[:, j])
        if len(u) <= 1:
            thresholds.append(np.array([]))
        elif len(u) <= 24:
            thresholds.append((u[:-1] + u[1:]) / 2.0)
        else:
            thresholds.append(np.unique(np.quantile(X[:, j], np.linspace(0.04, 0.96, 22))))
    init = float(y.mean())
    pred = np.full(len(y), init)
    val_pred = np.full(len(y_val), init) if X_val is not None else None
    trees = []
    best_val, best_k = 1e9, 0
    for k in range(1, n_trees + 1):
        t = RegTree(max_depth=max_depth, min_leaf=min_leaf, l2=l2).fit(X, y - pred, thresholds)
        pred += lr * t.predict(X)
        trees.append(t)
        if X_val is not None:
            val_pred += lr * t.predict(X_val)
            vr = rmse(y_val, val_pred)
            if vr < best_val:
                best_val, best_k = vr, k
    if X_val is not None:
        trees = trees[:best_k]
    return (init, lr, trees)


def pred_gbdt(model, X: np.ndarray) -> np.ndarray:
    init, lr, trees = model
    p = np.full(len(X), init)
    for t in trees:
        p += lr * t.predict(X)
    return p


def main():
    print("Loading datasets...")
    exam = json.loads(EXAM_FILE.read_text(encoding="utf-8"))["words"]
    gb_total, gb_nnp, gb_self, gb_infl, pos_freq, wcefr_entries, cefrj = load_words_cefr()
    kvl_splits = load_kvl_cn()

    kvl_all_words = {r["word"] for rows in kvl_splits.values() for r in rows}
    exam_tagged = {w for w, (m, _) in exam.items() if m > 0 and WORD_RE.fullmatch(w)}
    print(f"  exam_words={len(exam):,} (tagged={len(exam_tagged):,}), cefr-j={len(cefrj):,}, kvl_cn_uniq={len(kvl_all_words):,}")

    # 1. Gather candidate wordforms and fold pure inflections onto lemmas
    wf_top = top_n_list("en", 160_000)
    cand_forms = set(w for w in wf_top if WORD_RE.fullmatch(w)) | exam_tagged | kvl_all_words | set(cefrj)

    wf_lemma_prob = collections.defaultdict(float)
    gb_lemma_freq = collections.defaultdict(int)
    folded_into = {}

    for w in cand_forms:
        p_wf = word_frequency(w, "en")
        tot_gb = gb_total.get(w, 0)
        nnp_gb = gb_nnp.get(w, 0)
        non_nnp_gb = max(0, tot_gb - nnp_gb)
        self_f = gb_self.get(w, 0)
        infls = gb_infl.get(w)
        infl_sum = sum(infls.values()) if infls else 0

        if infl_sum > 0:
            self_share = self_f / (self_f + infl_sum)
            # Fold pure inflections (e.g. 'been'->'be', 'taken'->'take'), while preserving true standalone
            # homograph lemmas that appear as headwords in KVL or CEFR-J (e.g. 'found' = vt. 建立).
            ex_zh = (exam.get(w) or [0, ""])[1]
            is_standalone_kvl = (w in kvl_all_words) and bool(re.search(r"\b(vt|vi|n|a|adj|adv)\.", ex_zh))
            is_dict_infl = (not is_standalone_kvl) and bool(
                re.search(r"的(过去式|过去分词|现在分词|复数|第三人称单数|比较级|最高级)", ex_zh)
            )
            if (not is_standalone_kvl and self_share < 0.05) or is_dict_infl or (self_share < 0.25 and w not in cefrj and w not in kvl_all_words and w not in exam_tagged):
                top_lm = max(infls.items(), key=lambda kv: kv[1])[0]
                folded_into[w] = top_lm
                for lm, cnt in infls.items():
                    wf_lemma_prob[lm] += p_wf * (cnt / infl_sum)
                    gb_lemma_freq[lm] += cnt
                continue
            else:
                wf_lemma_prob[w] += p_wf * self_share
                gb_lemma_freq[w] += self_f
                for lm, cnt in infls.items():
                    wf_lemma_prob[lm] += p_wf * (cnt / (self_f + infl_sum))
                    gb_lemma_freq[lm] += cnt
                continue

        wf_lemma_prob[w] += p_wf
        gb_lemma_freq[w] += non_nnp_gb

    # 2. Strict cleaning: drop proper nouns, foreign/junk tokens, abbreviations, 2-letter noise
    NOISE_ZH_RE = re.compile(
        r"（(男子名|女子名|人名|姓氏|地名|国名|河名|市名|省名|州名|山名|法国|英国|美国|德国|日本|中国|俄国|意大利|印度)）"
        r"|\[人名\]|\[地名\]|\[电影\]|\[缩写\]|缩写词|的(过去式|过去分词|现在分词|复数|第三人称单数)"
    )
    REAL_POS_RE = re.compile(r"\b(n|v|vt|vi|adj|adv|prep|conj|pron|num|art|aux)\.")

    def is_clean_lemma(w: str) -> bool:
        if not WORD_RE.fullmatch(w) or w in folded_into:
            return False
        if len(w) == 2 and w not in VALID_2_LETTER:
            return False
        if w in kvl_all_words or w in cefrj or w in exam_tagged:
            return True
        tot = gb_total.get(w, 0)
        non_nnp = max(0, tot - gb_nnp.get(w, 0))
        if tot > 0 and gb_nnp.get(w, 0) / tot > 0.35:
            return False
        if non_nnp < 150_000 or w not in wcefr_entries:
            return False
        ex = exam.get(w)
        if ex:
            zh = ex[1]
            if zh.startswith("abbr.") and not REAL_POS_RE.search(zh.replace("abbr.", "")):
                return False
            if NOISE_ZH_RE.search(zh) and not re.search(r"\b(vt|vi|adj|adv)\.", zh):
                return False
            return True
        # Not in ECDICT (49k dict): keep only clear modern/tech words (len >= 4, strong corpus freq)
        return len(w) >= 4 and gb_self.get(w, 0) >= 2_000_000 and wf_lemma_prob.get(w, 0) >= 1e-6

    must_keep = {w for w in (exam_tagged | kvl_all_words | set(cefrj))
                 if WORD_RE.fullmatch(w) and w not in folded_into and (len(w) > 2 or w in VALID_2_LETTER)}
    clean_pool = [w for w in wf_lemma_prob if is_clean_lemma(w)]
    clean_pool.sort(key=lambda w: (-wf_lemma_prob[w], -gb_lemma_freq.get(w, 0), w))

    selected, seen = [], set()
    for w in clean_pool:
        if len(selected) >= N_LEMMAS:
            break
        selected.append(w)
        seen.add(w)
    for w in sorted(must_keep - seen, key=lambda x: (-wf_lemma_prob.get(x, 0), x)):
        selected.append(w)
        seen.add(w)
    if len(selected) > N_LEMMAS:
        extras = [w for w in selected if w not in must_keep]
        drop_set = set(extras[-(len(selected) - N_LEMMAS):])
        selected = [w for w in selected if w not in drop_set]

    selected.sort(key=lambda w: (-wf_lemma_prob.get(w, 0), -gb_lemma_freq.get(w, 0), w))
    wf_rank = {w: i + 1 for i, w in enumerate(selected)}
    vocab_set = set(selected)
    print(f"Clean lemma vocabulary: {len(selected):,} lemmas (folded {len(folded_into):,} pure inflections)")

    # 3. Transparent roots + features
    roots = {w: find_transparent_root(w, vocab_set, wf_rank) for w in selected}
    print(f"Transparent derivations linked to roots: {sum(1 for r in roots.values() if r):,}")

    def wcefr_stats(w: str) -> tuple[float, float, float]:
        ents = wcefr_entries.get(w)
        if not ents:
            return 6.0, 6.0, 1.0
        tot = sum(fc for _, fc in ents)
        wmean = sum(lv * fc for lv, fc in ents) / tot if tot > 0 else sum(lv for lv, _ in ents) / len(ents)
        return wmean, min(lv for lv, _ in ents), 0.0

    def feat_vec(w: str) -> list[float]:
        r = wf_rank.get(w, N_LEMMAS + 1000)
        ln_r = math.log(r)
        p = max(wf_lemma_prob.get(w, 0.0), 1e-10)
        zipf = math.log10(p * 1e9)
        gb = gb_lemma_freq.get(w, 0)
        ln_gb = math.log1p(gb)
        gb_miss = 0.0 if gb > 0 else 1.0
        gb_gap = (ln_gb / 2.302585 - 2.0) - zipf

        ex = exam.get(w)
        mask = ex[0] if ex else 0
        stage, tag_cnt = exam_stage_and_count(mask)
        stage_oh = [1.0 if stage == k else 0.0 for k in range(7)]
        no_exam = 1.0 if stage == 6 else 0.0

        cj = cefrj.get(w)
        cj_val = float(cj) if cj is not None else 6.5
        cj_miss = 0.0 if cj is not None else 1.0

        wc_mean, wc_min, wc_miss = wcefr_stats(w)
        root = roots.get(w)
        root_ln_r = math.log(wf_rank[root]) if root else ln_r
        has_root = 1.0 if root else 0.0

        # Deliberately omit raw spelling length / syllable count: KVL measures spelling production,
        # so including length causes the model to over-penalise easy-to-recognise long words like "kindergarten".
        return [
            ln_r, zipf,
            ln_gb, gb_miss, gb_gap,
            float(stage), *stage_oh,
            cj_val, cj_miss,
            wc_mean, wc_min, wc_miss,
            root_ln_r, has_root,
            ln_r * no_exam, zipf * no_exam, ln_gb * no_exam,
            ln_r * cj_miss,
        ]

    X_all = np.array([feat_vec(w) for w in selected], dtype=float)
    w2idx = {w: i for i, w in enumerate(selected)}

    # 4. Build KVL cn primary-POS sets
    def build_kvl_xy(rows, primary_only: bool):
        if primary_only:
            best_by_w = {}
            for r in rows:
                w = r["word"]
                if w not in w2idx:
                    continue
                pf = pos_freq.get(w, {})
                tot = sum(pf.values())
                share = (pf.get(r["pos"], 0) / tot) if tot > 0 else 1.0
                if share < 0.15 and r["pos"] in ("noun", "verb", "adjective", "adverb"):
                    continue
                if w not in best_by_w or r["diff"] < best_by_w[w]["diff"]:
                    best_by_w[w] = r
            used = list(best_by_w.values())
        else:
            used = [r for r in rows if r["word"] in w2idx]
        X = np.array([X_all[w2idx[r["word"]]] for r in used], dtype=float)
        y = np.array([r["diff"] for r in used], dtype=float)
        return X, y, [r["word"] for r in used]

    X_tr, y_tr, _ = build_kvl_xy(kvl_splits["train"], primary_only=True)
    X_dv, y_dv, _ = build_kvl_xy(kvl_splits["dev"], primary_only=True)
    X_te, y_te, _ = build_kvl_xy(kvl_splits["test"], primary_only=True)
    X_te_all, y_te_all, _ = build_kvl_xy(kvl_splits["test"], primary_only=False)
    print(f"KVL cn primary-POS sets: train={len(y_tr)}, dev={len(y_dv)}, test={len(y_te)} (all test={len(y_te_all)})")

    b_wf_te = X_te[:, 0]
    b_wc_te = X_te[:, 15]
    print("\n=== Validation on KVL cn test (primary POS / all items) ===")
    print(f"  Baseline wordfreq only : r={pearson(y_te, b_wf_te):.4f}  rho={spearman(y_te, b_wf_te):.4f}  (all-test r={pearson(y_te_all, X_te_all[:,0]):.4f})")
    print(f"  Baseline Words-CEFR    : r={pearson(y_te, b_wc_te):.4f}  rho={spearman(y_te, b_wc_te):.4f}  (all-test r={pearson(y_te_all, X_te_all[:,15]):.4f})")

    # Fit Ridge (linear base -> clean monotonic extrapolation into 10k-30k tail!)
    best_alpha, best_r = 10.0, -1.0
    for a in (1.0, 3.0, 10.0, 30.0, 100.0):
        m = fit_ridge(X_tr, y_tr, alpha=a)
        r = pearson(y_dv, pred_ridge(m, X_dv))
        if r > best_r:
            best_alpha, best_r = a, r
    m_ridge = fit_ridge(X_tr, y_tr, alpha=best_alpha)
    pr_tr, pr_dv, pr_te, pr_all = (pred_ridge(m_ridge, X) for X in (X_tr, X_dv, X_te, X_te_all))
    print(f"  Ridge (alpha={best_alpha:<4g})     : r={pearson(y_te, pr_te):.4f}  rho={spearman(y_te, pr_te):.4f}  rmse={rmse(y_te, pr_te):.3f}  (dev r={best_r:.4f}, all-test r={pearson(y_te_all, pr_all):.4f})")

    # Fit shallow GBDT on Ridge RESIDUALS: keeps Ridge's smooth tail extrapolation while adding nonlinear fit!
    m_res = fit_gbdt(X_tr, y_tr - pr_tr, n_trees=150, lr=0.04, max_depth=3, min_leaf=30, l2=15.0,
                     X_val=X_dv, y_val=y_dv - pr_dv)
    p_dv = pr_dv + pred_gbdt(m_res, X_dv)
    p_te = pr_te + pred_gbdt(m_res, X_te)
    p_all = pr_all + pred_gbdt(m_res, X_te_all)
    test_r, test_rho = pearson(y_te, p_te), spearman(y_te, p_te)
    print(f"  Ridge + Resid-GBDT({len(m_res[2]):>2d}): r={test_r:.4f}  rho={test_rho:.4f}  rmse={rmse(y_te, p_te):.3f}  (dev r={pearson(y_dv, p_dv):.4f}, all-test r={pearson(y_te_all, p_all):.4f})")

    # 5. Refit on ALL primary KVL cn items; use pure model predictions (variance-consistent across KVL & non-KVL!)
    X_full, y_full, ws_full = build_kvl_xy(
        kvl_splits["train"] + kvl_splits["dev"] + kvl_splits["test"], primary_only=True
    )
    kvl_primary_map = {w: float(y) for w, y in zip(ws_full, y_full)}
    m_ridge_full = fit_ridge(X_full, y_full, alpha=best_alpha)
    pr_full = pred_ridge(m_ridge_full, X_full)
    m_res_full = fit_gbdt(X_full, y_full - pr_full, n_trees=max(20, len(m_res[2])), lr=0.04, max_depth=3, min_leaf=30, l2=15.0)
    raw_pred = pred_ridge(m_ridge_full, X_all) + pred_gbdt(m_res_full, X_all)

    # Asymmetric KVL empirical fusion for the 6,200+ primary-POS words actually measured on 100k Chinese learners:
    # L1->L2 production tests only bias words HARDER (synonym competition, spelling errors), never EASIER.
    # - When KVL says a word is EASIER than predicted (e.g. destiny, applause, assignment): trust KVL strongly (0.90).
    # - When KVL says a word is HARDER (e.g. tease, circumstance): blend conservatively (0.45) with a tight upper cap
    #   (+1.05) so synonym-trap words (altogether, aircraft, shortly, manner, definitely, determine) are not over-inflated.
    fused = raw_pred.copy()
    kvl_easier, kvl_harder = 0, 0
    for w, yk in kvl_primary_map.items():
        i = w2idx[w]
        resid = yk - raw_pred[i]
        if resid < 0:
            fused[i] = raw_pred[i] + 0.90 * max(resid, -2.5)
            kvl_easier += 1
        else:
            fused[i] = raw_pred[i] + 0.45 * min(resid, 1.05)
            kvl_harder += 1
    print(f"\nAsymmetric KVL empirical fusion: {kvl_easier:,} pulled easier (0.90), {kvl_harder:,} nudged harder (0.45, cap +1.05)")

    # Check extrapolation monotonicity across wf_rank buckets
    print("\n=== Extrapolation Check (mean fused diff by wf_rank band) ===")
    for lo, hi in [(1, 1000), (1001, 3000), (3001, 6000), (6001, 12000), (12001, 20000), (20001, 30000)]:
        idxs = [i for i, w in enumerate(selected) if lo <= wf_rank[w] <= hi]
        print(f"  wf_rank {lo:>5,}-{hi:<6,}: mean_pred={fused[idxs].mean():+.3f}  (p10={np.percentile(fused[idxs],10):+.2f}, p90={np.percentile(fused[idxs],90):+.2f})")

    # 6. Map fused difficulty monotonically to IRT scale b_w = ln(eff_rank)
    order = np.argsort(fused)
    b = np.empty(len(selected), dtype=float)
    for rk, idx in enumerate(order, 1):
        b[idx] = math.log(rk)

    # 7. Fix KVL spelling-production bias + boost Chinese-learner weak semantic categories
    # (a) Recognition cap for early Chinese curriculum words (zk/gk):
    #     KVL tests spelling production, so long/irregular exam words like "kindergarten" (12 letters, gk)
    #     or "mathematics" (zk) score artificially hard in KVL even though learners recognise them easily.
    # (b) Boost Western political/legal roles, specialized occupations, and non-zk household/body words
    #     whose English news/TV frequency makes them look artificially easy to Chinese learners.
    OCCUPATION_ZH_RE = re.compile(
        r"参议员|众议员|州长|市长|总督|检察官|公诉人|大法官|治安官|警长|陪审|内阁|议会|议员|外交官|大使|领事|参赞"
        r"|律师|代理人|外科医生|军医|药剂师|会计师|会计人员|审计师|水管工|木匠|电工|泥瓦匠|建筑师|兽医|理疗师|验尸官"
        r"|牙医|园丁|门卫|看门人|酒保|侍者|经纪人|拍卖师|典狱长|调解人|专员|理事|税务官|法官|牧师|神父|主教|修女|拉比"
        r"|管家|保姆|裁缝|鞋匠|铁匠|屠夫|面包师|矿工|水手|渔夫|侦探|特工|间谍|雇佣兵|狙击手|消防员|急救员|护理员|实习生"
        r"|顾问|秘书长|国务卿|部长|首相|总理|总统|副总统|副手|幕僚|官僚|政客|候选人|选民|陪审员"
    )
    HOUSEHOLD_ZH_RE = re.compile(
        r"水龙头|拖把|扫帚|抹布|砧板|锅铲|漏勺|滤网|抽屉|衣柜|橱柜|壁炉|烟囱|阁楼|地下室|门廊|栅栏|篱笆"
        r"|枕头|被子|床单|床垫|毛毯|海绵|肥皂|洗发|牙膏|牙刷|剃须|刮胡|指甲|脚趾|指关节|脚踝|手腕|喉咙|咽喉"
        r"|下巴|眉毛|睫毛|鼻孔|水泡|淤青|打喷嚏|打嗝|打哈欠|瘙痒|疹子|皱纹|雀斑|伤疤|拐杖|轮椅|绷带|药膏|处方"
        r"|冰箱|烤箱|微波炉|洗碗机|吸尘器|洗衣机|熨斗|衣架|垃圾桶|下水道|天花板|地板|瓷砖|百叶窗|窗帘|地毯"
    )

    occ_boosted, hh_boosted, exam_capped = 0, 0, 0
    b_max = math.log(len(selected))

    # Apply transparent derivation cap DIRECTLY in logit space (no post-cap re-ranking!) so capping derived words
    # like 'homelessness' or 'supportive' never steals ranks from core root words like 'destiny' or 'applause'.
    KAPPA = 0.50
    capped = 0
    for _ in range(3):
        for i, w in enumerate(selected):
            r = roots.get(w)
            if r and r in w2idx:
                cap_val = max(b[w2idx[r]] + KAPPA, math.log(1000))
                if b[i] > cap_val:
                    b[i] = 0.15 * b[i] + 0.85 * cap_val
                    capped += 1

    for i, w in enumerate(selected):
        ex = exam.get(w)
        mask, zh = (ex[0], ex[1]) if ex else (0, "")
        stage, _ = exam_stage_and_count(mask)
        # Never boost words that KVL already proved Chinese learners know easily (e.g. lawyer = -1.04)
        kvl_allows_boost = kvl_primary_map.get(w, 0.0) > -0.4
        if stage >= 1 and kvl_allows_boost and OCCUPATION_ZH_RE.search(zh):
            b[i] = min(b_max, b[i] + 0.65)
            occ_boosted += 1
        elif stage >= 1 and kvl_allows_boost and HOUSEHOLD_ZH_RE.search(zh):
            b[i] = min(b_max, b[i] + 0.55)
            hh_boosted += 1
        elif stage == 0 and b[i] > math.log(2600):
            b[i] = math.log(2600)
            exam_capped += 1

    print(f"\nCalibration adjustments: zk_capped={exam_capped:,}, deriv_capped={capped:,}, occupation_boosted={occ_boosted:,}, household_boosted={hh_boosted:,}")

    # 8. Audit anchor words
    anchors = {
        "基础/中考词": ["car", "cat", "important", "decision", "mathematics", "biology", "discover", "history"],
        "实测反馈对照(关键!)": ["kindergarten", "destiny", "applause", "assignment", "assign", "circumstance", "tease", "bully", "insight"],
        "高考/四六级": ["enormous", "determined", "funeral", "schedule", "queue", "implication", "essence", "vacuum", "rhythm"],
        "欧美职务/职业词": ["senator", "mayor", "governor", "attorney", "prosecutor", "surgeon", "accountant", "plumber", "janitor", "bartender"],
        "生活/家居/身体": ["pillow", "mop", "faucet", "sneeze", "throat", "toe", "nap", "gossip", "knapsack"],
        "透明派生词": ["unhappy", "darkness", "homeless", "homelessness", "intelligently", "carefully", "reusable", "happiness", "disagreement"],
        "高阶/GRE词": ["cognition", "ubiquitous", "ephemeral", "multiplicative", "advocacy", "pragmatic", "ambiguous"],
    }
    print("\n=== Anchor Word Audit (eff_rank = exp(b_w)) ===")
    for group, ws in anchors.items():
        print(f"\n  [{group}]")
        for w in ws:
            if w not in w2idx:
                print(f"    {w:16s}: NOT IN 30K")
                continue
            i = w2idx[w]
            st, _ = exam_stage_and_count(exam.get(w, [0])[0])
            rt = roots.get(w) or "-"
            k_str = f"{kvl_primary_map[w]:+.2f}" if w in kvl_primary_map else "  -  "
            print(f"    {w:16s}: eff_rank={math.exp(b[i]):>7,.0f} (b={b[i]:5.2f}) | wf_rank={wf_rank[w]:>6,} | exam={STAGE_NAMES[st]:<11s} | root={rt:<12s} | kvl={k_str}")

    print("\n=== Band Samples ===")
    for target_r in (500, 1500, 3000, 5000, 8000, 12000, 20000):
        tb = math.log(target_r)
        idxs = np.argsort(np.abs(b - tb))[:10]
        print(f"  ~{target_r:>5,}: {', '.join(selected[i] for i in idxs)}")

    # 9. Global basic floor (~1,500 easiest words, mostly zk)
    basic_floor = sorted(w for i, w in enumerate(selected)
                         if b[i] <= math.log(800) or (exam_stage_and_count(exam.get(w, [0])[0])[0] == 0 and b[i] <= math.log(1500)))

    # 10. Save compact app/data/word_difficulty.json
    out = {
        "version": 1,
        "count": len(selected),
        "default_a": DEFAULT_A,
        "scale": "ln_rank_1_to_30000",
        "model": f"Ridge(alpha={best_alpha:g}) + Resid-GBDT(trees={max(20, len(m_res[2]))})",
        "validation": {
            "dataset": "KVL-CN (bea2026st test, primary POS)",
            "n_test": int(len(y_te)),
            "pearson_r": round(test_r, 4),
            "spearman_rho": round(test_rho, 4),
            "baseline_wordfreq_r": round(pearson(y_te, b_wf_te), 4),
            "baseline_wcefr_r": round(pearson(y_te, b_wc_te), 4),
        },
        "basic_floor": basic_floor,
        "words": {
            w: [round(float(b[i]), 3), DEFAULT_A, wf_rank[w], exam_stage_and_count(exam.get(w, [0])[0])[0]]
            for i, w in enumerate(selected)
        },
    }
    OUT_FILE.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\nWrote {OUT_FILE} ({OUT_FILE.stat().st_size / 1024:.1f} KB, {len(selected):,} lemmas, basic_floor={len(basic_floor):,})")


if __name__ == "__main__":
    main()
