/* Adaptive Subs player.
   Data: data/index.json -> [{id, title, file}], data/<file> -> {video, cues:[{s,e,text,zh,notes:[{s,e,zh,lv,kind,key}]}]}
   Each note has a difficulty level; what is shown is decided here, from the viewer's level and
   personal marks (known / always show), with a repeat cap and a per-line cap. */
(() => {
  "use strict";

  // Shown vocabulary = word rank where P(know) is 70%, so theta = ln(level) + K70.
  // Saved levels from before levelScale 3: no levelScale = old expected count (theta ~ ln(L / 1.55)),
  // levelScale 2 = interim count scale (theta = ln(L / atan 2)).
  const LEVELS = [1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 10000, 12000, 15000];
  const K70 = Math.log(7 / 3) / 2;
  const nearestLv = (x) => LEVELS.reduce((a, b) => (Math.abs(b - x) < Math.abs(a - x) ? b : a));
  const migrateLevel = (lv, scale) => nearestLv(Math.exp((scale === 2 ? Math.log(lv / Math.atan(2)) : Math.log(lv / 1.55)) - K70));
  const GAP_GRACE = 0.6;  // seconds a line stays visible after it ends, then the screen goes blank
  // How eagerly to gloss. Default "concise" (50%): clean everyday watching; "detailed" (30%): catch borderline words.
  const PREFS = {
    concise: { tau: 0.50, perLine: 2, repeat: 2 },
    detailed: { tau: 0.30, perLine: 4, repeat: 3 },
  };
  const normPref = (v) => (v === "detailed" ? "detailed" : "concise");
  const STORE_KEY = "adaptive-subs:v2";
  const KIND_LABEL = { word: "单词", phrase: "短语", sense: "熟词僻义", proper: "专有名词" };

  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const params = new URLSearchParams(location.search);

  // ------------------------------------------------------------- state ---
  const saved = loadStore();
  const S = {
    video: null,
    cues: [],
    level: saved.level && saved.levelScale !== 3 ? migrateLevel(saved.level, saved.levelScale) : LEVELS.includes(saved.level) ? saved.level : 3000,
    mode: saved.mode || "adaptive",          // adaptive | plain | bilingual
    gloss: saved.gloss || "over",            // over | paren
    pref: normPref(saved.pref),              // concise (50%) | detailed (30%)
    subPos: saved.subPos || "inside",        // inside (over the video) | below
    autoPause: !!saved.autoPause,
    showProper: saved.showProper !== false,  // first mention of names gets a gloss (same as the extension's setting)
    // cover board (P): one switch and one position for every video; rect in fractions of the picture
    cover: { on: !!(saved.cover && saved.cover.on), r: (saved.cover && saved.cover.r) || null },
    defs: saved.defs && typeof saved.defs === "object" ? saved.defs : {},   // key -> short meaning of words looked up
    known: new Set(saved.known || []),       // never gloss
    unknown: new Set(saved.unknown || []),   // always gloss
    tempUnknown: new Map(),                  // recent lookups (auto-decaying)
    book: Array.isArray(saved.book) ? saved.book : [],
    introSeen: !!saved.introSeen,
    test: saved.test || null,
    tab: saved.tab || "transcript",
    visible: [],                             // per cue: Set of note indices shown
    cur: -1,                                 // current cue index
    gap: false,                              // true during a silence after the current line
    annDone: null,                           // while generating live: Set of lines whose annotations arrived
    progress: null,                          // live generation progress {done, total, finished}
    statusMsg: "",                           // message shown before subtitles arrive
  };
  const isDone = (ci) => !S.annDone || S.annDone.has(ci);
  const sig = (x) => (x >= 0 ? 1 / (1 + Math.exp(-x)) : Math.exp(x) / (1 + Math.exp(x)));
  function probUnknown(n) {
    const b = n.b != null ? Number(n.b) : Math.log(Math.max(100, Number(n.lv) || 5000));
    const a = n.a != null ? Number(n.a) : (n.kind === "word" ? 2.0 : 1.8);
    const th = (shared && shared.irt && shared.irt.theta) ? Number(shared.irt.theta) : Math.log(Math.max(300, S.level)) + K70;
    const thP = (shared && shared.irt && shared.irt.theta_phr) ? Number(shared.irt.theta_phr) : (th - 1.0);
    const delta = (shared && shared.irt && shared.irt.delta != null) ? Number(shared.irt.delta) : 0.50;
    const eff = (n.kind === "phrase" ? thP : th) - delta;
    return 1 - sig(a * (eff - b));
  }
  const isHard = (n) => (n.kind === "proper" ? S.showProper : probUnknown(n) >= PREFS[S.pref].tau);
  const markKey = (n) => (
    n.kind === "word" ? n.key
    : n.kind === "sense" ? (n.sense ? `sense:${n.key}:${n.sense}` : `sense:${n.key}`)
    : `${n.kind}:${n.key}`
  );
  // Opened from the local program: the profile (level + known-word library + marks) lives there,
  // shared with the Bilibili extension and the profile page. On GitHub Pages: this browser only.
  let shared = null;
  let bookKeys = new Set(S.book.map((b) => b.key));

  function loadStore() {
    try { return JSON.parse(localStorage.getItem(STORE_KEY)) || {}; } catch { return {}; }
  }
  function save() {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify({
        level: S.level, levelScale: 3, pref: S.pref, mode: S.mode, gloss: S.gloss, subPos: S.subPos, autoPause: S.autoPause,
        showProper: S.showProper, cover: S.cover, defs: S.defs,
        known: [...S.known], unknown: [...S.unknown], book: S.book,
        introSeen: S.introSeen, test: S.test, tab: S.tab,
      }));
    } catch { /* storage unavailable: settings just won't persist */ }
  }

  // ----------------------------------------------------------- helpers ---
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtTime = (t) => { t = Math.max(0, Math.floor(t)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`; };
  const fmtNum = (n) => n.toLocaleString("en-US");
  const nearestLevel = nearestLv;
  const shuffle = (a) => { a = a.slice(); for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  const sample = (a, n) => shuffle(a).slice(0, n);

  // ------------------------------------------------ visibility (core rule) ---
  // rough base forms of a word as written, to match the library's lemma keys ("decided" -> "decide")
  function lemmaGuesses(w) {
    w = w.toLowerCase().replace(/['’]s$/, "");
    const out = [w];
    const add = (x) => { if (x.length >= 2 && !out.includes(x)) out.push(x); };
    if (w.endsWith("ies")) add(w.slice(0, -3) + "y");
    if (w.endsWith("es")) add(w.slice(0, -2));
    if (w.endsWith("s")) add(w.slice(0, -1));
    if (w.endsWith("ied")) add(w.slice(0, -3) + "y");
    if (w.endsWith("ed")) { add(w.slice(0, -2)); add(w.slice(0, -1)); if (/(.)ed$/.test(w)) add(w.slice(0, -3)); }
    if (w.endsWith("ing")) { add(w.slice(0, -3)); add(w.slice(0, -3) + "e"); if (/(.)ing$/.test(w)) add(w.slice(0, -4)); }
    return out;
  }
  // Words marked 不认识 (or looked up recently) that this video has no annotation for: gloss them with
  // the meaning saved when they were looked up / marked — like the extension does.
  function addMarkedWords(c) {
    c.notes = c.notes.filter((n) => !n.local);
    if (!S.unknown.size && !S.tempUnknown.size) return;
    const extra = [];
    for (const m of c.text.matchAll(WORD_RE)) {
      const s = m.index, e = s + m[0].length;
      if (c.notes.some((n) => n.s < e && s < n.e)) continue;
      const zhOf = (k) => (S.tempUnknown.get(k) && S.tempUnknown.get(k).zh) || S.defs[k] || "";
      const key = lemmaGuesses(m[0]).find((k) => (S.unknown.has(k) || S.tempUnknown.has(k)) && zhOf(k));
      if (key) extra.push({ s, e, zh: zhOf(key), lv: 99999, kind: "word", key, local: true });
    }
    if (extra.length) c.notes = c.notes.concat(extra).sort((a, b) => a.s - b.s);
  }

  function computeVisible() {
    S.cues.forEach(addMarkedWords);
    const count = new Map();
    S.visible = S.cues.map((c) => {
      const cand = [];
      c.notes.forEach((n, i) => {
        const mk = markKey(n);
        const forced = S.unknown.has(mk) || S.tempUnknown.has(mk);
        if (!forced && S.known.has(mk)) return;
        if (forced || isHard(n)) {
          cand.push({ i, forced, pUnk: n.kind === "proper" ? 0.55 : S.tempUnknown.has(mk) ? 0.90 : probUnknown(n), key: mk, repeatCap: n.kind === "proper" ? 1 : PREFS[S.pref].repeat });
        }
      });
      cand.sort((a, b) => (b.forced - a.forced) || (b.pUnk - a.pUnk));
      const keep = new Set();
      for (const x of cand) {
        if (keep.size >= PREFS[S.pref].perLine) break;
        const seen = count.get(x.key) || 0;
        if (!x.forced && seen >= x.repeatCap) continue;
        count.set(x.key, seen + 1);
        keep.add(x.i);
      }
      return keep;
    });
  }

  // ---------------------------------------------------------- rendering ---
  const WORD_RE = /[A-Za-z][A-Za-z'’-]*/g;

  function wrapWords(text, ci) {
    let out = "", last = 0;
    for (const m of text.matchAll(WORD_RE)) {
      out += plain(text.slice(last, m.index));
      const w = m[0].replace(/[-']+$/, "");
      const cls = bookKeys.has(w.toLowerCase()) ? "tok inbook" : "tok";
      out += `<span class="${cls}" data-c="${ci}" data-w="${esc(w)}">${esc(m[0])}</span>`;
      last = m.index + m[0].length;
    }
    return out + plain(text.slice(last));
  }
  // non-word text: show YouTube's speaker-change marker ">>" as a dialogue dash
  const plain = (s) => esc(s).replace(/&gt;&gt;\s*/g, "– ");

  // style: "over" | "paren" | "none"
  function lineHTML(ci, style) {
    const c = S.cues[ci], t = c.text, vis = S.visible[ci];
    let html = "", pos = 0;
    c.notes.forEach((n, i) => {
      html += wrapWords(t.slice(pos, n.s), ci);
      const word = esc(t.slice(n.s, n.e));
      const extra = (S.unknown.has(markKey(n)) ? " forced" : "") + (bookKeys.has(n.key) ? " inbook" : "");
      const attrs = `data-c="${ci}" data-n="${i}"`;
      if (style !== "none" && vis.has(i)) {
        html += style === "over"
          ? `<span class="tok g${extra}" ${attrs}><span class="w">${word}</span><span class="zh">${esc(n.zh)}</span></span>`
          : `<span class="tok p${extra}" ${attrs}><span class="w">${word}</span><span class="pz">(${esc(n.zh)})</span></span>`;
      } else {
        html += `<span class="tok${bookKeys.has(n.key) ? " inbook" : ""}" ${attrs}>${word}</span>`;
      }
      pos = n.e;
    });
    return html + wrapWords(t.slice(pos), ci);
  }

  // ---- subtitle position: inside the video (overlay) or below it; fullscreen is always inside
  const frame = () => $("#playerFrame");
  const isFs = () => document.fullscreenElement === frame() || frame().classList.contains("pseudo-fs");
  // On a narrow (phone) video, subtitles inside would cover too much of the picture,
  // so they go below it there — except in fullscreen.
  const subsInside = () => isFs() || (S.subPos === "inside" && frame().clientWidth >= 560);

  function placeSubs() {
    const st = $("#stageText");
    const target = subsInside() ? $("#overlaySubs") : $("#stage");
    if (st.parentElement !== target) target.prepend(st);
    $("#stage").classList.toggle("bar-only", subsInside());
    layoutCover();
  }

  function renderStage() {
    const line = $("#line"), zh = $("#lineZh"), meta = $("#lineMeta");
    const ci = S.cur;
    // inside the video, show the box only while a line is being spoken (not during silences),
    // or while a new video's subtitles are still being fetched (progress / error + retry)
    const loading = !S.cues.length && !!S.statusMsg && !!S.video;
    $("#overlaySubs").hidden = !(subsInside() && ((ci >= 0 && S.cues[ci] && !S.gap) || loading));
    if (ci >= 0 && S.cues[ci] && S.gap) {          // silence after a line: show nothing
      line.className = "line";
      line.innerHTML = "";
      zh.hidden = true;
      meta.textContent = `第 ${ci + 1} / ${S.cues.length} 句 · ${fmtTime(S.cues[ci].s)}`;
      return;
    }
    if (ci < 0 || !S.cues[ci]) {
      line.className = "line";
      line.innerHTML = `<span class="placeholder">${esc(S.cues.length ? "▶ 播放视频，字幕会显示在这里" : S.statusMsg || "正在加载字幕…")}</span>`
        + (S.retryId && !S.cues.length ? ` <button class="btn btn-primary retry-btn" type="button">重试</button>` : "")
        + (!S.video && S.emptyPick ? ` <button class="btn btn-primary pick-btn" type="button">打开本地视频</button>` : "");
      const rb = $(".retry-btn", line);
      if (rb) rb.onclick = () => openVideo(S.retryId);
      const pb = $(".pick-btn", line);
      if (pb) pb.onclick = pickLocal;
      zh.hidden = true;
      meta.textContent = S.cues.length ? `共 ${S.cues.length} 句` : "";
      return;
    }
    const style = S.mode === "adaptive" ? S.gloss : "none";
    line.className = "line" + (style === "paren" ? " paren" : "");
    line.innerHTML = lineHTML(ci, style);
    const peek = peekOn(ci), czh = S.cues[ci].zh || "";
    zh.hidden = !(peek || (S.mode === "bilingual" && czh));
    zh.textContent = czh || (peek ? "这句的翻译还没生成" : "");
    zh.classList.toggle("wait", !czh);
    meta.textContent = `第 ${ci + 1} / ${S.cues.length} 句 · ${fmtTime(S.cues[ci].s)}${isDone(ci) ? "" : " · 这句的注释生成中…"}`;
  }

  // Z: this line's Chinese while the key is held; a quick tap keeps it until the next line starts
  const PEEK = { hold: false, sticky: false, line: -1, downAt: 0, wasSticky: false };
  const peekOn = (ci) => ci >= 0 && (PEEK.hold || PEEK.sticky) && PEEK.line === ci;
  function startPeek() {
    const i = S.cur >= 0 ? S.cur : (ready && player ? cueAtOrBefore(player.getCurrentTime()) : -1);
    if (i < 0) { toast("还没到第一句字幕"); return; }
    PEEK.wasSticky = PEEK.sticky && PEEK.line === i;          // tapping again on the same line hides it
    Object.assign(PEEK, { hold: true, line: i, downAt: performance.now() });
    S.gap = false;
    renderStage();
  }
  function endPeek(tap) {
    if (!PEEK.hold) return;
    PEEK.hold = false;
    PEEK.sticky = tap && !PEEK.wasSticky;
    renderStage();
  }
  const MODES = ["adaptive", "plain", "bilingual"];
  const MODE_NAMES = { adaptive: "自适应（只注释生词）", plain: "纯英文", bilingual: "中英对照" };
  function cycleMode() {
    S.mode = MODES[(MODES.indexOf(S.mode) + 1) % MODES.length];
    save(); renderAll();
    toast(`字幕：${MODE_NAMES[S.mode]}`);
  }

  function renderDensity() {
    const total = S.visible.reduce((a, s) => a + s.size, 0);
    const per = S.cues.length ? total / S.cues.length : 0;
    const [cls, label] = per < 0.25 ? ["pill-warn", "偏少"] : per <= 1 ? ["pill-good", "合适"] : ["pill-bad", "偏多"];
    let html = S.mode === "adaptive"
      ? `<span>本集显示 <b>${total}</b> 个注释 · 平均每句 ${per.toFixed(2)} 个</span>${S.annDone ? "" : `<span class="pill ${cls}">密度${label}</span>`}`
      : `<span>${S.mode === "plain" ? "纯英文模式：不显示注释" : "中英对照模式：显示整句翻译，用来对比"}</span>`;
    if (S.progress) {
      const p = S.progress, pct = Math.round((100 * p.done) / Math.max(1, p.total));
      html += p.finished
        ? `<span class="gen done"><span class="gen-bar"><span style="width:100%"></span></span>注释已全部生成${p.seconds ? `（用时 ${p.seconds} 秒）` : ""}</span>`
        : `<span class="gen"><span class="gen-bar"><span style="width:${pct}%"></span></span>注释生成中 ${pct}% · 优先处理你正在看的位置</span>`;
    }
    $("#density").innerHTML = html;
    $("#levelValue").textContent = `≈ ${fmtNum(S.level)} 词`;
    $("#levelRange").value = LEVELS.indexOf(S.level);
    $("#levelRange").setAttribute("aria-valuetext", `${S.level} 词`);
  }

  function renderControls() {
    $$("#modeSeg button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.mode === S.mode)));
    $$("#glossSeg button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.gloss === S.gloss)));
    $$("#posSeg button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.pos === S.subPos)));
    $$("#prefSeg button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.pref === S.pref)));
    $("#prefSeg").closest(".ctl-group").style.opacity = S.mode === "adaptive" ? "" : "0.5";
    placeSubs();
    $("#glossSeg").closest(".ctl-group").style.opacity = S.mode === "adaptive" ? "" : "0.5";
    $("#autoPause").checked = S.autoPause;
    $("#showProper").checked = S.showProper;
    $("#regenBtn").disabled = !S.video || !S.video.local || !!es;
    $$(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === S.tab)));
    $$(".tab-panel").forEach((p) => { p.hidden = p.id !== `tab-${S.tab}`; });
    $("#bookCount").textContent = S.book.length;
  }

  // transcript
  function trText(ci) {
    const c = S.cues[ci];
    if (S.mode !== "adaptive") return plain(c.text);
    let html = "", pos = 0;
    c.notes.forEach((n, i) => {
      if (!S.visible[ci].has(i)) return;
      html += plain(c.text.slice(pos, n.s)) + esc(c.text.slice(n.s, n.e)) + `<span class="tz${S.unknown.has(markKey(n)) ? " forced" : ""}">(${esc(n.zh)})</span>`;
      pos = n.e;
    });
    return html + plain(c.text.slice(pos));
  }

  function renderTranscript(scrollToActive = true) {
    const panel = $("#tab-transcript");
    panel.innerHTML = S.cues.map((c, ci) => `
      <div class="tr-row${isDone(ci) ? "" : " pending"}" data-c="${ci}"${c.text ? "" : " hidden"}>
        <span class="tr-time">${fmtTime(c.s)}</span>
        <div><div class="tr-text">${trText(ci)}</div>${S.mode === "bilingual" && c.zh ? `<div class="tr-zh">${esc(c.zh)}</div>` : ""}</div>
      </div>`).join("");
    markActiveRow(scrollToActive);
  }

  let lastUserScroll = 0;
  function markActiveRow(force) {
    const panel = $("#tab-transcript");
    const prev = $(".tr-row.active", panel);
    const row = S.cur >= 0 ? panel.children[S.cur] : null;
    if (prev && prev !== row) prev.classList.remove("active");
    if (!row) return;
    row.classList.add("active");
    if (!panel.hidden && (force || Date.now() - lastUserScroll > 4000)) {
      panel.scrollTop = row.offsetTop - panel.clientHeight / 2 + row.offsetHeight / 2;
    }
  }

  // pre-watch list
  function previewList() {
    const agg = new Map();
    S.cues.forEach((c, ci) => c.notes.forEach((n) => {
      const mk = markKey(n);
      if ((S.known.has(mk) && !S.unknown.has(mk)) || !(isHard(n) || S.unknown.has(mk))) return;
      let a = agg.get(mk);
      if (!a) agg.set(mk, (a = { key: mk, zh: n.zh, kind: n.kind, lv: n.lv, count: 0, first: ci, n }));
      a.count++;
    }));
    return { list: [...agg.values()].sort((a, b) => (b.count - a.count) || (b.lv - a.lv)), total: agg.size };
  }

  function renderPreview() {
    const panel = $("#tab-preview");
    const { list, total } = previewList();
    if (!total) {
      panel.innerHTML = `<div class="empty"><div class="empty-title">这集没有需要提示的词</div>按你现在的词汇量，这集基本都能看懂。可以把词汇量调低一点试试。</div>`;
      return;
    }
    panel.innerHTML = `
      <p class="panel-intro">按你现在的词汇量（<b>≈ ${fmtNum(S.level)}</b>），这集最值得先认识的 ${Math.min(15, total)} 个词。已经认识的点「认识」，看的时候就不再提示。</p>
      ${list.slice(0, 15).map((a) => `
        <div class="wrow">
          <div><div class="w-term">${esc(a.key)}</div><div class="w-zh">${esc(a.zh)}</div></div>
          <div class="w-actions">
            <button class="btn btn-ghost btn-sm" data-act="know" data-key="${esc(a.key)}">认识</button>
            <button class="btn btn-ghost btn-sm" data-act="book" data-c="${a.first}" data-key="${esc(a.key)}">${bookKeys.has(a.key) ? "✓ 已收藏" : "+ 生词本"}</button>
          </div>
          <div class="w-meta">
            ${a.kind !== "word" ? `<span class="tag tag-${a.kind}">${KIND_LABEL[a.kind]}</span>` : ""}
            <span>出现 ${a.count} 次</span>
            <button class="time-link" data-act="seek" data-c="${a.first}">▶ ${fmtTime(S.cues[a.first].s)}</button>
          </div>
        </div>`).join("")}
      <div class="panel-foot"><span>本集共 ${total} 个需要提示的词 / 短语</span></div>`;
  }

  // wordbook
  function renderBook() {
    const panel = $("#tab-book");
    if (!S.book.length) {
      panel.innerHTML = `<div class="empty"><div class="empty-title">生词本还是空的</div>点击字幕里的词，选「加入生词本」。单词会连同原句和时间点一起保存，之后可以一键回到原片段重听。</div>`;
      return;
    }
    const items = S.book.map((b, i) => ({ b, i })).reverse();
    panel.innerHTML = items.map(({ b, i }) => {
      const sameVideo = S.video && b.vid === S.video.id;
      return `
      <div class="wrow">
        <div><div class="w-term">${esc(b.term)}</div>${b.zh ? `<div class="w-zh">${esc(b.zh)}</div>` : ""}</div>
        <div class="w-actions"><button class="x-btn" data-act="unbook" data-i="${i}" aria-label="从生词本删除" title="删除">×</button></div>
        <div class="w-sent">${markTerm(b.sentence, b.term)}</div>
        <div class="w-meta">
          ${b.kind && b.kind !== "word" ? `<span class="tag tag-${b.kind}">${KIND_LABEL[b.kind]}</span>` : ""}
          ${sameVideo ? `<button class="time-link" data-act="seekt" data-t="${b.t}">▶ 回到 ${fmtTime(b.t)} 重听</button>` : ""}
        </div>
      </div>`;
    }).join("") + `<div class="panel-foot"><span>保存在这台设备的浏览器里</span><button class="btn btn-ghost btn-sm" data-act="export">导出 CSV（可导入 Anki）</button></div>`;
  }

  function markTerm(sentence, term) {
    const i = sentence.toLowerCase().indexOf(term.toLowerCase());
    if (i < 0) return esc(sentence);
    return esc(sentence.slice(0, i)) + `<mark>${esc(sentence.slice(i, i + term.length))}</mark>` + esc(sentence.slice(i + term.length));
  }

  function renderAll(scrollTranscript = true) {
    computeVisible();
    renderControls();
    renderDensity();
    renderStage();
    renderTranscript(scrollTranscript);
    renderPreview();
    renderBook();
  }

  // ------------------------------------------------------ personal marks ---
  const shownKey = (k) => k.replace(/^(sense|phrase):/, "");
  function markKnown(key, silent) {
    S.known.add(key); S.unknown.delete(key); save(); renderAll(); pushMark(key, "known");
    if (!silent) toast(`已标为认识：${shownKey(key)}，之后不再提示`, () => { S.known.delete(key); save(); renderAll(); pushMark(key, "clear"); });
  }
  function markUnknown(key, zh) {
    S.unknown.add(key); S.known.delete(key); save(); renderAll(); pushMark(key, "unknown", zh);
    toast(`以后总是提示：${shownKey(key)}`, () => { S.unknown.delete(key); save(); renderAll(); pushMark(key, "clear"); });
  }
  function restore(key) { S.known.delete(key); S.unknown.delete(key); save(); renderAll(); pushMark(key, "clear"); toast(`已恢复：${shownKey(key)}`); }

  // ------------------------------------------------- shared profile (local program) ---
  const API_H = { "X-Adaptive-Subs": "1", "Content-Type": "application/json" };
  async function loadShared() {
    try {
      const r = await fetch("api/profile", { headers: API_H, cache: "no-store" });
      const p = await r.json();
      if (!r.ok || !Array.isArray(p.known)) return;
      shared = p;
      S.level = nearestLevel(p.level);
      S.known = new Set(p.known);
      S.unknown = new Set(p.unknown);
      S.tempUnknown = new Map(Object.entries(p.temp_unknown || {}));
      await loadBook();
      if (S.cues.length) renderAll(); else renderControls();
    } catch { /* old program version: keep this browser's own marks */ }
  }
  // With the program: the 生词本 tab shows the program's 单词本 + 短语录 (still being learned), shared with
  // the 学习 page and the extension. A word list kept in this browser before is moved there once.
  let serverBook = false;
  async function loadBook() {
    try {
      if (!localStorage.getItem("asubs.bookMoved") && S.book.length && !serverBook) {
        const items = S.book.filter((b) => b.vid && b.hasNote !== false)
          .map((b) => ({ vid: b.vid, key: b.mk || b.key, t: b.t, zh: b.zh, en: b.sentence, term: b.term }));
        const r0 = await fetch("api/learn", { method: "POST", headers: API_H, body: JSON.stringify({ op: "add", items }) });
        if (r0.ok) localStorage.setItem("asubs.bookMoved", "1");
      }
      const r = await fetch("api/learn/notebook", { headers: API_H, cache: "no-store" });
      if (!r.ok) return;
      const nb = await r.json();
      serverBook = true;
      S.book = nb.items.filter((e) => e.status === "learning").reverse().map((e) => {
        const src = e.sources[0] || {};
        return { key: e.key, mk: e.key, term: e.term, zh: e.zh, kind: e.kind, sentence: src.en || "", t: src.t || 0, vid: src.vid || "", hasNote: true };
      });
      bookKeys = new Set(S.book.flatMap((b) => (b.kind === "phrase" ? [b.key, b.key.replace(/^phrase:/, "")] : [b.key])));
    } catch { /* old program version */ }
  }
  function noteMetaForKey(key) {
    for (let ci = 0; ci < S.cues.length; ci++) {
      const c = S.cues[ci], vis = S.visible[ci] || new Set();
      for (let ni = 0; ni < c.notes.length; ni++) {
        const n = c.notes[ni];
        if (markKey(n) === key) {
          return { kind: n.kind, shown: vis.has(ni), ...(n.b != null ? { b: n.b, a: n.a } : {}) };
        }
      }
    }
    return {};
  }
  async function pushMark(key, state, zh) {
    if (!shared) return;
    try {
      const meta = (state === "known" || state === "unknown") ? noteMetaForKey(key) : {};
      if (zh) meta.zh = zh;
      const cue = S.cues[S.cur];
      if (S.video && cue) Object.assign(meta, { vid: S.video.id, t: cue.s });    // the sentence, for the notebook
      const r = await fetch("api/mark", { method: "POST", headers: API_H, body: JSON.stringify({ key, state, ...meta }) });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      loadShared();
    } catch { toast("标记没能保存到 Adaptive Subs 程序（只保存在这个浏览器里）"); }
  }
  let levelTimer = 0;
  function pushLevel() {
    if (!shared) return;
    clearTimeout(levelTimer);
    levelTimer = setTimeout(() => fetch("api/profile", { method: "POST", headers: API_H, body: JSON.stringify({ level: S.level }) })
      .then(() => loadShared()).catch(() => {}), 400);
  }

  async function addToBook(entry) {
    if (bookKeys.has(entry.mk || entry.key)) return;
    if (serverBook && S.video) {
      const mk = entry.mk || entry.key;
      try {
        const r = await fetch("api/learn", { method: "POST", headers: API_H, body: JSON.stringify({ op: "add",
          items: [{ vid: S.video.id, key: mk, t: entry.t, zh: entry.zh, en: entry.sentence, term: entry.term }] }) });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
      } catch { toast("没能加入单词本：请确认 Adaptive Subs 程序还开着"); return; }
      S.unknown.add(mk); S.known.delete(mk);
      await loadShared();
      toast(`已加入${entry.kind === "phrase" ? "短语录" : "单词本"}：${entry.term}（以后看视频会一直注释，到「学习」页复习）`);
      return;
    }
    S.book.push({ ...entry, vid: S.video.id, added: Date.now() });
    bookKeys = new Set(S.book.map((b) => b.key));
    if (entry.hasNote) { const mk = entry.mk || entry.key; S.unknown.add(mk); S.known.delete(mk); pushMark(mk, "unknown"); }
    save(); renderAll();
    toast(`已加入生词本：${entry.term}`);
  }
  function bookEntryFromCue(ci, noteIdx, word) {
    const c = S.cues[ci];
    if (noteIdx != null) {
      const n = c.notes[noteIdx];
      return { key: n.key, mk: markKey(n), term: n.key, zh: n.zh, kind: n.kind, lv: n.lv, sentence: c.text, t: c.s, hasNote: true };
    }
    // a word without a pre-generated gloss: use the same gloss if it appears elsewhere
    const key = word.toLowerCase();
    let found = null;
    S.cues.some((cc) => cc.notes.some((n) => (n.key === key ? (found = n) : false)));
    return { key, term: word, zh: found ? found.zh : "", kind: found ? found.kind : "word", lv: found ? found.lv : 0, sentence: c.text, t: c.s, hasNote: !!found };
  }

  function exportCSV() {
    const q = (s) => `"${String(s ?? "").replace(/"/g, '""')}"`;
    const rows = [["word", "meaning", "sentence", "time", "video"]].concat(
      S.book.map((b) => [b.term, b.zh, b.sentence, fmtTime(b.t), `https://www.youtube.com/watch?v=${b.vid}&t=${Math.floor(b.t)}s`]));
    const blob = new Blob(["﻿" + rows.map((r) => r.map(q).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "adaptive-subs-wordbook.csv";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }

  // --------------------------------------------------------------- toast ---
  // in real fullscreen only the fullscreen element is visible, so floating UI must live inside it
  function hostFor(el) {
    const host = document.fullscreenElement || document.body;
    if (el.parentElement !== host) host.appendChild(el);
  }

  let toastTimer = 0;
  function toast(msg, undo) {
    const el = $("#toast");
    hostFor(el);
    el.innerHTML = `<span>${esc(msg)}</span>${undo ? `<button type="button">撤销</button>` : ""}`;
    el.hidden = false;
    if (undo) $("button", el).onclick = () => { undo(); el.hidden = true; };
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 4000);
  }

  // ----------------------------------------------------------- word card ---
  let cardWasPlaying = false, activeTok = null;

  function openCard(el) {
    closeCard(false);
    const ci = +el.dataset.c, c = S.cues[ci];
    const ni = el.dataset.n != null ? +el.dataset.n : null;
    const note = ni != null ? c.notes[ni] : null;
    const term = note ? c.text.slice(note.s, note.e) : el.dataset.w;
    const key = note ? markKey(note) : term.toLowerCase();
    const shown = note && S.visible[ci].has(ni);

    if (isPlaying()) { cardWasPlaying = true; player.pauseVideo(); }
    activeTok = el; el.classList.add("active-tok");

    let main;
    if (note) {
      const action = shown
        ? `<button class="btn btn-primary btn-sm" data-act="know" data-key="${esc(key)}">我认识了，不再提示</button>`
        : S.known.has(key)
          ? `<button class="btn btn-primary btn-sm" data-act="restore" data-key="${esc(key)}">恢复提示</button>`
          : `<button class="btn btn-primary btn-sm" data-act="unknown" data-key="${esc(key)}">标为生词，总是提示</button>`;
      const pct = Math.round(probUnknown(note) * 100), th = Math.round(PREFS[S.pref].tau * 100);
      const why = note.local ? "你标记过或最近查过这个词，所以提示（释义来自当时的查询）"
        : note.kind === "proper" ? (S.showProper ? "专有名词，首次出现时提示（可在下方关闭）" : "专有名词提示已关闭")
        : shown
        ? (S.unknown.has(key) ? "你标记过这个词，所以总是提示" : S.tempUnknown.has(key) ? "你最近查过这个词，所以先提示几次" : `预计不认识概率 ${pct}%（≥ 当前阈值 ${th}%），所以提示`)
        : S.known.has(key) ? (shared && note.kind === "word" ? "在你的熟词库里（考试词表 / 常见词 / 测试 / 你的标记），所以不提示" : "你标记过认识，所以不提示")
        : !isHard(note) ? `预计不认识概率 ${pct}%（< 当前阈值 ${th}%），所以不提示` : "这句已经有更难的词，或者这个词本集提示够多次了";
      main = `
        <div class="wc-head"><span class="wc-term">${esc(term)}</span>
          <span class="tag ${note.kind !== "word" ? `tag-${note.kind}` : ""}">${KIND_LABEL[note.kind]}</span>
          ${note.local ? "" : `<span class="tag">≈ ${fmtNum(note.lv)} 词</span>`}</div>
        ${note.local ? `<div class="wc-look" id="wcLook"></div>` : `<div class="wc-zh">${esc(note.zh)}</div><div class="wc-dim">（这句话里的意思）</div>`}
        <div class="wc-note">${why}</div>
        <div class="wc-actions">${action}`;
    } else {
      main = `
        <div class="wc-head"><span class="wc-term">${esc(term)}</span></div>
        ${shared ? `<div class="wc-look" id="wcLook"></div>`
          : `<div class="wc-none">这个词没有预先生成释义，一般是常用词。</div><div class="wc-note">不确定的话，可以去词典查一下，或者先收进生词本。</div>`}
        <div class="wc-actions">${shared ? `<button class="btn btn-primary btn-sm" data-act="unknown" data-key="${esc(key)}" data-zh="">${S.unknown.has(key) ? "已标为生词" : "标为生词，总是提示"}</button>` : ""}`;
    }
    // looking at a gloss that wasn't shown counts as a lookup (temporary unknown, fades after 3 exposures)
    if (note && !note.local && !shown) recordLookup(key, note, note.zh);
    const inBook = bookKeys.has(key);
    main += `
        <button class="btn btn-ghost btn-sm" data-act="book" data-c="${ci}" ${ni != null ? `data-n="${ni}"` : ""} data-w="${esc(term)}" ${inBook ? "disabled" : ""}>${inBook ? "✓ 已在生词本" : "+ 生词本"}</button>
        <button class="btn btn-ghost btn-sm" data-act="replay" data-c="${ci}">重听本句</button>
        <a class="btn btn-ghost btn-sm" href="https://dict.youdao.com/result?word=${encodeURIComponent(term)}&lang=en" target="_blank" rel="noopener">词典 ↗</a>
      </div>`;

    const card = $("#wordCard");
    hostFor(card);
    card.innerHTML = `<button class="x-btn wc-close" data-act="close" aria-label="关闭">×</button>${main}`;
    card.hidden = false;
    // position (fixed) under the word, or above it when there is no room below
    const r = el.getBoundingClientRect(), cw = card.offsetWidth, ch = card.offsetHeight;
    let left = r.left + r.width / 2 - cw / 2;
    left = Math.max(8, Math.min(left, window.innerWidth - cw - 8));
    let top = r.bottom + 10;
    if (top + ch > window.innerHeight - 8) top = Math.max(8, r.top - ch - 10);
    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
    if (shared && (!note || note.local)) lookUp(term, key, c.text, note, shown);
  }

  // A word without a gloss: the dictionary meaning (instant, general) + its meaning in this line (asks the
  // annotation model, 1-2 s; cached by the program) — the dictionary alone can be wrong here.
  let lookReq = 0;
  async function lookUp(term, key, sentence, note, shown) {
    const req = ++lookReq;
    const st = { dict: null, dictDone: false, ctx: null, ctxDone: false, err: "" };
    const draw = () => {
      const box = req === lookReq && $("#wcLook");
      if (!box) return;
      const ctx = st.ctx && st.ctx.zh
        ? `<div class="wc-zh">${st.ctx.pos ? `<span class="wc-pos">${esc(st.ctx.pos)}</span>` : ""}${esc(st.ctx.zh)}</div>
           <div class="wc-dim">（这句话里的意思${st.ctx.note ? `；${esc(st.ctx.note)}` : ""}）</div>`
        : st.ctxDone ? (st.err ? `<div class="wc-dim">这句话里的意思没查到：${esc(st.err)}</div>` : "") : `<div class="wc-dim">正在查这句话里的意思…</div>`;
      const dict = st.dict ? `<div class="wc-dict"><span class="wc-dim">词典</span> ${esc(st.dict.zh)}</div>`
        + (st.dict.lists && st.dict.lists.length ? `<div class="wc-dim">考试词表：${esc(st.dict.lists.join("、"))}</div>` : "")
        : st.dictDone ? `<div class="wc-dim">词典里没有这个词</div>` : "";
      box.innerHTML = ctx + dict;
      const short = (st.ctx && st.ctx.zh) || (st.dict && st.dict.short) || "";
      const ub = $('#wordCard [data-act="unknown"]');
      if (ub) ub.dataset.zh = short;
      if (card().offsetTop + card().offsetHeight > window.innerHeight - 8) card().style.top = `${Math.max(8, window.innerHeight - card().offsetHeight - 8)}px`;
    };
    const card = () => $("#wordCard");
    draw();
    const get = (u, o) => fetch(u, { headers: API_H, ...(o || {}) }).then((r) => r.json()).catch(() => ({ error: "连不上程序" }));
    (async () => {
      for (const g of lemmaGuesses(term)) {
        const d = await get(`api/define?w=${encodeURIComponent(g)}`);
        if (d.zh) { st.dict = d; break; }
      }
      st.dictDone = true;
      draw();
    })();
    const r = await get("api/explain", { method: "POST", body: JSON.stringify({ word: term, sentence }) });
    st.ctxDone = true;
    if (r.zh) st.ctx = r; else st.err = r.error || "";
    draw();
    const short = (st.ctx && st.ctx.zh) || (st.dict && st.dict.short) || "";
    if (!shown && !note) recordLookup(lemmaGuesses(term).find((k) => S.defs[k]) || key, null, short);
  }

  function closeCard(resume) {
    const card = $("#wordCard");
    if (card.hidden) return;
    card.hidden = true;
    if (activeTok) activeTok.classList.remove("active-tok");
    activeTok = null;
    if (resume && cardWasPlaying && player) player.playVideo();
    cardWasPlaying = false;
  }

  // -------------------------------------------------------------- player ---
  // `player` is the active one: YouTube's iframe player, or `localPlayer` (a <video>) for files on this
  // computer, which offers the same few methods so the rest of the page doesn't care which it is.
  let player = null, ready = false, pausedFor = -1;
  let ytPlayer = null, ytReady = false, vidEl = null;
  const localPlayer = {
    getCurrentTime: () => vidEl.currentTime,
    seekTo: (t) => { vidEl.currentTime = t; },
    playVideo: () => { vidEl.play().catch(() => {}); },
    pauseVideo: () => vidEl.pause(),
    getPlayerState: () => (vidEl.paused || vidEl.ended ? 2 : 1),
    getVideoData: () => ({ video_id: vidEl.dataset.id }),
  };

  function localVideoEl() {
    if (vidEl) return vidEl;
    vidEl = document.createElement("video");
    vidEl.id = "lv";
    vidEl.className = "local-video";
    vidEl.controls = true;
    vidEl.playsInline = true;
    vidEl.preload = "auto";
    vidEl.disablePictureInPicture = true;
    // its own fullscreen button would show the bare video without our subtitles: ours (F) keeps them
    vidEl.setAttribute("controlsList", "nofullscreen nodownload noremoteplayback");
    vidEl.addEventListener("error", () => {
      if (!vidEl.getAttribute("src")) return;
      const codec = S.video && S.video.vcodec ? `（视频编码：${S.video.vcodec}）` : "";
      S.statusMsg = `浏览器播放不了这个视频的格式${codec}。MP4（H.264）、WebM、MKV 一般都能播；AVI、WMV、HEVC/H.265 编码的视频请先转成 MP4`;
      renderStage();
      toast(S.statusMsg);
    });
    vidEl.addEventListener("dblclick", (e) => { e.preventDefault(); toggleFullscreen(); });
    vidEl.addEventListener("loadedmetadata", layoutCover);
    vidEl.addEventListener("ended", () => flushWatch(true));
    frame().insertBefore(vidEl, $("#overlaySubs"));
    return vidEl;
  }

  function loadYouTube() {
    window.onYouTubeIframeAPIReady = () => {
      ytPlayer = new YT.Player("yt", {
        videoId: S.video.id,
        // fs: 0 hides YouTube's fullscreen button: it would fullscreen the bare video without our subtitles
        playerVars: { cc_load_policy: 0, rel: 0, modestbranding: 1, playsinline: 1, fs: 0 },
        events: {
          // YouTube may switch its own captions on; keep only ours
          onReady: (e) => {
            ytReady = true;
            e.target.unloadModule("captions");
            // the viewer may have switched videos while the player was loading
            if (S.video && !S.video.local) {
              player = ytPlayer; ready = true;
              if (e.target.getVideoData().video_id !== S.video.id) e.target.cueVideoById(S.video.id);
            }
          },
          onApiChange: (e) => e.target.unloadModule("captions"),
          onStateChange: (e) => { if (e.data === YT.PlayerState.PLAYING) e.target.unloadModule("captions"); },
        },
      });
    };
    const s = document.createElement("script");
    s.src = "https://www.youtube.com/iframe_api";
    document.head.appendChild(s);
  }

  const isPlaying = () => !!(ready && player.getPlayerState && player.getPlayerState() === 1);

  function cueAtOrBefore(t) {
    let lo = 0, hi = S.cues.length - 1, ans = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (S.cues[mid].s <= t + 0.05) { ans = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return ans;
  }

  let ytLoading = false;
  function ensurePlayer() {
    if (!S.video) return;
    const yt = document.getElementById("yt");
    if (S.video.local) {
      if (ytReady && ytPlayer.pauseVideo) ytPlayer.pauseVideo();
      if (yt) yt.style.visibility = "hidden";
      const v = localVideoEl();
      v.hidden = false;
      if (v.dataset.id !== S.video.id) { v.dataset.id = S.video.id; v.src = S.video.src; }
      player = localPlayer; ready = true;
      return;
    }
    if (vidEl) { vidEl.pause(); vidEl.hidden = true; }
    if (yt) yt.style.visibility = "";
    if (ytReady) {
      player = ytPlayer; ready = true;
      if (player.getVideoData().video_id !== S.video.id) player.cueVideoById(S.video.id);
      return;
    }
    player = null; ready = false;
    if (!ytLoading) { ytLoading = true; loadYouTube(); }   // its onReady picks up S.video
  }

  // while a video is generated live, tell the server where the viewer is, so it works there first
  let lastFocusT = -1, lastSentFocus = -1;
  function reportFocus(t) {
    if (!es || !S.video) { lastFocusT = t; return; }
    const jumped = lastFocusT >= 0 && Math.abs(t - lastFocusT) > 3;
    if (jumped || lastSentFocus < 0 || Math.abs(t - lastSentFocus) > 20) {
      lastSentFocus = t;
      fetch(`api/focus?v=${encodeURIComponent(S.video.id)}&t=${t.toFixed(1)}`).catch(() => {});
    }
    lastFocusT = t;
  }

  let lastIdx = -1;   // the line that was playing on the previous tick
  function tick() {
    if (!ready || !player.getCurrentTime) return;
    const t = player.getCurrentTime();
    reportFocus(t);
    let i = cueAtOrBefore(t);
    // intensive listening: pause when the line that was playing reaches its end.
    // Checked against the previous tick's line, so back-to-back lines can't slip past.
    if (S.autoPause && lastIdx >= 0 && pausedFor !== lastIdx && isPlaying()) {
      const end = S.cues[lastIdx].e;
      if (t >= end - 0.12 && t < end + 0.6) { player.pauseVideo(); pausedFor = lastIdx; i = lastIdx; }
    }
    lastIdx = i;
    // video resumed from YouTube's own controls while a word card is open: let subtitles move on
    if (!$("#wordCard").hidden && isPlaying()) closeCard(false);
    // a line stays on screen until it ends (+ a short grace), not until the next one starts
    if (PEEK.sticky && i !== PEEK.line) PEEK.sticky = false;
    const gap = i >= 0 && (t > S.cues[i].e + GAP_GRACE || !S.cues[i].text) && !peekOn(i);
    trackWatch(i, t);
    if ((i !== S.cur || gap !== S.gap) && $("#wordCard").hidden) {
      const moved = i !== S.cur;
      S.cur = i;
      S.gap = gap;
      renderStage();
      if (moved) markActiveRow();
    }
  }

  function seekCue(ci, play = true) {
    if (!S.cues[ci]) return;
    closeCard(false);
    pausedFor = -1;
    lastIdx = ci;
    S.cur = ci;
    S.gap = false;
    renderStage();
    markActiveRow(true);
    if (!ready) return;
    player.seekTo(S.cues[ci].s + 0.01, true);
    if (play) player.playVideo();
  }
  function seekTime(t) {
    const ci = cueAtOrBefore(t);
    seekCue(ci >= 0 ? ci : 0);
  }
  const replay = () => seekCue(S.cur >= 0 ? S.cur : 0);
  const step = (d) => {
    let ci = (S.cur >= 0 ? S.cur : -1) + d;
    while (S.cues[ci] && !S.cues[ci].text) ci += d;          // skip lines without words (music, silence)
    seekCue(Math.max(0, Math.min(S.cues.length - 1, ci)));
  };
  function togglePlay() {
    if (!ready) return;
    isPlaying() ? player.pauseVideo() : player.playVideo();
  }

  // ---- cover board (P): a frosted board over subtitles printed in the picture (common in Bilibili
  // downloads). One switch and one position for all videos; our subtitles sit on the board.
  const COVER_DEFAULT = { x0: 0.1, y0: 0.78, x1: 0.9, y1: 0.95 };
  let coverEl = null;
  function pictureRect() {              // where the picture is inside the frame (letterboxed)
    const f = frame().getBoundingClientRect();
    let w = f.width, h = f.height;
    const vw = vidEl && !vidEl.hidden ? vidEl.videoWidth : 16, vh = vidEl && !vidEl.hidden ? vidEl.videoHeight : 9;
    if (vw && vh) { if (w / h > vw / vh) w = h * vw / vh; else h = w * vh / vw; }
    return { x: (f.width - w) / 2, y: (f.height - h) / 2, w, h };
  }
  function coverRect() { return S.cover.on && S.video ? (S.cover.r || COVER_DEFAULT) : null; }
  function layoutCover() {
    const r = coverRect(), ov = $("#overlaySubs");
    if (!coverEl) { if (!r) return; buildCover(); }
    coverEl.hidden = !r;
    if (!r) { ov.style.bottom = ""; ov.style.transform = ""; return; }
    const pic = pictureRect(), fh = frame().clientHeight;
    Object.assign(coverEl.style, { left: `${pic.x + r.x0 * pic.w}px`, top: `${pic.y + r.y0 * pic.h}px`,
      width: `${(r.x1 - r.x0) * pic.w}px`, height: `${(r.y1 - r.y0) * pic.h}px` });
    const mid = pic.y + ((r.y0 + r.y1) / 2) * pic.h;            // subtitles centred on the board
    ov.style.bottom = `${fh - mid}px`;
    ov.style.transform = "translateY(50%)";
  }
  function buildCover() {
    coverEl = document.createElement("div");
    coverEl.className = "cover-board";
    coverEl.innerHTML = `<span class="cover-hint">遮挡板 · 拖动移动 · 拖边缘调大小 · 双击恢复默认 · 按 P 关闭</span>
      <button class="cover-x" type="button" aria-label="关闭遮挡板" title="关闭遮挡板（P）">×</button>
      <span class="cover-edge" data-edge="t"></span><span class="cover-edge" data-edge="b"></span>
      <span class="cover-edge" data-edge="l"></span><span class="cover-edge" data-edge="r"></span>`;
    frame().insertBefore(coverEl, $("#overlaySubs"));
    let drag = null;
    coverEl.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.target.closest(".cover-x")) return;
      e.preventDefault();
      drag = { edge: e.target.dataset.edge || "move", x: e.clientX, y: e.clientY, r: { ...coverRect() }, pic: pictureRect() };
      coverEl.setPointerCapture(e.pointerId);
      coverEl.classList.add("active");
    });
    coverEl.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = (e.clientX - drag.x) / drag.pic.w, dy = (e.clientY - drag.y) / drag.pic.h, r = { ...drag.r };
      const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
      if (drag.edge === "move") {
        const w = r.x1 - r.x0, h = r.y1 - r.y0;
        r.x0 = clamp(r.x0 + dx, 0, 1 - w); r.x1 = r.x0 + w;
        r.y0 = clamp(r.y0 + dy, 0, 1 - h); r.y1 = r.y0 + h;
      } else if (drag.edge === "t") r.y0 = clamp(r.y0 + dy, 0, r.y1 - 0.04);
      else if (drag.edge === "b") r.y1 = clamp(r.y1 + dy, r.y0 + 0.04, 1);
      else if (drag.edge === "l") r.x0 = clamp(r.x0 + dx, 0, r.x1 - 0.08);
      else if (drag.edge === "r") r.x1 = clamp(r.x1 + dx, r.x0 + 0.08, 1);
      S.cover.r = r;
      layoutCover();
    });
    const end = () => { if (drag) { drag = null; coverEl.classList.remove("active"); save(); } };
    coverEl.addEventListener("pointerup", end);
    coverEl.addEventListener("pointercancel", end);
    coverEl.addEventListener("dblclick", (e) => { e.stopPropagation(); S.cover.r = null; save(); layoutCover(); });
    coverEl.querySelector(".cover-x").addEventListener("click", (e) => { e.stopPropagation(); toggleCover(); });
  }
  function toggleCover() {
    if (!S.video) return;
    S.cover.on = !S.cover.on;
    save();
    layoutCover();
    placeSubs();
    toast(S.cover.on ? "遮挡板：开（所有视频都会记住，按 P 关闭）" : "遮挡板：关");
  }

  // ---- watching calibration: lines really watched (playing, not skipped, not fast-forwarded) are
  // reported with which of their words were glossed, plus words looked up; the program updates the
  // profile from them (same as the extension). Only with the local program.
  const WATCH = { vid: "", cues: new Set(), dwell: new Map(), acted: new Set(), lookups: new Map(),
                  tempSeen: new Set(), decayed: new Set(), dirty: false, lastFlushAt: Date.now(), lastT: 0 };
  function resetWatch(vid) {
    flushWatch(true);
    WATCH.vid = vid || "";
    WATCH.cues.clear(); WATCH.dwell.clear(); WATCH.acted.clear(); WATCH.lookups.clear();
    WATCH.tempSeen.clear(); WATCH.decayed.clear(); WATCH.dirty = false; WATCH.lastFlushAt = Date.now();
  }
  function trackWatch(i, t) {
    const dt = t - WATCH.lastT;
    WATCH.lastT = t;
    if (!shared || !S.video || S.mode !== "adaptive" || !isPlaying() || document.visibilityState !== "visible") return;
    if ((vidEl && !vidEl.hidden && (vidEl.playbackRate || 1) > 1.75) || i < 0 || !S.cues[i] || dt <= 0 || dt > 0.35) return;
    const c = S.cues[i];
    const dw = (WATCH.dwell.get(i) || 0) + dt;
    WATCH.dwell.set(i, dw);
    if (dw >= Math.min(0.8, Math.max(0.3, 0.4 * ((c.e - c.s) || 2))) && !WATCH.cues.has(i)) {
      WATCH.cues.add(i);
      WATCH.dirty = true;
      for (const ni of S.visible[i] || []) {
        const n = c.notes[ni], mk = n && markKey(n);
        if (mk && S.tempUnknown.has(mk) && !WATCH.acted.has(mk)) WATCH.tempSeen.add(mk);
      }
    }
    if (WATCH.dirty && Date.now() - WATCH.lastFlushAt > 90000) flushWatch(false);
  }
  function recordLookup(key, note, zhShort) {
    if (!shared || !key || S.known.has(key) || S.unknown.has(key)) return;
    const kind = note ? note.kind : "word";
    if (kind === "proper") return;
    WATCH.acted.add(key);
    const prev = WATCH.lookups.get(key);
    const zh = zhShort || (prev && prev.zh) || "";
    WATCH.lookups.set(key, { key, kind, b: note && note.b != null ? Number(note.b) : null, a: note && note.a != null ? Number(note.a) : null, zh });
    if (zhShort && !S.defs[key]) { S.defs[key] = zhShort; save(); }
    S.tempUnknown.set(key, { rem: 3, zh });
    WATCH.dirty = true;
  }
  function flushWatch(applyDecay) {
    if (!shared || !WATCH.dirty || !WATCH.vid) return;
    const wordBins = new Map(), phrBins = new Map(), seen = new Set();
    for (const ci of WATCH.cues) {
      const c = S.cues[ci], vis = S.visible[ci] || new Set();
      if (!c) continue;
      c.notes.forEach((n, ni) => {
        if (n.local || (n.kind !== "word" && n.kind !== "phrase") || n.b == null) return;
        const mk = markKey(n);
        if (S.known.has(mk) || S.unknown.has(mk) || S.tempUnknown.has(mk) || WATCH.acted.has(mk) || seen.has(mk)) return;
        seen.add(mk);
        const bm = (Math.round(Number(n.b) * 4) / 4).toFixed(2);
        const map = n.kind === "word" ? wordBins : phrBins;
        const row = map.get(bm) || [Number(bm), 0, 0];
        row[vis.has(ni) ? 2 : 1] += 1;
        map.set(bm, row);
      });
    }
    const lookups = [...WATCH.lookups.values()];
    const tempSeen = applyDecay ? [...WATCH.tempSeen].filter((k) => !WATCH.decayed.has(k) && !WATCH.acted.has(k)) : [];
    WATCH.dirty = false;
    WATCH.lastFlushAt = Date.now();
    if (!lookups.length && !tempSeen.length && !wordBins.size && !phrBins.size) return;
    WATCH.lookups.clear();
    tempSeen.forEach((k) => WATCH.decayed.add(k));
    // all lines watched so far each time: the program replaces this video's previous report
    fetch("api/watch", { method: "POST", headers: API_H, keepalive: true, body: JSON.stringify({
      vid: WATCH.vid, lookups, temp_seen: tempSeen, word_bins: [...wordBins.values()], phr_bins: [...phrBins.values()] }) })
      .then((r) => r.json()).then((r) => { if (r && !r.error) loadShared(); }).catch(() => {});
  }

  // ---- fullscreen: the frame (video + our subtitles + toolbar) goes fullscreen together.
  // Browsers without element fullscreen (iPhone Safari) get a CSS "fill the window" fallback.
  function toggleFullscreen() {
    const f = frame();
    if (document.fullscreenElement) { document.exitFullscreen(); return; }
    if (f.classList.contains("pseudo-fs")) { f.classList.remove("pseudo-fs"); onFullscreenChange(); return; }
    const req = f.requestFullscreen || f.webkitRequestFullscreen;
    if (req) {
      Promise.resolve(req.call(f)).catch(() => { f.classList.add("pseudo-fs"); onFullscreenChange(); });
    } else {
      f.classList.add("pseudo-fs");
      onFullscreenChange();
    }
  }
  function onFullscreenChange() {
    closeCard(false);
    hostFor($("#wordCard"));
    hostFor($("#toast"));
    const fs = isFs();
    $("#fsBtn span").textContent = fs ? "退出全屏" : "全屏";
    document.body.style.overflow = frame().classList.contains("pseudo-fs") ? "hidden" : "";
    placeSubs();
    renderStage();
  }

  // ---------------------------------------------------- vocabulary test ---
  let bank = null, T = null;
  const W = { 2: 1, 1: 0.3, 0: 0 };          // known / unsure / unknown
  const PAGE = 14;
  const bandLabel = (b) => (b.hi >= 1000 ? `${+(b.hi / 1000).toFixed(1)}k` : String(b.hi));

  // Opened by double-clicking the HTML file: browsers block fetch() on file:// and
  // YouTube refuses to play inside a local file, so explain how to open it properly.
  const IS_FILE = location.protocol === "file:";
  function showFileNotice() {
    $("#testBody").innerHTML = `
      <p class="eyebrow">打开方式不对</p>
      <h2>请通过本地服务器打开这个页面</h2>
      <p class="muted">现在的地址以 <code>file://</code> 开头，说明是直接双击打开的网页文件。浏览器出于安全限制，
      不允许这样的页面读取字幕和词汇测试数据，YouTube 视频也不能在本地文件里播放。</p>
      <ol class="intro-list">
        <li><b>最简单</b>：打开 Adaptive Subs 程序（Windows 运行 <code>AdaptiveSubs.exe</code> / <code>start.bat</code>，macOS 打开 <code>AdaptiveSubs.app</code> / <code>./start.sh</code>），再访问 <code>http://127.0.0.1:8765/player.html</code></li>
        <li>或者直接用部署好的 GitHub Pages 链接</li>
      </ol>
      <div class="modal-actions"><button class="btn btn-primary" data-act="tclose">知道了</button></div>`;
    const dlg = $("#testDialog");
    if (!dlg.open) dlg.showModal();
  }

  async function openTest() {
    if (IS_FILE) { showFileNotice(); return; }
    if (shared) { if (isPlaying()) player.pauseVideo(); window.open("/profile", "_blank", "noopener"); return; }
    if (isPlaying()) player.pauseVideo();
    const dlg = $("#testDialog");
    if (!bank) {
      try {
        const r = await fetch("data/vocab_test.json");
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        bank = await r.json();
        if (!bank.bands || !bank.bands.length) throw new Error("empty word bank");
      } catch (err) {
        bank = null;
        $("#testBody").innerHTML = `
          <p class="eyebrow">词汇测试</p>
          <h3>题库没有加载出来</h3>
          <p class="muted">读取 <code>data/vocab_test.json</code> 失败（${esc(err.message || err)}）。
          如果是部署到 GitHub Pages 的版本，请确认上传了 <code>site/data/</code> 里的 vocab_test.json；
          如果是直接双击打开的本地文件，请先打开 Adaptive Subs 程序，再通过 <code>http://127.0.0.1:8765/player.html</code> 访问。</p>
          <div class="modal-actions"><button class="btn btn-ghost" data-act="tclose">关闭</button><button class="btn btn-primary" data-act="tretry">重试</button></div>`;
        if (!dlg.open) dlg.showModal();
        return;
      }
    }
    T = newTest();
    renderTest();
    if (!dlg.open) dlg.showModal();
  }

  function newTest() {
    const words = [];
    bank.bands.forEach((b, bi) => sample(b.words, 6).forEach((w) => words.push({ type: "word", band: bi, word: w.word, data: w, ans: null })));
    const items = words.slice();
    // pseudo-words spread through the test, never in the first page's opening items
    sample(bank.nonwords, 6).forEach((nw) => {
      const at = 4 + Math.floor(Math.random() * (items.length - 3));
      items.splice(at, 0, { type: "non", word: nw, ans: null });
    });
    return { items, page: 0, stage: "intro", checks: [], result: null };
  }

  function renderTest() {
    const body = $("#testBody");
    if (T.stage === "intro") {
      body.innerHTML = `
        <p class="eyebrow">词汇测试 · 约 2 分钟</p>
        <h2>测测你认识多少英文单词</h2>
        <p class="muted">一共 ${T.items.length} 个词，从简单到难。能说出一个中文意思就选「认识」；眼熟但说不出来，选「不确定」。<br>
        里面混了几个<b>不存在的假词</b>，用来校正乱选；最后还会用几道例句题核对一下。</p>
        <div class="modal-actions"><button class="btn btn-ghost" data-act="tclose">以后再说</button><button class="btn btn-primary" data-act="tstart">开始测试</button></div>`;
      return;
    }
    if (T.stage === "words") {
      const pages = Math.ceil(T.items.length / PAGE);
      const slice = T.items.slice(T.page * PAGE, (T.page + 1) * PAGE);
      const answered = T.items.filter((x) => x.ans != null).length;
      const left = slice.filter((x) => x.ans == null).length;
      body.innerHTML = `
        <div class="test-head"><span>第 ${T.page + 1} / ${pages} 页</span><span>已选 ${answered} / ${T.items.length}</span></div>
        <div class="progress"><span style="width:${(answered / T.items.length) * 100}%"></span></div>
        <h3>看到这些词，能说出中文意思吗？</h3>
        <p class="muted">不用查词。只是眼熟、说不出意思，选「不确定」。</p>
        <div class="test-grid">${slice.map((x, k) => {
          const idx = T.page * PAGE + k;
          const btn = (v, label) => `<button type="button" data-act="tans" data-i="${idx}" data-v="${v}" aria-pressed="${x.ans === v}">${label}</button>`;
          const cls = x.ans != null ? " answered" : T.showMissing ? " missing" : "";
          return `<div class="titem${cls}"><span class="titem-word">${esc(x.word)}</span><span class="tchoices">${btn(2, "认识")}${btn(1, "不确定")}${btn(0, "不认识")}</span></div>`;
        }).join("")}</div>
        <div class="modal-actions">
          ${T.page > 0 ? `<button class="btn btn-ghost" data-act="tprev">上一页</button>` : `<button class="btn btn-ghost" data-act="tclose">退出</button>`}
          ${left ? `<button class="btn btn-ghost" data-act="trest">本页剩下的都选「不认识」</button>` : ""}
          <span class="spacer"></span>
          ${left && T.showMissing ? `<span class="missing-msg">还有 ${left} 个词没选，已用红框标出</span>` : left ? `<span class="muted" style="margin:0">本页还有 ${left} 个没选</span>` : ""}
          <button class="btn btn-primary" data-act="tnext">${T.page + 1 < pages ? "下一页" : "核对词义"}</button>
        </div>`;
      return;
    }
    if (T.stage === "check") {
      const done = T.checks.every((c) => c.pick != null);
      body.innerHTML = `
        <p class="eyebrow">最后一步</p>
        <h3>核对几个你选了「认识」的词</h3>
        <p class="muted">选出这个词在句子里的意思。不记得就选「不确定」。</p>
        ${T.checks.map((c, k) => `
          <div class="mcq${c.pick == null && T.showMissing ? " missing" : ""}">
            <div class="mcq-word">${esc(c.data.word)}</div>
            <div class="mcq-ex">${esc(c.data.example)}</div>
            <div class="mcq-opts">${c.opts.map((o) => `<button type="button" data-act="tpick" data-k="${k}" data-o="${esc(o)}" aria-pressed="${c.pick === o}">${esc(o)}</button>`).join("")}</div>
          </div>`).join("")}
        <div class="modal-actions">
          <button class="btn btn-ghost" data-act="tback">返回选词</button><span class="spacer"></span>
          ${!done && T.showMissing ? `<span class="missing-msg">还有题没选，已用红框标出</span>` : ""}
          <button class="btn btn-primary" data-act="tresult">查看结果</button>
        </div>`;
      return;
    }
    if (T.stage === "result") {
      const r = T.result, lv = nearestLevel(r.est);
      body.innerHTML = `
        <p class="eyebrow">测试结果</p>
        <div class="result-num">≈ ${fmtNum(r.est)}<small>词</small></div>
        <p class="muted">按本工具的词频表估算，用来决定字幕注释的多少，不代表你全部的英语水平。</p>
        <div class="bands">${r.bands.map((b) => `<div class="band" title="${Math.round(b.r * 100)}%"><div class="band-bar" style="height:${Math.max(2, b.r * 100)}%"></div></div>`).join("")}</div>
        <div class="band-labels">${bank.bands.map((b) => `<span>${bandLabel(b)}</span>`).join("")}</div>
        <div class="note-box">
          每根柱子是一个词频段里你大概认识的比例（越往右越难）。<br>
          假词：${r.nonYes ? `${r.nonTotal} 个假词里有 ${r.nonYes} 个选了「认识」，结果已经按这个往下校正` : `${r.nonTotal} 个假词都没有选「认识」，很好`}。
          ${r.checkTotal ? `<br>词义核对：答对 ${r.checkOk} / ${r.checkTotal} 题${r.checkOk < r.checkTotal ? "，答错的词频段已下调" : ""}。` : ""}
        </div>
        <div class="modal-actions">
          <button class="btn btn-ghost" data-act="tagain">再测一次</button><span class="spacer"></span>
          <button class="btn btn-primary" data-act="tapply" data-lv="${lv}">用这个结果设置字幕（≈ ${fmtNum(lv)} 词）</button>
        </div>`;
    }
  }

  function buildChecks() {
    const known = T.items.filter((x) => x.type === "word" && x.ans === 2);
    const picked = [];
    for (let b = bank.bands.length - 1; b >= 1 && picked.length < 4; b--) {
      const pool = known.filter((x) => x.band === b);
      if (pool.length) picked.push(sample(pool, 1)[0]);
    }
    return picked.map((x) => ({ band: x.band, data: x.data, opts: shuffle([x.data.zh, ...x.data.distractors]).concat("不确定"), pick: null }));
  }

  function scoreTest() {
    const non = T.items.filter((x) => x.type === "non");
    const fa = non.reduce((a, x) => a + W[x.ans], 0) / non.length;
    let checkOk = 0;
    const bands = bank.bands.map((b, bi) => {
      const its = T.items.filter((x) => x.type === "word" && x.band === bi);
      const p = its.reduce((a, x) => a + W[x.ans], 0) / its.length;
      let r = fa >= 0.95 ? 0 : Math.max(0, Math.min(1, (p - fa) / (1 - fa)));
      const ch = T.checks.filter((c) => c.band === bi);
      if (ch.length) {
        const ok = ch.filter((c) => c.pick === c.data.zh).length;
        checkOk += ok;
        r *= 0.5 + 0.5 * (ok / ch.length);
      }
      return { lo: b.lo, hi: b.hi, r };
    });
    const est = Math.exp(Math.log(bands.reduce((a, b) => a + (b.hi - b.lo + 1) * b.r, 0) / 1.55) - K70);   // expected count -> shown scale
    return {
      est: Math.max(300, Math.round(est / 100) * 100), bands,
      nonYes: non.filter((x) => x.ans === 2).length, nonTotal: non.length,
      checkOk, checkTotal: T.checks.length,
    };
  }

  function onTestClick(e) {
    const b = e.target.closest("[data-act]");
    if (!b || b.disabled) return;
    const act = b.dataset.act;
    const dlg = $("#testDialog");
    const pageItems = () => (T ? T.items.slice(T.page * PAGE, (T.page + 1) * PAGE) : []);
    const showFirstMissing = () => { const m = $(".missing", dlg); if (m) m.scrollIntoView({ block: "center", behavior: "smooth" }); };
    if (act === "tclose") dlg.close();
    else if (act === "tretry") openTest();
    else if (act === "tstart") { T.stage = "words"; renderTest(); }
    else if (act === "tans") { T.items[+b.dataset.i].ans = +b.dataset.v; renderTest(); }
    else if (act === "trest") { pageItems().forEach((x) => { if (x.ans == null) x.ans = 0; }); renderTest(); }
    else if (act === "tprev") { T.page--; T.showMissing = false; renderTest(); }
    else if (act === "tnext") {
      if (pageItems().some((x) => x.ans == null)) { T.showMissing = true; renderTest(); showFirstMissing(); return; }
      T.showMissing = false;
      if ((T.page + 1) * PAGE < T.items.length) T.page++;
      else {
        T.checks = buildChecks();
        T.stage = T.checks.length ? "check" : "result";
        if (T.stage === "result") T.result = scoreTest();
      }
      renderTest();
      dlg.scrollTop = 0;
    }
    else if (act === "tpick") { T.checks[+b.dataset.k].pick = b.dataset.o; renderTest(); }
    else if (act === "tback") { T.stage = "words"; T.showMissing = false; renderTest(); }
    else if (act === "tresult") {
      if (T.checks.some((c) => c.pick == null)) { T.showMissing = true; renderTest(); showFirstMissing(); return; }
      T.result = scoreTest(); T.stage = "result"; T.showMissing = false; renderTest(); dlg.scrollTop = 0;
    }
    else if (act === "tagain") { T = newTest(); T.stage = "words"; renderTest(); }
    else if (act === "tapply") {
      S.level = +b.dataset.lv;
      S.test = { est: T.result.est, date: new Date().toISOString().slice(0, 10) };
      save(); renderAll();
      $("#testDialog").close();
      toast(`已按测试结果设置：≈ ${fmtNum(S.level)} 词`);
    }
  }

  // ------------------------------------------------------------- events ---
  function onAction(e) {
    const b = e.target.closest("[data-act]");
    if (!b || b.disabled) return;
    const act = b.dataset.act, key = b.dataset.key;
    if (act === "know") { closeCard(true); markKnown(key); }
    else if (act === "unknown") {
      if (b.dataset.zh) { S.defs[key] = b.dataset.zh; save(); }
      closeCard(true); markUnknown(key, b.dataset.zh);
    }
    else if (act === "regen") regenerate();
    else if (act === "restore") { closeCard(true); restore(key); }
    else if (act === "book") {
      const ci = +b.dataset.c;
      if (b.dataset.n != null || b.dataset.w) addToBook(bookEntryFromCue(ci, b.dataset.n != null ? +b.dataset.n : null, b.dataset.w || ""));
      else {
        // from the pre-watch list: find the note with this key in that cue
        const ni = S.cues[ci].notes.findIndex((n) => n.key === key);
        addToBook(bookEntryFromCue(ci, ni >= 0 ? ni : null, key));
      }
      closeCard(true);
    }
    else if (act === "unbook" && serverBook) {
      const removed = S.book[+b.dataset.i];
      fetch("api/learn", { method: "POST", headers: API_H, body: JSON.stringify({ op: "remove", key: removed.key }) })
        .then(() => loadShared()).catch(() => toast("没能删除：请确认 Adaptive Subs 程序还开着"));
      toast(`已从${removed.kind === "phrase" ? "短语录" : "单词本"}删除：${removed.term}`);
    }
    else if (act === "unbook") {
      const [removed] = S.book.splice(+b.dataset.i, 1);
      bookKeys = new Set(S.book.map((x) => x.key));
      save(); renderAll();
      toast(`已从生词本删除：${removed.term}`, () => { S.book.push(removed); bookKeys = new Set(S.book.map((x) => x.key)); save(); renderAll(); });
    }
    else if (act === "replay") seekCue(+b.dataset.c);
    else if (act === "seek") seekCue(+b.dataset.c);
    else if (act === "seekt") seekTime(+b.dataset.t);
    else if (act === "export") exportCSV();
    else if (act === "close") closeCard(true);
  }

  function bindUI() {
    $("#line").addEventListener("click", (e) => { const t = e.target.closest(".tok"); if (t) openCard(t); });
    $("#urlForm").addEventListener("submit", (e) => {
      e.preventDefault();
      const v = $("#urlInput").value;
      $("#urlInput").value = "";
      $("#urlInput").blur();
      openVideo(v);
    });
    $("#videoSelect").addEventListener("change", (e) => openVideo(e.target.value));
    $("#openLocal").addEventListener("click", pickLocal);
    $("#posSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.subPos = b.dataset.pos; save(); renderControls(); renderStage(); } });
    $("#fsBtn").addEventListener("click", toggleFullscreen);
    $("#fsBar").addEventListener("click", (e) => {
      const b = e.target.closest("[data-fs]");
      if (!b) return;
      ({ prev: () => step(-1), next: () => step(1), replay, exit: toggleFullscreen })[b.dataset.fs]();
    });
    document.addEventListener("fullscreenchange", onFullscreenChange);
    document.addEventListener("webkitfullscreenchange", onFullscreenChange);
    window.addEventListener("scroll", () => closeCard(false), { passive: true });
    $("#wordCard").addEventListener("click", onAction);
    $("#tab-preview").addEventListener("click", onAction);
    $("#tab-book").addEventListener("click", onAction);
    $("#tab-transcript").addEventListener("click", (e) => { const r = e.target.closest(".tr-row"); if (r) seekCue(+r.dataset.c); });
    ["wheel", "touchmove"].forEach((ev) => $("#tab-transcript").addEventListener(ev, () => { lastUserScroll = Date.now(); }, { passive: true }));

    $("#levelRange").addEventListener("input", (e) => { S.level = LEVELS[+e.target.value]; save(); renderAll(); pushLevel(); });
    $("#modeSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.mode = b.dataset.mode; save(); renderAll(); } });
    $("#glossSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.gloss = b.dataset.gloss; save(); renderAll(); } });
    $("#prefSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.pref = b.dataset.pref; save(); renderAll(); } });
    $("#showProper").addEventListener("change", (e) => { S.showProper = e.target.checked; save(); renderAll(); });
    $("#regenBtn").addEventListener("click", regenerate);
    $("#autoPause").addEventListener("change", (e) => { S.autoPause = e.target.checked; pausedFor = -1; save(); toast(S.autoPause ? "每句结束时会自动暂停，按空格继续" : "已关闭每句暂停"); });
    $$(".tabs button").forEach((b) => b.addEventListener("click", () => { S.tab = b.dataset.tab; save(); renderControls(); if (S.tab === "transcript") markActiveRow(true); }));

    $("#prevLine").addEventListener("click", () => step(-1));
    $("#nextLine").addEventListener("click", () => step(1));
    $("#replayLine").addEventListener("click", replay);

    $("#openTest").addEventListener("click", openTest);
    $("#levelTest").addEventListener("click", openTest);
    $("#testBody").addEventListener("click", onTestClick);
    $("#openIntro").addEventListener("click", () => $("#introDialog").showModal());
    $("#introTest").addEventListener("click", () => { $("#introDialog").close(); openTest(); });
    $("#introSkip").addEventListener("click", () => $("#introDialog").close());
    $("#introDialog").addEventListener("close", () => { S.introSeen = true; save(); });
    ["introDialog", "testDialog"].forEach((id) => $("#" + id).addEventListener("click", (e) => { if (e.target.id === id) e.target.close(); }));

    document.addEventListener("pointerdown", (e) => {
      const card = $("#wordCard");
      if (!card.hidden && !card.contains(e.target) && !e.target.closest(".tok")) closeCard(true);
    });
    document.addEventListener("keydown", (e) => {
      if (document.querySelector("dialog[open]")) return;
      if (e.key === "Escape") {
        if (!$("#wordCard").hidden) closeCard(true);
        else if (frame().classList.contains("pseudo-fs")) toggleFullscreen();
        return;
      }
      // physical keys (e.code), so a Chinese input method or Caps Lock doesn't matter — same as the extension
      const tg = e.target instanceof Element ? e.target : document.body;
      if (tg.closest("input, textarea, select") || e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return;
      const k = e.code;
      if (k === "Space" && !tg.closest("button, a")) { e.preventDefault(); togglePlay(); }
      else if (k === "ArrowLeft") { e.preventDefault(); step(-1); }
      else if (k === "ArrowRight") { e.preventDefault(); step(1); }
      else if (e.shiftKey || e.repeat) return;
      else if (k === "KeyF") toggleFullscreen();
      else if (k === "KeyR") replay();
      else if (k === "KeyZ") { e.preventDefault(); startPeek(); }
      else if (k === "KeyB") cycleMode();
      else if (k === "KeyP") toggleCover();
    });
    document.addEventListener("keyup", (e) => {
      if (e.code === "KeyZ" && PEEK.hold) endPeek(performance.now() - PEEK.downAt < 300);
    });
    // switching windows while holding Z: the keyup never comes
    window.addEventListener("blur", () => endPeek(false));
    document.addEventListener("visibilitychange", () => { if (document.hidden) { endPeek(false); flushWatch(true); } });
    window.addEventListener("pagehide", () => flushWatch(true));
    window.addEventListener("resize", () => closeCard(false));
    // re-decide inside/below whenever the video's own width changes (rotation, window resize, layout)
    const relayout = () => {
      const before = $("#stageText").parentElement;
      placeSubs();
      if ($("#stageText").parentElement !== before) renderStage();
    };
    if (window.ResizeObserver) new ResizeObserver(relayout).observe(frame());
    window.addEventListener("resize", () => setTimeout(relayout, 60));   // backup for browsers/views without RO
  }

  // ------------------------------------------------------- video loading ---
  // Saved videos load from data/<id>.json. With the local server (server.py) running, any YouTube
  // link can be opened: subtitles arrive in seconds, annotations stream in while you watch.
  let index = [];      // saved videos [{id, title, file}] (the static demo build)
  let locals = [];     // with the local program: video files on this computer [{id, title, done, running}]
  let live = false;    // local server available
  let es = null;       // EventSource of a video being generated

  async function loadLocals() {
    try { locals = (await (await fetch("api/local/list", { headers: API_H, cache: "no-store" })).json()).videos || []; }
    catch { locals = []; }
  }

  async function loadIndex() {
    try {
      const r = await fetch("data/index.json", { cache: "no-store" });
      index = r.ok ? await r.json() : [];
    } catch { index = []; }
    if (!Array.isArray(index)) index = [];
  }

  function resetVideo(video) {
    resetWatch(video && video.id);
    if (es) { es.close(); es = null; }
    closeCard(false);
    S.video = video;
    S.cues = [];
    S.cur = -1;
    S.gap = false;
    S.annDone = null;
    S.progress = null;
    S.statusMsg = "";
    S.retryId = null;
    lastIdx = -1; pausedFor = -1; lastFocusT = -1; lastSentFocus = -1;
  }

  function renderVideoSelect() {
    // with the local program: the video files opened before; the static demo: its saved YouTube videos
    const list = live
      ? locals.map((v) => ({ id: v.id, title: v.title, tag: (S.video && v.id === S.video.id && es) || v.running ? "（生成中）" : v.done ? "" : "（还没生成字幕）" }))
      : index.slice();
    if (S.video && !list.some((v) => v.id === S.video.id)) {
      list.unshift({ id: S.video.id, title: S.video.title || S.video.id, tag: es ? "（生成中）" : "" });
    }
    const sel = $("#videoSelect");
    sel.innerHTML = list.map((v) => `<option value="${esc(v.id)}">${esc(v.title)}${v.tag || ""}</option>`).join("");
    if (S.video) sel.value = S.video.id;
    sel.hidden = !list.length;
  }

  function afterVideoChange() {
    history.replaceState(null, "", `?v=${encodeURIComponent(S.video.id)}`);
    renderVideoSelect();
    renderAll();
    ensurePlayer();
    autoCover();
  }

  // a video downloaded from 推荐片源 with Chinese subtitles printed in the picture: the first time it is
  // played, open the cover board over them (once per video, so P turns it off for good)
  function autoCover() {
    const v = S.video;
    if (!v || !v.hardsub || S.cover.on) return;
    let seen;
    try { seen = JSON.parse(localStorage.getItem("asubs.autocover") || "[]"); } catch { seen = []; }
    if (!Array.isArray(seen)) seen = [];
    if (seen.includes(v.id)) return;
    seen.push(v.id);
    try { localStorage.setItem("asubs.autocover", JSON.stringify(seen.slice(-300))); } catch {}
    S.cover.on = true;
    save();
    placeSubs();
    toast("这个视频画面里有中文字幕，已打开遮挡板盖住（可拖动调整，按 P 关闭）");
  }

  async function loadSaved(entry) {
    let data;
    try { data = await (await fetch("data/" + entry.file, { cache: "no-store" })).json(); }
    catch { toast(`字幕文件 data/${entry.file} 读取失败`); return; }
    resetVideo(data.video);
    S.cues = data.cues;
    afterVideoChange();
  }

  async function openVideo(input) {
    const v = String(input || "").trim();
    if (!v) return;
    if (/^local_[0-9a-f]{16}$/.test(v)) return openLocal(v);
    if (live) return;              // the program's player shows video files on this computer only
    const saved = index.find((x) => x.id === v);
    if (saved) return loadSaved(saved);
    if (!live) { toast("打开新视频需要先打开 Adaptive Subs 程序"); return; }
    let r;
    try { r = await (await fetch(`api/open?url=${encodeURIComponent(v)}`)).json(); }
    catch { toast("连不上本地服务器，请确认 Adaptive Subs 程序还开着"); return; }
    if (r.error) { toast(r.error); return; }
    if (r.cached) {
      await loadIndex();
      return loadSaved(index.find((x) => x.id === r.id) || { id: r.id, file: r.file });
    }
    startLive(r.id);
  }

  // a video file on this computer: played from the local server (/media/<id>); subtitles from a subtitle
  // file next to it, else speech recognition of the file, streamed in like a YouTube video's annotations
  async function openLocal(id) {
    if (!live) { toast("播放本地视频需要先打开 Adaptive Subs 程序"); return; }
    let r;
    try { r = await (await fetch("api/local/open", { method: "POST", headers: API_H, body: JSON.stringify({ id }) })).json(); }
    catch { toast("连不上本地服务器，请确认 Adaptive Subs 程序还开着"); return; }
    if (!r.video) { toast(r.error || "打不开这个视频"); return; }
    if (!r.video.playable) toast(`这个视频的格式${r.video.vcodec ? `（${r.video.vcodec}）` : ""}浏览器可能放不了，放不了的话请先转成 MP4`);
    if (r.cached) {
      resetVideo(r.video);
      S.cues = r.data.cues;
      afterVideoChange();
      return;
    }
    if (r.error) {                       // the video still plays, just without subtitles
      resetVideo(r.video);
      S.statusMsg = r.error;
      afterVideoChange();
      toast(r.error);
      return;
    }
    startLive(id, r.video, r.asr || r.running ? "正在识别视频里的英语…" : "正在读取字幕文件…");
    if (r.subs) toast(`用的是视频旁边的字幕文件：${r.subs}`);
    loadLocals().then(renderVideoSelect);
  }

  // make the glosses again (the subtitles / recognised text are kept, so no second speech recognition)
  async function regenerate() {
    if (!S.video || !S.video.local || es) return;
    if (!confirm("重新生成这个视频的注释？字幕文本会保留，注释会重新调用模型生成（消耗 token）。")) return;
    let r;
    try { r = await (await fetch("api/local/open", { method: "POST", headers: API_H, body: JSON.stringify({ id: S.video.id, force: true }) })).json(); }
    catch { toast("连不上本地服务器，请确认 Adaptive Subs 程序还开着"); return; }
    if (r.error) { toast(r.error); return; }
    const t = ready && player ? player.getCurrentTime() : 0;
    startLive(S.video.id, r.video, "正在重新生成注释…");
    if (r.asr) toast("没有可复用的字幕文本，正在重新识别语音");
    if (t && vidEl) vidEl.currentTime = t;
  }

  async function pickLocal() {
    if (!live) { toast("播放本地视频需要先打开 Adaptive Subs 程序"); return; }
    toast("请在弹出的窗口里选择视频文件");
    let r;
    try { r = await (await fetch("api/local/pick", { method: "POST", headers: API_H, body: "{}" })).json(); }
    catch { toast("连不上本地服务器，请确认 Adaptive Subs 程序还开着"); return; }
    if (r.error) { toast(r.error); return; }
    if (r.id) openVideo(r.id);
  }

  function startLive(id, video, msg) {
    resetVideo(video || { id, title: "正在获取字幕…" });
    S.annDone = new Set();
    S.statusMsg = msg || "正在获取英文字幕…";
    afterVideoChange();
    let queued = false;
    const rerender = () => {   // batch re-renders while annotations stream in
      if (queued) return;
      queued = true;
      setTimeout(() => { queued = false; renderAll(false); }, 400);
    };
    const src = new EventSource(`api/stream?v=${encodeURIComponent(id)}`);
    es = src;
    const on = (type, fn) => src.addEventListener(type, (e) => { if (es === src) fn(JSON.parse(e.data)); });
    on("status", (d) => { S.statusMsg = d.msg; renderStage(); });
    on("meta", (d) => {
      S.video = { ...S.video, ...d.video };
      S.cues = d.cues.map((c) => ({ s: c.s, e: c.e, text: c.text, zh: "", notes: [] }));
      renderVideoSelect();
      renderAll();
      if (d.source === "auto") toast("这个视频没有人工字幕，用的是 YouTube 自动字幕，可能有错字或断句不准");
    });
    on("ann", (d) => {
      for (const [k, notes] of Object.entries(d)) if (S.cues[+k]) { S.cues[+k].notes = notes; S.annDone.add(+k); }
      rerender();
    });
    on("zh", (d) => { for (const [k, z] of Object.entries(d)) if (S.cues[+k]) S.cues[+k].zh = z; rerender(); });
    // speech recognition: more lines are cut while the audio is read; each line's words arrive later
    on("more", (d) => {
      d.cues.forEach((c, k) => {
        const i = d.from + k, old = S.cues[i];
        S.cues[i] = { s: c.s, e: c.e, text: c.text || (old && old.text) || "", zh: (old && old.zh) || "", notes: (old && old.notes) || [] };
      });
      rerender();
    });
    on("text", (d) => { for (const [k, t] of Object.entries(d)) if (S.cues[+k]) S.cues[+k].text = t; rerender(); });
    on("progress", (d) => { S.progress = d; renderDensity(); });
    on("done", async (d) => {
      src.close(); es = null;
      S.annDone = null;
      S.progress = { done: 1, total: 1, finished: true, seconds: d.seconds };
      if (S.video.local) { S.cues = S.cues.filter((c) => c.text); S.cur = -1; lastIdx = -1; }   // = the saved result
      if (live) await loadLocals(); else await loadIndex();
      renderVideoSelect();
      renderAll(false);
      toast(`全部注释已生成（用时 ${d.seconds} 秒），以后打开这个视频会直接加载`);
    });
    on("fail", (d) => {
      src.close(); es = null;
      S.annDone = null; S.progress = null;
      S.statusMsg = d.msg;
      S.retryId = d.retry ? id : null;
      renderAll(false);
      toast(d.msg);
    });
    src.onerror = () => {   // EventSource retries on its own; give up only if the server is gone
      if (es === src && src.readyState === EventSource.CLOSED) { es = null; toast("和本地服务器的连接断开了，请确认 Adaptive Subs 程序还开着"); }
    };
  }

  // --------------------------------------------------------------- init ---
  async function init() {
    bindUI();
    renderControls();
    renderStage();
    if (IS_FILE) {
      $("#line").innerHTML = `<span class="placeholder">请通过本地服务器打开：先打开 Adaptive Subs 程序</span>`;
      showFileNotice();
      return;
    }
    try { live = !!(await (await fetch("api/health", { cache: "no-store" })).json()).ok; } catch { live = false; }
    $("#urlForm").hidden = true;          // the program's player is for video files; YouTube: the extension
    $("#openLocal").hidden = !live;
    $("#regenBtn").hidden = !live;
    if (live) {
      await loadShared();
      // the profile page (another tab) may change it: reload when coming back
      document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && shared) loadShared(); });
    }
    // a local address without the live server = an old plain file server: say how to fix it
    // (on GitHub Pages there is never a server, so no hint there)
    $("#liveHint").hidden = live || !/^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname);
    if (live) await loadLocals(); else await loadIndex();
    renderVideoSelect();
    setInterval(tick, 100);
    const want = params.get("v");
    if (live) {
      if (want && /^local_/.test(want)) {
        await openVideo(want);
        const wantT = Math.max(0, Number(params.get("t")) || 0);   // from the 学习 page: back to a sentence
        if (wantT && vidEl) {
          const go = () => { vidEl.currentTime = wantT; };
          if (vidEl.readyState >= 1) go(); else vidEl.addEventListener("loadedmetadata", go, { once: true });
        }
      }
      else if (locals.length) await openVideo(locals[0].id);
      else { S.statusMsg = "还没有本地视频，选一个电脑上的英语视频开始看"; S.emptyPick = true; renderStage(); }
    } else if (want && index.some((v) => v.id === want)) await openVideo(want);
    else if (index.length) await loadSaved(index[0]);
    else {
      S.statusMsg = "没有找到字幕数据（data/index.json）：先运行 annotate.py，或确认 data 文件夹已上传";
      renderStage();
    }
    if (!S.introSeen) $("#introDialog").showModal();
  }

  init();
})();
