/* ============================================================================
   Stickman Studio AI - Electron Renderer Logic
   ============================================================================ */

// `api` is the global defined by preload.js; declaring it again is a SyntaxError that kills this script

const state = {
  scenes: [],
  hashtags: [],
  selectedIndex: null,
  lastOutputPath: null,
  currentJobId: null,
  pollTimer: null,
  pollErrors: 0,
  busy: false,
  cachedModels: [],
};

const $ = (id) => document.getElementById(id);

const els = {
  // Nav & status
  tabBtns: Array.from(document.querySelectorAll('.tab-btn')),
  tabPanes: Array.from(document.querySelectorAll('.tab-pane')),
  statusDot: $('status-dot'),
  statusText: $('status-text'),

  // Project buttons
  btnNewProj: $('btn-new-proj'),
  btnOpenProj: $('btn-open-proj'),
  btnSaveProj: $('btn-save-proj'),

  // Tab 1: AI Director
  aiTopic: $('ai-topic'),
  aiDur: $('ai-dur'),
  aiCustomSec: $('ai-custom-sec'),
  aiStyle: $('ai-style'),
  aiLang: $('ai-lang'),
  btnAiGen: $('btn-ai-gen'),
  aiEditInstr: $('ai-edit-instr'),
  btnAiEdit: $('btn-ai-edit'),
  aiNiche: $('ai-niche'),
  btnAiIdeas: $('btn-ai-ideas'),
  ideasList: $('ideas-list'),
  aiDesc: $('ai-desc'),
  btnCopyDesc: $('btn-copy-desc'),

  // Tab 2: Scenes & Whisper
  btnPasteScript: $('btn-paste-script'),
  btnWhisperTranscribe: $('btn-whisper-transcribe'),
  btnAiPolish: $('btn-ai-polish'),
  whisperModelScenes: $('whisper-model-scenes'),
  whisperLangScenes: $('whisper-lang-scenes'),
  scenesTbody: $('scenes-tbody'),
  scenesSummary: $('scenes-summary'),
  sceneEditText: $('scene-edit-text'),
  sceneEditTheme: $('scene-edit-theme'),
  sceneEditPose: $('scene-edit-pose'),
  sceneEditSpeaker: $('scene-edit-speaker'),
  charLook: $('char-look'),
  btnScSave: $('btn-sc-save'),
  btnScAdd: $('btn-sc-add'),
  btnScDel: $('btn-sc-del'),
  btnScUp: $('btn-sc-up'),
  btnScDown: $('btn-sc-down'),
  btnScPreview: $('btn-sc-preview'),
  scenePreviewImg: $('scene-preview-img'),
  scenePreviewEmpty: $('scene-preview-empty'),

  // Tab 3: Make Video
  audioPath: $('audio-path'),
  btnBrowseAudio: $('btn-browse-audio'),
  btnClearAudio: $('btn-clear-audio'),
  useWhisperCheckbox: $('use-whisper-checkbox'),
  durationSelect: $('duration-select'),
  customDuration: $('custom-duration'),
  voiceSelect: $('voice-select'),
  voiceElevenGroup: $('voice-eleven-group'),
  btnElevenRefresh: $('btn-eleven-refresh'),
  elevenVoiceHint: $('eleven-voice-hint'),
  elevenEstimate: $('eleven-estimate'),
  sizeSelect: $('size-select'),
  themeSelect: $('theme-select'),
  charColor: $('char-color'),
  charHat: $('char-hat'),
  charGlasses: $('char-glasses'),
  captionsCheckbox: $('captions-checkbox'),
  capScale: $('cap-scale'),
  musicVol: $('music-vol'),
  musicVolLabel: $('music-vol-label'),
  titleInput: $('title-input'),
  subInput: $('sub-input'),
  musicPath: $('music-path'),
  btnBrowseMusic: $('btn-browse-music'),
  btnClearMusic: $('btn-clear-music'),
  outputPath: $('output-path'),
  btnBrowseOut: $('btn-browse-out'),
  btnCreate: $('btn-create'),
  btnOpenFolder: $('btn-open-folder'),
  progressContainer: document.querySelector('.progress-container'),
  progressFill: $('progress-fill'),
  progressText: $('progress-text'),
  previewVideo: $('preview-video'),
  previewPlaceholder: document.querySelector('.preview-placeholder'),
  logs: $('logs-container'),

  // Tab 4: Settings
  cfgApiKey: $('cfg-api-key'),
  cfgKeyStatus: $('cfg-key-status'),
  btnClearKey: $('btn-clear-key'),
  cfgClaudeModel: $('cfg-claude-model'),
  cfgGroqKey: $('cfg-groq-key'),
  cfgGroqKeyStatus: $('cfg-groq-key-status'),
  btnClearGroqKey: $('btn-clear-groq-key'),
  cfgGroqModel: $('cfg-groq-model'),
  cfgOllamaModel: $('cfg-ollama-model'),
  cfgOllamaUrl: $('cfg-ollama-url'),
  cfgWhisperModel: $('cfg-whisper-model'),
  btnSaveCfg: $('btn-save-cfg'),
  btnTestAi: $('btn-test-ai'),
  cfgElevenKey: $('cfg-eleven-key'),
  cfgElevenKeyStatus: $('cfg-eleven-key-status'),
  btnClearElevenKey: $('btn-clear-eleven-key'),
  cfgElevenKeys: $('cfg-eleven-keys'),
  cfgElevenModel: $('cfg-eleven-model'),
  cfgElevenVoice: $('cfg-eleven-voice'),
  btnTestEleven: $('btn-test-eleven'),
  cfgGeminiKey: $('cfg-gemini-key'),
  cfgGeminiKeyStatus: $('cfg-gemini-key-status'),
  btnClearGeminiKey: $('btn-clear-gemini-key'),
  cfgGeminiKeys: $('cfg-gemini-keys'),
  cfgGeminiModel: $('cfg-gemini-model'),
  btnTestGemini: $('btn-test-gemini'),

  // Paste modal
  pasteModal: $('paste-modal'),
  pasteTextarea: $('paste-textarea'),
  btnPasteClose: $('btn-paste-close'),
  btnPasteApply: $('btn-paste-apply'),
};

