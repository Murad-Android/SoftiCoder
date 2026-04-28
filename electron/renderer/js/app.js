'use strict';

// ═══════════════════════════════════════════════════════════════════════════════
//  Config
// ═══════════════════════════════════════════════════════════════════════════════
const API = 'http://127.0.0.1:5173/api';

// ═══════════════════════════════════════════════════════════════════════════════
//  State
// ═══════════════════════════════════════════════════════════════════════════════
const state = {
  workspace: '',
  tabs: new Map(),    // filePath → { monacoModel, language, modified }
  activeTab: null,
  busy: false,
};

let monacoEditor = null;

// ═══════════════════════════════════════════════════════════════════════════════
//  API helpers
// ═══════════════════════════════════════════════════════════════════════════════
async function apiGet(path) {
  const res = await fetch(API + path);
  if (!res.ok) throw new Error(`GET ${path} → ${res.status}`);
  return res.json();
}

async function apiPost(path, body) {
  const res = await fetch(API + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`POST ${path} → ${res.status}`);
  return res.json();
}

async function apiDelete(path) {
  const res = await fetch(API + path, { method: 'DELETE' });
  if (!res.ok) throw new Error(`DELETE ${path} → ${res.status}`);
  return res.json();
}

// ═══════════════════════════════════════════════════════════════════════════════
//  File icons — Font Awesome + colour map
// ═══════════════════════════════════════════════════════════════════════════════
const FILE_ICONS = {
  // Python
  py:    { cls: 'fab fa-python',             clr: '#3776ab' },
  pyw:   { cls: 'fab fa-python',             clr: '#3776ab' },
  // JavaScript
  js:    { cls: 'fab fa-js',                 clr: '#f7df1e' },
  mjs:   { cls: 'fab fa-js',                 clr: '#f7df1e' },
  cjs:   { cls: 'fab fa-js',                 clr: '#f7df1e' },
  // TypeScript
  ts:    { cls: 'fa-solid fa-file-code',     clr: '#3178c6' },
  // React
  jsx:   { cls: 'fab fa-react',              clr: '#61dafb' },
  tsx:   { cls: 'fab fa-react',              clr: '#61dafb' },
  // Vue
  vue:   { cls: 'fa-solid fa-file-code',     clr: '#42b883' },
  // HTML
  html:  { cls: 'fab fa-html5',              clr: '#e34c26' },
  htm:   { cls: 'fab fa-html5',              clr: '#e34c26' },
  // CSS / SASS
  css:   { cls: 'fab fa-css3-alt',           clr: '#1572b6' },
  scss:  { cls: 'fab fa-sass',               clr: '#cc6699' },
  sass:  { cls: 'fab fa-sass',               clr: '#cc6699' },
  less:  { cls: 'fa-solid fa-file-code',     clr: '#1d365d' },
  // Markdown
  md:    { cls: 'fab fa-markdown',           clr: '#d4d4d4' },
  mdx:   { cls: 'fab fa-markdown',           clr: '#d4d4d4' },
  // JSON / Config
  json:  { cls: 'fa-solid fa-file-code',     clr: '#f1e05a' },
  yaml:  { cls: 'fa-solid fa-gear',          clr: '#cb171e' },
  yml:   { cls: 'fa-solid fa-gear',          clr: '#cb171e' },
  toml:  { cls: 'fa-solid fa-gear',          clr: '#9c4221' },
  ini:   { cls: 'fa-solid fa-gear',          clr: '#858585' },
  cfg:   { cls: 'fa-solid fa-gear',          clr: '#858585' },
  env:   { cls: 'fa-solid fa-shield-halved', clr: '#56c05a' },
  // PHP
  php:   { cls: 'fab fa-php',                clr: '#8892be' },
  // Ruby
  rb:    { cls: 'fa-solid fa-gem',           clr: '#cc342d' },
  // Java / Kotlin
  java:  { cls: 'fab fa-java',               clr: '#ed8b00' },
  kt:    { cls: 'fa-solid fa-file-code',     clr: '#7f52ff' },
  // C / C++
  c:     { cls: 'fa-solid fa-file-code',     clr: '#555597' },
  h:     { cls: 'fa-solid fa-file-code',     clr: '#555597' },
  cpp:   { cls: 'fa-solid fa-file-code',     clr: '#f34b7d' },
  cc:    { cls: 'fa-solid fa-file-code',     clr: '#f34b7d' },
  hpp:   { cls: 'fa-solid fa-file-code',     clr: '#f34b7d' },
  // C#
  cs:    { cls: 'fa-solid fa-file-code',     clr: '#178600' },
  // Rust
  rs:    { cls: 'fa-solid fa-gear',          clr: '#dea584' },
  // Go
  go:    { cls: 'fa-solid fa-file-code',     clr: '#00add8' },
  // Shell
  sh:    { cls: 'fa-solid fa-terminal',      clr: '#89e051' },
  bash:  { cls: 'fa-solid fa-terminal',      clr: '#89e051' },
  zsh:   { cls: 'fa-solid fa-terminal',      clr: '#89e051' },
  fish:  { cls: 'fa-solid fa-terminal',      clr: '#89e051' },
  bat:   { cls: 'fa-solid fa-terminal',      clr: '#c1f12e' },
  cmd:   { cls: 'fa-solid fa-terminal',      clr: '#c1f12e' },
  ps1:   { cls: 'fa-solid fa-terminal',      clr: '#5391fe' },
  // SQL
  sql:   { cls: 'fa-solid fa-database',      clr: '#e38c00' },
  // Docker
  dockerfile: { cls: 'fab fa-docker',        clr: '#2496ed' },
  // Keys / Certificates
  pem:   { cls: 'fa-solid fa-key',           clr: '#dcb862' },
  key:   { cls: 'fa-solid fa-key',           clr: '#dcb862' },
  cert:  { cls: 'fa-solid fa-certificate',   clr: '#dcb862' },
  crt:   { cls: 'fa-solid fa-certificate',   clr: '#dcb862' },
  p12:   { cls: 'fa-solid fa-lock',          clr: '#dcb862' },
  pfx:   { cls: 'fa-solid fa-lock',          clr: '#dcb862' },
  // Lock files
  lock:  { cls: 'fa-solid fa-lock',          clr: '#858585' },
  // Images
  png:   { cls: 'fa-regular fa-image',       clr: '#a074c4' },
  jpg:   { cls: 'fa-regular fa-image',       clr: '#a074c4' },
  jpeg:  { cls: 'fa-regular fa-image',       clr: '#a074c4' },
  gif:   { cls: 'fa-regular fa-image',       clr: '#a074c4' },
  svg:   { cls: 'fa-regular fa-image',       clr: '#ffb13b' },
  ico:   { cls: 'fa-regular fa-image',       clr: '#a074c4' },
  webp:  { cls: 'fa-regular fa-image',       clr: '#a074c4' },
  // Archives
  zip:   { cls: 'fa-solid fa-file-zipper',   clr: '#858585' },
  tar:   { cls: 'fa-solid fa-file-zipper',   clr: '#858585' },
  gz:    { cls: 'fa-solid fa-file-zipper',   clr: '#858585' },
  rar:   { cls: 'fa-solid fa-file-zipper',   clr: '#858585' },
  '7z':  { cls: 'fa-solid fa-file-zipper',   clr: '#858585' },
  // Documents
  pdf:   { cls: 'fa-solid fa-file-pdf',      clr: '#f40f02' },
  txt:   { cls: 'fa-solid fa-file-lines',    clr: '#858585' },
  log:   { cls: 'fa-solid fa-file-lines',    clr: '#858585' },
  // Audio / Video
  mp3:   { cls: 'fa-solid fa-file-audio',    clr: '#4caf50' },
  wav:   { cls: 'fa-solid fa-file-audio',    clr: '#4caf50' },
  mp4:   { cls: 'fa-solid fa-file-video',    clr: '#2196f3' },
  avi:   { cls: 'fa-solid fa-file-video',    clr: '#2196f3' },
  mkv:   { cls: 'fa-solid fa-file-video',    clr: '#2196f3' },
  // Swift
  swift: { cls: 'fa-brands fa-swift',        clr: '#f05138' },
  // XML
  xml:   { cls: 'fa-solid fa-code',          clr: '#e37933' },
  // Requirements / misc
  requirements: { cls: 'fa-solid fa-list',   clr: '#3776ab' },
  // gitignore
  gitignore: { cls: 'fab fa-git-alt',        clr: '#f1502f' },
};

