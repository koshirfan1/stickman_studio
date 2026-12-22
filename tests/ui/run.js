'use strict';
/* Runs the Studio screens (electron/renderer) in jsdom against the REAL Flask backend with fake voices and a fake AI
   (tests/ui/server.py). It drives the screens the way a person does: My voices, Voices for this video, Make voices, Design video,
   the shot cards with moving props. Run:  cd tests/ui && npm install && npm test   (or python -m unittest tests.test_ui) */
const { JSDOM } = require('jsdom');
const http = require('http');
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const { spawn } = require('child_process');

const ROOT = path.resolve(__dirname, '..', '..');
const RENDERER = path.join(ROOT, 'electron', 'renderer');
const SCRIPT = [
  'Khelne ko wo toh... cricket ya kabaddi bhi khel sakti thi,',
  'lekin uski himmat toh dekho...',
  'ke tumhare dil ke sath... khel gayi.',
].join('\n');
const NARR = 'VoiceNarr123';
const GIRL = 'VoiceGirl123';
const MAA = 'VoiceMaa1234';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let passed = 0;

async function waitFor(fn, what, ms = 20000) {
  const end = Date.now() + ms;
  let last;
  for (;;) {
    try { const v = await fn(); if (v) return v; } catch (e) { last = e; }
    if (Date.now() > end) throw new Error(`Timed out waiting for ${what}${last ? ` (${last.message})` : ''}`);
    await sleep(40);
  }
}
let seeWindow = null;                       // set once the page exists: a failure then also shows what the person would see
async function check(name, fn) {
  try { await fn(); passed += 1; console.log(`ok - ${name}`); } catch (e) {
    console.log(`not ok - ${name}\n  ${e.stack || e}`);
    if (seeWindow) {
      const d = seeWindow.document;
      const say = (sel) => [...d.querySelectorAll(sel)].map((x) => x.textContent.replace(/\s+/g, ' ').trim().slice(0, 200));
      console.log('  toasts:', JSON.stringify(say('.toast')), '\n  open dialogs:', JSON.stringify(say('dialog[open]')));
    }
    throw e;
  }
}

function startBackend() {
  return new Promise((resolve, reject) => {
    const py = spawn(process.env.PYTHON || 'python3', [path.join(__dirname, 'server.py')], { cwd: ROOT, stdio: ['ignore', 'pipe', 'inherit'] });
    let buf = '';
    py.stdout.on('data', (d) => {
      buf += d;
      const line = buf.split('\n')[0];
      if (buf.includes('\n')) { try { resolve({ py, ...JSON.parse(line) }); } catch (e) { reject(e); } }
    });
    py.on('exit', (c) => reject(new Error(`the test backend exited early (${c})`)));
  });
}

