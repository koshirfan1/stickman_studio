'use strict';
/* Studio shell: state, the stage rail, the top bar, the home screen and the one-click "make it all" flow.
   Each step screen lives in steps.js and registers itself on ST (ST.script, ST.scenes, ...). */

const STEPS = [
  { id: 'brief', label: 'Brief' },
  { id: 'script', label: 'Script' },
  { id: 'scenes', label: 'Scenes' },
  { id: 'assets', label: 'Assets' },
  { id: 'audio', label: 'Audio' },
  { id: 'preview', label: 'Preview' },
  { id: 'export', label: 'Export' },
];

const S = {
  vocab: null, opts: null, cfg: null, voices: [], eleven: [],
  projects: [], pid: null, p: null, step: 'script', shot: null,
  thumbs: {}, thumbsKey: '', projAssets: null, library: null,
  mode: localStorage.getItem('studio.mode') || 'step',
  leave: null,           // set by a screen that has unsaved edits: awaited before the screen changes
};
const ST = {};            // step screens, filled by steps.js

/* ---------------------------------------------------------------- render settings (remembered between sessions) */
const SIZES = [
  { id: '720x1280', label: 'Shorts / Reels, 720 x 1280', size: [720, 1280] },
  { id: '1080x1920', label: 'Shorts / Reels, full HD 1080 x 1920', size: [1080, 1920] },
  { id: '1280x720', label: 'Landscape, 1280 x 720', size: [1280, 720] },
  { id: '1080x1080', label: 'Square, 1080 x 1080', size: [1080, 1080] },
];

function defaultVoice(language) {
  const l = String(language || '');
  if (l.includes('Urdu')) return 'ur-PK-AsadNeural';
  if (l.includes('Hindi')) return 'hi-IN-MadhurNeural';
  return 'en-GB-RyanNeural';
}

function renderSettings() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('studio.render') || '{}'); } catch { /* start fresh */ }
  const lang = S.p && S.p.brief ? S.p.brief.language : '';
  const defaultEleven = S.cfg && S.cfg.has_eleven_api_key
  ? (S.cfg.eleven_voice_id ? `eleven:${S.cfg.eleven_voice_id}` : 'eleven:auto')
  : defaultVoice(lang);
  const voice = saved.voice_manual ? saved.voice : (S.cfg && S.cfg.has_eleven_api_key ? defaultEleven : (saved.voice || defaultVoice(lang)));
  return { size: '720x1280', fps: 30, look: 'storybook', captions: true, cap_scale: 1,
  music: '', music_vol: 0.15, ...saved, voice, speaker_voices: saved.speaker_voices || {} };
}
function saveRenderSettings(patch) {
  localStorage.setItem('studio.render', JSON.stringify({ ...renderSettings(), ...patch }));
}

/* ---------------------------------------------------------------- small facts about the current state */
const aiReady = () => {
  const c = S.cfg || {};
  if (c.provider === 'gemini') return c.has_gemini_api_key || c.has_groq_api_key;
  return c.provider === 'ollama' || (c.provider === 'groq' ? c.has_groq_api_key : c.has_api_key);
};
const castName = (id) => (S.vocab.cast.find((c) => c.id === id) || { name: titleCase(id) }).name;
const stepState = (name) => (S.p && S.p.steps[name] ? S.p.steps[name].status : 'todo');
const reviewIssues = () => (S.p && S.p.review ? S.p.review.issues : []);