const LANG_MAP = {
  py: 'python', pyw: 'python',
  js: 'javascript', mjs: 'javascript', cjs: 'javascript',
  ts: 'typescript', tsx: 'typescript', jsx: 'javascript',
  html: 'html', htm: 'html',
  css: 'css', scss: 'scss', less: 'less',
  json: 'json', jsonc: 'json',
  md: 'markdown', mdx: 'markdown',
  xml: 'xml',
  yaml: 'yaml', yml: 'yaml',
  sh: 'shell', bash: 'shell', zsh: 'shell', fish: 'shell',
  ps1: 'powershell',
  sql: 'sql',
  rs: 'rust',
  go: 'go',
  cpp: 'cpp', cc: 'cpp', hpp: 'cpp',
  c: 'c', h: 'c',
  cs: 'csharp',
  java: 'java',
  php: 'php',
  rb: 'ruby',
  kt: 'kotlin',
  swift: 'swift',
  dockerfile: 'dockerfile',
  toml: 'ini',
};

function fileExt(name) {
  if (!name.includes('.')) return name.toLowerCase();
  return name.split('.').pop().toLowerCase();
}

function iconHTML(filename) {
  const ext = fileExt(filename);
  const info = FILE_ICONS[ext] || FILE_ICONS[filename.toLowerCase()] ||
               { cls: 'fa-regular fa-file', clr: '#858585' };
  return `<i class="${info.cls}" style="color:${info.clr};width:16px;text-align:center;flex-shrink:0"></i>`;
}

