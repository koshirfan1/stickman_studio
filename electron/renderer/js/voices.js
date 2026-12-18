'use strict';
/* Voices. Three pieces, all built with h() (no innerHTML, no alert()):
   - ST.openVoices(): "My voices", the person's own saved ElevenLabs voices (add by Voice ID, hear a sample, edit, favourite,
     default narrator, delete).
   - ST.voicePanel(): "Voices for this video" on the Script screen: which saved voice speaks each role, the cost, Make voices,
     Design video.
   - runDesign(): voices -> exact line times -> every shot designed -> review, as a background job with progress.
   The API key is never shown, typed or stored here: it lives in Settings. */

const VOICE_ID_RE = /^[A-Za-z0-9_-]{5,64}$/;
const VOICE_GENDERS = [['unknown', 'Not sure'], ['female', 'Female'], ['male', 'Male'], ['child', 'Child']];
const VOICE_AGES = [['child', 'Child'], ['young', 'Young'], ['adult', 'Adult'], ['old', 'Old']];
const csvList = (t) => String(t || '').split(',').map((x) => x.trim()).filter(Boolean);
const voiceLabel = (v) => `${v.name} (${[v.gender, v.age].filter((x) => x && x !== 'unknown').join(', ') || 'details not set'})`;
let fieldSeq = 0;

/* A labelled control with a real <label for>. */
function lfield(label, control, hint) {
  if (!control.id) control.id = `vf-${++fieldSeq}`;
  return h('div', { class: 'field' }, h('label', { class: 'field-label', for: control.id }, label), control, hint ? h('span', { class: 'hint' }, hint) : null);
}

/* Hear a sample of a voice. Nothing is spent until the person says yes: the first answer is the cost. */
async function sampleFlow(target, status, holder) {
  const say = (text, bad) => { status.textContent = text; status.classList.toggle('error-text', !!bad); };
  holder.replaceChildren();
  say('Checking the cost...');
  try {
    const q = await call('/v2/voice-library/sample', 'POST', target);
    const play = async () => {
      holder.replaceChildren();
      say('Making the sample...');
      try {
        const r = await call('/v2/voice-library/sample', 'POST', { ...target, confirm: true });
        holder.replaceChildren(h('audio', { controls: true, src: fileUrl(r.path), 'aria-label': 'Voice sample' }));
        say(r.cached ? 'Played from the saved copy: no credits used.' : `Made a sample of ${plural(r.characters, 'character')}.`);
      } catch (e) { say(e.message, true); }
    };
    if (q.cached) { await play(); return; }
    say(`This sample is ${plural(q.characters, 'character')} (${q.new_characters} new), and it uses your ElevenLabs credits.`);
    holder.replaceChildren(
      h('button', { class: 'btn primary', type: 'button', onclick: play }, 'Make the sample'),
      h('button', { class: 'btn quiet', type: 'button', onclick: () => { holder.replaceChildren(); say(''); } }, 'Cancel'));
  } catch (e) { say(e.message, true); }
}

