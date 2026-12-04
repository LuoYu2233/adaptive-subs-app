# Microsoft Edge 加载项商店提审清单（v0.4.0）

> 更新：2026-12-04。按 Partner Center 表单的顺序排列，每个框直接复制即可。
> 官网 / Pages 部署的说明见工作区的 `AGENTS.md`，这里只讲商店。

## 0. 准备

- 开发者账号：用微软账号登录 <https://partner.microsoft.com/dashboard/microsoftedge/overview>，注册 **Microsoft Edge 计划**（个人开发者免费，需填姓名、邮箱、地址等联系信息，这一步只能本人完成）。
- 上传包：`release/AdaptiveSubs-Extension.zip`（79.7 KB，根目录直接是 `manifest.json`，版本 `0.4.0`）。
- 商店素材都在 `docs/edge-store/`：

| 表单项 | 文件 | 尺寸 |
| --- | --- | --- |
| Extension Store logo（必填） | `store-logo-300.png` | 300×300 |
| Small promotional tile（选填） | `promo-tile-440x280.png` | 440×280 |
| Screenshots（选填，建议传） | `screenshot-1-glosses.png`、`screenshot-2-popup.png`、`screenshot-3-desktop.png` | 1280×800 |

## 1. Packages

点 **Create new extension** → 拖入 `AdaptiveSubs-Extension.zip` → 等校验通过 → **Continue**。

## 2. Availability

- Visibility：**Public**
- Markets：全部市场（默认）

## 3. Properties

- Category：**Productivity**（备选 Education）
- Privacy policy requirements：本扩展**不收集或传输个人信息**，选 *No*；但仍填写隐私政策网址。
- Privacy policy URL：`https://minigwen.online/privacy.html`
- Website URL：`https://minigwen.online/`
- Support contact details：`https://github.com/LuoYu2233/adaptive-subs-app/issues`
- Mature content：No

## 4. Store listings

主语言选 **Chinese (Simplified) / 中文(简体)**；想同时上英文页就再加 **English**，用下面的英文文案，截图可以和中文页共用。

### 中文（简体）

**Display name**

```text
Adaptive Subs
```

**Short description**

```text
在 B 站和 YouTube 看英语视频时，按你的词汇量只给可能不认识的词和短语配中文。
```

**Description**

```text
Adaptive Subs 是专为中国英语学习者做的 B 站 / YouTube 自适应字幕插件：不铺满整屏双语，只在你可能不认识的单词和地道短语上方标一个简短的中文意思，其余保持纯英文。

主要功能：
• 只注释你可能不认识的词：40,462 词的中国学习者认知词表，结合中考、高考、四六级、考研、雅思、托福、GRE 的难度，另有 25,344 条词形映射
• 3PL 自适应测词量，看视频时自动校准：点任意单词查看这句话里的意思，标「我认识 / 我不认识」，越看越准
• 精简 / 详细两档注释密度；字幕可切换自适应、纯英文、中英对照
• 紧凑 1–2 行字幕；按住 Z 临时看整句中文，按 B 切换字幕模式，按 P 开关遮挡板（盖住画面里印着的字幕）
• 没有英文字幕的视频也能看：配套程序内置离线英语语音识别（distil-small.en），也可选用云端小米 MiMo
• 本地优先：设置、词汇画像和 API Key 只保存在你的电脑上，不收集任何个人数据

使用前提：
本插件需要配合免费开源的 Adaptive Subs Windows 桌面程序（官网 minigwen.online 或 GitHub 下载），并在程序设置页填写你自己的大模型 API Key（支持 DeepSeek、小米 MiMo、OpenAI）。程序没开时，插件只显示纯英文字幕。
```

**Search terms**（每行一个，共 7 个）

```text
英语字幕
双语字幕
B站
YouTube字幕
背单词
English subtitles
vocabulary
```

### English

**Short description**

```text
English subtitles on Bilibili and YouTube with Chinese glosses only for the words you probably don't know.
```

**Description**