// ===== Helpers =====
function log(msg, type = 'info') {
  const div = document.createElement('div');
  div.className = `log-entry log-${type}`;
  div.textContent = `[${new Date().toLocaleTimeString()}] ${msg}`;
  els.logs.appendChild(div);
  els.logs.scrollTop = els.logs.scrollHeight;
}

function setStatus(text, stateClass = '') {
  els.statusText.textContent = text;
  els.statusDot.className = `dot ${stateClass}`.trim();
}

function switchTab(tabId) {
  els.tabBtns.forEach((b) => b.classList.toggle('active', b.dataset.tab === tabId));
  els.tabPanes.forEach((p) => p.classList.toggle('active', p.id === tabId));
}

function setBusy(on, labelEl = null, busyText = 'Working...') {
  state.busy = on;
  const btns = [
    els.btnAiGen,
    els.btnAiEdit,
    els.btnAiIdeas,
    els.btnWhisperTranscribe,
    els.btnAiPolish,
    els.btnCreate,
    els.btnTestAi,
    els.btnTestEleven,
    els.btnTestGemini,
    els.btnElevenRefresh,
  ];
  btns.forEach((b) => {
    if (b) b.disabled = on;
  });
  if (labelEl) {
    if (on) {
      labelEl.dataset.origText = labelEl.textContent;
      labelEl.textContent = busyText;
    } else if (labelEl.dataset.origText) {
      labelEl.textContent = labelEl.dataset.origText;
    }
  }
}

function setProgress(percent, text) {
  els.progressContainer.style.display = 'block';
  els.progressFill.style.width = `${Math.max(0, Math.min(100, percent))}%`;
  els.progressText.textContent = text || '';
}

function hideProgress() {
  els.progressContainer.style.display = 'none';
}

function showVideoPreview(videoPath) {
  els.previewPlaceholder.style.display = 'none';
  els.previewVideo.style.display = 'block';
  // Encode each segment so '#', '?' and '%' in folder or file names don't break the URL
  const encoded = videoPath
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
    .split('/')
    .map((part) => (/^[A-Za-z]:$/.test(part) ? part : encodeURIComponent(part)))
    .join('/');
  const prefix = /^(\\\\|\/\/)/.test(videoPath) ? 'file://' : 'file:///';
  els.previewVideo.src = `${prefix}${encoded}?t=${Date.now()}`;
}

function getAiMinutes() {
  const v = parseFloat(els.aiDur.value);
  if (v === 0) {
    const sec = parseFloat(els.aiCustomSec.value) || 60;
    return Math.max(0.15, sec / 60);
  }
  return v || 1.0;
}

function getCharacterStyle() {
  return {
    look: els.charLook.value,
    color: els.charColor.value,
    hat: els.charHat.value,
    glasses: els.charGlasses.checked,
  };
}

// ===== Navigation Tabs =====
els.tabBtns.forEach((btn) => {
  btn.addEventListener('click', () => {
    switchTab(btn.dataset.tab);
    if (btn.dataset.tab === 'tab-scenes' && state.scenes.length && state.selectedIndex !== null) {
      refreshFramePreview();
    }
  });
});

// ===== Duration & Slider Toggles =====
els.aiDur.addEventListener('change', () => {
  els.aiCustomSec.disabled = els.aiDur.value !== '0';
});

els.durationSelect.addEventListener('change', () => {
  els.customDuration.disabled = els.durationSelect.value !== '0';
});

els.musicVol.addEventListener('input', () => {
  els.musicVolLabel.textContent = `${els.musicVol.value}%`;
});

// ===== Native File Pickers =====
const AUDIO_FILTERS = [
  { name: 'Audio Files', extensions: ['mp3', 'wav', 'm4a', 'aac', 'ogg', 'flac'] },
  { name: 'All Files', extensions: ['*'] },
];

els.btnBrowseAudio.addEventListener('click', async () => {
  const filePath = await api.openFileDialog({ title: 'Select Voice / Audio File', filters: AUDIO_FILTERS });
  if (filePath) {
    els.audioPath.value = filePath;
    log(`Audio selected: ${filePath}`, 'info');
    updateElevenEstimate();
  }
});

els.btnClearAudio.addEventListener('click', () => {
  els.audioPath.value = '';
  updateElevenEstimate();
});

els.btnBrowseMusic.addEventListener('click', async () => {
  const filePath = await api.openFileDialog({ title: 'Select Background Music', filters: AUDIO_FILTERS });
  if (filePath) els.musicPath.value = filePath;
});

els.btnClearMusic.addEventListener('click', () => {
  els.musicPath.value = '';
});

els.btnBrowseOut.addEventListener('click', async () => {
  const filePath = await api.saveFileDialog({
    title: 'Save Video As',
    defaultPath: els.outputPath.value || 'stickman_video.mp4',
    filters: [{ name: 'MP4 Video', extensions: ['mp4'] }],
  });
  if (filePath) els.outputPath.value = filePath;
});

els.btnOpenFolder.addEventListener('click', async () => {
  if (!state.lastOutputPath) return alert('No video generated yet.');
  await api.openFolder(state.lastOutputPath);
});

// ===== Scenes Table & Editor =====
function formatTimeRange(sc) {
  if (sc.start !== undefined && sc.start !== null && sc.end !== undefined && sc.end !== null) {
    return `${Number(sc.start).toFixed(1)}s-${Number(sc.end).toFixed(1)}s`;
  }
  return 'auto';
}

