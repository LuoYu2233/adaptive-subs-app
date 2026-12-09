"""Entry point of the desktop program (Windows AdaptiveSubs.exe / macOS AdaptiveSubs.app; start.bat / start.sh from source).

A windowed program (no console): it starts the local server on this computer only and shows the
control panel in its own native window (Edge WebView2 on Windows, WKWebView on macOS). Until an API key
is set, the panel points the user to the settings page, where they pick the annotation model and enter
their own keys. Everything that used to be printed to the console goes to the logs folder in the app's
data directory (and the panel's log). Closing the window stops the program.
"""
import sys
import traceback
from pathlib import Path

import platform_utils as PU


def home() -> Path:
    """Where settings and logs live: platform app-data dir when packaged, repository root from source."""
    return PU.app_home(Path(__file__))


def main():
    import applog
    applog.install(home() / "logs")
    print("Adaptive Subs —— 只给你不认识的词配中文的英语字幕")
    import server
    sys.argv = [sys.argv[0], "--app", "--gui", *sys.argv[1:]]
    server.main()


def show_error(text: str):
    """No console to print to: show the error in a native dialog."""
    PU.show_error_dialog("Adaptive Subs 出错了", text)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        err = traceback.format_exc()
        try:
            print(err)
        finally:
            show_error("程序出错了，错误信息已写入日志：\n"
                       f"{home() / 'logs' / 'adaptive-subs.log'}\n\n{err}")