function langFor(filename) {
  return LANG_MAP[fileExt(filename)] || 'plaintext';
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Monaco Editor
// ═══════════════════════════════════════════════════════════════════════════════
function initMonaco() {
  return new Promise((resolve) => {
    require.config({ paths: { vs: window.MONACO_BASE } });
    require(['vs/editor/editor.main'], () => {

      // Define a clean VSCode Dark+ theme
      monaco.editor.defineTheme('vscode-dark-plus', {
        base: 'vs-dark',
        inherit: true,
        rules: [
          { token: 'comment',         foreground: '6a9955', fontStyle: 'italic' },
          { token: 'comment.doc',     foreground: '6a9955', fontStyle: 'italic' },
          { token: 'string',          foreground: 'ce9178' },
          { token: 'string.escape',   foreground: 'd7ba7d' },
          { token: 'keyword',         foreground: '569cd6' },
          { token: 'keyword.control', foreground: 'c586c0' },
          { token: 'number',          foreground: 'b5cea8' },
          { token: 'type',            foreground: '4ec9b0' },
          { token: 'class',           foreground: '4ec9b0' },
          { token: 'function',        foreground: 'dcdcaa' },
          { token: 'variable',        foreground: '9cdcfe' },
          { token: 'parameter',       foreground: '9cdcfe' },
          { token: 'decorator',       foreground: 'c586c0' },
          { token: 'tag',             foreground: '569cd6' },
          { token: 'attribute.name',  foreground: '9cdcfe' },
          { token: 'attribute.value', foreground: 'ce9178' },
        ],
        colors: {
          'editor.background':                  '#1e1e1e',
          'editor.foreground':                  '#d4d4d4',
          'editorLineNumber.foreground':        '#858585',
          'editorLineNumber.activeForeground':  '#c6c6c6',
          'editor.selectionBackground':         '#264f78',
          'editor.inactiveSelectionBackground': '#3a3d41',
          'editor.lineHighlightBackground':     '#2a2d2e',
          'editorCursor.foreground':            '#aeafad',
          'editorGutter.background':            '#1e1e1e',
          'editorIndentGuide.background':       '#404040',
          'editorIndentGuide.activeBackground': '#707070',
          'scrollbarSlider.background':         '#42424260',
          'scrollbarSlider.hoverBackground':    '#5a5a5a80',
          'minimap.background':                 '#1e1e1e',
          'editorBracketMatch.background':      '#0d3a58',
          'editorBracketMatch.border':          '#888888',
        },
      });

      monacoEditor = monaco.editor.create(
        document.getElementById('monaco-container'),
        {
          theme: 'vscode-dark-plus',
          automaticLayout: true,
          fontSize: 14,
          fontFamily: "'Cascadia Code', 'Fira Code', Consolas, 'Courier New', monospace",
          fontLigatures: true,
          lineNumbers: 'on',
          minimap: { enabled: true, maxColumn: 120 },
          scrollBeyondLastLine: false,
          renderLineHighlight: 'line',
          cursorBlinking: 'smooth',
          cursorSmoothCaretAnimation: 'on',
          smoothScrolling: true,
          padding: { top: 8, bottom: 8 },
          scrollbar: { verticalScrollbarSize: 8, horizontalScrollbarSize: 8 },
          bracketPairColorization: { enabled: true },
          guides: { bracketPairs: 'active' },
          wordWrap: 'off',
          tabSize: 4,
          insertSpaces: true,
          renderWhitespace: 'selection',
          overviewRulerBorder: false,
          hideCursorInOverviewRuler: true,
          model: null,
        },
      );

      // Track cursor position
      monacoEditor.onDidChangeCursorPosition((e) => {
        const p = e.position;
        document.getElementById('status-pos').textContent =
          `Ln ${p.lineNumber}, Col ${p.column}`;
      });

      // Track modifications
      monacoEditor.onDidChangeModelContent(() => {
        if (!state.activeTab) return;
        const tab = state.tabs.get(state.activeTab);
        if (tab && !tab.modified) {
          tab.modified = true;
          renderTabs();
        }
      });

      resolve();
    });
  });
}

// ═══════════════════════════════════════════════════════════════════════════════
//  File Tree
// ═══════════════════════════════════════════════════════════════════════════════
async function refreshTree() {
  if (!state.workspace) return;
  const container = document.getElementById('file-tree');
  container.innerHTML = '';

  const rootLabel = document.createElement('div');
  rootLabel.className = 'tree-root-label';
  const name = state.workspace.replace(/\\/g, '/').split('/').pop();
  rootLabel.innerHTML =
    `<i class="fa-solid fa-folder-open" style="color:#dcb862;width:16px;text-align:center"></i> ${esc(name)}`;
  container.appendChild(rootLabel);

  try {
    const items = await apiGet(`/ls?path=${encode(state.workspace)}`);
    appendTreeItems(items, container, 0);
  } catch (e) {
    container.innerHTML += `<div class="tree-error"><i class="fa-solid fa-triangle-exclamation"></i> ${esc(e.message)}</div>`;
  }
}

function appendTreeItems(items, container, level, insertBefore) {
  const frag = document.createDocumentFragment();
  for (const item of items) {
    const el = createTreeItem(item, level);
    frag.appendChild(el);
  }
  if (insertBefore) {
    container.insertBefore(frag, insertBefore);
  } else {
    container.appendChild(frag);
  }
}

function createTreeItem(item, level) {
  const el = document.createElement('div');
  el.className = `tree-item tree-item-${item.type}`;
  el.style.paddingLeft = `${8 + level * 16}px`;
  el.dataset.path = item.path;
  el.dataset.type = item.type;
  el.dataset.level = String(level);

  if (item.type === 'dir') {
    el.innerHTML =
      `<i class="fa-solid fa-chevron-right tree-arrow"></i>` +
      `<i class="fa-solid fa-folder" style="color:#dcb862;width:16px;text-align:center;flex-shrink:0"></i>` +
      `<span>${esc(item.name)}</span>`;
    el.addEventListener('click', (e) => { e.stopPropagation(); toggleDir(el, item.path, level); });
  } else {
    el.innerHTML =
      `<span class="tree-arrow-spacer"></span>` +
      iconHTML(item.name) +
      `<span>${esc(item.name)}</span>`;
    el.addEventListener('dblclick', () => openFile(item.path));
    el.addEventListener('click', () => selectTreeItem(el));
  }

  el.addEventListener('contextmenu', (e) => {
    e.preventDefault();
    showContextMenu(e, item);
  });

  return el;
}

async function toggleDir(el, dirPath, level) {
  const isOpen = el.dataset.open === '1';
  const arrow  = el.querySelector('.tree-arrow');
  const folder = el.querySelector('.fa-folder, .fa-folder-open');

  if (isOpen) {
    el.dataset.open = '0';
    if (arrow)  arrow.style.transform = '';
    if (folder) { folder.classList.replace('fa-folder-open', 'fa-folder'); }

    // Remove all children at level+1 or deeper
    const childLevel = level + 1;
    let next = el.nextElementSibling;
    while (next && parseInt(next.dataset.level || '0') >= childLevel) {
      const tmp = next;
      next = next.nextElementSibling;
      tmp.remove();
    }
  } else {
    el.dataset.open = '1';
    if (arrow)  arrow.style.transform = 'rotate(90deg)';
    if (folder) { folder.classList.replace('fa-folder', 'fa-folder-open'); }

    try {
      const items = await apiGet(`/ls?path=${encode(dirPath)}`);
      // Insert after el
      const insertBefore = el.nextElementSibling || null;
      for (const item of items.reverse()) {
        const child = createTreeItem(item, level + 1);
        el.parentNode.insertBefore(child, el.nextElementSibling);
      }
    } catch (e) {
      console.error('Tree expand error:', e);
    }
  }
}

function selectTreeItem(el) {
  document.querySelectorAll('.tree-item.selected')
    .forEach((i) => i.classList.remove('selected'));
  el.classList.add('selected');
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Context menu
// ═══════════════════════════════════════════════════════════════════════════════
function showContextMenu(ev, item) {
  const menu = document.getElementById('context-menu');
  const list = document.getElementById('ctx-list');
  list.innerHTML = '';

  const actions = item.type === 'file'
    ? [
        { icon: 'fa-regular fa-folder-open', label: 'Open', fn: () => openFile(item.path) },
        { sep: true },
        { icon: 'fa-regular fa-trash-can',   label: 'Delete', fn: () => deleteItem(item) },
      ]
    : [
        { icon: 'fa-regular fa-file-circle-plus', label: 'New File Here',   fn: () => newFileIn(item.path) },
        { icon: 'fa-solid fa-folder-plus',         label: 'New Folder Here', fn: () => newFolderIn(item.path) },
        { sep: true },
        { icon: 'fa-solid fa-arrows-rotate', label: 'Refresh', fn: () => refreshTree() },
      ];

  for (const a of actions) {
    if (a.sep) { list.appendChild(document.createElement('hr')); continue; }
    const li = document.createElement('li');
    li.innerHTML = `<i class="${a.icon}" style="width:14px;text-align:center"></i> ${a.label}`;
    li.addEventListener('click', () => { hideCtxMenu(); a.fn(); });
    list.appendChild(li);
  }

  // Position (keep on-screen)
  const mx = Math.min(ev.clientX, window.innerWidth  - 200);
  const my = Math.min(ev.clientY, window.innerHeight - 180);
  menu.style.left = `${mx}px`;
  menu.style.top  = `${my}px`;
  menu.classList.remove('hidden');
}

function hideCtxMenu() {
  document.getElementById('context-menu').classList.add('hidden');
}

async function deleteItem(item) {
  const ok = await window.electronAPI.confirm(`Delete "${item.name}"?`);
  if (!ok) return;
  try {
    await apiDelete(`/file?path=${encode(item.path)}`);
    if (state.tabs.has(item.path)) closeTab(item.path, true);
    refreshTree();
  } catch (e) { alert('Error: ' + e.message); }
}

async function newFileIn(folder) {
  const name = prompt('File name:');
  if (!name) return;
  const path = folder.replace(/\\/g, '/') + '/' + name;
  try {
    await apiPost('/file', { path, content: '' });
    await refreshTree();
    await openFile(path);
  } catch (e) { alert('Error: ' + e.message); }
}

async function newFolderIn(folder) {
  const name = prompt('Folder name:');
  if (!name) return;
  try {
    await apiPost('/mkdir', { path: folder.replace(/\\/g, '/') + '/' + name });
    refreshTree();
  } catch (e) { alert('Error: ' + e.message); }
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Editor tabs
// ═══════════════════════════════════════════════════════════════════════════════
async function openFile(rawPath) {
  const path = rawPath.replace(/\\/g, '/');

  if (state.tabs.has(path)) { switchTab(path); return; }

  try {
    const { content } = await apiGet(`/file?path=${encode(path)}`);
    const filename = path.split('/').pop();
    const lang     = langFor(filename);
    const model    = monaco.editor.createModel(
      content, lang, monaco.Uri.file(path),
    );
    state.tabs.set(path, { model, language: lang, modified: false });
    document.getElementById('welcome-screen').style.display = 'none';
    document.getElementById('monaco-container').style.display = 'block';
    renderTabs();
    switchTab(path);
  } catch (e) {
    console.error('openFile error:', e);
  }
}

function switchTab(path) {
  state.activeTab = path;
  const tab = state.tabs.get(path);
  if (!tab) return;

  monacoEditor.setModel(tab.model);

  const filename = path.split('/').pop();
  const ext = filename.includes('.') ? filename.split('.').pop().toUpperCase() : 'TEXT';
  document.getElementById('status-lang').textContent = ext;

  renderTabs();
  monacoEditor.focus();
}

function closeTab(path, force = false) {
  const tab = state.tabs.get(path);
  if (!tab) return;
  if (!force && tab.modified) {
    if (!confirm(`Close "${path.split('/').pop()}" without saving?`)) return;
  }
  tab.model.dispose();
  state.tabs.delete(path);

  if (state.activeTab === path) {
    state.activeTab = null;
    const keys = [...state.tabs.keys()];
    if (keys.length) {
      switchTab(keys[keys.length - 1]);
    } else {
      monacoEditor.setModel(null);
      document.getElementById('welcome-screen').style.display = 'flex';
      document.getElementById('monaco-container').style.display = 'none';
      document.getElementById('status-lang').textContent = '';
    }
  }
  renderTabs();
}

function renderTabs() {
  const bar = document.getElementById('tab-bar');
  bar.innerHTML = '';

  for (const [path, tab] of state.tabs) {
    const filename = path.split('/').pop();
    const active   = path === state.activeTab;

    const tabEl = document.createElement('div');
    tabEl.className = `tab${active ? ' tab-active' : ''}`;
    tabEl.title = path;
    tabEl.innerHTML =
      iconHTML(filename) +
      `<span class="tab-name">${esc(filename)}${tab.modified ? ' ●' : ''}</span>` +
      `<button class="tab-close" title="Close"><i class="fa-solid fa-xmark"></i></button>`;

    tabEl.addEventListener('click', (e) => {
      if (!e.target.closest('.tab-close')) switchTab(path);
    });
    tabEl.querySelector('.tab-close').addEventListener('click', (e) => {
      e.stopPropagation();
      closeTab(path);
    });
    bar.appendChild(tabEl);
  }
}

async function saveActiveFile() {
  if (!state.activeTab) return;
  const tab = state.tabs.get(state.activeTab);
  if (!tab) return;
  try {
    await apiPost('/file', { path: state.activeTab, content: tab.model.getValue() });
    tab.modified = false;
    renderTabs();
  } catch (e) {
    alert('Save error: ' + e.message);
  }
}

async function newFile() {
  const path = await window.electronAPI.saveFile({
    defaultPath: state.workspace,
    filters: [
      { name: 'Python', extensions: ['py'] },
      { name: 'JavaScript', extensions: ['js'] },
      { name: 'TypeScript', extensions: ['ts'] },
      { name: 'All Files', extensions: ['*'] },
    ],
  });
  if (!path) return;
  const nPath = path.replace(/\\/g, '/');
  try {
    await apiPost('/file', { path: nPath, content: '' });
    await refreshTree();
    await openFile(nPath);
  } catch (e) { alert('Error: ' + e.message); }
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Open Folder
// ═══════════════════════════════════════════════════════════════════════════════
async function openFolder() {
  const path = await window.electronAPI.openFolder();
  if (!path) return;
  state.workspace = path.replace(/\\/g, '/');
  await apiPost('/workspace', { path: state.workspace });
  const name = state.workspace.split('/').pop();
  document.getElementById('status-workspace').innerHTML =
    `<i class="fa-regular fa-folder-open"></i> ${esc(name)}`;
  await refreshTree();
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Chat
// ═══════════════════════════════════════════════════════════════════════════════

// Tool icons for the working bubble
const TOOL_ICON = {
  get_project_tree: 'fa-tree',
  list_directory:   'fa-folder-open',
  find_files:       'fa-magnifying-glass',
  get_file_info:    'fa-circle-info',
  read_file:        'fa-file-lines',
  read_file_chunk:  'fa-file-lines',
  search_in_file:   'fa-file-magnifying-glass',
  write_file:       'fa-pen-to-square',
  edit_file:        'fa-pen-to-square',
  create_directory: 'fa-folder-plus',
  move_path:        'fa-truck-moving',
  copy_file:        'fa-copy',
  delete_path:      'fa-trash-can',
};

let _workingBubble = null;
let _spinTimer     = null;
let _spinStart     = 0;

function showWorkingBubble() {
  _spinStart = Date.now();
  const msgs = document.getElementById('chat-messages');
  _workingBubble = document.createElement('div');
  _workingBubble.className = 'chat-working';
  _workingBubble.innerHTML =
    `<div class="working-header">` +
      `<span class="spinner">⠋</span>` +
      `<span style="margin-left:6px">AI работает</span>` +
      `<span class="working-elapsed">0s</span>` +
    `</div>` +
    `<div class="working-tools"></div>`;
  msgs.appendChild(_workingBubble);
  msgs.scrollTop = msgs.scrollHeight;

  const frames = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏';
  let fi = 0;
  _spinTimer = setInterval(() => {
    if (!_workingBubble) return;
    _workingBubble.querySelector('.spinner').textContent = frames[fi++ % frames.length];
    const elapsed = Math.round((Date.now() - _spinStart) / 1000);
    _workingBubble.querySelector('.working-elapsed').textContent = `${elapsed}s`;
  }, 120);
}

function addToolLine(name, args) {
  if (!_workingBubble) return;
  const icon    = TOOL_ICON[name] || 'fa-terminal';
  let   argStr  = '';
  try { argStr = JSON.stringify(JSON.parse(args)).slice(0, 60); }
  catch { argStr = String(args).slice(0, 60); }

  const div = _workingBubble.querySelector('.working-tools');
  const item = document.createElement('div');
  item.className = 'tool-call-item';
  item.innerHTML =
    `<i class="fa-solid ${icon}"></i>` +
    `<span>${esc(name)}</span>` +
    `<code>${esc(argStr)}</code>`;
  div.appendChild(item);
  document.getElementById('chat-messages').scrollTop = 999999;
}

function hideWorkingBubble() {
  if (_spinTimer) { clearInterval(_spinTimer); _spinTimer = null; }
  if (_workingBubble) { _workingBubble.remove(); _workingBubble = null; }
}

function appendBubble(role, text) {
  const msgs = document.getElementById('chat-messages');
  const div  = document.createElement('div');
  div.className = `chat-bubble chat-${role}`;
  div.innerHTML  = formatText(text);
  msgs.appendChild(div);
  msgs.scrollTop = msgs.scrollHeight;
}

function formatText(raw) {
  // Escape HTML first, then apply safe formatting
  const s = raw
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return s
    .replace(/```(\w*)\n([\s\S]*?)```/g, '<pre><code>$2</code></pre>')
    .replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\n/g, '<br>');
}

function setChatBusy(busy) {
  state.busy = busy;
  document.getElementById('btn-send').classList.toggle('hidden', busy);
  document.getElementById('btn-stop').classList.toggle('hidden', !busy);
}

async function stopChat() {
  try { await apiPost('/chat/abort', {}); } catch (_) {}
}

async function sendChat() {
  const input = document.getElementById('chat-input');
  const text  = input.value.trim();
  if (!text || state.busy) return;

  input.value = '';
  setChatBusy(true);

  appendBubble('user', text);
  showWorkingBubble();

  try {
    const res = await fetch(API + '/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text }),
    });

    const reader  = res.body.getReader();
    const decoder = new TextDecoder();
    let   buf     = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
          const ev = JSON.parse(line.slice(6));
          if (ev.type === 'tool') {
            addToolLine(ev.name, ev.args);
          } else if (ev.type === 'done') {
            hideWorkingBubble();
            appendBubble('ai', ev.text);
            if (state.workspace) refreshTree();
            await updateTokens();
            await updateUndoCount();
          } else if (ev.type === 'error') {
            hideWorkingBubble();
            appendBubble('error', ev.text);
          }
        } catch (_) {}
      }
    }
  } catch (e) {
    hideWorkingBubble();
    appendBubble('error', 'Connection error: ' + e.message);
  }

  setChatBusy(false);
}