function renderScenes(keepIndex = state.selectedIndex) {
  els.scenesTbody.innerHTML = '';
  state.scenes.forEach((sc, idx) => {
    const tr = document.createElement('tr');
    if (idx === keepIndex) tr.classList.add('selected');
    // textContent only: scene values can come from an untrusted .stk file or AI reply
    const badge = document.createElement('span');
    badge.className = 'badge';
    badge.textContent = formatTimeRange(sc);
    [idx + 1, badge, sc.theme || 'auto', sc.pose || 'normal', String(sc.text || '').replace(/\n+/g, ' ')]
      .forEach((value) => {
        const td = document.createElement('td');
        td.append(value instanceof Node ? value : String(value));
        tr.appendChild(td);
      });
    tr.addEventListener('click', () => selectScene(idx));
    els.scenesTbody.appendChild(tr);
  });

  const words = state.scenes.reduce((acc, s) => acc + ((s.text || '').trim().split(/\s+/).filter(Boolean).length), 0);
  const estSec = Math.round((words / 150) * 60);
  els.scenesSummary.textContent = `${state.scenes.length} scenes, ${words} words (~${estSec}s at normal TTS speed)`;

  if (keepIndex !== null && keepIndex >= 0 && keepIndex < state.scenes.length) {
    state.selectedIndex = keepIndex;
  } else {
    state.selectedIndex = state.scenes.length ? 0 : null;
  }
  updateElevenEstimate();
}

function selectScene(idx) {
  if (idx < 0 || idx >= state.scenes.length) return;
  state.selectedIndex = idx;
  const sc = state.scenes[idx];
  els.sceneEditText.value = sc.text || '';
  els.sceneEditTheme.value = sc.theme || 'auto';
  els.sceneEditPose.value = sc.pose || 'normal';
  els.sceneEditSpeaker.value = String(sc.speaker || 0);

  Array.from(els.scenesTbody.children).forEach((tr, i) => {
    tr.classList.toggle('selected', i === idx);
  });
  refreshFramePreview();
}

async function refreshFramePreview() {
  const text = els.sceneEditText.value.trim() || (state.scenes[0]?.text || 'Preview text');
  const [w, h] = els.sizeSelect.value.split('x').map(Number);
  const previewSize = w > h ? [480, 270] : [270, 480];
  try {
    const res = await api.previewFrame({
      text,
      theme: els.sceneEditTheme.value || 'auto',
      pose: els.sceneEditPose.value || 'normal',
      speaker: Number(els.sceneEditSpeaker.value) || 0,
      size: previewSize,
      style: getCharacterStyle(),
      title: els.titleInput.value.trim(),
      sub: els.subInput.value.trim(),
      captions: els.captionsCheckbox.checked,
      cap_scale: parseFloat(els.capScale.value) || 1.0,
    });
    if (res.status === 200 && res.data.image) {
      els.scenePreviewEmpty.style.display = 'none';
      els.scenePreviewImg.style.display = 'block';
      els.scenePreviewImg.src = res.data.image;
    }
  } catch (err) {
    log(`Preview failed: ${err.message}`, 'warning');
  }
}

els.btnScPreview.addEventListener('click', refreshFramePreview);

els.btnScSave.addEventListener('click', () => {
  if (state.selectedIndex === null || state.selectedIndex >= state.scenes.length) return;
  const tx = els.sceneEditText.value.trim();
  if (!tx) return alert('Scene text cannot be empty. Use Delete instead.');
  const cur = { ...state.scenes[state.selectedIndex] };
  cur.text = tx;
  cur.theme = els.sceneEditTheme.value;
  cur.pose = els.sceneEditPose.value;
  cur.speaker = Number(els.sceneEditSpeaker.value) || 0;
  state.scenes[state.selectedIndex] = cur;
  renderScenes(state.selectedIndex);
  refreshFramePreview();
});

els.btnScAdd.addEventListener('click', () => {
  const at = state.selectedIndex !== null ? state.selectedIndex + 1 : state.scenes.length;
  state.scenes.splice(at, 0, { text: 'New scene text.', theme: 'auto', pose: 'normal', speaker: 0 });
  renderScenes(at);
  selectScene(at);
});

els.btnScDel.addEventListener('click', () => {
  if (state.selectedIndex === null || !state.scenes.length) return;
  state.scenes.splice(state.selectedIndex, 1);
  const next = state.scenes.length ? Math.min(state.selectedIndex, state.scenes.length - 1) : null;
  state.selectedIndex = next;
  renderScenes(next);
  if (next !== null) selectScene(next);
  else els.sceneEditText.value = '';
});

function moveScene(delta) {
  const i = state.selectedIndex;
  if (i === null || i + delta < 0 || i + delta >= state.scenes.length) return;
  const tmp = state.scenes[i];
  state.scenes[i] = state.scenes[i + delta];
  state.scenes[i + delta] = tmp;
  renderScenes(i + delta);
  selectScene(i + delta);
}

els.btnScUp.addEventListener('click', () => moveScene(-1));
els.btnScDown.addEventListener('click', () => moveScene(1));

// ===== Paste Script Modal =====
els.btnPasteScript.addEventListener('click', () => {
  els.pasteTextarea.value = '';
  els.pasteModal.style.display = 'flex';
  els.pasteTextarea.focus();
});

els.btnPasteClose.addEventListener('click', () => {
  els.pasteModal.style.display = 'none';
});

els.btnPasteApply.addEventListener('click', async () => {
  const text = els.pasteTextarea.value.trim();
  if (!text) return;
  try {
    const res = await api.splitScript(text);
    if (res.status !== 200) throw new Error(res.data.error || 'Failed to split script');
    state.scenes = res.data.scenes || [];
    els.pasteModal.style.display = 'none';
    renderScenes(0);
    if (state.scenes.length) selectScene(0);
    log(`Split pasted script into ${state.scenes.length} scenes.`, 'success');
  } catch (err) {
    alert(err.message);
  }
});

