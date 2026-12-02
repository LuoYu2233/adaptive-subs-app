"""Merge and validate the 8 word shards + 1 phrase shard into app/data/vocab_test_cat.json.

Run after all shards in tools/raw_data/cat_shards/ (out_0..out_7.json, out_phrases.json) exist:
    .venv/Scripts/python tools/merge_cat_bank.py
"""
from __future__ import annotations

import collections
import json
import math
import random
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
SHARDS = ROOT / "tools" / "raw_data" / "cat_shards"
WD_FILE = ROOT / "app" / "data" / "word_difficulty.json"
OUT_FILE = ROOT / "app" / "data" / "vocab_test_cat.json"

BAD_OPT_RE = re.compile(r"[/／;；,，、|()（）]")
GRADE_B = {1: 6.8, 2: 7.7, 3: 8.6, 4: 9.5, 5: 10.4}
EXPECTED_GRADES = {1: 20, 2: 25, 3: 25, 4: 20, 5: 10}


def clean_opt(s: str) -> str:
    return str(s or "").strip()


def main():
    wd = json.loads(WD_FILE.read_text(encoding="utf-8"))["words"]
    errors: list[str] = []

    words = []
    seen_words = set()
    bin_counts = collections.Counter()

    for s in range(8):
        p = SHARDS / f"out_{s}.json"
        if not p.exists():
            sys.exit(f"Missing {p}")
        items = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            sys.exit(f"{p} is not a JSON list")
        for idx, it in enumerate(items):
            w = str(it.get("word", "")).strip().lower()
            pos = str(it.get("pos", "")).strip().lower()
            ex = str(it.get("example", "")).strip()
            zh = clean_opt(it.get("zh", ""))
            ds = [clean_opt(d) for d in (it.get("distractors") or [])]
            bi = it.get("bin")

            if not w or w not in wd:
                errors.append(f"shard {s}[{idx}] {w!r}: not in word_difficulty.json")
                continue
            if w in seen_words:
                errors.append(f"shard {s}[{idx}] {w!r}: duplicate word")
                continue
            seen_words.add(w)
            if pos not in ("n", "v", "adj", "adv"):
                errors.append(f"shard {s}[{idx}] {w}: bad pos {pos!r}")
            if not re.search(rf"\b{re.escape(w)}(s|es|ed|ing|d)?\b", ex, re.IGNORECASE):
                errors.append(f"shard {s}[{idx}] {w}: not found in example {ex!r}")
            if not zh or BAD_OPT_RE.search(zh) or len(zh) > 8:
                errors.append(f"shard {s}[{idx}] {w}: bad zh {zh!r}")
            if len(ds) != 3 or len(set(ds)) != 3 or zh in ds or any(not d or BAD_OPT_RE.search(d) or len(d) > 8 for d in ds):
                errors.append(f"shard {s}[{idx}] {w}: bad distractors {ds!r} (zh={zh!r})")

            b_exact = float(wd[w][0])
            a_val = float(it.get("a", 2.0))
            bin_counts[bi] += 1
            words.append({
                "word": w, "pos": pos, "example": ex, "zh": zh,
                "distractors": ds, "b": round(b_exact, 3), "a": round(a_val, 2),
            })

    # Phrases
    pp = SHARDS / "out_phrases.json"
    if not pp.exists():
        sys.exit(f"Missing {pp}")
    raw_phrases = json.loads(pp.read_text(encoding="utf-8"))
    phrases = []
    seen_phrases = set()
    grade_counts = collections.Counter()

    for idx, it in enumerate(raw_phrases):
        ph = re.sub(r"\s+", " ", str(it.get("phrase", "")).strip().lower())
        kind = str(it.get("kind", "idiom")).strip().lower()
        grade = int(it.get("grade", 0))
        ex = str(it.get("example", "")).strip()
        zh = clean_opt(it.get("zh", ""))
        ds = [clean_opt(d) for d in (it.get("distractors") or [])]

        if not ph or ph in seen_phrases:
            errors.append(f"phrase[{idx}] {ph!r}: empty or duplicate")
            continue
        seen_phrases.add(ph)
        if kind not in ("phrasal_verb", "idiom", "fixed_expr"):
            errors.append(f"phrase[{idx}] {ph}: bad kind {kind!r}")
        if grade not in GRADE_B:
            errors.append(f"phrase[{idx}] {ph}: bad grade {grade}")
        if not zh or BAD_OPT_RE.search(zh) or len(zh) > 10:
            errors.append(f"phrase[{idx}] {ph}: bad zh {zh!r}")
        if len(ds) != 3 or len(set(ds)) != 3 or zh in ds or any(not d or BAD_OPT_RE.search(d) or len(d) > 10 for d in ds):
            errors.append(f"phrase[{idx}] {ph}: bad distractors {ds!r} (zh={zh!r})")

        grade_counts[grade] += 1
        phrases.append({
            "phrase": ph, "kind": kind, "grade": grade, "example": ex, "zh": zh,
            "distractors": ds, "b": GRADE_B.get(grade, 8.4), "a": 1.8,
        })

    print(f"Words loaded: {len(words)}  (bins: {dict(sorted(bin_counts.items()))})")
    print(f"Phrases loaded: {len(phrases)}  (grades: {dict(sorted(grade_counts.items()))})")
    print(f"Validation errors: {len(errors)}")
    for e in errors[:30]:
        print("  ERROR:", e)
    if errors:
        sys.exit(1)

    words.sort(key=lambda x: (x["b"], x["word"]))
    for i, it in enumerate(words, 1):
        it["id"] = f"w{i:03d}"

    phrases.sort(key=lambda x: (x["grade"], x["phrase"]))
    for i, it in enumerate(phrases, 1):
        it["id"] = f"p{i:03d}"

    out = {
        "version": 2,
        "guessing_c": 0.18,
        "phrase_prior_offset": -1.0,
        "phrase_grade_b": {str(k): v for k, v in GRADE_B.items()},
        "word_count": len(words),
        "phrase_count": len(phrases),
        "b_range": [words[0]["b"], words[-1]["b"]],
        "words": words,
        "phrases": phrases,
    }
    OUT_FILE.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\nWrote {OUT_FILE} ({OUT_FILE.stat().st_size / 1024:.1f} KB)")

    # Print spot-check samples across difficulty tiers
    rng = random.Random(7)
    print("\n=== Word Samples (by difficulty tier) ===")
    for lo, hi in [(300, 600), (1000, 1500), (3000, 4500), (8000, 11000), (18000, 25000)]:
        sub = [x for x in words if lo <= math.exp(x["b"]) <= hi]
        picks = rng.sample(sub, min(3, len(sub)))
        print(f"  [rank ~{lo:,}-{hi:,}]")
        for x in picks:
            print(f"    {x['word']:15s} ({x['pos']}, ~{round(math.exp(x['b'])):>5,}) | {x['example']} -> {x['zh']} / {x['distractors']}")

    print("\n=== Phrase Samples (by grade 1..5) ===")
    for g in range(1, 6):
        sub = [x for x in phrases if x["grade"] == g]
        picks = rng.sample(sub, min(2, len(sub)))
        print(f"  [grade {g}, b={GRADE_B[g]}]")
        for x in picks:
            print(f"    {x['phrase']:20s} ({x['kind']}) | {x['example']} -> {x['zh']} / {x['distractors']}")


if __name__ == "__main__":
    main()