function railState(id) {
  const p = S.p;
  if (!p) return { cls: 'todo', note: '' };
  const lines = p.script ? p.script.lines.length : 0;
  const shots = p.shots ? p.shots.shots.length : 0;
  if (id === 'brief') {
    const lang = String(p.brief.language || '').split(' (')[0];
    return { cls: 'done', note: `${lang}, ${p.brief.minutes} min` };
  }
  if (id === 'script') {
    const s = stepState('script');
    if (s === 'todo') return { cls: 'todo', note: 'Not written yet' };
    return s === 'stale' ? { cls: 'stale', note: 'Brief changed' } : { cls: 'done', note: plural(lines, 'line') };
  }
  if (id === 'scenes') {
    const s = stepState('shots');
    if (s === 'todo') return { cls: 'todo', note: lines ? 'Not planned yet' : '' };
    if (s === 'stale') return { cls: 'stale', note: 'Script changed' };
    const errors = reviewIssues().filter((i) => i.level === 'error').length;
    return errors ? { cls: 'warn', note: `${errors} to fix` } : { cls: 'done', note: plural(shots, 'shot') };
  }
  if (id === 'assets') {
    if (!shots) return { cls: 'todo', note: '' };
    const a = S.projAssets;
    if (!a) return { cls: 'todo', note: '' };
    return a.planned ? { cls: 'stale', note: `${a.planned} not drawn yet` } : { cls: 'done', note: 'All ready' };
  }
  if (id === 'audio') {
    if (!shots) return { cls: 'todo', note: '' };
    const v = renderSettings().voice;
    return { cls: 'done', note: v === 'silent' ? 'No voice' : (S.voices.find((x) => x.id === v) || { name: v }).name.split(' - ')[0] };
  }
  if (id === 'preview') {
    if (!p.render || !p.render.exists) return { cls: 'todo', note: shots ? 'Not rendered' : '' };
    return p.render.stale ? { cls: 'stale', note: 'Out of date' } : { cls: 'done', note: 'Up to date' };
  }
  if (id === 'export') return { cls: p.render && p.render.exists && !p.render.stale ? 'done' : 'todo', note: p.script && p.script.title ? p.script.title : '' };
  return { cls: 'todo', note: '' };
}

/* ---------------------------------------------------------------- chrome */
function renderRail() {
  const rail = $('#rail');
  rail.replaceChildren();
  rail.hidden = !S.p;
  document.body.classList.toggle('no-project', !S.p);
  if (!S.p) return;
  const list = h('ol', { class: 'rail-list' });
  for (const st of STEPS) {
    const rs = railState(st.id);
    const current = S.step === st.id;
    list.append(h('li', {},
      h('button', { type: 'button', class: `rail-item ${rs.cls}${current ? ' current' : ''}`, 'aria-current': current ? 'step' : null, onclick: () => go(st.id) },
        h('span', { class: 'mark', 'aria-hidden': 'true' }, rs.cls === 'done' ? icon('check') : rs.cls === 'warn' || rs.cls === 'stale' ? '!' : ''),
        h('span', { class: 'rail-text' }, h('span', { class: 'rail-label' }, st.label), rs.note ? h('span', { class: 'rail-note' }, rs.note) : null),
        h('span', { class: 'sr-only' }, ` (${rs.cls === 'done' ? 'done' : rs.cls === 'todo' ? 'to do' : rs.cls === 'stale' ? 'needs update' : 'needs attention'})`))));
  }
  rail.append(list);
}

function renderTopbar() {
  const crumb = $('#crumb');
  crumb.replaceChildren();
  if (S.p) {
    crumb.append(
      h('button', { type: 'button', class: 'crumb-link', onclick: goHome }, 'All videos'),
      h('span', { class: 'crumb-sep', 'aria-hidden': 'true' }, '/'),
      h('span', { class: 'crumb-title' }, (S.p.script && S.p.script.title) || (S.p.script && S.p.script.lines.length ? S.p.script.lines[0].text.slice(0, 50) : (S.p.brief.topic || '').slice(0, 50)) || S.p.id.replace(/[_-]+/g, ' ')));
  }
  $$('#mode .seg-btn').forEach((b) => { b.setAttribute('aria-pressed', String(b.dataset.mode === S.mode)); });
}

function setProject(p) {
  S.p = p;
  S.pid = p ? p.id : null;
  if (p) localStorage.setItem('studio.last', p.id);
  renderRail();
  renderTopbar();
}

function renderWork() {
  const root = $('#work');
  root.replaceChildren();
  root.scrollTop = 0;
  (S.pid ? ST[S.step] : ST.home)(root);
}

async function go(step) {
  if (S.leave) { const f = S.leave; S.leave = null; await f(); }
  S.step = step;
  renderRail();
  renderWork();
}

async function goHome() {
  if (S.leave) { const f = S.leave; S.leave = null; await f(); }
  setProject(null);
  localStorage.removeItem('studio.last');
  renderWork();
}

