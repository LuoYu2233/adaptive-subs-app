"""Local videos and video downloads.

Local videos: a file picked in Windows' own Open dialog (or a finished download) is registered under an
id ("local_" + hash of its path and size). The player page plays it from /media/<id> (HTTP range requests,
so seeking works), and its subtitles come from a subtitle file next to it (video.en.srt, video.srt, .vtt)
or, without one, from speech recognition of the file itself — no download, so it starts at once.

Downloads: a Bilibili or YouTube link is downloaded with yt-dlp's metadata and our own parallel range
requests (Bilibili's CDN throttles each connection after its first few MB), video and audio separately,
then joined into one MP4 with PyAV (no ffmpeg program needed, no re-encoding). YouTube's English
subtitles, when there are any, are saved next to the video as .en.srt, so it needs no speech recognition.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import traceback
import uuid
from pathlib import Path

VIDEO_EXTS = (".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".flv", ".ts", ".wmv", ".mpg", ".mpeg", ".3gp")
# what Chrome / Edge can usually play; the rest is offered anyway (the page explains if it fails)
PLAYABLE_CODECS = {"h264", "vp8", "vp9", "av1", "hevc"}
LOCAL_ID_RE = re.compile(r"local_[0-9a-f]{16}")

STATE = {"dir": None}            # set by init(): folder for the registry and results
REG_LOCK = threading.Lock()


def init(data_dir: Path):
    STATE["dir"] = data_dir
    data_dir.mkdir(parents=True, exist_ok=True)


def _reg_path() -> Path:
    return STATE["dir"] / "_videos.json"


def _load() -> dict:
    try:
        reg = json.loads(_reg_path().read_text(encoding="utf-8"))
        return reg if isinstance(reg, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(reg: dict):
    tmp = _reg_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, _reg_path())


def _vid_for(p: Path, size: int) -> str:
    return "local_" + hashlib.sha1(f"{str(p).lower()}|{size}".encode("utf-8")).hexdigest()[:16]


def register(path: str | Path, title: str | None = None, **extra) -> dict:
    """Add a video file to the list of local videos; returns its entry (with "id")."""
    p = Path(path).resolve()
    st = p.stat()
    vid = _vid_for(p, st.st_size)
    with REG_LOCK:
        reg = _load()
        entry = reg.get(vid) or {}
        entry.update(id=vid, path=str(p), title=title or entry.get("title") or p.stem, size=st.st_size, added=time.time(), **extra)
        reg[vid] = entry
        reg["_last_dir"] = str(p.parent)
        _save(reg)
    return entry


def get(vid: str) -> dict | None:
    if not LOCAL_ID_RE.fullmatch(vid or ""):
        return None
    with REG_LOCK:
        entry = _load().get(vid)
    if not entry or not Path(entry["path"]).is_file():
        return None
    return entry


def list_videos() -> list[dict]:
    """Registered local videos whose files still exist, newest first."""
    with REG_LOCK:
        reg = _load()
    items = [e for k, e in reg.items() if LOCAL_ID_RE.fullmatch(k) and isinstance(e, dict) and Path(e.get("path", "")).is_file()]
    items.sort(key=lambda e: -float(e.get("added") or 0))
    return items


def last_dir() -> str | None:
    with REG_LOCK:
        d = _load().get("_last_dir")
    return d if d and Path(d).is_dir() else None


def probe(path: str) -> dict:
    """Duration and codecs (for the page: warn early when the browser probably can't play it)."""
    out = {"duration": 0.0, "vcodec": "", "acodec": "", "has_audio": False}
    try:
        import av
        with av.open(path) as c:
            if c.duration:
                out["duration"] = c.duration / 1_000_000
            v = next((s for s in c.streams if s.type == "video"), None)
            a = next((s for s in c.streams if s.type == "audio"), None)
            out["vcodec"] = v.codec_context.name if v else ""
            out["acodec"] = a.codec_context.name if a else ""
            out["has_audio"] = a is not None
    except Exception as e:
        out["error"] = str(e)[:120]
    ext = Path(path).suffix.lower()
    out["playable"] = (ext in (".mp4", ".m4v", ".mkv", ".webm", ".mov") and
                       (not out["vcodec"] or out["vcodec"] in PLAYABLE_CODECS))
    return out


MEDIA_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm",
               ".mkv": "video/webm",           # Chrome plays Matroska when it is labelled WebM (its subset)
               ".ogv": "video/ogg", ".ts": "video/mp2t"}


