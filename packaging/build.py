"""Build the Windows release artifacts: installer (.exe) + portable zip + standalone extension zip.

    .venv/Scripts/python packaging/build.py
      -> release/AdaptiveSubs-Windows.zip     (portable folder: 程序 + 浏览器插件 + 使用说明)
      -> release/AdaptiveSubs-Extension.zip   (clean extension zip for Edge/Chrome stores & manual load)
      -> release/AdaptiveSubs-Setup.exe       (Inno Setup per-user installer, if ISCC.exe is installed)

Needs (once): .venv/Scripts/python -m pip install pyinstaller
The program holds no API keys: each user enters their own on its settings page.
"""
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent     # repository root
APP = ROOT / "app"
BUILD = ROOT / "build"
RELEASE = ROOT / "release"
NAME = "AdaptiveSubs-Windows"

GUIDE = """Adaptive Subs（测试版）使用说明
================================

在 B 站和 YouTube 看英文视频时，只给你可能不认识的词配中文。由两部分组成：
  - 「程序」文件夹：在你电脑上生成注释（用官方服务激活码，或你自己的 API key）
  - 「浏览器插件」文件夹：在 B 站和 YouTube 的播放器上显示字幕和注释

一、第一次使用（约 5 分钟）
1. 把整个压缩包解压到一个文件夹（不要在压缩包里直接双击运行）。
2. 双击「程序」文件夹里的 AdaptiveSubs.exe。
   - Windows 可能提示"Windows 已保护你的电脑"：点「更多信息」→「仍要运行」。
   - 杀毒软件如果拦截，请选择允许（程序没有数字签名，所以容易被误报）。
3. 程序窗口里点「去设置」（以后在「准备情况 → 注释模型」旁点「更改」），二选一：
   - 官方服务（最省事）：在爱发电购买 token 包，把收到的激活码（形如 AS-XXXX-XXXX-XXXX-XXXX）填进来。
     不用自己注册和申请 API key，程序里会显示剩余 token 和到期时间。
     购买：https://ifdian.net/item/5c54834ceffb11f18064525400c8052f
   - 自备 API key：选择注释模型并填写它的 API key。推荐 DeepSeek（国内可直接用、速度最快）：
       DeepSeek：https://platform.deepseek.com/api_keys
       小米 MiMo：https://platform.xiaomimimo.com
       OpenAI：https://platform.openai.com/api-keys （国内需要海外网络和付款方式）
   - 语音识别：已内置免费离线的全本地英语识别模型（distil-small.en），开箱即用；
     也可在设置里切换为云端小米 MiMo（10 分钟约 ¥0.08，专名与重口音更准）。只有在视频没有英文字幕时才用得到。
   - 点「保存并测试」，看到"连接正常"就好了。
4. 安装浏览器插件（Edge 或 Chrome）：
   - Edge（推荐）：从 Edge 加载项商店一键安装，以后自动更新：
       https://microsoftedge.microsoft.com/addons/detail/adaptive-subs/gbmohbgfmkoikgahaambppcboafhkgoc
     程序窗口「准备情况 → 浏览器插件」点「安装插件」也能直接打开商店页。
   - Chrome：地址栏打开 chrome://extensions，打开右上角「开发者模式」，
     点「加载已解压的扩展程序」，选择「浏览器插件」文件夹。
   - 建议点工具栏的拼图图标，把 Adaptive Subs 固定出来。
   - 程序打开视频和网页时，会用插件所在的浏览器（插件还没连过时依次用 Edge、Chrome、系统默认浏览器）。

二、日常使用
1. 先双击 AdaptiveSubs.exe，看视频时保持 Adaptive Subs 窗口开着（可以最小化，关掉窗口就停止）。
   窗口里能看到：模型和 key 是否就绪、插件有没有连上、正在处理的视频、英语画像和运行日志。
2. 打开一个英语视频：
   - B 站：先登录（B 站只把字幕给登录用户）。有英文字幕的视频马上显示纯英文，点视频左上角「生成注释」才开始注释（扣官方服务 token，或按你的 key 计费）。
   - YouTube：程序去取英文字幕（上传者的或自动生成的），几秒后显示纯英文，同样点「生成注释」开始注释。程序要能连上 YouTube（用代理的话打开「系统代理」）。
   - 没有英文字幕的：视频左上角点「语音识别英文字幕」。
3. 第一次用：在程序窗口「准备情况 → 英语画像」点「开始」（或插件图标 →「建立英语画像」），
   填身份和考试成绩、做 3 分钟词汇测试。字幕会按你的熟词库判断哪些词不用注释，以后随时可以重新测。
4. 看视频时点字幕里任意单词：显示释义，可以标「我认识」（不再注释）或「我不认识」（总会注释）。
   快捷键：按住 Z 临时看这一句的中文；按 B 切换字幕（自适应 / 纯英文 / 中英对照）；按 P 开关遮挡板。
5. 插件图标里还能调词汇量、注释多少、中英对照、字幕位置、遮挡板；「程序设置」可以换模型或 key。
6. 画面里本来印着字幕的视频：可以用遮挡板盖住原字幕，可以拖动、拖边缘调大小，按 UP 主 / 频道记住。
   默认不显示，看视频时按 P 打开 / 关闭。
7. 程序窗口里还可以：
   - 「打开本地视频」：电脑上的英语视频文件也能带自适应字幕播放（旁边有同名英文字幕就直接用，没有就语音识别）。
   - 粘贴 B 站或 YouTube 视频链接点「下载」，可以顺便提前生成字幕和注释；下好的视频在「我下载的视频」里。
   - 「推荐片源」：B 站上的英语剧集、电影和 TED 演讲，点封面选集，在线看或下载。

三、费用
  - 官方服务：按 token 包购买，有 300 万 / 1000 万 / 3000 万 token 三档，首次使用后 90 天有效。用量取决于视频的字幕量，控制台随时能看剩余 token。
  - 自备 API key：按用量直接付给模型服务商。
  - 语音识别：默认全本地模型免费离线；若切换为云端小米 MiMo，每 10 分钟约 ¥0.08（只有点了「语音识别」才会用）
生成过的视频会保存下来，再看不花钱。

四、隐私
  - API key 和激活码只保存在这台电脑：%LOCALAPPDATA%\\AdaptiveSubs\\config.env，只发给对应的服务商。
  - 用官方服务时，字幕文字经 api.minigwen.online 中转给模型生成注释；服务器只记录 token 用量，不保存字幕内容。
  - 英语画像和标记过的词保存在同一个文件夹的 profile.json，不会上传到任何地方。
  - 程序只在本机（127.0.0.1）运行，别的电脑和网站访问不到。
  - 你的 B 站、YouTube 登录信息不会离开浏览器；发给程序的只有字幕文字和视频编号。

五、常见问题
  - 插件提示"程序没开"：确认 AdaptiveSubs.exe 的窗口开着，然后刷新视频页面。
  - YouTube 提示"连不上 YouTube"：程序要能连上 YouTube。用代理软件的话打开「系统代理」，再点「重试」。
  - 提示 key 无效：程序窗口「准备情况 → 注释模型」点「更改」，重新填写后「保存并测试」。
  - 提示"token 已用完"或"激活码已过期"：在爱发电再买一个 token 包，在设置里换上新的激活码。
  - 8765 端口被占用：程序会自动换一个端口，插件会自己找到，不用管。
  - 提示"这个视频说的主要是中文"：语音识别只支持英语视频。
  - 官网和下载页：https://minigwen.online/
  - 更多说明：https://github.com/LuoYu2233/adaptive-subs-app/blob/main/docs/使用指南.md
  - 新版本：https://github.com/LuoYu2233/adaptive-subs-app/releases

本程序包含开源组件和数据：Python、spaCy（MIT）、FFmpeg（LGPL，经 PyAV）、yt-dlp（Unlicense）、
ECDICT 词典数据（MIT，考试词表和释义）等。
"""


