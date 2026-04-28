"""
AI Agent — Unlimited iterations with auto context compaction.

Core idea:
  • No fixed iteration limit — the agent runs until the task is done.
  • The agent has a personal scratchpad (save_note / read_notes tools).
  • When the conversation history grows past COMPACTION_THRESHOLD, the agent
    is asked to write a compact memo of its progress, the history is cleared,
    and work continues from the memo — transparently, without losing state.
  • Works reliably on any model with 32 k–131 k context windows.
"""

import json
import re
import shutil
import datetime
from pathlib import Path
from typing import Callable, Optional

from openai import OpenAI, APIConnectionError, APIStatusError

# ──────────────────────────────────────────────────────────────────────────────
#  Context-budget settings
#  All sizes are in *characters* (1 token ≈ 4 chars).
# ──────────────────────────────────────────────────────────────────────────────

# Compact history when the running messages list exceeds this many chars.
COMPACTION_THRESHOLD = 200_000

# Max tokens for the compaction response (the memo the AI writes).
# Larger memo = agent doesn't need to re-read files after reset.
COMPACTION_MEMO_TOKENS = 4_000

# Max tokens for a normal assistant reply.
RESP_RESERVE = 4_096

# Max chars of a tool result before truncation.
# Smaller = less context consumed per file read.
MAX_TOOL_RESULT = 6_000

# ──────────────────────────────────────────────────────────────────────────────
#  Misc limits
# ──────────────────────────────────────────────────────────────────────────────
MAX_FULL_LINES = 150
PARTIAL_HEAD = 60
MAX_CHUNK_LINES = 100

SKIP_DIRS = {
    '.git', '.svn', '.hg', '.venv', 'venv', 'env', '.env',
    '__pycache__', 'node_modules', '.idea', '.vs', '.vscode',
    'dist', 'build', '.next', '.nuxt', '.tox', 'target',
}

# ──────────────────────────────────────────────────────────────────────────────
#  Provider presets
# ──────────────────────────────────────────────────────────────────────────────
PROVIDER_PRESETS: dict[str, dict] = {
    'Ollama':     {'base_url': None, 'server': 'http://localhost', 'port': 11434, 'api_key': 'ollama',     'tool_mode': 'auto'},
    'LM Studio':  {'base_url': None, 'server': 'http://localhost', 'port': 1234,  'api_key': 'lm-studio', 'tool_mode': 'auto'},
    'llama.cpp':  {'base_url': None, 'server': 'http://localhost', 'port': 8080,  'api_key': 'llama.cpp', 'tool_mode': 'prompt'},
    'DeepSeek':   {'base_url': 'https://api.deepseek.com/v1',    'server': '', 'port': 443, 'api_key': '', 'tool_mode': 'native'},
    'OpenRouter': {'base_url': 'https://openrouter.ai/api/v1',   'server': '', 'port': 443, 'api_key': '', 'tool_mode': 'native'},
    'OpenAI':     {'base_url': 'https://api.openai.com/v1',      'server': '', 'port': 443, 'api_key': '', 'tool_mode': 'native'},
    'Custom':     {'base_url': None, 'server': 'http://localhost', 'port': 8080,  'api_key': '', 'tool_mode': 'auto'},
}


def _build_base_url(s: dict) -> str:
    base = s.get('base_url')
    if base:
        return base.rstrip('/')
    return f"{s.get('server', 'http://localhost').rstrip('/')}:{s.get('port', 11434)}/v1"


