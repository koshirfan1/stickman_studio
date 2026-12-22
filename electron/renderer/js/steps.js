'use strict';
/* The seven step screens. Each one is a function(root) that builds its DOM; they read and write S (core.js). */

/* ---------------------------------------------------------------- shared pieces */
function pageHead(title, lede, ...actions) {
  return h('header', { class: 'page-head' },
    h('div', {}, h('h1', {}, title), lede ? h('p', { class: 'lede' }, lede) : null),
    h('div', { class: 'head-actions' }, actions));
}

function emptyState(title, body, ...actions) {
  return h('div', { class: 'empty' }, h('h2', {}, title), h('p', {}, body), h('div', { class: 'row gap' }, actions));
}

const plannedTag = () => h('span', { class: 'soon', title: 'Saved in the plan. The video will show this once artwork for it exists.' }, 'planned');

function field(label, control, { planned = false, hint = '', group = false } = {}) {
  return h(group ? 'div' : 'label', { class: 'field', role: group ? 'group' : null, 'aria-label': group ? label : null },
    h('span', { class: 'field-label' }, label, planned ? plannedTag() : null), control, hint ? h('span', { class: 'hint' }, hint) : null);
}

/* "Saved / Saving..." indicator */
function saveBadge() {
  const el = h('span', { class: 'save-badge', role: 'status' }, '');
  el.set = (state) => {
    el.dataset.state = state;
    el.textContent = { idle: '', dirty: 'Unsaved changes', saving: 'Saving...', saved: 'All changes saved', error: 'Could not save' }[state] || '';
  };
  return el;
}

function chipGroup(options, value, onPick, { multi = false, locked = [] } = {}) {
  const wrap = h('div', { class: 'chips' });
  const paint = (val) => {
    wrap.replaceChildren(...options.map((o) => {
      const [id, label, extra] = o;
      const on = multi ? val.includes(id) : val === id;
      return h('button', { type: 'button', class: `chip${extra && extra.dashed ? ' dashed' : ''}`, 'aria-pressed': String(on), disabled: locked.includes(id),
        title: (extra && extra.title) || null, onclick: () => {
          if (multi) { const next = on ? val.filter((x) => x !== id) : [...val, id]; if (onPick(next) !== false) { val = next; paint(val); } }
          else { val = id; onPick(id); paint(val); }
        } }, label);
    }));
  };
  paint(value);
  return wrap;
}

async function putScript(lines, meta) {
  const res = await call(`/v2/projects/${S.pid}/script`, 'PUT', { lines, ...meta });
  setProject(res);
  S.thumbsKey = '';
  refreshAssets();
  return res;
}

/* ---------------------------------------------------------------- 1. Brief */
ST.brief = function brief(root) {
  const b = S.p.brief;
  const topic = h('textarea', { class: 'textarea', rows: 3, dir: 'auto', value: b.topic || '' });
  const own = h('textarea', { class: 'textarea', rows: 7, dir: 'auto', value: b.script || '', placeholder: 'Optional. When this is filled, the AI does not write the script.' });
  const lang = select(S.opts.languages.map((l) => [l, l]), b.language);
  const comedyOn = String(b.style || '').trim().toLowerCase() === 'comedy';
  const style = select(S.opts.styles.map((x) => [x, x]), comedyOn ? 'Storytelling' : b.style, { disabled: comedyOn });   // switching Comedy off goes back to a normal style
  const comedy = h('input', { type: 'checkbox', id: 'brief-comedy', checked: comedyOn });
  comedy.onchange = () => { style.disabled = comedy.checked; };
  const faces = h('input', { type: 'checkbox', id: 'brief-faces', checked: b.faces === 'expressive' });
  const setLock = h('input', { type: 'checkbox', id: 'brief-setlock', checked: b.set_lock === true });
  const mins = h('input', { class: 'input', type: 'number', min: 0.5, max: 30, step: 0.5, value: b.minutes });
  const notes = h('textarea', { class: 'textarea', rows: 2, dir: 'auto', value: b.notes || '', placeholder: 'For example: keep it funny, end with a question.' });
  const save = h('button', { class: 'btn primary', type: 'button' }, 'Save brief');
  save.onclick = () => busy(save, 'Saving...', async () => {
    const was = stepState('script');
    const p = await call(`/v2/projects/${S.pid}/brief`, 'PUT', { topic: topic.value, script: own.value, language: lang.value, style: comedy.checked ? 'comedy' : style.value, minutes: Number(mins.value), notes: notes.value, faces: faces.checked ? 'expressive' : 'natural', set_lock: setLock.checked });
    setProject(p);
    toast(p.steps.script.status === 'stale' && was !== 'stale' ? 'Brief saved. The script no longer matches it.' : 'Brief saved.');
  });
  const make = S.mode === 'auto' ? h('button', { class: 'btn quiet', type: 'button', onclick: () => autoMake() }, 'Make video') : null;
  root.append(h('div', { class: 'page narrow' },
    pageHead('Brief', 'What the video is about. Changing it marks the script as out of date; nothing is rewritten until you ask.', make, save),
    field('Topic or idea', topic),
    field('Your own script', own, { hint: 'Start a line with a character name and a colon to choose the speaker.' }),
    h('div', { class: 'row gap' }, field('Language', lang), field('Style', style), field('Length, minutes', mins)),
    h('div', { class: 'field' }, h('label', { class: 'check', for: 'brief-comedy' }, comedy, ' Comedy mode'),
      h('span', { class: 'hint' }, 'The script is written as a short comedy (a hook, jokes that build, an end on the last punchline) and the director may add sound effects, zooms, shakes, pop-up words and signs. Your own script is never changed.')),
    h('div', { class: 'field' }, h('label', { class: 'check', for: 'brief-faces' }, faces, ' Expressive faces'),
      h('span', { class: 'hint' }, 'The mood of each shot shows on the face of Chacha, Gulu and Khala (eyes, brows and mouth), and the director may change a face or the hands on a beat, add a close-up and use light such as a TV glow. The other characters are still pictures: they keep their face.')),
    h('div', { class: 'field' }, h('label', { class: 'check', for: 'brief-setlock' }, setLock, ' Keep the furniture the same'),
      h('span', { class: 'hint' }, 'The furniture and objects of a room stay in every shot that follows in the same place, until the location changes. Signs and moving objects belong to their own shot only. Off: each shot shows only the props the director gave it.')),
    field('Extra instructions', notes)));
};

