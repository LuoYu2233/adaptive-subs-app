<div align="center">

<img src="app/web/assets/icon-256.png" width="112" alt="Adaptive Subs">

# Adaptive Subs

看 B 站和 YouTube 的英语视频时，字幕保持英文，只给你**不认识的词**配中文。

[![最新版本](https://img.shields.io/github/v/release/LuoYu2233/adaptive-subs-app?label=%E6%9C%80%E6%96%B0%E7%89%88%E6%9C%AC)](https://github.com/LuoYu2233/adaptive-subs-app/releases/latest)
[![下载次数](https://img.shields.io/github/downloads/LuoYu2233/adaptive-subs-app/total?label=%E4%B8%8B%E8%BD%BD)](https://github.com/LuoYu2233/adaptive-subs-app/releases)
[![官网](https://img.shields.io/badge/%E5%AE%98%E7%BD%91-minigwen.online-efc268)](https://minigwen.online/)
[![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4)](#下载安装)
[![macOS](https://img.shields.io/badge/macOS-Apple%20%E8%8A%AF%E7%89%87-555555)](#mac-版)
[![Edge 加载项商店](https://img.shields.io/badge/Edge%20%E5%8A%A0%E8%BD%BD%E9%A1%B9-%E5%95%86%E5%BA%97-0078D7)](https://microsoftedge.microsoft.com/addons/detail/adaptive-subs/gbmohbgfmkoikgahaambppcboafhkgoc)
[![B 站 · YouTube](https://img.shields.io/badge/B%20%E7%AB%99%20%C2%B7%20YouTube-%E6%94%AF%E6%8C%81-FB7299)](#快速开始)
[![License: MIT](https://img.shields.io/github/license/LuoYu2233/adaptive-subs-app)](LICENSE)

**[🌐 官网 minigwen.online](https://minigwen.online/)** · **[⬇ 下载 Windows / Mac 程序](https://minigwen.online/#download)** · [在线体验](https://minigwen.online/demo/) · [使用教程](https://minigwen.online/guide.html) · [使用指南](docs/使用指南.md) · [开发说明](docs/开发说明.md)

</div>

## 两分钟看懂

<p align="center"><a href="https://minigwen.online/assets/AdaptiveSubs-intro-v2.mp4"><img src="docs/images/intro-video.webp" width="720" alt="点击播放两分钟介绍视频"></a></p>

不想装程序也可以先在浏览器里试试：**[在线体验 Demo](https://minigwen.online/demo/)**。


## 为什么做这个

<p align="center"><img src="docs/images/intro.png" width="420" alt="效果示意：只给 boring 标了中文"></p>

想通过看英文原声视频沉浸式学英语，字幕却怎么选都别扭：开中英双语，眼睛会不由自主地去读中文；只开英文，一句话里有两个生词就整句听不懂。

Adaptive Subs 提出了一种新方法：**字幕整句都是英文，只在你可能不认识的单词、短语和"熟词僻义"上方标一个简短的中文**。它先通过考试成绩和词汇测试了解你的水平，再结合每句话的上下文判断该标哪些词、该怎么解释。


## 功能

- **按你的水平注释**：填考试成绩（高考 / 四六级 / 考研 / 雅思 / 托福）、做 3–4 分钟自适应词汇测试（单词加短语，每答一题都重新估计你的水平），生成你的熟词库，熟词库里的词不再注释；词表按中国学习者重排，共 40,462 词
- **两档注释密度**：「精简」只标很可能不认识的词，「详细」标得更多，在插件里随时切换
- **结合上下文**：注释是这句话里的意思；能标出短语、习语和熟词僻义（认识 upset，也会解释 "upset the order" 里的"打乱"）
- **越用越懂你**：点字幕里任意一个词，看它在这句里的意思和词典释义，一键标「我认识」或「我不认识」；你查过的词、看过的内容都会悄悄校准你的词汇量
- **听不懂时偷看一眼**：按住 Z 临时显示这一句的中文，松开就消失；按 B 在自适应 / 纯英文 / 中英对照之间切换
- **B 站和 YouTube 都能用**：插件直接显示在网站自己的播放器上，切换视频、全屏都跟着走
- **没有英文字幕也能用**：内置本机离线语音识别（普通笔记本 CPU 约 2.7 倍速，免费、不上传音频）；也可以换成云端小米 MiMo
- **画面里印着字幕的视频**：按 P 打开一块可拖动的遮挡板，盖住原来的中文字幕，眼睛只看英文
- **两种付费方式任选**：买官方服务的 token 包，填激活码就能用；或者填你自己的 DeepSeek / 小米 MiMo / OpenAI key。生成过的视频会保存，再看不花钱

- **看完还能复习**：视频回顾列出每条视频里的生词和短语，连同原句；想记的收进单词本和短语录，按间隔复习直到记牢

### 学习：视频回顾、单词本和复习

看完一条视频，在控制台的「学习」卡片里打开「视频回顾」：

- **视频回顾**：按你现在的水平，列出这条视频里可能不认识的单词和短语，每条带这句话里的中文、词典释义、考试词表、原句和整句翻译，点「跳到」回到视频里那一句
- **我认识**：已经会的点一下，以后看视频不再注释，点错了可以撤销
- **单词本和短语录**：带着原句和出处视频记；看视频时点过「我不认识」的词也会自动收进来；可以导出 CSV
- **间隔复习**：先看单词和原句，再看中文，按「不认识 / 模糊 / 认识」打分；认识的隔 1、3、7、15、30 天越来越久，30 天那一档也认识就算掌握，之后看视频不再注释

<p align="center">
  <img src="docs/images/app-review.webp" width="49%" alt="视频回顾：一条 TED 演讲里可能不认识的单词和短语">
  <img src="docs/images/app-spaced.webp" width="49%" alt="间隔复习卡片">
</p>

### 桌面程序：本地视频、下载和推荐片源

桌面程序自带播放器，不在网页上的视频也能配好字幕：

- **电脑里的视频**：点「打开本地视频」，选 MP4、MKV 等文件就能看。视频旁边有同名英文字幕（`.srt` / `.vtt`）就直接用，没有就在本机语音识别
- **下载 B 站 / YouTube 视频**：把视频链接（B 站的分享文字、BV 号也行）粘贴到控制台点「下载」，可以选下载完马上生成字幕和注释，打开就能看
- **我下载的视频**：下载过的视频集中在一页，封面、时长、字幕是否已生成一目了然
- **推荐片源**：整理好的 B 站英语剧集、电影和 TED 演讲，带封面和选集；可以在 B 站看（插件自动配字幕），也可以下载到电脑。画面里自带中文字幕的片子会提前提示，播放时自动打开遮挡板

<p align="center">
  <img src="docs/images/app-media.webp" width="49%" alt="控制台：推荐片源和本地视频 · 下载视频">
  <img src="docs/images/app-discover.webp" width="49%" alt="推荐片源页面">
</p>
<p align="center">
  <img src="docs/images/app-library.webp" width="49%" alt="我下载的视频">
</p>

请只下载你有权观看的内容，仅供个人学习使用。

## 下载安装

到 **[官网下载区](https://minigwen.online/#download)**（国内高速下载）或 **[GitHub Releases](https://github.com/LuoYu2233/adaptive-subs-app/releases/latest)** 下载：

| 文件 | 说明 |
|---|---|
| `AdaptiveSubs-Setup.exe`（约 250 MB，推荐） | 安装包，不需要管理员权限，装到 `%LOCALAPPDATA%\AdaptiveSubs\App` |
| `AdaptiveSubs-Windows.zip`（约 260 MB） | 便携版，解压即用：`程序/AdaptiveSubs.exe` + `浏览器插件/` + `使用说明.txt` |
| `AdaptiveSubs-macOS-arm64.dmg`（约 227 MB） | Mac 版（Apple 芯片），拖进「应用程序」即可，见下面的 [Mac 版](#mac-版) |
| `AdaptiveSubs-Extension.zip`（约 80 KB） | 单独的浏览器插件包（安装包和便携版里已经带了） |

**系统要求**：Windows 10 / 11（64 位，需要系统自带的 Edge WebView2，Windows 11 已内置），或 macOS 12 以上的 Apple 芯片（M1 及以后）Mac；浏览器用 Chrome 或 Edge（Mac 上也可以用 Arc、Brave）。Intel 芯片 Mac 和 Linux 可以[从源码运行](#从源码运行)。

### Mac 版

推荐打开「终端」运行下面这行命令，自动下载并装进「应用程序」，装好直接打开，不会被系统拦截；以后升级再运行一次即可：

```bash
curl -fsSL https://minigwen.online/install-mac.sh | sh
```

也可以下载 `AdaptiveSubs-macOS-arm64.dmg`，把 AdaptiveSubs 拖进「应用程序」。第一次打开如果提示「无法验证开发者」（没有苹果开发者签名），到「系统设置 → 隐私与安全性」页面底部点「仍要打开」；提示「已损坏」时在终端运行 `xattr -cr /Applications/AdaptiveSubs.app`。

Mac 上的数据在 `~/Library/Application Support/AdaptiveSubs`，下载的视频在「影片/Adaptive Subs」。浏览器插件建议下载 `AdaptiveSubs-Extension.zip` 解压到固定位置再加载。详细步骤见官网 **[使用教程 · Mac](https://minigwen.online/guide.html#mac)**。

## 快速开始

图文版见官网 **[使用教程](https://minigwen.online/guide.html)**。

1. **打开程序**：运行安装包装好后启动 Adaptive Subs（便携版双击 `程序/AdaptiveSubs.exe`）
   - Windows 提示"已保护你的电脑"时，点「更多信息」→「仍要运行」（个人开源项目，暂时没有代码签名）；Mac 的放行方法见上面的 [Mac 版](#mac-版)
2. **填激活码或 API key**：在控制台点「去设置」，在「注释模型」里二选一
   - **官方服务**：在[爱发电](https://ifdian.net/item/5c54834ceffb11f18064525400c8052f)买 token 包，把收到的激活码（`AS-XXXX-…`）填进去
   - **自己的 key**：选 DeepSeek（国内推荐，[在这里创建](https://platform.deepseek.com/api_keys)）、小米 MiMo 或 OpenAI，填入 key
   - 点「保存并测试」。语音识别默认用本机模型，不用填 key
3. **装插件**：用 Edge 的话，直接到 [Edge 加载项商店](https://microsoftedge.microsoft.com/addons/detail/adaptive-subs/gbmohbgfmkoikgahaambppcboafhkgoc) 点「获取」，之后自动更新；Chrome 等其他浏览器打开 `chrome://extensions`（Edge 是 `edge://extensions`），打开「开发者模式」，点「加载已解压的扩展程序」，选 `浏览器插件` 文件夹（控制台「浏览器插件 → 安装方法 → 打开插件文件夹」可以直达）
4. **建立英语画像**：在控制台「英语画像」点「开始」，填考试成绩、做词汇测试（约 3 分钟，可以跳过，之后再做）
5. **看视频**：
   - **B 站**：先登录（B 站只把字幕给登录用户）。有英文字幕的马上显示纯英文，点视频左上角的「生成注释」开始注释（边看边生成）
   - **YouTube**：程序去取英文字幕（上传者的或 YouTube 自动生成的），几秒后显示纯英文，同样点「生成注释」
   - 没有英文字幕：点视频左上角的「语音识别英文字幕」
   - 电脑里的视频、想下载的视频、推荐片源：都在控制台的「推荐片源」和「本地视频 · 下载视频」里

更多用法（插件设置、遮挡板、点词、语音识别、常见问题）见 **[使用指南](docs/使用指南.md)**。

<p align="center"><img src="docs/images/popup.png" width="300" alt="插件弹窗"></p>

## 费用与隐私

- **软件免费开源**，生成注释要调用大模型，两种方式：
  - **官方服务**：300 万 token ¥4.9（约 180 分钟视频），另有 1000 万 / 3000 万档位，首次使用后 90 天有效。详见[官网 · 官方服务](https://minigwen.online/#pricing)
  - **自己的 key**：直接付给模型服务商，用 DeepSeek 时每 10 分钟视频约 ¥0.1–0.2
- **语音识别**：本机离线识别免费；换成云端小米 MiMo 时每 10 分钟约 ¥0.08
- **隐私**：激活码、key、英语画像和生成过的视频都只保存在你的电脑上（Windows 在 `%LOCALAPPDATA%\AdaptiveSubs`，Mac 在 `~/Library/Application Support/AdaptiveSubs`）；程序只在本机 `127.0.0.1` 运行；你的 B 站、YouTube 登录信息不会离开浏览器。用自己的 key 时字幕文字直接发给你选的服务商；用官方服务时经过中转服务器 `api.minigwen.online` 转发，只记录 token 用量、不保存字幕内容。详见 **[隐私政策](https://minigwen.online/privacy.html)**

## 常见问题

**插件提示"程序没开"**：确认 Adaptive Subs 程序开着（可以最小化），然后刷新视频页面。

**YouTube 提示"连不上 YouTube"**：YouTube 的字幕由程序去取，程序要能连上 YouTube。用代理软件的话，打开它的「系统代理」，再点「重试」。

**字幕和画面里原有的字幕重叠了**：看视频时按 P 打开遮挡板，把它拖到原字幕的位置，按 UP 主记住；再按 P 关掉。

**有些词我认识却被注释了 / 不认识却没注释**：点那个词，选「我认识」或「我不认识」；或者在插件里把注释密度换成「精简」/「详细」，也可以在程序里重新做一次词汇测试。

更多问题见[官网 · 常见问题](https://minigwen.online/#faq)和[使用指南 · 常见问题](docs/使用指南.md#常见问题)。

## 从源码运行

需要 Python 3.12。Windows 在命令提示符（cmd）里运行：

```bat
git clone https://github.com/LuoYu2233/adaptive-subs-app.git
cd adaptive-subs-app
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m spacy download en_core_web_sm
start.bat
```

macOS（推荐用 [uv](https://docs.astral.sh/uv/) 管理 Python 3.12）：

```bash
git clone https://github.com/LuoYu2233/adaptive-subs-app.git
cd adaptive-subs-app
uv venv --python 3.12 --seed .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m spacy download en_core_web_sm
./start.sh
```

本机语音识别模型不在仓库里（`app/models/`），需要的话下载一次（约 330 MB，打包时会再压成 int8）：

```bat
.venv\Scripts\python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-distil-whisper-small.en', local_dir='app/models/faster-distil-whisper-small.en', allow_patterns=['*.bin','*.json','*.txt'])"
```

没有这个模型时，语音识别只能用云端小米 MiMo。目录结构、打包、重新生成数据和发布新版本的步骤见 **[开发说明](docs/开发说明.md)**。

```
app/          本地程序（Python 服务器 + 程序窗口的网页）
extension/    浏览器插件（B 站、YouTube）
website/      官网 minigwen.online（静态页面，部署在 Cloudflare Pages）
docs/         使用指南、开发说明
packaging/    打包成 Windows 安装包、便携版和 Mac 的 .dmg
tools/        生成词表、题库、推荐片单、图标、在线演示的脚本
```

## 致谢

- [ECDICT](https://github.com/skywind3000/ECDICT)：考试词表和词典释义（MIT）
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / [Whisper](https://github.com/openai/whisper)：本机语音识别
- [spaCy](https://spacy.io)、[wordfreq](https://github.com/rspeer/wordfreq)：分词、词形还原和词频
- [yt-dlp](https://github.com/yt-dlp/yt-dlp)、[PyAV](https://github.com/PyAV-Org/PyAV)：视频下载、音频获取和解码
- [pywebview](https://github.com/r0x0r/pywebview)：程序窗口
- 界面设计参考了 [React Bits](https://github.com/DavidHDev/react-bits)、[Magic UI](https://magicui.design) 的交互效果

推荐片源里的视频都在 B 站，由各自的上传者发布，本项目只整理链接。程序图标和入场动画里的插画不在 MIT 许可范围内，版权归原作者所有。

## 许可证

代码以 [MIT License](LICENSE) 开源。
