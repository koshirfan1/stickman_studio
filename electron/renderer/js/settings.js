'use strict';
/* Settings drawer: AI providers, Gemini keys and the ElevenLabs key. Whisper models and the rest stay in the Classic editor. */

ST.openSettings = function openSettings() {
  const c = S.cfg || {};
  let provider = c.provider || 'claude';
  const key = (placeholder) => h('input', { class: 'input', type: 'password', autocomplete: 'off', placeholder });
  const claudeKey = key(c.has_api_key ? `Saved ${c.api_key_masked}. Paste a new key to replace it.` : 'sk-ant-...');
  const claudeModel = h('input', { class: 'input', value: c.model || '' });
  const groqKey = key(c.has_groq_api_key ? `${c.groq_key_count} saved. Paste another key to add it.` : 'gsk_...');
  const groqModel = h('input', { class: 'input', value: c.groq_model || '' });
  const ollamaUrl = h('input', { class: 'input', value: c.ollama_url || 'http://localhost:11434' });
  const ollamaModel = h('input', { class: 'input', value: c.ollama_model || '' });
  const elevenKey = key(c.has_eleven_api_key ? `${c.eleven_key_count} saved. Paste another key to add it.` : 'Optional. Adds ElevenLabs voices to Audio.');
  const gemKey = key('AIza... Paste one or more keys.');
  const gemModel = h('input', { class: 'input', value: c.gemini_model || '', placeholder: 'gemini-flash-latest' });
  const gemList = h('div', { class: 'key-list', 'aria-label': 'Saved Gemini keys' });
  const gemResult = h('div', { role: 'status' });
  const showGemKeys = (cfg) => {
    const masked = (cfg && cfg.gemini_keys_masked) || [];
    gemKey.placeholder = masked.length ? `${masked.length} saved. Paste another key to add it.` : 'AIza... Paste one or more keys.';
    gemList.replaceChildren(...masked.map((label, i) => {
      const rm = h('button', { class: 'btn quiet', type: 'button', 'aria-label': `Remove Gemini key ${i + 1}` }, 'Remove');
      rm.onclick = () => busy(rm, 'Removing...', async () => {
        S.cfg = await call('/config', 'POST', { remove_gemini_key_index: i });
        showGemKeys(S.cfg);
        toast('Gemini key removed.');
      });
      return h('div', { class: 'key-row' }, h('code', {}, `Key ${i + 1}: ${label}`), rm);
    }));
  };
  const gemAdd = h('button', { class: 'btn quiet', type: 'button' }, 'Add key');
  gemAdd.onclick = () => busy(gemAdd, 'Adding...', async () => {
    const v = gemKey.value.trim();
    if (!v) { toast('Paste a Gemini key first.', 'error'); return; }
    S.cfg = await call('/config', 'POST', { gemini_api_key: v });
    gemKey.value = '';
    showGemKeys(S.cfg);
    toast('Gemini key added.');
  });
  const gemTest = h('button', { class: 'btn quiet', type: 'button' }, 'Test Gemini keys');
  gemTest.onclick = () => busy(gemTest, 'Testing...', async () => {
    gemResult.replaceChildren();
    const b = { gemini_model: gemModel.value };
    if (gemKey.value.trim()) b.gemini_api_key = gemKey.value.trim();
    try {
      const r = await call('/gemini/test', 'POST', b);
      gemResult.append(
        h('p', { class: 'small' }, `${r.working} of ${plural(r.keys.length, 'key')} work (${r.model}).`),
        ...r.keys.map((k, i) => h('p', { class: k.ok ? 'muted small' : 'error-text small' }, `Key ${i + 1} ${k.key}: ${k.ok ? 'works' : String(k.error).split('\n')[0]}`)));
    } catch (e) { gemResult.append(h('p', { class: 'error-text small' }, e.message)); }
  });
  const panes = {
    claude: h('div', {}, field('Claude API key', claudeKey), field('Model', claudeModel)),
    groq: h('div', {}, field('Groq API key', groqKey, { hint: 'Free keys work. Add several and Studio rotates when one runs out.' }), field('Model', groqModel)),
    gemini: h('div', {}, field('Gemini model', gemModel, { hint: 'Gemini plans scripts and scenes. If it fails or reaches quota, Studio tries your saved Groq keys.' })),
    ollama: h('div', {}, field('Ollama address', ollamaUrl), field('Model', ollamaModel, { hint: 'Small local models often struggle with Roman Urdu. Claude or Groq give better scenes.' })),
  };
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'AI provider' },
    [['claude', 'Claude'], ['groq', 'Groq'], ['gemini', 'Gemini + Groq fallback'], ['ollama', 'Ollama, on this computer']].map(([id, label]) => h('button', { class: 'seg-btn', type: 'button', 'data-p': id, onclick: () => setP(id) }, label)));
  const setP = (id) => {
    provider = id;
    $$('.seg-btn', seg).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.p === id)));
    Object.entries(panes).forEach(([k, el]) => { el.hidden = k !== id; });
  };
  const result = h('p', { class: 'muted small', role: 'status' }, '');
  const body = () => {
    const b = { provider, model: claudeModel.value, groq_model: groqModel.value, gemini_model: gemModel.value, ollama_url: ollamaUrl.value, ollama_model: ollamaModel.value };
    if (claudeKey.value.trim()) b.api_key = claudeKey.value.trim();
    if (groqKey.value.trim()) b.groq_api_key = groqKey.value.trim();
    if (gemKey.value.trim()) b.gemini_api_key = gemKey.value.trim();
    if (elevenKey.value.trim()) b.eleven_api_key = elevenKey.value.trim();
    return b;
  };
  const test = h('button', { class: 'btn quiet', type: 'button' }, 'Test connection');
  test.onclick = () => busy(test, 'Testing...', async () => {
    result.className = 'muted small';
    try { const r = await call('/ai/test', 'POST', body()); result.textContent = `Connected. The AI replied: ${r.reply}`; }
    catch (e) { result.textContent = e.message; result.className = 'error-text small'; }
  });
  const saveBtn = h('button', { class: 'btn primary', type: 'button' }, 'Save settings');
  const dlg = h('dialog', { class: 'drawer', 'aria-label': 'Settings' },
    h('div', { class: 'drawer-head' }, h('h2', {}, 'Settings'), h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close settings', onclick: () => dlg.close() }, icon('close'))),
    h('h3', {}, 'AI for scripts and scenes'), seg, panes.claude, panes.groq, panes.gemini, panes.ollama,
    h('div', { class: 'row gap center' }, test), result,
    h('h3', {}, 'Gemini keys (planning and props)'),
    h('p', { class: 'muted small' }, 'Gemini can plan scripts and scenes, and draw missing props. When planning hits a Gemini error or quota, Studio falls back to your saved Groq keys. Free keys from aistudio.google.com/apikey work.'),
    gemList, field('API key', gemKey),
    h('div', { class: 'row gap center' }, gemAdd, gemTest), gemResult,
    field('Model', gemModel, { hint: 'Leave empty for gemini-flash-latest.' }),
    h('h3', {}, 'ElevenLabs voices'), field('API key', elevenKey),
    h('p', { class: 'muted small' }, 'Keys are stored on this computer and never shown in full.'),
    h('div', { class: 'drawer-foot' },
      h('a', { class: 'link', href: 'classic.html' }, 'More options in the Classic editor'), saveBtn));
  saveBtn.onclick = () => busy(saveBtn, 'Saving...', async () => {
    S.cfg = await call('/config', 'POST', body());
    toast('Settings saved.');
    dlg.close();
    if (!S.pid) renderWork(); else if (S.step === 'script' || S.step === 'scenes') renderWork();
  });
  dlg.addEventListener('close', () => dlg.remove());
  dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
  document.body.append(dlg);
  setP(provider);
  showGemKeys(c);
  dlg.showModal();
};