async function refreshProject() {
  setProject(await call(`/v2/projects/${S.pid}`));
  refreshAssets();
}

async function refreshAssets() {
  if (!S.pid) return;
  try { S.projAssets = await call(`/v2/projects/${S.pid}/assets`); } catch { S.projAssets = null; }
  renderRail();
}

async function openProject(id, step) {
  const p = await call(`/v2/projects/${id}`);
  S.thumbs = {}; S.thumbsKey = ''; S.shot = null; S.projAssets = null;
  S.mode = (p.brief && p.brief.mode) || S.mode;
  setProject(p);
  S.step = step || firstOpenStep(p);
  renderRail();
  renderWork();
  refreshAssets();
}

function firstOpenStep(p) {
  if (p.steps.script.status !== 'done') return 'script';
  if (p.steps.shots.status !== 'done') return 'scenes';
  if (!p.render || !p.render.exists || p.render.stale) return 'preview';
  return 'export';
}

/* ---------------------------------------------------------------- running steps and renders */
async function runStep(step, force = false) {
  const res = await call(`/v2/projects/${S.pid}/run`, 'POST', { step, force });
  setProject(res.project);
  S.thumbs = {}; S.thumbsKey = '';
  refreshAssets();
  return res;
}

async function startRender(force = false) {
  const r = renderSettings();
  const size = (SIZES.find((x) => x.id === r.size) || SIZES[0]).size;
  let voice = r.voice;
  // 'eleven:auto' is sent as it is: the server gives every character its own voice (male / female / storyteller).
  const body = { voice, size, fps: r.fps, look: r.look, captions: r.captions, cap_scale: r.cap_scale, music_vol: r.music_vol,
    speaker_voices: r.speaker_voices || {}, force };
  if (r.music) body.music = r.music;
  return (await call(`/v2/projects/${S.pid}/render`, 'POST', body)).job_id;
}

async function pollJob(id, onTick) {
  for (;;) {
    const j = await call(`/status/${id}`);
    if (onTick) onTick(j);
    if (j.status !== 'processing') {
      if (j.status === 'failed') throw new Error(j.error || 'The render failed.');
      return j;
    }
    await sleep(450);
  }
}

/* One click: script, scenes, render. Used by "Make video" in Auto mode. */
async function autoMake() {
  // With ElevenLabs voices the shots are designed against the exact line times (voices first); otherwise the older planner is used.
  const director = !!(S.cfg && S.cfg.has_eleven_api_key) && String(renderSettings().voice).startsWith('eleven:');
  const rows = [['script', 'Write the script'], ['scenes', director ? 'Make the voices and design every shot' : 'Plan the scenes'], ['render', 'Render the video']];
  const state = {};
  const list = h('ul', { class: 'auto-list' });
  const bar = h('div', { class: 'progress' }, h('span', { style: { width: '0%' } }));
  const note = h('p', { class: 'muted small' }, '');
  const close = h('button', { class: 'btn primary', type: 'button', hidden: true }, 'Close');
  const dlg = h('dialog', { class: 'modal wide' }, h('h2', {}, 'Making your video'), list, bar, note, h('div', { class: 'modal-actions' }, close));
  const paint = () => {
    list.replaceChildren(...rows.map(([id, label]) => h('li', { class: `auto-row ${state[id] || 'wait'}` },
      h('span', { class: 'mark', 'aria-hidden': 'true' }, state[id] === 'done' ? icon('check') : state[id] === 'fail' ? '!' : ''), label)));
  };
  close.onclick = () => dlg.close();
  dlg.addEventListener('close', () => dlg.remove());
  dlg.addEventListener('cancel', (e) => { if (close.hidden) e.preventDefault(); });
  document.body.append(dlg);
  dlg.showModal();
  let at = 'script';
  const set = (id, v) => { state[id] = v; at = id; paint(); };
  try {
    paint();
    set('script', 'run');
    if (stepState('script') !== 'done') await runStep('script');
    set('script', 'done');
    set('scenes', 'run');
    if (director) {
      await runDesign(renderSettings().voice, (j) => { bar.firstChild.style.width = `${j.progress}%`; note.textContent = j.message || ''; });
      bar.firstChild.style.width = '0%';
    } else if (stepState('shots') !== 'done') await runStep('shots');
    set('scenes', 'done');
    set('render', 'run');
    const job = await startRender();
    await pollJob(job, (j) => { bar.firstChild.style.width = `${j.progress}%`; note.textContent = j.message || ''; });
    set('render', 'done');
    await refreshProject();
    dlg.close();
    S.step = 'preview';
    renderRail();
    renderWork();
  } catch (e) {
    set(at, 'fail');
    note.textContent = typeof jobProblem === 'function' ? jobProblem(e) : e.message;
    note.classList.add('error-text');
    close.hidden = false;
    await refreshProject().catch(() => {});
    renderWork();
  }
}