// ===== Whisper Transcribe =====
els.btnWhisperTranscribe.addEventListener('click', async () => {
  let audio = els.audioPath.value.trim();
  if (!audio) {
    audio = await api.openFileDialog({ title: 'Select Audio to Transcribe with Whisper', filters: AUDIO_FILTERS });
    if (!audio) return;
    els.audioPath.value = audio;
  }

  setBusy(true, els.btnWhisperTranscribe, 'Transcribing...');
  log(`Running Whisper (${els.whisperModelScenes.value}) on ${audio}...`, 'info');
  if (!(state.cachedModels || []).includes(els.whisperModelScenes.value)) {
    log('This model is not downloaded yet: the first run downloads it and can take several minutes.', 'warning');
  }
  try {
    const res = await api.transcribeAudio({
      audio,
      model_size: els.whisperModelScenes.value,
      language: els.whisperLangScenes.value.trim() || null,
    });
    if (res.status !== 200) throw new Error(res.data.error || 'Whisper transcription failed');
    const scs = res.data.scenes || [];
    if (!scs.length) {
      alert('Whisper could not detect any speech in this audio file.');
      return;
    }
    state.scenes = scs;
    renderScenes(0);
    selectScene(0);
    log(`Whisper transcribed ${scs.length} timed scenes (${res.data.language}, ${res.data.duration}s).`, 'success');
  } catch (err) {
    log(`Whisper error: ${err.message}`, 'error');
    alert(`Whisper error: ${err.message}`);
  } finally {
    setBusy(false, els.btnWhisperTranscribe);
  }
});

// ===== AI Director =====
function applyAiPlan(plan) {
  state.scenes = plan.scenes || [];
  state.hashtags = plan.hashtags || [];
  els.titleInput.value = plan.title || '';
  els.subInput.value = plan.subtitle || '';
  const tagsText = state.hashtags.length ? `\n\n${state.hashtags.join(' ')}` : '';
  els.aiDesc.value = (plan.description || '') + tagsText;
  renderScenes(0);
  if (state.scenes.length) selectScene(0);
}

els.btnAiGen.addEventListener('click', async () => {
  const topic = els.aiTopic.value.trim();
  if (!topic) return alert('Please write a topic or idea first.');

  setBusy(true, els.btnAiGen, 'Generating AI Plan...');
  log('Generating video plan with AI...', 'info');
  try {
    const res = await api.aiDirect({
      topic,
      minutes: getAiMinutes(),
      language: els.aiLang.value,
      style: els.aiStyle.value,
    });
    if (res.status !== 200) throw new Error(res.data.error || 'AI generation failed');
    applyAiPlan(res.data);
    log(`AI plan ready: ${state.scenes.length} scenes.`, 'success');
    switchTab('tab-scenes');
  } catch (err) {
    log(`AI error: ${err.message}`, 'error');
    alert(err.message);
  } finally {
    setBusy(false, els.btnAiGen);
  }
});

els.btnAiEdit.addEventListener('click', async () => {
  if (!state.scenes.length) return alert('Generate or add scenes first.');
  const instruction = els.aiEditInstr.value.trim();
  if (!instruction) return;

  setBusy(true, els.btnAiEdit, 'Applying...');
  try {
    const res = await api.aiEdit({
      plan: {
        title: els.titleInput.value.trim(),
        subtitle: els.subInput.value.trim(),
        scenes: state.scenes,
        description: els.aiDesc.value.trim(),
        hashtags: state.hashtags,
      },
      instruction,
      language: els.aiLang.value,
    });
    if (res.status !== 200) throw new Error(res.data.error || 'AI edit failed');
    applyAiPlan(res.data);
    log('AI plan updated.', 'success');
    switchTab('tab-scenes');
  } catch (err) {
    log(`AI edit error: ${err.message}`, 'error');
    alert(err.message);
  } finally {
    setBusy(false, els.btnAiEdit);
  }
});

els.btnAiPolish.addEventListener('click', async () => {
  if (!state.scenes.length) return alert('Add or transcribe scenes first.');
  setBusy(true, els.btnAiPolish, 'Enriching...');
  log('Enriching scenes with AI (title, poses, themes, hashtags)...', 'info');
  try {
    const res = await api.aiFromTranscript({
      scenes: state.scenes,
      style: els.aiStyle.value,
    });
    if (res.status !== 200) throw new Error(res.data.error || 'AI enrichment failed');
    applyAiPlan(res.data);
    log('Scenes enriched by AI!', 'success');
  } catch (err) {
    log(`AI enrich error: ${err.message}`, 'error');
    alert(err.message);
  } finally {
    setBusy(false, els.btnAiPolish);
  }
});

els.btnAiIdeas.addEventListener('click', async () => {
  const niche = els.aiNiche.value.trim();
  if (!niche) return alert('Type a niche first.');
  setBusy(true, els.btnAiIdeas, 'Thinking...');
  try {
    const res = await api.aiIdeas({ niche, n: 10, language: els.aiLang.value });
    if (res.status !== 200) throw new Error(res.data.error || 'Failed to get ideas');
    const items = res.data.ideas || [];
    els.ideasList.innerHTML = '';
    items.forEach((item) => {
      const div = document.createElement('div');
      div.className = 'idea-item';
      div.innerHTML = `<div class="idea-title"></div><div class="idea-hook"></div>`;
      div.querySelector('.idea-title').textContent = item.title;
      div.querySelector('.idea-hook').textContent = item.hook;
      div.addEventListener('click', () => {
        els.aiTopic.value = `${item.title}. Start with this hook: ${item.hook}`;
      });
      els.ideasList.appendChild(div);
    });
    log(`Loaded ${items.length} AI video ideas.`, 'success');
  } catch (err) {
    alert(err.message);
  } finally {
    setBusy(false, els.btnAiIdeas);
  }
});

els.btnCopyDesc.addEventListener('click', async () => {
  if (!els.aiDesc.value.trim()) return;
  await navigator.clipboard.writeText(els.aiDesc.value);
  log('Copied description & hashtags to clipboard.', 'info');
});

