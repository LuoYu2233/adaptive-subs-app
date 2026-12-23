(() => {
  const scenes = [
    {
      audio: 'orbit', line: ['We’re ', 'running out of', ' oxygen.'],
      gloss: '快用完', translation: '我们的氧气快用完了。',
    },
    {
      audio: 'rooftop', line: ['I didn’t expect to ', 'run into', ' you here.'],
      gloss: '偶遇', translation: '没想到会在这儿碰到你。',
    },
    {
      audio: 'rain', line: ['Something doesn’t ', 'add up', ' about her story.'],
      gloss: '说得通', translation: '她的说法有些地方不对劲。',
    },
  ];
  const $ = s => document.querySelector(s);
  const audio = new Audio();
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
    if (enabled && visible && !document.hidden && audio.paused && translation.hidden &&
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
    audio.pause();
    speaker.classList.remove('playing');
    speaker.setAttribute('aria-label', '播放英文台词');
  }
  audio.onended = stop;
  audio.onplay = audio.onpause = schedule;
  const intro = $('#inlineVideo');
  intro.addEventListener('play', stop);
  intro.addEventListener('pause', schedule);
  $('#modalVideo').addEventListener('play', stop);
  speaker.onclick = async () => {
    if (!audio.paused) return stop();
    if (!intro.paused) intro.pause();
    audio.currentTime = 0;
    speaker.classList.add('playing');
    speaker.setAttribute('aria-label', '停止播放');
    try { await audio.play(); }
    catch (error) {
      if (error.name !== 'AbortError') {
        stop();
        $('#soundNotice').textContent = '音频暂时无法播放';
      }
    }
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
    $('#keyPhrase').textContent = s.line[1];
    renderHint();
    $('.film-count b').textContent = '0' + (current + 1);
    $('.film-count i').style.setProperty('--progress', ((current + 1) * 100 / scenes.length) + '%');
    $('#soundNotice').textContent = '';
    audio.src = 'assets/' + s.audio + '.wav';
    phrase.textContent = s.line[1];
    phrase.dataset.gloss = s.gloss;
    phrase.setAttribute('aria-label', s.line[1] + '，' + s.gloss + '，切换整句翻译');
    phrase.title = '点击查看整句翻译';
    $('#cue').replaceChildren(s.line[0], phrase, s.line[2]);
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
    phrase.textContent = line[1];
    if (!known) {
      const help = document.createElement('span');
      help.lang = 'zh-CN';
      help.textContent = gloss;
      phrase.append(help);
      phrase.className = 'hinted';
    }
    $('#smartSample').replaceChildren(line[0], phrase, line[2]);
    mark.textContent = known ? '↶ 恢复提示' : '✓ 我认识';
    mark.setAttribute('aria-pressed', String(known));
    $('#markStatus').textContent = line[1] + (known ? ' 已隐藏中文提示' : ' 提示为' + gloss);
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
