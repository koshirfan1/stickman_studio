const { app, BrowserWindow, dialog, ipcMain, shell } = require('electron');
const fs = require('fs');
const http = require('http');
const net = require('net');
const path = require('path');
const { spawn } = require('child_process');

let mainWindow;
let pythonProcess = null;
let pythonPort = 5000;

function getPythonBaseUrl() {
  return `http://127.0.0.1:${pythonPort}`;
}

// core/ and backend/ sit next to electron/ in development, in resources/ when packaged
function getRootDir() {
  return app.isPackaged ? process.resourcesPath : path.join(__dirname, '..');
}

function findPythonExecutable() {
  if (process.env.PYTHON_EXECUTABLE && fs.existsSync(process.env.PYTHON_EXECUTABLE)) {
    return process.env.PYTHON_EXECUTABLE;
  }
  const rootDir = getRootDir();
  const candidates = process.platform === 'win32'
    ? [
        path.join(rootDir, 'venv', 'Scripts', 'python.exe'),
        path.join(rootDir, '.venv', 'Scripts', 'python.exe'),
      ]
    : [
        path.join(rootDir, 'venv', 'bin', 'python'),
        path.join(rootDir, '.venv', 'bin', 'python'),
      ];
  for (const cand of candidates) {
    if (fs.existsSync(cand)) return cand;
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

function checkPortFree(port) {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once('error', () => resolve(false));
    srv.once('listening', () => {
      srv.close(() => resolve(true));
    });
    srv.listen(port, '127.0.0.1');
  });
}

