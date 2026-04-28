"""
AI IDE  —  CustomTkinter-based lightweight IDE with an embedded AI agent.
Supports Ollama / LM Studio / llama.cpp (OpenAI-compatible API).
"""

import json
import os
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

import customtkinter as ctk

from agent import AIAgent

# ──────────────────────────────────────────────────────────────────────────────
#  Theme & palette
# ──────────────────────────────────────────────────────────────────────────────
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

C = {
    # backgrounds
    "bg":          "#1e1e1e",
    "sidebar":     "#252526",
    "tab_bar":     "#2d2d2d",
    "tab_active":  "#1e1e1e",
    "tab_hover":   "#2a2d2e",
    "chat_bg":     "#1e1e1e",
    "bubble_user": "#0e4d8c",
    "bubble_ai":   "#2d2d2d",
    "bubble_tool": "#1e3a1e",
    "status_bg":   "#007acc",
    "navbar_bg":   "#333333",
    # text
    "fg":          "#d4d4d4",
    "fg_dim":      "#858585",
    "fg_white":    "#ffffff",
    "selection":   "#264f78",
    # syntax (VSCode Dark+)
    "kw":    "#569cd6",   # keyword
    "str":   "#ce9178",   # string
    "cmt":   "#6a9955",   # comment
    "num":   "#b5cea8",   # number
    "fn":    "#dcdcaa",   # function/def name
    "cls":   "#4ec9b0",   # class name
    "dec":   "#c586c0",   # decorator
    "tag":   "#569cd6",   # HTML tag
    "attr":  "#9cdcfe",   # HTML attr
    "sel":   "#ce9178",   # CSS selector
    "prop":  "#9cdcfe",   # CSS property
}

# Braille spinner frames
_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

# Icons per tool name (for the working status line)
_TOOL_ICON = {
    "get_project_tree":  "🌳",
    "list_directory":    "📂",
    "find_files":        "🔍",
    "get_file_info":     "ℹ️",
    "read_file":         "📖",
    "read_file_chunk":   "📖",
    "search_in_file":    "🔎",
    "write_file":        "✏️",
    "edit_file":         "✏️",
    "create_directory":  "📁",
    "move_path":         "🚚",
    "copy_file":         "📋",
    "delete_path":       "🗑️",
}

SETTINGS_FILE = Path.home() / ".ai_ide_settings.json"
DEFAULT_SETTINGS = {
    "server": "http://localhost",
    "port": 11434,
    "model": "llama3.2",
    "api_key": "ollama",
    "tool_mode": "auto",   # "auto" | "native" | "prompt"
}

FONT_MONO = ("Consolas", 12)
FONT_UI   = ("Segoe UI", 11)
FONT_UI_S = ("Segoe UI", 10)
FONT_UI_B = ("Segoe UI", 11, "bold")


# ──────────────────────────────────────────────────────────────────────────────
#  Settings helpers
# ──────────────────────────────────────────────────────────────────────────────
def load_settings() -> dict:
    try:
        if SETTINGS_FILE.exists():
            s = json.loads(SETTINGS_FILE.read_text())
            return {**DEFAULT_SETTINGS, **s}
    except Exception:
        pass
    return dict(DEFAULT_SETTINGS)


def save_settings(s: dict):
    try:
        SETTINGS_FILE.write_text(json.dumps(s, indent=2))
    except Exception:
        pass


# ──────────────────────────────────────────────────────────────────────────────
#  Syntax highlighter
# ──────────────────────────────────────────────────────────────────────────────
PYTHON_RULES = [
    ("kw",  r"\b(False|None|True|and|as|assert|async|await|break|class|continue|"
            r"def|del|elif|else|except|finally|for|from|global|if|import|in|is|"
            r"lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield|self|cls)\b"),
    ("str", r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')'),
    ("cmt", r"#[^\n]*"),
    ("num", r"\b\d+\.?\d*([eE][+-]?\d+)?\b"),
    ("dec", r"@\w+(\.\w+)*"),
    ("fn",  r"\bdef\s+(\w+)"),
    ("cls", r"\bclass\s+(\w+)"),
]

JS_RULES = [
    ("kw",  r"\b(break|case|catch|class|const|continue|debugger|default|delete|do|"
            r"else|export|extends|finally|for|from|function|if|import|in|instanceof|"
            r"let|new|of|return|static|super|switch|this|throw|try|typeof|var|void|"
            r"while|with|yield|async|await|null|undefined|true|false)\b"),
    ("str", r'(`[^`]*`|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')'),
    ("cmt", r"(//[^\n]*|/\*[\s\S]*?\*/)"),
    ("num", r"\b\d+\.?\d*\b"),
    ("fn",  r"\bfunction\s+(\w+)"),
]

HTML_RULES = [
    ("cmt", r"<!--[\s\S]*?-->"),
    ("str", r'"[^"]*"|\'[^\']*\''),
    ("tag", r"</?\s*[\w:-]+"),
    ("tag", r"/?>"),
    ("attr", r"\b[\w:-]+="),
]

CSS_RULES = [
    ("cmt", r"/\*[\s\S]*?\*/"),
    ("str", r'"[^"]*"|\'[^\']*\''),
    ("sel", r"[.#]?[\w-]+\s*\{"),
    ("prop", r"[\w-]+\s*:"),
    ("num", r"\b\d+\.?\d*(px|em|rem|%|vh|vw|s|ms)?\b"),
]

EXT_RULES = {
    ".py": PYTHON_RULES, ".pyw": PYTHON_RULES,
    ".js": JS_RULES, ".mjs": JS_RULES, ".ts": JS_RULES,
    ".html": HTML_RULES, ".htm": HTML_RULES,
    ".css": CSS_RULES,
}