/* ---------------------------------------------------------------- 2. Script */
ST.script = function script(root) {
  const p = S.p;
  if (!p.script) {
    const write = h('button', { class: 'btn primary', type: 'button', disabled: !aiReady() }, 'Write script with AI');
    write.onclick = () => busy(write, 'Writing...', async () => { await runStep('script'); renderWork(); });
    root.append(h('div', { class: 'page narrow' }, pageHead('Script'),
      emptyState('The script is not written yet', aiReady()
        ? `The AI will write about ${Math.round(p.brief.minutes * 150)} words from your topic: "${(p.brief.topic || '').slice(0, 90)}".`
        : 'Writing a script needs an AI key. Add one in Settings, or put your own script in the Brief.',
      write, h('button', { class: 'btn quiet', type: 'button', onclick: () => (aiReady() ? go('brief') : ST.openSettings()) }, aiReady() ? 'Edit the brief' : 'Open settings'))));
    return;
  }
  let rows = p.script.lines.map((l) => ({ prev_id: l.id, text: l.text, speaker: l.speaker }));
  const meta = { title: p.script.title || '', subtitle: p.script.subtitle || '' };
  const badge = saveBadge();
  const list = h('div', { class: 'lines' });
  const foot = h('p', { class: 'muted small' });
  let inflight = Promise.resolve();

  const doSave = () => {
    inflight = inflight.then(async () => {
      const kept = rows.filter((r) => r.text.trim());
      if (!kept.length) { badge.set('error'); toast('A script needs at least one line.', 'error'); return; }
      badge.set('saving');
      try {
        const res = await putScript(kept.map((r) => ({ text: r.text, speaker: r.speaker, prev_id: r.prev_id })), meta);
        kept.forEach((r, i) => { r.prev_id = res.script.lines[i] ? res.script.lines[i].id : null; });
        badge.set(save.pending() ? 'dirty' : 'saved');
      } catch (e) { badge.set('error'); toast(e.message, 'error'); }
    });
    return inflight;
  };
  const save = debounce(doSave, 800);
  const touch = () => { badge.set('dirty'); save(); paintFoot(); };
  S.leave = async () => { if (save.pending()) { save.cancel(); await doSave(); } else await inflight; };

  const paintFoot = () => {
    const w = rows.reduce((n, r) => n + words(r.text), 0);
    foot.textContent = `${plural(rows.filter((r) => r.text.trim()).length, 'line')}, about ${Math.max(1, Math.round(w / 2.5))} seconds spoken.`;
  };
  const autosize = (ta) => { ta.style.height = 'auto'; ta.style.height = `${ta.scrollHeight}px`; };

  const paintLines = (focusAt) => {
    list.replaceChildren(...rows.map((r, i) => {
      const ta = h('textarea', { class: 'line-text', rows: 1, dir: 'auto', value: r.text, 'aria-label': `Line ${i + 1}`, spellcheck: 'false' });
      ta.addEventListener('input', () => { r.text = ta.value; autosize(ta); touch(); });
      ta.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
          e.preventDefault();
          rows.splice(i + 1, 0, { prev_id: null, text: '', speaker: r.speaker });
          paintLines(i + 1); touch();
        } else if (e.key === 'Backspace' && !ta.value && rows.length > 1) {
          e.preventDefault();
          rows.splice(i, 1); paintLines(Math.max(0, i - 1)); touch();
        }
      });
      const who = select(S.vocab.cast.map((c) => [c.id, c.name]), r.speaker, { class: `select speaker sp-${r.speaker}`, 'aria-label': `Speaker of line ${i + 1}` });
      who.addEventListener('change', () => { r.speaker = who.value; who.className = `select speaker sp-${r.speaker}`; touch(); });
      const move = (d) => { const j = i + d; if (j < 0 || j >= rows.length) return; [rows[i], rows[j]] = [rows[j], rows[i]]; paintLines(j); touch(); };
      return h('div', { class: 'line' },
        who, ta,
        h('div', { class: 'line-actions' },
          h('button', { class: 'icon-btn', type: 'button', title: 'Move up', 'aria-label': `Move line ${i + 1} up`, disabled: i === 0, onclick: () => move(-1) }, icon('up')),
          h('button', { class: 'icon-btn', type: 'button', title: 'Move down', 'aria-label': `Move line ${i + 1} down`, disabled: i === rows.length - 1, onclick: () => move(1) }, icon('down')),
          h('button', { class: 'icon-btn', type: 'button', title: 'Delete line', 'aria-label': `Delete line ${i + 1}`, disabled: rows.length === 1,
            onclick: () => { rows.splice(i, 1); paintLines(Math.max(0, i - 1)); touch(); } }, icon('trash'))));
    }));
    $$('.line-text', list).forEach(autosize);
    if (focusAt != null) { const t = $$('.line-text', list)[focusAt]; if (t) { t.focus(); t.setSelectionRange(t.value.length, t.value.length); } }
  };

  const title = h('input', { class: 'input', value: meta.title, maxLength: 80, 'aria-label': 'Video title', placeholder: 'Optional, shown at the top of the video' });
  const sub = h('input', { class: 'input', value: meta.subtitle, maxLength: 120, 'aria-label': 'Subtitle', placeholder: 'Optional' });
  title.addEventListener('input', () => { meta.title = title.value; touch(); });
  sub.addEventListener('input', () => { meta.subtitle = sub.value; touch(); });

  const again = h('button', { class: 'btn quiet', type: 'button', disabled: !(p.brief.topic && aiReady()) }, 'Write again with AI');
  again.onclick = async () => {
    if (!await ask({ title: 'Write the script again?', body: 'The AI writes a new script from the brief. Your edits to these lines are replaced, and the scenes will be planned again.', confirm: 'Write again', danger: true })) return;
    await busy(again, 'Writing...', async () => { save.cancel(); await runStep('script', true); await runStep('shots', true); renderWork(); });
  };
  const add = h('button', { class: 'btn quiet', type: 'button', onclick: () => { rows.push({ prev_id: null, text: '', speaker: rows.length ? rows[rows.length - 1].speaker : S.vocab.default_speaker }); paintLines(rows.length - 1); touch(); } }, h('span', { class: 'btn-ico' }, icon('plus')), 'Add line');
  const next = h('button', { class: 'btn primary', type: 'button', onclick: () => go('scenes') }, 'Continue to scenes');

  root.append(h('div', { class: 'page script-page' },
    pageHead('Script', 'Each line is one spoken sentence or two. Press Enter for a new line. Everything saves as you type.', badge, again, next),
    stepState('script') === 'stale' ? h('p', { class: 'notice' }, 'The brief changed after this script was written. Keep the script as it is, or write it again from the new brief.') : null,
    h('div', { class: 'row gap' }, field('Title on screen', title), field('Subtitle', sub)),
    list, h('div', { class: 'row between' }, add, foot),
    ST.voicePanel()));
  paintLines();
  paintFoot();
  badge.set('idle');
};

/* ---------------------------------------------------------------- props that are placed and moved (Director v2) */
const isPlacedProp = (p) => p && typeof p === 'object';
const plainProps = (props) => (props || []).filter((p) => typeof p === 'string');
const placedProps = (props) => (props || []).filter(isPlacedProp);
const propLabel = (id) => { const v = S.vocab && S.vocab.props.find((x) => x.id === id); return v ? v.label : titleCase(String(id).replace(/^prop\./, '')); };
const secs = (t) => `${Math.round(t * 10) / 10} s`;

/* One sentence about what a placed prop does, for the person who reads the shot card. */
function motionSummary(o) {
  const bits = [];
  const path = o.path || [];
  if (path.length > 1) {
    const a = path[0], b = path[path.length - 1];
    bits.push(`moves from ${secs(a.t)} to ${secs(b.t)}`);
    if (a.scale != null && b.scale != null && Math.abs(a.scale - b.scale) > 0.05) bits.push(b.scale < a.scale ? `gets smaller, to ${Math.round((b.scale / a.scale) * 100)}%` : `gets bigger, to ${Math.round((b.scale / a.scale) * 100)}%`);
  } else if (o.x != null) bits.push('stands in place');
  if (o.swap) bits.push(`changes into ${propLabel(o.swap.to)} at ${secs(o.swap.at)}`);
  if (o.visible) bits.push(`shown ${secs(o.visible[0])} to ${secs(o.visible[1])}`);
  if (o.shadow === false) bits.push('in the air');
  if (o.bob) bits.push('bobs as it goes');
  return bits.join(', ') || 'placed in the picture';
}

