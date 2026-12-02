// Adaptive Subs 官网统一配置 —— 买了域名开通 Cloudflare R2 或 Edge 商店过审后，只需改这里！
window.ASUBS_CONFIG = {
  version: "0.4.0",
  releaseDate: "2026-12-02",

  // 下载地址：当前默认指向 GitHub Releases 最新版直链。
  // 开通 Cloudflare R2 后，把下面 3 个链接改成例如 https://dl.yourdomain.com/AdaptiveSubs-Setup.exe 即可全站生效。
  downloads: {
    setupExe: "https://github.com/LuoYu2233/adaptive-subs-app/releases/latest/download/AdaptiveSubs-Setup.exe",
    setupSize: "约 250 MB",
    portableZip: "https://github.com/LuoYu2233/adaptive-subs-app/releases/latest/download/AdaptiveSubs-Windows.zip",
    portableSize: "约 259 MB",
    extensionZip: "https://github.com/LuoYu2233/adaptive-subs-app/releases/latest/download/AdaptiveSubs-Extension.zip",
    extensionSize: "约 80 KB",

    // Edge 加载项商店过审后填入商店链接，官网按钮会自动切换为「一键安装」
    edgeStoreUrl: "",

    // 可选：国内网盘备用链接（如 123云盘 / 夸克网盘），留空则自动隐藏
    mirrorUrl: "",
    mirrorLabel: "国内网盘备用下载",
  },

  repoUrl: "https://github.com/LuoYu2233/adaptive-subs-app",
  releasesUrl: "https://github.com/LuoYu2233/adaptive-subs-app/releases",
  issuesUrl: "https://github.com/LuoYu2233/adaptive-subs-app/issues",

  // 可选：隐私政策与反馈邮箱，留空则仅展示 GitHub Issues
  contactEmail: "",
};