// ===== Video Generation =====
els.btnCreate.addEventListener('click', async () => {
  const audio = els.audioPath.value.trim() || undefined;
  if (!state.scenes.length && !audio) {
    alert('Create a plan in AI Director, add/transcribe scenes, or choose an audio file first.');
    return;
  }

  const durationRaw = els.durationSelect.value;
  const duration = durationRaw === '0' ? (parseInt(els.customDuration.value, 10) || 60) : parseInt(durationRaw, 10);
  const [w, h] = els.sizeSelect.value.split('x').map(Number);

  const payload = {
    script: '',
    scenes: state.scenes.length ? state.scenes : undefined,
    audio,
    duration,
    voice: els.voiceSelect.value,
    theme: els.themeSelect.value,
    size: [w, h],
    fps: 30,
    title: els.titleInput.value.trim(),
    sub: els.subInput.value.trim(),
    captions: els.captionsCheckbox.checked,
    cap_scale: parseFloat(els.capScale.value) || 1.0,
    style: getCharacterStyle(),
    music: els.musicPath.value.trim() || undefined,
    music_vol: Number(els.musicVol.value) / 100,
    use_whisper: els.useWhisperCheckbox.checked,
    whisper_model: els.whisperModelScenes.value || els.cfgWhisperModel.value || 'small',
    whisper_lang: els.whisperLangScenes.value.trim() || undefined,
    out: els.outputPath.value.trim() || undefined,
  };

  setBusy(true, els.btnCreate, 'Rendering...');
  setProgress(0, 'Starting render...');
  els.previewPlaceholder.style.display = 'none';
  els.previewVideo.style.display = 'none';
  state.pollErrors = 0;

  try {
    const res = await api.generateVideo(payload);
    if (res.status === 200 && res.data.job_id) {
      state.currentJobId = res.data.job_id;
      log(`Job started: ${state.currentJobId}`, 'info');
      pollStatus(state.currentJobId);
    } else {
      throw new Error(res.data.error || 'Unknown error');
    }
  } catch (err) {
    log(`Error: ${err.message}`, 'error');
    alert(`Failed to start generation: ${err.message}`);
    setBusy(false, els.btnCreate);
    hideProgress();
    els.previewPlaceholder.style.display = 'block';
  }
});

async function pollStatus(jobId) {
  if (state.pollTimer) clearTimeout(state.pollTimer);
  try {
    const res = await api.getStatus(jobId);
    if (res.status !== 200) throw new Error(res.data?.error || `HTTP ${res.status}`);
    state.pollErrors = 0;
    const data = res.data;

    if (data.status === 'processing') {
      setProgress(data.progress || 0, data.message || 'Rendering video...');
      state.pollTimer = setTimeout(() => pollStatus(jobId), 800);
    } else if (data.status === 'completed') {
      setProgress(100, 'Done!');
      setTimeout(hideProgress, 1200);
      setBusy(false, els.btnCreate);
      log(`Video completed! ${data.message || ''}`, 'success');
      if (data.output) {
        state.lastOutputPath = data.output;
        log(`Saved to: ${data.output}`, 'success');
        showVideoPreview(data.output);
      }
      alert(`Video created successfully!\n${data.output || ''}`);
    } else if (data.status === 'failed') {
      hideProgress();
      setBusy(false, els.btnCreate);
      els.previewPlaceholder.style.display = 'block';
      log(`Generation failed: ${data.error || 'Unknown'}`, 'error');
      alert(`Generation failed: ${data.error || 'Unknown error'}`);
    }
  } catch (err) {
    state.pollErrors += 1;
    log(`Status poll error (${state.pollErrors}/10): ${err.message}`, 'warning');
    if (state.pollErrors >= 10) {
      hideProgress();
      setBusy(false, els.btnCreate);
      alert('Lost connection to backend while polling job status.');
      return;
    }
    state.pollTimer = setTimeout(() => pollStatus(jobId), 2000);
  }
}

// ===== Settings =====
function getSelectedProvider() {
  const checked = document.querySelector('input[name="cfg-provider"]:checked');
  return checked ? checked.value : 'claude';
}

function applyConfigView(cfg) {
  const rad = document.querySelector(`input[name="cfg-provider"][value="${cfg.provider || 'claude'}"]`);
  if (rad) rad.checked = true;
  els.cfgApiKey.value = '';
  els.cfgApiKey.placeholder = cfg.has_api_key ? `Saved (${cfg.api_key_masked})` : 'sk-ant-...';
  els.cfgKeyStatus.textContent = cfg.has_api_key ? '(Key saved)' : '(Not set)';
  els.cfgClaudeModel.value = cfg.model || 'claude-sonnet-5-5';
  els.cfgGroqKey.value = '';
  els.cfgGroqKey.placeholder = cfg.has_groq_api_key ? `Saved (${cfg.groq_api_key_masked}) - paste to add another` : 'gsk_... (one or more, comma separated)';
  els.cfgGroqKeyStatus.textContent = cfg.has_groq_api_key ? `(${cfg.groq_key_count} saved)` : '(Not set)';
  els.cfgGroqModel.value = cfg.groq_model || 'openai/gpt-oss-120b';
  els.cfgOllamaModel.value = cfg.ollama_model || 'llama3.1';
  els.cfgOllamaUrl.value = cfg.ollama_url || 'http://localhost:11434';
  els.cfgWhisperModel.value = cfg.whisper_model || 'small';
  els.whisperModelScenes.value = cfg.whisper_model || 'small';
  els.cfgGeminiKey.value = '';
  const geminiCount = cfg.gemini_key_count || 0;
  els.cfgGeminiKey.placeholder = geminiCount ? `${geminiCount} saved - paste another key to add it` : 'AIza... (one or more, comma separated)';
  els.cfgGeminiKeyStatus.textContent = geminiCount ? `(${geminiCount} saved)` : '(Not set)';
  els.cfgGeminiModel.value = cfg.gemini_model || 'gemini-flash-latest';
  renderGeminiKeys(cfg.gemini_keys_masked || []);
  els.cfgElevenKey.value = '';
  const elevenCount = cfg.eleven_key_count || 0;
  els.cfgElevenKey.placeholder = elevenCount ? `${elevenCount} saved - paste another key to add it` : 'sk_... (one or more, comma separated)';
  els.cfgElevenKeyStatus.textContent = elevenCount ? `(${elevenCount} saved)` : '(Not set)';
  renderElevenKeys(cfg.eleven_keys_masked || []);
  setElevenModel(cfg.eleven_model);
  els.cfgElevenVoice.value = cfg.eleven_voice_id || '';
}