/* ---------------------------------------------------------------- 3. Scenes: storyboard strip, shot editor, stage */
ST.scenes = function scenes(root) {
  const p = S.p;
  if (!p.script) {
    root.append(h('div', { class: 'page' }, pageHead('Scenes'), emptyState('Write the script first', 'Scenes are planned from the lines of the script.', h('button', { class: 'btn primary', type: 'button', onclick: () => go('script') }, 'Go to script'))));
    return;
  }
  const plan = (btn, force) => busy(btn, 'Planning...', async () => { S.leave = null; await runStep('shots', force); S.shot = null; renderWork(); });
  if (stepState('shots') === 'todo') {
    const btn = h('button', { class: 'btn primary', type: 'button' }, aiReady() ? 'Plan scenes with AI' : 'Plan scenes');
    btn.onclick = () => plan(btn, false);
    root.append(h('div', { class: 'page narrow' }, pageHead('Scenes'),
      emptyState('The scenes are not planned yet', aiReady()
        ? 'The AI reads the script and chooses, for each line, the place, time of day, weather, mood and who is in the shot.'
        : 'No AI key is set, so a simple planner reads the script for words like bazaar, night or baarish. Add an AI key in Settings for better scenes.', btn)));
    return;
  }

  const shots = () => S.p.shots.shots;
  const cur = () => shots().find((s) => s.id === S.shot) || shots()[0];
  if (!S.shot || !shots().some((s) => s.id === S.shot)) S.shot = shots()[0].id;
  const lineOf = (id) => S.p.script.lines.find((l) => l.id === id);
  const idx = () => shots().findIndex((s) => s.id === S.shot);
  const badge = saveBadge();
  const locOf = (id) => S.vocab.locations.find((l) => l.id === id);

  /* ---- saving edits (all shots go to the server, which repairs anything invalid) */
  let inflight = Promise.resolve();
  const doSave = () => {
    inflight = inflight.then(async () => {
      badge.set('saving');
      try {
        const res = await call(`/v2/projects/${S.pid}/shots`, 'PUT', { shots: shots() });
        // An edit made while this save was on its way is still waiting to be saved: keep it (the answer holds the older shots).
        setProject(save.pending() ? { ...res, shots: S.p.shots } : res);
        refreshAssets();
        badge.set(save.pending() ? 'dirty' : 'saved');
        if (res.repairs && res.repairs.length) toast(`Adjusted while saving: ${res.repairs[0]}`);
        paintReview();
        paintEditor();
      } catch (e) { badge.set('error'); toast(e.message, 'error'); }
    });
    return inflight;
  };
  const save = debounce(doSave, 600);
  S.leave = async () => { if (save.pending()) { save.cancel(); await doSave(); } else await inflight; };
  const edit = (patch) => { Object.assign(cur(), patch); badge.set('dirty'); save(); refreshStage(); paintFrameLabels(); };

  /* ---- stage (large picture of the selected shot) */
  const stageImg = h('img', { class: 'stage-img', alt: '' });
  const stageNote = h('p', { class: 'stage-note' });
  let seq = 0;
  const refreshStage = debounce(async () => {
    const my = ++seq, sh = cur();
    stageImg.classList.add('loading');
    try {
      const r = await call(`/v2/projects/${S.pid}/preview`, 'POST', { shot: sh.id, time: sh.time, weather: sh.weather, emotion: sh.emotion, captions: true });
      if (my !== seq) return;
      stageImg.src = r.image;
      stageImg.alt = `Preview of shot ${sh.id}`;
      S.thumbs[sh.id] = r.thumb;
      const f = $(`[data-shot="${sh.id}"] img`, strip);
      if (f) f.src = r.thumb;
    } catch (e) { stageNote.textContent = e.message; } finally { if (my === seq) stageImg.classList.remove('loading'); }
  }, 150);

  const paintStageNote = () => {
    const sh = cur(), loc = locOf(sh.location);
    stageNote.textContent = loc && !loc.drawn ? `Only the market square is drawn so far, so the preview shows it for ${loc.label}.` : '';
  };

  /* ---- strip of frames */
  const strip = h('div', { class: 'strip', role: 'listbox', 'aria-label': 'Shots', tabindex: 0 });
  const frameLabel = (sh) => {
    const ln = lineOf(sh.line_ids[0]);
    return h('span', { class: 'frame-cap' },
      h('span', { class: `frame-who sp-${sh.speaker}` }, `${sh.id}, ${castName(sh.speaker)}`),
      h('span', { class: 'frame-text', dir: 'auto' }, ln ? ln.text : ''));
  };
  const paintStrip = () => {
    strip.replaceChildren(...shots().map((sh, i) => {
      const prev = shots()[i - 1];
      return h('div', { class: 'frame-wrap' },
        prev && sh.transition_in !== 'cut' ? h('span', { class: 'cut', title: `Transition into ${sh.id}` }, sh.transition_in) : null,
        h('button', { type: 'button', role: 'option', class: `frame${sh.id === S.shot ? ' selected' : ''}`, 'data-shot': sh.id, 'aria-selected': String(sh.id === S.shot),
          onclick: () => pick(sh.id) },
        h('img', { class: 'frame-img', alt: '', src: S.thumbs[sh.id] || '' }), frameLabel(sh)));
    }));
  };
  const paintFrameLabels = () => { $$('.frame', strip).forEach((b) => { const sh = shots().find((s) => s.id === b.dataset.shot); if (sh) b.lastChild.replaceWith(frameLabel(sh)); }); };
  const loadThumbs = async () => {
    if (S.thumbsKey === 'ok') return;
    try {
      const r = await call(`/v2/projects/${S.pid}/thumbs`, 'POST', {});
      S.thumbs = { ...r.thumbs };
      S.thumbsKey = 'ok';
      $$('.frame', strip).forEach((b) => { const im = $('img', b); if (im && S.thumbs[b.dataset.shot]) im.src = S.thumbs[b.dataset.shot]; });
    } catch (e) { toast(e.message, 'error'); }
  };
  const pick = (id) => {
    S.shot = id;
    $$('.frame', strip).forEach((b) => { const on = b.dataset.shot === id; b.classList.toggle('selected', on); b.setAttribute('aria-selected', String(on)); });
    const sel = $('.frame.selected', strip);
    if (sel) sel.scrollIntoView({ block: 'nearest', inline: 'center' });
    paintEditor();
    refreshStage();
  };
  strip.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); const j = idx() + (e.key === 'ArrowRight' ? 1 : -1); if (shots()[j]) pick(shots()[j].id); }
  });

  /* ---- review notes from the planner */
  const reviewBox = h('div', {});
  const paintReview = () => {
    const issues = reviewIssues();
    reviewBox.replaceChildren(h('details', { class: `review${issues.length ? ' has' : ''}`, open: issues.some((i) => i.level === 'error') },
      h('summary', {}, issues.length ? `${plural(issues.length, 'thing')} to check in the plan` : 'The plan passed all checks'),
      h('ul', {}, issues.map((i) => h('li', { class: i.level }, h('span', { class: 'issue-where' }, i.where), i.message)))));
  };

  /* ---- props that are placed and moved: what they do, where they start, and a way to remove them */
  const placedList = (sh) => {
    const objs = placedProps(sh.props);
    if (!objs.length) return null;
    const change = (o, patch) => { edit({ props: sh.props.map((p) => (p === o ? { ...o, ...patch } : p)) }); paintEditor(); };
    const num = (o, key, label, id) => {
      const moves = !!(o.path && o.path.length);
      const inp = h('input', { class: 'input num', id, type: 'number', min: key === 'height' ? 0.02 : 0, max: 1, step: 0.01, value: o[key] == null ? '' : o[key], disabled: moves && key !== 'height' });
      inp.onchange = () => { const v = Number(inp.value); if (inp.value === '' || !(v >= 0 && v <= 1)) { toast(`${label} must be between 0 and 1.`, 'error'); inp.value = o[key] == null ? '' : o[key]; return; } change(o, { [key]: v }); };
      return h('div', { class: 'field small-field' }, h('label', { class: 'field-label', for: id }, label), inp);
    };
    return h('div', { class: 'placed', role: 'group', 'aria-label': 'Placed and moving props' },
      h('span', { class: 'field-label' }, 'Placed and moving props'),
      objs.map((o, i) => h('div', { class: 'placed-row' },
        h('div', { class: 'placed-main' }, h('strong', {}, o.text ? `Sign: \u201c${o.text}\u201d` : propLabel(o.id)), h('span', { class: 'muted small' }, motionSummary(o))),
        h('div', { class: 'row gap end' }, num(o, 'x', 'Across', `px-${sh.id}-${i}`), num(o, 'y', 'Down (feet line)', `py-${sh.id}-${i}`), num(o, 'height', 'Height', `ph-${sh.id}-${i}`),
          h('button', { class: 'icon-btn', type: 'button', title: 'Remove this prop', 'aria-label': `Remove ${o.text ? `the sign ${o.text}` : propLabel(o.id)}`, onclick: () => { edit({ props: sh.props.filter((p) => p !== o) }); paintEditor(); } }, icon('trash'))))),
      h('p', { class: 'hint' }, 'A prop that moves follows its path, so only its height can be changed here. Ask for the shots to be designed again to change the motion.'));
  };

  /* ---- Comedy: sound effects, camera effects and a sign. The planner may fill these; a person can add and remove them. */
  const comedyBox = (sh) => {
    const cv = S.vocab.comedy;
    if (!cv) return null;
    const win = (S.p.windows || {})[sh.id];
    const t0 = win ? Math.round((win[0] + 0.3) * 10) / 10 : 1;
    const hint = win ? `This shot is on screen from ${secs(win[0])} to ${secs(win[1])}. Times count from the start of the video.`
      : 'Times count from the start of the video. Make the voices first to see when this shot is on screen.';
    const outside = (t) => win && (t < win[0] - 0.05 || t > win[1] + 0.05);
    /* What is half typed or chosen survives a repaint of the card (a save answers by repainting it). */
    S.comedyDraft = S.comedyDraft || {};
    const draft = (S.comedyDraft[sh.id] = S.comedyDraft[sh.id] || {});
    const keep = (key, el, fallback) => {
      if (draft[key] != null) el.value = draft[key];
      else if (fallback != null) el.value = fallback;
      el.addEventListener('input', () => { draft[key] = el.value; });
      el.addEventListener('change', () => { draft[key] = el.value; });
      return el;
    };
    const timeInput = (id, key) => keep(key, h('input', { class: 'input num', id, type: 'number', min: 0, step: 0.1 }), t0);
    const readTime = (inp) => {
      const v = Number(inp.value);
      if (inp.value === '' || !(v >= 0)) { toast('Give the time in seconds, from the start of the video.', 'error'); return null; }
      if (outside(v)) { toast(`That time is outside this shot (${secs(win[0])} to ${secs(win[1])}); the video would leave it out.`, 'error'); return null; }
      return Math.round(v * 100) / 100;
    };
    const sfxList = sh.sfx || [], fxList = sh.fx || [];
    const nice = (id) => titleCase(String(id).replace(/_/g, ' '));
    const fxName = (f) => (f.type === 'label' ? `Words \u201c${f.text}\u201d` : (cv.fx.find((x) => x.id === f.type) || { label: nice(f.type) }).label);
    const chip = (text, label, remove) => h('button', { type: 'button', class: 'chip cue', title: 'Click to remove', 'aria-label': `Remove ${label}`, onclick: remove }, text, h('span', { 'aria-hidden': 'true' }, ' \u00d7'));
    const sfxChips = h('div', { class: 'chips' }, sfxList.map((c, i) => chip(`${nice(c.id)} at ${secs(c.at)}`, `${nice(c.id)} at ${secs(c.at)}`, () => { edit({ sfx: sfxList.filter((_, k) => k !== i) }); paintEditor(); })));
    const fxChips = h('div', { class: 'chips' }, fxList.map((f, i) => chip(`${fxName(f)} at ${secs(f.at)}`, `${fxName(f)} at ${secs(f.at)}`, () => { edit({ fx: fxList.filter((_, k) => k !== i) }); paintEditor(); })));
    const sfxPick = keep('sfxPick', select(cv.sfx.map((x) => [x.id, x.label]), draft.sfxPick || cv.sfx[0].id, { id: `sfx-pick-${sh.id}` }));
    const sfxAt = timeInput(`sfx-at-${sh.id}`, 'sfxAt');
    const sfxAdd = h('button', { class: 'btn quiet', type: 'button' }, 'Add sound');
    sfxAdd.onclick = () => {
      if (sfxList.length >= cv.sfx_max) { toast(`A shot can have up to ${cv.sfx_max} sounds.`); return; }
      const at = readTime(sfxAt); if (at === null) return;
      edit({ sfx: [...sfxList, { id: sfxPick.value, at }].sort((a, b) => a.at - b.at) }); delete draft.sfxAt; paintEditor();
    };
    const fxPick = keep('fxPick', select(cv.fx.map((x) => [x.id, x.label]), draft.fxPick || cv.fx[0].id, { id: `fx-pick-${sh.id}` }));
    const fxAt = timeInput(`fx-at-${sh.id}`, 'fxAt');
    const fxText = keep('fxText', h('input', { class: 'input', id: `fx-text-${sh.id}`, maxlength: String(cv.text_max), placeholder: 'WAIT WHAT?' }));
    const fxTextField = h('div', { class: 'field small-field', hidden: fxPick.value !== 'label' }, h('label', { class: 'field-label', for: `fx-text-${sh.id}` }, 'Words'), fxText);
    fxPick.onchange = () => { fxTextField.hidden = fxPick.value !== 'label'; };
    const fxAdd = h('button', { class: 'btn quiet', type: 'button' }, 'Add effect');
    fxAdd.onclick = () => {
      if (fxList.length >= cv.fx_max) { toast(`A shot can have up to ${cv.fx_max} effects.`); return; }
      const at = readTime(fxAt); if (at === null) return;
      const one = { type: fxPick.value, at };
      if (one.type === 'label') {
        const words = fxText.value.replace(/\s+/g, ' ').trim();
        if (!words || words.length > cv.text_max) { toast(`The words need 1 to ${cv.text_max} characters.`, 'error'); return; }
        one.text = words;
      }
      edit({ fx: [...fxList, one].sort((a, b) => a.at - b.at) }); delete draft.fxAt; delete draft.fxText; paintEditor();
    };
    const signText = keep('signText', h('input', { class: 'input', id: `sign-text-${sh.id}`, maxlength: String(cv.text_max), placeholder: 'SALE' }));
    const signAdd = h('button', { class: 'btn quiet', type: 'button' }, 'Add sign');
    signAdd.onclick = () => {
      const words = signText.value.replace(/\s+/g, ' ').trim();
      if (!words || words.length > cv.text_max) { toast(`The sign needs 1 to ${cv.text_max} characters.`, 'error'); return; }
      edit({ props: [...sh.props, { id: cv.sign_id, text: words, x: 0.72, y: 0.62, height: 0.2 }] }); delete draft.signText; paintEditor();
    };
    return h('details', { class: 'comedy-box', open: sfxList.length > 0 || fxList.length > 0 },
      h('summary', {}, 'Comedy: sounds, effects and a sign'),
      h('p', { class: 'hint' }, `${hint} The picture on the right shows the scene without these; they appear in the rendered video.`),
      h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Sound effects'), sfxChips,
        h('div', { class: 'row gap end' }, field('Sound', sfxPick), h('div', { class: 'field small-field' }, h('label', { class: 'field-label', for: `sfx-at-${sh.id}` }, 'At (seconds)'), sfxAt), sfxAdd)),
      h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Camera effects and words'), fxChips,
        h('div', { class: 'row gap end' }, field('Effect', fxPick), h('div', { class: 'field small-field' }, h('label', { class: 'field-label', for: `fx-at-${sh.id}` }, 'At (seconds)'), fxAt), fxTextField, fxAdd)),
      h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'A sign'),
        h('div', { class: 'row gap end' }, h('div', { class: 'field small-field' }, h('label', { class: 'field-label', for: `sign-text-${sh.id}` }, 'What it says'), signText), signAdd),
        h('span', { class: 'hint' }, 'The sign is a prop: move or remove it in the list above.')));
  };

  /* ---- Look: face changes, hand poses and light. The planner may fill these; a person can add and remove them. */
  const lookBox = (sh) => {
    const lv = S.vocab.look;
    if (!lv) return null;
    const win = (S.p.windows || {})[sh.id];
    const t0 = win ? Math.round((win[0] + 0.3) * 10) / 10 : 1;
    const outside = (t) => win && (t < win[0] - 0.05 || t > win[1] + 0.05);
    S.lookDraft = S.lookDraft || {};
    const draft = (S.lookDraft[sh.id] = S.lookDraft[sh.id] || {});
    const keep = (key, el, fallback) => {
      if (draft[key] != null) el.value = draft[key];
      else if (fallback != null) el.value = fallback;
      el.addEventListener('input', () => { draft[key] = el.value; });
      el.addEventListener('change', () => { draft[key] = el.value; });
      return el;
    };
    const readNum = (inp, lo, hi, what) => {
      const v = Number(inp.value);
      if (inp.value === '' || !(v >= lo && v <= hi)) { toast(`${what} must be a number from ${lo} to ${hi}.`, 'error'); return null; }
      return Math.round(v * 100) / 100;
    };
    const readTime = (inp) => {
      const v = readNum(inp, 0, 3600, 'The time in seconds');
      if (v === null) return null;
      if (outside(v)) { toast(`That time is outside this shot (${secs(win[0])} to ${secs(win[1])}); the video would leave it out.`, 'error'); return null; }
      return v;
    };
    const nice = (id) => titleCase(String(id).replace(/_/g, ' '));
    const chip = (text, remove) => h('button', { type: 'button', class: 'chip cue', title: 'Click to remove', 'aria-label': `Remove ${text}`, onclick: remove }, text, h('span', { 'aria-hidden': 'true' }, ' \u00d7'));
    const beats = (key, field_, list, pickOptions, noun) => {
      const cur_ = sh[key] || [];
      const chips = h('div', { class: 'chips' }, cur_.map((b, i) => chip(`${nice(b[field_])} at ${secs(b.at)}`, () => { edit({ [key]: cur_.filter((_, k) => k !== i) }); paintEditor(); })));
      const pick = keep(`${key}Pick`, select(pickOptions, draft[`${key}Pick`] || pickOptions[0][0], { id: `${key}-pick-${sh.id}` }));
      const at = keep(`${key}At`, h('input', { class: 'input num', id: `${key}-at-${sh.id}`, type: 'number', min: 0, step: 0.1 }), t0);
      const add = h('button', { class: 'btn quiet', type: 'button' }, `Add ${noun}`);
      add.onclick = () => {
        if (cur_.length >= lv.beats_max) { toast(`A shot can have up to ${lv.beats_max} of these.`); return; }
        const t = readTime(at); if (t === null) return;
        edit({ [key]: [...cur_, { at: t, [field_]: pick.value }].sort((a, b) => a.at - b.at) }); delete draft[`${key}At`]; paintEditor();
      };
      return [chips, h('div', { class: 'row gap end' }, field(nice(noun), pick), h('div', { class: 'field small-field' }, h('label', { class: 'field-label', for: `${key}-at-${sh.id}` }, 'At (seconds)'), at), add)];
    };
    const L = sh.light || {}, srcs = L.sources || [];
    const setLight = (next) => { const has = (next.sources && next.sources.length) || next.dark != null; edit({ light: has ? next : null }); paintEditor(); };
    const srcChips = h('div', { class: 'chips' }, srcs.map((s, i) => chip(`${nice(s.kind)} at ${s.x}, ${s.y}`, () => setLight({ ...L, sources: srcs.filter((_, k) => k !== i) }))));
    const dark = keep('dark', h('input', { class: 'input num', id: `light-dark-${sh.id}`, type: 'number', min: 0, max: lv.dark_max, step: 0.05, placeholder: `${lv.dark_default}` }), L.dark != null ? L.dark : null);
    const darkSet = h('button', { class: 'btn quiet', type: 'button' }, 'Set darkness');
    darkSet.onclick = () => {
      if (dark.value === '') { const { dark: _d, ...rest } = L; setLight(rest); return; }
      const v = readNum(dark, 0, lv.dark_max, 'Darkness'); if (v === null) return;
      setLight({ ...L, dark: v });
    };
    const kind = keep('lightKind', select(lv.light_kinds.map((x) => [x.id, x.label]), draft.lightKind || lv.light_kinds[0].id, { id: `light-kind-${sh.id}` }));
    const lx = keep('lightX', h('input', { class: 'input num', id: `light-x-${sh.id}`, type: 'number', min: 0, max: 1, step: 0.05 }), 0.5);
    const ly = keep('lightY', h('input', { class: 'input num', id: `light-y-${sh.id}`, type: 'number', min: 0, max: 1, step: 0.05 }), 0.4);
    const lr = keep('lightR', h('input', { class: 'input num', id: `light-r-${sh.id}`, type: 'number', min: lv.radius[0], max: lv.radius[1], step: 0.05, placeholder: `${lv.radius_default}` }));
    const srcAdd = h('button', { class: 'btn quiet', type: 'button' }, 'Add light');
    srcAdd.onclick = () => {
      if (srcs.length >= lv.light_max) { toast(`A shot can have up to ${lv.light_max} lights.`); return; }
      const x = readNum(lx, 0, 1, 'Across'); if (x === null) return;
      const y = readNum(ly, 0, 1, 'Down'); if (y === null) return;
      const one = { kind: kind.value, x, y };
      if (lr.value !== '') { const r = readNum(lr, lv.radius[0], lv.radius[1], 'Size'); if (r === null) return; one.radius = r; }
      setLight({ ...L, sources: [...srcs, one] }); delete draft.lightR;
    };
    const small = (label, inp, id) => h('div', { class: 'field small-field' }, h('label', { class: 'field-label', for: id }, label), inp);
    const faceOpts = lv.faces.map((x) => [x.id, x.label]), poseOpts = lv.poses.map((x) => [x.id, x.label]);
    const speakerStatic = (S.vocab.cast.find((c) => c.id === sh.speaker) || {}).expressive === false;
    const used = (sh.expression || []).length || (sh.gesture || []).length || srcs.length || L.dark != null;
    return h('details', { class: 'comedy-box look-box', open: !!used },
      h('summary', {}, 'Look: faces, hands and light'),
      h('p', { class: 'hint' }, win ? `This shot is on screen from ${secs(win[0])} to ${secs(win[1])}. Times count from the start of the video. These appear in the rendered video, not in the picture on the right.`
        : 'Times count from the start of the video. Make the voices first to see when this shot is on screen.'),
      speakerStatic ? h('p', { class: 'hint warn-note', role: 'note' }, `${castName(sh.speaker)} is a still picture: its face and hands cannot change, so face and hand changes will not show.`) : null,
      h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Face changes (the speaker)'), ...beats('expression', 'face', sh.expression, faceOpts, 'face')),
      h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Hands (the speaker)'), ...beats('gesture', 'pose', sh.gesture, poseOpts, 'pose')),
      h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Light'), srcChips,
        h('div', { class: 'row gap end' }, small('Darkness', dark, `light-dark-${sh.id}`), darkSet),
        h('div', { class: 'row gap end' }, field('Source', kind), small('Across (0 to 1)', lx, `light-x-${sh.id}`), small('Down (0 to 1)', ly, `light-y-${sh.id}`), small('Size (optional)', lr, `light-r-${sh.id}`), srcAdd),
        h('span', { class: 'hint' }, 'A TV or a window also throws a beam on the floor. Leave Darkness empty for the usual amount when there is a light.')));
  };

  /* ---- editor for the selected shot */
  const editor = h('div', { class: 'editor' });
  const paintEditor = () => {
    const sh = cur(), first = idx() === 0;
    const locs = S.vocab.locations.map((l) => [l.id, `${l.label}${l.also ? ` (${l.also})` : ''}${l.drawn ? '' : ', not drawn yet'}`]);
    const emo = select(S.vocab.emotions.map((x) => [x, titleCase(x)]), sh.emotion);
    emo.onchange = () => edit({ emotion: emo.value });
    const loc = select(locs, sh.location);
    loc.onchange = () => { edit({ location: loc.value }); paintStageNote(); };
    const camShot = select(S.vocab.camera_shots.map((x) => [x, titleCase(x)]), sh.camera.shot);
    const camMove = select(S.vocab.camera_moves.map((x) => [x, titleCase(x)]), sh.camera.move);
    camShot.onchange = () => edit({ camera: { ...cur().camera, shot: camShot.value } });
    camMove.onchange = () => edit({ camera: { ...cur().camera, move: camMove.value } });
    const trans = select(S.vocab.transitions.map((x) => [x, titleCase(x)]), sh.transition_in, { disabled: first });
    trans.onchange = () => edit({ transition_in: trans.value });
    const lines = sh.line_ids.map((id) => lineOf(id)).filter(Boolean);
    const talk = h('input', { type: 'checkbox', id: 'shot-talk', checked: sh.talk !== false });
    talk.onchange = () => edit({ talk: talk.checked });
    const pose = select([['', 'Automatic'], ...S.vocab.engine_poses.map((x) => [x, titleCase(x)])], sh.pose || '', { id: 'shot-pose' });
    pose.onchange = () => edit({ pose: pose.value || undefined });
    editor.replaceChildren(
      h('div', { class: 'editor-head' }, h('h2', {}, `Shot ${sh.id}`), h('span', { class: 'muted small' }, `${plural(shots().length, 'shot')} in this video`)),
      sh.why ? h('p', { class: 'why' }, sh.why) : null,
      h('blockquote', { class: `quote sp-${sh.speaker}` }, lines.map((l) => h('p', { dir: 'auto' }, l.text)), h('footer', {}, `${castName(sh.speaker)} speaks. Change the speaker or the words in the script.`)),
      h('p', { class: 'legend' }, 'Fields marked ', plannedTag(), ' are saved in the plan but not drawn in the video yet.'),
      field('Place', loc, { planned: !(locOf(sh.location) || {}).drawn }),
      field('Time of day', chipGroup(S.vocab.times.map((x) => [x, titleCase(x)]), sh.time, (v) => edit({ time: v })), { group: true }),
      field('Weather', chipGroup(['clear', 'cloudy', 'rain', 'fog'].filter((x) => S.vocab.weathers.includes(x)).map((x) => [x, titleCase(x)]), sh.weather, (v) => edit({ weather: v })), { group: true }),
      field('Mood', emo),
      field('Who is in the shot', chipGroup(S.vocab.cast.map((c) => [c.id, c.name]), sh.cast_present, (v) => edit({ cast_present: v }), { multi: true, locked: [sh.speaker] }), { group: true, planned: true }),
      field(`Props, up to ${S.vocab.max_props}`, chipGroup(S.vocab.props.map((x) => [x.id, x.label, { dashed: !x.drawn, title: x.also || '' }]), plainProps(sh.props), (v) => {
        if (v.length > S.vocab.max_props) { toast(`A shot can have up to ${S.vocab.max_props} props.`); return false; }
        edit({ props: [...v, ...placedProps(cur().props)] });       // placed props (below) are kept as they are
        return true;
      }, { multi: true }), { group: true, planned: true }),
      placedList(sh),
      comedyBox(sh),
      lookBox(sh),
      h('div', { class: 'row gap' },
        h('label', { class: 'check', for: 'shot-talk' }, talk, ' Mouths move with the voice'),
        field('How the characters stand', pose, { hint: 'Automatic follows the mood.' })),
      h('div', { class: 'row gap' }, field('Camera', camShot), field('Camera move', camMove)),
      field('Transition into this shot', trans, { hint: first ? 'The first shot has nothing before it.' : 'Fade and Slide only show between two different places; otherwise the video simply cuts.' }));
    paintStageNote();
  };

  const go2 = (d) => { const j = idx() + d; if (shots()[j]) pick(shots()[j].id); };
  const again = h('button', { class: 'btn quiet', type: 'button' }, 'Plan again');
  again.onclick = async () => {
    if (!await ask({ title: 'Plan the scenes again?', body: 'The planner chooses places, times and moods from scratch. Your changes to the current scenes are replaced.', confirm: 'Plan again', danger: true })) return;
    plan(again, true);
  };

  root.append(h('div', { class: 'page wide scenes-page' },
    pageHead('Scenes', 'One frame per shot. Pick a frame, change its place, time of day or mood, and the picture on the right updates.', badge, again,
      h('button', { class: 'btn primary', type: 'button', onclick: () => go('assets') }, 'Continue to assets')),
    stepState('shots') === 'stale' ? h('p', { class: 'notice' }, 'The script changed after these scenes were planned. Plan again to match it, or keep editing these.') : null,
    h('div', { class: 'scenes-grid' },
      h('div', { class: 'scenes-main' }, reviewBox, strip, editor),
      h('div', { class: 'stage' }, h('div', { class: 'stage-frame' }, stageImg), stageNote,
        h('div', { class: 'stage-nav' },
          h('button', { class: 'btn quiet on-dark', type: 'button', onclick: () => go2(-1) }, 'Previous shot'),
          h('button', { class: 'btn quiet on-dark', type: 'button', onclick: () => go2(1) }, 'Next shot'))))));
  paintReview();
  paintStrip();
  paintEditor();
  badge.set('idle');
  refreshStage();
  loadThumbs();
};