def media_type(path: str) -> str:
    return MEDIA_TYPES.get(Path(path).suffix.lower(), "application/octet-stream")


# ---------------------------------------------------------- Open dialog ---

DIALOG_LOCK = threading.Lock()


def pick_file(initial_dir: str | None = None) -> str | None:
    """Windows' own Open dialog (comdlg32 via ctypes: no extra packages). Blocks until the viewer picks
    a file (-> its path) or cancels (-> None). Shown in front of the window the viewer clicked in."""
    import ctypes
    from ctypes import wintypes

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND), ("hInstance", wintypes.HINSTANCE),
                    ("lpstrFilter", wintypes.LPCWSTR), ("lpstrCustomFilter", wintypes.LPWSTR),
                    ("nMaxCustFilter", wintypes.DWORD), ("nFilterIndex", wintypes.DWORD),
                    ("lpstrFile", wintypes.LPWSTR), ("nMaxFile", wintypes.DWORD),
                    ("lpstrFileTitle", wintypes.LPWSTR), ("nMaxFileTitle", wintypes.DWORD),
                    ("lpstrInitialDir", wintypes.LPCWSTR), ("lpstrTitle", wintypes.LPCWSTR),
                    ("Flags", wintypes.DWORD), ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
                    ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM), ("lpfnHook", ctypes.c_void_p),
                    ("lpTemplateName", wintypes.LPCWSTR), ("pvReserved", ctypes.c_void_p),
                    ("dwReserved", wintypes.DWORD), ("FlagsEx", wintypes.DWORD)]

    pattern = ";".join(f"*{e}" for e in VIDEO_EXTS)
    filt = ctypes.create_unicode_buffer(f"视频文件\0{pattern}\0所有文件\0*.*\0\0")
    buf = ctypes.create_unicode_buffer(32768)
    title = ctypes.create_unicode_buffer("选择要看的英语视频")
    init = ctypes.create_unicode_buffer(initial_dir or "")
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = ctypes.windll.user32.GetForegroundWindow()
    ofn.lpstrFilter = ctypes.cast(filt, wintypes.LPCWSTR)
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
    ofn.nMaxFile = len(buf)
    ofn.lpstrTitle = ctypes.cast(title, wintypes.LPCWSTR)
    if initial_dir:
        ofn.lpstrInitialDir = ctypes.cast(init, wintypes.LPCWSTR)
    # OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_HIDEREADONLY
    ofn.Flags = 0x00080000 | 0x00001000 | 0x00000800 | 0x00000008 | 0x00000004
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0x2)            # the dialog uses COM: single-threaded apartment
    try:
        ok = ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
    finally:
        ole32.CoUninitialize()
    return buf.value if ok and buf.value else None


# ------------------------------------------------------- subtitle files ---

SUB_TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})")
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
LATIN = re.compile(r"[A-Za-z]")


def _secs(m) -> float:
    h, mi, s, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def _read_text(p: Path) -> str:
    raw = p.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "gb18030", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def parse_subtitles(text: str) -> list[dict]:
    """SRT or WebVTT -> [{s, e, text}], English lines only (a bilingual file's Chinese lines are dropped)."""
    cues = []
    for block in re.split(r"\r?\n\s*\r?\n", text.replace("﻿", "")):
        lines = [ln.strip() for ln in block.strip().splitlines()]
        k = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if k is None:
            continue
        a, _, b = lines[k].partition("-->")
        ma, mb = SUB_TIME.search(a), SUB_TIME.search(b)
        if not ma or not mb:
            continue
        keep = []
        for ln in lines[k + 1:]:
            ln = re.sub(r"<[^>]{0,40}>|\{\\[^}]*\}", "", ln).replace("&nbsp;", " ").replace("\\N", " ").strip()
            if ln and len(LATIN.findall(ln)) > 2 * len(CJK.findall(ln)):
                keep.append(ln)
        if keep:
            cues.append({"s": _secs(ma), "e": _secs(mb), "text": " ".join(keep)})
    return cues