function getFreePort(preferred = 5000) {
  return new Promise(async (resolve, reject) => {
    if (await checkPortFree(preferred)) {
      return resolve(preferred);
    }
    const srv = net.createServer();
    srv.once('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

function createWindow() {
  const iconPath = path.join(__dirname, 'assets', 'icon.ico');
  const opts = {
    width: 1240,
    height: 860,
    minWidth: 960,
    minHeight: 700,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
    titleBarStyle: 'default',
  };
  if (fs.existsSync(iconPath)) {
    opts.icon = iconPath;
  }

  mainWindow = new BrowserWindow(opts);
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  mainWindow.webContents.on('will-navigate', (event) => event.preventDefault());
  mainWindow.loadFile(path.join(__dirname, 'renderer', 'index.html'));

  // The backend is stopped on quit, so reopening a window on macOS still works
  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

async function startPythonBackend() {
  pythonPort = await getFreePort(5000);
  const pythonPath = findPythonExecutable();
  const apiPath = path.join(getRootDir(), 'backend', 'api.py');

  pythonProcess = spawn(pythonPath, [apiPath, '--port', String(pythonPort)], {
    cwd: getRootDir(),
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  pythonProcess.stdout.on('data', (data) => {
    console.log(`[Python]: ${data}`);
  });

  pythonProcess.stderr.on('data', (data) => {
    console.error(`[Python Error]: ${data}`);
  });

  pythonProcess.on('close', (code) => {
    console.log(`[Python Backend] exited with code ${code}`);
    pythonProcess = null;
  });

  pythonProcess.on('error', (err) => {
    console.error('[Python Backend] spawn error:', err.message);
  });

  return waitForPythonReady();
}

function stopPythonBackend() {
  if (pythonProcess && !pythonProcess.killed) {
    try {
      pythonProcess.kill();
    } catch (e) {
      console.error('Failed to stop Python backend:', e.message);
    }
    pythonProcess = null;
  }
}

function waitForPythonReady(retries = 40, delay = 500) {
  return new Promise((resolve, reject) => {
    let attempts = 0;
    function tryConnect() {
      const req = http.get(`${getPythonBaseUrl()}/health`, (res) => {
        if (res.statusCode === 200) {
          console.log('[Python Backend] Ready on port', pythonPort);
          resolve();
        } else {
          retry();
        }
      });
      req.on('error', () => retry());
      req.setTimeout(1000, () => {
        req.destroy();
        retry();
      });
    }

    function retry() {
      attempts++;
      if (attempts >= retries) {
        reject(new Error('Python backend failed to start. Check that Python, Flask, and dependencies are installed.'));
      } else {
        setTimeout(tryConnect, delay);
      }
    }

    tryConnect();
  });
}

// IPC: Forward HTTP requests to Python Flask backend
ipcMain.handle('python-request', async (event, { endpoint, method = 'POST', body }) => {
  const url = `${getPythonBaseUrl()}${endpoint}`;
  // Node sends no Content-Length for DELETE (or GET), so a JSON body would never reach Flask: give every body its length.
  const payload = body !== undefined && body !== null ? JSON.stringify(body) : null;
  return new Promise((resolve, reject) => {
    const req = http.request(
      url,
      {
        method,
        headers: { 'Content-Type': 'application/json', ...(payload !== null ? { 'Content-Length': Buffer.byteLength(payload) } : {}) },
        timeout: 600000, // 10 min max (Whisper first-run model download / AI / long ops)
      },
      (res) => {
        let data = '';
        res.on('data', (chunk) => (data += chunk));
        res.on('end', () => {
          try {
            resolve({ status: res.statusCode, data: JSON.parse(data) });
          } catch {
            resolve({ status: res.statusCode, data });
          }
        });
      }
    );

    req.on('error', (err) => reject(new Error(`Backend connection failed: ${err.message}`)));
    req.on('timeout', () => {
      req.destroy();
      reject(new Error('Request timeout'));
    });

    if (payload !== null) {
      req.write(payload);
    }
    req.end();
  });
});

// IPC: Native file open dialog
ipcMain.handle('dialog:openFile', async (event, { title = 'Select file', filters = [] } = {}) => {
  const res = await dialog.showOpenDialog(mainWindow, {
    title,
    properties: ['openFile'],
    filters,
  });
  if (res.canceled || !res.filePaths.length) return null;
  return res.filePaths[0];
});

// IPC: Native file save dialog
ipcMain.handle('dialog:saveFile', async (event, { title = 'Save file', defaultPath, filters = [] } = {}) => {
  const res = await dialog.showSaveDialog(mainWindow, {
    title,
    defaultPath,
    filters,
  });
  if (res.canceled || !res.filePath) return null;
  return res.filePath;
});

// IPC: Reveal file / open folder
ipcMain.handle('shell:openFolder', async (event, filePath) => {
  if (!filePath) return false;
  if (fs.existsSync(filePath)) {
    shell.showItemInFolder(filePath);
    return true;
  }
  const dir = path.dirname(filePath);
  if (fs.existsSync(dir)) {
    await shell.openPath(dir);
    return true;
  }
  return false;
});

// IPC: Read / write .stk project JSON
// The renderer may only touch Stickman project files
function assertProjectPath(filePath) {
  if (typeof filePath !== 'string' || path.extname(filePath).toLowerCase() !== '.stk') {
    throw new Error('Only .stk project files can be opened or saved.');
  }
}

ipcMain.handle('file:readJson', async (event, filePath) => {
  assertProjectPath(filePath);
  const raw = fs.readFileSync(filePath, 'utf-8');
  return JSON.parse(raw);
});

ipcMain.handle('file:writeJson', async (event, { filePath, data }) => {
  assertProjectPath(filePath);
  fs.writeFileSync(filePath, JSON.stringify(data, null, 2), 'utf-8');
  return true;
});

app.whenReady().then(async () => {
  try {
    await startPythonBackend();
  } catch (err) {
    console.error('Failed to start Python backend:', err.message);
    dialog.showErrorBox('Stickman Studio', `${err.message}\n\nInstall Python 3.10+ and run: pip install -r backend/requirements.txt`);
  }
  createWindow();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    stopPythonBackend();
    app.quit();
  }
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});

app.on('before-quit', () => {
  stopPythonBackend();
});
