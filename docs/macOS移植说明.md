# macOS 移植说明

目标：在 Apple Silicon Mac（M 系列）上跑通 Adaptive Subs，并打包成 `.app` / `.dmg` 发布。
本文写于 v0.5.0（2026-12-08），基于 Windows 版代码逐处核对；行号以当时为准，改代码前先确认。

## 结论：大部分代码不用动

- **浏览器插件**（`extension/`）完全跨平台，Mac 上的 Chrome / Edge 直接「加载已解压的扩展程序」即可。只有两句提示文案写着 `AdaptiveSubs.exe`（见下文）。
- **本地服务**（`app/server.py`，`127.0.0.1:8765`）、注释、词表、英语画像、推荐片源、下载（yt-dlp）都是纯 Python，跨平台。
- **语音识别**：`faster-whisper` / `ctranslate2` 有 macOS arm64 的 wheel，CPU 跑 int8 没问题（不用 Metal）。M 系列单核性能比普通 Windows 笔记本强，预计比 Windows 上的 2.7 倍速更快。`av`（PyAV）也有 arm64 wheel，自带 ffmpeg 库，不需要另装 ffmpeg。
- **程序窗口**：pywebview 在 Mac 上用系统自带的 WKWebView（依赖 `pyobjc`，`pip install pywebview` 会自动装），不需要 WebView2。

要改的是下面这些直接调用 Windows API 的地方，建议集中到一个新模块（比如 `app/platform_utils.py`），按 `sys.platform` 分支。

## 需要改的地方

| 位置 | 现在（Windows） | macOS 做法 |
|---|---|---|
| `app/main.py:20` `home()` | `%LOCALAPPDATA%\AdaptiveSubs` | `~/Library/Application Support/AdaptiveSubs` |
| `app/server.py:53` `HOME` | 同上（打包后） | 同上，和 `main.home()` 保持一致 |
| `app/main.py:36` `show_error()` | `MessageBoxW` | `osascript -e 'display alert "Adaptive Subs 出错了" message "…"'` |
| `app/media.py:138` `pick_file()` | comdlg32 打开文件对话框 | `osascript -e 'POSIX path of (choose file with prompt "选择要看的英语视频")'`。它是独立进程，可以在 HTTP 线程里调用；用户点取消时返回码非 0，当作没选 |
| `app/media.py:272` `downloads_dir()` | 「视频」文件夹（`FOLDERID_Videos`）/ `Adaptive Subs` | `~/Movies/Adaptive Subs` |
| `app/media.py:434` 删除到回收站 | `SHFileOperationW` | `osascript -e 'tell application "Finder" to delete POSIX file "…"'`，或用 pyobjc 的 `NSFileManager.trashItemAtURL` |
| `app/server.py:1340` 打开文件夹 | `os.startfile(folder)` | `subprocess.Popen(["open", folder])` |
| `app/server.py:1525` 在文件夹中显示 | `explorer /select,…` | `subprocess.Popen(["open", "-R", path])` |
| `app/server.py:1900` `window_size()` | `SPI_GETWORKAREA` + DPI | 直接返回 `(1040, 760)`，或用 `AppKit.NSScreen.mainScreen().visibleFrame()` |
| `app/server.py:1913` `dark_mode()` | 注册表 `AppsUseLightTheme` | `defaults read -g AppleInterfaceStyle` 输出 `Dark` 即深色 |
| `app/asr.py:406` 提示文案 | `winget install ffmpeg` | Mac 上提示 `brew install ffmpeg`（有 PyAV 时走不到这里） |
| `start.bat` | Windows 源码启动脚本 | 新增 `start.command`（双击可运行的 shell 脚本）：`cd "$(dirname "$0")"; .venv/bin/python -u app/main.py "$@"` |

### 文案

- `extension/content.js:117`、`extension/popup.js:150`：「打开 AdaptiveSubs.exe」→ 改成不区分系统的「打开 Adaptive Subs 程序」。改 `content.js` 时注意：**严禁出现非注释的 `innerHTML` 赋值**（YouTube 的 Trusted Types 会拦），一律用 `el()` / `h()` 构建 DOM。
- `app/web/assets/app.js:993`、`app/web/app.html:731` 的注释和提示里提到 `AdaptiveSubs.exe`、`start.bat`、Windows 打开对话框，顺手改成通用说法。

### 要实测确认的