def sidecar_subtitles(video_path: str) -> tuple[list[dict], str] | None:
    """English subtitles from a file next to the video: (cues, file name), or None."""
    p = Path(video_path)
    cands = []
    for f in p.parent.iterdir() if p.parent.is_dir() else []:
        if f.suffix.lower() not in (".srt", ".vtt") or not f.name.lower().startswith(p.stem.lower()):
            continue
        tag = f.name[len(p.stem):-len(f.suffix)].lower().strip(".-_ ")
        rank = 0 if re.fullmatch(r"(en|eng|english)([-_.].*)?", tag) else 1 if not tag else 2 if "en" in tag else 9
        if rank < 9:
            cands.append((rank, f))
    for _, f in sorted(cands):
        try:
            text = _read_text(f)
        except OSError:
            continue
        total = len(re.findall(r"-->", text))
        cues = parse_subtitles(text)
        if cues and len(cues) >= 0.5 * total:      # mostly English: a Chinese-only file would lose most lines
            return cues, f.name
    return None


def write_srt(cues: list[dict], path: Path):
    def ts(t: float) -> str:
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    path.write_text("".join(f"{i}\n{ts(c['s'])} --> {ts(c['e'])}\n{c['text']}\n\n" for i, c in enumerate(cues, 1)),
                    encoding="utf-8")


# ------------------------------------------------------------ downloads ---

DL_CHUNK = 2 << 20           # bytes per range request (inside Bilibili's per-connection fast start)
DL_WORKERS = 8
MAX_HEIGHT = 1080
URL_RE = re.compile(r"https?://(?:[\w-]+\.)*(?:bilibili\.com|b23\.tv|youtube\.com|youtu\.be)/\S+", re.I)
BV_RE = re.compile(r"\bBV[0-9A-Za-z]{10}\b")
YT_ID_RE = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})")

DOWNLOADS: dict[str, dict] = {}
DL_LOCK = threading.Lock()
DL_SLOTS = threading.BoundedSemaphore(2)      # at most two downloads at once; the rest wait their turn


def downloads_dir() -> Path:
    """The Windows "Videos" folder (wherever the viewer moved it) / Adaptive Subs."""
    base = None
    try:
        import ctypes
        from ctypes import wintypes
        # FOLDERID_Videos {18989B1D-99B5-455B-841C-AB7C74E4DDFC}
        guid = (ctypes.c_byte * 16)(*uuid.UUID("18989B1D-99B5-455B-841C-AB7C74E4DDFC").bytes_le)
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(out)) == 0:
            base = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
    except Exception:
        base = None
    base = base or (Path.home() / "Videos")
    return base / "Adaptive Subs"


def normalize_url(text: str) -> str | None:
    """A Bilibili / YouTube page link from what the viewer pasted (also a bare BV id or a share text)."""
    text = (text or "").strip()
    m = URL_RE.search(text)
    if m:
        return m.group(0).rstrip("，。,.)）】」'\"")
    m = BV_RE.search(text)
    if m:
        return f"https://www.bilibili.com/video/{m.group(0)}/"
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", text):
        return f"https://www.youtube.com/watch?v={text}"
    return None


def safe_name(title: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title or "video")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:80].rstrip(" .") or "video"


# ---------------------------------------------------------------- the downloads library ---
SITE_ID_RE = re.compile(r"\s*\[([\w-]{5,})\]$")


