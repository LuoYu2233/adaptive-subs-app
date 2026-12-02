# Microsoft Edge 加载项商店上架 & Cloudflare Pages / R2 部署指南

本文档把你上线所需的两件事拆成可以直接复制粘贴的步骤：
1. **Cloudflare Pages + R2 官网与高速下载部署**（先上线拿到 `https://你的域名/privacy.html`）
2. **Microsoft Edge 加载项商店提审**（免费、国内直连）

---

## 一、Cloudflare Pages 部署官网（免备案、免费、免绑卡）

1. 登录 [Cloudflare Dashboard](https://dash.cloudflare.com/) → 左侧 **Workers & Pages** → **Create** → **Pages** → **Connect to Git**。
2. 选择仓库 `LuoYu2233/adaptive-subs-app`。
3. 构建设置按下面填：
   - **Production branch**：`main`
   - **Framework preset**：`None`
   - **Build command**：留空
   - **Build output directory**：`website`
4. 点击 **Save and Deploy**，约 30 秒生成默认访问地址（如 `adaptive-subs.pages.dev`）。
5. 买好域名并把域名的 DNS（NS 记录）托管到 Cloudflare 后，在 Pages 项目 → **Custom domains** 绑定你的主域名（如 `adaptivesubs.xxx`），自动签发 HTTPS。

### （可选）接入 Cloudflare R2 高速直链下载
- 目前 `website/config.js` 默认指向 GitHub Releases 最新版直链，已经可用。
- 开通 Cloudflare R2 后：
  1. 新建 Bucket（如 `adaptive-subs-dl`），在 Bucket → **Settings → Custom Domains** 绑定子域名（如 `dl.你的域名`）。
  2. 上传本地 `release/` 里的 `AdaptiveSubs-Setup.exe`、`AdaptiveSubs-Windows.zip`、`AdaptiveSubs-Extension.zip`。
  3. 修改 `website/config.js` 里的 `downloads.setupExe`、`portableZip`、`extensionZip` 为 `https://dl.你的域名/...`，提交推送到 `main`，Cloudflare Pages 会自动秒级更新。
  4. 如需同时提供国内网盘备用下载，把 123云盘 / 夸克网盘分享链接填进 `downloads.mirrorUrl` 即可自动显示按钮。

---

## 二、Microsoft Edge 加载项商店提交清单（免费）

1. 用微软账号注册 [Microsoft Partner Center（Edge 加载项开发者）](https://partner.microsoft.com/dashboard/microsoftedge/)（个人开发者免费）。
2. 新建扩展 → 上传 `release/AdaptiveSubs-Extension.zip`（版本号 `0.4.0`，根目录直接包含 `manifest.json`）。
3. 商店列表信息（可直接复制）：

### 商店基本信息
- **名称**：`Adaptive Subs`
- **分类**：`Productivity`（效率工具）或 `Education`（教育）
- **隐私政策 URL**：`https://你的域名/privacy.html`（必填！上线 Pages 后即可填）
- **官网 URL**：`https://你的域名/`
- **支持 / 反馈 URL**：`https://github.com/LuoYu2233/adaptive-subs-app/issues`

### 简短描述（中文）
> 在 B 站和 YouTube 观看英语视频时，按你的词汇量只给可能不认识的词和短语配中文注释。

### 详细描述（中文）
```text
Adaptive Subs 是一款专为中国英语学习者打造的 B 站 / YouTube 自适应双语字幕插件——不堆满整屏双语，只在你真正可能不认识的单词与地道短语上方叠加精简中文释义。

核心亮点：
• 40,462 词中国学习者专属认知词表，结合中高考/四六级/考研/雅思/托福/GRE 难度与 25,344 条词形精确映射
• 3PL 自适应测词 + 看视频自动在线校准：点击任意单词查义并标记「我认识 / 我不认识」，模型越看越懂你
• 内置全本地免费离线英语语音识别（distil-small.en）与云端小米 MiMo 共存，没有英文字幕的视频也能看
• 紧凑 1–2 行字幕与原字幕遮挡板：按住 Z 临时看整句中文，按 B 切字幕模式，按 P 开关遮挡板
• 本地优先与隐私安全：所有设置、词汇画像和 API Key 仅保存在你的本机，不收集任何个人数据

使用前提：
本插件需配合免费开源的 Adaptive Subs Windows 本地桌面程序运行（从官网或 GitHub Releases 下载），并在本地程序设置页填写你自己的大模型 API Key（支持 DeepSeek、小米 MiMo、OpenAI）。
```

### 商店截图素材
直接上传仓库中的 3 张现成截图（位于 `docs/images/`，也可在 `website/assets/` 找到）：
- `intro.png`（播放器自适应字幕效果）
- `panel.png`（本地桌面控制台）
- `popup.png`（浏览器扩展控制弹窗）
- 商店图标：`extension/icons/icon128.png`（如需 300×300，可用 `app/web/assets/icon-256.png` 放大或导出）

### 审核备注（Notes for certification — 非常重要，请直接复制英文给审核员）
```text
Adaptive Subs is a companion browser extension for the free, open-source Adaptive Subs local desktop application (https://github.com/LuoYu2233/adaptive-subs-app).

1. Purpose of host permissions:
- http://127.0.0.1/*: Connects solely to the user's locally running Adaptive Subs desktop companion server (bound to 127.0.0.1:8765) to request context-aware Chinese glosses for English subtitles and sync the user's local vocabulary profile. All requests require a custom X-Adaptive-Subs header.
- https://*.hdslb.com/*: Downloads the English subtitle JSON file of the active Bilibili video page that the user is currently watching.
- storage: Saves user display preferences and subtitle cover-board geometry locally in chrome.storage.local.

2. Privacy & Data:
- No personal data, cookies, or browsing history are collected or transmitted to any developer server.
- Without the desktop companion app running, the extension gracefully displays the native/plain English subtitle track and shows a connection status indicator in the popup.

3. How to test:
- Install the extension and click the toolbar icon to inspect the popup UI (shows local companion status and subtitle display controls).
- Open any English video on YouTube (e.g. a TED Talk) or Bilibili; the extension detects the video player cleanly. For full gloss generation, run the Windows companion app from GitHub Releases (v0.4.0) with any DeepSeek/OpenAI API key.
```

---

## 三、Edge 商店审核通过后的收尾

拿到 Microsoft Edge 商店的正式 URL（形如 `https://microsoftedge.microsoft.com/addons/detail/adaptive-subs/...`）后：
1. 打开 `website/config.js`，把 URL 填进 `downloads.edgeStoreUrl`。
2. `git commit` 并 `git push` 到 `main`，Cloudflare Pages 会自动把官网上的 Edge 按钮切换为「前往 Microsoft Edge 加载项商店一键安装」。
