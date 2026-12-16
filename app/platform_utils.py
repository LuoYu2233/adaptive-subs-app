"""Cross-platform OS helpers for Windows, macOS, and Linux.

Keeps all platform-specific desktop integrations (paths, file dialogs, Trash/Recycle Bin,
Finder/Explorer reveal, alert boxes, screen metrics) in one place so the rest of the app
stays platform-neutral.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"


def platform_info() -> dict:
    """Short labels for the web UI so messages match the user's OS."""
    if IS_MAC:
        return {"os": "macos", "file_manager": "访达", "trash": "废纸篓"}
    if IS_WIN:
        return {"os": "windows", "file_manager": "文件资源管理器", "trash": "回收站"}
    return {"os": "linux", "file_manager": "文件管理器", "trash": "回收站"}


def app_home(anchor_file: Path) -> Path:
    """Where settings, profile, cache, and logs live.

    - ASUBS_HOME env var always wins (tests / custom location)
    - Packaged program:
        * macOS:   ~/Library/Application Support/AdaptiveSubs
        * Windows: %LOCALAPPDATA%\\AdaptiveSubs
        * Linux:   $XDG_DATA_HOME/AdaptiveSubs (or ~/.local/share/AdaptiveSubs)
    - From source: repository root (parent of app/)
    """
    if os.environ.get("ASUBS_HOME"):
        return Path(os.environ["ASUBS_HOME"])
    if getattr(sys, "frozen", False):
        if IS_MAC:
            return Path.home() / "Library" / "Application Support" / "AdaptiveSubs"
        if IS_WIN:
            return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AdaptiveSubs"
        xdg = os.environ.get("XDG_DATA_HOME")
        return (Path(xdg) if xdg else (Path.home() / ".local" / "share")) / "AdaptiveSubs"
    return anchor_file.resolve().parent.parent