def _site_of(entry: dict, stem: str) -> str:
    src = entry.get("source") or ""
    if "bilibili" in src or "b23.tv" in src:
        return "bilibili"
    if "youtu" in src:
        return "youtube"
    m = SITE_ID_RE.search(stem)
    if m:
        return "bilibili" if m.group(1).startswith("BV") else "youtube" if len(m.group(1)) == 11 else ""
    return ""


def library() -> list[dict]:
    """Every video in the downloads folder (also ones downloaded before this run), newest first.
    Files not seen before are registered (so they can be played), and their duration is cached."""
    folder = downloads_dir()
    if not folder.is_dir():
        return []
    files = []
    for f in folder.iterdir():
        try:
            if f.suffix.lower() in VIDEO_EXTS and not f.name.startswith(".") and f.is_file():
                files.append((f.resolve(), f.stat()))
        except OSError:
            continue
    out = []
    with REG_LOCK:
        reg = _load()
        changed = False
        for f, st in files:
            vid = _vid_for(f, st.st_size)
            e = reg.get(vid)
            if not isinstance(e, dict):
                e = {"id": vid, "path": str(f), "title": SITE_ID_RE.sub("", f.stem) or f.stem, "size": st.st_size,
                     "added": st.st_mtime}
                reg[vid] = e
                changed = True
            if "duration" not in e:
                e["duration"] = round(probe(str(f))["duration"], 1)
                changed = True
            subs = next((True for x in (".en.srt", ".srt", ".en.vtt", ".vtt") if f.with_name(f.stem + x).is_file()), False)
            out.append({"id": vid, "title": e.get("title") or f.stem, "file": f.name, "size": st.st_size,
                        "mtime": st.st_mtime, "duration": e.get("duration") or 0, "source": e.get("source") or "",
                        "site": _site_of(e, f.stem), "subs": subs})
        if changed:
            _save(reg)
    out.sort(key=lambda v: -v["mtime"])
    return out


def library_count() -> int:
    folder = downloads_dir()
    try:
        return sum(1 for f in folder.iterdir() if f.suffix.lower() in VIDEO_EXTS and not f.name.startswith("."))
    except OSError:
        return 0


def in_downloads(entry: dict) -> bool:
    try:
        return Path(entry["path"]).resolve().parent == downloads_dir().resolve()
    except (OSError, KeyError):
        return False


THUMB_LOCK = threading.Lock()