/* ---------------------------------------------------------------- home */
function deriveName(text) {
  const t = String(text || '').trim().replace(/^\w+:\s*/, '').split(/\s+/).slice(0, 6).join(' ');
  return t.slice(0, 40) || 'New video';
}

ST.home = function home(root) {
  let source = 'script';
  const text = h('textarea', { class: 'textarea big', rows: 9, dir: 'auto', 'aria-label': 'Script or idea' });
  const hint = h('p', { class: 'muted small' });
  const lang = select(S.opts.languages.map((l) => [l, l]), S.opts.languages.find((l) => l.startsWith('Roman Urdu')) || S.opts.languages[0]);
  const style = select(S.opts.styles.map((x) => [x, x]), 'Storytelling');
  const minutes = select([[0.5, '30 seconds'], [1, '1 minute'], [2, '2 minutes'], [3, '3 minutes'], [5, '5 minutes']], 1);
  const aiBits = h('div', { class: 'row gap' }, h('label', { class: 'field' }, h('span', {}, 'Style'), style), h('label', { class: 'field' }, h('span', {}, 'Length'), minutes));
  const start = h('button', { class: 'btn primary lg', type: 'button' }, S.mode === 'auto' ? 'Make video' : 'Start project');

  const setSource = (s) => {
    source = s;
    $$('.seg-btn', seg).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.src === s)));
    text.placeholder = s === 'script'
      ? 'Chacha: Assalam o alaikum! Aaj hum bazaar jayenge.\nGulu: Kya hum aam bhi layenge?'
      : 'Why do cats purr? Or in Roman Urdu: bazaar mein ek ajeeb din...';
    hint.textContent = s === 'script'
      ? 'One line per speaker turn. Start a line with a character name and a colon to choose who talks. Without a name, Chacha narrates.'
      : (aiReady() ? 'The AI writes the script and picks the scenes. You can change everything afterwards.' : 'Writing a script needs an AI key. Add one in Settings, or paste your own script instead.');
    aiBits.hidden = s === 'script';
  };
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Where does the script come from?' },
    h('button', { class: 'seg-btn', type: 'button', 'data-src': 'script', onclick: () => setSource('script') }, 'I have a script'),
    h('button', { class: 'seg-btn', type: 'button', 'data-src': 'topic', onclick: () => setSource('topic') }, 'Write it for me'));

  start.onclick = () => busy(start, 'Creating...', async () => {
    // Arabic-script text is Urdu: don't leave the language on Roman Urdu
    const urduScript = S.opts.languages.find((l) => /^Urdu/.test(l));
    const language = /[\u0600-\u06FF]/.test(text.value) && /Roman/.test(lang.value) && urduScript ? urduScript : lang.value;
    const body = { name: deriveName(text.value), language, style: style.value, minutes: Number(minutes.value), mode: S.mode };
    if (!text.value.trim()) throw new Error(source === 'script' ? 'Paste your script first.' : 'Describe the video first.');
    body[source] = text.value;
    if (source === 'script') { body.style = 'Storytelling'; body.minutes = Math.max(0.5, Math.min(30, Math.round(words(text.value) / 150 * 10) / 10 || 0.5)); }
    const p = await call('/v2/projects', 'POST', body);
    S.thumbs = {}; S.thumbsKey = ''; S.shot = null; S.projAssets = null;
    setProject(p);
    S.step = 'script';
    renderRail(); renderWork();
    refreshAssets();
    if (S.mode === 'auto') autoMake();
  });

  const recent = h('div', { class: 'recent' }, h('p', { class: 'muted' }, 'Loading...'));
  root.append(h('div', { class: 'page home' },
    h('section', { class: 'home-start' },
      h('h1', {}, 'Make a video from a script'),
      h('p', { class: 'lede' }, 'Paste your lines or describe an idea. Studio splits it into scenes, draws them and renders the video, and you can step in at every stage.'),
      seg, text, hint,
      h('div', { class: 'row gap end' }, h('label', { class: 'field' }, h('span', {}, 'Language'), lang), aiBits),
      h('div', { class: 'row' }, start)),
    h('section', { class: 'home-recent' }, h('h2', {}, 'Your videos'), recent)));
  setSource('script');

  call('/v2/projects').then(({ projects }) => {
    S.projects = projects;
    recent.replaceChildren();
    if (!projects.length) { recent.append(h('p', { class: 'muted' }, 'Nothing here yet. Your first video will show up in this list.')); return; }
    for (const pr of projects) {
      recent.append(h('div', { class: 'recent-row' },
        h('button', { type: 'button', class: 'recent-open', onclick: () => busy(null, '', () => openProject(pr.id)) },
          h('span', { class: 'recent-title' }, pr.title),
          h('span', { class: 'recent-meta' }, `${plural(pr.lines, 'line')}, ${plural(pr.shots, 'shot')}${pr.has_video ? ', video ready' : ''}, ${ago(pr.updated)}`)),
        h('button', { type: 'button', class: 'icon-btn', title: 'Delete video', 'aria-label': `Delete ${pr.title}`, onclick: async () => {
          if (!await ask({ title: `Delete "${pr.title}"?`, body: 'The script, scenes and rendered video in this project folder are removed. This cannot be undone.', confirm: 'Delete', danger: true })) return;
          await busy(null, '', async () => { await call(`/v2/projects/${pr.id}`, 'DELETE', {}); if (localStorage.getItem('studio.last') === pr.id) localStorage.removeItem('studio.last'); renderWork(); });
        } }, icon('trash'))));
    }
  }).catch((e) => { recent.replaceChildren(h('p', { class: 'error-text' }, e.message)); });
};