- **pywebview 必须在主线程启动**（Cocoa 的要求）。现在的代码已经是这样：`server.main()` 把 HTTP 服务放在后台线程（`app/server.py:1865`），主线程调用 `run_window()`；改动时别打破这一点。
- 窗口的退出确认（`confirm_close=True` + `localization`）在 Cocoa 后端是否正常显示中文按钮。
- **本地视频播放**：播放器是用默认浏览器打开的。MKV 被标成 `video/webm` 让 Chrome 播（`app/media.py:124`），**Safari 不支持**；默认浏览器是 Safari 的用户可能放不了 MKV / WebM。可以提示用 Chrome / Edge 打开，或者让程序窗口自己播放。
- YouTube 字幕和下载走系统代理：Python 的 `urllib` 在 Mac 上会读系统代理设置，用代理软件时打开「系统代理」应该就行，实测一下。
- `local_asr.py` 的线程数取 `cpu_count // 2`（最多 4），M 系列可以试试放宽。

## 打包和发布

Windows 用的 `packaging/build.py`（PyInstaller + Inno Setup）不能直接用，建议新写 `packaging/build_mac.py`：

1. 复用 `build.py` 里准备数据的部分：下载并量化 `faster-distil-whisper-small.en`（`tools/quantize_whisper_int8.py`）、生成 `app/data/ranks_en.txt`
2. PyInstaller `--windowed --target-arch arm64` 生成 `AdaptiveSubs.app`，把 `app/web`、`app/data`、`app/models`、`extension/`（作为「浏览器插件」）打进去；图标需要 `.icns`（可以从 `app/web/assets/icon-256.png` 用 `iconutil` 生成）
3. 用 `hdiutil create` 做 `AdaptiveSubs-mac.dmg`（里面放 `.app` + 指向 `/Applications` 的快捷方式 + 插件文件夹）
4. 版本号照旧从 `extension/manifest.json` 读

**签名**：没有 Apple Developer 账号（$99/年）就没法公证，用户第一次打开会被 Gatekeeper 拦（「无法验证开发者」）。先用 `codesign --force --deep -s -` 做 ad-hoc 签名（Apple Silicon 上未签名的 arm64 程序根本跑不起来），教程里写清楚：右键 →「打开」，或到「系统设置 → 隐私与安全性」点「仍要打开」。以后要正式分发再买账号做公证。

**只做 arm64 还是 universal2**：先只做 arm64（M 系列）。Intel Mac 要的话另外打一个 x86_64 包，或者确认所有依赖都有 universal2 wheel 后再做通用包。

## 发布到官网

- 安装包继续放腾讯云 COS（上海）：`asubs-dl-1538290811` 桶下的版本目录，和 Windows 包放一起
- `website/config.js`、`website/latest.json` 加上 Mac 下载地址；`website/index.html` 下载区现在给 Mac 用户显示的是「查看 macOS / Linux 源码运行说明」（`#osNotice`），改成 Mac 下载按钮
- `website/guide.html`、README、`docs/使用指南.md` 加 Mac 的安装步骤
- **官网改 CSS 或图片必须换新文件名**（如 `site-v11.css` → `site-v12.css`）：阿里云 ESA 缓存 `/assets/*` 一年且忽略 `?v=` 参数。部署后先确认 `adaptive-subs.pages.dev` 已是新文件，再看 `minigwen.online`

## 开发红线（和 Windows 版一样）

- `server.py` 只监听 `127.0.0.1`，所有接口校验请求头 `X-Adaptive-Subs: 1`
- 测试不要覆盖自己真实的 `profile.json`、`.env` / `config.env`：用 `ASUBS_HOME` 指向临时目录（`tempfile.TemporaryDirectory()`），也不要在测试里调用收费的 DeepSeek / MiMo 接口
- 从源码运行时设置、结果和日志写在仓库根目录（已在 `.gitignore` 里），不要提交 `.env`、`profile.json`

## Mac 上从源码跑起来

```bash
git clone https://github.com/LuoYu2233/adaptive-subs-app.git
cd adaptive-subs-app
python3.12 -m venv .venv          # 没有 3.12 的话：brew install python@3.12
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m spacy download en_core_web_sm
# 本机语音识别模型（可选，约 330 MB）
.venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-distil-whisper-small.en', local_dir='app/models/faster-distil-whisper-small.en', allow_patterns=['*.bin','*.json','*.txt'])"
.venv/bin/python -u app/server.py --open   # 先只跑服务，不开窗口；控制台在 http://127.0.0.1:8765/app
```

先用 `server.py` 单独跑服务验证核心功能（插件、注释、语音识别），再处理窗口（`app/main.py`）和上面表格里的系统调用。