def configure_tags(widget: tk.Text):
    widget.tag_configure("kw",   foreground=C["kw"])
    widget.tag_configure("str",  foreground=C["str"])
    widget.tag_configure("cmt",  foreground=C["cmt"], font=(*FONT_MONO[:1], FONT_MONO[1], "italic"))
    widget.tag_configure("num",  foreground=C["num"])
    widget.tag_configure("fn",   foreground=C["fn"])
    widget.tag_configure("cls",  foreground=C["cls"])
    widget.tag_configure("dec",  foreground=C["dec"])
    widget.tag_configure("tag",  foreground=C["tag"])
    widget.tag_configure("attr", foreground=C["attr"])
    widget.tag_configure("sel",  foreground=C["sel"])
    widget.tag_configure("prop", foreground=C["prop"])


def highlight(widget: tk.Text, ext: str):
    rules = EXT_RULES.get(ext.lower())
    if not rules:
        return
    content = widget.get("1.0", "end-1c")
    for tag, _ in rules:
        widget.tag_remove(tag, "1.0", "end")
    for tag, pattern in rules:
        for m in re.finditer(pattern, content, re.MULTILINE):
            # Use last group if defined (for def/class name capture), else whole match
            grp = len(m.groups())
            start_idx = m.start(grp) if grp else m.start()
            end_idx   = m.end(grp)   if grp else m.end()
            sl, sc = divmod(start_idx, 0)  # dummy; compute properly below
            # Convert char offset → "line.col" format
            before_start = content[:start_idx]
            sl = before_start.count("\n") + 1
            sc = start_idx - (before_start.rfind("\n") + 1)
            before_end = content[:end_idx]
            el = before_end.count("\n") + 1
            ec = end_idx - (before_end.rfind("\n") + 1)
            widget.tag_add(tag, f"{sl}.{sc}", f"{el}.{ec}")


# ──────────────────────────────────────────────────────────────────────────────
#  Settings dialog
# ──────────────────────────────────────────────────────────────────────────────
class SettingsDialog(ctk.CTkToplevel):
    def __init__(self, parent, settings: dict):
        super().__init__(parent)
        self.title("Settings")
        self.geometry("480x430")
        self.resizable(False, False)
        self.grab_set()
        self.result: dict | None = None
        self._settings = dict(settings)
        self._build(settings)

    def _build(self, s: dict):
        pad = {"padx": 24, "pady": 10}
        ctk.CTkLabel(self, text="AI Server Settings", font=("Segoe UI", 16, "bold")).pack(**pad, anchor="w")

        def row(label, key, placeholder=""):
            frame = ctk.CTkFrame(self, fg_color="transparent")
            frame.pack(fill="x", padx=24, pady=6)
            ctk.CTkLabel(frame, text=label, width=120, anchor="w", font=FONT_UI).pack(side="left")
            var = ctk.StringVar(value=str(s.get(key, "")))
            entry = ctk.CTkEntry(frame, textvariable=var, placeholder_text=placeholder, width=280)
            entry.pack(side="left", fill="x", expand=True)
            return var

        self._server = row("Server URL", "server", "http://localhost")
        self._port   = row("Port", "port", "11434")
        self._model  = row("Model name", "model", "llama3.2")
        self._apikey = row("API key", "api_key", "ollama  (leave as-is for local)")

        # Tool calling mode
        mode_frame = ctk.CTkFrame(self, fg_color="transparent")
        mode_frame.pack(fill="x", padx=24, pady=(10, 0))
        ctk.CTkLabel(mode_frame, text="Tool mode", width=120, anchor="w", font=FONT_UI).pack(side="left")

        self._tool_mode = ctk.StringVar(value=s.get("tool_mode", "auto"))
        mode_desc = {
            "auto":   "Авто (native → prompt при ошибке)",
            "native": "Native tools API (Ollama / LM Studio)",
            "prompt": "Prompt-режим (llama.cpp без --jinja)",
        }
        mode_menu = ctk.CTkOptionMenu(
            mode_frame,
            variable=self._tool_mode,
            values=["auto", "native", "prompt"],
            width=280,
            font=FONT_UI_S,
            command=lambda v: mode_hint.configure(text=mode_desc.get(v, "")),
        )
        mode_menu.pack(side="left")

        mode_hint = ctk.CTkLabel(
            self, text=mode_desc.get(s.get("tool_mode", "auto"), ""),
            font=("Segoe UI", 9), text_color=C["fg_dim"],
        )
        mode_hint.pack(padx=144, anchor="w")

        # Presets
        preset_frame = ctk.CTkFrame(self, fg_color="transparent")
        preset_frame.pack(fill="x", padx=24, pady=(12, 0))
        ctk.CTkLabel(preset_frame, text="Quick presets:", font=FONT_UI_S, text_color=C["fg_dim"]).pack(side="left")
        for label, port, tmode in [
            ("Ollama",    11434, "auto"),
            ("LM Studio", 1234,  "auto"),
            ("llama.cpp", 8080,  "prompt"),
        ]:
            ctk.CTkButton(
                preset_frame, text=label, width=90, height=28, font=FONT_UI_S,
                command=lambda p=port, m=tmode: (
                    self._port.set(str(p)),
                    self._tool_mode.set(m),
                    mode_hint.configure(text=mode_desc.get(m, "")),
                )
            ).pack(side="left", padx=4)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=16)
        ctk.CTkButton(btns, text="Save", width=100, command=self._save).pack(side="right", padx=4)
        ctk.CTkButton(btns, text="Cancel", width=100, fg_color="gray30",
                      hover_color="gray40", command=self.destroy).pack(side="right")

    def _save(self):
        try:
            port = int(self._port.get())
        except ValueError:
            messagebox.showerror("Error", "Port must be a number", parent=self)
            return
        self.result = {
            "server":    self._server.get().rstrip("/"),
            "port":      port,
            "model":     self._model.get().strip(),
            "api_key":   self._apikey.get().strip() or "ollama",
            "tool_mode": self._tool_mode.get(),
        }
        self.destroy()