/* ---------------------------------------------------------------- 4. Assets */
/* Draw a prop with AI. `target` = an existing prop {id, name} to (re)draw, or null for a new one. */
function drawPropDialog(target, onSaved) {
  let propId = target ? target.id : null;
  let saved = false;
  const name = h('input', { class: 'input', value: target ? target.name : '', maxlength: '40', placeholder: 'chai stall, bucket, kite...' });
  const where = h('input', { class: 'input', maxlength: '120', placeholder: 'Optional, for example: street market in Lahore' });
  const out = h('div', { class: 'draw-result', role: 'status', 'aria-live': 'polite' });
  const go = h('button', { class: 'btn primary', type: 'button' }, 'Draw with AI');
  const close = h('button', { class: 'btn quiet', type: 'button', onclick: () => dlg.close() }, 'Close');
  const dlg = h('dialog', { class: 'modal wide' },
    h('h2', {}, target ? `Draw ${target.name} with AI` : 'Draw a new prop with AI'),
    h('p', { class: 'muted small' }, 'The AI draws one simple storybook prop and checks it. It is saved and used in every video that has this prop in a shot, standing behind the characters. Gemini does this when a Gemini key is saved in Settings.'),
    field('What to draw', name), field('Where is it used', where),
    out, h('div', { class: 'modal-actions' }, close, go));
  dlg.addEventListener('close', () => { if (saved && onSaved) onSaved(); dlg.remove(); });
  go.onclick = () => busy(go, 'Drawing...', async () => {
    out.replaceChildren(h('p', { class: 'muted small' }, 'Drawing. This usually takes 5 to 30 seconds.'));
    try {
      const r = await call('/v2/assets/draw', 'POST', { name: name.value, context: where.value, id: propId || undefined });
      propId = r.id; saved = true;
      out.replaceChildren(
        h('img', { class: 'draw-img', src: r.image, alt: `The drawing of ${r.label}` }),
        h('p', { class: 'small' }, `${r.new ? 'Added to the library as' : 'Saved as'} ${r.label}${r.attempts > 1 ? ` (it took ${r.attempts} tries)` : ''}. It will show in videos from now on. Not happy with it? Draw again.`));
    } catch (e) { out.replaceChildren(h('p', { class: 'error-text small' }, e.message)); }
  });
  document.body.append(dlg);
  dlg.showModal();
}