def _est(text: str) -> int:
    return max(1, len(str(text)) // 4)


def list_models(settings: dict) -> list[str]:
    try:
        client = OpenAI(api_key=settings.get('api_key', 'ollama'),
                        base_url=_build_base_url(settings), timeout=10)
        data = client.models.list()
        ids = sorted(m.id for m in data.data)
        return ids or ['(список пуст)']
    except Exception as e:
        return [f'(ошибка: {str(e)[:80]})']


# ──────────────────────────────────────────────────────────────────────────────
#  Change tracker (undo support)
# ──────────────────────────────────────────────────────────────────────────────
class ChangeTracker:
    def __init__(self):
        self._log: list[dict] = []

    def _already(self, path: str) -> bool:
        return any(e.get('path') == path and e['op'] in ('create_file', 'modify')
                   for e in self._log)

    def on_write(self, path: Path, existed: bool, original: Optional[str]):
        s = str(path)
        if self._already(s):
            return
        if existed and original is not None:
            self._log.append(
                {'op': 'modify',      'path': s, 'original': original})
        else:
            self._log.append({'op': 'create_file', 'path': s})

    def on_edit(self, path: Path, original: str):
        s = str(path)
        if not self._already(s):
            self._log.append({'op': 'modify', 'path': s, 'original': original})

    def on_delete_file(self, path: Path, original: str):
        s = str(path)
        for i, e in enumerate(self._log):
            if e.get('path') == s and e['op'] == 'create_file':
                self._log.pop(i)
                return
        for i, e in enumerate(self._log):
            if e.get('path') == s and e['op'] == 'modify':
                self._log[i] = {'op': 'delete_file',
                                'path': s, 'original': e['original']}
                return
        self._log.append(
            {'op': 'delete_file', 'path': s, 'original': original})

    def on_create_dir(self, path: Path, existed: bool):
        if not existed:
            self._log.append({'op': 'create_dir', 'path': str(path)})

    def on_move(self, src: Path, dst: Path):
        self._log.append({'op': 'move', 'src': str(src), 'dst': str(dst)})

    def on_copy(self, dst: Path):
        if not self._already(str(dst)):
            self._log.append({'op': 'create_file', 'path': str(dst)})

    def on_delete_dir(self, path: Path):
        self._log.append({'op': 'delete_dir', 'path': str(path)})

    @property
    def count(self) -> int:
        return len(self._log)

    def undo_all(self) -> list[str]:
        results: list[str] = []
        for entry in reversed(self._log):
            op = entry['op']
            try:
                if op == 'create_file':
                    p = Path(entry['path'])
                    if p.exists():
                        p.unlink()
                        results.append(f'✓ Удалён: {entry["path"]}')
                    else:
                        results.append(f'⚠ Уже нет: {entry["path"]}')
                elif op in ('modify', 'delete_file'):
                    p = Path(entry['path'])
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(entry['original'], encoding='utf-8')
                    results.append(f'✓ Восстановлен: {entry["path"]}')
                elif op == 'create_dir':
                    p = Path(entry['path'])
                    if p.is_dir():
                        try:
                            p.rmdir()
                            results.append(f'✓ Удалена папка: {entry["path"]}')
                        except:
                            results.append(
                                f'⚠ Папка не пуста: {entry["path"]}')
                elif op == 'delete_dir':
                    Path(entry['path']).mkdir(parents=True, exist_ok=True)
                    results.append(f'✓ Воссоздана папка: {entry["path"]}')
                elif op == 'move':
                    dst, src = Path(entry['dst']), Path(entry['src'])
                    if dst.exists():
                        src.parent.mkdir(parents=True, exist_ok=True)
                        dst.rename(src)
                        results.append(
                            f'✓ Перемещено обратно: {entry["dst"]} → {entry["src"]}')
            except Exception as e:
                results.append(
                    f'✗ Ошибка отмены {entry.get("path", "?")}: {e}')
        self._log.clear()
        return results

    def clear(self):
        self._log.clear()


# ──────────────────────────────────────────────────────────────────────────────
#  File system tools
# ──────────────────────────────────────────────────────────────────────────────
class FileTools:
    def __init__(self, workspace: str = '.'):
        self.workspace = Path(workspace).resolve()
        self.tracker = ChangeTracker()

    def _resolve(self, path: str) -> Path:
        p = Path(path)
        base = p if p.is_absolute() else (self.workspace / p)
        try:
            return base.resolve()
        except:
            return base

    def _sandbox(self, resolved: Path) -> Optional[str]:
        try:
            resolved.relative_to(self.workspace)
            return None
        except ValueError:
            return (f'🚫 Доступ запрещён: путь за пределами проекта.\n'
                    f'  Запрошено: {resolved}\n  Проект: {self.workspace}')

    # ── exploration ───────────────────────────────────────────────────────────
    def get_project_tree(self, max_depth: int = 4) -> str:
        max_depth = min(int(max_depth), 6)

        def _walk(path: Path, prefix: str, depth: int) -> list[str]:
            if depth > max_depth:
                return [f'{prefix}└── ...']
            lines: list[str] = []
            try:
                items = sorted(path.iterdir(), key=lambda x: (
                    x.is_file(), x.name.lower()))
                items = [
                    i for i in items if i.name not in SKIP_DIRS and not i.name.startswith('.')]
                for idx, item in enumerate(items):
                    last = (idx == len(items) - 1)
                    conn = '└── ' if last else '├── '
                    lines.append(
                        f'{prefix}{conn}{item.name}{"/" if item.is_dir() else ""}')
                    if item.is_dir():
                        lines.extend(
                            _walk(item, prefix + ('    ' if last else '│   '), depth + 1))
            except PermissionError:
                lines.append(f'{prefix}  [нет доступа]')
            return lines
        root = self.workspace
        tree_lines = [f'{root.name}/']
        tree_lines.extend(_walk(root, '', 0))
        try:
            n = sum(1 for f in root.rglob('*')
                    if f.is_file() and not any(s in f.parts for s in SKIP_DIRS)
                    and not f.name.startswith('.'))
            tree_lines.append(f'\n({n} файлов всего)')
        except Exception:
            pass
        out = '\n'.join(tree_lines)
        if len(out) > 4_000:
            lines = out.split('\n')
            out = '\n'.join(lines[:100]) + \
                f'\n  ... ещё {len(lines)-100} строк'
        return out

    def list_directory(self, path: str) -> str:
        p = self._resolve(path)
        if not p.exists():
            return f'ERROR: не найдено — {path}'
        if not p.is_dir():
            return f'ERROR: не папка — {path}'
        try:
            items = sorted(p.iterdir(), key=lambda x: (
                x.is_file(), x.name.lower()))
            rows = []
            for item in items:
                if item.is_dir():
                    try:
                        n = sum(1 for _ in item.iterdir())
                    except:
                        n = '?'
                    rows.append(f'  DIR   {item.name}/  ({n} элементов)')
                else:
                    rows.append(
                        f'  FILE  {item.name}  ({item.stat().st_size:,} B)')
            return f'[{path}]  {len(rows)} элементов\n' + ('\n'.join(rows) if rows else '  (пусто)')
        except Exception as e:
            return f'ERROR: {e}'

    def find_files(self, pattern: str, directory: str = '.') -> str:
        base = self._resolve(directory)
        if not base.exists():
            return f'ERROR: не найдено — {directory}'
        try:
            matches = [m for m in sorted(base.rglob(pattern))
                       if not any(s in m.parts for s in SKIP_DIRS)
                       and not m.name.startswith('.')]
            if not matches:
                return f'Не найдено "{pattern}" в {directory}'
            lines = [f'Найдено {len(matches)} совпадений для "{pattern}":']
            for m in matches[:60]:
                try:
                    rel = m.relative_to(self.workspace)
                except:
                    rel = m
                lines.append(
                    f'  {"DIR " if m.is_dir() else "FILE"}  {rel}{"/" if m.is_dir() else ""}')
            if len(matches) > 60:
                lines.append(f'  ... и ещё {len(matches)-60}')
            return '\n'.join(lines)
        except Exception as e:
            return f'ERROR: {e}'

    def get_file_info(self, path: str) -> str:
        p = self._resolve(path)
        if not p.exists():
            return f'ERROR: не найдено — {path}'
        try:
            st = p.stat()
            mtime = datetime.datetime.fromtimestamp(
                st.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            info = [f'Path: {p}', f'Type: {"Dir" if p.is_dir() else "File"}',
                    f'Size: {st.st_size:,} bytes', f'Modified: {mtime}']
            if p.is_file():
                try:
                    c = p.read_text(encoding='utf-8', errors='replace')
                    info += [f'Lines: {len(c.splitlines())}',
                             f'Chars: {len(c):,}']
                except:
                    pass
            return '\n'.join(info)
        except Exception as e:
            return f'ERROR: {e}'

    # ── reading ───────────────────────────────────────────────────────────────
    def read_file(self, path: str) -> str:
        p = self._resolve(path)
        if not p.exists():
            return f'ERROR: не найдено — {path}'
        if not p.is_file():
            return f'ERROR: не файл — {path}'
        try:
            lines = p.read_text(
                encoding='utf-8', errors='replace').splitlines()
            n = len(lines)
            def fmt(i, l): return f'{i+1:5d} │ {l}'
            if n <= MAX_FULL_LINES:
                return f'[{path}]  {n} строк\n' + '\n'.join(fmt(i, l) for i, l in enumerate(lines))
            head = '\n'.join(fmt(i, l)
                             for i, l in enumerate(lines[:PARTIAL_HEAD]))
            return (f'[{path}]  {n} строк — показаны 1–{PARTIAL_HEAD}\n{head}\n'
                    f'[... ещё {n-PARTIAL_HEAD} строк — используй read_file_chunk ...]')
        except Exception as e:
            return f'ERROR: {e}'

    def read_file_chunk(self, path: str, start_line: int, end_line: int) -> str:
        p = self._resolve(path)
        if not p.exists():
            return f'ERROR: не найдено — {path}'
        try:
            lines = p.read_text(
                encoding='utf-8', errors='replace').splitlines()
            n = len(lines)
            s = max(0, start_line - 1)
            e = min(n, min(end_line, start_line + MAX_CHUNK_LINES - 1))
            body = '\n'.join(f'{s+i+1:5d} │ {lines[s+i]}' for i in range(e-s))
            return f'[{path}]  строки {s+1}–{e} из {n}\n{body}'
        except Exception as ex:
            return f'ERROR: {ex}'

    def search_in_file(self, path: str, query: str) -> str:
        p = self._resolve(path)
        if not p.exists():
            return f'ERROR: не найдено — {path}'
        try:
            lines = p.read_text(
                encoding='utf-8', errors='replace').splitlines()
            pat = re.compile(re.escape(query), re.IGNORECASE)
            results = []
            for i, line in enumerate(lines):
                if pat.search(line):
                    lo, hi = max(0, i-3), min(len(lines), i+4)
                    block = '\n'.join(
                        f'{">>":>4} {j+1:5d} │ {lines[j]}' if j == i
                        else f'     {j+1:5d} │ {lines[j]}'
                        for j in range(lo, hi)
                    )
                    results.append(block)
                    if len(results) >= 5:
                        results.append('  ... (первые 5 совпадений)')
                        break
            if not results:
                return f'Не найдено "{query}" в {path}'
            return f'Совпадения для "{query}" в [{path}]:\n\n' + '\n─\n'.join(results)
        except Exception as e:
            return f'ERROR: {e}'

    # ── writing ───────────────────────────────────────────────────────────────
    def write_file_append(self, path: str, content: str) -> str:
        p = self._resolve(path)
        if err := self._sandbox(p):
            return err
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open('a', encoding='utf-8') as f:
                f.write(content)
            return f'OK: дозаписано в {path}  (+{len(content.splitlines())} строк)'
        except Exception as e:
            return f'ERROR: {e}'

    def write_file(self, path: str, content: str) -> str:
        p = self._resolve(path)
        if err := self._sandbox(p):
            return err
        existed = p.exists() and p.is_file()
        original = None
        if existed:
            try:
                original = p.read_text(encoding='utf-8', errors='replace')
            except:
                pass
        self.tracker.on_write(p, existed, original)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding='utf-8')
            return f'OK: {"перезаписан" if existed else "создан"}  {path}  ({len(content.splitlines())} строк)'
        except Exception as e:
            return f'ERROR: {e}'

    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        p = self._resolve(path)
        if err := self._sandbox(p):
            return err
        if not p.exists():
            return f'ERROR: не найдено — {path}'
        try:
            src = p.read_text(encoding='utf-8')
            if old_text not in src:
                return (f'ERROR: old_text не найден в {path}.\n'
                        f'Файл начинается с: {src[:300].replace(chr(10), "↵")}...\n'
                        'Подсказка: используй search_in_file для проверки точного текста.')
            self.tracker.on_edit(p, src)
            p.write_text(src.replace(old_text, new_text, 1), encoding='utf-8')
            return f'OK: правка применена → {path}'
        except Exception as e:
            return f'ERROR: {e}'

    def create_directory(self, path: str) -> str:
        p = self._resolve(path)
        if err := self._sandbox(p):
            return err
        existed = p.exists()
        self.tracker.on_create_dir(p, existed)
        try:
            p.mkdir(parents=True, exist_ok=True)
            return f'OK: папка {"уже существует" if existed else "создана"} → {path}'
        except Exception as e:
            return f'ERROR: {e}'

    def move_path(self, source: str, destination: str) -> str:
        src = self._resolve(source)
        dst = self._resolve(destination)
        if err := self._sandbox(src):
            return err
        if err := self._sandbox(dst):
            return err
        if not src.exists():
            return f'ERROR: не найдено — {source}'
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            self.tracker.on_move(src, dst)
            shutil.move(str(src), str(dst))
            return f'OK: перемещено  {source}  →  {destination}'
        except Exception as e:
            return f'ERROR: {e}'

    def copy_file(self, source: str, destination: str) -> str:
        src = self._resolve(source)
        dst = self._resolve(destination)
        if err := self._sandbox(dst):
            return err
        if not src.exists():
            return f'ERROR: не найдено — {source}'
        if not src.is_file():
            return f'ERROR: не файл — {source}'
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dst))
            self.tracker.on_copy(dst)
            return f'OK: скопировано  {source}  →  {destination}'
        except Exception as e:
            return f'ERROR: {e}'

    def delete_path(self, path: str, recursive: bool = False) -> str:
        p = self._resolve(path)
        if err := self._sandbox(p):
            return err
        if not p.exists():
            return f'ERROR: не найдено — {path}'
        try:
            if p.is_file():
                original = p.read_text(encoding='utf-8', errors='replace')
                self.tracker.on_delete_file(p, original)
                p.unlink()
                return f'OK: файл удалён → {path}'
            elif p.is_dir():
                if recursive:
                    for f in p.rglob('*'):
                        if f.is_file():
                            try:
                                self.tracker.on_delete_file(f, f.read_text(
                                    encoding='utf-8', errors='replace'))
                            except:
                                pass
                    self.tracker.on_delete_dir(p)
                    shutil.rmtree(str(p))
                    return f'OK: папка рекурсивно удалена → {path}'
                else:
                    p.rmdir()
                    self.tracker.on_delete_dir(p)
                    return f'OK: пустая папка удалена → {path}'
        except OSError as e:
            if 'not empty' in str(e).lower():
                return 'ERROR: папка не пустая — используй recursive=true'
            return f'ERROR: {e}'
        except Exception as e:
            return f'ERROR: {e}'

    def dispatch(self, name: str, args: dict) -> str:
        fn = {
            'get_project_tree':  self.get_project_tree,
            'list_directory':    self.list_directory,
            'find_files':        self.find_files,
            'get_file_info':     self.get_file_info,
            'read_file':         self.read_file,
            'read_file_chunk':   self.read_file_chunk,
            'search_in_file':    self.search_in_file,
            'write_file':        self.write_file,
            'write_file_append': self.write_file_append,
            'edit_file':         self.edit_file,
            'create_directory':  self.create_directory,
            'move_path':         self.move_path,
            'copy_file':         self.copy_file,
            'delete_path':       self.delete_path,
        }.get(name)
        if fn is None:
            return f'ERROR: неизвестный инструмент "{name}"'
        try:
            return fn(**args)
        except TypeError as e:
            return f'ERROR: неверные аргументы для "{name}" — {e}'


