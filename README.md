# SoftiCoder

> **Work in progress.** The project is under active development. APIs, configuration format, and UI may change between commits. Not recommended for production use yet.

A desktop coding agent that operates autonomously on your local filesystem.
You describe a task; the agent reads files, writes code, edits, refactors, and iterates until it is done.
Works with Ollama, llama.cpp, LM Studio, DeepSeek, OpenRouter, or any OpenAI-compatible API.

---

## How it works

This is not a code-completion tool or a copilot sidebar. The agent runs a loop:

1. Receives the task
2. Inspects the project tree, reads relevant files
3. Writes, edits, or deletes files as needed
4. Loops back until the task is complete or requires user input

When the conversation history exceeds the model's practical context budget, the agent
writes a detailed progress memo, clears history, and continues from the memo — allowing
multi-file tasks to run on 32k–65k context models without stalling.

---

## Architecture

```
Electron renderer  (Monaco Editor + chat panel)
       |  HTTP + Server-Sent Events
       v
Flask backend  (server.py)
       |  Python function calls
       v
Agent loop  (agent.py)
  ├── FileTools       read / write / edit / move / copy / find / grep
  ├── ChangeTracker   undo log — snapshots file contents before each mutation
  └── ContextManager  token budget accounting + auto-compaction
       |  OpenAI-compatible REST API
       v
Local or remote LLM
```

Two frontends share the same `agent.py` core:

- **Electron** (`server.py` + `electron/`) — Monaco Editor, file explorer, streaming tool call display, settings panel
- **Tkinter** (`main.py`) — lightweight alternative, no Node.js dependency, runs as a single Python process

---

## Quick start (dev mode)

**Requirements:** Python 3.8+, Node.js 18+

```bash
# Python dependencies
pip install -r requirements.txt

# Electron dependencies
cd electron && npm install && cd ..

# Start the Flask backend (default port 5173)
python server.py

# In a second terminal: start the Electron window
cd electron && npm start
```

Tkinter frontend (no Node.js required):

```bash
pip install -r requirements.txt
python main.py
```

---

## Building a distributable

```bash
python build.py             # full build: PyInstaller backend + electron-builder
python build.py --py-only   # PyInstaller step only
python build.py --el-only   # electron-builder step only
python build.py --clean     # wipe all build artifacts
```

Output goes to `dist/`. Windows produces an NSIS installer, macOS a DMG, Linux an AppImage.
The Flask backend is bundled as a single binary via PyInstaller and placed in
`electron/resources/` before packaging, so the final app has no Python dependency at runtime.

On Windows you can also double-click `build.bat`.

---

## Configuration

Settings are stored in `~/.ai_ide_settings.json` and can be changed from the in-app settings panel.

| Field | Default | Description |
|---|---|---|
| `server` | `http://localhost` | API server hostname |
| `port` | `11434` | API server port (Ollama default) |
| `model` | `llama3.2` | Model identifier |
| `api_key` | `ollama` | API key (ignored by local servers) |
| `tool_mode` | `auto` | `auto`, `native`, or `prompt` |

**Tool modes:**

- `native` — sends tool definitions as JSON schema via the OpenAI tools API; the model server handles parsing
- `prompt` — injects tool schema as plain text in the system prompt; the Python layer parses the response; works on any model including llama.cpp without `--jinja`
- `auto` — starts in native mode; on the first JSON parse error (common with llama.cpp at large payloads) switches to prompt mode and persists the change to disk

Built-in provider presets: Ollama, LM Studio, llama.cpp, DeepSeek, OpenRouter, OpenAI, Custom.

---

## Agent tools

| Tool | Description |
|---|---|
| `read_file` | Read a file, optionally by line range |
| `write_file` | Overwrite a file |
| `write_file_append` | Append a chunk to a file (for outputs that exceed a single API call) |
| `edit_file` | Replace a specific text span inside a file |
| `delete_path` | Delete a file or directory tree |
| `create_directory` | Create a directory |
| `move_path` | Move or rename |
| `copy_file` | Copy a file |
| `list_directory` | List directory entries with size and type |
| `get_project_tree` | Recursive directory tree, skipping build artifacts |
| `find_files` | Glob search |
| `search_in_file` | Regex search with line numbers |
| `run_command` | Run a shell command and return stdout/stderr |
| `save_note` | Write to the agent's persistent scratchpad |
| `read_notes` | Read from the scratchpad (survives context compaction) |

---

## Undo

Every agent write, edit, delete, or move is logged before it executes. The original content is
kept in memory for the session. The "Undo AI changes" button reverts all agent operations in
reverse order, restoring previous file contents. The undo log is cleared when the chat session
is explicitly reset.

---

## Context compaction

The agent tracks approximate token usage across the conversation. When history grows past a
configurable threshold (default: ~50k tokens), it triggers compaction:

1. Sends the full history to the model with a prompt asking for a detailed progress summary
2. Clears the message list
3. Injects the summary as the new starting context

The model continues from the memo without re-reading files it already knows, keeping context
usage stable across long multi-step tasks.

---

## Requirements

| Dependency | Version | Notes |
|---|---|---|
| Python | 3.8+ | |
| openai | >= 1.0.0 | Used as HTTP client; works with any compatible server |
| flask | >= 3.0.0 | |
| flask-cors | >= 4.0.0 | |
| customtkinter | >= 5.2.0 | Tkinter frontend only |
| Node.js | 18+ | Electron frontend only |

---

## License

MIT