/* ---------------------------------------------------------------- My voices (the library) */
ST.openVoices = async function openVoices(onChange) {
  let voices = [], defaultNarrator = '', editing = null;
  const dlg = h('dialog', { class: 'modal wide voices-dialog', 'aria-labelledby': 'vl-title' });
  const status = h('p', { class: 'muted small', role: 'status', 'aria-live': 'polite' }, '');
  const say = (t, bad) => { status.textContent = t; status.classList.toggle('error-text', !!bad); };

  const idIn = h('input', { class: 'input', id: 'vl-voiceid', autocomplete: 'off', spellcheck: 'false', placeholder: 'For example 21m00Tcm4TlvDq8ikWAM' });
  const nameIn = h('input', { class: 'input', id: 'vl-name', maxLength: 60 });
  const gender = select(VOICE_GENDERS, 'unknown', { id: 'vl-gender' });
  const age = select(VOICE_AGES, 'adult', { id: 'vl-age' });
  const langs = h('input', { class: 'input', id: 'vl-langs', placeholder: 'ur, en' });
  const tags = h('input', { class: 'input', id: 'vl-tags', placeholder: 'narrator, funny, sad, villain' });
  const notes = h('textarea', { class: 'textarea', id: 'vl-notes', rows: 2, maxLength: 300 });
  const fav = h('input', { type: 'checkbox', id: 'vl-fav' });
  const narr = h('input', { type: 'checkbox', id: 'vl-narr' });
  const check = h('p', { class: 'hint', role: 'status', 'aria-live': 'polite' }, '');
  const sampleStatus = h('p', { class: 'muted small', role: 'status', 'aria-live': 'polite' }, '');
  const sampleHolder = h('div', { class: 'row gap center' });
  const formTitle = h('h3', { id: 'vl-form-title' }, 'Add a voice');
  const saveBtn = h('button', { class: 'btn primary', type: 'button' }, 'Save voice');
  const lookBtn = h('button', { class: 'btn quiet', type: 'button' }, 'Look up');
  const clearBtn = h('button', { class: 'btn quiet', type: 'button', hidden: true }, 'Cancel editing');

  const fill = (v) => {
    idIn.value = v.voice_id || idIn.value;
    nameIn.value = v.name || '';
    gender.value = v.gender || 'unknown';
    age.value = v.age || 'adult';
    langs.value = (v.languages || []).join(', ');
    tags.value = (v.tags || []).join(', ');
    notes.value = v.notes || '';
    fav.checked = !!v.favourite;
    narr.checked = !!v.default_narrator;
  };
  const reset = () => {
    editing = null;
    idIn.readOnly = false;
    fill({ voice_id: '', name: '' });
    idIn.value = '';
    formTitle.textContent = 'Add a voice';
    saveBtn.textContent = 'Save voice';
    clearBtn.hidden = true;
    check.textContent = '';
    sampleStatus.textContent = '';
    sampleHolder.replaceChildren();
  };
  const body = () => ({ voice_id: idIn.value.trim(), name: nameIn.value.trim(), gender: gender.value, age: age.value, languages: csvList(langs.value),
    tags: csvList(tags.value), notes: notes.value.trim(), favourite: fav.checked, default_narrator: narr.checked });

  lookBtn.onclick = () => {
    const id = idIn.value.trim();
    if (!VOICE_ID_RE.test(id)) { check.textContent = 'A Voice ID is 5 to 64 letters, digits, - or _.'; check.classList.add('error-text'); idIn.focus(); return; }
    return busy(lookBtn, 'Looking up...', async () => {
      check.classList.remove('error-text');
      check.textContent = '';
      const r = await call('/v2/voice-library/lookup', 'POST', { voice_id: id });
      if (!r.ok) { check.textContent = r.error; check.classList.add('error-text'); if (r.already_saved) check.textContent += ` (Already saved as ${r.already_saved}.)`; return; }
      fill(r.prefill);
      const unsure = (r.prefill.unknown || []).filter((f) => f !== 'languages');
      check.textContent = `Found "${r.prefill.name}". ${unsure.length ? `ElevenLabs did not say the ${unsure.join(' and ')}: please check ${unsure.length > 1 ? 'them' : 'it'}. ` : ''}Correct anything, then save.${r.already_saved ? ` It is already saved as ${r.already_saved}.` : ''}`;
    });
  };
  const formSample = h('button', { class: 'btn quiet', type: 'button' }, 'Play sample');
  formSample.onclick = () => {
    const id = idIn.value.trim();
    if (!VOICE_ID_RE.test(id)) { sampleStatus.textContent = 'Enter a Voice ID first.'; sampleStatus.classList.add('error-text'); return; }
    return sampleFlow({ voice_id: id }, sampleStatus, sampleHolder);
  };

  saveBtn.onclick = () => busy(saveBtn, 'Saving...', async () => {
    const b = body();
    if (!b.name) { say('Give the voice a name.', true); nameIn.focus(); return; }
    if (editing) await call(`/v2/voice-library/${editing}`, 'PUT', b);
    else await call('/v2/voice-library', 'POST', b);
    say(`Saved "${b.name}".`);
    reset();
    await reload();
    if (onChange) onChange();
  });
  clearBtn.onclick = reset;

  /* ---- the saved voices */
  const list = h('ul', { class: 'vl-list', 'aria-label': 'Saved voices' });
  const paint = () => {
    list.replaceChildren(...(voices.length ? voices.map((v) => {
      const holder = h('div', { class: 'row gap center' });
      const st = h('p', { class: 'muted small', role: 'status', 'aria-live': 'polite' }, '');
      const toggle = (key, on, label) => h('button', { class: 'btn quiet', type: 'button', 'aria-pressed': String(on) }, label);
      const favBtn = toggle('favourite', v.favourite, v.favourite ? 'Favourite' : 'Mark favourite');
      favBtn.onclick = () => busy(favBtn, '', async () => { await call(`/v2/voice-library/${v.id}`, 'PUT', { favourite: !v.favourite }); await reload(); });
      const isNarr = defaultNarrator === v.id;
      const narrBtn = toggle('narrator', isNarr, isNarr ? 'Default narrator' : 'Make default narrator');
      narrBtn.onclick = () => busy(narrBtn, '', async () => { await call(`/v2/voice-library/${v.id}`, 'PUT', { default_narrator: !isNarr }); await reload(); if (onChange) onChange(); });
      const sample = h('button', { class: 'btn quiet', type: 'button' }, 'Play sample');
      sample.onclick = () => sampleFlow({ id: v.id }, st, holder);
      const edit = h('button', { class: 'btn quiet', type: 'button' }, 'Edit');
      edit.onclick = () => {
        editing = v.id;
        fill(Object.assign({}, v, { default_narrator: isNarr }));
        idIn.readOnly = true;
        formTitle.textContent = `Edit "${v.name}"`;
        saveBtn.textContent = 'Save changes';
        clearBtn.hidden = false;
        check.textContent = '';
        nameIn.focus();
      };
      const del = h('button', { class: 'btn quiet', type: 'button', 'aria-label': `Delete ${v.name}` }, 'Delete');
      del.onclick = () => busy(del, '', async () => {
        try { await call(`/v2/voice-library/${v.id}`, 'DELETE', {}); } catch (e) {
          if (!(e.status === 409 && e.data && e.data.needs_confirm)) throw e;
          const yes = await ask({ title: `Delete "${v.name}"?`, body: `${e.data.error} Those videos will open with a warning and need another voice for the role.`
            + ` (${e.data.used_by.slice(0, 4).join(', ')}${e.data.used_by.length > 4 ? ', ...' : ''})`, confirm: 'Delete anyway', danger: true });
          if (!yes) return;
          await call(`/v2/voice-library/${v.id}?confirm=1`, 'DELETE');
        }
        say(`Deleted "${v.name}".`);
        await reload();
        if (onChange) onChange();
      });
      const meta = [v.gender !== 'unknown' ? v.gender : '', v.age, (v.languages || []).join('/'), (v.tags || []).join(', ')].filter(Boolean).join(' · ');
      return h('li', { class: 'vl-row' },
        h('div', { class: 'vl-main' }, h('strong', {}, v.name), isNarr ? h('span', { class: 'tag' }, 'Default narrator') : null, v.favourite ? h('span', { class: 'tag gold' }, 'Favourite') : null,
          h('span', { class: 'muted small' }, meta), v.notes ? h('span', { class: 'muted small' }, v.notes) : null),
        h('div', { class: 'row gap' }, sample, edit, favBtn, narrBtn, del), holder, st);
    }) : [h('li', { class: 'muted' }, 'No saved voices yet. Add one below with its Voice ID.')]));
  };
  async function reload() {
    const r = await call('/v2/voice-library');
    voices = r.voices;
    defaultNarrator = r.default_narrator;
    paint();
  }

  const close = h('button', { class: 'btn primary', type: 'button', onclick: () => dlg.close() }, 'Done');
  dlg.addEventListener('close', () => dlg.remove());
  dlg.append(
    h('h2', { id: 'vl-title' }, 'My voices'),
    h('p', { class: 'muted' }, 'Add your ElevenLabs voices once. Every video is cast from them: each role gets a saved voice that fits, and a stock voice is never used while you have saved ones.'),
    status, list,
    h('section', { class: 'vl-form', 'aria-labelledby': 'vl-form-title' }, formTitle,
      h('div', { class: 'row gap end' }, lfield('Voice ID', idIn), lookBtn, formSample),
      check, sampleStatus, sampleHolder,
      h('div', { class: 'row gap' }, lfield('Name', nameIn), lfield('Gender', gender), lfield('Age', age)),
      h('div', { class: 'row gap' }, lfield('Languages', langs, 'Separate with commas.'), lfield('Tags', tags, 'For example narrator, funny, sad, villain.')),
      lfield('Notes', notes),
      h('div', { class: 'row gap' },
        h('label', { class: 'check', for: 'vl-fav' }, fav, ' Favourite'), h('label', { class: 'check', for: 'vl-narr' }, narr, ' Default narrator')),
      h('div', { class: 'modal-actions' }, clearBtn, saveBtn)),
    h('div', { class: 'modal-actions' }, close));
  document.body.append(dlg);
  dlg.showModal();
  try { await reload(); } catch (e) { say(e.message, true); }
  return dlg;
};