// ===== Gemini (props only) =====
function renderGeminiKeys(masked) {
  els.cfgGeminiKeys.replaceChildren();
  masked.forEach((label, idx) => {
    const row = document.createElement('div');
    row.className = 'key-row';
    const code = document.createElement('code');
    code.textContent = `Key ${idx + 1}: ${label}`; // textContent only
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-secondary btn-sm';
    btn.textContent = 'Remove';
    btn.addEventListener('click', async () => {
      const res = await api.saveConfig({ remove_gemini_key_index: idx });
      if (res.status === 200) {
        applyConfigView(res.data);
        log(`Removed Gemini key ${idx + 1}.`, 'info');
      } else {
        alert(`Could not remove the key: ${(res.data && res.data.error) || 'unknown error'}`);
      }
    });
    row.append(code, btn);
    els.cfgGeminiKeys.appendChild(row);
  });
}

// ===== ElevenLabs =====
function renderElevenKeys(masked) {
  els.cfgElevenKeys.replaceChildren();
  masked.forEach((label, idx) => {
    const row = document.createElement('div');
    row.className = 'key-row';
    const code = document.createElement('code');
    code.textContent = `Key ${idx + 1}: ${label}`; // textContent only
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-secondary btn-sm';
    btn.textContent = 'Remove';
    btn.addEventListener('click', async () => {
      const res = await api.saveConfig({ remove_eleven_key_index: idx });
      if (res.status === 200) {
        applyConfigView(res.data);
        loadElevenVoices(false);
        log(`Removed ElevenLabs key ${idx + 1}.`, 'info');
      } else {
        alert(`Could not remove the key: ${(res.data && res.data.error) || 'unknown error'}`);
      }
    });
    row.append(code, btn);
    els.cfgElevenKeys.appendChild(row);
  });
}

function ensureVoiceOption(value, label) {
  if (!value || [...els.voiceSelect.options].some((o) => o.value === value)) return;
  const opt = document.createElement('option');
  opt.value = value;
  opt.textContent = label; // textContent only: the value can come from a .stk file
  els.voiceElevenGroup.appendChild(opt);
  els.voiceElevenGroup.hidden = false;
}

function setElevenModel(model) {
  const id = model || 'eleven_multilingual_v2';
  if (![...els.cfgElevenModel.options].some((o) => o.value === id)) {
    const opt = document.createElement('option');
    opt.value = id;
    opt.textContent = id;
    els.cfgElevenModel.appendChild(opt);
  }
  els.cfgElevenModel.value = id;
}

function showElevenModels(models) {
  const keep = els.cfgElevenModel.value;
  els.cfgElevenModel.replaceChildren();
  models.forEach((m) => {
    const opt = document.createElement('option');
    opt.value = m.id;
    opt.textContent = `${m.name}${m.urdu ? ' - Urdu supported' : ''}`;
    els.cfgElevenModel.appendChild(opt);
  });
  setElevenModel(keep);
}

function updateElevenEstimate() {
  const eleven = String(els.voiceSelect.value || '').startsWith('eleven:');
  if (!eleven || els.audioPath.value.trim()) {
    els.elevenEstimate.style.display = 'none';
    return;
  }
  const chars = state.scenes.reduce((a, s) => a + String(s.text || '').trim().length, 0);
  els.elevenEstimate.textContent = chars
    ? `ElevenLabs will read about ${chars} characters. Sentences you already rendered are reused from the cache for free.`
    : 'Add scenes first, then ElevenLabs can read them.';
  els.elevenEstimate.style.display = 'block';
}

async function loadElevenVoices(showErrors) {
  const keep = els.voiceSelect.value;
  els.elevenVoiceHint.textContent = 'Loading...';
  let voices = [];
  let defaultId = '';
  let error = '';
  try {
    const res = await api.getElevenVoices();
    const data = res.data || {};
    defaultId = data.default_voice_id || '';
    if (res.status === 200) {
      voices = data.voices || [];
      (data.warnings || []).forEach((w) => log(`ElevenLabs voices skipped: ${w}`, 'warning'));
    } else error = data.error || 'Could not load voices';
  } catch (err) {
    error = err.message;
  }
  els.voiceElevenGroup.replaceChildren();
  voices.forEach((v) => {
    const opt = document.createElement('option');
    opt.value = `eleven:${v.id}`;
    opt.textContent = `${v.name} (${v.category || 'voice'})`;
    els.voiceElevenGroup.appendChild(opt);
  });
  if (defaultId && !voices.some((v) => v.id === defaultId)) ensureVoiceOption(`eleven:${defaultId}`, `Default voice (${defaultId.slice(0, 6)}...)`);
  els.voiceElevenGroup.hidden = !els.voiceElevenGroup.children.length;
  if (String(keep).startsWith('eleven:')) ensureVoiceOption(keep, `ElevenLabs voice (${keep.slice(7, 13)}...)`);
  if (keep && [...els.voiceSelect.options].some((o) => o.value === keep)) els.voiceSelect.value = keep;
  els.elevenVoiceHint.textContent = error ? '' : `${voices.length} voices loaded`;
  if (error) {
    log(`ElevenLabs voices: ${error}`, 'warning');
    if (showErrors) alert(`ElevenLabs: ${error}`);
  }
  updateElevenEstimate();
}

els.voiceSelect.addEventListener('change', updateElevenEstimate);
els.btnElevenRefresh.addEventListener('click', () => loadElevenVoices(true));

els.btnClearElevenKey.addEventListener('click', async () => {
  const res = await api.saveConfig({ clear_eleven_api_key: true, eleven_api_key: '' });
  if (res.status === 200) {
    applyConfigView(res.data);
    loadElevenVoices(false);
    log('Cleared all saved ElevenLabs API keys.', 'info');
  }
});

