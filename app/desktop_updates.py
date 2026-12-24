"""Desktop release notifications. Only display text from the public manifest."""
import json
import re
import sys
import threading
import urllib.request
from datetime import date
from pathlib import Path

from desktop_version import VERSION


def version_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2}", value):
        raise ValueError("invalid release version")
    return tuple(map(int, value.split(".")))


def fetch_release():
    req = urllib.request.Request("https://minigwen.online/latest.json",
                                 headers={"User-Agent": "Mozilla/5.0 AdaptiveSubs", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=8) as response:
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("manifest too large")
        data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("invalid manifest")
    version_key(data.get("version"))
    notes = data.get("highlights", [])
    if not isinstance(notes, list):
        notes = []
    return {"version": data["version"], "notes": [s[:200] for s in notes[:6] if isinstance(s, str)]}


class Updates:
    def __init__(self, folder: Path):
        self.path = folder / "desktop-updates.json"
        self.lock = threading.Lock()
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        self.state = state if isinstance(state, dict) else {}

    def handle(self, body):
        with self.lock:
            action = body.get("action")
            today = date.today().isoformat()
            state = self.state.copy()
            manual = action == "check"
            error = None
            if action == "settings" and isinstance(body.get("enabled"), bool):
                state["enabled"] = body["enabled"]
            elif action in ("later", "skip"):
                if not state.get("version") or body.get("version") != state.get("version"):
                    return {"error": "版本信息已变化，请重新检查"}
                state[action] = today if action == "later" else state["version"]
            elif action not in ("auto", "check"):
                return {"error": "无效的更新操作"}

            enabled = state.get("enabled", True)
            if manual or (action == "auto" and enabled and state.get("checked") != today):
                try:
                    state.update(fetch_release(), checked=today)
                except (OSError, ValueError, RecursionError):
                    state.update(checked=today)
                    error = "暂时无法获取更新，请稍后重试"

            if state != self.state:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = self.path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(state), encoding="utf-8")
                    tmp.replace(self.path)
                except OSError:
                    return {"error": "无法保存更新设置，请检查数据目录权限"}
                self.state = state

            latest = state.get("version")
            try:
                newer = version_key(latest) > version_key(VERSION)
            except ValueError:
                newer = False
            show = newer and (manual or (enabled and state.get("skip") != latest and state.get("later") != today))
            return {"current": VERSION, "enabled": enabled, "error": error,
                    "latest": latest if show else None, "notes": state.get("notes", []) if show else [],
                    "platform": "mac" if sys.platform == "darwin" else "win" if sys.platform == "win32" else "download"}
