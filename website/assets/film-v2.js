(() => {
  const scenes = [
    {
      line: ['– Right. So, what happens when we die? ', '– We drop into ', 'limbo', '.'],
      gloss: '迷失域', translation: '— 好吧，那我们死了会怎样？ — 会掉进迷失域。',
    },
    {
      line: ['Now, up here where I landed, ', 'the water is ', 'alkali', '…'],
      gloss: '碱性的', translation: '在我着陆的地方，水是碱性的……',
    },
    {
      line: ['Well, I have a ', '', 'second sight', ' sometimes that tells me what to do.'],
      gloss: '预感', translation: '有时候，直觉会告诉我该怎么做。',
    },
  ];
  const $ = s => document.querySelector(s);
  const synth = window.speechSynthesis;
  let reading = null;
  let current = 0;
  const speaker = $('#listenCue');
  const translation = $('#cueTranslation');
  const phrase = document.createElement('button');
  phrase.setAttribute('aria-controls', 'cueTranslation');
  function translate(show) {
    translation.hidden = !show;
    phrase.setAttribute('aria-expanded', String(show));
  }
  const rotation = $('#rotateScenes');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  let enabled = !motion.matches;
  let visible = false;
  let timer;
  function schedule() {
    clearTimeout(timer);
    if (enabled && visible && !document.hidden && !reading && translation.hidden &&
        $('#videoModal').hidden && $('#inlineVideo').paused) {
      timer = setTimeout(() => select(current + 1), 6000);
    }
  }
  function setRotation(value) {
    enabled = value;
    rotation.textContent = enabled ? 'Ⅱ' : '▶';
    rotation.title = enabled ? '暂停轮播' : '继续轮播';
    rotation.setAttribute('aria-label', rotation.title);
    schedule();
  }
  rotation.onclick = () => setRotation(!enabled);
  motion.addEventListener('change', () => setRotation(!motion.matches));
  document.addEventListener('visibilitychange', schedule);
  new MutationObserver(schedule).observe($('#videoModal'), { attributes:true, attributeFilter:['hidden'] });
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(([entry]) => {
      visible = entry.intersectionRatio >= 0.4;
      schedule();
    }, {threshold:0.4}).observe($('#hero'));
  } else {
    visible = true;
  }
  phrase.onclick = () => {
    translate(translation.hidden);
    schedule();
  };
  function stop() {
    const active = reading;
    reading = null;
    if (active) synth.cancel();
    speaker.classList.remove('playing');
    speaker.setAttribute('aria-label', '朗读英文台词');
    schedule();
  }
  const intro = $('#inlineVideo');
  intro.addEventListener('play', stop);
  intro.addEventListener('pause', schedule);
  $('#modalVideo').addEventListener('play', stop);
  speaker.hidden = !synth || !window.SpeechSynthesisUtterance;
  speaker.onclick = () => {
    if (reading) return stop();
    if (!intro.paused) intro.pause();
    $('#soundNotice').textContent = '';
    const utterance = new SpeechSynthesisUtterance(scenes[current].line.join('').replaceAll('– ', ''));
    utterance.lang = 'en-US';
    utterance.rate = 0.95;
    utterance.onend = () => { if (reading === utterance) stop(); };
    utterance.onerror = () => {
      if (reading !== utterance) return;
      stop();
      $('#soundNotice').textContent = '英文朗读暂不可用';
    };
    reading = utterance;
    speaker.classList.add('playing');
    speaker.setAttribute('aria-label', '停止朗读');
    schedule();
    synth.speak(utterance);
  };
  function select(index) {
    stop();
    current = (index + scenes.length) % scenes.length;
    const s = scenes[current];
    document.querySelectorAll('.film-still').forEach((img, i) => img.classList.toggle('current', i === current));
    document.querySelectorAll('[data-scene]').forEach(b => b.setAttribute('aria-pressed', Number(b.dataset.scene) === current));
    const title = $('.film-reel [aria-pressed=true] img').alt;
    $('#filmName').textContent = title;
    $('#englishSample').textContent = $('#dualSample').textContent = s.line.join('');
    $('#dualChinese').textContent = s.translation;
    $('#keyPhrase').textContent = s.line[2];
    renderHint();
    $('.film-count b').textContent = '0' + (current + 1);
    $('.film-count i').style.setProperty('--progress', ((current + 1) * 100 / scenes.length) + '%');
    $('#soundNotice').textContent = '';
    phrase.textContent = s.line[2];
    phrase.dataset.gloss = s.gloss;
    phrase.setAttribute('aria-label', s.line[2] + '，' + s.gloss + '，切换整句翻译');
    phrase.title = '点击查看整句翻译';
    const br = document.createElement('br');
    const [start, lead, , end] = s.line;
    if (lead) $('#cue').replaceChildren(start, br, lead, phrase, end);
    else $('#cue').replaceChildren(start, phrase, br, end.trimStart());
    translation.textContent = s.translation;
    translate(false);
    schedule();
  }
  const learned = new Set();
  const mark = $('#markLearned');
  function renderHint() {
    const known = learned.has(current);
    const { line, gloss } = scenes[current];
    const phrase = document.createElement('span');
    phrase.textContent = line[2];
    if (!known) {
      const help = document.createElement('span');
      help.lang = 'zh-CN';
      help.textContent = gloss;
      phrase.append(help);
      phrase.className = 'hinted';
    }
    $('#smartSample').replaceChildren(line[0] + line[1], phrase, line[3]);
    mark.textContent = known ? '↶ 恢复提示' : '✓ 我认识';
    mark.setAttribute('aria-pressed', String(known));
    $('#markStatus').textContent = line[2] + (known ? ' 已隐藏中文提示' : ' 提示为' + gloss);
  }
  mark.onclick = () => {
    if (learned.has(current)) learned.delete(current);
    else learned.add(current);
    renderHint();
  };
  document.querySelectorAll('[data-scene]').forEach(b => b.onclick = () => select(Number(b.dataset.scene)));
  document.querySelectorAll('.film-prev').forEach(b => b.onclick = () => select(current - 1));
  document.querySelectorAll('.film-next').forEach(b => b.onclick = () => select(current + 1));
  setRotation(enabled);
  select(0);
})();
