#!/usr/bin/env python3
"""
AI IDE — Build script
========================================
Bundles the Python Flask backend (PyInstaller → single binary)
+ Electron frontend (electron-builder) into one standalone desktop app.

Usage
-----
    python build.py              # full build (Python → Electron)
    python build.py --py-only    # only PyInstaller step
    python build.py --el-only    # only electron-builder step
    python build.py --dev        # just npm install, no packaging
    python build.py --clean      # wipe all build artifacts first

Output
------
  dist/                 ← final installers / portable builds
  build_tmp/            ← intermediate PyInstaller work dir (safe to delete)
  electron/resources/   ← bundled server binary (copied here for electron-builder)
"""

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
#  Paths
# ─────────────────────────────────────────────────────────────────────────────
ROOT          = Path(__file__).parent.resolve()
ELECTRON_DIR  = ROOT / 'electron'
RESOURCES_DIR = ELECTRON_DIR / 'resources'
BUILD_TMP     = ROOT / 'build_tmp'
DIST_DIR      = ROOT / 'dist'

IS_WIN  = platform.system() == 'Windows'
IS_MAC  = platform.system() == 'Darwin'
IS_LIN  = platform.system() == 'Linux'
EXE_EXT = '.exe' if IS_WIN else ''

SERVER_BIN = f'server{EXE_EXT}'

# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────
GREEN  = '\033[92m'
YELLOW = '\033[93m'
RED    = '\033[91m'
CYAN   = '\033[96m'
RESET  = '\033[0m'

def log(msg, color=CYAN):    print(f'{color}{msg}{RESET}', flush=True)
def ok(msg):                 print(f'{GREEN}✓  {msg}{RESET}', flush=True)
def warn(msg):               print(f'{YELLOW}⚠  {msg}{RESET}', flush=True)
def err(msg):                print(f'{RED}✗  {msg}{RESET}', flush=True)


def run(cmd, cwd=None, **kwargs):
    """Run a command; print it; exit on failure."""
    cwd = cwd or ROOT
    display = ' '.join(str(c) for c in cmd)
    print(f'\n  $ {display}', flush=True)
    result = subprocess.run(
        cmd,
        cwd=cwd,
        shell=IS_WIN,          # needed on Windows for npm / npx
        **kwargs,
    )
    if result.returncode != 0:
        err(f'Command failed (exit {result.returncode}): {display}')
        sys.exit(result.returncode)
    return result


def check_tool(name, *args):
    """Verify a CLI tool exists; returns its path or None."""
    path = shutil.which(name)
    if path:
        ok(f'{name} found → {path}')
    else:
        warn(f'{name} not found in PATH')
    return path


# ─────────────────────────────────────────────────────────────────────────────
#  Step 0 — pre-flight checks
# ─────────────────────────────────────────────────────────────────────────────
def preflight():
    log('\n══════════════════════════════════════')
    log(' Pre-flight checks')
    log('══════════════════════════════════════')

    missing = []

    if not check_tool('python') and not check_tool('python3'):
        missing.append('Python 3.8+')

    if not check_tool('node'):
        missing.append('Node.js 18+')

    if not check_tool('npm'):
        missing.append('npm')

    # PyInstaller — installable via pip
    try:
        import PyInstaller  # noqa: F401
        ok('PyInstaller found (Python package)')
    except ImportError:
        warn('PyInstaller not found — installing…')
        run([sys.executable, '-m', 'pip', 'install', 'pyinstaller'])

    # Python project deps
    req = ROOT / 'requirements.txt'
    if req.exists():
        log('Installing Python requirements…')
        run([sys.executable, '-m', 'pip', 'install', '-r', str(req)])

    if missing:
        err('Missing required tools: ' + ', '.join(missing))
        err('Install them and re-run build.py')
        sys.exit(1)

    ok('Pre-flight OK')


# ─────────────────────────────────────────────────────────────────────────────
#  Step 1 — PyInstaller: bundle server.py → single binary
# ─────────────────────────────────────────────────────────────────────────────
def build_python():
    log('\n══════════════════════════════════════')
    log(' Step 1 — PyInstaller (Python backend)')
    log('══════════════════════════════════════')

    RESOURCES_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_TMP.mkdir(parents=True, exist_ok=True)

    # Remove stale binary
    stale = RESOURCES_DIR / SERVER_BIN
    if stale.exists():
        stale.unlink()
        log(f'Removed stale {SERVER_BIN}')

    cmd = [
        sys.executable, '-m', 'PyInstaller',
        '--onefile',
        '--name', 'server',
        '--distpath', str(RESOURCES_DIR),   # put binary into resources/
        '--workpath', str(BUILD_TMP / 'pyinstaller'),
        '--specpath', str(BUILD_TMP),
        '--noconfirm',
        '--clean',
        # Ensure Flask & openai sub-packages are collected
        '--collect-all', 'flask',
        '--collect-all', 'flask_cors',
        '--collect-all', 'openai',
        '--collect-all', 'httpx',
        # Hide the console window on Windows (optional: remove for debugging)
        *([ '--noconsole'] if IS_WIN else []),
        str(ROOT / 'server.py'),
    ]
    run(cmd)

    output = RESOURCES_DIR / SERVER_BIN
    if not output.exists():
        # PyInstaller may have written without extension
        fallback = RESOURCES_DIR / 'server'
        if fallback.exists():
            output = fallback
        else:
            err(f'PyInstaller output not found in {RESOURCES_DIR}')
            sys.exit(1)

    size_mb = output.stat().st_size / 1_048_576
    ok(f'Server binary → {output}  ({size_mb:.1f} MB)')


