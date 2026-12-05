const { app, BrowserWindow, ipcMain } = require('electron');
const path = require('path');
const { spawn } = require('child_process');
const http = require('http');

let mainWindow;
let pythonProcess = null;
const PYTHON_PORT = 5000;
const PYTHON_BASE_URL = `http://127.0.0.1:${PYTHON_PORT}`;

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1100,
    height: 800,
    minWidth: 900,
    minHeight: 700,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
    icon: path.join(__dirname, 'assets', 'icon.ico'),
    titleBarStyle: 'default',
  });

  mainWindow.loadFile(path.join(__dirname, 'renderer', 'index.html'));

  // Dev tools open karne ke liye (development mein)
  // mainWindow.webContents.openDevTools();

  mainWindow.on('closed', () => {
    mainWindow = null;
    stopPythonBackend();
  });
}

function startPythonBackend() {
  const pythonPath = process.env.PYTHON_EXECUTABLE || 'python';
  const apiPath = path.join(__dirname, '..', 'python_backend', 'api.py');

  pythonProcess = spawn(pythonPath, [apiPath, '--port', String(PYTHON_PORT)], {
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

  return waitForPythonReady();
}

function stopPythonBackend() {
  if (pythonProcess && !pythonProcess.killed) {
    pythonProcess.kill();
  }
}

function waitForPythonReady(retries = 30, delay = 500) {
  return new Promise((resolve, reject) => {
    let attempts = 0;
    function tryConnect() {
      const req = http.get(`${PYTHON_BASE_URL}/health`, (res) => {
        if (res.statusCode === 200) {
          console.log('[Python Backend] Ready on port', PYTHON_PORT);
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
        reject(new Error('Python backend failed to start'));
      } else {
        setTimeout(tryConnect, delay);
      }
    }

    tryConnect();
  });
}

// IPC: Frontend se Python backend tak request forward karna
ipcMain.handle('python-request', async (event, { endpoint, method = 'POST', body }) => {
  const url = `${PYTHON_BASE_URL}${endpoint}`;
  return new Promise((resolve, reject) => {
    const req = http.request(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      timeout: 300000, // 5 min max for video generation
    }, (res) => {
      let data = '';
      res.on('data', (chunk) => (data += chunk));
      res.on('end', () => {
        try {
          resolve({ status: res.statusCode, data: JSON.parse(data) });
        } catch {
          resolve({ status: res.statusCode, data });
        }
      });
    });

    req.on('error', (err) => reject(err));
    req.on('timeout', () => {
      req.destroy();
      reject(new Error('Request timeout'));
    });

    if (body) {
      req.write(JSON.stringify(body));
    }
    req.end();
  });
});

app.whenReady().then(async () => {
  try {
    await startPythonBackend();
  } catch (err) {
    console.error('Failed to start Python backend:', err.message);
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