els.btnTestEleven.addEventListener('click', async () => {
  setBusy(true, els.btnTestEleven, 'Testing...');
  try {
    const body = { eleven_model: els.cfgElevenModel.value };
    if (els.cfgElevenKey.value.trim()) body.eleven_api_key = els.cfgElevenKey.value.trim();
    const res = await api.testEleven(body);
    if (res.status !== 200) throw new Error(res.data.error || 'Test failed');
    const d = res.data;
    const keys = d.keys || [];
    let msg;
    if (keys.length > 1) {
      const good = keys.filter((k) => k.ok).length;
      msg = `${good} of ${keys.length} ElevenLabs keys work.\nCredits left in total: ${d.remaining.toLocaleString()} of ${d.limit.toLocaleString()}.\n\n`
        + keys.map((k) => `${k.key}: ${!k.ok ? `NOT WORKING - ${String(k.error).split('. ')[0]}` : k.limit ? `${k.tier}, ${k.remaining.toLocaleString()} credits left` : (k.note || 'works')}`).join('\n');
    } else {
      msg = d.limit
        ? `ElevenLabs works. Plan: ${d.tier || 'unknown'}. Credits left: ${d.remaining.toLocaleString()} of ${d.limit.toLocaleString()}.`
        : `ElevenLabs works. ${d.note || ''}`;
    }
    if (Array.isArray(d.models) && d.models.length) {
      showElevenModels(d.models);
      const chosen = d.models.find((m) => m.id === els.cfgElevenModel.value);
      const urdu = d.models.filter((m) => m.urdu).map((m) => m.name);
      if (urdu.length && chosen && !chosen.urdu) msg += `\n\nThe selected model does not list Urdu. Models that do: ${urdu.join(', ')}.`;
    }
    alert(msg);
  } catch (err) {
    alert(`ElevenLabs test failed: ${err.message}`);
  } finally {
    setBusy(false, els.btnTestEleven);
  }
});

els.btnClearGeminiKey.addEventListener('click', async () => {
  const res = await api.saveConfig({ clear_gemini_api_key: true, gemini_api_key: '' });
  if (res.status === 200) {
    applyConfigView(res.data);
    log('Cleared all saved Gemini API keys.', 'info');
  }
});

els.btnTestGemini.addEventListener('click', async () => {
  setBusy(true, els.btnTestGemini, 'Testing...');
  try {
    const body = { gemini_model: els.cfgGeminiModel.value.trim() };
    if (els.cfgGeminiKey.value.trim()) body.gemini_api_key = els.cfgGeminiKey.value.trim();
    const res = await api.testGemini(body);
    if (res.status !== 200) throw new Error((res.data && res.data.error) || 'Test failed');
    const d = res.data;
    alert(`${d.working} of ${d.keys.length} Gemini keys work (model ${d.model}).\n\n`
      + d.keys.map((k, i) => `Key ${i + 1} ${k.key}: ${k.ok ? 'works' : `NOT WORKING - ${String(k.error).split('\n')[0]}`}`).join('\n'));
  } catch (err) {
    alert(`Gemini test failed: ${err.message}`);
  } finally {
    setBusy(false, els.btnTestGemini);
  }
});

els.btnClearKey.addEventListener('click', async () => {
  const res = await api.saveConfig({ clear_api_key: true, api_key: '' });
  if (res.status === 200) {
    applyConfigView(res.data);
    log('Cleared saved Claude API key.', 'info');
  }
});

els.btnClearGroqKey.addEventListener('click', async () => {
  const res = await api.saveConfig({ clear_groq_api_key: true, groq_api_key: '' });
  if (res.status === 200) {
    applyConfigView(res.data);
    log('Cleared all saved Groq API keys.', 'info');
  }
});

els.btnSaveCfg.addEventListener('click', async () => {
  const body = {
    provider: getSelectedProvider(),
    model: els.cfgClaudeModel.value.trim(),
    groq_model: els.cfgGroqModel.value.trim(),
    ollama_model: els.cfgOllamaModel.value.trim(),
    ollama_url: els.cfgOllamaUrl.value.trim(),
    whisper_model: els.cfgWhisperModel.value,
    eleven_model: els.cfgElevenModel.value,
    eleven_voice_id: els.cfgElevenVoice.value.trim(),
    gemini_model: els.cfgGeminiModel.value.trim(),
  };
  if (els.cfgGeminiKey.value.trim()) body.gemini_api_key = els.cfgGeminiKey.value.trim();
  if (els.cfgElevenKey.value.trim()) body.eleven_api_key = els.cfgElevenKey.value.trim();
  if (els.cfgApiKey.value.trim()) {
    body.api_key = els.cfgApiKey.value.trim();
  }
  if (els.cfgGroqKey.value.trim()) body.groq_api_key = els.cfgGroqKey.value.trim();
  const res = await api.saveConfig(body);
  if (res.status === 200) {
    applyConfigView(res.data);
    log('Settings saved.', 'success');
    loadElevenVoices(false);
    alert('Settings saved.');
  } else {
    alert(`Could not save settings: ${(res.data && res.data.error) || 'unknown error'}`);
  }
});

els.btnTestAi.addEventListener('click', async () => {
  setBusy(true, els.btnTestAi, 'Testing...');
  try {
    const body = {
      provider: getSelectedProvider(),
      model: els.cfgClaudeModel.value.trim(),
      groq_model: els.cfgGroqModel.value.trim(),
      ollama_model: els.cfgOllamaModel.value.trim(),
      ollama_url: els.cfgOllamaUrl.value.trim(),
    };
    if (els.cfgApiKey.value.trim()) body.api_key = els.cfgApiKey.value.trim();
    if (els.cfgGroqKey.value.trim()) body.groq_api_key = els.cfgGroqKey.value.trim();
    const res = await api.testAi(body);
    if (res.status !== 200) throw new Error(res.data.error || 'Connection failed');
    alert(`AI connection OK! Reply: ${res.data.reply}`);
  } catch (err) {
    alert(`AI test failed: ${err.message}`);
  } finally {
    setBusy(false, els.btnTestAi);
  }
});