async function clearChat() {
  if (!confirm('Clear chat history?')) return;
  await apiPost('/chat/clear', {});
  document.getElementById('chat-messages').innerHTML = '';
  await updateTokens();
  await updateUndoCount();
}

async function updateTokens() {
  try {
    const { used, total } = await apiGet('/chat/tokens');
    document.getElementById('token-display').textContent =
      `${used.toLocaleString()} / ${total.toLocaleString()} tokens`;
  } catch (_) {}
}

async function updateUndoCount() {
  try {
    const { count } = await apiGet('/undo/count');
    document.getElementById('undo-count').textContent = `(${count})`;
    document.getElementById('btn-undo').style.opacity = count > 0 ? '1' : '0.5';
  } catch (_) {}
}

async function undoAI() {
  try {
    const { results } = await apiPost('/undo', {});
    if (results.length) appendBubble('system', results.join('\n'));
    await refreshTree();
    await updateUndoCount();
  } catch (e) { alert('Undo error: ' + e.message); }
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Settings modal
// ═══════════════════════════════════════════════════════════════════════════════
let _providerPresets = {};

async function showSettings() {
  try {
    const [settings, providers] = await Promise.all([
      apiGet('/settings'),
      apiGet('/providers'),
    ]);
    _providerPresets = providers;

    const sel = document.getElementById('settings-provider');
    sel.innerHTML = '<option value="">Custom</option>';
    for (const name of Object.keys(providers)) {
      const o = document.createElement('option');
      o.value = name; o.textContent = name;
      sel.appendChild(o);
    }

    document.getElementById('settings-baseurl').value  = settings.base_url  || '';
    document.getElementById('settings-server').value   = settings.server    || '';
    document.getElementById('settings-port').value     = settings.port      || '';
    document.getElementById('settings-model').value    = settings.model     || '';
    document.getElementById('settings-apikey').value   = settings.api_key   || '';
    document.getElementById('settings-toolmode').value = settings.tool_mode || 'auto';

    document.getElementById('model-list').classList.add('hidden');
    document.getElementById('settings-modal').classList.remove('hidden');
  } catch (e) {
    alert('Error loading settings: ' + e.message);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('settings-provider').addEventListener('change', (e) => {
    const preset = _providerPresets[e.target.value];
    if (!preset) return;
    document.getElementById('settings-baseurl').value  = preset.base_url  || '';
    document.getElementById('settings-server').value   = preset.server    || '';
    document.getElementById('settings-port').value     = preset.port      || '';
    document.getElementById('settings-toolmode').value = preset.tool_mode || 'auto';
  });
});

async function saveSettings() {
  const port = parseInt(document.getElementById('settings-port').value, 10);
  if (isNaN(port)) { alert('Port must be a number'); return; }

  const data = {
    base_url:  document.getElementById('settings-baseurl').value.trim() || null,
    server:    document.getElementById('settings-server').value.trim(),
    port,
    model:     document.getElementById('settings-model').value.trim(),
    api_key:   document.getElementById('settings-apikey').value.trim() || 'ollama',
    tool_mode: document.getElementById('settings-toolmode').value,
  };
  try {
    await apiPost('/settings', data);
    document.getElementById('settings-modal').classList.add('hidden');
  } catch (e) { alert('Error saving: ' + e.message); }
}

async function listModels() {
  const btn = document.getElementById('btn-list-models');
  const sel = document.getElementById('model-list');
  btn.disabled = true;
  sel.classList.remove('hidden');
  sel.innerHTML = '<option>Loading…</option>';
  try {
    const models = await apiGet('/models');
    sel.innerHTML = '';
    for (const m of models) {
      const o = document.createElement('option');
      o.value = m; o.textContent = m;
      sel.appendChild(o);
    }
    sel.addEventListener('change', () => {
      document.getElementById('settings-model').value = sel.value;
    }, { once: true });
  } catch {
    sel.innerHTML = '<option>Error fetching models</option>';
  }
  btn.disabled = false;
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Resize handles
// ═══════════════════════════════════════════════════════════════════════════════
function initResize() {
  const sidebar   = document.getElementById('sidebar');
  const chatPanel = document.getElementById('chat-panel');
  const hLeft     = document.getElementById('handle-left');
  const hRight    = document.getElementById('handle-right');

  let dragging = null, startX = 0, startW = 0;

  function onDown(which, e) {
    dragging = which;
    startX   = e.clientX;
    startW   = which === 'left' ? sidebar.offsetWidth : chatPanel.offsetWidth;
    document.body.style.cursor = 'ew-resize';
    document.body.style.userSelect = 'none';
  }

  hLeft.addEventListener('mousedown',  (e) => onDown('left',  e));
  hRight.addEventListener('mousedown', (e) => onDown('right', e));

  document.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const delta = e.clientX - startX;
    if (dragging === 'left') {
      sidebar.style.width = sidebar.style.minWidth =
        `${Math.max(120, Math.min(480, startW + delta))}px`;
    } else {
      chatPanel.style.width = chatPanel.style.minWidth =
        `${Math.max(220, Math.min(600, startW - delta))}px`;
    }
  });

  document.addEventListener('mouseup', () => {
    if (!dragging) return;
    dragging = null;
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
    monacoEditor?.layout();
  });
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Keyboard shortcuts
// ═══════════════════════════════════════════════════════════════════════════════
function initKeys() {
  document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.key === 's') { e.preventDefault(); saveActiveFile(); return; }
    if (e.key === 'Escape') {
      document.getElementById('settings-modal').classList.add('hidden');
      hideCtxMenu();
    }
  });
}

