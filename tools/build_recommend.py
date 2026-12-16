"""Build website/recommend.json (the 推荐片源 page's list) from tools/recommend_sources.json.

For every Bilibili video it reads the public video info (cover, uploader, pages / 合集 episodes) and
writes one file the desktop program downloads from https://minigwen.online/recommend.json.

    .venv\\Scripts\\python.exe tools\\build_recommend.py            # -> website/recommend.json
    .venv\\Scripts\\python.exe tools\\build_recommend.py --out x.json

Videos that are gone (deleted / private) are left out and reported. Only the public view API is
used, one request at a time.
"""
import argparse
import datetime
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "tools" / "recommend_sources.json"
OUT = ROOT / "website" / "recommend.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AdaptiveSubs-build", "Referer": "https://www.bilibili.com/"}
HARDSUB_RE = re.compile(r"中字|双字|中英|字幕")
EXTRA_RE = re.compile(r"谢谢|蟹蟹|关注|彩蛋|预告")
MIN_EP = 180                     # shorter pages are thank-you clips, not episodes


def view(bv: str) -> dict | None:
    req = urllib.request.Request(f"https://api.bilibili.com/x/web-interface/view?bvid={bv}", headers=HEADERS)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.load(r)
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(3)
    time.sleep(0.35)
    return d.get("data") if d.get("code") == 0 else None


def cover(url: str) -> str:
    return re.sub(r"^http://", "https://", url or "")


def clean_part(part: str, show: str) -> str:
    """'「第01集」定向能武器' -> '定向能武器', '1 桑妮的优势' -> '桑妮的优势', 'S01E02' / '02' -> ''."""
    s = (part or "").strip()
    m = re.search(r"S\d+E(\d+).*?part_(\d+)", s, flags=re.I)     # 'Modern.Family.S01E01.1080p…-part_00'
    if m:
        return f"第 {int(m.group(1))} 集 · 第 {int(m.group(2)) + 1} 段"
    if show:
        s = s.replace(show, "")
    s = re.sub(r"^[「【\[(（]?\s*(第\s*\d+\s*[集话]|S\d+\s*E\d+(\.\d+)?|EP?\s*\d+|\d+)\s*[」】\])）]?\s*[.、:：\-—]?\s*", "", s, flags=re.I)
    s = s.strip(" -—·")
    return "" if not s or re.fullmatch(r"[\d.\s]+", s) or len(s) > 40 else s


def episodes(item: dict, v: dict) -> list[dict]:
    bv = v["bvid"]
    if item.get("season_eps") and v.get("ugc_season"):
        eps = [e for sec in v["ugc_season"].get("sections") or [] for e in sec.get("episodes") or []]
        out = []
        for e in eps:
            m = re.search(r"(\d{2})\.?(\d{2})$", e.get("title") or "")
            name = f"第 {int(m.group(1))} 集 · 第 {int(m.group(2))} 段" if m else (e.get("title") or "")
            out.append({"title": name, "url": f"https://www.bilibili.com/video/{e['bvid']}/",
                        "dur": int((e.get("arc") or {}).get("duration") or 0)})
        return [{"n": i + 1, **e} for i, e in enumerate(out)]
    pages = [p for p in v.get("pages") or [] if p.get("duration", 0) >= MIN_EP and not EXTRA_RE.search(p.get("part") or "")]
    multi = len(v.get("pages") or []) > 1
    if item["row"] == "movie":                                     # the film itself: the given page, else the longest
        pages = [p for p in pages if p["page"] == item["page"]] if item.get("page") else sorted(pages, key=lambda p: -p["duration"])[:1]
    out = []
    for i, p in enumerate(pages):
        url = f"https://www.bilibili.com/video/{bv}/" + (f"?p={p['page']}" if multi else "")
        name = "正片" if item["row"] == "movie" else clean_part(p.get("part"), item.get("zh") or "")
        if name and name == v.get("title"):
            name = ""
        out.append({"n": i + 1, "title": name, "url": url, "dur": int(p["duration"])})
    return out


def entry(item: dict, v: dict) -> dict:
    eps = episodes(item, v)
    title = v.get("title") or ""
    hardsub = item["hardsub"] if "hardsub" in item else bool(HARDSUB_RE.search(title))
    return {
        "id": v["bvid"], "row": item["row"], "zh": item.get("zh") or title, "en": item.get("en") or "",
        "season": item.get("season") or "", "year": item.get("year"), "desc": item.get("desc") or "",
        "featured": bool(item.get("featured")), "hardsub": hardsub,
        "cover": cover(v.get("pic")), "owner": (v.get("owner") or {}).get("name") or "", "orig_title": title,
        "page": f"https://www.bilibili.com/video/{v['bvid']}/", "views": (v.get("stat") or {}).get("view") or 0,
        "dur": sum(e["dur"] for e in eps), "eps": eps,
    }


def ted_entry(v: dict) -> dict:
    title = v.get("title") or ""
    zh = re.sub(r"\s*【[^】]*】\s*", " ", title).strip()
    zh = re.sub(r"^TED经典[：:]\s*", "", zh)
    kind = "TED-Ed 动画" if "TED-Ed" in title else "TED 演讲"
    return {
        "id": v["bvid"], "row": "ted", "zh": zh or title, "en": "", "season": kind, "year": None,
        "desc": (v.get("desc") or "").strip().splitlines()[0][:120] if (v.get("desc") or "").strip() else "",
        "featured": False, "hardsub": bool(HARDSUB_RE.search(title)),
        "cover": cover(v.get("pic")), "owner": (v.get("owner") or {}).get("name") or "", "orig_title": title,
        "page": f"https://www.bilibili.com/video/{v['bvid']}/", "views": (v.get("stat") or {}).get("view") or 0,
        "dur": int(v.get("duration") or 0),
        "eps": [{"n": 1, "title": "", "url": f"https://www.bilibili.com/video/{v['bvid']}/", "dur": int(v.get("duration") or 0)}],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    src = json.loads(SRC.read_text(encoding="utf-8"))
    items, gone = [], []
    for it in src["items"]:
        v = view(it["bv"])
        if not v:
            gone.append(f"{it['bv']} {it.get('zh')}")
            continue
        e = entry(it, v)
        if not e["eps"]:
            gone.append(f"{it['bv']} {it.get('zh')}（没有正片）")
            continue
        items.append(e)
        print(f"  {e['zh']:<12} {len(e['eps']):>3} 集  {round(e['dur'] / 60):>4} 分钟  硬字幕={'是' if e['hardsub'] else '否'}")
    for bv in src.get("ted") or []:
        v = view(bv)
        if not v:
            gone.append(f"{bv} (TED)")
            continue
        items.append(ted_entry(v))
    print(f"  TED {sum(1 for i in items if i['row'] == 'ted')} 个")
    rows = [{**r, "items": [i["id"] for i in items if i["row"] == r["id"]]} for r in src["rows"]]
    out = {"version": 1, "updated": datetime.date.today().isoformat(), "rows": [r for r in rows if r["items"]],
           "items": {i["id"]: i for i in items}}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {args.out}: {len(items)} items, {Path(args.out).stat().st_size // 1024} KB")
    if gone:
        print("left out (gone / no episodes):\n  " + "\n  ".join(gone))


if __name__ == "__main__":
    main()
