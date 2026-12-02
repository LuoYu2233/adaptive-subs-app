/* Profile page: identity, exam scores (prior only), and 3PL-IRT Computerized Adaptive Test (CAT).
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
          <div>词汇能力：<b>${P.test ? `3PL 自适应测试（${esc(P.test.date)}，单词 ${P.test.n_words || "?"} 题 + 短语 ${P.test.n_phrases || "?"} 题）` : "按考试 / 身份估算起点，建议做一次词汇测试"}</b></div>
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
      ${m.unknown.length ? `<div class="muted">我不认识（总是注释）</div><div class="marks">${m.unknown.map((k) => chip(k)).join("")}</div>` : ""}
      ${temps.length ? `<div class="muted" style="margin-top:12px">临时生词（看片查过的词，再看几次不查自动恢复）</div><div class="marks">${temps.map(([k, info]) => chip(k, `<small class="muted"> · 剩${info.rem}次</small>`)).join("")}</div>` : ""}
      ${m.known.length ? `<div class="muted" style="margin-top:12px">我认识（不再注释）</div><div class="marks">${m.known.map((k) => chip(k)).join("")}</div>` : ""}
      <div class="actions">
        ${P.calib ? `<button class="btn" type="button" id="resetCalib">重置在线校准</button>` : ""}
        ${(m.known.length + m.unknown.length + temps.length) ? `<button class="btn" type="button" id="resetMarks">清空全部标记</button>` : ""}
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

  // ----------------------------------------------- 3PL-IRT adaptive test ----
  const GRID_MIN = 3.5, GRID_STEP = 0.02, GRID_N = 426;   // [3.50 .. 12.00]
  const GRID = Array.from({ length: GRID_N }, (_, i) => GRID_MIN + i * GRID_STEP);
  const WORD_MIN = 12, WORD_MAX = 35, WORD_SE_STOP = 0.16;
  const PHRASE_N = 8;

  const sig = (x) => (x >= 0 ? 1 / (1 + Math.exp(-x)) : Math.exp(x) / (1 + Math.exp(x)));
  const p3 = (th, a, b, c) => c + (1 - c) * sig(a * (th - b));
  const info3 = (th, a, b, c) => {
    const p = p3(th, a, b, c);
    return a * a * ((1 - p) / p) * Math.pow((p - c) / (1 - c), 2);
  };

  function initPosterior(mu0, sd0) {
    return GRID.map((g) => -0.5 * Math.pow((g - mu0) / sd0, 2));
  }

  function eap(logpost) {
    let mx = -Infinity;
    for (let i = 0; i < GRID_N; i++) if (logpost[i] > mx) mx = logpost[i];
    let sum = 0, mean = 0;
    const w = new Float64Array(GRID_N);
    for (let i = 0; i < GRID_N; i++) {
      w[i] = Math.exp(logpost[i] - mx);
      sum += w[i];
      mean += w[i] * GRID[i];
    }
    mean /= sum;
    let varSum = 0;
    for (let i = 0; i < GRID_N; i++) varSum += w[i] * Math.pow(GRID[i] - mean, 2);
    return { est: mean, se: Math.sqrt(varSum / sum) };
  }

  function updatePosterior(logpost, a, b, c, correct) {
    for (let i = 0; i < GRID_N; i++) {
      const p = p3(GRID[i], a, b, c);
      logpost[i] += Math.log(Math.max(1e-12, correct ? p : 1 - p));
    }
  }

  function pickNextItem(pool, used, est, c, topK) {
    const scored = [];
    for (let i = 0; i < pool.length; i++) {
      if (used.has(i)) continue;
      const it = pool[i];
      scored.push({ i, inf: info3(est, it.a, it.b, c) });
    }
    scored.sort((x, y) => y.inf - x.inf);
    const k = Math.min(topK, scored.length);
    return scored[Math.floor(Math.random() * k)].i;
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
    const mu0 = (P && P.prior_theta) || 7.8;
    const c = (bank && bank.guessing_c) || 0.10;
    T = {
      stage: "intro",
      c,
      wordLogPost: initPosterior(mu0, 0.80),
      wordUsed: new Set(),
      wordCount: 0,
      wordRight: 0,
      wordEst: mu0,
      wordSe: 0.80,
      phrLogPost: null,
      phrUsed: new Set(),
      phrCount: 0,
      phrRight: 0,
      phrEst: mu0 - 1.0,
      phrSe: 0.90,
      cur: null,         // { item, opts }
      picked: null,
    };
  }

  function nextQuestion() {
    if (T.stage === "words") {
      const st = eap(T.wordLogPost);
      T.wordEst = st.est; T.wordSe = st.se;
      if ((T.wordCount >= WORD_MIN && st.se < WORD_SE_STOP) || T.wordCount >= WORD_MAX) {
        // Transition to the 8-question phrase CAT (prior starts conservatively lower: theta_word - 1.0)
        const offset = bank.phrase_prior_offset != null ? bank.phrase_prior_offset : -1.0;
        const muP = Math.max(5.5, Math.min(10.5, T.wordEst + offset));
        T.phrLogPost = initPosterior(muP, 0.90);
        T.phrEst = muP; T.phrSe = 0.90;
        T.stage = "phrases";
        return nextQuestion();
      }
      const idx = pickNextItem(bank.words, T.wordUsed, st.est, T.c, 5);
      T.wordUsed.add(idx);
      const item = bank.words[idx];
      T.cur = { item, opts: shuffle([item.zh, ...item.distractors]) };
      T.picked = null;
      renderTest();
      return;
    }
    if (T.stage === "phrases") {
      const st = eap(T.phrLogPost);
      T.phrEst = st.est; T.phrSe = st.se;
      if (T.phrCount >= PHRASE_N) return finish();
      const idx = pickNextItem(bank.phrases, T.phrUsed, st.est, T.c, 4);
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
    const correct = choice !== "__skip__" && choice === item.zh;
    if (T.stage === "words") {
      updatePosterior(T.wordLogPost, item.a, item.b, T.c, correct);
      T.wordCount++;
      if (correct) T.wordRight++;
    } else {
      updatePosterior(T.phrLogPost, item.a, item.b, T.c, correct);
      T.phrCount++;
      if (correct) T.phrRight++;
    }
    setTimeout(() => { busy = false; nextQuestion(); }, 130);
  }

  async function finish() {
    T.stage = "saving";
    renderTest();
    try {
      P = await api("/api/profile", {
        test: {
          theta: T.wordEst, se: T.wordSe,
          theta_phr: T.phrEst, se_phr: T.phrSe,
          n_words: T.wordCount, n_phrases: T.phrCount,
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
      box.innerHTML = `
        <p class="sub">约 3 分钟，四选一自适应测试：根据你的答题实时调难易，通常 <b>20–30 道单词题 + 8 道短语题</b> 就能测准。<br>
        遇到不会的直接点<b>「不认识」</b>跳过，不要瞎猜，这样结果最准。支持键盘 <b>1–4</b> 选答案、<b>空格</b>跳过。</p>
        ${P && P.test ? `<p class="muted" style="font-size:13px">上次测试：≈ ${fmt(P.test.est)} 词（${esc(P.test.date)}）。再测一次会覆盖上次的结果。</p>` : ""}
        <div class="actions"><button class="btn primary" type="button" data-act="start">${P && P.test ? "重新测试" : "开始测试"}</button></div>`;
      return;
    }
    if (T.stage === "words" || T.stage === "phrases") {
      const isPhr = T.stage === "phrases";
      const it = T.cur.item;
      const headWord = isPhr ? it.phrase : it.word;
      const badge = isPhr ? (KIND_NAMES[it.kind] || "短语") : (POS_NAMES[it.pos] || it.pos);
      const pct = isPhr
        ? Math.min(100, 75 + (T.phrCount / PHRASE_N) * 25)
        : Math.min(75, Math.max(T.wordCount / 28, Math.max(0, (0.80 - T.wordSe) / (0.80 - WORD_SE_STOP))) * 75);
      const counter = isPhr
        ? `短语第 ${T.phrCount + 1} / ${PHRASE_N} 题`
        : `单词第 ${T.wordCount + 1} 题（精确定位中）`;
      box.innerHTML = `
        <div class="test-head">
          <span><span class="cat-phase">${isPhr ? "第二部分 · 短语" : "第一部分 · 单词"}</span>${counter}</span>
          <span>${Math.round(pct)}%</span>
        </div>
        <div class="progress"><span style="width:${pct.toFixed(1)}%"></span></div>
        <div class="cat-card">
          <div class="cat-word">${esc(headWord)}<span class="cat-pos">${esc(badge)}</span></div>
          <div class="cat-ex">${esc(it.example)}</div>
          <div class="cat-grid">
            ${T.cur.opts.map((o, k) => `
              <button type="button" class="cat-opt${T.picked === o ? " picked" : ""}" data-act="pick" data-o="${esc(o)}">
                <span class="kbd">${k + 1}</span><span>${esc(o)}</span>
              </button>`).join("")}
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
      box.innerHTML = `
        ${T.saveError ? `<p class="msg bad">保存失败：${esc(T.saveError)}</p>` : ""}
        <div class="big">≈ ${fmt(P ? P.level : 0)}<small>词</small></div>
        <p class="muted" style="margin:6px 0 0">共完成 <b>${T.wordCount} 道单词题</b>（答对 ${T.wordRight}）与 <b>${T.phrCount} 道短语题</b>（答对 ${T.phrRight}）。结果已保存，字幕现在起按概率模型实时判定。</p>
        <div class="bands">${bands.map((x) => `<div class="band" title="${Math.round(x * 100)}%"><div class="band-bar" style="height:${Math.max(2, x * 100)}%"></div></div>`).join("")}</div>
        <div class="band-labels">${BAND_LABELS.map((l) => `<span>${l}</span>`).join("")}</div>
        <div class="note">
          每根柱子是你在这个词频段预计认识的比例，越往右越难。<br>
          <b>短语水平：</b>${esc(irt.phrase_tier || "")}<br>
          看视频时系统会自动计入一点听看折扣，并按你在插件里选的档位（精简 55% / 详细 30%）决定是否注释。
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
