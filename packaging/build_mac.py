"""Build the macOS release artifacts: .dmg (drag-to-Applications) + .tar.gz (for curl | sh installer).

    .venv/bin/python packaging/build_mac.py
      -> release/AdaptiveSubs-macOS-<arch>.dmg     (AdaptiveSubs.app + Applications link + 浏览器插件 + 使用说明)
      -> release/AdaptiveSubs-macOS-<arch>.tar.gz  (AdaptiveSubs.app for zero-Gatekeeper curl | sh install)
      -> release/AdaptiveSubs-Extension.zip        (clean extension zip)

Signing:
  - By default uses ad-hoc signing (`codesign --force --deep --sign -`), which is free and avoids
    "App is damaged" errors on Apple Silicon (users allow once via System Settings -> Privacy & Security,
    or install via the one-line curl script with zero prompts).
  - If you later obtain an Apple Developer ID certificate, set APPLE_SIGN_IDENTITY="Developer ID Application: ..."
    and this script will sign with hardened runtime automatically.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
BUILD = ROOT / "build"
RELEASE = ROOT / "release"

GUIDE_MAC = """Adaptive Subs（macOS 版）使用说明
====================================

在 B 站和 YouTube 看英文视频时，只给你可能不认识的词配中文。

一、安装程序
1. 将「AdaptiveSubs.app」拖进「Applications（应用程序）」文件夹。
2. 首次从浏览器下载并打开时，如果 macOS 提示"无法验证开发者"（个人免费开源项目，暂无苹果开发者年费签名）：
   - 点「完成」关闭提示；
   - 打开「系统设置 → 隐私与安全性」，拉到最下方看到 AdaptiveSubs 提示，点「仍要打开」并输入密码 / 指纹，之后永久不再拦截。
   - 如个别系统版本提示"已损坏，无法打开"，打开「终端」粘贴以下命令回车即可解除隔离：
       xattr -cr /Applications/AdaptiveSubs.app
   - 提示：使用官网的一行终端命令安装（curl | sh）不会触发上述任何弹窗。

二、配置模型与浏览器插件（约 3 分钟）
1. 打开 Adaptive Subs，点「去设置」，在「注释模型」里二选一：
   - 官方服务：在爱发电购买 token 包，把收到的激活码（AS-XXXX-...）填进来；
   - 自备 API key：选 DeepSeek / 小米 MiMo / OpenAI 并填入 key。
   - 语音识别已内置免费离线的本机英语模型（distil-small.en），开箱即用。
2. 安装浏览器插件（Chrome / Edge / Arc / Brave 均可）：
   - 地址栏打开 chrome://extensions （Edge 是 edge://extensions）
   - 打开右上角「开发者模式」
   - 点「加载已解压的扩展程序」，选择 DMG 里的「浏览器插件」文件夹（或在控制台点「安装方法 → 打开插件文件夹」）
   - 点工具栏拼图图标把 Adaptive Subs 固定出来。

三、数据与隐私
- 配置、API key、英语画像和日志保存在本机：~/Library/Application Support/AdaptiveSubs
- 下载的视频保存在：~/Movies/Adaptive Subs（访达 → 影片 → Adaptive Subs）
- 程序仅在本机 127.0.0.1 运行，你的 B 站 / YouTube 登录信息不会离开浏览器。