def extension_dir(anchor_file: Path) -> Path:
    """The browser extension folder for packaged builds or running from source."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        if IS_MAC:
            # AdaptiveSubs.app/Contents/MacOS/AdaptiveSubs
            # Prefer bundled Resources/浏览器插件 (works even when dragged to /Applications)
            cands = [
                exe_dir.parent / "Resources" / "浏览器插件",
                meipass / "浏览器插件",
                exe_dir.parent.parent.parent / "浏览器插件",
                exe_dir / "浏览器插件",
            ]
        else:
            cands = [
                exe_dir / "浏览器插件",
                exe_dir.parent / "浏览器插件",
                meipass / "浏览器插件",
            ]
        for cand in cands:
            if cand.exists():
                return cand
        return cands[0]
    return anchor_file.resolve().parent.parent / "extension"


def downloads_dir() -> Path:
    """Default folder for downloaded videos."""
    if IS_MAC:
        return Path.home() / "Movies" / "Adaptive Subs"
    if IS_WIN:
        base = None
        try:
            import ctypes
            # FOLDERID_Videos {18989B1D-99B5-455B-841C-AB7C74E4DDFC}
            guid = (ctypes.c_byte * 16)(*uuid.UUID("18989B1D-99B5-455B-841C-AB7C74E4DDFC").bytes_le)
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(out)) == 0:
                base = Path(out.value)
                ctypes.windll.ole32.CoTaskMemFree(out)
        except Exception:
            base = None
        return (base or (Path.home() / "Videos")) / "Adaptive Subs"
    return Path.home() / "Videos" / "Adaptive Subs"


def open_folder(folder: Path) -> None:
    """Open a folder in Finder (macOS), Explorer (Windows), or xdg-open (Linux)."""
    if IS_MAC:
        subprocess.Popen(["open", str(folder)])
    elif IS_WIN:
        os.startfile(str(folder))
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def reveal_file(path: str | Path) -> None:
    """Highlight a file in Finder (macOS) or File Explorer (Windows)."""
    p = str(path)
    if IS_MAC:
        subprocess.Popen(["open", "-R", p])
    elif IS_WIN:
        subprocess.Popen(["explorer", f"/select,{p}"])
    else:
        subprocess.Popen(["xdg-open", str(Path(p).parent)])


def trash_files(paths: list[Path]) -> str | None:
    """Move files to Trash / Recycle Bin. Returns an error string on failure, or None on success."""
    if IS_MAC:
        try:
            import Foundation
            fm = Foundation.NSFileManager.defaultManager()
            for item in paths:
                url = Foundation.NSURL.fileURLWithPath_(str(item))
                ok, _resulting, err = fm.trashItemAtURL_resultingItemURL_error_(url, None, None)
                if not ok:
                    desc = str(err.localizedDescription()) if err else "未知错误"
                    return f"没能移到废纸篓：{desc[:80]}"
            return None
        except ImportError:
            # Fallback if PyObjC is unavailable (e.g. headless minimal install)
            try:
                script = (
                    "on run argv\n"
                    "  tell application \"Finder\"\n"
                    "    repeat with p in argv\n"
                    "      delete (POSIX file p as alias)\n"
                    "    end repeat\n"
                    "  end tell\n"
                    "end run"
                )
                res = subprocess.run(["osascript", "-e", script, "--", *[str(x) for x in paths]],
                                     capture_output=True, text=True, timeout=30)
                if res.returncode != 0:
                    return f"没能移到废纸篓：{(res.stderr or '').strip()[:80]}"
                return None
            except Exception as e:
                return f"没能移到废纸篓：{str(e)[:80]}"
        except Exception as e:
            return f"没能移到废纸篓：{str(e)[:80]}"

    if IS_WIN:
        try:
            import ctypes
            from ctypes import wintypes

            class SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p),
                            ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
            FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
            names = ctypes.create_unicode_buffer("\0".join(str(x) for x in paths) + "\0\0")
            op = SHFILEOPSTRUCTW(None, FO_DELETE, ctypes.cast(names, ctypes.c_void_p), None,
                                 FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, False, None, None)
            rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            if rc or op.fAnyOperationsAborted:
                return f"没能删除（错误 {rc}），文件可能正在被其他程序使用"
            return None
        except Exception as e:
            return f"没能删除：{str(e)[:80]}"

    # Linux fallback
    try:
        import shutil
        if shutil.which("gio"):
            res = subprocess.run(["gio", "trash", *[str(x) for x in paths]], capture_output=True, text=True)
            if res.returncode == 0:
                return None
        for item in paths:
            item.unlink(missing_ok=True)
        return None
    except Exception as e:
        return f"没能删除：{str(e)[:80]}"


def pick_video_file(initial_dir: str | None, video_exts: tuple[str, ...], window=None) -> str | None:
    """Show the native OS file-open dialog for picking a video file. Returns path or None if cancelled."""
    if IS_MAC:
        # Prefer pywebview's native NSOpenPanel (thread-safe via AppHelper.callAfter) when GUI window is active
        if window is not None:
            try:
                import webview
                pattern = ";".join(f"*{e}" for e in video_exts)
                ft = (f"视频文件 ({pattern})", "所有文件 (*.*)")
                res = window.create_file_dialog(
                    webview.FileDialog.OPEN,
                    directory=initial_dir or "",
                    allow_multiple=False,
                    file_types=ft,
                )
                if res and len(res) > 0:
                    return str(res[0])
                return None
            except Exception as e:
                print(f"  pywebview file dialog failed ({e}); falling back to osascript")
        # Headless / browser mode fallback via AppleScript (safe from any thread)
        exts_as = ", ".join(f'"{e.lstrip(".")}"' for e in video_exts)
        if initial_dir and Path(initial_dir).is_dir():
            script = (
                "on run argv\n"
                f"  set f to choose file with prompt \"选择要看的英语视频\" of type {{{exts_as}}} "
                "default location (POSIX file (item 1 of argv))\n"
                "  return POSIX path of f\n"
                "end run"
            )
            cmd = ["osascript", "-e", script, "--", initial_dir]
        else:
            script = f'POSIX path of (choose file with prompt "选择要看的英语视频" of type {{{exts_as}}})'
            cmd = ["osascript", "-e", script]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return None  # user cancelled (-128) or dialog dismissed
        picked = (res.stdout or "").strip()
        return picked or None

    if IS_WIN:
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

        pattern = ";".join(f"*{e}" for e in video_exts)
        filt = ctypes.create_unicode_buffer(f"视频文件\0{pattern}\0所有文件\0*.*\0\0")
        buf = ctypes.create_unicode_buffer(32768)
        title = ctypes.create_unicode_buffer("选择要看的英语视频")
        init = ctypes.create_unicode_buffer(initial_dir or "")
        ofn = OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
        ofn.hwndOwner = ctypes.windll.user32.GetForegroundWindow()
        ofn.lpstrFilter = ctypes.cast(filt, wintypes.LPCWSTR)
        ofn.nFilterIndex = 1
        ofn.lpstrFile = ctypes.cast(buf, wintypes.LPCWSTR)
        ofn.nMaxFile = len(buf)
        ofn.lpstrTitle = ctypes.cast(title, wintypes.LPCWSTR)
        if initial_dir:
            ofn.lpstrInitialDir = ctypes.cast(init, wintypes.LPCWSTR)
        # OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_HIDEREADONLY
        ofn.Flags = 0x00080000 | 0x00001000 | 0x00000800 | 0x00000008 | 0x00000004
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx(None, 0x2)
        try:
            ok = ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
        finally:
            ole32.CoUninitialize()
        return buf.value if ok and buf.value else None

    if window is not None:
        import webview
        pattern = ";".join(f"*{e}" for e in video_exts)
        res = window.create_file_dialog(
            webview.FileDialog.OPEN,
            directory=initial_dir or "",
            allow_multiple=False,
            file_types=(f"视频文件 ({pattern})", "所有文件 (*.*)"),
        )
        return str(res[0]) if res else None
    raise RuntimeError("当前系统不支持原生文件选择框")


def show_error_dialog(title: str, text: str) -> None:
    """Show a native fatal error dialog when running without a console."""
    if os.environ.get("ASUBS_HEADLESS"):
        return
    msg = text[-1500:]
    try:
        if IS_MAC:
            script = (
                "on run argv\n"
                "  display alert (item 1 of argv) message (item 2 of argv) as critical\n"
                "end run"
            )
            subprocess.run(["osascript", "-e", script, "--", title, msg], check=False)
        elif IS_WIN:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, title, 0x10)
    except Exception:
        pass


def window_size() -> tuple[int, int]:
    """1040 x 760, or smaller to fit the screen's visible work area, in logical pixels."""
    try:
        if IS_MAC:
            import AppKit
            screen = AppKit.NSScreen.mainScreen()
            if screen is not None:
                f = screen.visibleFrame()
                return int(min(1040, f.size.width - 40)), int(min(760, f.size.height - 40))
        elif IS_WIN:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
            scale = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
            return int(min(1040, (r.right - r.left) / scale - 40)), int(min(760, (r.bottom - r.top) / scale - 40))
    except Exception:
        pass
    return 1040, 720


