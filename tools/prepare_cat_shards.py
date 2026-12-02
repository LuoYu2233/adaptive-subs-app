"""Prepare 8 stratified candidate shards (130 candidates each -> pick 100 best = 800 words)
for building the 3PL-CAT vocabulary test bank.

Each shard covers 2 of 16 uniform difficulty bins in b in [ln(300), ln(25000)],
with 65 clean content-word candidates per bin (pick 50 per bin -> exact uniform coverage).
"""
from __future__ import annotations

import collections
import csv
import json
import math
import random
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "tools" / "raw_data"
SHARDS = RAW / "cat_shards"
SHARDS.mkdir(parents=True, exist_ok=True)

WD = json.loads((ROOT / "app" / "data" / "word_difficulty.json").read_text(encoding="utf-8"))["words"]
EXAM = json.loads((ROOT / "app" / "data" / "exam_words.json").read_text(encoding="utf-8"))["words"]

# Primary POS from words-cefr
TAG_TO_POS = {
    "NN": "n", "NNS": "n",
    "VB": "v", "VBD": "v", "VBG": "v", "VBN": "v", "VBP": "v", "VBZ": "v",
    "JJ": "adj", "JJR": "adj", "JJS": "adj",
    "RB": "adv", "RBR": "adv", "RBS": "adv",
}
id2tag = {}
with (RAW / "words-cefr/csv/pos_tags.csv").open(encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        id2tag[r["tag_id"]] = r["tag"]
id2w = {}
with (RAW / "words-cefr/csv/words.csv").open(encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        id2w[r["word_id"]] = r["word"].lower()
pos_freq = collections.defaultdict(lambda: collections.defaultdict(int))
with (RAW / "words-cefr/csv/word_pos.csv").open(encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        w = id2w.get(r["word_id"], "")
        if w not in WD:
            continue
        p = TAG_TO_POS.get(id2tag.get(r["pos_tag_id"], ""))
        if p:
            pos_freq[w][p] += int(r["frequency_count"] or 0)

BAD_ZH_RE = re.compile(
    r"abbr\.|\[人名\]|\[地名\]|\[网络\]|\[俚\]|\[俗\]|\[古\]|\[方\]|\[医\]|\[化\]|\[植\]|\[动\]"
    r"|（(男子名|女子名|人名|姓氏|地名|国名|商标)）|的(过去式|过去分词|现在分词|复数|第三人称单数|比较级|最高级)"
)

# Filter clean single-word content candidates
B_LO, B_HI = math.log(300), math.log(25000)
N_BINS = 16
edges = [B_LO + (B_HI - B_LO) * i / N_BINS for i in range(N_BINS + 1)]
bins: list[list[dict]] = [[] for _ in range(N_BINS)]

for w, (b, a, wf_rank, stage) in WD.items():
    if not (B_LO <= b < B_HI):
        continue
    if len(w) < 4 or not w.isalpha():
        continue
    ex = EXAM.get(w)
    if not ex or not ex[1]:
        continue
    zh = ex[1]
    if BAD_ZH_RE.search(zh):
        continue
    pf = pos_freq.get(w)
    if not pf:
        continue
    main_pos, main_f = max(pf.items(), key=lambda kv: kv[1])
    tot_f = sum(pf.values())
    # Skip strongly POS-ambiguous words where primary POS is < 60%
    if tot_f == 0 or main_f / tot_f < 0.60:
        continue
    bi = min(N_BINS - 1, int((b - B_LO) / (B_HI - B_LO) * N_BINS))
    bins[bi].append({
        "word": w, "pos": main_pos, "b": b, "eff_rank": round(math.exp(b)),
        "zh_dict": zh, "bin": bi,
    })

rng = random.Random(42)
picked_bins = []
used_prefixes = set()
for bi, pool in enumerate(bins):
    rng.shuffle(pool)
    # Prefer varied stems (avoid picking both 'create' and 'creation' in same bin)
    chosen = []
    for it in pool:
        stem = it["word"][:6] if len(it["word"]) >= 7 else it["word"]
        if stem in used_prefixes and len(pool) > 100:
            continue
        used_prefixes.add(stem)
        chosen.append(it)
        if len(chosen) >= 65:
            break
    chosen.sort(key=lambda x: x["b"])
    picked_bins.append(chosen)
    print(f"Bin {bi:2d} (b={edges[bi]:.2f}-{edges[bi+1]:.2f}, rank~{round(math.exp(edges[bi])):>5,}-{round(math.exp(edges[bi+1])):>5,}): pool={len(pool):>4}, sampled={len(chosen)}")

# Write 8 shard input files (2 bins per shard = 130 candidates -> pick 50 per bin = 100 words)
for s in range(8):
    b0, b1 = 2 * s, 2 * s + 1
    shard = {
        "shard": s,
        "bins": [
            {"bin": b0, "target_count": 50, "candidates": picked_bins[b0]},
            {"bin": b1, "target_count": 50, "candidates": picked_bins[b1]},
        ],
    }
    p = SHARDS / f"in_{s}.json"
    p.write_text(json.dumps(shard, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"Wrote 8 shard input files to {SHARDS}")
