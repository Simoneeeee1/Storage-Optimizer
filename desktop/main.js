'use strict';
// Finestra desktop di Storage Optimizer.
// Avvia il programma locale (solo su 127.0.0.1), lo mostra in una finestra propria
// e lo arresta alla chiusura. Nessun dato lascia il computer.
const { app, BrowserWindow, Menu, dialog, session, shell } = require('electron');
const { spawn, execFile } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

const HOST = '127.0.0.1';
const PORT = 8000;
const APP_URL = `http://${HOST}:${PORT}/`;
const START_TIMEOUT_MS = 90_000;

let win = null;
let backend = null;          // processo avviato da noi (null se ne usiamo uno gia attivo)
let backendOutput = '';
let backendExited = false;
let closeConfirmed = false;
let quitting = false;

function getStatus() {
  return new Promise(resolve => {
    const request = http.get(APP_URL + 'api/status', { timeout: 1500 }, response => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', chunk => { body += chunk; if (body.length > 200_000) request.destroy(); });
      response.on('end', () => {
        try {
          const data = JSON.parse(body);
          // Verifichiamo che sia davvero il nostro programma, non un altro servizio sulla porta 8000.
          resolve(response.statusCode === 200 && 'dry_run' in data && 'backup_dir' in data ? data : null);
        } catch { resolve(null); }
      });
    });
    request.on('error', () => resolve(null));
    request.on('timeout', () => { request.destroy(); resolve(null); });
  });
}

function backendExecutable() {
  const name = process.platform === 'win32' ? 'StorageOptimizer.exe' : 'StorageOptimizer';
  if (app.isPackaged) return path.join(process.resourcesPath, 'backend', name);
  return process.env.SO_BACKEND || null;   // in sviluppo si puo indicare un eseguibile, o avviare il backend a mano
}

function startBackend() {
  const executable = backendExecutable();
  if (!executable || !fs.existsSync(executable)) {
    throw new Error('Programma non trovato nell\'installazione. Prova a reinstallare Storage Optimizer.');
  }
  backend = spawn(executable, ['--background'], { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  const collect = chunk => { backendOutput = (backendOutput + chunk.toString()).slice(-4000); };
  backend.stdout.on('data', collect);
  backend.stderr.on('data', collect);
  backend.on('error', error => { backendOutput += String(error); backendExited = true; });
  backend.on('exit', () => {
    backendExited = true;
    if (!quitting) {
      showFailure('Il programma si e arrestato in modo imprevisto.');
    }
  });
}

function stopBackend() {
  if (!backend || backendExited) return;
  const pid = backend.pid;
  backendExited = true;
  if (process.platform === 'win32') {
    execFile('taskkill', ['/pid', String(pid), '/t', '/f'], { windowsHide: true }, () => {});
  } else {
    backend.kill();
  }
}

async function waitUntilReady() {
  const deadline = Date.now() + START_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (backendExited) throw new Error('Il programma non e partito.');
    if (await getStatus()) return;
    await new Promise(resolve => setTimeout(resolve, 400));
  }
  throw new Error('Il programma non risponde.');
}

function showFailure(message) {
  if (quitting) return;
  quitting = true;
  const details = backendOutput.trim().split('\n').slice(-6).join('\n');
  dialog.showErrorBox('Storage Optimizer',
    `${message}\n\n${details ? details + '\n\n' : ''}Se il problema continua, controlla la cartella %LOCALAPPDATA%\\StorageOptimizer\\log.`);
  stopBackend();
  app.quit();
}

function isInternal(url) {
  return url.startsWith(APP_URL) || url.startsWith('file://');
}

function openExternally(url) {
  // Solo collegamenti web: mai file, programmi o altri protocolli.
  if (/^https?:\/\//i.test(url)) shell.openExternal(url);
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280, height: 860, minWidth: 900, minHeight: 600,
    title: 'Storage Optimizer',
    backgroundColor: '#f1f5f9',
    icon: path.join(__dirname, 'build', 'icon.png'),
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false },
  });
  win.setMenuBarVisibility(false);
  win.loadFile(path.join(__dirname, 'splash.html'));

  win.webContents.setWindowOpenHandler(({ url }) => { openExternally(url); return { action: 'deny' }; });
  win.webContents.on('will-navigate', (event, url) => {
    if (!isInternal(url)) { event.preventDefault(); openExternally(url); }
  });
  // Il titolo resta quello del programma, non quello della pagina.
  win.on('page-title-updated', event => event.preventDefault());

  win.on('close', async event => {
    if (closeConfirmed || quitting) return;
    event.preventDefault();
    const status = await getStatus();
    if (status && status.scan_running) {
      const { response } = await dialog.showMessageBox(win, {
        type: 'question', buttons: ['Chiudi comunque', 'Annulla'], defaultId: 1, cancelId: 1,
        title: 'Scansione in corso',
        message: 'Una scansione e in corso. Chiudendo il programma verra interrotta.',
      });
      if (response !== 0) return;
    }
    closeConfirmed = true;
    win.close();
  });
  win.on('closed', () => { win = null; });
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    // La pagina non deve poter chiedere camera, posizione, notifiche o altri permessi.
    session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
    createWindow();
    try {
      if (!(await getStatus())) startBackend();
      await waitUntilReady();
      if (win) await win.loadURL(APP_URL);
    } catch (error) {
      showFailure(error.message);
    }
  });

  app.on('before-quit', () => { quitting = true; stopBackend(); });
  app.on('window-all-closed', () => app.quit());
}
