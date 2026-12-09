"""视频回顾 / 我的单词本 / 我的短语录: watch history, per-video review lists, and a notebook with spaced review.

Files in the program's home folder (next to profile.json):
  history.json   [{vid, title, url, ts, looked: [mark keys]}], newest first, at most MAX_HISTORY
  notebook.json  {"version": 1, "imported": bool, "items": {mark key: entry}}

An entry (one word / phrase / special sense, keyed like the profile marks: "mock", "phrase:give up",
"sense:address:应对"):
  kind word|phrase|sense, term (as written in the first sentence), zh (meaning in that sentence),
  pos / dict / lists (local dictionary, words only), b / a (difficulty), added (unix time),
  sources [{vid, title, t, en, zh, mean, s, e}] (at most MAX_SOURCES), status learning|mastered,
  step (index into INTERVALS), due (YYYY-MM-DD), reviews, lapses, last (unix time), mastered_at.

A learning entry is the same thing as a 不认识 mark (always glossed while watching): adding one marks the
key unknown, removing it clears the mark, and a 不认识 / 认识 / 恢复 mark made elsewhere adds / masters /
removes it (on_mark). Mastering marks it 认识, so it is no longer glossed.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

import profile_store as PS

INTERVALS = [1, 3, 7, 15, 30]        # days until the next review at each step; passing the last one = mastered
MAX_SOURCES = 5
MAX_HISTORY = 200
MAX_LOOKED = 300
REVIEW_KINDS = ("word", "phrase", "sense")
POS_RE = re.compile(r"^\s*((?:[a-z]+\.)(?:\s*&\s*[a-z]+\.)?)")


def mark_key(n: dict) -> str:
    """Same as markKey() in the extension and the player."""
    k = n.get("kind")
    if k == "word":
        return str(n.get("key") or "")
    if k == "sense":
        return f"sense:{n.get('key')}:{n['sense']}" if n.get("sense") else f"sense:{n.get('key')}"
    return f"{k}:{n.get('key')}"


def kind_of_key(key: str) -> str:
    return "sense" if key.startswith("sense:") else "phrase" if key.startswith("phrase:") else \
        "proper" if key.startswith("proper:") else "word"


def book_of(kind: str) -> str:
    return "phrase" if kind == "phrase" else "word"


def today() -> _dt.date:
    return _dt.date.today()


def day_str(d: _dt.date) -> str:
    return d.isoformat()


def _sig(x: float) -> float:
    return PS._sig(x)


def prob_unknown(n: dict, irt: dict) -> float:
    """Same as probUnknown() in the extension: P(not known while watching) for a note."""
    import math
    b = float(n["b"]) if n.get("b") is not None else math.log(max(100.0, float(n.get("lv") or 5000)))
    a = float(n["a"]) if n.get("a") is not None else (2.0 if n.get("kind") == "word" else 1.8)
    th = float(irt.get("theta") or 8.4)
    th_p = float(irt.get("theta_phr") or (th - 1.0))
    delta = float(irt["delta"]) if irt.get("delta") is not None else PS.DEFAULT_DELTA
    eff = (th_p if n.get("kind") == "phrase" else th) - delta
    return 1.0 - _sig(a * (eff - b))


def _dict_info(kind: str, key: str) -> dict:
    """pos / dictionary meanings / exam lists from the local dictionary (words and special senses)."""
    if kind not in ("word", "sense"):
        return {}
    lemma = key.split(":")[1] if kind == "sense" else key
    d = PS.define(lemma)
    if not d:
        return {}
    # the part of speech only when the dictionary gives one ("mock" is n. and a.: which one here isn't known)
    tags = set(re.findall(r"(?:^|\s)((?:n|v|vt|vi|a|adj|ad|adv|prep|conj|pron|num|int|art|aux)\.)", d["zh"]))
    m = POS_RE.match(d["zh"])
    return {"pos": m.group(1) if m and len(tags) <= 1 else "", "dict": d["zh"], "lists": d.get("lists") or []}


class Learn:
    def __init__(self, home: Path, profile: "PS.Store", find_result: Callable[[str], Path | None],
                 list_results: Callable[[], list[Path]], refresh: Callable[[dict], dict] | None = None):
        self.home = Path(home)
        self.profile = profile
        self.find_result = find_result
        self.list_results = list_results
        self.refresh = refresh or (lambda d: d)
        self.hist_path = self.home / "history.json"
        self.nb_path = self.home / "notebook.json"
        self.lock = threading.RLock()

    # ------------------------------------------------------------ storage --
    @staticmethod
    def _read(path: Path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

    @staticmethod
    def _write(path: Path, obj) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)

    def _load_result(self, vid: str, cache: dict | None = None) -> dict | None:
        if cache is not None and vid in cache:
            return cache[vid]
        f = self.find_result(vid)
        data = self._read(f, None) if f else None
        if not (isinstance(data, dict) and isinstance(data.get("cues"), list)):
            data = None
        else:
            data = self.refresh(data)
        if cache is not None:
            cache[vid] = data
        return data

    # ------------------------------------------------------------ history --
    def _history(self) -> list:
        h = self._read(self.hist_path, None)
        if isinstance(h, list):
            return h
        # first run: every video annotated before, newest first by when its result was written
        seeds = []
        for f in self.list_results():
            d = self._read(f, None)
            if not (isinstance(d, dict) and isinstance(d.get("cues"), list)):
                continue
            seeds.append({"vid": f.stem, "title": str((d.get("video") or {}).get("title") or f.stem)[:200],
                          "url": "", "ts": int(f.stat().st_mtime), "looked": []})
        seeds.sort(key=lambda e: -e["ts"])
        seeds = seeds[:MAX_HISTORY]
        self._write(self.hist_path, seeds)
        return seeds

    def touch(self, vid: str, title: str = "", url: str = "", looked=()) -> None:
        """A video was opened / watched: move it to the top of the history (keys looked up there are kept)."""
        vid = str(vid or "")[:80]
        if not vid:
            return
        with self.lock:
            h = self._history()
            old = next((e for e in h if e.get("vid") == vid), None)
            e = old or {"vid": vid, "title": "", "url": "", "ts": 0, "looked": []}
            if title:
                e["title"] = str(title)[:200]
            if url:
                e["url"] = str(url)[:300]
            if not e.get("title"):
                d = self._load_result(vid)
                e["title"] = str(((d or {}).get("video") or {}).get("title") or vid)[:200]
            seen = list(e.get("looked") or [])
            for k in looked:
                k = str(k or "").lower().strip()
                if PS.KEY_RE.fullmatch(k) and k not in seen:
                    seen.append(k)
            e["looked"] = seen[-MAX_LOOKED:]
            e["ts"] = int(time.time())
            h = [e] + [x for x in h if x.get("vid") != vid]
            self._write(self.hist_path, h[:MAX_HISTORY])

    def history(self) -> list:
        with self.lock:
            h = self._history()
        return [{"vid": e["vid"], "title": e.get("title") or e["vid"], "ts": e.get("ts", 0),
                 "src": "local" if e["vid"].startswith("local_") else "bili" if e["vid"].startswith("bili_") else "youtube",
                 "done": self.find_result(e["vid"]) is not None, "looked": len(e.get("looked") or [])} for e in h]

    def forget(self, vid: str) -> None:
        with self.lock:
            h = [x for x in self._history() if x.get("vid") != vid]
            self._write(self.hist_path, h)

    def history_entry(self, vid: str) -> dict | None:
        with self.lock:
            return next((e for e in self._history() if e.get("vid") == vid), None)

    # ------------------------------------------------------- video review --
    def video(self, vid: str) -> dict:
        """Every word / phrase / special sense annotated in a video, with how likely the viewer doesn't know it."""
        data = self._load_result(vid)
        if not data:
            return {"error": "这条视频还没生成注释"}
        irt = self.profile.payload().get("irt") or {}
        p = self.profile.load()
        known, unknown = set(p.get("known") or []), set(p.get("unknown") or [])
        entry = self.history_entry(vid) or {}
        looked = set(entry.get("looked") or [])
        with self.lock:
            nb = self._notebook()["items"]
        items: dict[str, dict] = {}
        for ci, c in enumerate(data["cues"]):
            text = c.get("text") or ""
            if not text:
                continue
            for n in c.get("notes") or []:
                if n.get("kind") not in REVIEW_KINDS or not n.get("key"):
                    continue
                key = mark_key(n)
                it = items.get(key)
                if it is None:
                    s, e = int(n.get("s", 0)), int(n.get("e", 0))
                    it = items[key] = {
                        "key": key, "kind": n["kind"], "term": text[s:e] or str(n["key"]), "zh": n.get("zh") or "",
                        "b": n.get("b"), "a": n.get("a"), "p": round(prob_unknown(n, irt), 3), "count": 0, "first": ci, "occ": [],
                        **_dict_info(n["kind"], key)}
                it["count"] += 1
                if len(it["occ"]) < MAX_SOURCES:
                    it["occ"].append({"ci": ci, "t": c.get("s", 0), "en": text, "zh": c.get("zh") or "",
                                      "s": n.get("s", 0), "e": n.get("e", 0), "mean": n.get("zh") or ""})
        for key, it in items.items():
            it["looked"] = key in looked
            it["mark"] = "known" if key in known else "unknown" if key in unknown else ""
            nbe = nb.get(key)
            it["book"] = nbe["status"] if nbe else ""
        v = data.get("video") or {}
        return {"vid": vid, "title": v.get("title") or entry.get("title") or vid, "duration": v.get("duration") or 0,
                "items": sorted(items.values(), key=lambda x: x["first"]), "looked": sorted(looked)}

    # ----------------------------------------------------------- notebook --
    def _notebook(self) -> dict:
        nb = self._read(self.nb_path, None)
        if isinstance(nb, dict) and isinstance(nb.get("items"), dict):
            return nb
        nb = {"version": 1, "imported": False, "items": {}}
        self._import_marks(nb)
        self._write(self.nb_path, nb)
        return nb

    def _save_nb(self, nb: dict) -> None:
        self._write(self.nb_path, nb)

    def _source(self, vid: str, data: dict, key: str, ci: int | None, t: float | None) -> tuple[dict, dict] | None:
        """(source, note) for key in this video: at line ci (or the line at time t), else its first line."""
        cues = data["cues"]
        if ci is None and t is not None:
            best = None
            for i, c in enumerate(cues):
                if any(mark_key(n) == key for n in c.get("notes") or []):
                    if best is None or abs(c.get("s", 0) - t) < abs(cues[best].get("s", 0) - t):
                        best = i
            ci = best
        order = ([ci] if isinstance(ci, int) and 0 <= ci < len(cues) else []) + list(range(len(cues)))
        for i in order:
            c = cues[i]
            for n in c.get("notes") or []:
                if mark_key(n) == key and c.get("text"):
                    title = str((data.get("video") or {}).get("title") or vid)[:200]
                    return ({"vid": vid, "title": title, "t": c.get("s", 0), "en": c["text"], "zh": c.get("zh") or "",
                             "s": n.get("s", 0), "e": n.get("e", 0), "mean": n.get("zh") or ""}, n)
        return None

    @staticmethod
    def _plain_source(vid: str, data: dict, r: dict, t: float | None) -> dict:
        en = r["en"].strip()[:400]
        term = str(r.get("term") or r.get("key") or "")
        i = en.lower().find(term.lower()) if term else -1
        cue = next((c for c in data["cues"] if c.get("text") == en), None)
        return {"vid": vid, "title": str((data.get("video") or {}).get("title") or vid)[:200],
                "t": float(t if t is not None else (cue or {}).get("s", 0)), "en": en, "zh": (cue or {}).get("zh") or "",
                "s": max(0, i), "e": i + len(term) if i >= 0 else 0, "mean": str(r.get("zh") or "")[:40]}

    def _new_entry(self, key: str, note: dict | None, src: dict | None, zh: str = "") -> dict:
        kind = kind_of_key(key)
        term = src["en"][src["s"]:src["e"]] if src else ""
        if not term:
            term = key.split(":")[1] if ":" in key else key
        info = _dict_info(kind, key)
        return {"key": key, "kind": kind, "term": term,
                "zh": (note or {}).get("zh") or zh or (PS.first_sense(info["dict"]) if info.get("dict") else ""),
                **info,
                "b": (note or {}).get("b"), "a": (note or {}).get("a"), "added": int(time.time()),
                "sources": [src] if src else [], "status": "learning", "step": 0,
                "due": day_str(today() + _dt.timedelta(days=INTERVALS[0])), "reviews": 0, "lapses": 0, "last": 0}

    @staticmethod
    def _add_source(e: dict, src: dict | None) -> None:
        if not src:
            return
        if any(s["vid"] == src["vid"] and abs(s["t"] - src["t"]) < 0.5 for s in e["sources"]):
            return
        if len(e["sources"]) < MAX_SOURCES:
            e["sources"].append(src)
        if not e.get("zh"):
            e["zh"] = src.get("mean") or ""

    @staticmethod
    def _relearn(e: dict) -> None:
        e.update(status="learning", step=0, due=day_str(today() + _dt.timedelta(days=INTERVALS[0])))
        e.pop("mastered_at", None)

    def add(self, reqs: list, from_mark: bool = False) -> dict:
        """Add [{vid, key, ci?, t?, zh?}] to the notebook (each marked 不认识 unless the mark made the request)."""
        added, marked = [], []
        cache: dict = {}
        with self.lock:
            nb = self._notebook()
            items = nb["items"]
            for r in reqs[:500]:
                if not isinstance(r, dict):
                    continue
                key = str(r.get("key") or "").lower().strip()
                if not PS.KEY_RE.fullmatch(key) or kind_of_key(key) == "proper":
                    continue
                vid = str(r.get("vid") or "")[:80]
                data = self._load_result(vid, cache) if vid else None
                ci = r.get("ci") if isinstance(r.get("ci"), int) else None
                t = float(r["t"]) if isinstance(r.get("t"), (int, float)) else None
                got = self._source(vid, data, key, ci, t) if data else None
                src, note = got if got else (None, None)
                if src is None and data and isinstance(r.get("en"), str) and r["en"].strip():
                    src = self._plain_source(vid, data, r, t)     # a word met without a gloss: the sentence given
                e = items.get(key)
                if e is None:
                    e = items[key] = self._new_entry(key, note, src, zh=str(r.get("zh") or "")[:40])
                    added.append(key)
                else:
                    if e["status"] == "mastered":
                        self._relearn(e)
                        added.append(key)
                    self._add_source(e, src)
                if not from_mark:
                    marked.append((key, e))
            self._save_nb(nb)
        for key, e in marked:      # outside the lock: the profile store has its own
            meta = {"kind": e["kind"], "shown": True, "review": True, **({"b": e["b"], "a": e["a"]} if e.get("b") is not None else {})}
            self.profile.mark(key, "unknown", meta=meta)
        return {"added": added}

    def remove(self, key: str) -> None:
        with self.lock:
            nb = self._notebook()
            e = nb["items"].pop(key, None)
            self._save_nb(nb)
        if e and e["status"] == "learning" and key in set(self.profile.load().get("unknown") or []):
            self.profile.mark(key, "clear")

    def master(self, key: str, by_mark: bool = False) -> None:
        with self.lock:
            nb = self._notebook()
            e = nb["items"].get(key)
            if not e:
                return
            e.update(status="mastered", mastered_at=int(time.time()))
            self._save_nb(nb)
        if not by_mark:
            meta = {"kind": e["kind"], "shown": True, "review": True, **({"b": e["b"], "a": e["a"]} if e.get("b") is not None else {})}
            self.profile.mark(key, "known", meta=meta)

    def unmaster(self, key: str) -> None:
        with self.lock:
            nb = self._notebook()
            e = nb["items"].get(key)
            if not e:
                return
            self._relearn(e)
            self._save_nb(nb)
        self.profile.mark(key, "unknown")

    def review(self, key: str, grade: str) -> dict | None:
        """Flash-card answer: ok (next step; past the last = mastered), fuzzy (same interval), again (back to 1 day)."""
        if grade not in ("ok", "fuzzy", "again"):
            return None
        with self.lock:
            nb = self._notebook()
            e = nb["items"].get(key)
            if not e or e["status"] != "learning":
                return None
            e["reviews"] = e.get("reviews", 0) + 1
            e["last"] = int(time.time())
            done = False
            if grade == "ok":
                if e["step"] >= len(INTERVALS) - 1:
                    done = True
                else:
                    e["step"] += 1
            elif grade == "again":
                e["step"] = 0
                e["lapses"] = e.get("lapses", 0) + 1
            e["due"] = day_str(today() + _dt.timedelta(days=INTERVALS[e["step"]]))
            self._save_nb(nb)
        if done:
            self.master(key)
        return self.entry(key)

    def entry(self, key: str) -> dict | None:
        with self.lock:
            return self._notebook()["items"].get(key)

    def notebook(self) -> dict:
        with self.lock:
            items = list(self._notebook()["items"].values())
        return {"items": sorted(items, key=lambda e: -e.get("added", 0)), "today": day_str(today()),
                "intervals": INTERVALS, **self._counts(items)}

    @staticmethod
    def _counts(items: list) -> dict:
        t = day_str(today())
        learning = [e for e in items if e["status"] == "learning"]
        return {"due": sum(1 for e in learning if e["due"] <= t),
                "words": sum(1 for e in learning if book_of(e["kind"]) == "word"),
                "phrases": sum(1 for e in learning if book_of(e["kind"]) == "phrase"),
                "mastered": len(items) - len(learning)}

    def summary(self) -> dict:
        with self.lock:
            return self._counts(list(self._notebook()["items"].values()))

    def learning_keys(self) -> list[str]:
        with self.lock:
            return [k for k, e in self._notebook()["items"].items() if e["status"] == "learning"]

    # ------------------------------------------------- marks made elsewhere --
    def on_mark(self, key: str, state: str, body: dict) -> None:
        """A 认识 / 不认识 / 恢复 mark from the extension, the player or the profile page."""
        key = str(key or "").lower().strip()
        vid = str(body.get("vid") or "")[:80]
        if vid:
            self.touch(vid, looked=[key])
        if kind_of_key(key) == "proper":
            return
        e = self.entry(key)
        if state == "unknown":
            self.add([{"vid": vid, "key": key, "ci": body.get("ci"), "t": body.get("t"), "zh": body.get("zh")}], from_mark=True)
        elif state == "clear" and e and e["status"] == "learning":
            with self.lock:
                nb = self._notebook()
                nb["items"].pop(key, None)
                self._save_nb(nb)
        elif state == "known" and e and e["status"] == "learning":
            self.master(key, by_mark=True)

    # -------------------------------------------- first run: existing marks --
    def _import_marks(self, nb: dict) -> None:
        """The 不认识 marks made before the notebook existed become entries, with sentences from watched videos."""
        keys = [k for k in (self.profile.load().get("unknown") or []) if kind_of_key(k) != "proper"]
        nb["imported"] = True
        if not keys:
            return
        want = set(keys)
        found: dict[str, list] = {}
        notes: dict[str, dict] = {}
        files = self.list_results()
        files.sort(key=lambda f: -f.stat().st_mtime)
        for f in files:
            data = self._read(f, None)
            if not (isinstance(data, dict) and isinstance(data.get("cues"), list)):
                continue
            data = self.refresh(data)
            title = str((data.get("video") or {}).get("title") or f.stem)[:200]
            for c in data["cues"]:
                if not c.get("text"):
                    continue
                for n in c.get("notes") or []:
                    k = mark_key(n)
                    if k in want and len(found.setdefault(k, [])) < MAX_SOURCES:
                        if any(s["vid"] == f.stem for s in found[k]):
                            continue        # one sentence per video is enough here
                        found[k].append({"vid": f.stem, "title": title, "t": c.get("s", 0), "en": c["text"],
                                         "zh": c.get("zh") or "", "s": n.get("s", 0), "e": n.get("e", 0),
                                         "mean": n.get("zh") or ""})
                        notes.setdefault(k, n)
        temp = self.profile.load().get("temp_unknown") or {}
        for k in keys:
            srcs = found.get(k) or []
            e = self._new_entry(k, notes.get(k), srcs[0] if srcs else None, zh=(temp.get(k) or {}).get("zh", ""))
            for s in srcs[1:]:
                self._add_source(e, s)
            nb["items"][k] = e
