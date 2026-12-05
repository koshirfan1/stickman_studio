/* ============================================================================
   Stickman Studio - Frontend Logic
   ============================================================================ */

const api = window.api;

const els = {
  script: document.getElementById('script-input'),
  wordCount: document.getElementById('word-count'),
  audioPath: document.getElementById('audio-path'),
  btnBrowseAudio: document.getElementById('btn-browse-audio'),
  durationSelect: document.getElementById('duration-select'),
  customDuration: document.getElementById('custom-duration'),
  voiceSelect: document.getElementById('voice-select'),
  sizeSelect: document.getElementById('size-select'),
  themeSelect: document.getElementById('theme-select'),
  titleInput: document.getElementById('title-input'),
  subInput: document.getElementById('sub-input'),
  captions: document.getElementById('captions-checkbox'),
  outputPath: document.getElementById('output-path'),
  btnBrowseOut: document.getElementById('btn-browse-out'),
  btnCreate: document.getElementById('btn-create'),
  btnOpenFolder: document.getElementById('btn-open-folder'),
  progressContainer: document.querySelector('.progress-container'),
  progressFill: document.getElementById('progress-fill'),
  progressText: document.getElementById('progress-text'),
  previewVideo: document.getElementById('preview-video'),
  previewPlaceholder: document.querySelector('.preview-placeholder'),
  logs: document.getElementById('logs-container'),
  statusDot: document.getElementById('status-dot'),
  statusText: document.getElementById('status-text'),
};

let lastOutputPath = null;
let currentJobId = null;

// ===== Helpers =====
function log(msg, type = 'info') {
  const div = document.createElement('div');
  div.className = `log-entry log-${type}`;
  div.textContent = `[${new Date().toLocaleTimeString()}] ${msg}`;
  els.logs.appendChild(div);
  els.logs.scrollTop = els.logs.scrollHeight;
}

function setStatus(text, connected = null) {
  els.statusText.textContent = text;
  if (connected !== null) {
    els.statusDot.className = `dot ${connected ? 'connected' : ''}`;
  }
}

function setProgress(percent, text) {
  els.progressContainer.style.display = 'block';
  els.progressFill.style.width = `${percent}%`;
  els.progressText.textContent = text;
}

function hideProgress() {
  els.progressContainer.style.display = 'none';
}

function showPreview(videoPath) {
  els.previewPlaceholder.style.display = 'none';
  els.previewVideo.style.display = 'block';
  els.previewVideo.src = `file:///${videoPath.replace(/\\/g, '/')}`;
}
// ===== Word Count =====
els.script.addEventListener('input', () => {
  const words = els.script.value.trim() ? els.script.value.trim().split(/\s+/).length : 0;
  els.wordCount.textContent = `${words} words`;
});

// ===== Duration Custom Toggle =====
els.durationSelect.addEventListener('change', () => {
  const isCustom = els.durationSelect.value === '0';
  els.customDuration.disabled = !isCustom;
});

// ===== File Picks =====
els.btnBrowseAudio.addEventListener('click', async () => {
  const path = prompt('Enter audio file path:');
  if (path) els.audioPath.value = path;
});

els.btnBrowseOut.addEventListener('click', async () => {
  const path = prompt('Enter output video path (e.g., C:/Users/Name/Desktop/out.mp4):');
  if (path) els.outputPath.value = path;
});

// ===== Initial Data =====
async function init() {
  setStatus('Connecting to backend...', false);
  try {
    const res = await api.health();
    if (res.status === 200) {
      setStatus('Backend connected', true);
      log('Connected to Python backend', 'success');
    }
  } catch (err) {
    setStatus('Backend offline', false);
    log('Cannot connect to Python backend: ' + err.message, 'error');
  }

  try {
    const v = await api.getVoices();
    if (v.status === 200) {
      log(`Loaded ${v.data.voices?.length || 'unknown'} voices`, 'info');
    }
  } catch (e) {
    log('Using default voice list', 'warning');
  }
}

// ===== Generate Video =====
els.btnCreate.addEventListener('click', async () => {
  const script = els.script.value.trim();
  const audio = els.audioPath.value.trim() || undefined;
  if (!script && !audio) {
    alert('Please write a script or select an audio file.');
    return;
  }

  const durationRaw = els.durationSelect.value;
  const duration = durationRaw === '0' ? (parseInt(els.customDuration.value) || 60) : parseInt(durationRaw);

  const [w, h] = els.sizeSelect.value.split('x').map(Number);

  const payload = {
    script,
    audio,
    duration,
    voice: els.voiceSelect.value,
    theme: els.themeSelect.value,
    size: [w, h],
    fps: 30,
    title: els.titleInput.value.trim(),
    sub: els.subInput.value.trim(),
    captions: els.captions.checked,
    out: els.outputPath.value.trim() || undefined,
  };

  els.btnCreate.disabled = true;
  els.btnCreate.textContent = 'Rendering...';
  setProgress(0, 'Starting...');
  els.previewPlaceholder.style.display = 'none';
  els.previewVideo.style.display = 'none';

  try {
    const res = await api.generateVideo(payload);
    if (res.status === 200 && res.data.job_id) {
      currentJobId = res.data.job_id;
      log(`Job started: ${currentJobId}`, 'info');
      pollStatus(currentJobId);
    } else {
      throw new Error(res.data.error || 'Unknown error');
    }
  } catch (err) {
    log('Error: ' + err.message, 'error');
    alert('Failed to start generation: ' + err.message);
    els.btnCreate.disabled = false;
    els.btnCreate.textContent = 'Create Video';
    hideProgress();
  }
});

async function pollStatus(jobId) {
  try {
    const res = await api.getStatus(jobId);
    const data = res.data;

    if (data.status === 'processing') {
      setProgress(data.progress || 0, data.message || 'Rendering video...');
      setTimeout(() => pollStatus(jobId), 1000);
    } else if (data.status === 'completed') {
      setProgress(100, 'Done!');
      hideProgress();
      els.btnCreate.disabled = false;
      els.btnCreate.textContent = 'Create Video';
      log('Video completed!', 'success');
      if (data.output) {
        lastOutputPath = data.output;
        log(`Saved to: ${data.output}`, 'success');
        showPreview(data.output);
      }
      alert('Video created successfully!');
    } else if (data.status === 'failed') {
      hideProgress();
      els.btnCreate.disabled = false;
      els.btnCreate.textContent = 'Create Video';
      log('Generation failed: ' + (data.error || 'Unknown'), 'error');
      alert('Generation failed: ' + (data.error || 'Unknown error'));
    }
  } catch (err) {
    log('Status poll error: ' + err.message, 'error');
    setTimeout(() => pollStatus(jobId), 2000);
  }
}

// ===== Open Folder =====
els.btnOpenFolder.addEventListener('click', async () => {
  if (!lastOutputPath) return alert('No video generated yet.');
  log(`Output: ${lastOutputPath}`, 'info');
  alert(`Video saved at:\n${lastOutputPath}`);
});

// ===== Boot =====
init();