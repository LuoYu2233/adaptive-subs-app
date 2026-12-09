"""Import the calibrated 40k Chinese-learner receptive difficulty lexicon from cn-vocab-difficulty
into Adaptive Subs's IRT difficulty table (`app/data/word_difficulty.json`).

Mapping:
  - Canonical concepts (39,500) receive rank 1..39,500 -> b = ln(concept_rank), a = 2.0.
  - Aligned UK spelling variants (962) inherit the EXACT same concept_rank & b as their US headword,
    marked with is_uk=1 so profile_store.vhat_from_theta() never double-counts UK/US pairs.
  - basic_floor = all entries with concept_rank <= 1,000 (L1 elementary core).
  - Words whose rank was never measured on Chinese learners (empirical_source == "model") sit 2-3x
    further out than measured words of the same COCA frequency, so their b is lowered by MODEL_SHIFT
    (0.7 = rank / 2). concept_rank keeps the original order; only b moves.
"""
from __future__ import annotations

import csv
import json
import math
import pickle
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
SRC_CSV = ROOT.parent / "cn-vocab-difficulty" / "output" / "cn_word_difficulty_full.csv"
SRC_PKL = ROOT.parent / "cn-vocab-difficulty" / "raw_data" / "clean_lexicon_39500.pkl"
OUT_JSON = ROOT / "app" / "data" / "word_difficulty.json"

STAGE_MAP = {
    "小学核心": 0,
    "初中/中考": 1,
    "高中必修/高考核心": 2,
    "高中选修/高考拓展": 3,
    "大学四级(CET-4)": 4,
    "六级/考研核心/专四": 5,
    "考研拓展/雅思/托福": 6,
    "专八/SAT/GMAT": 7,
    "GRE/学术高阶": 8,
    "纲外拓展": 9,
}
DEFAULT_A = 2.0
BASIC_FLOOR_RANK = 1000
MODEL_SHIFT = 0.7


def main() -> None:
    if not SRC_CSV.exists():
        raise FileNotFoundError(f"Missing source lexicon: {SRC_CSV}")

    rows = list(csv.DictReader(SRC_CSV.open(encoding="utf-8-sig", newline="")))

    # Pass 1: assign exact 1..N concept_rank to canonical headwords (already sorted easiest -> hardest)
    concept_rank: dict[str, int] = {}
    model_ranked: set[str] = set()
    rk = 0
    for r in rows:
        if not r["variant_of"]:
            rk += 1
            concept_rank[r["word"]] = rk
            if r["empirical_source"].strip() == "model":
                model_ranked.add(r["word"])
    n_concepts = rk

    # Pass 2: build words dict: word -> [b, a, concept_rank, stage_idx, diff_100, is_uk]
    words: dict[str, list] = {}
    basic_floor: list[str] = []
    n_uk = 0
    for r in rows:
        w = r["word"].strip().lower()
        var_of = r["variant_of"].strip().lower()
        is_uk = 1 if var_of else 0
        crk = concept_rank.get(var_of) if is_uk else concept_rank.get(w)
        if not crk:
            continue
        if is_uk:
            n_uk += 1
        head = var_of if is_uk else r["word"]
        b = round(math.log(crk) - (MODEL_SHIFT if head in model_ranked else 0.0), 3)
        st = STAGE_MAP.get(r["earliest_stage"].strip(), 9)
        diff_100 = round(float(r["difficulty"]), 2)
        words[w] = [b, DEFAULT_A, crk, st, diff_100, is_uk]
        if crk <= BASIC_FLOOR_RANK:
            basic_floor.append(w)

    # Pass 3: export compact inflection alias map from cn-vocab-difficulty's folded_into table
    # Guarantees annotate.py resolves folded forms (taxes->tax, comics->comic, cookies->cookie,
    # higher->high, oldest->old, hung->hang, stole->steal) even when spaCy mis-lemmatizes them!
    aliases: dict[str, str] = {}
    if SRC_PKL.exists():
        pk = pickle.loads(SRC_PKL.read_bytes())
        for form, base in (pk.get("folded_into") or {}).items():
            f_low = str(form).lower().strip()
            b_low = str(base).lower().strip()
            if not f_low or f_low in words or b_low not in words:
                continue
            # Prefer -ie base over archaic -y base when -ies plural matches both (e.g. cookies -> cookie, not cooky)
            if f_low.endswith("ies") and f_low[:-1] in words and round(math.log(words[f_low[:-1]][2]), 3) < round(math.log(words[b_low][2]), 3):   # unshifted b, as before
                b_low = f_low[:-1]
            aliases[f_low] = b_low

    out = {
        "version": 2,
        "source": "cn-vocab-difficulty (Wang&Chen 2020 + Debiased KVL-CN + PEP + CET/NETEM + Brysbaert + BGE)",
        "default_a": DEFAULT_A,
        "model_shift": MODEL_SHIFT,
        "n_model_shifted": sum(1 for w in words if (words[w][2] and w in model_ranked)),
        "n_concepts": n_concepts,
        "n_uk_variants": n_uk,
        "n_words": len(words),
        "n_aliases": len(aliases),
        "basic_floor": basic_floor,
        "words": words,
        "aliases": aliases,
    }
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    kb = OUT_JSON.stat().st_size / 1024
    print(f"Wrote {OUT_JSON} ({kb:.1f} KB, {len(words):,} entries = {n_concepts:,} concepts + {n_uk:,} UK variants, aliases={len(aliases):,}, basic_floor={len(basic_floor):,})")


if __name__ == "__main__":
    main()
