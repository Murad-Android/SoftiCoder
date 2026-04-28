'use strict';

const { app, BrowserWindow, ipcMain, dialog } = require('electron');
const { spawn } = require('child_process');
const http = require('http');
const path = require('path');

const SERVER_PORT = 5173;
let pythonProcess = null;
let mainWindow = null;

// ── Resolve server executable ─────────────────────────────────────────────────
// Production: PyInstaller binary placed in app.getPath('resourcesPath')
// Development: invoke python server.py directly
function resolveServer() {
  if (app.isPackaged) {
    const ext = process.platform === 'win32' ? '.exe' : '';
    const bin = path.join(process.resourcesPath, `server${ext}`);
    return { exe: bin, args: [String(SERVER_PORT)], cwd: process.resourcesPath };
  }
  const script = path.join(__dirname, '..', 'server.py');
  return { exe: null, script, args: [script, String(SERVER_PORT)], cwd: path.join(__dirname, '..') };
}

// ── Start Python backend ───────────────────────────────────────────────────────
function startPythonServer() {
  const srv = resolveServer();

  function spawnProcess(cmd) {
    const proc = spawn(cmd, srv.args, {
      cwd: srv.cwd,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    proc.stdout.on('data', (d) => process.stdout.write(`[server] ${d}`));
    proc.stderr.on('data', (d) => process.stderr.write(`[server] ${d}`));
    return proc;
  }

  if (srv.exe) {
    // ── Production: use bundled binary ────────────────────────────────────────
    console.log(`[main] Starting bundled server: ${srv.exe}`);
    pythonProcess = spawnProcess(srv.exe);
    pythonProcess.on('error', (e) =>
      console.error('[main] Failed to start bundled server:', e.message),
    );
  } else {
    // ── Development: try python, fallback python3 ─────────────────────────────
    console.log(`[main] Starting dev server: python ${srv.script}`);
    pythonProcess = spawnProcess('python');
    pythonProcess.on('error', () => {
      console.warn('[main] "python" not found, trying "python3"');
      pythonProcess = spawnProcess('python3');
      pythonProcess.on('error', (e) =>
        console.error('[main] Cannot start Python server:', e.message),
      );
    });
  }
}

// ── Poll until Flask is ready ─────────────────────────────────────────────────
function waitForServer(retries = 40) {
  return new Promise((resolve) => {
    const check = () => {
      const req = http.request(
        { host: '127.0.0.1', port: SERVER_PORT, path: '/api/settings', method: 'GET' },
        () => resolve(),
      );
      req.on('error', () => {
        if (retries-- > 0) setTimeout(check, 400);
        else resolve(); // give up; renderer will show its own error
      });
      req.end();
    };
    setTimeout(check, 600);
  });
}

// ── Create browser window ─────────────────────────────────────────────────────
async function createWindow() {
  startPythonServer();

  mainWindow = new BrowserWindow({
    width: 1440,
    height: 860,
    minWidth: 1000,
    minHeight: 640,
    backgroundColor: '#1e1e1e',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.setMenuBarVisibility(false);

  await waitForServer();

  mainWindow.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  mainWindow.once('ready-to-show', () => mainWindow.show());
}

// ── IPC: native dialogs ───────────────────────────────────────────────────────
ipcMain.handle('dialog:openFolder', async () => {
  const { filePaths } = await dialog.showOpenDialog(mainWindow, {
    properties: ['openDirectory'],
  });
  return filePaths[0] || null;
});

ipcMain.handle('dialog:saveFile', async (_, opts) => {
  const { filePath } = await dialog.showSaveDialog(mainWindow, opts || {});
  return filePath || null;
});

ipcMain.handle('dialog:confirm', async (_, message) => {
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: 'question',
    buttons: ['Yes', 'No'],
    defaultId: 0,
    cancelId: 1,
    message,
  });
  return response === 0;
});

// ── App lifecycle ─────────────────────────────────────────────────────────────
app.whenReady().then(createWindow);

app.on('before-quit', () => {
  if (pythonProcess) pythonProcess.kill();
});

app.on('window-all-closed', () => {
  if (pythonProcess) pythonProcess.kill();
  if (process.platform !== 'darwin') app.quit();
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});