// ===== Save / Open / New Project (.stk) =====
function collectProject() {
  return {
    scenes: state.scenes,
    hashtags: state.hashtags,
    description: els.aiDesc.value.trim(),
    title: els.titleInput.value.trim(),
    sub: els.subInput.value.trim(),
    topic: els.aiTopic.value.trim(),
    opts: {
      lang: els.aiLang.value,
      style: els.aiStyle.value,
      dur: els.durationSelect.value,
      custom: els.customDuration.value,
      voice: els.voiceSelect.value,
      size: els.sizeSelect.value,
      theme: els.themeSelect.value,
      look: els.charLook.value,
      color: els.charColor.value,
      hat: els.charHat.value,
      cap: els.capScale.value,
      audio: els.audioPath.value,
      music: els.musicPath.value,
      out: els.outputPath.value,
      wmodel: els.whisperModelScenes.value,
    },
    glasses: els.charGlasses.checked,
    captions: els.captionsCheckbox.checked,
    use_whisper: els.useWhisperCheckbox.checked,
    mvol: Number(els.musicVol.value),
  };
}

function loadProject(d = {}) {
  state.scenes = d.scenes || [];
  state.hashtags = d.hashtags || [];
  els.titleInput.value = d.title || '';
  els.subInput.value = d.sub || '';
  els.aiTopic.value = d.topic || '';
  els.aiDesc.value = d.description || '';
  const o = d.opts || {};
  if (o.lang) els.aiLang.value = o.lang;
  if (o.style) els.aiStyle.value = o.style;
  if (o.dur !== undefined) els.durationSelect.value = o.dur;
  if (o.custom) els.customDuration.value = o.custom;
  if (o.voice) {
    if (String(o.voice).startsWith('eleven:')) ensureVoiceOption(o.voice, `ElevenLabs voice (${String(o.voice).slice(7, 13)}...)`);
    els.voiceSelect.value = o.voice;
  }
  if (o.size) els.sizeSelect.value = o.size;
  if (o.theme) els.themeSelect.value = o.theme;
  if (o.look) els.charLook.value = o.look;
  if (o.color) els.charColor.value = o.color;
  if (o.hat) els.charHat.value = o.hat;
  if (o.cap) els.capScale.value = o.cap;
  els.audioPath.value = o.audio || '';
  els.musicPath.value = o.music || '';
  els.outputPath.value = o.out || '';
  if (o.wmodel) els.whisperModelScenes.value = o.wmodel;
  els.charGlasses.checked = Boolean(d.glasses);
  els.captionsCheckbox.checked = d.captions !== undefined ? Boolean(d.captions) : true;
  els.useWhisperCheckbox.checked = d.use_whisper !== undefined ? Boolean(d.use_whisper) : true;
  els.musicVol.value = d.mvol !== undefined ? d.mvol : 15;
  els.musicVolLabel.textContent = `${els.musicVol.value}%`;
  state.selectedIndex = state.scenes.length ? 0 : null;
  renderScenes(state.selectedIndex);
  if (state.selectedIndex !== null) selectScene(state.selectedIndex);
}

els.btnNewProj.addEventListener('click', () => {
  if (state.scenes.length && !confirm('Discard current scenes and start a new project?')) return;
  loadProject({});
});

els.btnSaveProj.addEventListener('click', async () => {
  const filePath = await api.saveFileDialog({
    title: 'Save Stickman Project',
    defaultPath: 'project.stk',
    filters: [{ name: 'Stickman Project', extensions: ['stk'] }],
  });
  if (!filePath) return;
  await api.writeJson(filePath, collectProject());
  log(`Project saved: ${filePath}`, 'success');
});

els.btnOpenProj.addEventListener('click', async () => {
  const filePath = await api.openFileDialog({
    title: 'Open Stickman Project',
    filters: [{ name: 'Stickman Project', extensions: ['stk'] }],
  });
  if (!filePath) return;
  try {
    const data = await api.readJson(filePath);
    loadProject(data);
    log(`Project loaded: ${filePath}`, 'success');
  } catch (err) {
    alert(`Cannot open project: ${err.message}`);
  }
});

// ===== Whisper model availability =====
function markCachedModels(cached) {
  state.cachedModels = cached;
  [els.whisperModelScenes, els.cfgWhisperModel].forEach((select) => {
    Array.from(select.options).forEach((opt) => {
      opt.dataset.label = opt.dataset.label || opt.textContent;
      opt.textContent = `${opt.dataset.label} — ${cached.includes(opt.value) ? 'downloaded' : 'needs download'}`;
    });
  });
}

// ===== Boot =====
async function init() {
  setStatus('Starting backend...');
  let connected = false;
  for (let i = 1; i <= 12; i++) {
    try {
      const res = await api.health();
      if (res.status === 200) {
        connected = true;
        setStatus('Backend connected', 'connected');
        log('Connected to Python backend', 'success');
        if (res.data.ffmpeg === false) log('FFmpeg not found. Install FFmpeg, or run: pip install imageio-ffmpeg', 'error');
        break;
      }
    } catch {
      setStatus(`Connecting to backend... (${i}/12)`);
    }
    await new Promise((r) => setTimeout(r, 800));
  }

  if (!connected) {
    setStatus('Backend offline', 'offline');
    log('Cannot connect to Python backend. Check Python/Flask installation.', 'error');
    return;
  }

  try {
    const optRes = await api.getOptions();
    if (optRes.status === 200) markCachedModels(optRes.data.cached_models || []);
  } catch (err) {
    log(`Could not load options: ${err.message}`, 'warning');
  }

  try {
    const cfgRes = await api.getConfig();
    if (cfgRes.status === 200) {
      applyConfigView(cfgRes.data);
      if (cfgRes.data.has_eleven_api_key || cfgRes.data.eleven_voice_id) loadElevenVoices(false);
    }
  } catch (err) {
    log(`Could not load settings: ${err.message}`, 'warning');
  }
}

init();
