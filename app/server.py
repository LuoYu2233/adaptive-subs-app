"""Adaptive Subs local server: the player + instant annotation of any YouTube video.

    .venv/Scripts/python app/server.py --open      # http://127.0.0.1:8765/player.html (browser, no window)
    .venv/Scripts/python app/main.py               # the program window (= AdaptiveSubs.exe, = start.bat)

Paste a YouTube link in the player:
  1. English subtitles are fetched (human-made preferred, auto-generated as fallback) and sent
     to the page within seconds, so the video can start right away with plain subtitles.
  2. Annotations and line translations are generated in small batches by several workers at once,
     always picking the batch closest to where the viewer is watching (the page reports seeks).
     Batches near the playhead use low reasoning effort for speed; the rest use medium.
  3. Each finished batch is pushed to the page over Server-Sent Events.
  4. When everything is done the result is saved to data/<id>.json (+ data/index.json),
     so the video opens instantly next time — also in the static GitHub Pages build.

The OpenAI key stays on this machine (.env); the page never sees it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import traceback

import numpy as np
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import annotate as A
import applog
from desktop_updates import Updates
import asr as ASR
import local_asr as LOCAL_ASR
import media as M
import learn as LN
import platform_utils as PU
import profile_store as PS
import providers as P

# Running from the source folder: everything lives here. As a packaged program (PyInstaller):
# the page files are inside the bundle (read-only) and settings / results go to the OS app-data folder.
FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))        # app/ in the source tree; the bundle when packaged
WEB = BUNDLE / "web"                                                  # pages + assets
BUNDLE_DATA = BUNDLE / "data"                                         # read-only data shipped with the program
HOME = PU.app_home(Path(__file__))
WINDOW = None                                                         # pywebview window when running in GUI mode
DATA = HOME / "data"
UPDATES = Updates(HOME)
LOCAL_DATA = DATA / "local"                                            # local video files: registry + results
CONFIG = HOME / ("config.env" if FROZEN else ".env")                  # API keys + chosen model
PROFILE = PS.Store(HOME / "profile.json")                              # learner profile + known words
SEG = 12               # lines per batch: small batches -> first annotations sooner
WORKERS = 12           # parallel LLM requests per video (spare capacity for jumps)
URGENT_WINDOW = 90     # seconds ahead of the playhead handled with low effort (speed first)
ASR_PER_JOB = 4        # speech-recognition requests in flight per video (the API also has a per-minute cap)
NLP_LOCK = threading.Lock()   # spaCy is not guaranteed thread-safe



def client():
    return P.client()        # the annotation model chosen in the settings (providers.py)


def key_missing_msg() -> str:
    if P.current() == P.CLOUD:
        return "还没有填写官方服务的激活码：在插件里点「打开设置」填写"
    return f"还没有填写 {P.PROVIDERS[P.current()]['name']} 的 API key：在插件里点「打开设置」填写"


ACCOUNT = {"code": None, "text": "", "ok": False, "ts": 0.0, "busy": False}   # official-service balance, for the panel
ACCOUNT_LOCK = threading.Lock()


def account_status() -> dict | None:
    """Last known balance of the activation code ({"text", "ok"}), refreshed in the background at most
    once a minute so the control panel never waits on the network. None when not using the service."""
    code = os.environ.get(P.PROVIDERS[P.CLOUD]["key"], "")
    if P.current() != P.CLOUD or not code:
        return None
    with ACCOUNT_LOCK:
        if ACCOUNT["code"] != code:
            ACCOUNT.update(code=code, text="正在查询额度…", ok=False, ts=0.0)
        stale = time.time() - ACCOUNT["ts"] > 60
        if stale and not ACCOUNT["busy"]:
            ACCOUNT["busy"] = True
            threading.Thread(target=_refresh_account, args=(code,), daemon=True).start()
        return {"text": ACCOUNT["text"], "ok": ACCOUNT["ok"]}


def _refresh_account(code: str):
    try:
        acc = P.cloud_account()
        text, ok = P.account_text(acc), (acc.get("remaining_ratio") or 0) > 0
    except P.AccountError as e:
        text, ok = str(e).removeprefix("官方服务："), False
    except Exception:
        text, ok = "暂时查不到额度（网络不通？）", False
    with ACCOUNT_LOCK:
        ACCOUNT["busy"] = False
        if ACCOUNT["code"] == code:
            ACCOUNT.update(text=text, ok=ok, ts=time.time())


# ------------------------------------------------------------ subtitles ---

VIDEO_ID_RE = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})")
YT_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")


def parse_video_id(s: str) -> str | None:
    s = (s or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = VIDEO_ID_RE.search(s)
    return m.group(1) if m else None


class NoSubtitles(Exception):
    pass


def parse_json3(raw: str) -> list[dict]:
    """YouTube json3 captions -> [{s, e, text}]. Works for human-made and auto-generated tracks
    (auto tracks roll and overlap, so each line ends when the next one starts)."""
    lines = []
    for ev in json.loads(raw).get("events", []):
        segs = ev.get("segs")
        if not segs or ev.get("aAppend"):
            continue
        text = A.clean("".join(s.get("utf8", "") for s in segs).replace("\n", " "))
        if not text or re.fullmatch(r"\[[^\]]*\]", text):      # [Music], [Applause]
            continue
        s = ev.get("tStartMs", 0) / 1000
        e = s + ev.get("dDurationMs", 0) / 1000
        # auto captions give each word's offset; end the line shortly after its last word,
        # so it disappears during silences instead of lingering until the next line
        offsets = [seg["tOffsetMs"] for seg in segs if "tOffsetMs" in seg]
        if offsets:
            e = min(e, s + max(offsets) / 1000 + 1.2)
        lines.append([s, e, text])
    lines.sort(key=lambda x: x[0])
    for i in range(len(lines) - 1):
        if lines[i + 1][0] > lines[i][0]:
            lines[i][1] = min(lines[i][1], lines[i + 1][0])
    return [{"s": round(s, 3), "e": round(max(e, s + 0.3), 3), "text": t} for s, e, t in lines]


class FetchFailed(Exception):
    """YouTube did not answer in time (network trouble), as opposed to the video having no subtitles."""


# A subtitle download normally takes well under a second, but YouTube's caption server now and then
# accepts the connection and never answers. Give up on such a request quickly and ask again.
NET_TIMEOUT = 10       # seconds without data before a request is abandoned
NET_TRIES = 3          # attempts per request
NET_ERR_RE = re.compile(r"timed? ?out|timeout|connection|connect|reset|refused|ssl|eof|getaddrinfo|"
                        r"name resolution|network|unreachable|10054|10060|http error (429|5\d\d)", re.I)


def short_err(e: Exception) -> str:
    msg = str(e).splitlines()[0] if str(e) else e.__class__.__name__
    return re.sub(r"^(ERROR: )?(\[\w+\] )?([\w-]{11}: )?", "", msg)[:160]


def is_network_error(e: Exception) -> bool:
    if isinstance(e, (TimeoutError, ConnectionError)):
        return True
    return bool(NET_ERR_RE.search(f"{e.__class__.__name__} {e}"))


def with_retries(what: str, fn, on_retry=None, tries: int = NET_TRIES):
    last = None
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as e:      # yt-dlp wraps timeouts in TransportError / DownloadError
            if not is_network_error(e):
                raise
            last = e
            text = str(e).lower()
            reason = ("超时" if re.search(r"timed? ?out|timeout|10060", text) else
                      "连接被断开" if re.search(r"reset|eof|10054|aborted", text) else short_err(e)[:80])
            print(f"  {what}：{reason}（第 {attempt}/{tries} 次）")
            if attempt < tries:
                if on_retry:
                    on_retry(f"连接 YouTube 较慢，正在重试{what}（第 {attempt + 1}/{tries} 次）…")
                time.sleep(attempt)
    raise FetchFailed(what) from last


class _QuietLogger:
    """Keep yt-dlp's own error lines out of the console; failures are reported by us, in one line."""
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def fetch_subtitles(vid: str, on_retry=None) -> dict:
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "socket_timeout": NET_TIMEOUT, "logger": _QuietLogger()}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = with_retries("读取视频信息", lambda: ydl.extract_info(
            f"https://www.youtube.com/watch?v={vid}", download=False), on_retry)
        failed = None
        for kind, tracks in (("manual", info.get("subtitles") or {}), ("auto", info.get("automatic_captions") or {})):
            # English tracks only; for auto captions prefer the original ASR track ("en-orig")
            keys = sorted((k for k in tracks if re.match(r"^en($|[-_])", k)),
                          key=lambda k: (k != "en-orig", k != "en", len(k)))
            for k in keys:
                fmt = next((f for f in tracks[k] if f.get("ext") == "json3"), None)
                if not fmt:
                    continue
                try:
                    # after one track has failed every attempt, give the others one try each
                    raw = with_retries("下载字幕", lambda: ydl.urlopen(fmt["url"]).read(), on_retry,
                                       tries=1 if failed else NET_TRIES)
                except FetchFailed as e:
                    failed = e          # this track keeps timing out: try the next one before giving up
                    continue
                cues = parse_json3(raw.decode("utf-8"))
                if cues:
                    return {"title": info.get("title") or vid, "duration": info.get("duration") or 0,
                            "source": kind, "cues": cues}
        if failed:
            raise failed
    raise NoSubtitles(vid)


# ----------------------------------------------------------------- jobs ---

class Job:
    def __init__(self, vid: str, sub: dict | None = None, save_dir: Path | None = None, asr_url: str | None = None):
        self.vid = vid
        self.sub = sub            # subtitles sent by the browser extension (else fetched from YouTube)
        self.save_dir = save_dir or DATA
        self.asr_url = asr_url    # no subtitles at all: recognise the speech of this video
        self.has_text = None      # ASR: per line, whether recognition is finished
        self.asr_inflight = 0
        self.asr_stats = {"ok": 0, "chinese": 0, "errors": 0, "last_error": ""}
        self.asr_usage: dict = {}
        self.feeding = False      # ASR: audio still arriving, more lines will be added
        self.sent = None          # ASR: lines already sent to the page (None: first "meta" not sent yet)
        self.seg_next = 0         # ASR: first line not yet in an annotation batch
        self.seg = None           # ASR: StreamSegmenter (the audio samples)
        self.audio_frac = 0.0     # ASR: share of the audio cut into lines so far
        self.aborted = False
        self.cond = threading.Condition()
        self.events: list[tuple[str, dict]] = []
        self.focus = 0.0          # where the viewer is (seconds)
        self.tasks: list[dict] = []
        self.total = 0
        self.finished = 0
        self.ann: dict[int, list] = {}
        self.zh: dict[int, str] = {}
        self.first: dict[tuple, dict] = {}    # (key, kind) -> first note, for consistent glosses
        self.state = "running"
        self.started = time.time()
        self.first_ann_at = None
        self.usage: dict = {}     # tokens per step (annotate / translate)

    def emit(self, typ: str, data: dict):
        with self.cond:
            self.events.append((typ, data))
            self.cond.notify_all()

    def progress_total(self) -> int:
        """Tasks in all. While speech recognition is still cutting lines, extrapolate from the audio so far."""
        if self.feeding and self.audio_frac > 0.02:
            return max(self.total, int(self.total / self.audio_frac))
        return self.total


JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()
YT_SUBS: dict[str, dict] = {}     # YouTube subtitles fetched for the extension, waiting for "生成注释"
YT_SUBS_LOCK = threading.Lock()