function startStatic() {
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2' };
  const srv = http.createServer((req, res) => {
    const file = path.join(RENDERER, decodeURIComponent(req.url.split('?')[0]).replace(/^\/+/, '') || 'index.html');
    if (!file.startsWith(RENDERER) || !fs.existsSync(file)) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': types[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((r) => srv.listen(0, '127.0.0.1', () => r(srv)));
}

function pythonRequest(port) {
  return (endpoint, method = 'GET', body) => new Promise((resolve, reject) => {
    const payload = body !== undefined && body !== null ? JSON.stringify(body) : null;        // as electron/main.js does
    const req = http.request(`http://127.0.0.1:${port}${endpoint}`, { method, headers: { 'Content-Type': 'application/json', ...(payload !== null ? { 'Content-Length': Buffer.byteLength(payload) } : {}) } }, (res) => {
      let data = '';
      res.on('data', (c) => (data += c));
      res.on('end', () => { try { resolve({ status: res.statusCode, data: JSON.parse(data) }); } catch { resolve({ status: res.statusCode, data }); } });
    });
    req.on('error', reject);
    if (payload !== null) req.write(payload);
    req.end();
  });
}

(async () => {
  const be = await startBackend();
  const stat = await startStatic();
  const api = pythonRequest(be.port);
  let dom;
  try {
    dom = await JSDOM.fromURL(`http://127.0.0.1:${stat.address().port}/index.html`, {
      runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true,
      beforeParse(window) {
        window.__alerts = [];
        window.alert = (m) => { window.__alerts.push(m); };
        window.api = { pythonRequest: api, health: () => api('/health', 'GET') };
        const Dialog = window.HTMLDialogElement;
        Dialog.prototype.showModal = function showModal() { this.setAttribute('open', ''); this.returnValue = ''; };
        Dialog.prototype.close = function close(v) { if (v !== undefined) this.returnValue = v; this.removeAttribute('open'); this.dispatchEvent(new window.Event('close')); };
        window.Element.prototype.scrollIntoView = function scrollIntoView() {};
      },
    });
    const { window } = dom;
    seeWindow = window;
    const { document } = window;
    const $ = (sel, root = document) => root.querySelector(sel);
    const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
    const byText = (sel, text, root = document) => $$(sel, root).find((e) => e.textContent.trim() === text);
    const fire = (el, type) => el.dispatchEvent(new window.Event(type, { bubbles: true }));
    const click = (el) => { assert(el, 'element to click is missing'); el.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true })); };
    const type = (el, value) => { assert(el, 'input is missing'); el.value = value; fire(el, 'input'); fire(el, 'change'); };
    const dialog = () => $('dialog[open]');
    const txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const S = () => window.eval('S');            // S is a top-level const of the app: reachable by eval, not as window.S
    const project = async () => (await api(`/v2/projects/${S().pid}`, 'GET')).data;

    await waitFor(() => $('#status-text') && $('#status-text').textContent === 'Engine ready', 'the engine');

    /* ---------------------------------------------------------------- My voices */
    await check('My voices opens from the top bar and starts empty', async () => {
      click($('#btn-voices'));
      const dlg = await waitFor(() => $('dialog.voices-dialog[open]'), 'the My voices dialog');
      await waitFor(() => /No saved voices yet/.test(txt(dlg)), 'the empty list');
    });
    await check('a Voice ID that is not an id never reaches the network', async () => {
      type($('#vl-voiceid'), 'x');
      click(byText('button', 'Look up'));
      assert(/5 to 64/.test(txt($('#vl-voiceid').closest('.vl-form'))));
    });
    await check('adding by Voice ID fills the form from ElevenLabs and saves it as the default narrator', async () => {
      type($('#vl-voiceid'), NARR);
      click(byText('button', 'Look up'));
      await waitFor(() => $('#vl-name').value === 'Adeel', 'the looked-up name');
      assert.strictEqual($('#vl-gender').value, 'male');
      assert.strictEqual($('#vl-age').value, 'adult');
      assert(/narrator/.test($('#vl-tags').value));
      assert(/Found "Adeel"/.test(txt($('.vl-form'))));
      $('#vl-narr').checked = true;
      click(byText('button', 'Save voice'));
      await waitFor(() => $$('.vl-row').length === 1, 'the saved voice');
      assert(/Default narrator/.test(txt($('.vl-row'))));
      assert.strictEqual($('#vl-voiceid').value, '', 'the form is empty again');
    });
    await check('what ElevenLabs does not say is left for the person to check, and corrections are saved', async () => {
      type($('#vl-voiceid'), GIRL);
      click(byText('button', 'Look up'));
      await waitFor(() => $('#vl-name').value === 'Zara', 'Zara');
      type($('#vl-age'), 'child');
      click(byText('button', 'Save voice'));
      await waitFor(() => $$('.vl-row').length === 2, 'two voices');
      const v = (await api('/v2/voice-library', 'GET')).data.voices.find((x) => x.name === 'Zara');
      assert.strictEqual(v.age, 'child');
      assert.strictEqual(v.gender, 'female');
    });
    await check('a voice that cannot be looked up still saves by hand, and says why', async () => {
      type($('#vl-voiceid'), MAA);
      click(byText('button', 'Look up'));
      await waitFor(() => /still save the voice/.test(txt($('.vl-form'))), 'the failed lookup message');
      assert(/not found/i.test(txt($('.vl-form'))));
      assert.strictEqual($('#vl-name').value, '');
      click(byText('button', 'Save voice'));
      await waitFor(() => /Give the voice a name/.test(txt(dialog())), 'the name is required');
      type($('#vl-name'), 'Maa');
      type($('#vl-gender'), 'female');
      click(byText('button', 'Save voice'));
      await waitFor(() => $$('.vl-row').length === 3, 'three voices');
    });
    await check('Play sample shows the cost first, then plays, and the second time costs nothing', async () => {
      const row = $$('.vl-row').find((r) => /Adeel/.test(r.textContent));
      click(byText('button', 'Play sample', row));
      await waitFor(() => /uses your ElevenLabs credits/.test(txt(row)), 'the cost message');
      assert(!$('audio', row), 'nothing is made before the person says yes');
      click(byText('button', 'Make the sample', row));
      await waitFor(() => $('audio', row), 'the audio player');
      assert(/Made a sample/.test(txt(row)));
      click(byText('button', 'Play sample', row));
      await waitFor(() => /no credits used/.test(txt(row)), 'the cached sample');
    });
    await check('favourite can be marked', async () => {
      const row = $$('.vl-row').find((r) => /Zara/.test(r.textContent));
      click(byText('button', 'Mark favourite', row));
      await waitFor(() => /Favourite/.test(txt($$('.vl-row').find((r) => /Zara/.test(r.textContent)))), 'the favourite tag');
    });
    await check('every control of the dialog has a label', async () => {
      const bad = $$('input, select, textarea', dialog()).filter((e) => !(e.labels && e.labels.length) && !e.getAttribute('aria-label'));
      assert.deepStrictEqual(bad.map((e) => e.id || e.outerHTML.slice(0, 60)), []);
    });
    click(byText('button', 'Done', dialog()));
    await waitFor(() => !dialog(), 'the dialog to close');

    /* ---------------------------------------------------------------- a project and its voices */
    await check('a script becomes a project with a Voices for this video panel', async () => {
      type($('textarea.big'), SCRIPT);
      click(byText('button', 'Start project'));
      await waitFor(() => $('.voice-panel'), 'the voice panel');
      await waitFor(() => $('#vp-pick-narrator') && $('#vp-pick-narrator').options.length === 4, 'the saved voices in the narrator list');
    });
    await check('choosing a saved voice for the narrator fills its Voice ID and is saved as a reference', async () => {
      const pick = $('#vp-pick-narrator');
      const adeel = [...pick.options].find((o) => /Adeel/.test(o.textContent));
      type(pick, adeel.value);
      assert.strictEqual($('#vp-id-narrator').value, NARR);
      await waitFor(async () => { const v = (await api(`/v2/projects/${S().pid}/voices`, 'GET')).data; return v.narrator === NARR && /^vl-/.test(v.narrator_ref); }, 'the voices to be saved');
      await waitFor(() => /characters to speak/.test(txt($('.voice-panel'))), 'the cost line');
    });
    await check('a Voice ID typed by hand is checked, and a bad one is refused in the page', async () => {
      type($('#vp-id-narrator'), 'no spaces!');
      await waitFor(() => /is not a Voice ID/.test(txt($('.voice-panel'))), 'the message');
      assert.strictEqual($('#vp-id-narrator').getAttribute('aria-invalid'), 'true');
      type($('#vp-id-narrator'), NARR);
      await waitFor(() => !$('#vp-id-narrator').getAttribute('aria-invalid'), 'the id to be accepted again');
    });
    await check('Make voices shows progress and says how many lines are ready', async () => {
      click(byText('button', 'Make voices'));
      await waitFor(() => /Voices are ready: 3 lines/.test(txt($('.voice-panel'))), 'the voices', 30000);
      const t = (await api(`/v2/projects/${S().pid}/timing`, 'GET')).data;
      assert.strictEqual(t.source, 'voices');
      assert.strictEqual(t.lines.length, 3);
    });

    /* ---------------------------------------------------------------- Design video -> the shot cards */
    await check('Design video designs every shot and opens the scenes with their cards', async () => {
      click(byText('button', 'Design video'));
      await waitFor(() => $$('.strip .frame').length === 3, 'three shots in the strip', 60000);
      assert(S().step === 'scenes');
      const p = await project();
      assert.strictEqual(p.steps.shots.status, 'done');
      assert.deepStrictEqual(p.shots.shots.map((s) => s.weather), ['clear', 'clear', 'rain']);
    });
    await check('a shot card shows why, the mouths-still switch and the poses', async () => {
      await waitFor(() => $('.editor .why'), 'the why line');
      assert(/swings a bat/.test(txt($('.editor .why'))));
      assert.strictEqual($('#shot-talk').checked, false);
      assert(!$('#shot-pose').disabled);
    });
    await check('moving props show what they do, in plain words', async () => {
      click($$('.strip .frame')[2]);
      await waitFor(() => $$('.placed-row').length === 3, 'three placed props in shot 3');
      const all = txt($('.placed'));
      assert(/moves from/.test(all), all);
      assert(/gets smaller, to 50%/.test(all), all);
      assert(/changes into/.test(all), all);
      assert(/in the air/.test(all), all);
    });
    await check('a placed prop can be resized and removed, and the plan is saved', async () => {
      const before = await project();
      const heightInput = $('.placed-row input[id^="ph-"]');
      type(heightInput, '0.2');
      await waitFor(async () => { const p = await project(); return p.shots.shots[2].props.some((o) => o.height === 0.2); }, 'the new height to be saved');
      click($('.placed-row button[aria-label^="Remove"]'));
      await waitFor(() => $$('.placed-row').length === 2, 'a placed prop to be gone');
      await waitFor(async () => (await project()).shots.shots[2].props.length === before.shots.shots[2].props.length - 1, 'the removal to be saved');
      assert.strictEqual($('#shot-talk').checked, false, 'editing props keeps the mouths still');
    });
    await check('switching the mouths on is saved', async () => {
      click($$('.strip .frame')[0]);
      await waitFor(() => $('#shot-talk'), 'the editor');
      $('#shot-talk').checked = true;
      fire($('#shot-talk'), 'change');
      await waitFor(async () => (await project()).shots.shots[0].talk === true, 'talk true to be saved');
    });
    await check('every control of the new screens has a label', async () => {
      const bad = $$('.placed input, .placed select, #shot-talk, #shot-pose').filter((e) => !(e.labels && e.labels.length) && !e.getAttribute('aria-label'));
      assert.deepStrictEqual(bad.map((e) => e.id), []);
    });

    /* ---------------------------------------------------------------- Comedy mode: sounds, effects, a sign, the switches */
    await check('a shot card can add and remove sound effects, and a time outside the shot is refused', async () => {
      click($$('.strip .frame')[1]);
      await waitFor(() => $('.comedy-box'), 'the comedy box');
      const win = S().p.windows['s02'];
      assert(win && win[1] > win[0], 'the shot window is known once the voices exist');
      assert(/on screen from/.test(txt($('.comedy-box'))));
      type($('#sfx-pick-s02'), 'boing');
      type($('#sfx-at-s02'), String(win[1] + 5));
      click(byText('button', 'Add sound', $('.comedy-box')));
      await waitFor(() => /outside this shot/.test(txt($('.toast'))), 'the refusal');
      assert(!(await project()).shots.shots[1].sfx, 'nothing was saved');
      const at = Math.round((win[0] + 0.3) * 100) / 100;
      type($('#sfx-at-s02'), String(at));
      click(byText('button', 'Add sound', $('.comedy-box')));
      await waitFor(async () => { const c = (await project()).shots.shots[1].sfx; return c && c.length === 1 && c[0].id === 'boing' && c[0].at === at; }, 'the sound to be saved');
      assert($$('.chip.cue').some((c) => /Boing at/.test(c.textContent)));
      click($$('.chip.cue').find((c) => /Boing/.test(c.textContent)));
      await waitFor(async () => !(await project()).shots.shots[1].sfx, 'the sound to be removed');
    });
    await check('camera effects and pop-up words are added, validated and saved', async () => {
      const win = S().p.windows['s02'];
      const at = Math.round((win[0] + 0.4) * 100) / 100;
      type($('#fx-pick-s02'), 'punch');
      type($('#fx-at-s02'), String(at));
      click(byText('button', 'Add effect', $('.comedy-box')));
      await waitFor(async () => { const f = (await project()).shots.shots[1].fx; return f && f[0].type === 'punch'; }, 'the punch to be saved');
      type($('#fx-pick-s02'), 'label');
      assert(!$('#fx-text-s02').closest('.field').hidden, 'the words box appears for pop-up words');
      click(byText('button', 'Add effect', $('.comedy-box')));
      await waitFor(() => /need 1 to 24/.test(txt($('.toast'))), 'the empty words are refused');
      type($('#fx-text-s02'), 'WAIT WHAT?');
      click(byText('button', 'Add effect', $('.comedy-box')));
      await waitFor(async () => (await project()).shots.shots[1].fx.some((f) => f.type === 'label' && f.text === 'WAIT WHAT?'), 'the words to be saved');
      assert($$('.chip.cue').some((c) => /Words/.test(c.textContent) && /WAIT WHAT\?/.test(c.textContent)));
    });
    await check('a sign is added as a prop with its words, listed with the other placed props, and removed again', async () => {
      type($('#sign-text-s02'), 'SALE');
      click(byText('button', 'Add sign', $('.comedy-box')));
      await waitFor(async () => (await project()).shots.shots[1].props.some((o) => o.id === 'prop.sign' && o.text === 'SALE'), 'the sign to be saved');
      await waitFor(() => /Sign: \u201cSALE\u201d/.test(txt($('.placed'))), 'the sign in the list');
      click($('.placed-row button[aria-label="Remove the sign SALE"]'));
      await waitFor(async () => !(await project()).shots.shots[1].props.some((o) => o.id === 'prop.sign'), 'the sign to be removed');
    });
    await check('the render says the effects, and the controls of the comedy box have labels', async () => {
      const bad = $$('.comedy-box input, .comedy-box select').filter((e) => !(e.labels && e.labels.length) && !e.getAttribute('aria-label'));
      assert.deepStrictEqual(bad.map((e) => e.id), []);
      assert.deepStrictEqual($$('.comedy-box button.chip').filter((b) => !b.getAttribute('aria-label')).length, 0);
    });
    /* ---------------------------------------------------------------- Look: faces, hands and light */
    await check('a shot card can add and remove a face change; a time outside the shot is refused', async () => {
      await waitFor(() => $('.look-box'), 'the look box');
      const win = S().p.windows['s02'];
      type($('#expression-pick-s02'), 'angry');
      type($('#expression-at-s02'), String(win[1] + 5));
      click(byText('button', 'Add face', $('.look-box')));
      await waitFor(() => /outside this shot/.test(txt($('.toast'))), 'the refusal');
      assert(!(await project()).shots.shots[1].expression, 'nothing was saved');
      const at = Math.round((win[0] + 0.3) * 100) / 100;
      type($('#expression-at-s02'), String(at));
      click(byText('button', 'Add face', $('.look-box')));
      await waitFor(async () => { const e = (await project()).shots.shots[1].expression; return e && e.length === 1 && e[0].face === 'angry' && e[0].at === at; }, 'the face to be saved');
      assert($$('.look-box .chip.cue').some((c) => /Angry at/.test(c.textContent)));
      click($$('.look-box .chip.cue').find((c) => /Angry/.test(c.textContent)));
      await waitFor(async () => !(await project()).shots.shots[1].expression, 'the face to be removed');
    });
    await check('hand poses are added and saved', async () => {
      const win = S().p.windows['s02'];
      const at = Math.round((win[0] + 0.4) * 100) / 100;
      type($('#gesture-pick-s02'), 'point');
      type($('#gesture-at-s02'), String(at));
      click(byText('button', 'Add pose', $('.look-box')));
      await waitFor(async () => { const g = (await project()).shots.shots[1].gesture; return g && g[0].pose === 'point' && g[0].at === at; }, 'the pose to be saved');
      click($$('.look-box .chip.cue').find((c) => /Point/.test(c.textContent)));
      await waitFor(async () => !(await project()).shots.shots[1].gesture, 'the pose to be removed');
    });
    await check('light: a TV source and the darkness are validated and saved, and light can be removed again', async () => {
      type($('#light-kind-s02'), 'tv');
      type($('#light-x-s02'), '3');
      click(byText('button', 'Add light', $('.look-box')));
      await waitFor(() => /Across must be a number from 0 to 1/.test(txt($('.toast'))), 'the bad number to be refused');
      assert(!(await project()).shots.shots[1].light, 'nothing was saved');
      type($('#light-x-s02'), '0.7'); type($('#light-y-s02'), '0.4');
      click(byText('button', 'Add light', $('.look-box')));
      await waitFor(async () => { const l = (await project()).shots.shots[1].light; return l && l.sources && l.sources[0].kind === 'tv' && l.sources[0].x === 0.7; }, 'the light to be saved');
      type($('#light-dark-s02'), '0.5');
      click(byText('button', 'Set darkness', $('.look-box')));
      await waitFor(async () => (await project()).shots.shots[1].light.dark === 0.5, 'the darkness to be saved');
      click($$('.look-box .chip.cue').find((c) => /Tv at/.test(c.textContent)));
      await waitFor(async () => { const l = (await project()).shots.shots[1].light; return l && !l.sources && l.dark === 0.5; }, 'the source to be removed');
      type($('#light-dark-s02'), '');
      click(byText('button', 'Set darkness', $('.look-box')));
      await waitFor(async () => !(await project()).shots.shots[1].light, 'all light to be removed');
    });
    await check('the controls of the look box have labels and its chips say what they remove', async () => {
      const bad = $$('.look-box input, .look-box select').filter((e) => !(e.labels && e.labels.length) && !e.getAttribute('aria-label'));
      assert.deepStrictEqual(bad.map((e) => e.id), []);
      assert.deepStrictEqual($$('.look-box button.chip').filter((b) => !b.getAttribute('aria-label')).length, 0);
    });
    await check('the Brief has an Expressive faces switch that is saved and shown again', async () => {
      window.eval("go('brief')");
      await waitFor(() => $('#brief-faces'), 'the brief');
      assert.strictEqual($('#brief-faces').checked, false);
      $('#brief-faces').checked = true; fire($('#brief-faces'), 'change');
      click(byText('button', 'Save brief'));
      await waitFor(async () => (await project()).brief.faces === 'expressive' && S().p.brief.faces === 'expressive', 'the faces switch to be saved');
      window.eval("go('brief')");
      await waitFor(() => $('#brief-faces') && $('#brief-faces').checked, 'the switch to show on');
      assert(($('#brief-faces').labels || []).length > 0, 'it has a label');
      $('#brief-faces').checked = false; fire($('#brief-faces'), 'change');
      click(byText('button', 'Save brief'));
      await waitFor(async () => (await project()).brief.faces === 'natural' && S().p.brief.faces === 'natural', 'the switch to go off');
    });
    await check('the Brief has a Keep the furniture the same switch that is off by default, saved and shown again', async () => {
      window.eval("go('brief')");
      await waitFor(() => $('#brief-setlock'), 'the brief');
      assert.strictEqual($('#brief-setlock').checked, false);
      assert(($('#brief-setlock').labels || []).length > 0, 'it has a label');
      $('#brief-setlock').checked = true; fire($('#brief-setlock'), 'change');
      click(byText('button', 'Save brief'));
      await waitFor(async () => (await project()).brief.set_lock === true && S().p.brief.set_lock === true, 'the switch to be saved');
      window.eval("go('brief')");
      await waitFor(() => $('#brief-setlock') && $('#brief-setlock').checked, 'the switch to show on');
      $('#brief-setlock').checked = false; fire($('#brief-setlock'), 'change');
      click(byText('button', 'Save brief'));
      await waitFor(async () => (await project()).brief.set_lock === false, 'the switch to go off');
    });
    await check('the Brief has a Comedy switch that sets the style, and clearing it goes back to a normal style', async () => {
      window.eval("go('brief')");
      await waitFor(() => $('#brief-comedy'), 'the brief');
      const before = (await project()).brief.style;
      assert.strictEqual(before, 'Storytelling');
      assert.strictEqual($('#brief-comedy').checked, false);
      $('#brief-comedy').checked = true; fire($('#brief-comedy'), 'change');
      click(byText('button', 'Save brief'));
      await waitFor(async () => (await project()).brief.style === 'comedy' && S().p.brief.style === 'comedy', 'the style to be comedy');
      window.eval("go('brief')");
      await waitFor(() => $('#brief-comedy') && $('#brief-comedy').checked, 'the switch to show comedy');
      $('#brief-comedy').checked = false; fire($('#brief-comedy'), 'change');
      click(byText('button', 'Save brief'));
      await waitFor(async () => (await project()).brief.style === before && S().p.brief.style === before, 'the old style to come back');
    });
    await check('the Audio screen has a sound effects switch and volume that are saved', async () => {
      window.eval("go('audio')");
      await waitFor(() => $('#sfx-on'), 'the audio screen');
      assert.strictEqual($('#sfx-on').checked, true);
      $('#sfx-vol').value = '40'; fire($('#sfx-vol'), 'input');
      await waitFor(async () => (await project()).brief.sfx_vol === 0.4, 'the volume to be saved');
      $('#sfx-on').checked = false; fire($('#sfx-on'), 'change');
      await waitFor(async () => (await project()).brief.sfx === false, 'the switch to be saved');
      assert.strictEqual($('#sfx-vol').disabled, true);
      $('#sfx-on').checked = true; fire($('#sfx-on'), 'change');
      await waitFor(async () => (await project()).brief.sfx === true, 'the switch to come back on');
      assert(!$$('#sfx-on, #sfx-vol').some((e) => !(e.labels && e.labels.length)), 'both have labels');
    });
    await check('the Audio screen has an even-loudness switch that is off by default and is saved', async () => {
      await waitFor(() => $('#loud-on'), 'the loudness switch');
      assert.strictEqual($('#loud-on').checked, false);
      assert(($('#loud-on').labels || []).length > 0, 'it has a label');
      $('#loud-on').checked = true; fire($('#loud-on'), 'change');
      await waitFor(async () => (await project()).brief.loudness === true, 'the switch to be saved');
      $('#loud-on').checked = false; fire($('#loud-on'), 'change');
      await waitFor(async () => (await project()).brief.loudness === false, 'the switch to go off again');
    });

    /* ---------------------------------------------------------------- a failure stays in the page */
    await check('a quota stop is explained in the page, and running again continues', async () => {
      click($('.crumb-link'));
      await waitFor(() => $('textarea.big'), 'the home screen');
      type($('textarea.big'), 'Pehli nayi line.\nDoosri nayi line.\nTeesri nayi line.');
      click(byText('button', 'Start project'));
      await waitFor(() => $('.voice-panel') && $('#vp-pick-narrator').options.length === 4, 'the panel of the new project');
      fs.writeFileSync(be.flag, 'quota');
      click(byText('button', 'Make voices'));
      await waitFor(() => /Stopped at line 1 of 3/.test(txt($('.voice-panel'))), 'the quota message', 30000);
      assert(!/sk_/.test(txt($('.voice-panel'))), 'no key in the message');
      assert($('.voice-panel .error-text'), 'the message is shown as an error');
      fs.unlinkSync(be.flag);
      click(byText('button', 'Make voices'));
      await waitFor(() => /Voices are ready: 3 lines/.test(txt($('.voice-panel'))), 'the second try', 30000);
    });
    await check('a role that is not in the library says it needs a voice', async () => {
      const r = $('#vp-newrole');
      type(r, 'Boy');
      click(byText('button', 'Add role'));
      await waitFor(() => /Needs a voice/.test(txt($('.voice-panel'))), 'the needs-a-voice state');
    });

    /* ---------------------------------------------------------------- deleting a voice a project uses */
    await check('deleting a voice a saved project uses asks first', async () => {
      const pid = S().pid;
      const voices = (await api('/v2/voice-library', 'GET')).data.voices;
      const adeel = voices.find((v) => v.name === 'Adeel');
      await api(`/v2/projects/${pid}/voices`, 'PUT', { voices: {}, narrator: NARR, narrator_ref: adeel.id });
      click($('#btn-voices'));
      const dlg = await waitFor(() => $('dialog.voices-dialog[open]'), 'My voices');
      await waitFor(() => $$('.vl-row', dlg).length === 3, 'the list');
      const row = $$('.vl-row', dlg).find((r) => /Adeel/.test(r.textContent));
      click(byText('button', 'Delete', row));
      const ask = await waitFor(() => $$('dialog[open]').find((d) => /Delete anyway/.test(d.textContent)), 'the confirmation');
      assert(/saved project/.test(txt(ask)));
      assert.strictEqual((await api('/v2/voice-library', 'GET')).data.count, 3, 'nothing is deleted before the person agrees');
      click(byText('button', 'Delete anyway', ask));
      await waitFor(async () => (await api('/v2/voice-library', 'GET')).data.count === 2, 'the voice to be deleted');
      const opened = (await api(`/v2/projects/${pid}/voices`, 'GET')).data;
      assert(opened.problems && /Choose another voice/.test(opened.problems[0].message));
      click(byText('button', 'Done', dialog()));
      await waitFor(() => !dialog(), 'the dialog to close');
    });

    /* ---------------------------------------------------------------- Auto mode: one click, voices and director included */
    await check('Auto mode makes the voices, designs every shot with the director and renders, in one click', async () => {
      click($('#btn-voices'));                                                      // the narrator was deleted above: add Adeel again
      await waitFor(() => $('dialog.voices-dialog[open]'), 'My voices');
      type($('#vl-voiceid'), NARR);
      click(byText('button', 'Look up'));
      await waitFor(() => $('#vl-name').value === 'Adeel', 'Adeel');
      click(byText('button', 'Save voice'));
      await waitFor(() => $$('.vl-row').length === 3, 'three voices again');
      click(byText('button', 'Done', dialog()));
      window.localStorage.setItem('studio.render', JSON.stringify({ fps: 8 }));      // a small render keeps the test quick
      click($('#mode [data-mode="auto"]'));
      click($('.crumb-link'));
      await waitFor(() => $('textarea.big'), 'the home screen');
      type($('textarea.big'), SCRIPT);
      assert(/Make video/.test(txt($('.home-start .btn.primary'))));
      click(byText('button', 'Make video'));
      const dlg = await waitFor(() => $('dialog.modal.wide[open]'), 'the progress dialog');
      assert(/Make the voices and design every shot/.test(txt(dlg)), 'the director step is named');
      await waitFor(() => S().step === 'preview', 'the preview screen', 150000);
      const p = await project();
      assert(p.render && p.render.exists && !p.render.stale, 'a finished render');
      const timing = (await api(`/v2/projects/${S().pid}/timing`, 'GET')).data;
      assert.strictEqual(timing.source, 'voices');
      assert.strictEqual((await api(`/v2/projects/${S().pid}`, 'GET')).data.shots.shots.length, 3);
    });

    /* ---------------------------------------------------------------- rules that hold everywhere */
    await check('no alert() was used and the API key is nowhere in the page', async () => {
      assert.deepStrictEqual(window.__alerts, []);
      const html = document.documentElement.outerHTML + JSON.stringify({ ...window.localStorage });
      assert(!html.includes(be.key), 'the API key is in the page');
    });
    console.log(`\n${passed} UI checks passed`);
  } catch (e) {
    console.log(`\nFAILED after ${passed} checks`);
    process.exitCode = 1;
  } finally {
    if (dom) dom.window.close();
    stat.close();
    be.py.removeAllListeners('exit');
    be.py.kill();
  }
})().catch((e) => { console.error(e); process.exit(1); });