/* ---------------------------------------------------------------- start up */
async function setMode(mode) {
  S.mode = mode;
  localStorage.setItem('studio.mode', mode);
  renderTopbar();
  if (S.pid) { try { await call(`/v2/projects/${S.pid}/brief`, 'PUT', { mode }); } catch { /* the choice still applies on screen */ } }
  if (!S.pid) renderWork();
}

async function init() {
  $$('#mode .seg-btn').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
  $('#btn-settings').addEventListener('click', () => ST.openSettings());
  $('#btn-voices').addEventListener('click', () => ST.openVoices());
  if (!window.api) {
    $('#work').append(h('div', { class: 'page' }, h('h1', {}, 'Open this in the desktop app'), h('p', { class: 'lede' }, 'Studio needs the Stickman Studio desktop app to reach its local engine.')));
    return;
  }
  const dot = $('#status-dot'), txt = $('#status-text');
  let ok = false;
  for (let i = 0; i < 120 && !ok; i++) {
    try { ok = (await window.api.health()).status === 200; } catch { /* the engine is still starting */ }
    if (!ok) await sleep(500);
  }
  if (!ok) { txt.textContent = 'Engine not responding'; dot.className = 'dot bad'; return; }
  dot.className = 'dot ok';
  txt.textContent = 'Engine ready';
  try {
    [S.vocab, S.opts, S.cfg, { voices: S.voices }] = await Promise.all([call('/v2/vocab'), call('/options'), call('/config'), call('/voices')]);
  } catch (e) { toast(e.message, 'error'); return; }
  renderTopbar();
  const last = localStorage.getItem('studio.last');
  if (last) { try { await openProject(last); return; } catch { localStorage.removeItem('studio.last'); } }
  renderRail();
  renderWork();
}
document.addEventListener('DOMContentLoaded', () => { init(); });