更多说明与更新：
- 官网：https://minigwen.online/
- GitHub：https://github.com/LuoYu2233/adaptive-subs-app
"""


def make_icns(png_src: Path, icns_dst: Path) -> None:
    """Create a macOS .icns icon from PNG using built-in sips (+ iconutil or direct ICNS PNG packing)."""
    import struct
    if icns_dst.exists() and icns_dst.stat().st_mtime >= png_src.stat().st_mtime:
        return
    with tempfile.TemporaryDirectory(prefix="asubs-icon-") as td:
        iconset = Path(td) / "AdaptiveSubs.iconset"
        iconset.mkdir()
        sizes = [
            (16, "icon_16x16.png", b"icp4"),
            (32, "icon_16x16@2x.png", None),
            (32, "icon_32x32.png", b"icp5"),
            (64, "icon_32x32@2x.png", b"icp6"),
            (128, "icon_128x128.png", b"ic07"),
            (256, "icon_128x128@2x.png", None),
            (256, "icon_256x256.png", b"ic08"),
            (512, "icon_256x256@2x.png", None),
            (512, "icon_512x512.png", b"ic09"),
            (1024, "icon_512x512@2x.png", b"ic10"),
        ]
        for px, name, _ in sizes:
            subprocess.run(["sips", "-s", "format", "png", "-z", str(px), str(px), str(png_src), "--out", str(iconset / name)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        r = subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns_dst)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode != 0 or not icns_dst.exists():
            # Standard Apple ICNS container with embedded PNG frames (works in any environment)
            chunks = bytearray()
            for _, name, tag in sizes:
                if tag is None:
                    continue
                data = (iconset / name).read_bytes()
                chunks += tag + struct.pack(">I", len(data) + 8) + data
            icns_dst.write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + bytes(chunks))
    print(f"  built icon: {icns_dst}")


def sign_app(app_path: Path) -> None:
    """Sign the .app bundle (Developer ID if APPLE_SIGN_IDENTITY is set, else ad-hoc '-') and verify."""
    identity = os.environ.get("APPLE_SIGN_IDENTITY", "-").strip() or "-"
    extra = ["--options", "runtime", "--timestamp"] if identity != "-" else []
    print(f"  signing {app_path.name} (identity={identity!r})…")
    subprocess.run(["codesign", "--force", "--deep", "--sign", identity, *extra, str(app_path)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app_path)], check=True)
    print("  codesign verify: OK")


def build_dmg(app_bundle: Path, dmg_path: Path) -> None:
    """Create a compressed drag-to-Applications .dmg containing AdaptiveSubs.app, Applications link, extension & guide."""
    dmg_path.unlink(missing_ok=True)
    stage_root = BUILD / "dmg-stage"
    shutil.rmtree(stage_root, ignore_errors=True)
    stage = stage_root / "Adaptive Subs"
    stage.mkdir(parents=True)
    try:
        shutil.copytree(app_bundle, stage / "AdaptiveSubs.app", symlinks=True)
        os.symlink("/Applications", stage / "Applications")
        shutil.copytree(ROOT / "extension", stage / "浏览器插件", ignore=shutil.ignore_patterns("README.md", ".DS_Store"))
        (stage / "使用说明.txt").write_text(GUIDE_MAC, encoding="utf-8")
        print(f"  creating {dmg_path.name}…")
        subprocess.run(
            ["hdiutil", "create", "-volname", "Adaptive Subs", "-srcfolder", str(stage),
             "-ov", "-format", "UDZO", "-imagekey", "zlib-level=6", str(dmg_path)],
            check=True,
        )
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
    print(f"  done: {dmg_path}  ({dmg_path.stat().st_size / 1e6:.1f} MB)")


def main() -> None:
    if sys.platform != "darwin":
        sys.exit("packaging/build_mac.py 需要在 macOS 上运行")
    dmg_only = "--dmg-only" in sys.argv[1:]
    no_dmg = "--no-dmg" in sys.argv[1:]
    arch = platform.machine()  # arm64 or x86_64
    dist = BUILD / "dist-mac"
    app_bundle = dist / "AdaptiveSubs.app"
    base_name = f"AdaptiveSubs-macOS-{arch}"
    RELEASE.mkdir(parents=True, exist_ok=True)

    if dmg_only:
        if not app_bundle.is_dir():
            sys.exit(f"找不到已构建的 {app_bundle}，请先运行不带 --dmg-only 的完整构建")
        build_dmg(app_bundle, RELEASE / f"{base_name}.dmg")
        return

    for mod in ("PyInstaller", "av", "webview"):
        try:
            __import__(mod)
        except ImportError:
            sys.exit(f"缺少 {mod}：先安装依赖（requirements.txt + pyinstaller）")

    model = APP / "models" / "faster-distil-whisper-small.en"
    if not (model / "model.bin").exists():
        from huggingface_hub import snapshot_download
        snapshot_download("Systran/faster-distil-whisper-small.en", local_dir=str(model),
                          allow_patterns=["*.bin", "*.json", "*.txt"])
    sys.path.insert(0, str(ROOT / "tools"))
    from quantize_whisper_int8 import quantize_dir
    before_mb, after_mb = quantize_dir(model, "int8")
    if after_mb < before_mb:
        print(f"  quantized {model.name} to int8: {before_mb:.1f} MB -> {after_mb:.1f} MB")
    if not (APP / "data" / "ranks_en.txt").exists():
        from wordfreq import top_n_list
        (APP / "data" / "ranks_en.txt").write_text("\n".join(top_n_list("en", 100_000)), encoding="utf-8")

    make_icns(APP / "web" / "assets" / "icon-256.png", APP / "web" / "assets" / "icon.icns")

    work = BUILD / "work-mac"
    shutil.rmtree(dist, ignore_errors=True)
    pyi_env = {**os.environ, "PYINSTALLER_CONFIG_DIR": str(BUILD / "pyinstaller-cache")}
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
         "--distpath", str(dist), "--workpath", str(work),
         str(ROOT / "packaging" / "AdaptiveSubs-mac.spec")],
        check=True, cwd=ROOT, env=pyi_env,
    )

    if not app_bundle.is_dir():
        sys.exit(f"未生成 {app_bundle}")

    # Bundle a clean copy of the browser extension inside Resources so "打开插件文件夹" works from /Applications
    bundled_ext = app_bundle / "Contents" / "Resources" / "浏览器插件"
    shutil.rmtree(bundled_ext, ignore_errors=True)
    shutil.copytree(ROOT / "extension", bundled_ext, ignore=shutil.ignore_patterns("README.md", ".DS_Store"))

    # Re-sign AFTER placing Resources/浏览器插件 so the bundle seal is 100% valid
    sign_app(app_bundle)

    # 1. .tar.gz for zero-Gatekeeper one-line curl | sh installation (preserves symlinks & permissions cleanly)
    tar_path = RELEASE / f"{base_name}.tar.gz"
    tar_path.unlink(missing_ok=True)
    print(f"  packing {tar_path.name}…")
    with tarfile.open(tar_path, "w:gz", compresslevel=6) as tf:
        tf.add(app_bundle, arcname="AdaptiveSubs.app")
    print(f"  done: {tar_path}  ({tar_path.stat().st_size / 1e6:.1f} MB)")

    # 2. .dmg for standard drag-to-Applications installation
    if not no_dmg:
        build_dmg(app_bundle, RELEASE / f"{base_name}.dmg")

    # 3. Standalone extension zip
    ext_zip = RELEASE / "AdaptiveSubs-Extension.zip"
    ext_zip.unlink(missing_ok=True)
    with zipfile.ZipFile(ext_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(bundled_ext.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(bundled_ext))
    print(f"  done: {ext_zip}  ({ext_zip.stat().st_size / 1e3:.1f} KB)")

    version = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8")).get("version", "0.6.0")
    print(f"\n  macOS build complete (v{version}, {arch})!")


if __name__ == "__main__":
    main()