ST.assets = function assets(root) {
  const p = S.p;
  if (!p.shots) {
    root.append(h('div', { class: 'page' }, pageHead('Assets'), emptyState('Plan the scenes first', 'Assets are the places, characters and props the scenes need.', h('button', { class: 'btn primary', type: 'button', onclick: () => go('scenes') }, 'Go to scenes'))));
    return;
  }
  const used = h('div', { class: 'asset-used' }, h('p', { class: 'muted' }, 'Loading...'));
  const results = h('div', { class: 'asset-grid' });
  const q = h('input', { class: 'input', type: 'search', placeholder: 'Search in English, Roman Urdu or Urdu: ped, gali, بازار', 'aria-label': 'Search the library' });
  let kind = '';
  const kinds = [['', 'All'], ['location', 'Places'], ['character', 'Characters'], ['prop', 'Props']];
  const kindBar = h('div', { class: 'chips' });
  const paintKinds = () => kindBar.replaceChildren(...kinds.map(([id, label]) => h('button', { type: 'button', class: 'chip', 'aria-pressed': String(kind === id), onclick: () => { kind = id; paintKinds(); search(); } }, label)));
  const badge = (drawn) => h('span', { class: `status ${drawn ? 'ready' : 'planned'}` }, drawn ? 'Ready' : 'Not drawn yet');

  const search = debounce(async () => {
    try {
      const r = await call(`/v2/assets?q=${encodeURIComponent(q.value)}&kind=${kind}`);
      results.replaceChildren(...(r.assets.length ? r.assets.map((a) => h('div', { class: 'asset' },
        h('div', { class: 'asset-top' }, h('strong', {}, titleCase(a.id.split('.').pop())), badge(a.drawn)),
        h('p', { class: 'asset-names', dir: 'auto' }, [...new Set(a.names)].slice(0, 4).join(', ')),
        h('p', { class: 'muted small' }, `${titleCase(a.kind)}${a.tags && a.tags.length ? `, ${a.tags.slice(0, 3).join(', ')}` : ''}`),
        a.kind === 'character' ? h('p', { class: 'muted small' }, a.expressive ? 'Drawn by code: face and hands can change.' : 'Still picture: its face and arms never change.') : null,
        a.kind === 'prop' ? h('button', { class: 'btn quiet asset-draw', type: 'button', onclick: () => drawPropDialog({ id: a.id, name: titleCase(a.id.split('.').pop()) }, repaint) }, h('span', { class: 'btn-ico' }, icon('spark')), a.drawn ? 'Redraw with AI' : 'Draw with AI') : null))
        : [h('p', { class: 'muted' }, 'Nothing in the library matches that. Use "Draw a new asset with AI" below to make a prop.')]));
    } catch (e) { results.replaceChildren(h('p', { class: 'error-text' }, e.message)); }
  }, 200);
  q.addEventListener('input', search);

  const repaint = async () => {                // a prop was drawn: refresh the library, the vocabulary and what this video uses
    try { S.vocab = await call('/v2/vocab'); } catch (e) { /* the list below still refreshes */ }
    search();
    refreshAssets().then(paintUsed);
  };
  const paintUsed = () => {
    const a = S.projAssets;
    if (!a) return;
    const groups = [['character', 'Characters'], ['location', 'Places'], ['prop', 'Props']];
    used.replaceChildren(
      h('p', { class: a.planned ? 'notice' : 'muted' }, a.planned
        ? `${plural(a.planned, 'asset')} in the plan cannot be drawn yet. The video falls back to the market square and leaves out props until their artwork exists.`
        : 'Everything this video needs can be drawn.'),
      ...groups.map(([k, label]) => {
        const rows = a.assets.filter((x) => x.kind === k);
        return rows.length ? h('section', { class: 'asset-group' }, h('h3', {}, label),
          h('ul', {}, rows.map((r) => h('li', {}, h('span', {}, r.label), h('span', { class: 'muted small' }, plural(r.shots, 'shot')), badge(r.drawn))))) : null;
      }).filter(Boolean));
  };
  /* ---- what the plan still needs (AssetPlanner): it offers choices, one click applies one of them */
  let plan = null;
  let last = null;                                // the result of the last choice: {note, image}
  const planBox = h('div', { class: 'plan-box' });
  const STATUS = { needs_art: 'No drawing yet', unpainted: 'Not painted yet', missing: 'Not in the library' };
  const shotChoices = () => (S.p.shots.shots || []).map((sh, i) => {
    const ln = ((S.p.script && S.p.script.lines) || []).find((l) => l.id === sh.line_ids[0]);
    return [sh.id, `Shot ${i + 1}${ln ? `: ${ln.text.slice(0, 34)}` : ''}`];
  });
  const wishName = h('input', { class: 'input', maxlength: '40', placeholder: 'neela chair, chai ka thela...', 'aria-label': 'Something you need' });
  const wishShot = select(shotChoices(), S.p.shots.shots.length ? S.p.shots.shots[0].id : '', { 'aria-label': 'In which shot' });
  const wishGo = h('button', { class: 'btn quiet', type: 'button' }, 'Add to the plan');
  wishGo.onclick = () => busy(wishGo, 'Adding...', async () => {
    if (!wishName.value.trim()) { toast('Say what you need, for example: neela chair.', 'error'); return; }
    plan = await call(`/v2/projects/${S.pid}/asset-plan/wanted`, 'POST', { name: wishName.value, shots: wishShot.value ? [wishShot.value] : [] });
    wishName.value = '';
    paintPlan();
  });
  const applyChoice = (entry, o, btn) => busy(btn, 'Working...', async () => {
    const body = { asset: entry.id, action: o.action };
    if (o.to) body.to = o.to;
    if (o.id) body.id = o.id;
    if (o.base) body.base = o.base;
    const r = await call(`/v2/projects/${S.pid}/asset-plan/apply`, 'POST', body);
    plan = r.plan;
    last = { note: r.applied, image: r.image };
    const fresh = await call(`/v2/projects/${S.pid}`);            // a choice can change the shots: every step must see that
    S.thumbs = {}; S.thumbsKey = '';
    setProject(fresh);
    await repaint();
    paintPlan();
    toast(r.applied);
  });
  const paintPlan = () => {
    const todo = plan ? plan.assets.filter((e) => e.status !== 'ready' || e.wanted) : [];
    planBox.replaceChildren(
      last ? h('div', { class: 'plan-done' }, last.image ? h('img', { class: 'draw-img tiny', src: last.image, alt: '' }) : null, h('p', { class: 'small' }, last.note)) : null,
      todo.length ? h('h3', {}, 'Needs a decision') : h('p', { class: 'muted small' }, 'Nothing in this video needs a decision.'),
      ...todo.map((e) => h('div', { class: 'plan-item' },
        h('div', { class: 'asset-top' }, h('strong', {}, titleCase(e.label)), h('span', { class: `status ${e.status === 'ready' ? 'ready' : 'planned'}` }, e.status === 'ready' ? 'In the library' : STATUS[e.status] || e.status)),
        h('p', { class: 'muted small' }, `${titleCase(e.kind)}${e.shots && e.shots.length ? `, ${plural(e.shots.length, 'shot')}` : ''}`),
        e.note ? h('p', { class: 'small' }, e.note) : null,
        h('div', { class: 'plan-options' }, e.options.map((o) => {
          const off = o.needs_ai && !o.available;
          const b = h('button', { class: 'btn quiet', type: 'button', ...(off ? { disabled: true, title: 'Add a Gemini key in Settings first' } : {}) }, o.label);
          b.onclick = () => applyChoice(e, o, b);
          return b;
        })))),
      h('div', { class: 'plan-wish' }, h('p', { class: 'small' }, 'Need something that is not in the plan? Say it in any spelling. The library is checked first, then a recolour of a prop it has, then a similar one, and an AI draws a new one last.'),
        h('div', { class: 'row gap center' }, wishName, wishShot, wishGo)));
  };
  const reloadPlan = async () => {
    try { plan = await call(`/v2/projects/${S.pid}/asset-plan`); } catch (e) { plan = null; }
    paintPlan();
  };
  root.append(h('div', { class: 'page wide' },
    pageHead('Assets', 'The places, characters and props your scenes use, and what the library holds.'),
    h('div', { class: 'two-col' },
      h('section', {}, h('h2', {}, 'In this video'), planBox, used),
      h('section', {}, h('h2', {}, 'Library'), h('div', { class: 'search' }, icon('search'), q), kindBar, results,
        h('div', { class: 'builder-note' }, h('button', { class: 'btn quiet', type: 'button', onclick: () => drawPropDialog(null, repaint) }, h('span', { class: 'btn-ico' }, icon('spark')), 'Draw a new asset with AI'),
          h('span', { class: 'muted small' }, 'Draws a prop (a chair, a stall, a kite...) and keeps it for every video.'))))));
  paintKinds();
  search();
  reloadPlan();
  if (S.projAssets) paintUsed(); else refreshAssets().then(paintUsed);
};

