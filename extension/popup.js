"use strict";
const LEVELS = [1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 10000, 12000, 15000];   // shown scale (see content.js)
const K70 = Math.log(7 / 3) / 2;
const DEFAULTS = { enabled: true, level: 1500, pref: "concise", mode: "adaptive", gloss: "over", hideNative: true, pos: "bottom", cover: "on", showProper: true };
const normPref = (v) => (v === "detailed" ? "detailed" : "concise");
const $ = (s) => document.querySelector(s);
let cfg = { ...DEFAULTS };
let prof = null;          // profile summary from the local program (null: program not running / old version)

const nearest = (x) => LEVELS.reduce((a, b) => (Math.abs(b - x) < Math.abs(a - x) ? b : a));
const level = () => (prof ? nearest(prof.level) : cfg.level);

function render() {
  $("#enabled").checked = cfg.enabled;
  $("#hideNative").checked = cfg.hideNative;
  $("#showProper").checked = cfg.showProper !== false;
  const i = Math.max(0, LEVELS.indexOf(level()));
  $("#level").value = i;
  $("#levelValue").textContent = `≈ ${LEVELS[i].toLocaleString("en-US")} 词`;
  $("#levelNote").textContent = !prof ? "程序没开时只保存在这个浏览器里" : prof.test && prof.test.legacy
    ? "测试方法更新了，建议在程序里重测一次"
    : prof.test ? `自适应测试（${prof.test.date}）· 拖动可临时微调`
    : prof.setup ? "按考试 / 身份估算起点 · 做一次测试会准很多" : "拖动调整，或建立英语画像自动测准";
  document.querySelectorAll(".seg[data-key]").forEach((seg) => {
    seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(cfg[seg.dataset.key] === b.dataset.v)));
  });
  document.querySelector("main").style.opacity = cfg.enabled ? "" : "0.45";
  $("#coverHere").classList.toggle("off", cfg.cover === "off");
}

function renderProfile() {
  const box = $("#profileBox");
  if (!prof) { box.hidden = true; return; }
  box.hidden = false;
  box.classList.toggle("todo", !prof.setup);
  const marked = (prof.stats.marked_known || 0) + (prof.stats.marked_unknown || 0);
  const phr = prof.irt && prof.irt.phrase_tier ? prof.irt.phrase_tier.split("（")[0] : "";
  $("#profileText").innerHTML = !prof.setup
    ? "<b>还没有建立英语画像。</b>做个 3 分钟四选一自适应测试，注释会准很多。"
    : `${phr ? `短语：<b>${phr}</b> · ` : ""}看视频标记过 <b>${marked}</b> 个词`;
  $("#openProfile").textContent = prof.setup ? "英语画像 ›" : "建立英语画像（约 3 分钟）";
}

function save() {
  chrome.storage.local.set({ settings: cfg });
  render();
}

// (The cover board is off by default for every UP 主 / channel — P on the video or the row
// below turns it on — so there is no list of UP 主s it was closed for any more.)
chrome.storage.local.get(["settings"], (r) => {
  cfg = { ...DEFAULTS, ...((r && r.settings) || {}) };
  if (r && r.settings && r.settings.level && r.settings.levelScale !== 3) {   // saved on an older scale (see content.js)
    const th = r.settings.levelScale === 2 ? Math.log(cfg.level / Math.atan(2)) : Math.log(cfg.level / 1.55);
    cfg.level = nearest(Math.exp(th - K70));
  }
  cfg.levelScale = 3;
  if (!LEVELS.includes(cfg.level)) cfg.level = DEFAULTS.level;
  cfg.pref = normPref(cfg.pref);
  render();
});

$("#enabled").addEventListener("change", (e) => { cfg.enabled = e.target.checked; save(); });
$("#hideNative").addEventListener("change", (e) => { cfg.hideNative = e.target.checked; save(); });
$("#showProper").addEventListener("change", (e) => { cfg.showProper = e.target.checked; save(); });
$("#level").addEventListener("input", (e) => {
  cfg.level = LEVELS[+e.target.value];
  save();
  if (prof) {
    prof.level = cfg.level;
    clearTimeout(window._lvTimer);           // save to the shared profile once the slider stops
    window._lvTimer = setTimeout(() => {
      chrome.runtime.sendMessage({ type: "setprofile", payload: { level: cfg.level } }, () => {
        chrome.storage.local.set({ profileRev: Date.now() });     // tell open video tabs to reload it
      });
    }, 300);
  }
  render();
});
let activeTabId = null;
let setHereUI = null;