def main():
    for mod in ("PyInstaller", "av"):
        try:
            __import__(mod)
        except ImportError:
            sys.exit(f"缺少 {mod}：先运行 .venv/Scripts/python -m pip install pyinstaller av faster-whisper")
    model = APP / "models" / "faster-distil-whisper-small.en"
    # local speech model, bundled (Hugging Face is often blocked in China):
    # Systran/faster-distil-whisper-small.en (CTranslate2) handles both full local ASR and cloud refusal fallback.
    # Quantized on disk to int8 (~169 MB instead of ~335 MB, ~3x faster CPU load, same runtime int8 precision).
    if not (model / "model.bin").exists():
        from huggingface_hub import snapshot_download
        snapshot_download("Systran/faster-distil-whisper-small.en", local_dir=str(model), allow_patterns=["*.bin", "*.json", "*.txt"])
    sys.path.insert(0, str(ROOT / "tools"))
    from quantize_whisper_int8 import quantize_dir
    before_mb, after_mb = quantize_dir(model, "int8")
    if after_mb < before_mb:
        print(f"  quantized {model.name} to int8: {before_mb:.1f} MB -> {after_mb:.1f} MB")
    if not (APP / "data" / "ranks_en.txt").exists():
        from wordfreq import top_n_list
        (APP / "data" / "ranks_en.txt").write_text("\n".join(top_n_list("en", 100_000)), encoding="utf-8")

    dist = BUILD / "dist"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
                    "--distpath", str(dist), "--workpath", str(BUILD / "work"), str(ROOT / "packaging" / "AdaptiveSubs.spec")],
                   check=True, cwd=ROOT)

    out = RELEASE / NAME
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    shutil.copytree(dist / "AdaptiveSubs", out / "程序")
    shutil.copytree(ROOT / "extension", out / "浏览器插件", ignore=shutil.ignore_patterns("README.md"))
    (out / "使用说明.txt").write_text(GUIDE.replace("\n", "\r\n"), encoding="utf-8-sig")

    zpath = RELEASE / f"{NAME}.zip"
    zpath.unlink(missing_ok=True)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(out.rglob("*")):
            z.write(f, Path(NAME) / f.relative_to(out))
    size = zpath.stat().st_size / 1e6
    print(f"\n  done: {zpath}  ({size:.1f} MB)")

    # Standalone extension zip (manifest.json at zip root — ready for Edge/Chrome stores & manual install)
    ext_zip = RELEASE / "AdaptiveSubs-Extension.zip"
    ext_zip.unlink(missing_ok=True)
    ext_src = out / "浏览器插件"
    with zipfile.ZipFile(ext_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(ext_src.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(ext_src))
    print(f"  done: {ext_zip}  ({ext_zip.stat().st_size / 1e3:.1f} KB)")

    # Standard per-user Windows installer via Inno Setup 6 (no admin UAC prompt)
    version = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8")).get("version", "0.5.0")
    iscc_candidates = [
        shutil.which("ISCC"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    iscc = next((p for p in iscc_candidates if p and Path(p).is_file()), None)
    iss = ROOT / "packaging" / "AdaptiveSubs.iss"
    if iscc and iss.exists():
        print(f"  building installer with Inno Setup ({version})…")
        subprocess.run([iscc, "/Q", f"/DMyAppVersion={version}", str(iss)], check=True, cwd=ROOT)
        setup_exe = RELEASE / "AdaptiveSubs-Setup.exe"
        print(f"  done: {setup_exe}  ({setup_exe.stat().st_size / 1e6:.1f} MB)")
    else:
        print("  skipped AdaptiveSubs-Setup.exe (Inno Setup 6 ISCC.exe not found)")


if __name__ == "__main__":
    main()