/* ---------------------------------------------------------------- 5. Audio */
ST.audio = function audio(root) {
  if (!S.p.shots) {
    root.append(h('div', { class: 'page' }, pageHead('Audio'), emptyState('Plan the scenes first', 'Voices and music are set once the scenes exist.', h('button', { class: 'btn primary', type: 'button', onclick: () => go('scenes') }, 'Go to scenes'))));
    return;
  }
  const r = renderSettings();
  const baseVoices = S.voices.map((v) => [v.id, v.name]);
  if (S.cfg && S.cfg.has_eleven_api_key) baseVoices.push(['eleven:auto', 'ElevenLabs automatic (premade)']);
  const voice = select(baseVoices, r.voice);
  const elevenNote = h('p', { class: 'hint' }, '');
  voice.onchange = () => { saveRenderSettings({ voice: voice.value, voice_manual: true }); renderRail(); };
  if (S.cfg && S.cfg.has_eleven_api_key) {
    call('/eleven/voices').then((e) => {
      const grp = h('optgroup', { label: 'ElevenLabs' }, e.voices.map((v) => h('option', { value: `eleven:${v.voice_id || v.id}` }, v.name)));
      voice.append(grp);
      voice.value = renderSettings().voice;
    }).catch((e) => { elevenNote.textContent = `ElevenLabs voices could not be loaded: ${e.message}`; });
  }
  const musicName = h('span', { class: 'muted' }, r.music ? baseName(r.music) : 'No background music');
  const vol = h('input', { type: 'range', min: 0, max: 100, value: Math.round(r.music_vol * 100), 'aria-label': 'Music volume' });
  const volOut = h('output', {}, `${Math.round(r.music_vol * 100)}%`);
  vol.oninput = () => { volOut.textContent = `${vol.value}%`; saveRenderSettings({ music_vol: vol.value / 100 }); };
  const sfxOn = h('input', { type: 'checkbox', id: 'sfx-on', checked: S.p.brief.sfx !== false });
  const sfxNow = typeof S.p.brief.sfx_vol === 'number' ? S.p.brief.sfx_vol : 0.7;
  const sfxVol = h('input', { type: 'range', id: 'sfx-vol', min: 0, max: 100, value: Math.round(sfxNow * 100), disabled: S.p.brief.sfx === false });
  const sfxVolOut = h('output', { for: 'sfx-vol' }, `${Math.round(sfxNow * 100)}%`);
  const saveSfx = debounce(async (patch) => {
    try { setProject(await call(`/v2/projects/${S.pid}/brief`, 'PUT', patch)); } catch (e) { toast(e.message, 'error'); }
  }, 300);
  sfxOn.onchange = () => { sfxVol.disabled = !sfxOn.checked; saveSfx({ sfx: sfxOn.checked }); };
  sfxVol.oninput = () => { sfxVolOut.textContent = `${sfxVol.value}%`; saveSfx({ sfx_vol: sfxVol.value / 100 }); };
  const loudOn = h('input', { type: 'checkbox', id: 'loud-on', checked: S.p.brief.loudness === true });
  loudOn.onchange = () => saveSfx({ loudness: loudOn.checked });
  const pickMusic = h('button', { class: 'btn quiet', type: 'button' }, 'Choose music file');
  pickMusic.onclick = async () => {
    const f = await window.api.openFileDialog({ title: 'Select background music', filters: [{ name: 'Audio', extensions: ['mp3', 'wav', 'm4a', 'ogg', 'aac'] }] });
    if (f) { saveRenderSettings({ music: f }); musicName.textContent = baseName(f); clearBtn.hidden = false; }
  };
  const clearBtn = h('button', { class: 'btn quiet', type: 'button', hidden: !r.music, onclick: () => { saveRenderSettings({ music: '' }); musicName.textContent = 'No background music'; clearBtn.hidden = true; } }, 'Remove');
  const caps = h('input', { type: 'checkbox', checked: r.captions });
  caps.onchange = () => saveRenderSettings({ captions: caps.checked });
  const capSize = select([[0.8, 'Small'], [1, 'Medium'], [1.25, 'Large']], r.cap_scale);
  capSize.onchange = () => saveRenderSettings({ cap_scale: Number(capSize.value) });
  const speakers = [...new Set(S.p.script.lines.map((l) => l.speaker))];
  const characterPanel = h('div', { class: 'character-voices' });
  const autoBtn = h('button', { class: 'btn quiet', type: 'button' }, 'Auto-assign voices (male / female / storyteller)');
  autoBtn.onclick = () => busy(autoBtn, 'Choosing voices...', async () => {
    const res = await call('/characters/auto-assign', 'POST', { speakers });
    const routes = { ...(renderSettings().speaker_voices || {}) };
    res.assignments.forEach((a) => { if (a.voice_id) routes[a.id] = { voice_id: a.voice_id, model: '' }; });
    saveRenderSettings({ speaker_voices: routes });
    toast(res.assignments.map((a) => `${castName(a.id)}: ${a.voice_name || 'kept'}`).join(' | '));
    go('audio');
  });
  const estimate = h('p', { class: 'muted small', role: 'status' }, '');
  const auditionText = 'Main is kahani mein apni awaaz sun raha hoon.';
  const updateEstimate = () => {
    const routes = renderSettings().speaker_voices || {};
    call(`/v2/projects/${S.pid}/voice-estimate`, 'POST', { voice: renderSettings().voice, speaker_voices: routes })
      .then((v) => { const left = v.credits_left !== undefined ? `; ${v.credits_left} credits left on your keys${v.enough_credits ? '' : ' (NOT enough)'}` : '';
        const open = (v.unassigned_speakers || []).length ? `; ${v.unassigned_speakers.length} character(s) will be cast automatically` : '';
        estimate.textContent = `${v.total_characters} characters in total; about ${v.estimated_credits} credits needed (${v.cached_characters} reused from cache)${left}${open}. ${v.note}`; })
      .catch((e) => { estimate.textContent = e.message; });
  };
  call('/characters').then((p) => {
    const profiles = Object.fromEntries(p.characters.map((c) => [c.id, c]));
    call('/eleven/voices').then((ev) => {
      characterPanel.replaceChildren(...speakers.map((sid) => {
        const profile = profiles[sid] || { name: castName(sid), locked: false, voice_id: '' };
        const route = (renderSettings().speaker_voices || {})[sid] || {};
        const vlabel = (v) => `${v.name}${[v.gender, v.age && v.age.replace('_', ' '), v.use_case && v.use_case.replace(/_/g, ' ')].filter(Boolean).length ? ' - ' + [v.gender, v.age && v.age.replace('_', ' '), v.use_case && v.use_case.replace(/_/g, ' ')].filter(Boolean).join(', ') : ''}`;
        const fits = (v) => !v.gender || profile.gender === 'neutral' || v.gender === profile.gender;
        const voiceOptions = [['', 'Choose automatically'], ...ev.voices.filter(fits).map((v) => [`${v.voice_id || v.id}`, vlabel(v)])];
        const voiceById = Object.fromEntries(ev.voices.map((v) => [v.voice_id || v.id, v]));
        const speakerVoice = select(voiceOptions, route.voice_id || profile.voice_id || '');
        const lock = h('input', { type: 'checkbox', checked: !!profile.locked });
        const gender = select([['male', 'Male'], ['female', 'Female'], ['neutral', 'Not set']], profile.gender || 'neutral');
        const teller = h('input', { type: 'checkbox', checked: !!profile.storyteller });
        const mismatch = h('span', { class: 'error-text small' }, '');
        const checkFit = () => {
          const v = voiceById[speakerVoice.value];
          mismatch.textContent = v && v.gender && gender.value !== 'neutral' && v.gender !== gender.value ? `This voice is ${v.gender}.` : '';
        };
        const saveTraits = () => call(`/characters/${sid}`, 'POST', { gender: gender.value, storyteller: teller.checked })
          .then(() => { toast(`${castName(sid)} saved. Re-open this page to refresh the voice list.`); checkFit(); })
          .catch((e) => toast(e.message, 'error'));
        gender.onchange = saveTraits; teller.onchange = saveTraits;
        setTimeout(checkFit, 0);
        const audition = h('button', { class: 'btn quiet', type: 'button' }, 'Audition');
        const save = h('button', { class: 'btn quiet', type: 'button' }, 'Save and lock');
        const auditionResult = h('div', {});
        speakerVoice.onchange = () => {
          call(`/characters/${sid}`, 'POST', { voice_id: speakerVoice.value, locked: lock.checked })
            .then((saved) => {
              const routes = { ...(renderSettings().speaker_voices || {}) };
              routes[sid] = { voice_id: speakerVoice.value, model: saved.character.model };
              saveRenderSettings({ speaker_voices: routes });
              updateEstimate();
            })
            .catch((e) => toast(e.message, 'error'));
        };
        audition.onclick = () => busy(audition, 'Auditioning...', async () => {
          if (!speakerVoice.value) { toast('Choose an ElevenLabs voice first.', 'error'); return; }
          const r = await call('/eleven/audition', 'POST', { voice_id: speakerVoice.value, text: auditionText });
          auditionResult.replaceChildren(h('audio', { controls: true, src: fileUrl(r.path), 'aria-label': `${castName(sid)} voice audition` }));
          toast(r.cached ? 'Audition reused from cache.' : 'Audition generated.');
        });
        save.onclick = () => busy(save, 'Saving...', async () => {
          const saved = await call(`/characters/${sid}`, 'POST', { voice_id: speakerVoice.value, locked: lock.checked });
          const routes = { ...(renderSettings().speaker_voices || {}) };
          routes[sid] = { voice_id: speakerVoice.value, model: saved.character.model };
          saveRenderSettings({ speaker_voices: routes });
          lock.checked = !!saved.character.locked;
          updateEstimate();
          toast(`${castName(sid)} voice ${lock.checked ? 'locked' : 'saved'}.`);
        });
        return h('div', { class: 'character-voice-row' },
          h('strong', {}, profile.name || castName(sid)),
          gender, h('label', { class: 'check' }, teller, 'Storyteller'),
          speakerVoice, mismatch,
          h('label', { class: 'check' }, lock, 'Locked'),
          h('div', { class: 'row gap center' }, audition, save),
          auditionResult);
      }));
      updateEstimate();
    }).catch((e) => { characterPanel.append(h('p', { class: 'error-text small' }, e.message)); });
  }).catch((e) => { characterPanel.append(h('p', { class: 'error-text small' }, e.message)); });
  root.append(h('div', { class: 'page narrow' },
    pageHead('Audio', 'The voice, background music and captions for the final video.', h('button', { class: 'btn primary', type: 'button', onclick: () => go('preview') }, 'Continue to preview')),
    field('Voice', voice, { hint: 'With an ElevenLabs key, Auto uses ElevenLabs voices by default. Choose Offline or Silent to avoid using credits.' }), elevenNote,
    h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Background music'), h('div', { class: 'row gap center' }, pickMusic, musicName, clearBtn),
      h('div', { class: 'row gap center' }, h('span', { class: 'muted small' }, 'Volume'), vol, volOut)),
    h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Sound effects'),
      h('div', { class: 'row gap center' }, h('label', { class: 'check', for: 'sfx-on' }, sfxOn, 'Play sound effects'),
        h('label', { class: 'muted small', for: 'sfx-vol' }, 'Volume'), sfxVol, sfxVolOut),
      h('span', { class: 'hint' }, 'Used by shots that have sound effects (Comedy mode). Switched off, the video is made as if they were not there.')),
    h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Loudness'),
      h('div', { class: 'row gap center' }, h('label', { class: 'check', for: 'loud-on' }, loudOn, 'Even out the loudness (about -16 LUFS)')),
      h('span', { class: 'hint' }, 'The finished sound is brought to the usual level for online video, so a quiet voice is lifted and a loud one eased. Off by default: the mix is left exactly as it is.')),
    h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Captions'),
      h('div', { class: 'row gap center' }, h('label', { class: 'check' }, caps, 'Show captions'), field('Size', capSize))),
    h('section', { class: 'cast-voices' }, h('h2', {}, 'Character voices'),
      h('p', { class: 'muted small' }, 'Assign ElevenLabs voices by speaker. Choosing a voice saves it automatically; Auto mode uses those assignments. Auditions use cached 30-50 character clips.'),
      h('div', { class: 'row gap center' }, autoBtn), characterPanel, estimate)));
};

