"""Build a standalone vocabulary-size test page (one HTML file, no server needed).

    .venv/Scripts/python tools/build_vocab_test_html.py [out.html]

Test words, Chinese answers and distractors come from app/data/vocab_test_cat.json (b = ln(rank)
in the 40k-word table). The page shows the rank where the taker's P(know) is 70%.
Default output: ../vocab-test/index.html (outside the repository).

Words whose rank was never measured on Chinese learners (empirical_source == "model" in
cn-vocab-difficulty's full table) sit 2-3x further out than measured words of the same COCA
frequency, so their item difficulty is lowered by MODEL_SHIFT (0.7 in ln-rank = rank / 2).
Since the word table itself applies that shift (bank "model_shift"), the bank b is used as it is.
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "app" / "data"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "vocab-test" / "index.html"
MODEL_SHIFT = 0.7
FULL_CSV = ROOT.parent / "cn-vocab-difficulty" / "output" / "cn_word_difficulty_full.csv"

with FULL_CSV.open(encoding="utf-8") as f:
    model_ranked = {r["word"] for r in csv.DictReader(f) if r["empirical_source"] == "model"}

bank = json.loads((DATA / "vocab_test_cat.json").read_text(encoding="utf-8"))
shifted = bank.get("model_shift") == MODEL_SHIFT      # bank b already lowered for model-ranked words
items = []
for w in bank["words"]:
    m = int(w["word"] in model_ranked)
    b_rank = w["b"] + (MODEL_SHIFT * m if shifted else 0.0)     # plain ln(rank)
    if b_rank < 5.7 or len(w["distractors"]) != 3:
        continue
    items.append([w["word"], w["pos"], w["zh"], w["distractors"], round(b_rank - MODEL_SHIFT * m, 3), m])

data = f"const ITEMS = {json.dumps(items, ensure_ascii=False, separators=(',', ':'))};"
html = (ROOT / "tools" / "vocab_test_template.html").read_text(encoding="utf-8").replace("/*DATA*/", data)
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(html, encoding="utf-8")
print(f"{len(items)} test words ({sum(i[5] for i in items)} model-ranked, lowered by {MODEL_SHIFT}) -> {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")