# ─────────────────────────────────────────────────────────────────────────────
#  Step 2 — electron-builder: package the Electron app
# ─────────────────────────────────────────────────────────────────────────────
def build_electron():
    log('\n══════════════════════════════════════')
    log(' Step 2 — electron-builder (Electron UI)')
    log('══════════════════════════════════════')

    # Kill any running instances so electron-builder can overwrite dist/
    if IS_WIN:
        for proc in ('AI IDE.exe', 'server.exe'):
            subprocess.run(
                ['taskkill', '/F', '/IM', proc],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

    # npm install
    log('Running npm install…')
    run(['npm', 'install'], cwd=ELECTRON_DIR)

    # Decide target flag
    if IS_WIN:
        target_flag = '--win'
    elif IS_MAC:
        target_flag = '--mac'
    else:
        target_flag = '--linux'

    # electron-builder
    run(['npx', 'electron-builder', target_flag, '--publish', 'never'],
        cwd=ELECTRON_DIR)

    # Summarise outputs
    log('\nBuild outputs:')
    if DIST_DIR.exists():
        for f in sorted(DIST_DIR.rglob('*')):
            if f.is_file() and not f.name.startswith('.'):
                size_mb = f.stat().st_size / 1_048_576
                print(f'  {f.relative_to(ROOT)}  ({size_mb:.1f} MB)')
    ok('Electron packaging complete')


# ─────────────────────────────────────────────────────────────────────────────
#  Step 2-alt — only npm install (dev mode)
# ─────────────────────────────────────────────────────────────────────────────
def dev_install():
    log('\n══════════════════════════════════════')
    log(' Dev setup — npm install only')
    log('══════════════════════════════════════')
    run(['npm', 'install'], cwd=ELECTRON_DIR)
    ok('npm install done — run "npm start" in electron/ to launch')


# ─────────────────────────────────────────────────────────────────────────────
#  Clean
# ─────────────────────────────────────────────────────────────────────────────
def clean():
    log('\n══════════════════════════════════════')
    log(' Cleaning build artifacts')
    log('══════════════════════════════════════')

    targets = [
        BUILD_TMP,
        DIST_DIR,
        RESOURCES_DIR / SERVER_BIN,
        RESOURCES_DIR / 'server',     # macOS/Linux
        ELECTRON_DIR / 'dist',        # electron-builder default dir (if any)
    ]
    for t in targets:
        t_path = Path(t)
        if t_path.is_dir():
            shutil.rmtree(t_path)
            log(f'  Removed dir  {t_path.relative_to(ROOT)}')
        elif t_path.is_file():
            t_path.unlink()
            log(f'  Removed file {t_path.relative_to(ROOT)}')

    ok('Clean complete')


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description='AI IDE build script',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument('--py-only', action='store_true',
                        help='Run only the PyInstaller step')
    parser.add_argument('--el-only', action='store_true',
                        help='Run only the electron-builder step')
    parser.add_argument('--dev', action='store_true',
                        help='npm install only — no packaging')
    parser.add_argument('--clean', action='store_true',
                        help='Wipe build artifacts and exit')
    parser.add_argument('--no-preflight', action='store_true',
                        help='Skip pre-flight checks')
    args = parser.parse_args()

    # Banner
    log('╔══════════════════════════════════════╗')
    log('║           AI IDE  —  Build           ║')
    log('╚══════════════════════════════════════╝')
    log(f'  Platform : {platform.system()} {platform.machine()}')
    log(f'  Python   : {sys.version.split()[0]}')
    log(f'  Root     : {ROOT}')

    if args.clean:
        clean()
        return

    if not args.no_preflight:
        preflight()

    if args.dev:
        dev_install()
    elif args.py_only:
        build_python()
    elif args.el_only:
        build_electron()
    else:
        build_python()
        build_electron()

    log('\n╔══════════════════════════════════════╗')
    log('║          Build complete  ✓           ║')
    log('╚══════════════════════════════════════╝')
    log(f'  Outputs in:  {DIST_DIR}')


if __name__ == '__main__':
    main()
