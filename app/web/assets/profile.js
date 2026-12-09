/* Profile page: identity, exam scores (prior only), and the adaptive vocabulary test.
   Saves to the local program (/api/profile), shared by the browser extension and the player. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const H = { "X-Adaptive-Subs": "1", "Content-Type": "application/json" };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (n) => Number(n).toLocaleString("en-US");
  const shuffle = (a) => { a = a.slice(); for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };

  const IDENTITIES = [["high", "高中生"], ["undergrad", "大学生"], ["grad", "研究生"], ["work", "已工作"], ["other", "其他"]];
  const EXAMS = [["gaokao", "高考英语", 150, 1], ["cet4", "四级", 710, 1], ["cet6", "六级", 710, 1],
                 ["kaoyan", "考研英语", 100, 1], ["ielts", "雅思", 9, 0.5], ["toefl", "托福", 120, 1]];
  const BAND_LABELS = ["1k", "2k", "3k", "4.5k", "6k", "8k", "11k", "15k", "20k"];
  const POS_NAMES = { n: "名词", v: "动词", adj: "形容词", adv: "副词" };
  const KIND_NAMES = { phrasal_verb: "短语动词", idiom: "习语", fixed_expr: "固定搭配" };

  let P = null;          // server payload
  let identity = null;

  async function api(path, body) {
    const r = await fetch(path, body ? { method: "POST", headers: H, body: JSON.stringify(body) } : { headers: H });
    const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
    if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
    return j;
  }

  // ------------------------------------------------------------ steps 1–2 ---
  function renderForm() {
    const prof = (P && P.profile) || {};
    identity = prof.identity || identity;
    $("#identity").innerHTML = IDENTITIES.map(([id, name]) =>
      `<button type="button" class="chip" data-id="${id}" aria-pressed="${identity === id}">${name}</button>`).join("");
    $("#field").value = prof.field || "";
    const ex = prof.exams || {};
    $("#exams").innerHTML = EXAMS.map(([id, name, max, step]) => `
      <div><label class="k" for="ex-${id}">${name}</label>
      <div class="exam-in"><input type="number" id="ex-${id}" min="0" max="${max}" step="${step}" inputmode="decimal"
        value="${ex[id] != null ? ex[id] : ""}" placeholder="没考过"><span>/ ${max}</span></div></div>`).join("");
  }

  $("#identity").addEventListener("click", (e) => {
    const b = e.target.closest("[data-id]");
    if (!b) return;
    identity = b.dataset.id;
    document.querySelectorAll("#identity .chip").forEach((c) => c.setAttribute("aria-pressed", String(c === b)));
  });

  $("#saveProfile").addEventListener("click", async () => {
    const msg = $("#msg1"), btn = $("#saveProfile");
    const exams = {};
    for (const [id] of EXAMS) { const v = $(`#ex-${id}`).value.trim(); if (v !== "") exams[id] = v; }
    if (!identity && !Object.keys(exams).length) {
      msg.className = "msg bad"; msg.textContent = "至少选一下你现在的身份"; return;
    }
    btn.disabled = true; msg.className = "msg"; msg.textContent = "正在保存…";
    try {
      P = await api("/api/profile", { identity, field: $("#field").value, exams });
      msg.className = "msg ok";
      msg.textContent = `已保存。测试起跑线设为约 ${fmt(P.prior)} 词，现在开始自适应词汇测试吧。`;
      renderSummary();
      if (!T || T.stage === "intro" || T.stage === "result") { T = null; renderTest(); }
      $("#s3").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) {
      msg.className = "msg bad"; msg.textContent = e.message;
    } finally {
      btn.disabled = false;
    }
  });

  // -------------------------------------------------------------- summary ---
  function renderSummary() {
    const box = $("#summary");
    if (!P || !P.setup) { box.hidden = true; return; }
    box.hidden = false;
    const ident = (IDENTITIES.find(([id]) => id === P.profile.identity) || [0, ""])[1];
    const exams = Object.entries(P.profile.exams || {}).map(([k, v]) => `${(EXAMS.find((e) => e[0] === k) || [0, k])[1]} ${v}`);
    const irt = P.irt || {};
    const cal = P.calib;
    const calText = cal && (cal.n_videos > 0 || cal.n_events > 0)
      ? `已学习 <b>${cal.n_videos}</b> 条视频、<b>${cal.n_events}</b> 次反馈 · 听看折扣 <b>δ = ${Number(cal.delta).toFixed(2)}</b>`
      : `待开启（看视频时点认识/不认识或查词，会自动校准听看折扣 δ = ${Number(irt.delta != null ? irt.delta : 0.5).toFixed(2)}）`;
    const tempCount = (P.stats && P.stats.temp_unknown) || 0;
    box.innerHTML = `
      <h2>现在的画像</h2>
      <div class="summary">
        <div class="big">≈ ${fmt(P.level)}<small>词</small></div>
        <div class="facts">
          <div>${[ident, P.profile.field].filter(Boolean).map(esc).join("，") || "身份未填"}${exams.length ? "，" + esc(exams.join("、")) : ""}</div>
          <div>词汇能力：<b>${P.test ? (P.test.legacy ? `旧版测试（${esc(P.test.date)}），测试方法更新了，建议重测` : `自适应测试（${esc(P.test.date)}，单词 ${P.test.n_words || "?"} 题 + 短语 ${P.test.n_phrases || "?"} 题）`) : "按考试 / 身份估算起点，建议做一次词汇测试"}</b></div>
          <div>短语水平：<b>${esc(irt.phrase_tier || "默认按高考短语起步")}</b></div>
          <div>在线自校准：${calText}</div>
          <div>看视频标记：认识 <b>${P.stats.marked_known}</b> 个，不认识 <b>${P.stats.marked_unknown}</b> 个${tempCount ? `，临时生词 <b>${tempCount}</b> 个` : ""}</div>
        </div>
      </div>`;
    renderMarks();
  }

  function formatMarkLabel(k) {
    if (k.startsWith("sense:")) {
      const parts = k.split(":");
      const w = parts[1] || k;
      const anchor = parts.slice(2).join(":");
      return `${esc(w)}<small class="muted">（${anchor ? esc(anchor) : "特殊意思"}）</small>`;
    }
    if (k.startsWith("phrase:")) return `${esc(k.slice(7))}<small class="muted">（短语）</small>`;
    if (k.startsWith("proper:")) return `${esc(k.slice(7))}<small class="muted">（专名）</small>`;
    return esc(k);
  }

  function renderMarks() {
    const box = $("#s4");
    const m = P.marks;
    const temps = Object.entries(m.temp_unknown || {});
    const n = m.known.length + m.unknown.length + temps.length + (P.calib ? 1 : 0);
    box.hidden = !n;
    if (!n) return;
    const chip = (k, extra = "") => `<span class="mk">${formatMarkLabel(k)}${extra}<button type="button" data-clear="${esc(k)}" aria-label="恢复 ${esc(k)}">×</button></span>`;
    $("#marks").innerHTML = `
      ${m.unknown.length ? `<div class="muted">我不认识（总是注释，也收在<a href="/learn?tab=word">单词本 / 短语录</a>里，点 × 会一起删掉）</div><div class="marks">${m.unknown.map((k) => chip(k)).join("")}</div>` : ""}
      ${temps.length ? `<div class="muted" style="margin-top:12px">临时生词（看片查过的词，再看几次不查自动恢复）</div><div class="marks">${temps.map(([k, info]) => chip(k, `<small class="muted"> · 剩${info.rem}次</small>`)).join("")}</div>` : ""}
      ${m.known.length ? `<div class="muted" style="margin-top:12px">我认识（不再注释）</div><div class="marks">${m.known.map((k) => chip(k)).join("")}</div>` : ""}
      <div class="actions">
        ${P.calib ? `<button class="btn" type="button" id="resetCalib">重置在线校准</button>` : ""}
        ${(m.known.length + m.unknown.length + temps.length) ? `<button class="btn" type="button" id="resetMarks" title="单词本和短语录里还在学的词不受影响">清空全部标记</button>` : ""}
      </div>`;
  }

  $("#s4").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-clear]");
    try {
      if (b) { await api("/api/mark", { key: b.dataset.clear, state: "clear" }); }
      else if (e.target.id === "resetCalib") { await api("/api/profile", { reset_calib: true }); }
      else if (e.target.id === "resetMarks") { await api("/api/profile", { reset_marks: true }); }
      else return;
      P = await api("/api/profile");
      renderSummary();
    } catch (err) { alert(err.message); }
  });

  // ------------------------------------------------------- adaptive test ----
  // Same method as the standalone test page (tools/vocab_test_template.html), after TestYourVocab.org's
  // published method: Bayesian grid over theta; a known word is answered right except 5% slips; an unknown
  // word is guessed with probability gamma (right 1 in 4) or answered 不认识. gamma comes from this person's
  // own wrong / right counts only, so 不认识 never raises the estimate and a wrong guess never costs less.
  // Next item: the unused one that leaves the smallest expected spread of theta (one of the best 3).
  // Shown vocabulary = rank where P(know) is 70% (same as the program's profile_store.display_level).
  const GRID = Array.from({ length: 401 }, (_, i) => 4 + i * 0.02);      // [4.00 .. 12.00]
  const LAM = 0.05, K70 = Math.log(7 / 3) / 2;
  const WORD_MAX = 40, WORD_MIN_STOP = 20, WORD_MIN_END = 10, STOP_REL = 0.25, PHRASE_N = 8;
  const WORD_PRIOR = [8.2, 1.2], PHRASE_PRIOR_SD = 0.9;
  const RECENT_KEY = "asubs-test-recent";

  const sig = (x) => (x >= 0 ? 1 / (1 + Math.exp(-x)) : Math.exp(x) / (1 + Math.exp(x)));
  const shownVocab = (th) => Math.max(300, Math.round(Math.min(40000, Math.exp(th - K70)) / 100) * 100);

  function gammaOf(resps) {
    let W = 0, C = 0;
    for (const r of resps) { if (r.ans === "ok") C++; else if (r.ans === "wrong") W++; }
    const g = (4 / 3 * W + 1) / (W + C + 6);
    return Math.min(0.95, Math.max(0.1, g / (1 - g)));
  }
  function pAns(th, a, b, ans, gam) {
    const k = (1 - LAM) * sig(a * (th - b));
    return ans === "ok" ? k + (1 - k) * gam / 4 : ans === "wrong" ? (1 - k) * 0.75 * gam : (1 - k) * (1 - gam);
  }
  function posterior(resps, mu, sd, gam) {
    const lp = GRID.map((g) => -0.5 * ((g - mu) / sd) ** 2);
    for (const r of resps) for (let i = 0; i < GRID.length; i++) lp[i] += Math.log(pAns(GRID[i], r.a, r.b, r.ans, gam));
    let mx = -Infinity; for (const x of lp) if (x > mx) mx = x;
    let z = 0; const w = lp.map((x) => { const e = Math.exp(x - mx); z += e; return e; });
    return w.map((x) => x / z);
  }
  function quant(w, q) {
    let c = 0;
    for (let i = 0; i < w.length; i++) { c += w[i]; if (c >= q) return GRID[i] - 0.02 * (c - q) / w[i] + 0.01; }
    return GRID[GRID.length - 1];
  }
  function summarize(w) {
    let m = 0, m2 = 0; w.forEach((x, i) => { m += x * GRID[i]; m2 += x * GRID[i] * GRID[i]; });
    return { est: quant(w, 0.5), lo: quant(w, 0.025), hi: quant(w, 0.975), se: Math.sqrt(Math.max(0, m2 - m * m)) };
  }
  function loadRecent() { try { return new Set(JSON.parse(localStorage.getItem(RECENT_KEY) || "[]")); } catch { return new Set(); } }
  function saveRecent(words) {
    try {
      const old = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
      localStorage.setItem(RECENT_KEY, JSON.stringify(words.concat(old.filter((x) => !words.includes(x))).slice(0, 120)));
    } catch { /* storage unavailable */ }
  }

  // pool: bank items; used: Set of indices; w/gam: current posterior; est: its median
  function pickNextItem(pool, used, w, gam, est, recent, first) {
    const name = (it) => it.word || it.phrase;
    if (first) {
      const easy = [];
      pool.forEach((it, j) => { if (!used.has(j) && !recent.has(name(it)) && it.b >= 6.3 && it.b <= 6.8) easy.push(j); });
      if (easy.length) return easy[Math.floor(Math.random() * easy.length)];
    }
    const live = []; w.forEach((x, i) => { if (x > 1e-6) live.push(i); });
    const scored = [];
    for (const pass of [0, 1]) {
      pool.forEach((it, j) => {
        if (used.has(j) || (pass === 0 && recent.has(name(it))) || Math.abs(it.b - est) > 2.5) return;
        let ev = 0;
        for (const ans of ["ok", "wrong", "idk"]) {
          let z = 0, m = 0, m2 = 0;
          for (const i of live) { const q = w[i] * pAns(GRID[i], it.a, it.b, ans, gam); z += q; m += q * GRID[i]; m2 += q * GRID[i] * GRID[i]; }
          if (z > 0) ev += m2 - m * m / z;
        }
        scored.push([ev, j]);
      });
      if (scored.length >= 3) break;
    }
    if (!scored.length) pool.forEach((it, j) => { if (!used.has(j)) scored.push([Math.abs(it.b - est), j]); });
    scored.sort((x, y) => x[0] - y[0]);
    const top = scored.slice(0, 3);
    return top[Math.floor(Math.random() * top.length)][1];
  }

  let bank = null, T = null, busy = false;

  async function loadBank() {
    if (bank) return bank;
    const r = await fetch("/data/vocab_test_cat.json");
    if (!r.ok) throw new Error(`题库读取失败（HTTP ${r.status}）`);
    bank = await r.json();
    return bank;
  }

  function newTest() {
    T = {
      stage: "intro",
      recent: loadRecent(),
      words: [], wordUsed: new Set(), word: { est: WORD_PRIOR[0], lo: 0, hi: 0, se: WORD_PRIOR[1] },
      phrs: [], phrUsed: new Set(), phrMu: 0, phr: { est: 0, se: PHRASE_PRIOR_SD },
      gam: 0.2,
      cur: null,         // { item, opts }
      picked: null,
    };
  }

  function wordState() {
    T.gam = gammaOf(T.words);
    const w = posterior(T.words, WORD_PRIOR[0], WORD_PRIOR[1], T.gam);
    T.word = summarize(w);
    return w;
  }

  function startPhrases() {
    const offset = bank.phrase_prior_offset != null ? bank.phrase_prior_offset : -1.0;
    T.phrMu = Math.max(5.5, Math.min(10.5, T.word.est + offset));
    T.phr = { est: T.phrMu, se: PHRASE_PRIOR_SD };
    T.stage = "phrases";
  }

  function nextQuestion() {
    if (T.stage === "words") {
      const w = wordState(), n = T.words.length;
      const relOk = shownVocab(T.word.hi) / shownVocab(T.word.est) - 1 <= STOP_REL && 1 - shownVocab(T.word.lo) / shownVocab(T.word.est) <= STOP_REL;
      if (n >= WORD_MAX || (n >= WORD_MIN_STOP && relOk)) { startPhrases(); return nextQuestion(); }
      const idx = pickNextItem(bank.words, T.wordUsed, w, T.gam, T.word.est, T.recent, n === 0);
      T.wordUsed.add(idx);
      const item = bank.words[idx];
      T.cur = { item, opts: shuffle([item.zh, ...item.distractors]) };
      T.picked = null;
      renderTest();
      return;
    }
    if (T.stage === "phrases") {
      const gam = gammaOf(T.words.concat(T.phrs));
      const w = posterior(T.phrs, T.phrMu, PHRASE_PRIOR_SD, gam);
      T.phr = summarize(w);
      if (T.phrs.length >= PHRASE_N) return finish();
      const idx = pickNextItem(bank.phrases, T.phrUsed, w, gam, T.phr.est, T.recent, false);
      T.phrUsed.add(idx);
      const item = bank.phrases[idx];
      T.cur = { item, opts: shuffle([item.zh, ...item.distractors]) };
      T.picked = null;
      renderTest();
    }
  }

  function answer(choice) {
    if (busy || !T || (T.stage !== "words" && T.stage !== "phrases") || !T.cur) return;
    busy = true;
    T.picked = choice;
    renderTest();
    const item = T.cur.item;
    const ans = choice === "__skip__" ? "idk" : choice === item.zh ? "ok" : "wrong";
    (T.stage === "words" ? T.words : T.phrs).push({ b: item.b, a: item.a || (T.stage === "words" ? 2.0 : 1.8), ans, key: item.word || item.phrase });
    setTimeout(() => { busy = false; nextQuestion(); }, ans === "ok" ? 160 : 450);
  }

  function endWords() {
    if (busy || !T || T.stage !== "words" || T.words.length < WORD_MIN_END) return;
    wordState();
    startPhrases();
    nextQuestion();
  }

  async function finish() {
    T.stage = "saving";
    renderTest();
    saveRecent(T.words.concat(T.phrs).map((r) => r.key));
    const right = (rs) => rs.filter((r) => r.ans === "ok").length;
    T.summary = { nw: T.words.length, nwr: right(T.words), np: T.phrs.length, npr: right(T.phrs),
                  lo: shownVocab(T.word.lo), hi: shownVocab(T.word.hi) };
    try {
      P = await api("/api/profile", {
        test: {
          method: 2,
          theta: T.word.est, se: T.word.se,
          theta_phr: T.phr.est, se_phr: T.phr.se,
          n_words: T.words.length, n_phrases: T.phrs.length,
        },
      });
      T.stage = "result";
      renderSummary();
    } catch (e) {
      T.stage = "result";
      T.saveError = e.message;
    }
    renderTest();
  }

  function renderTest() {
    const box = $("#test");
    if (!T) {
      box.innerHTML = `<p class="muted">正在加载自适应题库…</p>`;
      loadBank().then(() => { newTest(); renderTest(); }, (e) => { box.innerHTML = `<p class="msg bad">${esc(e.message)}</p>`; });
      return;
    }
    if (T.stage === "intro") {
      const legacy = P && P.test && P.test.legacy;
      box.innerHTML = `
        ${legacy ? `<p class="msg">测试方法更新了：现在的出题和计分更准，注释也直接按新测试的结果来。建议重测一次。</p>` : ""}
        <p class="sub">约 3–4 分钟，四选一自适应测试：每答一题都重新估计你的水平，下一题挑最能测准的。
        最多 <b>40 道单词题</b>（答满 10 题后可以提前结束单词部分），再加 <b>8 道短语题</b>。<br>
        不认识就点<b>「不认识」</b>：猜错扣的分不会比「不认识」少，不必硬猜。支持键盘 <b>1–4</b> 选答案、<b>空格</b>跳过。</p>
        ${P && P.test ? `<p class="muted" style="font-size:13px">上次测试：≈ ${fmt(P.test.est)} 词（${esc(P.test.date)}${legacy ? "，旧版测试" : ""}）。再测一次会覆盖上次的结果。</p>` : ""}
        <div class="actions"><button class="btn primary" type="button" data-act="start">${P && P.test ? "重新测试" : "开始测试"}</button></div>`;
      return;
    }
    if (T.stage === "words" || T.stage === "phrases") {
      const isPhr = T.stage === "phrases";
      const it = T.cur.item;
      const headWord = isPhr ? it.phrase : it.word;
      const badge = isPhr ? (KIND_NAMES[it.kind] || "短语") : (POS_NAMES[it.pos] || it.pos);
      const nW = T.words.length;
      const pct = isPhr ? Math.min(100, 80 + (T.phrs.length / PHRASE_N) * 20) : Math.min(80, (nW / WORD_MAX) * 80);
      const counter = isPhr ? `短语第 ${T.phrs.length + 1} / ${PHRASE_N} 题` : `单词第 ${nW + 1} 题 / 最多 ${WORD_MAX} 题`;
      const live = !isPhr && nW >= 3
        ? `当前估计 ≈ ${fmt(shownVocab(T.word.est))} 词（95% 区间 ${fmt(shownVocab(T.word.lo))}–${fmt(shownVocab(T.word.hi))}）`
        : isPhr ? `单词部分：≈ ${fmt(shownVocab(T.word.est))} 词` : "答几题后显示估计值";
      box.innerHTML = `
        <div class="test-head">
          <span><span class="cat-phase">${isPhr ? "第二部分 · 短语" : "第一部分 · 单词"}</span>${counter}</span>
          <span>${Math.round(pct)}%</span>
        </div>
        <div class="progress"><span style="width:${pct.toFixed(1)}%"></span></div>
        <div class="test-head" style="margin-top:8px"><span>${live}</span>
          ${isPhr ? "" : `<button type="button" class="btn" data-act="endwords" ${nW >= WORD_MIN_END ? "" : "disabled"}>${nW >= WORD_MIN_END ? "结束单词部分" : `答满 ${WORD_MIN_END} 题后可提前结束`}</button>`}</div>
        <div class="cat-card">
          <div class="cat-word">${esc(headWord)}<span class="cat-pos">${esc(badge)}</span></div>
          <div class="cat-ex">${esc(it.example)}</div>
          <div class="cat-grid">
            ${T.cur.opts.map((o, k) => {
              const st = T.picked == null ? "" : o === it.zh ? " right" : T.picked === o ? " picked" : "";
              return `
              <button type="button" class="cat-opt${st}" data-act="pick" data-o="${esc(o)}">
                <span class="kbd">${k + 1}</span><span>${esc(o)}</span>
              </button>`; }).join("")}
          </div>
          <button type="button" class="cat-skip${T.picked === "__skip__" ? " picked" : ""}" data-act="skip">不认识（跳过）</button>
          <div class="cat-hint">快捷键：按 1–4 选释义，按空格跳过</div>
        </div>`;
      return;
    }
    if (T.stage === "saving") {
      box.innerHTML = `<p class="muted">正在保存测试结果…</p>`;
      return;
    }
    if (T.stage === "result") {
      const irt = (P && P.irt) || {};
      const bands = (P && P.test && P.test.bands) || irt.bands || [];
      const sm = T.summary || {};
      box.innerHTML = `
        ${T.saveError ? `<p class="msg bad">保存失败：${esc(T.saveError)}</p>` : ""}
        <div class="big">≈ ${fmt(P ? P.level : 0)}<small>词</small></div>
        <p class="muted" style="margin:6px 0 0">95% 区间 ${fmt(sm.lo || 0)}–${fmt(sm.hi || 0)} · 共完成 <b>${sm.nw} 道单词题</b>（答对 ${sm.nwr}）与 <b>${sm.np} 道短语题</b>（答对 ${sm.npr}）。结果已保存。</p>
        <div class="bands">${bands.map((x) => `<div class="band" title="${Math.round(x * 100)}%"><div class="band-bar" style="height:${Math.max(2, x * 100)}%"></div></div>`).join("")}</div>
        <div class="band-labels">${BAND_LABELS.map((l) => `<span>${l}</span>`).join("")}</div>
        <div class="note">
          词汇量是你认识率还有 70% 的那个难度的排名：比它常见的词你认识七成以上。每根柱子是你在这个词频段预计认识的比例，越往右越难。<br>
          <b>短语水平：</b>${esc(irt.phrase_tier || "")}<br>
          看视频时会再打一点听看折扣（看视频时会自动校准），然后按你选的档位注释：精简是不认识的概率 ≥ 50%，详细是 ≥ 30%。
        </div>
        <div class="actions"><button class="btn" type="button" data-act="again">再测一次</button></div>`;
    }
  }

  $("#test").addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const act = b.dataset.act;
    if (act === "start") { T.stage = "words"; nextQuestion(); }
    else if (act === "pick") answer(b.dataset.o);
    else if (act === "skip") answer("__skip__");
    else if (act === "endwords") endWords();
    else if (act === "again") { newTest(); T.stage = "words"; nextQuestion(); }
  });

  window.addEventListener("keydown", (e) => {
    if (!T || (T.stage !== "words" && T.stage !== "phrases") || !T.cur || busy) return;
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key >= "1" && e.key <= "4") {
      const opt = T.cur.opts[+e.key - 1];
      if (opt != null) { e.preventDefault(); answer(opt); }
    } else if (e.key === "5" || e.code === "Space") {
      e.preventDefault();
      answer("__skip__");
    }
  });

  window.ASUBS_TEST = { state: () => T, answer, endWords, bank: () => bank };     // for automated checks

  // ------------------------------------------------------------------ boot ---
  (async () => {
    try {
      P = await api("/api/profile");
    } catch (e) {
      $("#msg1").className = "msg bad";
      $("#msg1").textContent = "连不上本地程序：请确认 Adaptive Subs 的窗口还开着，然后刷新本页";
    }
    renderForm();
    renderSummary();
    renderTest();
  })();
})();
