// Adaptive Subs 官网统一配置 —— 买了域名开通 Cloudflare R2 或 Edge 商店过审后，只需改这里！
window.ASUBS_CONFIG = {
  version: "0.6.1",
  releaseDate: "2026-12-16",

  // 下载地址（全走国内高速直连）：
  // - 250 MB Windows 安装包走腾讯云 COS 上海机房（防盗链白名单 minigwen.online，实测 ~10+ MB/s）
  // - 80 KB 浏览器插件直接托管在 minigwen.online/downloads/（阿里云 ESA 香港节点秒下）
  downloads: {
    setupExe: "https://asubs-dl-1538290811.cos.ap-shanghai.myqcloud.com/v0.6.1/AdaptiveSubs-Setup.exe",
    setupSize: "约 250 MB",
    portableZip: "https://asubs-dl-1538290811.cos.ap-shanghai.myqcloud.com/v0.6.1/AdaptiveSubs-Windows.zip",
    portableSize: "约 261 MB",
    // Mac 版（Apple 芯片）：DMG 也放 COS；一行命令安装脚本 install-mac.sh 读 latest.json 里的 tar.gz 地址
    macDmg: "https://asubs-dl-1538290811.cos.ap-shanghai.myqcloud.com/v0.6.1/AdaptiveSubs-macOS-arm64.dmg",
    macDmgSize: "约 227 MB",
    macInstallCmd: "curl -fsSL https://minigwen.online/install-mac.sh | sh",
    extensionZip: "downloads/AdaptiveSubs-Extension.zip",
    extensionSize: "约 80 KB",

    // Edge 加载项商店过审后填入商店链接，官网按钮会自动切换为「一键安装」
    edgeStoreUrl: "https://microsoftedge.microsoft.com/addons/detail/adaptive-subs/gbmohbgfmkoikgahaambppcboafhkgoc",

    // 可选：国内网盘备用链接（如 123云盘 / 夸克网盘），留空则自动隐藏
    mirrorUrl: "",
    mirrorLabel: "国内网盘备用下载",
  },

  // 首页「已有 N 位用户」：中转服务器上的下载计数（只记下载类型和次数），留空则不显示
  statsApi: "https://api.minigwen.online/stats",

  repoUrl:"https://github.com/LuoYu2233/adaptive-subs-app",
  releasesUrl: "https://github.com/LuoYu2233/adaptive-subs-app/releases",
  issuesUrl: "https://github.com/LuoYu2233/adaptive-subs-app/issues",

  // 可选：隐私政策与反馈邮箱，留空则仅展示 GitHub Issues
  contactEmail: "",
};