# ──────────────────────────────────────────────────────────────────────────────
#  Main application
# ──────────────────────────────────────────────────────────────────────────────
class AIIDEApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("AI IDE")
        self.geometry("1440x860")
        self.minsize(1000, 640)
        self.configure(fg_color=C["bg"])

        self.settings  = load_settings()
        self.agent     = AIAgent(self.settings)
        self.workspace = str(Path.home())

        # Tab state: {filepath: {"btn": CTkButton, "editor": tk.Text, "frame": CTkFrame, "modified": bool}}
        self._tabs: dict[str, dict] = {}
        self._active_path: str | None = None
        self._hl_after: dict[str, str] = {}   # path → after-id for highlight debounce
        self._busy = False

        self._style_tree()
        self._build_ui()
        self._update_status()

    # ── ttk dark style ─────────────────────────────────────────────────────────
    def _style_tree(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure("Tree.Treeview",
            background=C["sidebar"], foreground=C["fg"],
            fieldbackground=C["sidebar"], borderwidth=0,
            rowheight=24, font=FONT_UI_S)
        s.configure("Tree.Treeview.Heading",
            background=C["sidebar"], foreground=C["fg_dim"],
            borderwidth=0, font=FONT_UI_S)
        s.map("Tree.Treeview",
            background=[("selected", C["selection"])],
            foreground=[("selected", C["fg_white"])])

    # ──────────────────────────────────────────────────────────────────────────
    #  UI construction
    # ──────────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_navbar()
        self._build_main()
        self._build_statusbar()
        self.after(100, self._update_undo_btn)

    # ── navbar ─────────────────────────────────────────────────────────────────
    def _build_navbar(self):
        nb = ctk.CTkFrame(self, fg_color=C["navbar_bg"], height=46, corner_radius=0)
        nb.grid(row=0, column=0, sticky="ew")
        nb.grid_propagate(False)

        ctk.CTkLabel(nb, text="⚡ AI IDE", font=("Segoe UI", 13, "bold"),
                     text_color=C["fg_white"]).pack(side="left", padx=16)

        btns = [
            ("📂 Open Folder", self.open_folder),
            ("📄 New File",    self.new_file),
            ("💾 Save",        self.save_file),
        ]
        for label, cmd in btns:
            ctk.CTkButton(nb, text=label, width=110, height=30, font=FONT_UI_S,
                          fg_color="transparent", hover_color=C["tab_hover"],
                          border_width=1, border_color="#555", corner_radius=6,
                          command=cmd).pack(side="left", padx=4, pady=8)

        ctk.CTkButton(nb, text="⚙ Settings", width=100, height=30, font=FONT_UI_S,
                      fg_color="transparent", hover_color=C["tab_hover"],
                      border_width=1, border_color="#555", corner_radius=6,
                      command=self.open_settings).pack(side="right", padx=12, pady=8)

        ctk.CTkButton(nb, text="🗑 Clear Chat", width=100, height=30, font=FONT_UI_S,
                      fg_color="transparent", hover_color=C["tab_hover"],
                      border_width=1, border_color="#555", corner_radius=6,
                      command=self.clear_chat).pack(side="right", padx=4, pady=8)

        self._undo_btn = ctk.CTkButton(
            nb, text="↩ Undo AI  (0)", width=120, height=30, font=FONT_UI_S,
            fg_color="#7c2020", hover_color="#a33030",
            border_width=0, corner_radius=6,
            command=self.undo_ai_changes,
        )
        self._undo_btn.pack(side="right", padx=4, pady=8)

    # ── main three-panel area ──────────────────────────────────────────────────
    def _build_main(self):
        pane = tk.PanedWindow(self, orient=tk.HORIZONTAL, bg=C["bg"],
                              sashwidth=4, sashrelief=tk.FLAT, bd=0)
        pane.grid(row=1, column=0, sticky="nsew")

        self._build_file_tree(pane)
        self._build_editor_area(pane)
        self._build_chat_panel(pane)

    # ── file tree ──────────────────────────────────────────────────────────────
    def _build_file_tree(self, pane: tk.PanedWindow):
        frame = tk.Frame(pane, bg=C["sidebar"], width=220)
        pane.add(frame, minsize=140, width=220)

        header = tk.Frame(frame, bg=C["sidebar"])
        header.pack(fill="x")
        tk.Label(header, text=" EXPLORER", bg=C["sidebar"], fg=C["fg_dim"],
                 font=("Segoe UI", 9, "bold")).pack(side="left", padx=8, pady=6)
        tk.Button(header, text="↺", bg=C["sidebar"], fg=C["fg_dim"],
                  relief="flat", cursor="hand2", bd=0,
                  command=self.refresh_tree).pack(side="right", padx=6)

        self._tree = ttk.Treeview(frame, style="Tree.Treeview", show="tree", selectmode="browse")
        self._tree.pack(fill="both", expand=True)
        sb = tk.Scrollbar(frame, orient="vertical", command=self._tree.yview, width=8)
        self._tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")

        self._tree.bind("<<TreeviewOpen>>",   self._on_tree_open)
        self._tree.bind("<Double-Button-1>",  self._on_tree_dbl)
        self._tree.bind("<Button-3>",         self._on_tree_rclick)

    # ── editor area ───────────────────────────────────────────────────────────
    def _build_editor_area(self, pane: tk.PanedWindow):
        frame = tk.Frame(pane, bg=C["bg"])
        pane.add(frame, minsize=300)

        # Tab bar
        self._tab_bar = tk.Frame(frame, bg=C["tab_bar"], height=34)
        self._tab_bar.pack(fill="x")
        self._tab_bar.pack_propagate(False)

        # Editor container (all editor frames stacked here)
        self._editor_container = tk.Frame(frame, bg=C["bg"])
        self._editor_container.pack(fill="both", expand=True)

        # Welcome label (shown when no file is open)
        self._welcome = tk.Label(
            self._editor_container,
            text="Open a folder with  📂 Open Folder,\nthen double-click a file to edit it,\nor ask the AI to create files for you.",
            bg=C["bg"], fg=C["fg_dim"], font=("Segoe UI", 13), justify="center"
        )
        self._welcome.place(relx=0.5, rely=0.5, anchor="center")

    # ── chat panel ────────────────────────────────────────────────────────────
    def _build_chat_panel(self, pane: tk.PanedWindow):
        frame = tk.Frame(pane, bg=C["chat_bg"], width=360)
        pane.add(frame, minsize=260, width=360)

        # Header
        header = tk.Frame(frame, bg=C["navbar_bg"], height=34)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(header, text=" 🤖 AI Assistant", bg=C["navbar_bg"],
                 fg=C["fg_white"], font=FONT_UI_B).pack(side="left", padx=8, pady=6)
        self._token_lbl = tk.Label(header, text="", bg=C["navbar_bg"],
                                   fg=C["fg_dim"], font=FONT_UI_S)
        self._token_lbl.pack(side="right", padx=8)

        # Message area — scrollable canvas
        msg_frame = tk.Frame(frame, bg=C["chat_bg"])
        msg_frame.pack(fill="both", expand=True)

        self._chat_canvas = tk.Canvas(msg_frame, bg=C["chat_bg"], bd=0,
                                      highlightthickness=0, cursor="arrow")
        sb = tk.Scrollbar(msg_frame, orient="vertical",
                          command=self._chat_canvas.yview, width=8)
        self._chat_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._chat_canvas.pack(fill="both", expand=True)

        self._chat_inner = tk.Frame(self._chat_canvas, bg=C["chat_bg"])
        self._chat_win = self._chat_canvas.create_window(
            (0, 0), window=self._chat_inner, anchor="nw"
        )
        self._chat_inner.bind("<Configure>", self._on_chat_configure)
        self._chat_canvas.bind("<Configure>", self._on_canvas_resize)
        self._chat_canvas.bind("<MouseWheel>", lambda e: self._chat_canvas.yview_scroll(-1 * (e.delta // 120), "units"))

        # Input area
        input_frame = tk.Frame(frame, bg=C["sidebar"], pady=8)
        input_frame.pack(fill="x", side="bottom")

        self._chat_input = tk.Text(
            input_frame, bg="#2d2d2d", fg=C["fg"], insertbackground=C["fg"],
            font=FONT_UI, relief="flat", bd=0, height=4, wrap="word",
            highlightthickness=1, highlightbackground="#444", highlightcolor="#007acc",
            padx=10, pady=8
        )
        self._chat_input.pack(fill="x", padx=8, pady=(0, 4))
        self._chat_input.bind("<Return>",       self._on_enter_key)
        self._chat_input.bind("<Shift-Return>", lambda e: None)

        send_frame = tk.Frame(input_frame, bg=C["sidebar"])
        send_frame.pack(fill="x", padx=8)
        tk.Label(send_frame, text="Enter ↵ to send · Shift+Enter for newline",
                 bg=C["sidebar"], fg=C["fg_dim"], font=("Segoe UI", 9)).pack(side="left")
        self._send_btn = ctk.CTkButton(
            send_frame, text="Send ▶", width=80, height=28, font=FONT_UI_S,
            command=self.send_chat
        )
        self._send_btn.pack(side="right")

    # ── status bar ─────────────────────────────────────────────────────────────
    def _build_statusbar(self):
        sb = tk.Frame(self, bg=C["status_bg"], height=24)
        sb.grid(row=2, column=0, sticky="ew")
        sb.grid_propagate(False)
        self._status_ws  = tk.Label(sb, text="", bg=C["status_bg"], fg="white", font=("Segoe UI", 9))
        self._status_ws.pack(side="left", padx=10)
        self._status_pos = tk.Label(sb, text="Ln 1, Col 1", bg=C["status_bg"], fg="white", font=("Segoe UI", 9))
        self._status_pos.pack(side="right", padx=10)
        self._status_lang = tk.Label(sb, text="", bg=C["status_bg"], fg="white", font=("Segoe UI", 9))
        self._status_lang.pack(side="right", padx=10)

    # ──────────────────────────────────────────────────────────────────────────
    #  File tree logic
    # ──────────────────────────────────────────────────────────────────────────
    def refresh_tree(self):
        self._tree.delete(*self._tree.get_children())
        p = Path(self.workspace)
        root_id = self._tree.insert("", "end", text=f"📁 {p.name}", values=[str(p)], open=True)
        self._populate_tree(root_id, p)

    def _populate_tree(self, parent_id: str, path: Path):
        try:
            items = sorted(path.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
            for item in items:
                if item.name.startswith("."):
                    continue
                if item.is_dir():
                    node = self._tree.insert(parent_id, "end",
                                             text=f"📁 {item.name}", values=[str(item)])
                    self._tree.insert(node, "end", text="__DUMMY__", values=[""])
                else:
                    icon = _file_icon(item.suffix)
                    self._tree.insert(parent_id, "end",
                                      text=f"{icon} {item.name}", values=[str(item)])
        except PermissionError:
            pass

    def _on_tree_open(self, _event):
        node = self._tree.focus()
        children = self._tree.get_children(node)
        if len(children) == 1 and self._tree.item(children[0], "text") == "__DUMMY__":
            self._tree.delete(children[0])
            path = self._tree.item(node, "values")
            if path:
                self._populate_tree(node, Path(path[0]))

    def _on_tree_dbl(self, _event):
        node = self._tree.focus()
        vals = self._tree.item(node, "values")
        if vals and Path(vals[0]).is_file():
            self.open_file(vals[0])

    def _on_tree_rclick(self, event):
        node = self._tree.identify_row(event.y)
        if not node:
            return
        self._tree.selection_set(node)
        vals = self._tree.item(node, "values")
        path = vals[0] if vals else None

        menu = tk.Menu(self, tearoff=0, bg=C["sidebar"], fg=C["fg"],
                       activebackground=C["selection"], activeforeground=C["fg_white"],
                       font=FONT_UI_S)
        if path and Path(path).is_file():
            menu.add_command(label="Open", command=lambda: self.open_file(path))
            menu.add_separator()
            menu.add_command(label="Delete", command=lambda: self._delete_file(path))
        elif path and Path(path).is_dir():
            menu.add_command(label="New File Here",
                             command=lambda: self._new_file_in(path))
            menu.add_command(label="New Folder Here",
                             command=lambda: self._new_folder_in(path))
            menu.add_separator()
            menu.add_command(label="Refresh", command=self.refresh_tree)
        menu.tk_popup(event.x_root, event.y_root)

    def _delete_file(self, path: str):
        if messagebox.askyesno("Delete", f"Delete {Path(path).name}?"):
            try:
                Path(path).unlink()
                self.refresh_tree()
                if path in self._tabs:
                    self.close_tab(path)
            except Exception as e:
                messagebox.showerror("Error", str(e))

    def _new_file_in(self, folder: str):
        name = _ask_simple(self, "New File", "File name:")
        if name:
            p = Path(folder) / name
            p.write_text("", encoding="utf-8")
            self.refresh_tree()
            self.open_file(str(p))

    def _new_folder_in(self, folder: str):
        name = _ask_simple(self, "New Folder", "Folder name:")
        if name:
            (Path(folder) / name).mkdir(exist_ok=True)
            self.refresh_tree()

    # ──────────────────────────────────────────────────────────────────────────
    #  Editor tabs
    # ──────────────────────────────────────────────────────────────────────────
    def open_file(self, path: str):
        path = str(Path(path).resolve())
        if path in self._tabs:
            self.switch_tab(path)
            return
        try:
            content = Path(path).read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            messagebox.showerror("Error", str(e))
            return

        # Hide welcome label
        self._welcome.place_forget()

        # Create editor frame (fills container)
        ef = tk.Frame(self._editor_container, bg=C["bg"])
        ef.place(relwidth=1, relheight=1)

        # Line numbers
        ln = tk.Text(ef, width=4, bg="#1a1a1a", fg=C["fg_dim"], font=FONT_MONO,
                     relief="flat", bd=0, state="disabled", cursor="arrow",
                     pady=6, padx=4, highlightthickness=0, wrap="none")
        ln.pack(side="left", fill="y")

        # Scrollbars
        yscroll = tk.Scrollbar(ef, orient="vertical")
        xscroll = tk.Scrollbar(ef, orient="horizontal")
        yscroll.pack(side="right", fill="y")
        xscroll.pack(side="bottom", fill="x")

        # Editor
        ed = tk.Text(
            ef,
            bg=C["bg"], fg=C["fg"], insertbackground=C["fg"],
            selectbackground=C["selection"], selectforeground=C["fg_white"],
            font=FONT_MONO, relief="flat", bd=0, wrap="none",
            undo=True, maxundo=200, padx=10, pady=6,
            highlightthickness=0,
            yscrollcommand=lambda *a: (yscroll.set(*a), self._sync_lineno(ln, ed)),
            xscrollcommand=xscroll.set,
            tabs=("4c",),
        )
        ed.pack(side="left", fill="both", expand=True)
        yscroll.config(command=ed.yview)
        xscroll.config(command=ed.xview)

        configure_tags(ed)
        ed.insert("1.0", content)
        ed.edit_reset()

        # Tab button
        name = Path(path).name
        tab_btn = tk.Frame(self._tab_bar, bg=C["tab_active"], cursor="hand2",
                           bd=0, padx=6, pady=4)
        tab_btn.pack(side="left")
        lbl = tk.Label(tab_btn, text=f"{_file_icon(Path(path).suffix)} {name}",
                       bg=C["tab_active"], fg=C["fg_white"], font=FONT_UI_S,
                       cursor="hand2", pady=2)
        lbl.pack(side="left")
        x_btn = tk.Label(tab_btn, text=" ×", bg=C["tab_active"], fg=C["fg_dim"],
                         font=FONT_UI_S, cursor="hand2")
        x_btn.pack(side="left")

        # Bindings
        for w in (tab_btn, lbl):
            w.bind("<Button-1>", lambda e, p=path: self.switch_tab(p))
        x_btn.bind("<Button-1>", lambda e, p=path: self.close_tab(p))
        ed.bind("<<Modified>>", lambda e, p=path: self._on_modified(p))
        ed.bind("<KeyRelease>", lambda e, p=path: self._schedule_hl(p))
        ed.bind("<ButtonRelease>", lambda e, p=path: self._update_pos(p))

        self._tabs[path] = {
            "btn": tab_btn, "lbl": lbl, "x_btn": x_btn,
            "editor": ed, "ln": ln, "frame": ef, "modified": False,
        }

        # Initial highlight
        self.after(80, lambda p=path: self._do_highlight(p))
        self.switch_tab(path)
        self._update_lineno(ln, ed)

    def switch_tab(self, path: str):
        if path not in self._tabs:
            return
        if self._active_path and self._active_path in self._tabs:
            old = self._tabs[self._active_path]
            old["btn"].configure(bg=C["tab_bar"])
            old["lbl"].configure(bg=C["tab_bar"], fg=C["fg_dim"])
            old["x_btn"].configure(bg=C["tab_bar"])
            old["frame"].lower()

        self._active_path = path
        t = self._tabs[path]
        t["btn"].configure(bg=C["tab_active"])
        t["lbl"].configure(bg=C["tab_active"], fg=C["fg_white"])
        t["x_btn"].configure(bg=C["tab_active"])
        t["frame"].lift()
        t["editor"].focus_set()
        self._update_status()

    def close_tab(self, path: str):
        if path not in self._tabs:
            return
        t = self._tabs[path]
        if t["modified"]:
            if not messagebox.askyesno("Unsaved changes",
                                       f"Close {Path(path).name} without saving?"):
                return
        t["btn"].destroy()
        t["frame"].destroy()
        del self._tabs[path]
        if self._active_path == path:
            self._active_path = None
            remaining = list(self._tabs.keys())
            if remaining:
                self.switch_tab(remaining[-1])
            else:
                self._welcome.place(relx=0.5, rely=0.5, anchor="center")
        self._update_status()

    def new_file(self):
        path = filedialog.asksaveasfilename(
            initialdir=self.workspace,
            defaultextension=".py",
            filetypes=[("Python", "*.py"), ("JavaScript", "*.js"),
                       ("All files", "*.*")],
        )
        if path:
            Path(path).write_text("", encoding="utf-8")
            self.refresh_tree()
            self.open_file(path)

    def save_file(self):
        if not self._active_path or self._active_path not in self._tabs:
            return
        t = self._tabs[self._active_path]
        content = t["editor"].get("1.0", "end-1c")
        try:
            Path(self._active_path).write_text(content, encoding="utf-8")
            t["modified"] = False
            name = Path(self._active_path).name
            t["lbl"].configure(text=f"{_file_icon(Path(self._active_path).suffix)} {name}")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def open_folder(self):
        folder = filedialog.askdirectory(initialdir=self.workspace)
        if folder:
            self.workspace = folder
            self.agent.set_workspace(folder)
            self.refresh_tree()
            self._status_ws.configure(text=f"  {Path(folder).name}")

    # ── editor helpers ─────────────────────────────────────────────────────────
    def _on_modified(self, path: str):
        if path not in self._tabs:
            return
        t = self._tabs[path]
        t["editor"].edit_modified(False)
        if not t["modified"]:
            t["modified"] = True
            name = Path(path).name
            t["lbl"].configure(text=f"{_file_icon(Path(path).suffix)} {name} ●")

    def _schedule_hl(self, path: str):
        if path in self._hl_after:
            self.after_cancel(self._hl_after[path])
        self._hl_after[path] = self.after(400, lambda: self._do_highlight(path))
        self._update_pos(path)

    def _do_highlight(self, path: str):
        if path not in self._tabs:
            return
        ed = self._tabs[path]["editor"]
        ext = Path(path).suffix
        try:
            highlight(ed, ext)
        except Exception:
            pass
        self._update_lineno(self._tabs[path]["ln"], ed)

    def _update_lineno(self, ln: tk.Text, ed: tk.Text):
        ln.configure(state="normal")
        ln.delete("1.0", "end")
        count = int(ed.index("end-1c").split(".")[0])
        ln.insert("1.0", "\n".join(str(i) for i in range(1, count + 1)))
        ln.configure(state="disabled")

    def _sync_lineno(self, ln: tk.Text, ed: tk.Text):
        ln.yview_moveto(ed.yview()[0])

    def _update_pos(self, path: str):
        if path not in self._tabs:
            return
        idx = self._tabs[path]["editor"].index("insert")
        ln, col = idx.split(".")
        self._status_pos.configure(text=f"Ln {ln}, Col {int(col)+1}")

    # ──────────────────────────────────────────────────────────────────────────
    #  Chat
    # ──────────────────────────────────────────────────────────────────────────
    def _on_enter_key(self, event):
        mods = event.state
        if mods & 0x1:   # Shift held
            return       # allow newline
        self.send_chat()
        return "break"

    # ──────────────────────────────────────────────────────────────────────────
    #  Working animation
    # ──────────────────────────────────────────────────────────────────────────
    def _start_working(self):
        """Insert an animated 'AI is working' bubble at the bottom of chat."""
        self._spin_idx   = 0
        self._spin_after = None

        frame = tk.Frame(self._chat_inner, bg="#1c2a3a", padx=12, pady=10)
        frame.pack(fill="x", padx=8, pady=(3, 6))
        self._working_frame = frame

        # Top row: spinner + main label
        top = tk.Frame(frame, bg="#1c2a3a")
        top.pack(fill="x")

        self._spin_icon = tk.Label(
            top, text=_SPINNER[0], bg="#1c2a3a", fg="#5b9bd5",
            font=("Consolas", 14),
        )
        self._spin_icon.pack(side="left")

        self._spin_label = tk.Label(
            top, text=" AI работает", bg="#1c2a3a", fg="#7fb3e0",
            font=("Segoe UI", 11, "bold"),
        )
        self._spin_label.pack(side="left")

        # Elapsed timer
        self._spin_elapsed = tk.Label(
            top, text="  0s", bg="#1c2a3a", fg="#4a6a8a",
            font=("Consolas", 10),
        )
        self._spin_elapsed.pack(side="right")

        # Bottom row: current tool status
        self._spin_status = tk.Label(
            frame, text="", bg="#1c2a3a", fg="#4a7a9b",
            font=("Consolas", 10), anchor="w", wraplength=300,
        )
        self._spin_status.pack(fill="x", pady=(4, 0))

        self._spin_start_time = __import__("time").monotonic()
        self._tick_working()
        self.after(40, lambda: self._chat_canvas.yview_moveto(1.0))

    def _tick_working(self):
        if not self._busy:
            return
        import time
        self._spin_idx = (self._spin_idx + 1) % len(_SPINNER)
        self._spin_icon.configure(text=_SPINNER[self._spin_idx])

        elapsed = int(time.monotonic() - self._spin_start_time)
        self._spin_elapsed.configure(text=f"  {elapsed}s")

        # Pulse the label color between two shades for a subtle glow effect
        pulse_colors = ["#7fb3e0", "#5b9bd5", "#4a8bc4", "#5b9bd5"]
        self._spin_label.configure(
            fg=pulse_colors[(self._spin_idx // 2) % len(pulse_colors)]
        )

        self._spin_after = self.after(130, self._tick_working)

    def _update_working_status(self, tool_name: str, args: dict):
        """Called from on_tool_call to show which tool is running."""
        if not hasattr(self, "_spin_status") or not self._spin_status.winfo_exists():
            return
        icon = _TOOL_ICON.get(tool_name, "⚙️")
        # Pick the most informative arg value (path, pattern, source…)
        detail = (
            args.get("path") or args.get("pattern") or
            args.get("source") or args.get("query") or ""
        )
        detail_str = f"  {detail}" if detail else ""
        self._spin_status.configure(text=f"  {icon} {tool_name}{detail_str}")
        self.after(20, lambda: self._chat_canvas.yview_moveto(1.0))

    def _stop_working(self):
        if self._spin_after is not None:
            self.after_cancel(self._spin_after)
            self._spin_after = None
        if hasattr(self, "_working_frame") and self._working_frame.winfo_exists():
            self._working_frame.destroy()

    def send_chat(self):
        if self._busy:
            return
        text = self._chat_input.get("1.0", "end").strip()
        if not text:
            return
        self._chat_input.delete("1.0", "end")

        self._add_bubble("user", text)
        self._busy = True
        self._send_btn.configure(state="disabled", text="…")
        self._start_working()

        # Add workspace context to first message if workspace is set
        ctx_prefix = f"[Workspace: {self.workspace}]\n"
        full_text = ctx_prefix + text

        def run():
            def on_tool(name, args, result):
                # Update spinner status while tool runs
                self.after(0, lambda n=name, a=args: self._update_working_status(n, a))
                # Add tool bubble after result is ready
                short = result.split("\n")[0][:80]
                display = (
                    f"{_TOOL_ICON.get(name, '⚙️')} {name}"
                    f"({', '.join(f'{k}={repr(v)[:40]}' for k, v in args.items())})\n"
                    f"→ {short}"
                )
                self.after(0, lambda d=display: self._add_bubble("tool", d))

            reply = self.agent.chat(full_text, on_tool_call=on_tool)
            self.after(0, lambda r=reply: self._finish_chat(r))

        threading.Thread(target=run, daemon=True).start()

    def _finish_chat(self, reply: str):
        self._busy = False
        self._stop_working()
        self._send_btn.configure(state="normal", text="Send ▶")
        self._add_bubble("ai", reply)
        self._update_token_label()
        self._update_undo_btn()
        self.refresh_tree()
        # Reload any open modified files
        for path, t in self._tabs.items():
            if Path(path).exists():
                new_content = Path(path).read_text(encoding="utf-8", errors="replace")
                cur = t["editor"].get("1.0", "end-1c")
                if cur != new_content:
                    t["editor"].delete("1.0", "end")
                    t["editor"].insert("1.0", new_content)
                    t["editor"].edit_modified(False)
                    t["modified"] = False
                    name = Path(path).name
                    t["lbl"].configure(text=f"{_file_icon(Path(path).suffix)} {name}")
                    self.after(100, lambda p=path: self._do_highlight(p))

    def _add_bubble(self, role: str, text: str):
        colors = {"user": C["bubble_user"], "ai": C["bubble_ai"], "tool": C["bubble_tool"]}
        labels = {"user": "You", "ai": "AI", "tool": ""}
        fg = C["fg_white"] if role == "user" else C["fg"]
        bg = colors.get(role, C["bubble_ai"])

        bubble = tk.Frame(self._chat_inner, bg=bg, padx=10, pady=8)
        bubble.pack(fill="x", padx=8, pady=3)

        if labels[role]:
            tk.Label(bubble, text=labels[role], bg=bg, fg=C["fg_dim"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w")

        # Use Text widget for selectable, wrapping message
        tw = tk.Text(bubble, bg=bg, fg=fg, font=FONT_UI_S if role == "tool" else FONT_UI,
                     relief="flat", bd=0, wrap="word", cursor="arrow",
                     highlightthickness=0, padx=0, pady=2)
        tw.insert("1.0", text)
        tw.configure(state="disabled",
                     height=min(20, text.count("\n") + 2))
        tw.pack(fill="x")

        # Scroll to bottom
        self.after(50, lambda: self._chat_canvas.yview_moveto(1.0))

    def _on_chat_configure(self, _event):
        self._chat_canvas.configure(scrollregion=self._chat_canvas.bbox("all"))

    def _on_canvas_resize(self, event):
        self._chat_canvas.itemconfig(self._chat_win, width=event.width)

    def clear_chat(self):
        for w in self._chat_inner.winfo_children():
            w.destroy()
        self.agent.ctx.clear()
        self._update_token_label()
        # Note: tracker is NOT cleared here — undo is still available after chat clear

    # ──────────────────────────────────────────────────────────────────────────
    #  Settings
    # ──────────────────────────────────────────────────────────────────────────
    # ──────────────────────────────────────────────────────────────────────────
    #  Undo AI changes
    # ──────────────────────────────────────────────────────────────────────────
    def _update_undo_btn(self):
        n = self.agent.tracker.count
        color = "#7c2020" if n == 0 else "#c0392b"
        self._undo_btn.configure(
            text=f"↩ Undo AI  ({n})",
            fg_color=color,
        )

    def undo_ai_changes(self):
        tracker = self.agent.tracker
        if tracker.count == 0:
            messagebox.showinfo("Undo AI", "No AI changes to revert in this session.")
            return

        # Show confirmation dialog with change list
        dlg = ctk.CTkToplevel(self)
        dlg.title("Undo All AI Changes")
        dlg.geometry("560x440")
        dlg.resizable(True, True)
        dlg.grab_set()

        ctk.CTkLabel(
            dlg, text=f"Revert {tracker.count} AI change(s)?",
            font=("Segoe UI", 14, "bold")
        ).pack(padx=20, pady=(16, 4), anchor="w")

        ctk.CTkLabel(
            dlg, text="The following operations will be undone (in reverse order):",
            font=FONT_UI_S, text_color=C["fg_dim"]
        ).pack(padx=20, pady=(0, 8), anchor="w")

        # Change list
        txt = tk.Text(
            dlg, bg="#1e1e1e", fg=C["fg"], font=("Consolas", 11),
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground="#444", padx=10, pady=8,
            state="normal", wrap="none",
        )
        txt.pack(fill="both", expand=True, padx=20, pady=0)
        sb = tk.Scrollbar(dlg, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)

        summary = tracker.summary()
        txt.insert("1.0", summary)
        # Colorize lines
        for i, line in enumerate(summary.split("\n"), 1):
            ln = f"{i}.0"
            le = f"{i}.end"
            if line.strip().startswith("+"):
                txt.tag_add("green", ln, le)
            elif line.strip().startswith("-"):
                txt.tag_add("red", ln, le)
            elif line.strip().startswith("~"):
                txt.tag_add("yellow", ln, le)
            elif line.strip().startswith("→"):
                txt.tag_add("blue", ln, le)
        txt.tag_configure("green",  foreground="#5fa05f")
        txt.tag_configure("red",    foreground="#e05555")
        txt.tag_configure("yellow", foreground="#e0b050")
        txt.tag_configure("blue",   foreground="#5fa0e0")
        txt.configure(state="disabled")

        def do_undo():
            dlg.destroy()
            results = self.agent.undo_all()
            self.refresh_tree()
            # Reload all open files that may have changed
            for path, t in list(self._tabs.items()):
                if Path(path).exists():
                    new_c = Path(path).read_text(encoding="utf-8", errors="replace")
                    cur_c = t["editor"].get("1.0", "end-1c")
                    if cur_c != new_c:
                        t["editor"].delete("1.0", "end")
                        t["editor"].insert("1.0", new_c)
                        t["editor"].edit_modified(False)
                        t["modified"] = False
                        name = Path(path).name
                        t["lbl"].configure(text=f"{_file_icon(Path(path).suffix)} {name}")
                        self.after(80, lambda p=path: self._do_highlight(p))
                elif path in self._tabs:
                    self.close_tab(path)

            self._update_undo_btn()
            self._show_undo_results(results)

        btn_row = ctk.CTkFrame(dlg, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=14)
        ctk.CTkButton(btn_row, text="↩ Undo All Changes", width=160,
                      fg_color="#c0392b", hover_color="#e74c3c",
                      command=do_undo).pack(side="right", padx=4)
        ctk.CTkButton(btn_row, text="Cancel", width=90,
                      fg_color="gray30", hover_color="gray40",
                      command=dlg.destroy).pack(side="right")

    def _show_undo_results(self, results: list[str]):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Undo Complete")
        dlg.geometry("520x360")
        dlg.grab_set()

        ok = sum(1 for r in results if r.startswith("✓"))
        warn = len(results) - ok
        summary = f"✓ {ok} reverted" + (f"   ⚠ {warn} skipped/failed" if warn else "")
        ctk.CTkLabel(dlg, text=summary, font=("Segoe UI", 13, "bold")).pack(padx=20, pady=14)

        txt = tk.Text(dlg, bg="#1e1e1e", fg=C["fg"], font=("Consolas", 11),
                      relief="flat", bd=0, highlightthickness=1,
                      highlightbackground="#444", padx=10, pady=8, wrap="none")
        txt.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        txt.insert("1.0", "\n".join(results))
        for i, line in enumerate(results, 1):
            ln, le = f"{i}.0", f"{i}.end"
            if line.startswith("✓"):
                txt.tag_add("ok",   ln, le)
            elif line.startswith("⚠"):
                txt.tag_add("warn", ln, le)
            else:
                txt.tag_add("err",  ln, le)
        txt.tag_configure("ok",   foreground="#5fa05f")
        txt.tag_configure("warn", foreground="#e0b050")
        txt.tag_configure("err",  foreground="#e05555")
        txt.configure(state="disabled")

        ctk.CTkButton(dlg, text="Close", command=dlg.destroy).pack(pady=10)

    def open_settings(self):
        dlg = SettingsDialog(self, self.settings)
        self.wait_window(dlg)
        if dlg.result:
            self.settings = dlg.result
            save_settings(self.settings)
            self.agent.update_settings(self.settings)

    # ──────────────────────────────────────────────────────────────────────────
    #  Status / misc
    # ──────────────────────────────────────────────────────────────────────────
    def _update_status(self):
        ws_name = Path(self.workspace).name
        self._status_ws.configure(text=f"  📁 {ws_name}")
        if self._active_path:
            ext = Path(self._active_path).suffix or "Plain text"
            self._status_lang.configure(text=ext.lstrip(".").upper() or "TXT")
        else:
            self._status_lang.configure(text="")

    def _update_token_label(self):
        used, mx = self.agent.ctx.token_stats()
        pct = used / mx * 100
        color = "#ff6b6b" if pct > 85 else "#f59e0b" if pct > 65 else C["fg_dim"]
        self._token_lbl.configure(
            text=f"{used:,}/{mx:,} tok ({pct:.0f}%)", fg=color
        )


# ──────────────────────────────────────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────────────────────────────────────
_ICONS = {
    ".py": "🐍", ".js": "📜", ".ts": "📘", ".html": "🌐", ".htm": "🌐",
    ".css": "🎨", ".json": "📋", ".md": "📝", ".txt": "📄",
    ".sh": "⚙", ".bat": "⚙", ".yml": "📋", ".yaml": "📋",
    ".png": "🖼", ".jpg": "🖼", ".jpeg": "🖼", ".gif": "🖼",
    ".go": "🐹", ".rs": "🦀", ".java": "☕", ".cpp": "⚙", ".c": "⚙",
}

def _file_icon(ext: str) -> str:
    return _ICONS.get(ext.lower(), "📄")


def _ask_simple(parent, title: str, prompt: str) -> str | None:
    """Minimal single-line input dialog."""
    dlg = ctk.CTkToplevel(parent)
    dlg.title(title)
    dlg.geometry("340x130")
    dlg.resizable(False, False)
    dlg.grab_set()
    result = [None]

    ctk.CTkLabel(dlg, text=prompt, font=FONT_UI).pack(padx=20, pady=(16, 6))
    var = ctk.StringVar()
    entry = ctk.CTkEntry(dlg, textvariable=var, width=280)
    entry.pack(padx=20)
    entry.focus_set()

    def ok():
        result[0] = var.get().strip()
        dlg.destroy()

    entry.bind("<Return>", lambda e: ok())
    ctk.CTkButton(dlg, text="OK", width=80, command=ok).pack(pady=12)
    dlg.wait_window()
    return result[0] or None


# ──────────────────────────────────────────────────────────────────────────────
#  Entry point
# ──────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = AIIDEApp()
    app.mainloop()