// ═══════════════════════════════════════════════════════════════════════════════
//  Helpers
// ═══════════════════════════════════════════════════════════════════════════════
function esc(s) {
  return String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
function encode(s) { return encodeURIComponent(s); }

// ═══════════════════════════════════════════════════════════════════════════════
//  Init
// ═══════════════════════════════════════════════════════════════════════════════
async function init() {
  await initMonaco();

  // Restore workspace
  try {
    const ws = await apiGet('/workspace');
    if (ws.path) {
      state.workspace = ws.path.replace(/\\/g, '/');
      const name = state.workspace.split('/').pop();
      document.getElementById('status-workspace').innerHTML =
        `<i class="fa-regular fa-folder-open"></i> ${esc(name)}`;
      await refreshTree();
    }
  } catch (_) {}

  await Promise.all([updateTokens(), updateUndoCount()]);

  // Navbar
  document.getElementById('btn-open-folder').addEventListener('click', openFolder);
  document.getElementById('welcome-open-folder').addEventListener('click', openFolder);
  document.getElementById('btn-new-file').addEventListener('click', newFile);
  document.getElementById('btn-save').addEventListener('click', saveActiveFile);
  document.getElementById('btn-undo').addEventListener('click', undoAI);
  document.getElementById('btn-clear-chat').addEventListener('click', clearChat);
  document.getElementById('btn-settings').addEventListener('click', showSettings);
  document.getElementById('btn-refresh-tree').addEventListener('click', refreshTree);

  // Chat
  document.getElementById('btn-send').addEventListener('click', sendChat);
  document.getElementById('btn-stop').addEventListener('click', stopChat);
  document.getElementById('chat-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); }
  });

  // Settings modal
  document.getElementById('settings-close').addEventListener('click', () =>
    document.getElementById('settings-modal').classList.add('hidden'));
  document.getElementById('settings-cancel').addEventListener('click', () =>
    document.getElementById('settings-modal').classList.add('hidden'));
  document.getElementById('settings-save').addEventListener('click', saveSettings);
  document.getElementById('btn-list-models').addEventListener('click', listModels);
  document.getElementById('settings-modal').addEventListener('click', (e) => {
    if (e.target === document.getElementById('settings-modal'))
      document.getElementById('settings-modal').classList.add('hidden');
  });

  // Close context menu on outside click
  document.addEventListener('click', (e) => {
    if (!e.target.closest('#context-menu')) hideCtxMenu();
  });

  initResize();
  initKeys();
}

window.addEventListener('DOMContentLoaded', init);