/* ---------------------------------------------------------------- run: make voices / design video as a job */
async function runJob(endpoint, body, onTick) {
  const { job_id } = await call(endpoint, 'POST', { ...body, async: true });
  for (;;) {
    const j = await call(`/status/${job_id}`);
    if (onTick) onTick(j);
    if (j.status === 'completed') return j.result;
    if (j.status === 'failed') {
      const err = new Error(j.error || 'The job failed.');
      err.job = j;
      throw err;
    }
    await sleep(350);
  }
}

/* Plain sentence for a failed voice/design job: which lines are safe, so running it again continues. */
function jobProblem(e) {
  const j = e.job || {};
  if (j.done_lines && j.stopped_at_line) {
    return `${e.message} Stopped at line ${j.stopped_at_line} of ${j.total_lines}. ${j.done_lines.length ? `Lines ${j.done_lines.join(', ')} are finished and kept, so ` : ''}running it again continues from there.`;
  }
  return e.message;
}

/* voices -> exact times -> every shot designed -> review. Refreshes the project and the vocabulary (new props and figures). */
async function runDesign(voice, onTick) {
  const res = await runJob(`/v2/projects/${S.pid}/design`, { voice }, onTick);
  setProject(res.project);
  S.thumbs = {}; S.thumbsKey = ''; S.shot = null;
  try { S.vocab = await call('/v2/vocab'); } catch { /* the old list still works */ }
  refreshAssets();
  return res;
}