/* ---------------------------------------------------------------- 6. Preview and render */
ST.preview = function preview(root) {
  if (!S.p.shots) {
    root.append(h('div', { class: 'page' }, pageHead('Preview'), emptyState('Plan the scenes first', 'There is nothing to render yet.', h('button', { class: 'btn primary', type: 'button', onclick: () => go('scenes') }, 'Go to scenes'))));
    return;
  }
  const r = renderSettings();
  const size = select(SIZES.map((x) => [x.id, x.label]), r.size);
  const fps = select([[24, '24 frames per second'], [30, '30 frames per second']], r.fps);
  const look = select([['storybook', 'Storybook, painted market square'], ['stickman', 'Classic stickman']], r.look);
  size.onchange = () => saveRenderSettings({ size: size.value });
  fps.onchange = () => saveRenderSettings({ fps: Number(fps.value) });
  look.onchange = () => saveRenderSettings({ look: look.value });
  const bar = h('div', { class: 'progress', hidden: true }, h('span', { style: { width: '0%' } }));
  const msg = h('p', { class: 'muted small', role: 'status' }, '');
  const out = S.p.render;
  const hasVideo = out && out.exists;
  const go_ = h('button', { class: 'btn primary lg', type: 'button' }, hasVideo ? 'Render again' : 'Render video');
  const stage = h('div', { class: 'stage player-stage' });
  const paintStage = () => {
    const o = S.p.render;
    stage.replaceChildren(o && o.exists
      ? h('video', { class: 'player', controls: true, src: fileUrl(o.out), 'aria-label': 'Rendered video' })
      : h('div', { class: 'player-empty' }, icon('film'), h('p', {}, 'Your video will appear here.')));
  };
  go_.onclick = () => busy(go_, 'Rendering...', async () => {
    bar.hidden = false; msg.textContent = 'Starting...';
    saveRenderSettings({ voice: renderSettings().voice });
    try {
      const job = await startRender(Boolean(S.p.render && S.p.render.exists && !S.p.render.stale));
      await pollJob(job, (j) => { bar.firstChild.style.width = `${j.progress}%`; msg.textContent = j.message || ''; });
      await refreshProject();
      toast('Video ready.');
      renderWork();
    } catch (e) { msg.textContent = e.message; msg.classList.add('error-text'); throw e; }
  });
  const r2 = renderSettings();
  root.append(h('div', { class: 'page wide' },
    pageHead('Preview', 'Render the video, watch it here, then change anything above and render again.', h('button', { class: 'btn quiet', type: 'button', onclick: () => go('export') }, 'Continue to export')),
    out && out.stale ? h('p', { class: 'notice' }, 'The video is out of date: the script or scenes changed after it was rendered.') : null,
    h('div', { class: 'workbench render-bench' },
      h('div', { class: 'editor' },
        field('Format', size), field('Frame rate', fps), field('Look', look),
        h('p', { class: 'muted small' }, `Voice: ${r2.voice === 'silent' ? 'none' : (S.voices.find((v) => v.id === r2.voice) || { name: r2.voice }).name}. Change it in Audio.`),
        h('div', { class: 'row gap center' }, go_, hasVideo ? h('button', { class: 'btn quiet', type: 'button', onclick: () => window.api.openFolder(out.out) }, h('span', { class: 'btn-ico' }, icon('folder')), 'Show file') : null),
        bar, msg),
      stage)));
  paintStage();
};