def dark_mode() -> bool:
    """Whether the OS is currently in dark appearance."""
    try:
        if IS_MAC:
            res = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                                 capture_output=True, text=True, timeout=2)
            return "dark" in (res.stdout or "").lower()
        if IS_WIN:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except Exception:
        pass
    return False


# ------------------------------------------------------------------ browsers ---
# Pages the program opens (videos, the store, the website) should land in the browser that has the extension.
# The server remembers which browser the extension last talked from; without that: Edge, then Chrome, then the
# system default.

BROWSERS = ("edge", "chrome")


def browser_from_user_agent(ua: str) -> str | None:
    """'edge' / 'chrome' from a request's User-Agent; None for other browsers (Opera, Vivaldi ... also say Chrome/)."""
    ua = ua or ""
    if "Edg/" in ua:
        return "edge"
    if any(t in ua for t in ("OPR/", "Vivaldi", "YaBrowser", "SamsungBrowser", "QQBrowser", "360SE", "360EE")):
        return None
    if "Chrome/" in ua:
        return "chrome"
    return None


def _win_app_path(exe: str) -> str | None:
    """The registered path of exe (App Paths, per user then per machine)."""
    import winreg
    sub = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | view) as k:
                    p = str(winreg.QueryValueEx(k, "")[0]).strip().strip('"')
                    if p and Path(p).is_file():
                        return p
            except OSError:
                continue
    return None


def browser_command(name: str) -> list[str] | None:
    """The command that opens a URL in this browser, or None when it isn't installed."""
    if IS_WIN:
        exe, rel = {"edge": ("msedge.exe", r"Microsoft\Edge\Application\msedge.exe"),
                    "chrome": ("chrome.exe", r"Google\Chrome\Application\chrome.exe")}[name]
        try:
            p = _win_app_path(exe)
        except Exception:
            p = None
        if not p:
            for base in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
                d = os.environ.get(base)
                if d and (Path(d) / rel).is_file():
                    p = str(Path(d) / rel)
                    break
        return [p] if p else None
    if IS_MAC:
        app = {"edge": "Microsoft Edge.app", "chrome": "Google Chrome.app"}[name]
        for d in (Path("/Applications"), Path.home() / "Applications"):
            if (d / app).is_dir():
                return ["open", "-a", str(d / app)]
        return None
    import shutil
    for c in {"edge": ("microsoft-edge", "microsoft-edge-stable"), "chrome": ("google-chrome", "google-chrome-stable")}[name]:
        if shutil.which(c):
            return [c]
    return None


def open_url(url: str, prefer: str | None = None) -> str:
    """Open url in `prefer` if it is installed, else Edge, else Chrome, else the system default browser.
    Returns the browser used: 'edge', 'chrome' or 'default'."""
    order = [prefer] if prefer in BROWSERS else []
    order += [b for b in BROWSERS if b not in order]
    for name in order:
        cmd = browser_command(name)
        if not cmd:
            continue
        try:
            subprocess.Popen(cmd + [url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True)
            return name
        except OSError:
            continue
    import webbrowser
    webbrowser.open(url)
    return "default"