```text
Adaptive Subs is an adaptive subtitle extension for Chinese-speaking learners of English on Bilibili and YouTube. Instead of covering the screen with full bilingual subtitles, it keeps the English line and adds a short Chinese gloss only above the words and phrases you are likely not to know.

Features:
• Glosses only what you probably don't know, based on a 40,462-word lexicon calibrated for Chinese learners (school, CET-4/6, postgraduate, IELTS, TOEFL and GRE levels) with 25,344 word-form mappings
• A 3PL adaptive vocabulary test, then online calibration while you watch: click any word for its meaning in that sentence and mark it as known or unknown
• Two gloss densities (concise / detailed); subtitle modes: adaptive, English only, or bilingual
• Compact 1–2 line subtitles; hold Z to see the full Chinese line, press B to switch modes, press P to toggle a cover board over burned-in captions
• Works on videos without English subtitles: the companion app includes offline English speech recognition (distil-small.en), or optional cloud recognition via Xiaomi MiMo
• Local-first: settings, vocabulary profile and API keys stay on your computer; no personal data is collected

Requirements:
The extension works together with the free, open-source Adaptive Subs desktop app for Windows (download from minigwen.online or GitHub), using your own LLM API key (DeepSeek, Xiaomi MiMo or OpenAI). Without the app running, the extension shows plain English subtitles.
```

**Search terms**

```text
English subtitles
bilingual subtitles
Bilibili
YouTube subtitles
vocabulary
learn English
Chinese gloss
```

## 5. Submit → Notes for certification

```text
Adaptive Subs is a companion extension for the free, open-source Adaptive Subs desktop application for Windows (https://github.com/LuoYu2233/adaptive-subs-app, website https://minigwen.online/).

1. Permissions
- storage: saves display preferences and subtitle cover-board geometry in chrome.storage.local.
- http://127.0.0.1/*: talks only to the user's own Adaptive Subs desktop app on 127.0.0.1:8765 (loopback only) to request Chinese glosses for the current subtitles and to sync the local vocabulary profile. Every request carries a custom X-Adaptive-Subs header.
- https://*.hdslb.com/*: downloads the English subtitle JSON file of the Bilibili video the user is watching (Bilibili's subtitle file server).
- Content scripts on https://www.bilibili.com/* and https://www.youtube.com/*: render the subtitle overlay on the video player. On Bilibili the content script also calls Bilibili's own API (api.bilibili.com) from the page to list the video's subtitle tracks and get request-signing parameters; the browser attaches the user's existing Bilibili session as it would for the page itself. The extension never reads, stores or forwards cookies.

2. Privacy
- No personal data, browsing history or analytics are collected, and nothing is sent to any developer-operated server.
- md5.js is a small public-domain MD5 implementation used for Bilibili's request signature. No remote code is loaded.

3. How to test
- Without the desktop app: install the extension, click the toolbar icon to see the popup (it shows "Adaptive Subs 程序没开", i.e. the desktop app is not running). Open an English video on Bilibili or YouTube; the extension keeps the page working and shows plain English subtitles.
- With the desktop app: install AdaptiveSubs-Setup.exe from https://github.com/LuoYu2233/adaptive-subs-app/releases/tag/v0.4.0, enter any DeepSeek or OpenAI API key on its settings page, then open an English YouTube video (for example a TED talk). Chinese glosses appear above less common words; click a word to see its meaning card.
```

然后点 **Publish** 提交。审核一般几个工作日，结果会发到开发者账号邮箱。

## 6. 过审之后

1. 拿到商店地址（形如 `https://microsoftedge.microsoft.com/addons/detail/adaptive-subs/<id>`）。
2. 填进 `website/config.js` 的 `downloads.edgeStoreUrl`，提交并重新部署官网，官网的 Edge 按钮会切换成「前往 Edge 加载项商店一键安装」。
3. 以后发新版：在 Partner Center 的扩展页点 **Update**，上传新的 zip（`manifest.json` 版本号必须更大）。

## 素材怎么重新生成

`docs/edge-store/` 里的截图是用 Playwright 自带的 headless Chromium 以 2 倍分辨率拍的：插件弹窗和桌面端主页用模拟数据渲染（替换掉 `chrome.*` 和 `/api/status`），播放器画面用 `extension/content.css` 的真实样式搭成，最后拼到 1280×800 的画布上。logo 由 `tools/make_icon.py` 的 `draw()` 输出 512px 再缩到 300px。界面有明显改动时再重拍。
