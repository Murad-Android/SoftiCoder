"""
AI IDE — Flask HTTP backend.
Serves file-system API + SSE-streaming AI chat for the Electron renderer.
"""

import json
import queue
import shutil
import sys
import threading
from pathlib import Path

from flask import Flask, Response, jsonify, request, stream_with_context
from flask_cors import CORS

# ── make sure agent.py is importable from the same directory ──────────────────
sys.path.insert(0, str(Path(__file__).parent))
from agent import AIAgent, list_models, PROVIDER_PRESETS  # noqa: E402

# ──────────────────────────────────────────────────────────────────────────────
#  App
# ──────────────────────────────────────────────────────────────────────────────
app = Flask(__name__)
CORS(app)

# ──────────────────────────────────────────────────────────────────────────────
#  Settings
# ──────────────────────────────────────────────────────────────────────────────
SETTINGS_FILE = Path.home() / ".ai_ide_settings.json"
DEFAULT_SETTINGS: dict = {
    "server":    "http://localhost",
    "port":      11434,
    "model":     "llama3.2",
    "api_key":   "ollama",
    "tool_mode": "auto",
    "base_url":  None,
}


def load_settings() -> dict:
    try:
        if SETTINGS_FILE.exists():
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return {**DEFAULT_SETTINGS, **saved}
    except Exception:
        pass
    return dict(DEFAULT_SETTINGS)


def save_settings(s: dict):
    try:
        SETTINGS_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")
    except Exception:
        pass


_settings: dict = load_settings()
_agent: AIAgent = AIAgent(_settings, save_cb=lambda: save_settings(_settings))
_abort_event = threading.Event()


# ──────────────────────────────────────────────────────────────────────────────
#  Settings routes
# ──────────────────────────────────────────────────────────────────────────────
@app.get("/api/settings")
def get_settings():
    return jsonify(_settings)


@app.post("/api/settings")
def post_settings():
    global _settings
    _settings.update(request.json or {})
    save_settings(_settings)
    _agent.update_settings(_settings)
    return jsonify({"ok": True})


@app.get("/api/providers")
def get_providers():
    return jsonify(PROVIDER_PRESETS)


@app.get("/api/models")
def get_models():
    return jsonify(list_models(_settings))


# ──────────────────────────────────────────────────────────────────────────────
#  Workspace
# ──────────────────────────────────────────────────────────────────────────────
@app.get("/api/workspace")
def get_workspace():
    return jsonify({"path": str(_agent.fs.workspace)})


@app.post("/api/workspace")
def set_workspace():
    path = (request.json or {}).get("path", "")
    if path:
        _agent.set_workspace(path)
    return jsonify({"ok": True, "path": str(_agent.fs.workspace)})


# ──────────────────────────────────────────────────────────────────────────────
#  File-system routes
# ──────────────────────────────────────────────────────────────────────────────
SKIP = {".git", "__pycache__", "node_modules", ".venv", "venv", ".idea", ".vs"}


@app.get("/api/ls")
def list_dir():
    path = request.args.get("path", str(_agent.fs.workspace))
    p = Path(path)
    if not p.is_dir():
        return jsonify({"error": "Not a directory"}), 400
    try:
        items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
        result = []
        for item in items:
            if item.name.startswith(".") or item.name in SKIP:
                continue
            result.append({
                "name": item.name,
                "path": str(item).replace("\\", "/"),
                "type": "dir" if item.is_dir() else "file",
                "size": item.stat().st_size if item.is_file() else None,
            })
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.get("/api/file")
def read_file():
    path = request.args.get("path", "")
    try:
        content = Path(path).read_text(encoding="utf-8", errors="replace")
        return jsonify({"content": content})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.post("/api/file")
def write_file():
    data = request.json or {}
    path    = data.get("path", "")
    content = data.get("content", "")
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.delete("/api/file")
def delete_file():
    path = request.args.get("path", "")
    try:
        p = Path(path)
        if p.is_dir():
            shutil.rmtree(str(p))
        else:
            p.unlink()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.post("/api/mkdir")
def make_dir():
    path = (request.json or {}).get("path", "")
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.post("/api/move")
def move_path():
    data = request.json or {}
    src, dst = data.get("src", ""), data.get("dst", "")
    try:
        shutil.move(src, dst)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ──────────────────────────────────────────────────────────────────────────────
#  Chat / AI
# ──────────────────────────────────────────────────────────────────────────────
@app.post("/api/chat/abort")
def abort_chat():
    _abort_event.set()
    return jsonify({"ok": True})


@app.post("/api/chat/clear")
def clear_chat():
    _agent.ctx.clear()
    _agent.tracker.clear()
    return jsonify({"ok": True})


@app.get("/api/chat/tokens")
def token_stats():
    used, total = _agent.ctx.token_stats()
    return jsonify({"used": used, "total": total})


@app.get("/api/undo/count")
def undo_count():
    return jsonify({"count": _agent.tracker.count})


@app.post("/api/undo")
def undo_changes():
    results = _agent.undo_all()
    return jsonify({"results": results})


@app.post("/api/chat/stream")
def chat_stream():
    user_text = (request.json or {}).get("message", "")
    q: "queue.Queue[str | None]" = queue.Queue()

    def on_tool_call(name: str, args: dict, result: str):
        q.put(json.dumps({
            "type":   "tool",
            "name":   name,
            "args":   json.dumps(args),
            "result": result[:600],
        }))

    _abort_event.clear()

    def run():
        try:
            response = _agent.chat(user_text, on_tool_call=on_tool_call,
                                   abort_event=_abort_event)
            q.put(json.dumps({"type": "done", "text": response}))
        except Exception as exc:
            q.put(json.dumps({"type": "error", "text": str(exc)}))
        finally:
            q.put(None)  # sentinel

    threading.Thread(target=run, daemon=True).start()

    def generate():
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {item}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control":    "no-cache",
            "X-Accel-Buffering": "no",
            "Connection":       "keep-alive",
        },
    )


# ──────────────────────────────────────────────────────────────────────────────
#  Entry point
# ──────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5173
    print(f"[AI IDE] Backend running on http://127.0.0.1:{port}", flush=True)
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