def get_job(vid: str, start: bool, sub: dict | None = None, save_dir: Path | None = None,
            asr_url: str | None = None) -> Job | None:
    with JOBS_LOCK:
        job = JOBS.get(vid)
        if job and job.state == "error" and start:
            job = None                         # retry a failed video
        if job is None and start:
            job = JOBS[vid] = Job(vid, sub, save_dir, asr_url)
            threading.Thread(target=run_job, args=(job,), daemon=True).start()
        return job


def task_key(job: Job, t: dict):
    """Lower = sooner. Batches around and just after the playhead first; already-watched last.
    Within the same minute: speech recognition, then annotations, then translations."""
    cues, ids = job.cues, t.get("span") or t["ids"]
    s0, s1 = cues[ids[0]]["s"], cues[ids[-1]]["e"]
    f = job.focus
    d = 0.0 if s0 <= f <= s1 else (s0 - f if s0 > f else 100000 + (f - s1))
    return (int(d // 60), {"asr": 0, "ann": 1}.get(t["kind"], 2), d)


def run_job(job: Job):
    try:
        sub = job.sub
        if job.asr_url:
            sub = start_asr(job)        # returns once the first lines are cut; the rest keep coming
        elif sub is None:
            job.emit("status", {"msg": "正在获取英文字幕…"})
            sub = fetch_subtitles(job.vid, on_retry=lambda msg: job.emit("status", {"msg": msg}))
        job.title, job.duration, job.cues = sub["title"], sub["duration"], sub["cues"]
        if job.asr_url:
            # speech recognition: lines (and their tasks) are added by the audio thread as the audio is cut
            with job.cond:
                job.sent = len(job.cues)
                job.emit("meta", {"video": {"id": job.vid, "title": job.title, "duration": job.duration},
                                  "source": sub["source"], "cues": list(job.cues)})
        else:
            job.emit("meta", {"video": {"id": job.vid, "title": job.title, "duration": job.duration},
                              "source": sub["source"], "cues": job.cues})
            job.texts = [c["text"] for c in job.cues]
            with NLP_LOCK:
                job.cands = A.find_candidates(job.texts)
            segs = [list(range(i, min(i + SEG, len(job.texts)))) for i in range(0, len(job.texts), SEG)]
            with job.cond:
                job.tasks = [{"kind": "ann", "ids": s} for s in segs] + [{"kind": "tr", "ids": s, "retry": 0} for s in segs]
                job.total = len(job.tasks)
        print(f"[{job.vid}] {len(job.cues)} lines ({sub['source']} subtitles) in {time.time() - job.started:.1f}s: {job.title}")
        job.emit("progress", {"done": 0, "total": job.progress_total()})

        workers = [threading.Thread(target=worker, args=(job,), daemon=True) for _ in range(WORKERS)]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        if job.aborted:
            return
        finalize(job)
    except ASR.AudioError as e:
        job.state = "error"
        print(f"[{job.vid}] {e}")
        job.emit("fail", {"msg": str(e)})
    except NoSubtitles:
        job.state = "error"
        print(f"[{job.vid}] no English subtitles")
        job.emit("fail", {"msg": "这个视频没有英文字幕（人工字幕和自动字幕都没有），暂时没法处理。", "nosubs": True})
    except FetchFailed as e:
        job.state = "error"
        print(f"[{job.vid}] 连不上 YouTube（{e}一直超时），网页上可以点「重试」")
        job.emit("fail", {"msg": f"连不上 YouTube：{e}超时，已自动重试 {NET_TRIES} 次。可能是网络或代理不稳定，请点「重试」。",
                          "retry": True})
    except Exception as e:
        if e.__class__.__name__ == "DownloadError":      # video private / removed / region-locked ...
            job.state = "error"
            print(f"[{job.vid}] YouTube refused: {short_err(e)}")
            job.emit("fail", {"msg": f"YouTube 拒绝了这个视频：{short_err(e)}"})
            return
        job.state = "error"
        traceback.print_exc()
        msg = str(e).splitlines()[0][:200] if str(e) else e.__class__.__name__
        job.emit("fail", {"msg": f"处理失败：{msg}"})


def pick_task(job: Job) -> dict | None:
    """Nearest task that can run now. With speech recognition, a batch of lines can be annotated or
    translated only once all of its lines are recognised."""
    best, best_key = None, None
    for t in job.tasks:
        if t["kind"] == "asr":
            if job.asr_inflight >= ASR_PER_JOB:
                continue
        elif job.has_text is not None:
            # the batch's lines, plus the line before and after it (context for punctuation and glosses)
            if job.feeding and t["ids"][-1] + 1 >= len(job.has_text):
                continue                          # the line after this batch isn't cut yet
            lo, hi = max(0, t["ids"][0] - 1), min(len(job.has_text), t["ids"][-1] + 2)
            if not all(job.has_text[lo:hi]):
                continue
        k = task_key(job, t)
        if best_key is None or k < best_key:
            best, best_key = t, k
    return best


def worker(job: Job):
    while True:
        with job.cond:
            while True:
                if (not job.tasks and not job.feeding) or job.aborted:
                    return
                t = pick_task(job)
                if t:
                    break
                job.cond.wait(timeout=1.0)          # waiting for speech recognition of these lines
            job.tasks.remove(t)
            if t["kind"] == "asr":
                job.asr_inflight += 1
            urgent = task_key(job, t)[2] < URGENT_WINDOW
        try:
            if t["kind"] == "asr":
                run_asr(job, t["ids"][0])
            elif t["kind"] == "ann":
                run_annotation(job, t["ids"], "low" if urgent else "medium")
            else:
                run_translation(job, t)
        except P.AccountError as e:
            # the code ran out / the key is wrong: stop the whole video and tell the viewer once
            with job.cond:
                first = not job.aborted
                job.aborted = True
                job.state = "error"
                job.cond.notify_all()
            if first:
                print(f"[{job.vid}] stopped: {e}")
                job.emit("fail", {"msg": f"{e}（处理好后点「重试」继续）", "retry": True})
                ACCOUNT["ts"] = 0.0          # refresh the balance shown in the control panel
        except Exception:
            traceback.print_exc()
        with job.cond:
            if t["kind"] == "asr":
                job.asr_inflight -= 1
                job.cond.notify_all()
            job.finished += 1
            done, total = job.finished, job.progress_total()
        job.emit("progress", {"done": done, "total": total})


# ---------------------------------------------------- speech recognition ---

def start_asr(job: Job) -> dict:
    """Speech recognition, streamed: a thread downloads and decodes the audio and cuts it into lines
    while it arrives (asr.stream_audio + StreamSegmenter). Lines and their tasks are added to the job
    as they are cut, so recognition starts within seconds even for a two-hour video.
    Returns once the first lines exist (or the audio is done / failed)."""
    asr_ok, _ = asr_ready()
    if not asr_ok:
        raise ASR.AudioError("没有可用的语音识别引擎：请安装本地模型或在「程序设置」里填写小米 MiMo API key")
    job.cues, job.texts, job.cands, job.has_text, job.pieces = [], [], [], [], []
    job.feeding = True
    job.audio_error = None
    job.emit("status", {"msg": "正在读取视频里的声音…" if job.asr_url.startswith("local:") else "正在获取音频地址…"})
    threading.Thread(target=feed_audio, args=(job,), daemon=True).start()
    with job.cond:
        while job.feeding and not job.cues and not job.audio_error and not job.aborted:
            job.cond.wait(timeout=1.0)
        if job.audio_error:
            raise ASR.AudioError(job.audio_error)
        if not job.cues and not job.aborted:
            raise ASR.AudioError("这个视频里没检测到人声")
    dur = job.sub.get("duration") or (job.seg.seconds if job.seg else 0)
    return {**job.sub, "duration": round(dur), "source": "asr", "cues": job.cues}


def feed_audio(job: Job):
    started = time.time()
    first_line = None

    def status(frac, speed):
        if job.sent is None:              # only before the first lines: afterwards the page shows progress
            job.emit("status", {"msg": f"正在下载音频 {frac * 100:.0f}%（{speed / 1024:.0f} KB/s）…"})

    gen = None
    try:
        if job.asr_url.startswith("local:"):         # a video file on this computer: decode it directly
            gen = ASR.stream_file(job.asr_url[len("local:"):], cancelled=lambda: job.aborted)
        else:
            gen = ASR.stream_audio(job.asr_url, on_status=status, cancelled=lambda: job.aborted)
        duration = next(gen)
        job.seg = ASR.StreamSegmenter(duration or job.sub.get("duration") or 0)
        for block in gen:
            if job.aborted:
                return
            if not isinstance(block, np.ndarray):
                continue
            new = job.seg.add(block)
            if duration:
                job.audio_frac = min(1.0, job.seg.seconds / duration)
            if new:
                add_asr_lines(job, new)
                if first_line is None:
                    first_line = time.time() - started
                    print(f"[{job.vid}] first {len(new)} lines after {first_line:.1f}s (audio so far {job.seg.seconds:.0f}s)")
        add_asr_lines(job, job.seg.finish(), final=True)
        print(f"[{job.vid}] audio {job.seg.seconds / 60:.1f} min -> {len(job.cues)} lines, "
              f"cut in {time.time() - started:.1f}s")
    except ASR.AudioError as e:
        job.audio_error = str(e)
    except Exception as e:
        traceback.print_exc()
        job.audio_error = f"音频处理失败：{short_err(e)}"
    finally:
        if gen is not None:
            gen.close()                   # stops the download if it is still running (aborted)
        with job.cond:
            job.feeding = False
            job.audio_frac = 1.0
            if job.audio_error and job.sent is not None and not job.aborted:
                # failed midway: keep what was recognised so far, stop waiting for more
                print(f"[{job.vid}] audio stopped early: {job.audio_error}")
                job.emit("status", {"msg": f"{job.audio_error}（已识别的部分照常显示）"})
                add_asr_lines(job, [], final=True)
            job.cond.notify_all()


def add_asr_lines(job: Job, pieces: list, final: bool = False):
    """Append newly cut lines: their recognition tasks, full annotation batches, and a "more" event."""
    with job.cond:
        start = len(job.cues)
        for s, e in pieces:
            if job.cues and job.cues[-1]["e"] > s:            # a line ends where the next begins
                job.cues[-1]["e"] = round(max(job.cues[-1]["s"] + 0.3, s), 2)
            job.cues.append({"s": s, "e": round(e + 0.3, 2), "text": ""})
            job.pieces.append((s, e))
            job.texts.append("")
            job.cands.append(None)
            job.has_text.append(False)
        n = len(job.cues)
        new_tasks = []
        for i in range(start, n):
            b = i // SEG
            # ranked by the batch it belongs to: a batch near the viewer gets all its lines recognised together
            new_tasks.append({"kind": "asr", "ids": [i], "span": list(range(b * SEG, min((b + 1) * SEG, n)))})
        while job.seg_next < n and (n - job.seg_next >= SEG or final):
            ids = list(range(job.seg_next, min(job.seg_next + SEG, n)))
            new_tasks += [{"kind": "ann", "ids": ids}, {"kind": "tr", "ids": ids, "retry": 0}]
            job.seg_next = ids[-1] + 1
        job.tasks += new_tasks
        job.total += len(new_tasks)
        if job.sent is not None and n > job.sent:
            job.emit("more", {"from": job.sent, "cues": job.cues[job.sent:n]})
            job.sent = n
        job.cond.notify_all()


def asr_mode() -> str:
    """Preferred ASR mode ('local' | 'cloud'): explicit ASR_MODE env, else cloud if MiMo key set, else local."""
    m = os.environ.get("ASR_MODE", "").strip().lower()
    if m in ("local", "cloud"):
        return m
    if ASR.configured():
        return "cloud"
    return "local" if LOCAL_ASR.available() else "cloud"


def asr_ready() -> tuple[bool, str]:
    """Return (can_run_asr, effective_mode) across local distil-small.en and cloud MiMo."""
    pref = asr_mode()
    if pref == "local":
        if LOCAL_ASR.available():
            return True, "local"
        if ASR.configured():
            return True, "cloud"
        return False, "local"
    if ASR.configured():
        return True, "cloud"
    if LOCAL_ASR.available():
        return True, "local"
    return False, "cloud"


def run_asr(job: Job, i: int):
    text, err = "", None
    before, after = ASR.pads(job.pieces, i)
    _, eff_mode = asr_ready()
    try:
        if eff_mode == "local":
            raw = LOCAL_ASR.transcribe(job.seg.view(), *job.pieces[i], before, after)
            text = ASR.fix_i(ASR.strip_tags(raw))
        else:
            text = ASR.transcribe(job.seg.view(), *job.pieces[i], job.asr_usage, before, after)
    except ASR.ContentRefused:
        # MiMo's content filter refused the line (swearing, "kill", "naked" ...): recognise it on this computer
        text = local_fallback(job.seg.view(), job.pieces[i], before, after, f"{job.vid} #{i}")
    except Exception as e:
        err = short_err(e)
    chinese = bool(text) and ASR.mostly_chinese(text)
    if chinese or not re.search(r"[A-Za-z]", text):     # Chinese, or fillers like "嗯。"
        text = ""
    abort = None
    with job.cond:
        st = job.asr_stats
        if err:
            st["errors"] += 1
            st["last_error"] = err
        elif chinese:
            st["chinese"] += 1
        elif text:
            st["ok"] += 1
        job.texts[i] = job.cues[i]["text"] = text
        job.has_text[i] = True
        if not job.aborted:
            if st["errors"] >= 5 and st["ok"] == 0:
                abort = f"语音识别接口出错：{st['last_error']}"
            elif st["chinese"] >= 6 and st["chinese"] > 1.5 * st["ok"]:
                abort = "这个视频说的主要是中文，不是英语，已停止语音识别"
            if abort:
                job.aborted = True
                job.state = "error"
                job.tasks.clear()
        job.cond.notify_all()
    if abort:
        print(f"[{job.vid}] stopped: {abort}")
        job.emit("fail", {"msg": abort})
    elif text:
        job.emit("text", {str(i): text})


def local_fallback(pcm, piece, before: float, after: float, label: str) -> str:
    """A line the cloud recogniser refused -> local Whisper (or "" if it isn't available / fails)."""
    if not LOCAL_ASR.available():
        print(f"[{label}] refused by the speech-recognition filter; no local model, line left empty")
        return ""
    try:
        t = time.time()
        text = LOCAL_ASR.transcribe(pcm, *piece, before, after)
        print(f"[{label}] refused by the speech-recognition filter -> local model ({time.time() - t:.1f}s): {text[:60]}")
        return ASR.fix_i(ASR.strip_tags(text))
    except Exception as e:
        print(f"[{label}] local speech model failed: {short_err(e)}")
        return ""


REPAIRING: set = set()
REPAIR_LOCK = threading.Lock()


def tag_only_lines(data: dict) -> list[int]:
    """Speech-recognition lines that are only non-speech labels ("<chinese> <chinese>", "[Music]")."""
    if data.get("source") != "asr":
        return []              # uploaders' subtitles keep their brackets ("[in Portuguese]")
    return [i for i, c in enumerate(data.get("cues", [])) if c.get("text") and not ASR.strip_tags(c["text"])]


def refusal_lines(data: dict) -> list[int]:
    return [i for i, c in enumerate(data.get("cues", [])) if ASR.is_refusal(c.get("text", ""))]


def bili_page(bvid: str, cid: str) -> int:
    """Part number of a multi-part Bilibili video from its cid (public API, no login)."""
    import urllib.request
    req = urllib.request.Request(f"https://api.bilibili.com/x/player/pagelist?bvid={bvid}",
                                 headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"})
    with urllib.request.urlopen(req, timeout=10) as r:
        pages = json.loads(r.read().decode("utf-8")).get("data") or []
    return next((p["page"] for p in pages if str(p.get("cid")) == cid), 1)


def asr_source_url(vid: str) -> str | None:
    """The page whose audio a speech-recognition result came from (Bilibili part or YouTube video)."""
    m = re.fullmatch(r"bili_(BV[0-9A-Za-z]{10})_(\d+)_asr", vid)
    if m:
        return f"https://www.bilibili.com/video/{m[1]}/?p={bili_page(m[1], m[2])}"
    m = re.fullmatch(r"yt_([A-Za-z0-9_-]{11})_asr", vid)
    return f"https://www.youtube.com/watch?v={m[1]}" if m else None


def repair_saved(vid: str, path: Path):
    """A video recognised before refusals were detected has the filter's refusal sentence as some lines.
    Download the audio up to the last such line, recognise those lines with the local model, annotate and
    translate them, and save — the next time the video opens they are fixed (now they show blank)."""
    with REPAIR_LOCK:
        if vid in REPAIRING:
            return
        REPAIRING.add(vid)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cues, bad = data["cues"], refusal_lines(data)
        fixed = {}
        url = asr_source_url(vid) if LOCAL_ASR.available() else None
        if url:
            print(f"[{vid}] repairing {len(bad)} lines the speech filter refused (local model)")
            need = max(cues[i]["e"] for i in bad) + 2
            gen = ASR.stream_audio(url)
            seg = ASR.StreamSegmenter(next(gen) or 0)
            for block in gen:
                if isinstance(block, np.ndarray):
                    seg.add(block)
                if seg.seconds > need:
                    break
            gen.close()
            for i in bad:
                s, e = cues[i]["s"], max(cues[i]["s"] + 0.3, cues[i]["e"] - 0.3)     # cue ends were padded by 0.3 s
                fixed[i] = local_fallback(seg.view(), (s, e), 0.15, 0.15, f"{vid} #{i}")
        job = Job(vid, sub=None, save_dir=EXT_DATA)
        job.cues, job.texts = cues, [("" if i in bad else c["text"]) for i, c in enumerate(cues)]
        for i, t in fixed.items():
            job.texts[i] = t
        job.cands = [None] * len(cues)
        job.first = {(n["key"], n["kind"]): n for c in cues for n in c.get("notes", [])}
        ids = [i for i in bad if job.texts[i]]
        if ids and P.has_key():
            run_annotation(job, ids, "low")
            run_translation(job, {"ids": ids, "retry": 1})
        for i in bad:
            cues[i].update(text=job.texts[i], notes=job.ann.get(i, []), zh=job.zh.get(i, ""))
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"[{vid}] repaired: {sum(1 for i in bad if job.texts[i])} of {len(bad)} lines recognised again")
    except Exception as e:
        print(f"[{vid}] repair failed: {short_err(e)}")
    finally:
        with REPAIR_LOCK:
            REPAIRING.discard(vid)


PUNCT_PROMPT = """You fix punctuation in subtitles made by speech recognition.
Each line was recognised on its own, so lines often start with a capital letter and end with a period
even when the sentence goes on in the next line.
Return every line in `lines` with ONLY capitalisation and punctuation corrected, so that consecutive
lines read as continuous speech. Example: "Has too often become synonymous." + "With man-hating."
-> "has too often become synonymous" + "with man-hating."
Keep a sentence end (period, question mark) where a sentence really is complete and the next line
starts a new one; e.g. "...this has to stop." + "For the record, ..." keeps the period and the capital.
Rules: never add, remove, reorder or change words; keep "I" and proper nouns capitalised; a line that
continues into the next one ends with no punctuation or a comma. `prev` and `next` are context only.
Return JSON: {"items": [{"id": <id>, "text": "<line>"}]}"""


def fix_asr_punctuation(job: Job, ids: list[int]):
    """Speech recognition: repair sentence punctuation across line breaks (words stay exactly the same)."""
    def words(s):
        return re.findall(r"[a-z0-9']+", s.lower().replace("’", "'"))

    payload = {"prev": job.texts[ids[0] - 1] if ids[0] > 0 else "",
               "lines": [{"id": i, "text": job.texts[i]} for i in ids],
               "next": job.texts[ids[-1] + 1] if ids[-1] + 1 < len(job.texts) else ""}
    try:
        data = A.call_json(client(), P.model(), "none", PUNCT_PROMPT, payload, usage=job.usage)
    except Exception as e:
        print(f"[{job.vid}] punctuation pass failed: {short_err(e)}")
        return
    changed = {}
    for it in data.get("items", []):
        try:
            i, text = int(it["id"]), A.clean(str(it["text"]))
        except (KeyError, TypeError, ValueError):
            continue
        if i in ids and text != job.texts[i] and words(text) == words(job.texts[i]):
            changed[i] = text
    if changed:
        with job.cond:
            for i, text in changed.items():
                job.texts[i] = job.cues[i]["text"] = text
        job.emit("text", {str(i): t for i, t in changed.items()})


def run_annotation(job: Job, ids: list[int], effort: str):
    empty = [i for i in ids if not job.texts[i]]          # silence / music (speech recognition)
    ids = [i for i in ids if job.texts[i]]
    if empty:
        with job.cond:
            for i in empty:
                job.ann[i] = []
        job.emit("ann", {str(i): [] for i in empty})
    if not ids:
        return
    if job.asr_url:
        fix_asr_punctuation(job, ids)
    todo = [i for i in ids if job.cands[i] is None]
    if todo:
        with NLP_LOCK:
            for i, c in zip(todo, A.find_candidates([job.texts[i] for i in todo])):
                job.cands[i] = c
    payload = []
    for i in ids:
        it = A.context_item(job.texts, i)
        it["candidates"] = [c["word"] for c in job.cands[i]]
        payload.append(it)
    data = A.call_json(client(), P.model(), effort, A.ANNOTATE_PROMPT,
                       {"video_title": getattr(job, "title", "") or "", "lines": payload}, usage=job.usage)
    by_id = {}
    for it in data.get("items", []):
        try:
            by_id[int(it["id"])] = it.get("notes", [])
        except (KeyError, TypeError, ValueError):
            pass
    # second chance for rarer words the model skipped (misspellings, everyday words it underrated)
    placed = {i: A.place_notes(job.texts[i], by_id.get(i, [])) for i in ids}
    missing = A.missing_candidates(job.texts, ids, job.cands, placed)
    if missing:
        extra = A.gloss_missing(client(), P.model(), "low", job.texts, missing, usage=job.usage)
        for i, ns in extra.items():
            placed[i] = A.place_notes(job.texts[i], by_id.get(i, []) + ns)
    chunk = [{"i": i, "text": job.texts[i], "notes": placed[i]} for i in ids]
    with NLP_LOCK:
        A.add_keys(chunk)
    A.assign_difficulty(chunk)
    with job.cond:
        for c in chunk:
            job.ann[c["i"]] = c["notes"]
        if job.first_ann_at is None:
            job.first_ann_at = time.time()
            print(f"[{job.vid}] first annotations after {job.first_ann_at - job.started:.1f}s")
    job.emit("ann", {str(c["i"]): c["notes"] for c in chunk})


def run_translation(job: Job, t: dict):
    def words(s, n=3):
        return " ".join(re.findall(r"[a-z0-9']+", s.lower().replace("’", "'"))[:n])

    t = {**t, "ids": [i for i in t["ids"] if job.texts[i]]}
    if not t["ids"]:
        return
    data = A.call_json(client(), P.model(), "low", A.TRANSLATE_PROMPT, [A.context_item(job.texts, i) for i in t["ids"]],
                         usage=job.usage)
    got = {}
    for it in data.get("items", []):
        try:
            i = int(it["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if i in t["ids"] and str(it.get("zh", "")).strip() and words(str(it.get("src", ""))) == words(job.texts[i]):
            got[i] = re.sub(r"^\s*>>\s*", "", str(it["zh"]).strip())     # some models copy the ">>" speaker mark
    with job.cond:
        job.zh.update(got)
        failed = [i for i in t["ids"] if i not in got]
        if failed and t["retry"] == 0:          # misaligned lines: retry once in tiny batches
            for k in range(0, len(failed), 4):
                job.tasks.append({"kind": "tr", "ids": failed[k:k + 4], "retry": 1})
                job.total += 1
    if got:
        job.emit("zh", {str(i): z for i, z in got.items()})


def finalize(job: Job):
    cues = [{"s": c["s"], "e": c["e"], "text": c["text"], "zh": job.zh.get(i, ""), "notes": job.ann.get(i, [])}
            for i, c in enumerate(job.cues) if c["text"]]
    data = {"video": {"id": job.vid, "title": job.title, "duration": job.duration or (cues[-1]["e"] if cues else 0)},
            "generated": time.strftime("%Y-%m-%d"), "model": P.model(), "schema": 2,
            "usage": {**job.usage, "total": A.usage_total(job.usage), **({"asr": job.asr_usage} if job.asr_usage else {})},
            "source": "asr" if job.asr_url else (job.sub or {}).get("source", ""), "cues": cues}
    job.save_dir.mkdir(parents=True, exist_ok=True)
    (job.save_dir / f"{job.vid}.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if job.save_dir == DATA:      # YouTube videos appear in the player's list; extension videos don't
        A.update_index(DATA, job.vid, job.title, f"{job.vid}.json")
    job.state = "done"
    secs = time.time() - job.started
    tot = A.usage_total(job.usage)
    print(f"[{job.vid}] done in {secs:.0f}s, {sum(len(c['notes']) for c in cues)} annotations, "
          f"tokens: input {tot['input']:,} (cached {tot['cached_input']:,}), output {tot['output']:,} "
          f"(of which reasoning {tot['reasoning']:,}), {tot['calls']} API calls, {P.model()} ≈ ${P.cost_usd(P.current(), tot):.3f}")
    if job.asr_usage:
        sec = job.asr_usage.get("asr_seconds", 0)
        print(f"[{job.vid}] speech recognition: {job.asr_usage.get('asr_calls', 0)} requests, "
              f"{sec / 60:.1f} min billed (about ¥{ASR.cost_cny(sec):.2f})")
    elif job.asr_url:
        print(f"[{job.vid}] speech recognition: local ({LOCAL_ASR.model_name() or 'whisper'}), free")
    job.seg = None                 # free the audio samples
    job.emit("done", {"file": f"{job.vid}.json", "seconds": round(secs), "usage": data["usage"]})


# ------------------------------------------------- browser extension API ---
# The extension (extension/) reads subtitles inside the Bilibili page, where the viewer is logged in,
# and sends them here for annotation. Its requests carry a custom header: a web page cannot add one
# without a CORS preflight, which this server never approves, so other websites cannot start paid jobs.
EXT_DATA = DATA / "extension"      # results for extension videos (not listed in the player)
EXT_HEADER = "X-Adaptive-Subs"
EXT_ID_RE = re.compile(r"[A-Za-z0-9_.-]{1,80}")
NOT_RESULTS = {"index", "recommend"}


def result_path(vid: str) -> Path | None:
    """The saved subtitles + glosses of a video (local video, extension video or YouTube), if made."""
    if not EXT_ID_RE.fullmatch(vid or "") or vid in NOT_RESULTS or vid.startswith("."):
        return None
    for d in (LOCAL_DATA, EXT_DATA, DATA):
        f = d / f"{vid}.json"
        if f.is_file():
            return f
    return None


def result_files() -> list[Path]:
    out = []
    for d in (DATA, EXT_DATA, LOCAL_DATA):
        if d.is_dir():
            out += [f for f in d.glob("*.json") if f.stem not in NOT_RESULTS and EXT_ID_RE.fullmatch(f.stem)]
    return out


LEARN = LN.Learn(HOME, PROFILE, result_path, result_files, A.refresh_word_difficulty)   # 视频回顾 / 单词本 / 短语录
BILI_PAGES: dict[str, int] = {}     # "<bvid>_<cid>" -> page number (for jumping back to a sentence)


def bili_page(bvid: str, cid: str) -> int:
    """Which part (?p=) of a Bilibili video a subtitle track (cid) belongs to, from Bilibili's public video info."""
    k = f"{bvid}_{cid}"
    if k not in BILI_PAGES:
        import urllib.request
        page = 1
        try:
            req = urllib.request.Request(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}",
                                         headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"})
            with urllib.request.urlopen(req, timeout=5) as r:
                pages = (json.loads(r.read().decode("utf-8")).get("data") or {}).get("pages") or []
            page = next((int(x["page"]) for x in pages if str(x.get("cid")) == cid), 1)
        except Exception:
            pass
        BILI_PAGES[k] = page
    return BILI_PAGES[k]


def video_page_url(vid: str, t: float) -> str | None:
    """The web page of an extension video at time t (built from its id only, never from a page's URL)."""
    t = max(0, int(t))
    m = re.fullmatch(r"bili_(BV[0-9A-Za-z]{10})_(\d+)_.*", vid)
    if m:
        page = bili_page(m.group(1), m.group(2))
        return f"https://www.bilibili.com/video/{m.group(1)}/?p={page}&t={t}"
    m = re.fullmatch(r"yt_([A-Za-z0-9_-]{11})_asr", vid)
    yt = m.group(1) if m else vid if YT_ID_RE.fullmatch(vid) else None
    return f"https://www.youtube.com/watch?v={yt}&t={t}s" if yt else None
MAX_CUES = 6000


def clean_ext_cues(raw) -> list[dict]:
    cues = []
    for c in raw if isinstance(raw, list) else []:
        try:
            s, e = float(c["s"]), float(c["e"])
            text = A.clean(str(c["text"]))
        except (KeyError, TypeError, ValueError):
            continue
        if text and e >= s >= 0 and not re.fullmatch(r"[\[(（【][^\])）】]*[\])）】]", text):   # [Music]
            cues.append({"s": round(s, 3), "e": round(max(e, s + 0.3), 3), "text": text[:400]})
    cues.sort(key=lambda c: c["s"])
    return cues[:MAX_CUES]


# ----------------------------------------------------------------- http ---

class Server(ThreadingHTTPServer):
    """Refuse to share a port. Python's HTTP server sets SO_REUSEADDR, which on Windows lets a
    second server bind a port that is already in use, silently: the browser keeps talking to the
    old one. Exclusive binding makes a busy port fail, so we can move to a free one."""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):          # Windows
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


EXPLAIN_PROMPT = """A Chinese learner of English clicked a word in a video subtitle.
Input: {"word": "...", "sentence": "..."} (the subtitle line the word is in).
Give the word's meaning IN THIS SENTENCE, for a Chinese learner.
Reply with JSON only:
{"zh": "<the meaning here, Simplified Chinese, 2-8 characters, one sense only, no alternatives>",
 "pos": "<part of speech here: n. / v. / adj. / adv. / prep. / ...>",
 "base": "<dictionary form, e.g. 'ran' -> 'run'>",
 "note": "<optional, at most 15 Chinese characters: only if the word is part of a phrase or idiom here
           whose meaning differs, e.g. 'give up' -> 放弃; otherwise empty>"}
If the word is a name or not English, give its usual Chinese rendering (or a transliteration) in "zh"."""

STATIC_PAGES = {"/": "player.html", "/player.html": "player.html", "/setup": "setup.html", "/setup.html": "setup.html",
                "/profile": "profile.html", "/profile.html": "profile.html", "/app": "app.html", "/app.html": "app.html",
                "/library": "library.html", "/library.html": "library.html",
                "/discover": "discover.html", "/discover.html": "discover.html",
                "/learn": "learn.html", "/learn.html": "learn.html"}
LAST_EXT = 0.0            # when the browser extension last talked to us (shown in the control panel)
BROWSER_FILE = DATA / "browser.txt"   # which browser ('edge' / 'chrome') the extension last talked from


def _load_browser() -> str | None:
    try:
        b = BROWSER_FILE.read_text(encoding="utf-8").strip()
        return b if b in PU.BROWSERS else None
    except OSError:
        return None


EXT_BROWSER = _load_browser()


def open_in_browser(url: str, prefer: str | None = None) -> str:
    """Open a page in the browser the extension lives in (else Edge, Chrome, the default browser)."""
    return PU.open_url(url, prefer or EXT_BROWSER)
STARTED = time.time()
LOCAL_HOST_RE = re.compile(r"(127\.0\.0\.1|localhost|\[::1\])(:\d+)?")
CONFIG_KEYS = ("ANNOTATION_PROVIDER", "ASR_MODE", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "MIMO_API_KEY", "ADAPTIVE_SUBS_CODE")


def save_config(updates: dict):
    """Write settings into the config file, keeping every other line as it is."""
    lines = CONFIG.read_text(encoding="utf-8").splitlines() if CONFIG.exists() else []
    out, seen = [], set()
    for ln in lines:
        k = ln.split("=", 1)[0].strip()
        if k in updates:
            seen.add(k)
            if updates[k]:
                out.append(f"{k}={updates[k]}")
        else:
            out.append(ln)
    out += [f"{k}={v}" for k, v in updates.items() if k not in seen and v]
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text("\n".join(out) + "\n", encoding="utf-8")
    for k, v in updates.items():
        if v:
            os.environ[k] = v
        else:
            os.environ.pop(k, None)
    P.reset_clients()
    ASR.reset_client()


def key_hint(name: str) -> str:
    k = os.environ.get(name, "")
    return f"已填写（…{k[-4:]}）" if k else ""


def extension_dir() -> Path:
    """The browser extension folder (bundled in app resources/release folder, or source folder)."""
    return PU.extension_dir(Path(__file__))


def recent_videos(limit: int = 8) -> list:
    """Videos finished before (Bilibili extension + player), newest first. Only the head of each file is read."""
    out = []
    for folder, kind in ((EXT_DATA, "bili"), (DATA, "youtube"), (LOCAL_DATA, "local")):
        if not folder.exists():
            continue
        for f in folder.glob("*.json"):
            if f.name == "index.json" or f.name.startswith("_"):
                continue
            try:
                head = f.open(encoding="utf-8").read(600)
                m = re.search(r'"title":"((?:[^"\\]|\\.)*)"', head) or re.search(r'"title":\s*"((?:[^"\\]|\\.)*)"', head)
                if not m or '"video"' not in head:      # not a processed video (word lists, test bank ...)
                    continue
                title = json.loads(f'"{m.group(1)}"')
            except (OSError, ValueError):
                continue
            vid = f.stem
            bv = re.match(r"bili_(BV[0-9A-Za-z]{10})", vid)
            yt = re.fullmatch(r"yt_([A-Za-z0-9_-]{11})_asr", vid)
            url = (f"/player.html?v={vid}" if kind == "local" else
                   f"https://www.bilibili.com/video/{bv.group(1)}" if bv else
                   f"https://www.youtube.com/watch?v={yt.group(1) if yt else vid}" if yt or kind == "youtube" else "")
            out.append({"id": vid, "title": title, "url": url, "asr": vid.endswith("_asr"), "local": kind == "local",
                        "mtime": f.stat().st_mtime})
    out.sort(key=lambda x: -x["mtime"])
    return out[:limit]


def app_status(port: int) -> dict:
    with JOBS_LOCK:
        jobs = list(JOBS.values())
    running = []
    for j in jobs:
        if j.state != "running" and time.time() - j.started > 1800:
            continue
        running.append({"id": j.vid, "title": getattr(j, "title", "") or j.vid, "state": j.state,
                        "done": j.finished, "total": j.progress_total() if j.state == "running" else j.total,
                        "asr": bool(j.asr_url), "feeding": j.feeding, "started": j.started})
    running.sort(key=lambda x: -x["started"])
    prof = PROFILE.payload()
    asr_ok, eff_asr = asr_ready()
    return {
        "port": port, "uptime": int(time.time() - STARTED),
        "provider": P.PROVIDERS[P.current()]["name"], "model": P.model(), "key": P.has_key(),
        "cloud": P.current() == P.CLOUD, "account": account_status(),
        "asr": asr_ok, "asr_cloud": ASR.configured(), "asr_mode": eff_asr, "asr_pref": asr_mode(),
        "local_asr": LOCAL_ASR.available(), "local_asr_model": LOCAL_ASR.model_name(),
        "ext_seen": int(time.time() - LAST_EXT) if LAST_EXT else None, "ext_browser": EXT_BROWSER,
        "profile": {k: prof[k] for k in ("setup", "level", "test", "lists", "irt")} | {"known": prof["stats"]["known"],
                    "marked": prof["stats"]["marked_known"] + prof["stats"]["marked_unknown"]},
        "jobs": running, "recent": recent_videos(),
        "downloads": [{**{k: v for k, v in d.items() if k != "cancel"}, "ann": job_progress(d.get("local_id"))}
                      for d in M.list_downloads()],
        "downloads_dir": str(M.downloads_dir()), "library_count": M.library_count(), "learn": LEARN.summary(),
        "log": applog.tail(60), "home": str(HOME), "extension_dir": str(extension_dir()),
        "platform": PU.platform_info(),
    }


def start_local_job(entry: dict, info: dict | None = None) -> dict:
    """Start making a local video's subtitles + glosses: from a subtitle file next to it, else speech
    recognition of the file. Returns {"subs": name} / {"asr": True}, or {"error": ...} when it can't."""
    vid, path = entry["id"], entry["path"]
    info = info or M.probe(path)
    if not P.has_key():
        return {"error": key_missing_msg()}
    side = M.sidecar_subtitles(path)
    cues = clean_ext_cues(side[0]) if side else []
    if cues:
        print(f"[{vid}] {len(cues)} lines from the subtitle file {side[1]}")
        get_job(vid, start=True, sub={"title": entry["title"], "duration": info["duration"], "source": "manual",
                                      "cues": cues}, save_dir=LOCAL_DATA)
        return {"subs": side[1]}
    if not info["has_audio"]:
        return {"error": "这个视频没有声音，旁边也没有英文字幕文件，没法生成字幕"}
    asr_ok, eff_asr = asr_ready()
    if not asr_ok:
        return {"error": "没有英文字幕文件，也没有可用的语音识别引擎：请安装本地模型或在「程序设置」里填写小米 MiMo API key"}
    print(f"[{vid}] starting ASR of the local file ({eff_asr})")
    get_job(vid, start=True, sub={"title": entry["title"], "duration": info["duration"], "source": "asr", "cues": []},
            save_dir=LOCAL_DATA, asr_url=f"local:{path}")
    return {"asr": True}


def annotate_download(entry: dict) -> str:
    """After a download (when asked): start its subtitles + glosses right away. Returns a note for the list."""
    if (LOCAL_DATA / f"{entry['id']}.json").exists():
        return "字幕和注释以前就生成好了"
    job = get_job(entry["id"], start=False)
    if job and job.state == "running":
        return ""
    r = start_local_job(entry)
    return f"没能生成注释：{r['error']}" if r.get("error") else ""


def local_videos() -> list:
    """Local videos for the player's list, newest first, with whether their glosses are ready."""
    out = []
    for e in M.list_videos():
        job = get_job(e["id"], start=False)
        out.append({"id": e["id"], "title": e["title"], "added": e.get("added", 0),
                    "done": (LOCAL_DATA / f"{e['id']}.json").exists(),
                    "running": bool(job and job.state == "running")})
    return out


def library_videos() -> list:
    """The downloads library for its page: each video with how far its subtitles + glosses are."""
    out = []
    for v in M.library():
        job = get_job(v["id"], start=False)
        if job and job.state == "running":
            v["ann"] = "running"
            v["pct"] = min(99, round(100 * job.finished / job.progress_total())) if job.progress_total() else 0
        elif (LOCAL_DATA / f"{v['id']}.json").exists():
            v["ann"] = "done"
        elif job and job.state == "error":
            v["ann"] = "error"
        else:
            v["ann"] = ""
        out.append(v)
    return out


# ---- 推荐片源: a list kept on the website (tools/build_recommend.py -> website/recommend.json), so it can change
# without a new release; the last copy is kept for when the site can't be reached
RECOMMEND_URL = os.environ.get("ADAPTIVE_SUBS_RECOMMEND_URL", "https://minigwen.online/recommend.json")
RECOMMEND_FILE = DATA / "recommend.json"
RECOMMEND = {"t": 0.0, "data": None}
RECOMMEND_LOCK = threading.Lock()
BILI_PAGE_RE = re.compile(r"https://www\.bilibili\.com/video/BV[0-9A-Za-z]{10}/?(\?p=\d{1,4})?")


def recommend_list(force: bool = False) -> dict:
    with RECOMMEND_LOCK:
        if RECOMMEND["data"] and not force and time.time() - RECOMMEND["t"] < 600:
            return {"data": RECOMMEND["data"]}
        import urllib.request
        err = ""
        try:
            req = urllib.request.Request(RECOMMEND_URL, headers={"User-Agent": "AdaptiveSubs", "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("rows"), list) or not isinstance(data.get("items"), dict):
                raise ValueError("片单格式不对")
            RECOMMEND.update(t=time.time(), data=data)
            try:
                RECOMMEND_FILE.parent.mkdir(parents=True, exist_ok=True)
                RECOMMEND_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            return {"data": data}
        except Exception as e:
            print(f"  recommend list: {short_err(e)}")
            err = "连不上官网（minigwen.online），请检查网络" if isinstance(e, OSError) else f"片单读取出错：{short_err(e)}"
        if not RECOMMEND["data"]:
            try:
                RECOMMEND["data"] = json.loads(RECOMMEND_FILE.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        if RECOMMEND["data"]:
            return {"data": RECOMMEND["data"], "stale": True, "error": err}
        return {"error": err or "读不到片单"}


def job_progress(vid: str) -> dict | None:
    job = get_job(vid, start=False) if vid else None
    if not job:
        return None
    return {"state": job.state, "done": job.finished, "total": job.progress_total() if job.state == "running" else job.total}


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):   # keep the console readable
        pass

    def local_only(self) -> bool:
        """Only answer requests addressed to this computer (blocks DNS-rebinding tricks)."""
        if LOCAL_HOST_RE.fullmatch(self.headers.get("Host", "")):
            return True
        self.send_error(403)
        return False

    def do_HEAD(self):
        self.send_error(405)

    def serve_static(self, path: str):
        """Only the page files are served: never the project folder (which holds .env with the keys)."""
        if path in STATIC_PAGES:
            f, base = WEB / STATIC_PAGES[path], WEB
        elif path.startswith("/assets/"):
            f, base = WEB / path.lstrip("/"), WEB / "assets"
        elif re.fullmatch(r"/data/[A-Za-z0-9_.-]+\.json", path):
            name = path.split("/")[-1]
            f, base = (DATA / name, DATA) if (DATA / name).exists() else (BUNDLE_DATA / name, BUNDLE_DATA)
        else:
            return self.send_error(404)
        try:
            f = f.resolve()
            f.relative_to(base.resolve())
            body = f.read_bytes()
        except (OSError, ValueError):
            return self.send_error(404)
        if path.startswith("/data/") and base == DATA:      # saved subtitles: word difficulty from today's table
            try:
                d = json.loads(body)
                if isinstance(d, dict) and isinstance(d.get("cues"), list):
                    body = json.dumps(A.refresh_word_difficulty(d), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            except ValueError:
                pass
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
                 ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                 ".ico": "image/x-icon"}.get(f.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")   # always serve the latest player files
        super().end_headers()

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.local_only():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/health":
            self.note_extension()
            asr_ok, eff_asr = asr_ready()
            return self.send_json({"ok": True, "ext": 4, "asr": asr_ok, "asr_mode": eff_asr, "provider": P.current(),
                                   "provider_name": P.PROVIDERS[P.current()]["name"], "model": P.model(),
                                   "key": P.has_key(), "setup": "/setup", "profile": "/profile"})
        if u.path == "/api/profile":
            if not self.ext_ok():
                return
            p = PROFILE.payload()
            if q.get("summary"):        # cheap check the extension polls: has anything changed?
                return self.send_json({k: p[k] for k in ("rev", "version", "setup", "level", "prior", "irt", "calib", "test", "lists", "stats")})
            return self.send_json(p)
        if u.path == "/api/status":
            if not self.ext_ok():
                return
            return self.send_json(app_status(self.server.server_address[1]))
        if u.path == "/api/define":
            if not self.ext_ok():
                return
            return self.send_json(PS.define(q.get("w", "")[:40]) or {"word": q.get("w", "")[:40], "zh": ""})
        if u.path == "/api/settings":
            if not self.ext_ok():
                return
            _, eff_asr = asr_ready()
            return self.send_json({
                "provider": P.current(), "config_file": str(CONFIG), "buy_url": P.BUY_URL,
                "providers": [{"id": k, "name": v["name"], "model": v["model"], "note": v["note"], "price": v["price"],
                               "key_hint": key_hint(v["key"])} for k, v in P.PROVIDERS.items()],
                "asr": {
                    "mode": asr_mode(), "effective": eff_asr,
                    "local_available": LOCAL_ASR.available(), "local_model": LOCAL_ASR.model_name(),
                    "model": os.environ.get("ASR_MODEL", "mimo-v2.5-asr"), "key_hint": key_hint("MIMO_API_KEY"),
                },
            })
        if u.path == "/api/account":
            if not self.ext_ok():
                return
            try:
                acc = P.cloud_account()
            except P.AccountError as e:
                return self.send_json({"error": str(e)})
            except Exception as e:
                return self.send_json({"error": f"暂时查不到额度：{short_err(e)[:80]}"})
            return self.send_json({**acc, "text": P.account_text(acc)})
        if u.path == "/api/open":
            vid = parse_video_id(q.get("url", ""))
            if not vid:
                return self.send_json({"error": "没认出 YouTube 视频地址，请粘贴完整链接或 11 位视频 ID"}, 400)
            if (DATA / f"{vid}.json").exists():
                return self.send_json({"id": vid, "cached": True, "file": f"{vid}.json"})
            if not P.has_key():
                return self.send_json({"error": key_missing_msg()}, 400)
            get_job(vid, start=True)
            return self.send_json({"id": vid, "cached": False})
        if u.path == "/api/focus":
            job = get_job(q.get("v", ""), start=False)
            if job:
                try:
                    with job.cond:
                        job.focus = max(0.0, float(q.get("t", 0)))
                except ValueError:
                    pass
            return self.send_json({"ok": True})
        if u.path == "/api/stream":
            job = get_job(q.get("v", ""), start=False)
            if not job:
                return self.send_json({"error": "no such job"}, 404)
            return self.stream(job)
        if u.path == "/api/ext/events":
            # long poll for the extension (its service worker has no EventSource)
            if not self.ext_ok():
                return
            job = get_job(q.get("v", ""), start=False)
            if not job:
                return self.send_json({"error": "no such job"}, 404)
            try:
                since = max(0, int(q.get("since", 0)))
            except ValueError:
                since = 0
            with job.cond:
                if since >= len(job.events) and job.state == "running":
                    job.cond.wait(timeout=8)
                events, nxt = job.events[since:], len(job.events)
            return self.send_json({"events": events, "next": nxt})
        if u.path == "/api/local/list":
            if not self.ext_ok():
                return
            return self.send_json({"videos": local_videos()})
        if u.path.startswith("/api/learn/"):
            if not self.ext_ok():
                return
            what = u.path[len("/api/learn/"):]
            if what == "history":
                return self.send_json({"videos": LEARN.history()})
            if what == "video":
                r = LEARN.video(q.get("vid", "")[:80])
                return self.send_json(r, 404 if r.get("error") else 200)
            if what == "notebook":
                return self.send_json(LEARN.notebook())
            if what == "summary":
                return self.send_json(LEARN.summary())
            return self.send_json({"error": "not found"}, 404)
        if u.path == "/api/recommend":
            if not self.ext_ok():
                return
            return self.send_json(recommend_list(force=bool(parse_qs(u.query).get("refresh"))))
        if u.path == "/api/local/library":
            if not self.ext_ok():
                return
            return self.send_json({"dir": str(M.downloads_dir()), "videos": library_videos(), "platform": PU.platform_info()})
        if re.fullmatch(r"/thumb/local_[0-9a-f]{16}\.jpg", u.path):
            return self.serve_thumb(u.path[len("/thumb/"):-4])
        if u.path.startswith("/media/"):
            return self.serve_media(u.path[len("/media/"):])
        return self.serve_static(u.path)

    def note_extension(self):
        global LAST_EXT, EXT_BROWSER
        if (self.headers.get("Origin") or "").startswith("chrome-extension://"):
            LAST_EXT = time.time()
            b = PU.browser_from_user_agent(self.headers.get("User-Agent", ""))
            if b and b != EXT_BROWSER:
                EXT_BROWSER = b
                try:
                    BROWSER_FILE.parent.mkdir(parents=True, exist_ok=True)
                    BROWSER_FILE.write_text(b, encoding="utf-8")
                except OSError:
                    pass

    def ext_ok(self) -> bool:
        if self.headers.get(EXT_HEADER) == "1":
            self.note_extension()
            return True
        self.send_json({"error": "forbidden"}, 403)
        return False

    def read_body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(min(n, 8_000_000)).decode("utf-8"))
            return body if isinstance(body, dict) else None
        except (ValueError, UnicodeDecodeError):
            return None

    def do_POST(self):
        if not self.local_only():
            return
        path = urlparse(self.path).path
        if path not in ("/api/ext/open", "/api/settings", "/api/settings/test", "/api/profile", "/api/mark", "/api/watch", "/api/explain",
                        "/api/updates", "/api/open-folder", "/api/quit", "/api/local/pick", "/api/local/open", "/api/local/play",
                        "/api/local/reveal", "/api/local/annotate", "/api/local/delete",
                        "/api/download", "/api/download/cancel", "/api/open-page", "/api/open-url", "/api/learn"):
            return self.send_json({"error": "not found"}, 404)
        if not self.ext_ok():
            return
        body = self.read_body()
        if body is None:
            return self.send_json({"error": "bad request"}, 400)
        if path == "/api/updates":
            return self.send_json(UPDATES.handle(body))
        if path == "/api/profile":
            if body.get("reset_marks"):
                PROFILE.reset_marks()
                for k in LEARN.learning_keys():      # words still in the notebook stay 不认识 (always glossed)
                    PROFILE.mark(k, "unknown")
            err = PROFILE.update(body)
            return self.send_json({"error": err}, 400) if err else self.send_json(PROFILE.payload())
        if path == "/api/explain":
            return self.explain(body)
        if path == "/api/open-folder":
            folder = {"data": HOME / "data", "logs": applog.LOG_FILE.parent if applog.LOG_FILE else HOME,
                      "extension": extension_dir(), "downloads": M.downloads_dir()}.get(str(body.get("what")))
            if body.get("what") == "downloads":
                folder.mkdir(parents=True, exist_ok=True)
            if not folder or not folder.exists():
                return self.send_json({"error": "文件夹不存在"}, 404)
            try:
                PU.open_folder(folder)
            except Exception as e:
                return self.send_json({"error": short_err(e)}, 500)
            return self.send_json({"ok": True})
        if path == "/api/quit":
            print("  quit from the control panel")
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return self.send_json({"ok": True})
        if path == "/api/mark":
            meta = {k: body[k] for k in ("kind", "b", "a", "shown", "zh", "review") if k in body}
            err = PROFILE.mark(body.get("key"), body.get("state"), meta=meta or None)
            if err:
                return self.send_json({"error": err}, 400)
            LEARN.on_mark(body.get("key"), body.get("state"), body)     # 不认识 <-> notebook
            pl = PROFILE.payload()
            return self.send_json({"ok": True, "rev": pl["rev"], "irt": pl["irt"], "calib": pl["calib"]})
        if path == "/api/watch":
            err = PROFILE.record_watch(body)
            if err:
                return self.send_json({"error": err}, 400)
            LEARN.touch(str(body.get("vid") or ""), looked=[x.get("key") for x in (body.get("lookups") or [])[:100] if isinstance(x, dict)])
            pl = PROFILE.payload()
            return self.send_json({"ok": True, "rev": pl["rev"], "irt": pl["irt"], "calib": pl["calib"], "temp_unknown": pl["temp_unknown"]})
        if path == "/api/open-page":
            # a recommended Bilibili video in the viewer's own browser (the extension adds the subtitles there)
            url = str(body.get("url", ""))
            if not BILI_PAGE_RE.fullmatch(url):
                return self.send_json({"error": "只能打开 B 站视频页面"}, 400)
            open_in_browser(url)
            return self.send_json({"ok": True})
        if path == "/api/open-url":
            # a link in the program's window that leaves the program (website, store, 爱发电, dictionary ...)
            url = str(body.get("url", ""))
            if len(url) > 2000 or not re.fullmatch(r"https?://[^\s\\]+", url):
                return self.send_json({"error": "只能打开网页链接"}, 400)
            prefer = body.get("browser") if body.get("browser") in PU.BROWSERS else None
            return self.send_json({"ok": True, "browser": open_in_browser(url, prefer)})
        if path.startswith("/api/local/") or path.startswith("/api/download"):
            return self.local_api(path, body)
        if path == "/api/learn":
            return self.learn_api(body)
        if path == "/api/settings":
            return self.save_settings(body)
        if path == "/api/settings/test":
            return self.test_settings()
        vid = str(body.get("id", ""))
        youtube = body.get("source") == "youtube"
        # YouTube: the id is the video id; the server fetches the subtitles itself (the page can't: YouTube's
        # caption files only answer its own player) and keeps the result with the player's, so a video done
        # in one shows up done in the other. A video without English subtitles may have been recognised
        # before (speech recognition result, kept with the extension's).
        if not (YT_ID_RE if youtube else EXT_ID_RE).fullmatch(vid):
            return self.send_json({"error": "bad id"}, 400)
        saved = (DATA if youtube else EXT_DATA) / f"{vid}.json"
        if youtube and not saved.exists() and (EXT_DATA / f"yt_{vid}_asr.json").exists():
            vid = f"yt_{vid}_asr"
            saved = EXT_DATA / f"{vid}.json"
        if body.get("force"):
            # Re-annotate an existing video (reuses existing subtitle/ASR text so ASR isn't paid twice)
            if not P.has_key():
                return self.send_json({"error": key_missing_msg()}, 400)
            reuse_sub = None
            save_dir = DATA if (youtube and not vid.endswith("_asr")) else EXT_DATA
            if saved.exists():
                try:
                    old = json.loads(saved.read_text(encoding="utf-8"))
                    old_cues = [{"s": c["s"], "e": c["e"], "text": c["text"]}
                                for c in (old.get("cues") or []) if c.get("text")]
                    if old_cues:
                        vmeta = old.get("video") or {}
                        reuse_sub = {
                            "title": vmeta.get("title") or str(body.get("title") or vid)[:200],
                            "duration": vmeta.get("duration") or float(body.get("duration") or 0),
                            "source": old.get("source") or ("asr" if vid.endswith("_asr") else "manual"),
                            "cues": old_cues,
                        }
                except (OSError, ValueError):
                    pass
                saved.unlink(missing_ok=True)
            with JOBS_LOCK:
                old_job = JOBS.pop(vid, None)
                if old_job:
                    old_job.aborted = True
            if reuse_sub:
                print(f"[{vid}] regenerating annotations ({len(reuse_sub['cues'])} lines, source={reuse_sub['source']})")
                get_job(vid, start=True, sub=reuse_sub, save_dir=save_dir)
                return self.send_json({"id": vid, "cached": False})
            # Fall through if no saved file existed (normal fresh open)
        if saved.exists():          # done before: send the whole result at once
            data = json.loads(saved.read_text(encoding="utf-8"))
            tags = tag_only_lines(data)
            if tags:                 # "<chinese>" for cheering / music (made before tags were filtered): no speech there
                for i in tags:
                    data["cues"][i].update(text="", notes=[], zh="")
                saved.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                print(f"[{vid}] removed {len(tags)} non-speech labels (<chinese> ...) from the saved subtitles")
            if refusal_lines(data):  # made before refusals were detected: blank them now, fix in the background
                for i in refusal_lines(data):
                    data["cues"][i].update(text="", notes=[], zh="")
                threading.Thread(target=repair_saved, args=(vid, saved), daemon=True).start()
            LEARN.touch(vid, title=str(body.get("title") or ""))
            return self.send_json({"id": vid, "cached": True, "data": A.refresh_word_difficulty(data)})
        if youtube and body.get("subs_only"):
            # the extension shows the plain English first; glosses are generated only after a click
            # (then the subtitles fetched here are used, not fetched again). No API key needed for this.
            job = get_job(vid, start=False)
            if job and job.state == "running":
                return self.send_json({"id": vid, "cached": False, "running": True})
            return self.youtube_subs(vid)
        if not P.has_key():
            return self.send_json({"error": key_missing_msg()}, 400)
        try:
            duration = float(body.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        title = str(body.get("title") or vid)[:200]
        if body.get("probe"):       # the extension asks: done before / still running? (starts nothing)
            job = get_job(vid, start=False)
            if job and job.state == "running":
                return self.send_json({"id": vid, "cached": False, "running": True})
            asr_ok, eff_asr = asr_ready()
            if body.get("source") == "asr" and not asr_ok:
                return self.send_json({"error": "noasr"})
            return self.send_json({"id": vid, "cached": False, "asr_mode": eff_asr})
        if youtube:
            with YT_SUBS_LOCK:
                sub = YT_SUBS.pop(vid, None)
            get_job(vid, start=True, sub=sub)
            LEARN.touch(vid, title=title)
            return self.send_json({"id": vid, "cached": False})
        if body.get("source") == "asr":
            # no subtitles: recognise the speech. The server builds the URL itself, from a Bilibili BV id or a
            # YouTube video id only (never a URL from the page).
            bvid, yt = str(body.get("bvid", "")), str(body.get("yt", ""))
            if re.fullmatch(r"BV[0-9A-Za-z]{10}", bvid):
                try:
                    page = min(max(int(body.get("p") or 1), 1), 1000)
                except (TypeError, ValueError):
                    page = 1
                url = f"https://www.bilibili.com/video/{bvid}/?p={page}"
            elif YT_ID_RE.fullmatch(yt) and vid == f"yt_{yt}_asr":
                url = f"https://www.youtube.com/watch?v={yt}"
            else:
                return self.send_json({"error": "bad video"}, 400)
            asr_ok, eff_asr = asr_ready()
            if not asr_ok:
                return self.send_json({"error": "没有可用的语音识别引擎：请安装本地模型或在「程序设置」里填写小米 MiMo API key"}, 400)
            print(f"[{vid}] starting ASR ({eff_asr}: {LOCAL_ASR.model_name() if eff_asr == 'local' else os.environ.get('ASR_MODEL', 'mimo-v2.5-asr')})")
            get_job(vid, start=True, sub={"title": title, "duration": duration, "source": "asr", "cues": []},
                    save_dir=EXT_DATA, asr_url=url)
            LEARN.touch(vid, title=title)
            return self.send_json({"id": vid, "cached": False})
        cues = clean_ext_cues(body.get("cues"))
        if not cues:
            return self.send_json({"error": "字幕是空的"}, 400)
        sub = {"title": title, "duration": duration,
               "source": "auto" if body.get("source") == "auto" else "manual", "cues": cues}
        get_job(vid, start=True, sub=sub, save_dir=EXT_DATA)
        LEARN.touch(vid, title=title)
        return self.send_json({"id": vid, "cached": False})

    # --------------------------------------------- 视频回顾 / 单词本 / 短语录 ---

    def learn_api(self, body: dict):
        op, key = str(body.get("op") or ""), str(body.get("key") or "").lower().strip()
        if op == "add":
            items = body.get("items") if isinstance(body.get("items"), list) else []
            r = LEARN.add(items)
        elif op == "remove":
            LEARN.remove(key)
            r = {}
        elif op == "master":
            LEARN.master(key)
            r = {}
        elif op == "unmaster":
            LEARN.unmaster(key)
            r = {}
        elif op == "review":
            e = LEARN.review(key, str(body.get("grade") or ""))
            if e is None:
                return self.send_json({"error": "这个词不在复习队列里"}, 400)
            r = {"entry": e}
        elif op == "forget":
            LEARN.forget(str(body.get("vid") or ""))
            r = {}
        elif op == "jump":
            vid = str(body.get("vid") or "")[:80]
            try:
                t = max(0.0, float(body.get("t") or 0))
            except (TypeError, ValueError):
                t = 0.0
            if re.fullmatch(r"local_[0-9a-f]{16}", vid):
                if not M.get(vid):
                    return self.send_json({"error": "找不到这个视频文件，可能被移动或删除了"}, 404)
                self.open_player(vid, t)
                return self.send_json({"ok": True})
            url = video_page_url(vid, t)
            if not url:
                return self.send_json({"error": "这条视频没法跳转"}, 400)
            open_in_browser(url)
            return self.send_json({"ok": True, "url": url})
        else:
            return self.send_json({"error": "bad op"}, 400)
        return self.send_json({"ok": True, **r, **LEARN.summary()})

    # ---------------------------------------------- local videos + downloads ---

    def open_player(self, vid: str, t: float = 0):
        """Show a local video in the browser (the program's window keeps the control panel)."""
        open_in_browser(f"http://127.0.0.1:{self.server.server_address[1]}/player.html?v={vid}" + (f"&t={int(t)}" if t else ""))

    def local_api(self, path: str, body: dict):
        if path == "/api/local/pick":
            if not M.DIALOG_LOCK.acquire(blocking=False):
                return self.send_json({"error": "选择文件的窗口已经开着了（可能在其他窗口后面）"})
            try:
                start_dir = M.last_dir() or (str(M.downloads_dir()) if M.downloads_dir().is_dir() else None)
                picked = M.pick_file(start_dir, window=WINDOW)
            except Exception as e:
                return self.send_json({"error": f"打不开选择文件的窗口：{short_err(e)}"}, 500)
            finally:
                M.DIALOG_LOCK.release()
            if not picked:
                return self.send_json({"cancelled": True})
            if Path(picked).suffix.lower() in (".srt", ".vtt", ".ass", ".txt"):
                return self.send_json({"error": "请选择视频文件；字幕文件和视频放在同一个文件夹、名字相同就会自动使用"})
            entry = M.register(picked)
            print(f"[{entry['id']}] local video: {picked}")
            if body.get("play"):
                self.open_player(entry["id"])
            return self.send_json({"id": entry["id"], "title": entry["title"]})
        if path == "/api/local/play":
            entry = M.get(str(body.get("id", "")))
            if not entry:
                return self.send_json({"error": "找不到这个视频文件，可能被移动或删除了"}, 404)
            self.open_player(entry["id"])
            return self.send_json({"ok": True})
        if path == "/api/local/reveal":
            entry = M.get(str(body.get("id", "")))
            if not entry:
                return self.send_json({"error": "找不到这个视频文件，可能被移动或删除了"}, 404)
            PU.reveal_file(entry["path"])
            return self.send_json({"ok": True})
        if path == "/api/local/open":
            return self.local_open(body)
        if path == "/api/local/annotate":
            entry = M.get(str(body.get("id", "")))
            if not entry:
                return self.send_json({"error": "找不到这个视频文件，可能被移动或删除了"}, 404)
            if not P.has_key():
                return self.send_json({"error": key_missing_msg()}, 400)
            note = annotate_download(entry)
            return self.send_json({"error": note} if note.startswith("没能") else {"ok": True, "note": note})
        if path == "/api/local/delete":
            entry = M.get(str(body.get("id", "")))
            if not entry:
                return self.send_json({"error": "找不到这个视频文件，可能已经删除了"}, 404)
            with JOBS_LOCK:                  # stop making its glosses: the file is going away
                job = JOBS.pop(entry["id"], None)
                if job:
                    job.aborted = True
            err = M.recycle(entry)
            if err:
                return self.send_json({"error": err})
            print(f"[{entry['id']}] moved to the Recycle Bin: {entry['path']}")
            return self.send_json({"ok": True})
        if path == "/api/download":
            url = M.normalize_url(str(body.get("url", "")))
            if not url:
                return self.send_json({"error": "没认出 B 站或 YouTube 视频链接，请粘贴完整的视频地址"}, 400)
            print(f"  download requested: {url}")
            if body.get("annotate") and not P.has_key():
                return self.send_json({"error": key_missing_msg()}, 400)
            title = re.sub(r"\s+", " ", str(body.get("title") or "")).strip()[:120] or None
            task = M.start_download(url, fetch_subs=lambda yid: fetch_subtitles(yid)["cues"],
                                    after=annotate_download if body.get("annotate") else None,
                                    title=title, extra={"hardsub": True} if body.get("hardsub") else None)
            return self.send_json({k: v for k, v in task.items() if k != "cancel"})
        if path == "/api/download/cancel":
            return self.send_json({"ok": M.cancel_download(str(body.get("id", "")))})
        return self.send_json({"error": "not found"}, 404)

    def local_open(self, body: dict):
        """A local video for the player: the saved result, or start making its subtitles
        (from a subtitle file next to it, else speech recognition of the file)."""
        entry = M.get(str(body.get("id", "")))
        if not entry:
            return self.send_json({"error": "找不到这个视频文件（可能被移动、改名或删除了），请重新选择"}, 404)
        vid, path = entry["id"], entry["path"]
        LEARN.touch(vid, title=entry["title"])
        info = M.probe(path)
        video = {"id": vid, "title": entry["title"], "duration": round(info["duration"], 2), "local": True,
                 "src": f"/media/{vid}", "playable": info["playable"], "vcodec": info["vcodec"], "hardsub": bool(entry.get("hardsub"))}
        saved = LOCAL_DATA / f"{vid}.json"
        if body.get("force"):
            # make the glosses again: the subtitle / speech-recognition text is reused (not recognised twice)
            if not P.has_key():
                return self.send_json({"id": vid, "error": key_missing_msg(), "video": video})
            reuse = None
            try:
                old = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else None
                cues = [{"s": c["s"], "e": c["e"], "text": c["text"]} for c in (old or {}).get("cues", []) if c.get("text")]
                if cues:
                    reuse = {"title": entry["title"], "duration": info["duration"], "source": old.get("source") or "manual", "cues": cues}
            except (OSError, ValueError):
                pass
            with JOBS_LOCK:
                old_job = JOBS.pop(vid, None)
                if old_job:
                    old_job.aborted = True
            saved.unlink(missing_ok=True)
            if reuse:
                print(f"[{vid}] regenerating annotations ({len(reuse['cues'])} lines)")
                get_job(vid, start=True, sub=reuse, save_dir=LOCAL_DATA)
                return self.send_json({"id": vid, "cached": False, "video": video})
        if saved.exists():
            try:
                data = json.loads(saved.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if data:
                for i in tag_only_lines(data) + refusal_lines(data):
                    data["cues"][i].update(text="", notes=[], zh="")
                data["cues"] = [c for c in data["cues"] if c.get("text")]
                data["video"] = {**data.get("video", {}), **video}
                return self.send_json({"id": vid, "cached": True, "data": A.refresh_word_difficulty(data), "video": video})
        job = get_job(vid, start=False)
        if job and job.state == "running":
            return self.send_json({"id": vid, "cached": False, "running": True, "asr": bool(job.asr_url), "video": video})
        return self.send_json({"id": vid, "cached": False, **start_local_job(entry, info), "video": video})

    def serve_thumb(self, vid: str):
        entry = M.get(vid)
        f = M.thumbnail(entry, LOCAL_DATA / "thumbs") if entry else None
        if not f:
            return self.send_error(404)
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def serve_media(self, vid: str):
        """A local video file, with range requests (the player seeks by asking for byte ranges)."""
        entry = M.get(vid)
        if not entry:
            return self.send_error(404)
        path = entry["path"]
        try:
            size = os.path.getsize(path)
        except OSError:
            return self.send_error(404)
        start, end = 0, size - 1
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if m and (m[1] or m[2]):
            if m[1]:
                start = int(m[1])
                end = min(int(m[2]), size - 1) if m[2] else size - 1
            else:
                start = max(0, size - int(m[2]))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", M.media_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    data = f.read(min(1 << 20, left))
                    if not data:
                        break
                    self.wfile.write(data)
                    left -= len(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return                      # the player cancels ranges it no longer needs: normal

    def youtube_subs(self, vid: str):
        """English subtitles of a YouTube video for the extension, without generating glosses."""
        try:
            sub = fetch_subtitles(vid)
        except NoSubtitles:
            return self.send_json({"id": vid, "nosubs": True, "error": "这个视频没有英文字幕"})
        except FetchFailed as e:
            print(f"[{vid}] 连不上 YouTube（{e}一直超时）")
            return self.send_json({"id": vid, "retry": True,
                                   "error": f"连不上 YouTube：{e}超时，已自动重试 {NET_TRIES} 次。可能是网络或代理不稳定，请点「重试」。"})
        except Exception as e:
            if e.__class__.__name__ == "DownloadError":      # private / removed / region-locked ...
                return self.send_json({"id": vid, "error": f"YouTube 拒绝了这个视频：{short_err(e)}"})
            traceback.print_exc()
            return self.send_json({"id": vid, "error": f"获取字幕失败：{short_err(e)}"})
        with YT_SUBS_LOCK:
            YT_SUBS[vid] = sub
            while len(YT_SUBS) > 30:                       # videos opened but never glossed
                YT_SUBS.pop(next(iter(YT_SUBS)))
        print(f"[{vid}] {len(sub['cues'])} lines of English subtitles ({sub['source']}); glosses when asked: {sub['title']}")
        return self.send_json({"id": vid, "cached": False, "cues": sub["cues"], "source": sub["source"]})

    def explain(self, body: dict):
        """Meaning of a clicked word in its sentence (words the annotations didn't cover).
        The dictionary only has general senses ("ligature" = 绳); this asks the annotation model what the
        word means here. Cached on disk by call_json, so the same word in the same line costs nothing again."""
        word = A.clean(str(body.get("word", "")))[:40]
        sentence = A.clean(str(body.get("sentence", "")))[:400]
        if not re.fullmatch(r"[A-Za-z][A-Za-z'’-]{0,39}", word) or not sentence:
            return self.send_json({"error": "bad request"}, 400)
        if not P.has_key():
            return self.send_json({"error": key_missing_msg()}, 400)
        try:
            data = A.call_json(client(), P.model(), "none", EXPLAIN_PROMPT, {"word": word, "sentence": sentence})
        except P.AccountError as e:
            return self.send_json({"error": str(e)}, 402)
        except Exception as e:
            return self.send_json({"error": f"查询失败：{short_err(e)[:80]}"}, 502)
        zh = A.clean(str(data.get("zh") or ""))[:16]
        if not zh:
            return self.send_json({"zh": ""})
        return self.send_json({"zh": zh, "pos": A.clean(str(data.get("pos") or ""))[:8],
                               "base": A.clean(str(data.get("base") or ""))[:40].lower(),
                               "note": A.clean(str(data.get("note") or ""))[:40]})

    def save_settings(self, body: dict):
        updates = {}
        prov = str(body.get("provider", ""))
        if prov:
            if prov not in P.PROVIDERS:
                return self.send_json({"error": "未知的注释模型"}, 400)
            updates["ANNOTATION_PROVIDER"] = prov
        amode = str(body.get("asr_mode", "")).strip().lower()
        if amode:
            if amode not in ("local", "cloud"):
                return self.send_json({"error": "未知的语音识别模式"}, 400)
            updates["ASR_MODE"] = amode
        keys = body.get("keys") if isinstance(body.get("keys"), dict) else {}
        for pid, val in keys.items():
            if pid not in P.PROVIDERS or not isinstance(val, str):
                continue
            val = val.strip()
            if val == "":
                continue                       # empty field: keep the saved key
            if pid == P.CLOUD and val != "-":
                val = P.normalize_code(val)
                if not re.fullmatch(r"[A-Z0-9-]{10,60}", val):
                    return self.send_json({"error": "激活码格式不对：应该形如 AS-XXXX-XXXX-XXXX-XXXX"}, 400)
            if val == "-":
                updates[P.PROVIDERS[pid]["key"]] = ""          # "-": remove
            elif re.fullmatch(r"[A-Za-z0-9_\-.]{10,200}", val):
                updates[P.PROVIDERS[pid]["key"]] = val
            else:
                return self.send_json({"error": f"{P.PROVIDERS[pid]['name']} 的 key 格式不对（不能有空格或中文）"}, 400)
        save_config(updates)
        _, eff_asr = asr_ready()
        print(f"  settings saved: annotation model = {P.model()}, asr = {eff_asr} (pref={asr_mode()}), keys: "
              + ", ".join(f"{k}={'yes' if P.has_key(k) else 'no'}" for k in P.PROVIDERS))
        return self.send_json({"ok": True, "provider": P.current(), "asr_mode": eff_asr, "asr_pref": asr_mode()})

    def test_settings(self):
        """Check each saved key with a free request (list models)."""
        out, detail = {}, {}
        for pid in P.PROVIDERS:
            if not P.has_key(pid):
                out[pid] = "未填写"
                continue
            if pid == P.CLOUD:
                try:
                    acc = P.cloud_account()
                    detail[pid] = P.account_text(acc)
                    out[pid] = "ok" if (acc.get("remaining_ratio") or 0) > 0 else "token 已用完，请续费"
                except P.AccountError as e:
                    out[pid] = str(e).removeprefix("官方服务：")
                except Exception as e:
                    out[pid] = f"连接失败：{short_err(e)[:80]}"
                continue
            try:
                P.client(pid).with_options(timeout=15, max_retries=0).models.list()
                out[pid] = "ok"
            except Exception as e:
                code = getattr(e, "status_code", None)
                out[pid] = "key 无效" if code in (401, 403) else f"连接失败：{short_err(e)[:80]}"
        return self.send_json({"results": out, "detail": detail})

    def stream(self, job: Job):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        i = 0
        try:
            while True:
                with job.cond:
                    if i >= len(job.events):
                        job.cond.wait(timeout=15)
                    batch = job.events[i:]
                    i = len(job.events)
                if not batch:
                    self.wfile.write(b": ping\n\n")     # keep-alive
                    self.wfile.flush()
                    continue
                for typ, data in batch:
                    self.wfile.write(f"event: {typ}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()
                if any(t in ("done", "fail") for t, _ in batch):
                    return
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


def main():
    HOME.mkdir(parents=True, exist_ok=True)
    A.load_dotenv(CONFIG)
    A.CACHE_DIR = HOME / ".cache"
    M.init(LOCAL_DATA)
    ap =argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--open", action="store_true", help="open the player in the browser once the server is up")
    ap.add_argument("--app", action="store_true", help="packaged program: open the settings page if no key is set")
    ap.add_argument("--gui", action="store_true", help="show the control panel in a window (no console needed)")
    args = ap.parse_args()
    if args.host not in ("127.0.0.1", "localhost"):
        sys.exit("Adaptive Subs only listens on this computer (127.0.0.1): it holds your API keys.")
    want_browser = (args.open or args.app) and not args.gui and not os.environ.get("ASUBS_NO_BROWSER")

    def open_browser(port):
        if not want_browser:
            return
        page = "player.html" if args.open else ("setup" if not P.has_key() else None)   # speech recognition is optional
        if page:
            threading.Timer(1.0, open_in_browser, [f"http://{args.host}:{port}/{page}"]).start()

    # Port busy? If it's this server already running, just open it; if it's something else
    # (e.g. an old plain file server, which has no live features), move to the next free port.
    port, httpd = args.port, None
    for candidate in range(args.port, args.port + 20):
        try:
            httpd = Server((args.host, candidate), Handler)
            port = candidate
            break
        except OSError:
            if is_live_server(args.host, candidate):
                print(f"Adaptive Subs is already running: http://{args.host}:{candidate}/player.html")
                if args.gui:                       # second start: just show the running program's panel
                    return run_window(f"http://{args.host}:{candidate}/app", None)
                open_browser(candidate)
                if want_browser:
                    time.sleep(2)
                return
            print(f"  port {candidate} is in use by another program, trying {candidate + 1}…")
    if httpd is None:
        sys.exit(f"No free port between {args.port} and {args.port + 19}.")

    # warm up spaCy + the difficulty table in the background, so the first video starts faster
    def warm():
        with NLP_LOCK:
            A.nlp()
        A.load_difficulty()
    threading.Thread(target=warm, daemon=True).start()

    key = "yes" if P.has_key() else "NO"
    asr_ok, eff_asr = asr_ready()
    asr_desc = (f"local ({LOCAL_ASR.model_name()})" if eff_asr == "local" and asr_ok else
                f"cloud (MiMo)" if eff_asr == "cloud" and asr_ok else "NO")
    print(f"\n  Adaptive Subs: http://{args.host}:{port}/player.html")
    print(f"  annotation model: {P.PROVIDERS[P.current()]['name']} ({P.model()}), key: {key} | speech recognition: {asr_desc}")
    print(f"  settings: http://{args.host}:{port}/setup   (saved in {CONFIG})\n")
    open_browser(port)
    if args.gui and os.environ.get("ASUBS_HEADLESS"):
        args.gui = False             # tests / automation: serve only, no window
    if args.gui:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        # always the control panel (its intro plays); without a key its stage leads to the settings
        return run_window(f"http://{args.host}:{port}/app", httpd)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


QUIT_TEXT = ("关闭窗口会停止 Adaptive Subs，B 站插件就不能生成注释了。\n"
             "看视频时可以把窗口最小化。确定要退出吗？")


def run_window(url: str, httpd):
    """The program's window: the control panel in a native window (Edge WebView2 on Windows, WKWebView on macOS).
    Closing it stops the program. Without a webview backend, the panel opens in the browser instead."""
    global WINDOW
    try:
        import webview
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True     # target=_blank links -> the browser
        webview.settings["ALLOW_DOWNLOADS"] = True                    # allow CSV export from /learn inside WKWebView
        w, h = window_size()
        WINDOW = webview.create_window("Adaptive Subs", url, width=w, height=h, min_size=(min(w, 760), min(h, 520)),
                                       confirm_close=True, background_color="#04060e")  # = the intro: no white flash on launch
        loc = {
            "global.quitConfirmation": QUIT_TEXT, "global.ok": "退出", "global.cancel": "取消",
            "cocoa.menu.about": "关于", "cocoa.menu.services": "服务",
            "cocoa.menu.view": "显示", "cocoa.menu.edit": "编辑",
            "cocoa.menu.hide": "隐藏", "cocoa.menu.hideOthers": "隐藏其他",
            "cocoa.menu.showAll": "全部显示", "cocoa.menu.quit": "退出",
            "cocoa.menu.fullscreen": "进入全屏幕",
            "cocoa.menu.cut": "剪切", "cocoa.menu.copy": "拷贝",
            "cocoa.menu.paste": "粘贴", "cocoa.menu.selectAll": "全选",
        }
        webview.start(localization=loc, private_mode=False, storage_path=str(HOME / "webview"))
    except Exception as e:
        WINDOW = None
        print(f"  could not open the window ({short_err(e)}); opening the control panel in the browser")
        open_in_browser(url.replace("setup?app=1", "setup").replace("/app", "/app?browser=1"))
        if httpd is None:
            return
        while True:                     # keep serving; "退出程序" in the panel stops it
            time.sleep(3600)
    os._exit(0)


def window_size() -> tuple[int, int]:
    """1040 x 760, or smaller to fit the screen's visible work area, in logical pixels."""
    return PU.window_size()


def dark_mode() -> bool:
    return PU.dark_mode()


def is_live_server(host: str, port: int) -> bool:
    import urllib.request
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{host}:{port}/api/health", timeout=1.5) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("ok"))
    except Exception:
        return False


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