/* ---------------------------------------------------------------- Voices for this video (Script screen) */
ST.voicePanel = function voicePanel() {
  const pid = S.pid;
  const hasEleven = !!(S.cfg && S.cfg.has_eleven_api_key);
  const m = { lib: { voices: [], default_narrator: '' }, doc: { voices: {}, narrator: '', refs: {}, narrator_ref: '', gap: 0.4, model: '', problems: [] }, extra: [] };
  const box = h('section', { class: 'voice-panel', 'aria-labelledby': 'vp-title' });
  const rowsBox = h('div', { class: 'vp-rows' });
  const info = h('p', { class: 'muted small', role: 'status', 'aria-live': 'polite' }, '');
  const costLine = h('p', { class: 'muted small', role: 'status', 'aria-live': 'polite' }, '');
  const progress = h('div', { class: 'progress', hidden: true }, h('span', { style: { width: '0%' } }));
  const jobNote = h('p', { class: 'muted small', role: 'status', 'aria-live': 'polite' }, '');
  const badge = saveBadge();
  const say = (el, t, bad) => { el.textContent = t; el.classList.toggle('error-text', !!bad); };

  const lineRoles = () => [...new Set((S.p.script ? S.p.script.lines : []).map((l) => l.role).filter(Boolean))];
  const roles = () => {
    const seen = new Map();
    [...Object.keys(m.doc.voices), ...lineRoles(), ...m.extra].forEach((r) => { if (r && !/^narrator$/i.test(r) && !seen.has(r.toLowerCase())) seen.set(r.toLowerCase(), r); });
    return [...seen.values()];
  };
  const libById = (id) => m.lib.voices.find((v) => v.id === id);
  const libByVoice = (vid) => m.lib.voices.find((v) => v.voice_id === vid);

  const docBody = () => ({ voices: m.doc.voices, refs: m.doc.refs, narrator: m.doc.narrator, narrator_ref: m.doc.narrator_ref, gap: m.doc.gap, model: m.doc.model });
  const save = debounce(async () => {
    badge.set('saving');
    try {
      const res = await call(`/v2/projects/${pid}/voices`, 'PUT', docBody());
      Object.assign(m.doc, { refs: res.refs || {}, narrator_ref: res.narrator_ref || '' });
      badge.set(save.pending() ? 'dirty' : 'saved');
      if (res.roles_changed) say(info, 'New roles were saved. Read the script again so their lines are given to them.');
      paintRows();
      paintCost();
    } catch (e) { badge.set('error'); say(info, e.message, true); }
  }, 500);
  const touch = () => { badge.set('dirty'); save(); };

  /* One row: a role (or the narrator), a saved voice to pick, and a Voice ID box for any other voice. */
  const voiceRow = (role, isNarrator) => {
    const cur = isNarrator ? m.doc.narrator : m.doc.voices[role] || '';
    const ref = isNarrator ? m.doc.narrator_ref : m.doc.refs[role];
    const libVoice = (ref && libById(ref)) || libByVoice(cur);
    const key = isNarrator ? 'narrator' : role.toLowerCase().replace(/[^a-z0-9]+/g, '-');
    const pick = select([['', m.lib.voices.length ? 'Choose from my voices' : 'No saved voices yet'], ...m.lib.voices.map((v) => [v.id, voiceLabel(v)])], libVoice ? libVoice.id : '',
      { id: `vp-pick-${key}`, class: 'select' });
    const idIn = h('input', { class: 'input', id: `vp-id-${key}`, value: cur, autocomplete: 'off', spellcheck: 'false', placeholder: 'or paste a Voice ID' });
    const set = (vid, lid) => {
      if (isNarrator) { m.doc.narrator = vid; m.doc.narrator_ref = lid || ''; }
      else { if (vid) m.doc.voices[role] = vid; else delete m.doc.voices[role]; if (lid) m.doc.refs[role] = lid; else delete m.doc.refs[role]; }
      touch();
    };
    pick.onchange = () => { const v = libById(pick.value); idIn.value = v ? v.voice_id : ''; idIn.setCustomValidity(''); set(v ? v.voice_id : '', v ? v.id : ''); };
    idIn.onchange = () => {
      const val = idIn.value.trim();
      if (val && !VOICE_ID_RE.test(val)) { say(info, `"${val.slice(0, 20)}" is not a Voice ID (5 to 64 letters, digits, - or _).`, true); idIn.setAttribute('aria-invalid', 'true'); return; }
      idIn.removeAttribute('aria-invalid');
      const v = libByVoice(val);
      pick.value = v ? v.id : '';
      set(val, v ? v.id : '');
    };
    const problem = m.doc.problems.find((p) => p.role === (isNarrator ? 'Narrator' : role));
    const state = problem ? problem.message
      : cur ? (libVoice ? `${libVoice.name}` : 'A voice that is not in your saved voices') : (m.lib.voices.length ? 'Needs a voice' : 'No voice yet: the default voice speaks');
    return h('div', { class: `vp-row${problem || !cur ? ' warn' : ''}` },
      h('label', { class: 'vp-role', for: `vp-pick-${key}` }, isNarrator ? 'Narrator' : role), pick,
      h('label', { class: 'sr-only', for: `vp-id-${key}` }, `Voice ID for ${isNarrator ? 'the narrator' : role}`), idIn,
      h('span', { class: 'vp-state small', role: 'status' }, state));
  };

  const paintRows = () => {
    rowsBox.replaceChildren(voiceRow('Narrator', true), ...roles().map((r) => voiceRow(r, false)));
  };

  /* ---- cost */
  const voiceChoice = () => (hasEleven ? `eleven:${m.doc.narrator || 'auto'}` : 'estimate');
  const paintCost = async () => {
    if (!hasEleven) { say(costLine, 'Add an ElevenLabs key in Settings to make voices. Without it the plan uses estimated times.'); return; }
    try {
      const v = await call(`/v2/projects/${pid}/voice-estimate`, 'POST', { voice: voiceChoice() });
      say(costLine, `${plural(v.total_characters, 'character')} to speak, about ${v.estimated_credits} credits (${v.cached_characters} already made and saved).`);
    } catch (e) { say(costLine, e.message, true); }
  };

  /* ---- make voices / design video */
  const flush = async () => { if (save.pending()) { save.cancel(); const r = await call(`/v2/projects/${pid}/voices`, 'PUT', docBody()); Object.assign(m.doc, { refs: r.refs || {}, narrator_ref: r.narrator_ref || '' }); } if (S.leave) await S.leave(); };
  const tick = (j) => { progress.hidden = false; progress.firstChild.style.width = `${j.progress || 0}%`; say(jobNote, j.message || ''); };
  const finish = () => { progress.hidden = true; };

  const pickBtn = h('button', { class: 'btn quiet', type: 'button', disabled: true }, 'Pick voices for me');
  pickBtn.onclick = () => busy(pickBtn, 'Choosing...', async () => {
    const r = await call(`/v2/projects/${pid}/voices/cast`, 'POST', { roles: ['Narrator', ...roles()], apply: true });
    await load();
    const left = r.needs_voice.length;
    say(info, [r.warnings.join(' '), left ? '' : 'Every role has a voice from your library.', r.roles_changed ? 'Read the script again so new roles get their lines.' : ''].filter(Boolean).join(' '), left > 0);
  });
  const makeBtn = h('button', { class: 'btn', type: 'button' }, 'Make voices');
  makeBtn.onclick = () => busy(makeBtn, 'Making voices...', async () => {
    await flush();
    say(jobNote, 'Starting...');
    try {
      const t = await runJob(`/v2/projects/${pid}/timing`, { voice: voiceChoice() }, tick);
      say(jobNote, `Voices are ready: ${plural(t.lines.length, 'line')}, ${t.total.toFixed(1)} seconds. ${t.characters ? `${t.characters.new} new characters used, ${t.characters.cached} reused.` : ''}`);
      await refreshProject();
    } catch (e) { say(jobNote, jobProblem(e), true); } finally { finish(); }
  });
  const designBtn = h('button', { class: 'btn primary', type: 'button' }, 'Design video');
  designBtn.onclick = () => busy(designBtn, 'Designing...', async () => {
    await flush();
    say(jobNote, 'Starting...');
    try {
      const res = await runDesign(voiceChoice(), tick);
      finish();
      toast(res.used_ai_director ? 'Every shot is designed. Check them, then render.' : 'Shots planned with the simple planner. See the notes on the scenes screen.');
      (res.warnings || []).slice(0, 3).forEach((w) => toast(w));
      go('scenes');
    } catch (e) { finish(); say(jobNote, jobProblem(e), true); }
  });
  const addRole = h('input', { class: 'input', id: 'vp-newrole', maxLength: 40, placeholder: 'Role name, for example Girl' });
  const addBtn = h('button', { class: 'btn quiet', type: 'button' }, 'Add role');
  addBtn.onclick = () => {
    const r = addRole.value.trim();
    if (!r) { addRole.focus(); return; }
    if (!roles().some((x) => x.toLowerCase() === r.toLowerCase()) && !/^narrator$/i.test(r)) m.extra.push(r);
    addRole.value = '';
    paintRows();
  };

  async function load() {
    const [lib, doc] = await Promise.all([call('/v2/voice-library'), call(`/v2/projects/${pid}/voices`)]);
    m.lib = lib;
    m.doc = Object.assign({ voices: {}, refs: {}, narrator: '', narrator_ref: '', gap: 0.4, model: '', problems: [] }, doc, { problems: doc.problems || [], refs: doc.refs || {} });
    pickBtn.disabled = !lib.voices.length;
    say(info, lib.voices.length ? '' : 'You have no saved voices yet. Use the microphone button at the top to add your ElevenLabs voices by Voice ID.');
    paintRows();
    paintCost();
  }

  const mine = h('button', { class: 'btn quiet', type: 'button', onclick: () => ST.openVoices(() => load()) }, 'My voices');
  box.append(
    h('div', { class: 'row between' }, h('h2', { id: 'vp-title' }, 'Voices for this video'), h('div', { class: 'row gap center' }, badge, mine)),
    h('p', { class: 'muted small' }, 'Pick which saved voice speaks each role, or paste any Voice ID. Lines with no role are spoken by the narrator. Studio makes each line once and keeps it, so a render never pays twice.'),
    rowsBox,
    h('div', { class: 'row gap end' }, h('div', { class: 'field' }, h('label', { class: 'field-label', for: 'vp-newrole' }, 'Another role'), addRole), addBtn, pickBtn),
    info, costLine,
    h('div', { class: 'row gap center' }, makeBtn, designBtn),
    progress, jobNote);
  badge.set('idle');
  load().catch((e) => say(info, e.message, true));
  return box;
};