# ──────────────────────────────────────────────────────────────────────────────
#  Tool definitions (sent to the model)
# ──────────────────────────────────────────────────────────────────────────────
TOOLS = [
    # ── Scratchpad ────────────────────────────────────────────────────────────
    {'type': 'function', 'function': {
        'name': 'save_note',
        'description': (
            'Save a note to your personal scratchpad. Notes survive context compaction. '
            'Use to remember: task plan, discovered file structure, progress, decisions, TODOs. '
            'Call save_note BEFORE context gets large to avoid losing information.'
        ),
        'parameters': {'type': 'object', 'properties': {
            'key':     {'type': 'string', 'description': 'Note label, e.g. "plan", "progress", "structure"'},
            'content': {'type': 'string', 'description': 'Note content (be concise — under 500 words)'},
        }, 'required': ['key', 'content']},
    }},
    {'type': 'function', 'function': {
        'name': 'read_notes',
        'description': 'Read all notes from your scratchpad.',
        'parameters': {'type': 'object', 'properties': {}},
    }},
    # ── Exploration ───────────────────────────────────────────────────────────
    {'type': 'function', 'function': {
        'name': 'get_project_tree',
        'description': 'Show the full directory tree. Call this first on an unfamiliar project.',
        'parameters': {'type': 'object', 'properties': {
            'max_depth': {'type': 'integer', 'description': 'Directory levels (default 4, max 6)'},
        }},
    }},
    {'type': 'function', 'function': {
        'name': 'list_directory',
        'description': 'List immediate contents of a directory with sizes.',
        'parameters': {'type': 'object', 'properties': {
            'path': {'type': 'string'},
        }, 'required': ['path']},
    }},
    {'type': 'function', 'function': {
        'name': 'find_files',
        'description': "Find files matching a glob pattern. E.g.: '*.py', '**/*.test.js'",
        'parameters': {'type': 'object', 'properties': {
            'pattern':   {'type': 'string'},
            'directory': {'type': 'string', 'description': "Root to search (default '.')"},
        }, 'required': ['pattern']},
    }},
    {'type': 'function', 'function': {
        'name': 'get_file_info',
        'description': 'Get metadata: size, line count, last-modified.',
        'parameters': {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': ['path']},
    }},
    # ── Reading ───────────────────────────────────────────────────────────────
    {'type': 'function', 'function': {
        'name': 'read_file',
        'description': ('Read a file. ≤150 lines → full content. Larger → first 60 lines only; '
                        'use read_file_chunk for the rest.'),
        'parameters': {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': ['path']},
    }},
    {'type': 'function', 'function': {
        'name': 'read_file_chunk',
        'description': 'Read specific line range from a file (max 100 lines, 1-based).',
        'parameters': {'type': 'object', 'properties': {
            'path':       {'type': 'string'},
            'start_line': {'type': 'integer'},
            'end_line':   {'type': 'integer'},
        }, 'required': ['path', 'start_line', 'end_line']},
    }},
    {'type': 'function', 'function': {
        'name': 'search_in_file',
        'description': 'Search text/regex in a file. Returns up to 5 hits with ±3 lines context.',
        'parameters': {'type': 'object', 'properties': {
            'path':  {'type': 'string'},
            'query': {'type': 'string'},
        }, 'required': ['path', 'query']},
    }},
    # ── Writing ───────────────────────────────────────────────────────────────
    {'type': 'function', 'function': {
        'name': 'write_file',
        'description': (
            'Create or overwrite a file with the FIRST chunk of content. '
            'HARD LIMIT: content must be under 1500 characters. '
            'For larger files use write_file (chunk 1) + write_file_append (chunks 2+). '
            'NEVER put more than 1500 chars in content.'
        ),
        'parameters': {'type': 'object', 'properties': {
            'path':    {'type': 'string'},
            'content': {'type': 'string'},
        }, 'required': ['path', 'content']},
    }},
    {'type': 'function', 'function': {
        'name': 'write_file_append',
        'description': (
            'Append a chunk of content to a file. '
            'CHUNK SIZE LIMIT: each call must be under 1500 characters. '
            'Use write_file for chunk 1, then write_file_append for chunks 2, 3, … '
            'Split at logical boundaries (end of function/block).'
        ),
        'parameters': {'type': 'object', 'properties': {
            'path':    {'type': 'string'},
            'content': {'type': 'string', 'description': 'Text to append'},
        }, 'required': ['path', 'content']},
    }},
    {'type': 'function', 'function': {
        'name': 'edit_file',
        'description': ('Replace the FIRST occurrence of an exact string in a file. '
                        'old_text must match exactly (indentation, newlines). '
                        'Use search_in_file first to confirm exact text.'),
        'parameters': {'type': 'object', 'properties': {
            'path':     {'type': 'string'},
            'old_text': {'type': 'string'},
            'new_text': {'type': 'string'},
        }, 'required': ['path', 'old_text', 'new_text']},
    }},
    # ── Directory ops ─────────────────────────────────────────────────────────
    {'type': 'function', 'function': {
        'name': 'create_directory',
        'description': 'Create a directory and all missing parents.',
        'parameters': {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': ['path']},
    }},
    {'type': 'function', 'function': {
        'name': 'move_path',
        'description': 'Move or rename a file/directory.',
        'parameters': {'type': 'object', 'properties': {
            'source':      {'type': 'string'},
            'destination': {'type': 'string'},
        }, 'required': ['source', 'destination']},
    }},
    {'type': 'function', 'function': {
        'name': 'copy_file',
        'description': 'Copy a file to a new location.',
        'parameters': {'type': 'object', 'properties': {
            'source':      {'type': 'string'},
            'destination': {'type': 'string'},
        }, 'required': ['source', 'destination']},
    }},
    {'type': 'function', 'function': {
        'name': 'delete_path',
        'description': 'Delete a file or directory (recursive for dirs).',
        'parameters': {'type': 'object', 'properties': {
            'path':      {'type': 'string'},
            'recursive': {'type': 'boolean'},
        }, 'required': ['path']},
    }},
]

# ──────────────────────────────────────────────────────────────────────────────
#  System prompt
# ──────────────────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """\
You are an expert AI coding assistant inside a lightweight IDE.
You explore, create, read, edit, move, copy and delete files using tools.
You also have a personal scratchpad (save_note / read_notes).

## Workflow
1. Start with get_project_tree to understand the structure.
2. Before modifying a large file, use search_in_file to locate the section, then read_file_chunk.
3. For new projects — create directory structure first, then files one by one.

## Scratchpad rules (IMPORTANT)
- Use save_note PROACTIVELY to record your plan, discovered structure, and progress.
- Notes survive context resets — always write key information to notes.
- Suggested note keys: "plan", "structure", "progress", "todo", "decisions".
- After a context reset you will see [CONTEXT RESET] — do NOT re-read files;
  trust your memo and notes, execute the next action immediately.

## Avoid re-reading files
- Once you have read a file, NEVER read it again in the same session unless the content
  has changed and you need to verify it.
- Use save_note to store key code snippets or file paths you'll need later.
- Excessive file reading wastes context and causes repeated compaction loops.

## Writing large files — MANDATORY RULE
- THE HARD LIMIT IS 1500 CHARACTERS PER TOOL CALL. No exceptions.
- The server crashes with a JSON parse error if you exceed this limit.
- For ANY file: split into chunks of max 1500 chars each.
  - Call write_file with chunk 1 (≤1500 chars)
  - Call write_file_append with chunk 2 (≤1500 chars)
  - Call write_file_append with chunk 3 (≤1500 chars)
  - … repeat until file is complete
- Split at the end of a function, class, or block — never mid-string.
- Count characters before sending: if chunk > 1500 chars, split it further.

## General rules
- ALWAYS use tools to actually create/modify files — never just describe what to do.
- Be concise. Confirm briefly after each completed step.
- If a tool returns an error, analyse it and retry with a fix.
- Token budget is limited: avoid reading large files whole; use search + chunk.
- After moving/copying/deleting, use list_directory to verify.
"""

# Prompt sent to compaction call (not shown to model as its "task")
_COMPACTION_PROMPT = """\
SYSTEM: Your conversation history is getting large and must be compressed.

Write a DETAILED MEMO (use all available tokens) covering:
1. The original user task (full description)
2. What has been FULLY completed (list every created/modified file with its exact path)
3. For each file that still needs to be written/edited: include the EXACT content or \
the exact changes needed — do NOT just say "write styles" — include the actual code \
so you won't need to re-read files after the reset
4. What is the VERY NEXT action to take (be specific: which file, which edit, which content)
5. Any important decisions, error patterns, or constraints discovered

CRITICAL: Include enough code/content detail that you can continue working WITHOUT \
reading any files again after the reset. The goal is to NEVER re-read a file \
you already processed.
"""

# Prompt injected after compaction to resume the AI
_RESUME_PROMPT = """\
[CONTEXT RESET — conversation history was compressed to save context space]

Your detailed memo from before the reset:
{memo}

Your saved notes:
{notes}

IMPORTANT RULES AFTER RESET:
- DO NOT re-read files you already read before the reset — your memo contains everything you need.
- DO NOT call get_project_tree or list_directory unless you genuinely need a path you don't have.
- Your memo contains the exact next action — execute it immediately.
- Only read a file if the memo explicitly says its content is unknown/missing.

Continue the task now — start with the very next action described in your memo.
"""


# ──────────────────────────────────────────────────────────────────────────────
#  Context manager (lightweight — tracks size for compaction trigger)
# ──────────────────────────────────────────────────────────────────────────────
class ContextManager:
    """Stores conversation history and reports token stats."""

    def __init__(self):
        self.history: list[dict] = []
        self._total_in = 0
        self._total_out = 0

    def push(self, msg: dict):
        self.history.append(msg)

    def push_many(self, msgs: list[dict]):
        self.history.extend(msgs)

    def get(self) -> list[dict]:
        return list(self.history)

    def clear(self):
        self.history.clear()

    def token_stats(self) -> tuple[int, int]:
        used = self._total_in + self._total_out
        return used, 60_000


# ──────────────────────────────────────────────────────────────────────────────
#  AI Agent
# ──────────────────────────────────────────────────────────────────────────────
class AIAgent:
    def __init__(self, settings: dict, save_cb=None):
        self.settings = settings
        self.save_cb = save_cb      # optional () -> None, called when settings change internally
        self.ctx = ContextManager()
        self.fs = FileTools('.')
        self._notes: dict[str, str] = {}   # AI's personal scratchpad

    def update_settings(self, settings: dict):
        self.settings = settings

    def set_workspace(self, path: str):
        self.fs.workspace = Path(path).resolve()

    @property
    def tracker(self) -> ChangeTracker:
        return self.fs.tracker

    def undo_all(self) -> list[str]:
        return self.fs.tracker.undo_all()

    # ── Client ────────────────────────────────────────────────────────────────
    def _client(self) -> OpenAI:
        s = self.settings
        url = s.get(
            'base_url') or f"{s.get('server', 'http://localhost')}:{s.get('port', 11434)}/v1"
        return OpenAI(api_key=s.get('api_key', 'ollama'),
                      base_url=url.rstrip('/'), timeout=None)

    # ── Scratchpad tools ──────────────────────────────────────────────────────
    def _save_note(self, key: str, content: str) -> str:
        self._notes[key] = content
        return f'OK: заметка "{key}" сохранена ({len(content)} символов)'

    def _read_notes(self) -> str:
        if not self._notes:
            return '(заметок нет)'
        return '\n\n'.join(f'[{k}]:\n{v}' for k, v in self._notes.items())

    def _notes_block(self) -> str:
        if not self._notes:
            return ''
        return '## Мои заметки\n' + self._read_notes()

    # ── Context compaction ────────────────────────────────────────────────────
    def _messages_chars(self, messages: list[dict]) -> int:
        """Rough character count of all messages."""
        total = 0
        for m in messages:
            c = m.get('content') or ''
            if isinstance(c, list):
                c = ' '.join(p.get('text', '')
                             for p in c if isinstance(p, dict))
            total += len(str(c))
            # also count tool_calls / tool results
            for tc in m.get('tool_calls', []):
                total += len(str(tc))
        return total

    def _compact(
        self,
        messages: list[dict],
        client: OpenAI,
        on_tool_call: Optional[Callable],
    ) -> list[dict]:
        """
        Ask the model to write a compact memo of the conversation so far,
        then return a fresh messages list seeded with that memo.
        The original system prompt is NOT included here — it will be prepended
        by the caller before each API call.
        """
        if on_tool_call:
            on_tool_call(
                'compact_context',
                {'chars': self._messages_chars(messages)},
                '🗜 Контекст переполняется — создаю конспект и очищаю историю...',
            )

        # Ask for compaction (use the current full messages as context)
        compact_req = messages + \
            [{'role': 'user', 'content': _COMPACTION_PROMPT}]
        try:
            resp = client.chat.completions.create(
                model=self.settings.get('model', 'llama3.2'),
                messages=compact_req,
                max_tokens=COMPACTION_MEMO_TOKENS,
                temperature=0.1,
            )
            memo = resp.choices[0].message.content or '(пустой конспект)'
            if resp.usage:
                self.ctx._total_in += resp.usage.prompt_tokens or 0
                self.ctx._total_out += resp.usage.completion_tokens or 0
        except Exception as e:
            memo = f'(конспект не удался: {e})'

        if on_tool_call:
            on_tool_call(
                'compact_context',
                {'memo_len': len(memo)},
                f'✓ Конспект создан ({len(memo)} символов). Продолжаю с чистым контекстом.',
            )

        # Build fresh context (no assistant prefill — incompatible with thinking mode)
        resume_text = _RESUME_PROMPT.format(
            memo=memo,
            notes=self._read_notes(),
        )
        return [{'role': 'user', 'content': resume_text}]

    # ── Tool dispatch (fs tools + scratchpad) ─────────────────────────────────
    def _dispatch(self, name: str, args: dict) -> str:
        if name == 'save_note':
            return self._save_note(args.get('key', 'note'), args.get('content', ''))
        if name == 'read_notes':
            return self._read_notes()

        # Авто-разбиение: если модель передала слишком большой content в write_file,
        # автоматически разбиваем на write_file + write_file_append чанки.
        if name == 'write_file' and 'content' in args and len(args['content']) > 2000:
            return self._chunked_write(args.get('path', ''), args['content'])

        return self.fs.dispatch(name, args)

    def _chunked_write(self, path: str, content: str, chunk_size: int = 1500) -> str:
        """Записывает большой файл чанками через write_file + write_file_append."""
        results = []
        first_chunk = content[:chunk_size]
        r = self.fs.write_file(path, first_chunk)
        results.append(r)
        offset = chunk_size
        chunk_num = 2
        while offset < len(content):
            chunk = content[offset:offset + chunk_size]
            r = self.fs.write_file_append(path, chunk)
            results.append(f'  chunk {chunk_num}: {r}')
            offset += chunk_size
            chunk_num += 1
        return '\n'.join(results)

    # ──────────────────────────────────────────────────────────────────────────
    #  Main chat entry point
    # ──────────────────────────────────────────────────────────────────────────
    def chat(
        self,
        user_text: str,
        on_tool_call: Optional[Callable[[str, dict, str], None]] = None,
        abort_event=None,
    ) -> str:
        self.ctx.push({'role': 'user', 'content': user_text})
        mode = self.settings.get('tool_mode', 'auto')

        if mode == 'prompt':
            return self._run_prompt(on_tool_call, abort_event)
        try:
            return self._run_native(on_tool_call, abort_event)
        except _JinjaError:
            self.settings['tool_mode'] = 'prompt'
            banner = ('⚠️ Авто-переключение: сервер требует --jinja.\n'
                      'Переключился на Prompt-режим до перезапуска.\n\n')
            return banner + self._run_prompt(on_tool_call, abort_event)

    # ──────────────────────────────────────────────────────────────────────────
    #  Native Tools API  (unlimited iterations + auto-compaction)
    # ──────────────────────────────────────────────────────────────────────────
    def _run_native(self, on_tool_call: Optional[Callable], abort_event=None) -> str:
        system_msg = {'role': 'system', 'content': SYSTEM_PROMPT}
        # Start with recent conversation history
        messages = list(self.ctx.get())
        client = self._client()
        compactions = 0

        for _iter in range(99_999):   # effectively unlimited

            # ── abort check ───────────────────────────────────────────────────
            if abort_event and abort_event.is_set():
                return '⛔ Остановлено.'

            # ── auto-compact if context too large ─────────────────────────────
            if self._messages_chars(messages) > COMPACTION_THRESHOLD:
                messages = self._compact(messages, client, on_tool_call)
                compactions += 1

            # ── build full message list (system always first) ─────────────────
            api_msgs = [system_msg] + messages

            # ── call the model ────────────────────────────────────────────────
            try:
                resp = client.chat.completions.create(
                    model=self.settings.get('model', 'llama3.2'),
                    messages=api_msgs,
                    tools=TOOLS,
                    tool_choice='auto',
                    max_tokens=RESP_RESERVE,
                    temperature=0.15,
                )
            except APIConnectionError as e:
                return f'❌ Ошибка соединения: {e}\n\nПроверьте сервер в ⚙ Настройках.'
            except APIStatusError as e:
                if e.status_code == 500 and 'jinja' in str(e).lower():
                    raise _JinjaError(str(e))
                if e.status_code == 500 and ('parse error' in str(e).lower()
                                             or 'failed to parse' in str(e).lower()):
                    # Сразу переключаемся в prompt-режим — там мы сами парсим
                    # JSON из текста модели, и ограничение сервера не мешает.
                    if on_tool_call:
                        on_tool_call(
                            'switch_mode',
                            {'from': 'native', 'to': 'prompt'},
                            '⚠️ Авто-переключение в prompt-режим (сервер не смог распарсить tool call).',
                        )
                    self.settings['tool_mode'] = 'prompt'
                    if self.save_cb:
                        self.save_cb()
                    self.ctx.history = messages
                    return self._run_prompt(on_tool_call, abort_event)
                return f'❌ Ошибка API {e.status_code}: {e.message}'
            except Exception as e:
                return f'❌ Неожиданная ошибка: {e}'

            if resp.usage:
                self.ctx._total_in += resp.usage.prompt_tokens or 0
                self.ctx._total_out += resp.usage.completion_tokens or 0

            choice = resp.choices[0]
            msg = choice.message
            asst = {'role': 'assistant', 'content': msg.content or ''}

            # ── no tool calls → final answer ──────────────────────────────────
            if not msg.tool_calls:
                messages.append(asst)
                # Sync back to ctx (only the latest turn)
                self.ctx.push(asst)
                return msg.content or '(пустой ответ)'

            # ── tool calls ────────────────────────────────────────────────────
            asst['tool_calls'] = [
                {'id': tc.id, 'type': 'function',
                 'function': {'name': tc.function.name, 'arguments': tc.function.arguments}}
                for tc in msg.tool_calls
            ]
            messages.append(asst)

            tool_msgs: list[dict] = []
            for tc in msg.tool_calls:
                fname = tc.function.name
                try:
                    fargs = json.loads(tc.function.arguments)
                except:
                    fargs = {}

                result = self._dispatch(fname, fargs)
                if len(result) > MAX_TOOL_RESULT:
                    result = result[:MAX_TOOL_RESULT] + '\n[... обрезано ...]'

                if on_tool_call:
                    on_tool_call(fname, fargs, result)

                tm = {'role': 'tool', 'tool_call_id': tc.id, 'content': result}
                tool_msgs.append(tm)
                messages.append(tm)

            # Keep ctx roughly in sync (we don't push every turn to avoid bloat)
            self.ctx.push_many([asst] + tool_msgs)

        return '⚠️ Достигнут технический лимит (99 999 итераций).'

    # ──────────────────────────────────────────────────────────────────────────
    #  Prompt-mode  (no --jinja, unlimited + auto-compaction)
    # ──────────────────────────────────────────────────────────────────────────
    def _run_prompt(self, on_tool_call: Optional[Callable], abort_event=None) -> str:
        PROMPT_TOOLS = _build_prompt_tools_text()
        system = SYSTEM_PROMPT.rstrip() + '\n' + PROMPT_TOOLS
        system_msg = {'role': 'system', 'content': system}
        messages = list(self.ctx.get())
        client = self._client()

        for _iter in range(99_999):

            if abort_event and abort_event.is_set():
                return '⛔ Остановлено.'

            if self._messages_chars(messages) > COMPACTION_THRESHOLD:
                messages = self._compact(messages, client, on_tool_call)

            api_msgs = [system_msg] + messages

            try:
                resp = client.chat.completions.create(
                    model=self.settings.get('model', 'llama3.2'),
                    messages=api_msgs,
                    max_tokens=RESP_RESERVE,
                    temperature=0.15,
                )
            except APIConnectionError as e:
                return f'❌ Ошибка соединения: {e}'
            except APIStatusError as e:
                return f'❌ Ошибка API {e.status_code}: {e.message}'
            except Exception as e:
                return f'❌ Неожиданная ошибка: {e}'

            if resp.usage:
                self.ctx._total_in += resp.usage.prompt_tokens or 0
                self.ctx._total_out += resp.usage.completion_tokens or 0

            raw: str = resp.choices[0].message.content or ''

            call_data = _extract_tool_call(raw)

            if call_data is None:
                final = raw.strip()
                asst = {'role': 'assistant', 'content': final}
                messages.append(asst)
                self.ctx.push(asst)
                return final or '(пустой ответ)'

            fname = call_data.get('name', '')
            fargs = call_data.get('arguments', {})
            if not fname:
                asst = {'role': 'assistant', 'content': raw}
                messages.append(asst)
                self.ctx.push(asst)
                return f'⚠ TOOL_CALL без имени инструмента:\n{raw[:500]}'

            result = self._dispatch(fname, fargs)
            if len(result) > MAX_TOOL_RESULT:
                result = result[:MAX_TOOL_RESULT] + '\n[... обрезано ...]'

            if on_tool_call:
                on_tool_call(fname, fargs, result)

            asst_msg = {'role': 'assistant', 'content': raw}
            res_msg = {'role': 'user',
                       'content': f'[Tool result: {fname}]\n{result}'}
            messages.append(asst_msg)
            messages.append(res_msg)
            self.ctx.push_many([asst_msg, res_msg])

        return '⚠️ Достигнут технический лимит.'


# ──────────────────────────────────────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────────────────────────────────────
class _JinjaError(Exception):
    pass


def _extract_tool_call(text: str) -> Optional[dict]:
    """
    Find the last TOOL_CALL: in text and extract the JSON object using a
    brace-counter (handles nested braces and escaped strings correctly).
    If JSON is truncated (model hit max_tokens), tries to recover partial
    write_file / write_file_append calls.
    """
    idx = text.rfind('TOOL_CALL:')
    if idx == -1:
        return None
    s = text[idx + 10:].strip()
    if not s.startswith('{'):
        return None
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(s):
        if esc:
            esc = False
            continue
        if ch == '\\' and in_str:
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                candidate = s[:i + 1]
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    return _extract_tool_call_fallback(candidate)

    # JSON обрезан (модель не закрыла скобки — вывод обрезался по max_tokens).
    # Пытаемся восстановить write_file / write_file_append вызов.
    for suffix in ['"}}}', '"}}', '"}', '}']:
        try:
            partial = json.loads(s + suffix)
            name = partial.get('name', '')
            if name in ('write_file', 'write_file_append', 'edit_file'):
                return partial
        except json.JSONDecodeError:
            continue
    return None


def _extract_tool_call_fallback(raw: str) -> Optional[dict]:
    """
    Last-resort extractor when json.loads fails due to unescaped control chars
    (newlines, tabs, bare quotes) inside model-generated string values.
    """
    import re as _re

    def _get_field(text: str, key: str) -> Optional[str]:
        pattern = r'"' + _re.escape(key) + r'"\s*:\s*"(.*?)"(?=\s*[,}\]])'
        m = _re.search(pattern, text, _re.DOTALL)
        if not m:
            return None
        val = m.group(1)
        val = val.replace('\\n', '\n').replace('\\t', '\t').replace('\\"', '"').replace('\\\\', '\\')
        return val

    name = _get_field(raw, 'name')
    if not name:
        return None

    args: dict = {}
    for field in ('path', 'content', 'old_text', 'new_text', 'mode',
                  'directory', 'command', 'text', 'query'):
        val = _get_field(raw, field)
        if val is not None:
            args[field] = val

    if not args:
        return None

    return {'name': name, 'arguments': args}


def _build_prompt_tools_text() -> str:
    names = '\n'.join(
        f'  {t["function"]["name"]}'
        for t in TOOLS
    )
    return f"""
── TOOL CALLING ──────────────────────────────────────────────────────────────
When you need a tool, end your message with EXACTLY this line (valid JSON):
TOOL_CALL: {{"name":"TOOL_NAME","arguments":{{"key":"value"}}}}

The app returns:
[Tool result: TOOL_NAME]
...output...

Available tools:
{names}

save_note / read_notes — your scratchpad (survives context resets).
─────────────────────────────────────────────────────────────────────────────
"""