document.querySelectorAll(".seg[data-key]").forEach((seg) => {
  seg.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const key = seg.dataset.key;
    cfg[key] = b.dataset.v;
    save();
    // Clicking "遮挡板：开 / 关" on a video page immediately shows / hides the board on this video too
    if (key === "cover" && activeTabId != null) {
      chrome.tabs.sendMessage(activeTabId, { type: "cover", on: cfg.cover === "on" }, (r) => {
        if (!chrome.runtime.lastError && r && setHereUI) setHereUI(!!r.cover);
      });
    }
  });
});

// the video in the current tab: cover board on / off for its UP 主 / YouTube channel + regen button
chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
  const tab = tabs && tabs[0];
  if (!tab || tab.id == null) return;
  chrome.tabs.sendMessage(tab.id, { type: "where" }, (w) => {
    if (chrome.runtime.lastError || !w) return;
    if (w.hasVideo) activeTabId = tab.id;
    if (w.canRegen) {
      const rr = $("#regenRow"), rb = $("#regenBtn");
      rr.hidden = false;
      rb.addEventListener("click", () => {
        rb.disabled = true;
        rb.textContent = "已开始重新生成…";
        chrome.tabs.sendMessage(tab.id, { type: "regen" }, () => {
          setTimeout(() => window.close(), 350);
        });
      });
    }
    if (!w.hasVideo) return;
    const row = $("#coverHere"), seg = row.querySelector(".seg");
    const name = w.name && w.name.length > 14 ? `${w.name.slice(0, 13)}…` : (w.name || "");
    $("#coverHereLabel").textContent = w.owner ? `${w.here}${name ? `（${name}）` : ""}` : "当前视频";
    const show = (on) => seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String((b.dataset.v === "on") === on)));
    setHereUI = show;
    show(w.cover);
    row.hidden = false;
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      chrome.tabs.sendMessage(tab.id, { type: "cover", on: b.dataset.v === "on" }, (r) => {
        if (chrome.runtime.lastError || !r) return;
        show(r.cover);
      });
    });
  });
});

// Program not running (or not installed): offer the download section of the website for this computer
function showGetApp() {
  const p = ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "").toLowerCase();
  const os = p.includes("mac") ? "mac" : p.includes("win") ? "win" : "download";
  $("#getAppBtn").href = `https://minigwen.online/#${os}`;
  $("#getAppBtn").textContent = os === "mac" ? "下载 Mac 版程序 ›" : os === "win" ? "下载 Windows 版程序 ›" : "下载桌面程序 ›";
  $("#getApp").hidden = false;
}

function status(kind, text) {
  const el = $("#status");
  el.className = `chip ${kind}`;
  el.querySelector("span").textContent = text;
}

chrome.runtime.sendMessage({ type: "health" }, (r) => {
  const btn = $("#openSetup");
  if (r && r.setup) {
    btn.hidden = false;
    btn.onclick = () => chrome.tabs.create({ url: r.setup });
  }
  if (r && r.learn) {
    chrome.runtime.sendMessage({ type: "learn" }, (l) => {
      if (chrome.runtime.lastError || !l || l.error) return;
      $("#learnText").innerHTML = l.due
        ? `今天要复习 <b>${l.due}</b> 个 · 单词本 ${l.words} · 短语录 ${l.phrases}`
        : `单词本 <b>${l.words}</b> 个 · 短语录 <b>${l.phrases}</b> 个${l.words + l.phrases ? " · 今天没有要复习的" : ""}`;
      $("#openLearn").textContent = l.due ? "去复习 ›" : "视频回顾 ›";
      $("#openLearn").onclick = () => chrome.tabs.create({ url: r.learn + (l.due ? "?tab=review" : "") });
      $("#learnBox").hidden = false;
    });
  }
  if (r && r.profile) {
    $("#openProfile").onclick = () => chrome.tabs.create({ url: r.profile });
    chrome.runtime.sendMessage({ type: "profile", summary: true }, (p) => {
      if (chrome.runtime.lastError || !p || p.error) return;
      prof = p;
      renderProfile();
      render();
    });
  }
  if (chrome.runtime.lastError || !r || r.error === "noserver") {
    status("bad", "没连上 Adaptive Subs 程序，现在只能看纯英文字幕");
    showGetApp();
  } else if (!r.ext) {
    status("bad", "程序是旧版本：关掉它的窗口重新打开");
  } else if (!r.key) {
    status("bad", r.provider === "cloud" ? "已连接，但还没填官方服务的激活码：点右下角「程序设置」"
      : `已连接，但还没填 ${r.provider_name || r.provider || "注释模型"} 的 API key：点右下角「程序设置」`);
  } else {
    const asrText = !r.asr ? " · 语音识别未设置"
      : r.asr_mode === "local" ? " · 全本地语音识别（免费）" : " · 云端语音识别（MiMo）";
    status("ok", `已连接 · 注释用 ${r.provider_name || r.provider}` + asrText);
  }
});