/* ---------------------------------------------------------------- 7. Export */
ST.export = function exportStep(root) {
  const p = S.p;
  if (!p.script) {
    root.append(h('div', { class: 'page' }, pageHead('Export'), emptyState('Nothing to export yet', 'Write the script and render the video first.', h('button', { class: 'btn primary', type: 'button', onclick: () => go('script') }, 'Go to script'))));
    return;
  }
  const s = p.script;
  const meta = { title: s.title || '', subtitle: s.subtitle || '', description: s.description || '', hashtags: [...(s.hashtags || [])] };
  const badge = saveBadge();
  let inflight = Promise.resolve();
  const doSave = () => {
    inflight = inflight.then(async () => {
      badge.set('saving');
      try {
        await putScript(S.p.script.lines.map((l) => ({ text: l.text, speaker: l.speaker, prev_id: l.id })), meta);
        badge.set(save.pending() ? 'dirty' : 'saved');
      } catch (e) { badge.set('error'); toast(e.message, 'error'); }
    });
    return inflight;
  };
  const save = debounce(doSave, 800);
  S.leave = async () => { if (save.pending()) { save.cancel(); await doSave(); } else await inflight; };
  const bind = (el, key) => el.addEventListener('input', () => { meta[key] = el.value; badge.set('dirty'); save(); });
  const title = h('input', { class: 'input', value: meta.title, maxLength: 80 });
  const sub = h('input', { class: 'input', value: meta.subtitle, maxLength: 120 });
  const desc = h('textarea', { class: 'textarea', rows: 5, dir: 'auto', value: meta.description });
  const tags = h('input', { class: 'input', value: meta.hashtags.join(' '), placeholder: '#shorts #urdu', dir: 'auto' });
  bind(title, 'title'); bind(sub, 'subtitle'); bind(desc, 'description');
  tags.addEventListener('input', () => { meta.hashtags = tags.value.split(/[\s,]+/).filter(Boolean).map((t) => (t.startsWith('#') ? t : `#${t}`)); badge.set('dirty'); save(); });
  const copy = (text, what) => navigator.clipboard.writeText(text).then(() => toast(`${what} copied.`)).catch(() => toast('Copy failed. Select the text and copy it by hand.', 'error'));
  const o = p.render;
  root.append(h('div', { class: 'page narrow' },
    pageHead('Export', 'The words that go with the video, and where the file is.', badge),
    h('section', { class: 'export-file' }, h('h2', {}, 'Video file'),
      o && o.exists
        ? h('div', {}, h('p', { class: 'path' }, o.out), o.stale ? h('p', { class: 'notice' }, 'This file is out of date. Render again in Preview to include your latest changes.') : null,
          h('div', { class: 'row gap' }, h('button', { class: 'btn primary', type: 'button', onclick: () => window.api.openFolder(o.out) }, h('span', { class: 'btn-ico' }, icon('folder')), 'Show in folder'),
            h('button', { class: 'btn quiet', type: 'button', onclick: () => copy(o.out, 'File path') }, h('span', { class: 'btn-ico' }, icon('copy')), 'Copy path')))
        : h('div', {}, h('p', { class: 'muted' }, 'The video has not been rendered yet.'), h('button', { class: 'btn primary', type: 'button', onclick: () => go('preview') }, 'Go to preview'))),
    h('section', {}, h('h2', {}, 'Post text'),
      h('div', { class: 'row gap' }, field('Title', title), field('Subtitle', sub)),
      field('Description', desc), field('Hashtags', tags),
      h('div', { class: 'row gap' },
        h('button', { class: 'btn quiet', type: 'button', onclick: () => copy(`${meta.title}\n\n${meta.description}\n\n${meta.hashtags.join(' ')}`.trim(), 'Post text') }, h('span', { class: 'btn-ico' }, icon('copy')), 'Copy title, description and hashtags')))));
  badge.set('idle');
};