def thumbnail(entry: dict, cache_dir: Path) -> Path | None:
    """A small JPEG of one frame (about 15% in), made with PyAV's own MJPEG encoder (no Pillow); cached."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / f"{entry['id']}.jpg"
    if out.is_file() and out.stat().st_size > 0:
        return out
    with THUMB_LOCK:
        if out.is_file() and out.stat().st_size > 0:
            return out
        try:
            import av
            with av.open(entry["path"]) as c:
                vs = next((s for s in c.streams if s.type == "video"), None)
                if vs is None:
                    return None
                vs.thread_type = "AUTO"
                if c.duration:
                    try:
                        c.seek(int(c.duration * 0.15), any_frame=False)    # container time base: microseconds
                    except Exception:
                        pass
                frame = next(c.decode(vs), None)
            if frame is None:
                return None
            w = 480
            h = max(2, int(round(w * frame.height / max(1, frame.width) / 2)) * 2)
            tmp = out.with_suffix(".tmp")
            with av.open(str(tmp), "w", format="image2") as o:
                st = o.add_stream("mjpeg", rate=1)
                st.width, st.height, st.pix_fmt = w, h, "yuvj420p"
                st.options = {"q:v": "4"}
                img = frame.reformat(width=w, height=h, format="yuvj420p")
                img.pts = 0
                for pkt in st.encode(img):
                    o.mux(pkt)
                for pkt in st.encode(None):
                    o.mux(pkt)
            os.replace(tmp, out)
            return out
        except Exception as e:
            print(f"  thumbnail failed ({entry.get('id')}): {str(e)[:120]}")
            return None


def recycle(entry: dict) -> str | None:
    """Move a downloaded video (and its subtitle files) to the Recycle Bin; returns an error message or None.
    Only files in the downloads folder: the library never touches videos opened from elsewhere."""
    if not in_downloads(entry):
        return "只能删除下载文件夹里的视频"
    p = Path(entry["path"])
    paths = [p] + [p.with_name(p.stem + x) for x in (".en.srt", ".srt", ".en.vtt", ".vtt") if p.with_name(p.stem + x).is_file()]
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
        names = ctypes.create_unicode_buffer("\0".join(str(x) for x in paths) + "\0\0")   # double-NUL-terminated list
        op = SHFILEOPSTRUCTW(None, FO_DELETE, ctypes.cast(names, ctypes.c_void_p), None,
                             FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, False, None, None)
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if rc or op.fAnyOperationsAborted:
            return f"没能删除（错误 {rc}），文件可能正在被其他程序使用"
    except Exception as e:
        return f"没能删除：{str(e)[:80]}"
    with REG_LOCK:
        reg = _load()
        reg.pop(entry["id"], None)
        _save(reg)
    return None


def list_downloads() -> list[dict]:
    with DL_LOCK:
        items = [dict(d) for d in DOWNLOADS.values()]
    items.sort(key=lambda d: -d["started"])
    return items


def start_download(url: str, fetch_subs=None, after=None, title: str | None = None, extra: dict | None = None) -> dict:
    """Start downloading in the background; returns the task (poll list_downloads for progress).
    title: a tidy name for the file + library (else the site's title); extra: kept in the registry (e.g. hardsub)."""
    with DL_LOCK:
        for d in DOWNLOADS.values():
            if d["url"] == url and d["state"] in ("running", "done"):
                if after and d["state"] == "done" and d.get("local_id"):    # downloaded before: just make the glosses
                    entry = get(d["local_id"])
                    if entry:
                        note = after(entry)
                        if note:
                            d["msg"] = note
                        d["annotate"] = True
                return dict(d)
        task = {"id": uuid.uuid4().hex[:10], "url": url, "title": "", "state": "running", "msg": "正在读取视频信息…",
                "done": 0, "total": 0, "speed": 0, "file": "", "local_id": "", "started": time.time(), "annotate": bool(after),
                "name": (title or "").strip()[:120], "extra": dict(extra or {})}
        DOWNLOADS[task["id"]] = task
    threading.Thread(target=_download, args=(task, fetch_subs, after), daemon=True).start()
    return dict(task)


def cancel_download(tid: str) -> bool:
    with DL_LOCK:
        d = DOWNLOADS.get(tid)
        if not d or d["state"] != "running":
            return False
        d["cancel"] = True
        return True


def forget_download(tid: str):
    with DL_LOCK:
        d = DOWNLOADS.get(tid)
        if d and d["state"] != "running":
            DOWNLOADS.pop(tid, None)


def _set(task: dict, **kw):
    with DL_LOCK:
        task.update(kw)


def _pick_formats(info: dict) -> tuple[dict | None, dict | None]:
    """Best H.264 video up to 1080p (plays everywhere), else AV1 / VP9; plain AAC audio."""
    fmts = [f for f in info.get("formats") or []
            if f.get("url") and str(f.get("protocol", "https")).startswith("http") and "m3u8" not in str(f.get("protocol"))]
    videos = [f for f in fmts if f.get("vcodec") not in (None, "none") and (f.get("height") or 0) <= MAX_HEIGHT]
    audios = [f for f in fmts if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")]

    def vrank(f):
        vc = str(f.get("vcodec"))
        fam = 0 if vc.startswith(("avc1", "h264")) else 1 if vc.startswith(("av01", "vp9", "vp09")) else 2
        both = f.get("acodec") not in (None, "none")
        return (fam, -(f.get("height") or 0), both, -(f.get("tbr") or 0))

    def arank(f):
        ac = str(f.get("acodec"))
        return (0 if ac.startswith("mp4a.40.2") else 1 if ac.startswith("mp4a") else 2 if ac == "opus" else 3,
                "drc" in str(f.get("format_id")), -(f.get("abr") or 0))

    video = min(videos, key=vrank) if videos else None
    audio = None if (video and video.get("acodec") not in (None, "none")) else (min(audios, key=arank) if audios else None)
    return video, audio


def _fetch(url: str, headers: dict, dest: Path, task: dict, base: int):
    """One stream to a file, with parallel range requests when the server allows them."""
    import urllib.request

    def req(start=None, end=None, timeout=20):
        h = dict(headers or {})
        if start is not None:
            h["Range"] = f"bytes={start}-{end}"
        return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout)

    with req(0, 0) as r:
        m = re.search(r"/(\d+)$", r.headers.get("Content-Range", ""))
        ranged = r.status == 206 and m
        size = int(m.group(1)) if ranged else int(r.headers.get("Content-Length") or 0)
    got = [0]
    lock = threading.Lock()

    def add(n):
        with lock:
            got[0] += n
            _set(task, done=base + got[0])

    if not ranged:
        with req(timeout=60) as r, open(dest, "wb") as f:
            while True:
                if task.get("cancel"):
                    raise InterruptedError
                data = r.read(1 << 16)
                if not data:
                    break
                f.write(data)
                add(len(data))
        return
    with open(dest, "wb") as f:
        f.truncate(size)
    starts = list(range(0, size, DL_CHUNK))
    nxt, err = [0], []

    def worker():
        with open(dest, "r+b") as f:
            while not err and not task.get("cancel"):
                with lock:
                    if nxt[0] >= len(starts):
                        return
                    s = starts[nxt[0]]
                    nxt[0] += 1
                e = min(s + DL_CHUNK, size) - 1
                for attempt in range(4):
                    try:
                        with req(s, e) as r:
                            data = r.read()
                        if len(data) != e - s + 1:
                            raise IOError(f"short read {len(data)}/{e - s + 1}")
                        f.seek(s)
                        f.write(data)
                        add(len(data))
                        break
                    except Exception as ex:
                        if task.get("cancel"):
                            return
                        if attempt == 3:
                            err.append(ex)
                            return
                        time.sleep(0.6 * (attempt + 1))

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(min(DL_WORKERS, len(starts)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if task.get("cancel"):
        raise InterruptedError
    if err:
        raise IOError(str(err[0]).splitlines()[0][:120])


def remux(video: Path, audio: Path | None, out: Path):
    """Join a video-only and an audio-only file into one MP4, packets copied as they are."""
    import av
    ins = [av.open(str(video))] + ([av.open(str(audio))] if audio else [])
    try:
        with av.open(str(out), "w", format="mp4", options={"movflags": "+faststart"}) as dst:
            pairs = []
            v = ins[0].streams.video[0]
            pairs.append((ins[0], v, dst.add_stream_from_template(v)))
            a_src = ins[1] if audio else ins[0]
            if a_src.streams.audio:
                a = a_src.streams.audio[0]
                pairs.append((a_src, a, dst.add_stream_from_template(a)))
            # interleave by time, so the browser can play the file while reading it front to back
            gens = [(c.demux(s), o) for c, s, o in pairs]
            heads = []
            for g, o in gens:
                heads.append(next((p for p in g if p.dts is not None), None))
            while any(h is not None for h in heads):
                k = min((i for i, h in enumerate(heads) if h is not None),
                        key=lambda i: float(heads[i].dts * heads[i].time_base))
                pkt, (g, o) = heads[k], gens[k]
                pkt.stream = o
                dst.mux(pkt)
                heads[k] = next((p for p in g if p.dts is not None), None)
    finally:
        for c in ins:
            c.close()


def _download(task: dict, fetch_subs, after=None):
    import yt_dlp
    tmp_files = []
    slot = False
    try:
        url = task["url"]
        if not DL_SLOTS.acquire(blocking=False):
            _set(task, msg="排队中，前面的视频下完就开始…", title=task.get("name") or "")
            while not DL_SLOTS.acquire(timeout=0.5):
                if task.get("cancel"):
                    raise InterruptedError
        slot = True
        _set(task, msg="正在读取视频信息…")
        opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "socket_timeout": 20}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if info.get("_type") == "playlist":
            entries = [e for e in info.get("entries") or [] if e]
            if not entries:
                raise IOError("这个链接里没有视频")
            info = entries[0]
        title = task.get("name") or info.get("title") or info.get("id") or "video"
        video, audio = _pick_formats(info)
        if not video:
            raise IOError("没找到能下载的视频格式")
        sizes = [f.get("filesize") or f.get("filesize_approx") or 0 for f in (video, audio) if f]
        _set(task, title=title, total=sum(sizes), msg="正在下载…")
        print(f"  download: {title} — video {video.get('format_id')} {video.get('vcodec')} {video.get('height')}p"
              + (f", audio {audio.get('format_id')} {audio.get('acodec')}" if audio else ""))

        folder = downloads_dir()
        folder.mkdir(parents=True, exist_ok=True)
        site_id = info.get("id") or ""
        out = folder / f"{safe_name(title)} [{site_id}].mp4" if site_id else folder / f"{safe_name(title)}.mp4"
        reused = out.exists() and out.stat().st_size > 0
        if reused:
            _set(task, msg="以前下载过，直接使用", done=task["total"])
        else:
            parts = []
            base = 0
            for f in (video, audio):
                if not f:
                    continue
                part = folder / f".{task['id']}.{f.get('format_id')}.{f.get('ext') or 'bin'}.part"
                tmp_files.append(part)
                _fetch(f["url"], f.get("http_headers") or {}, part, task, base)
                base += part.stat().st_size
                parts.append(part)
            _set(task, msg="正在合成 MP4…", done=base, total=max(base, task["total"]))
            tmp_out = folder / f".{task['id']}.mp4.part"
            tmp_files.append(tmp_out)
            remux(parts[0], parts[1] if len(parts) > 1 else None, tmp_out)
            os.replace(tmp_out, out)

        sub_note = ""
        if fetch_subs and info.get("extractor_key", "").lower().startswith("youtube"):
            srt = out.with_name(out.stem + ".en.srt")
            if not srt.exists():
                try:
                    cues = fetch_subs(info.get("id"))
                    if cues:
                        write_srt(cues, srt)
                        sub_note = "，英文字幕已一起保存"
                except Exception:
                    pass                    # no English subtitles: speech recognition when played
            else:
                sub_note = "，英文字幕已一起保存"
        entry = register(out, title, source=url, **task.get("extra", {}))
        with DL_LOCK:                   # the same video downloaded before (another link to it): one row
            for k in [k for k, d in DOWNLOADS.items() if d is not task and d.get("local_id") == entry["id"]]:
                DOWNLOADS.pop(k)
        _set(task, state="done", file=str(out), local_id=entry["id"],
             msg=f"{'以前下载过' if reused else '下载完成'}{sub_note}", done=max(task["done"], task["total"]))
        print(f"  download done: {out}")
        if after:
            try:
                note = after(entry)           # start making its subtitles + glosses now, not when it's played
                if note:
                    _set(task, msg=note)
            except Exception as e:
                _set(task, msg=f"下载完成，但没能开始生成注释：{str(e)[:80]}")
    except InterruptedError:
        _set(task, state="cancelled", msg="已取消")
    except Exception as e:
        msg = str(e).splitlines()[0] if str(e) else e.__class__.__name__
        msg = re.sub(r"^(ERROR: )?(\[\w+\] )?([\w-]+: )?", "", msg)[:160]
        if e.__class__.__name__ != "DownloadError":
            traceback.print_exc()
        _set(task, state="error", msg=f"下载失败：{msg}")
        print(f"  download failed: {msg}")
    finally:
        if slot:
            DL_SLOTS.release()
        for p in tmp_files:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
