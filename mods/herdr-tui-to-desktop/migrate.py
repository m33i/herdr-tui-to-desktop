#!/usr/bin/env python3
"""Move a Herdr TUI session into the Herdr desktop app.

  migrate.py plan [--session NAME] [--json]
      What would move. Changes nothing.

  migrate.py run [--session NAME] [--settings] [--wait MINUTES] [--detach] [--again] [--json]
      Waits until no agent is busy, stops the TUI session, then recreates every
      workspace, tab and split in the app. Each agent reopens in its own pane on the
      same conversation; every other pane gets a shell in its folder.
      --settings  also brings the TUI theme, [keys] (prefix included) and worktree folder.
      --detach    keep running after this process's terminal closes; needed when this runs
                  inside the TUI session it migrates (an agent migrating itself).

If something fails, the TUI session.json is untouched: run `herdr` to get it back.
Python 3.11+, standard library only. Needs `herdr` (Herdr TUI) and `hc` (herdr-core) on PATH.
"""
import argparse
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import time
import tomllib
import uuid

IDLE = {"idle", "done"}
DATA = Path(os.environ.get("HERDR_APP_HOME") or Path.home() / ".config/herdr-app") / "data/herdr-tui-to-desktop"


class Failure(Exception):
    pass


def herdr(*args, session=None):
    """Herdr TUI CLI, JSON out."""
    prefix = ["herdr"] + (["--session", session] if session and session != "default" else [])
    result = subprocess.run(prefix + list(args), capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise Failure(f"herdr {' '.join(args)}: {(result.stderr or result.stdout).strip()[:300]}")
    return json.loads(result.stdout) if result.stdout.strip().startswith("{") else result.stdout


class Core:
    """herdr-core JSON-RPC over `hc connect`, one request at a time."""

    def __init__(self):
        self.process = subprocess.Popen(["hc", "connect"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.next_id = 0

    def __call__(self, method, **params):
        self.next_id += 1
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()
        for line in self.process.stdout:
            message = json.loads(line)
            if message.get("id") == self.next_id:
                if "error" in message:
                    raise Failure(f"hc {method}: {message['error'].get('message', message['error'])}")
                return message["result"]
        raise Failure("hc connect closed")

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=5)


# --- Reading the TUI session -------------------------------------------------------------

def find_session(name):
    """The named TUI session; without a name, the one this runs in, else the default one."""
    sessions = herdr("session", "list", "--json")["sessions"]
    socket_dir = str(Path(os.environ.get("HERDR_SOCKET_PATH", "/")).parent)
    match = (next((s for s in sessions if s["name"] == name), None) if name else
             next((s for s in sessions if s["session_dir"] == socket_dir), None) or next((s for s in sessions if s.get("default")), None))
    if not match:
        raise Failure(f"No Herdr TUI session {name or '(default)'}. Known: {', '.join(s['name'] for s in sessions)}")
    return match


def resume_argv(session):
    """The command that reopens a saved agent conversation, or None when we don't know one."""
    agent, kind, value = session.get("agent"), session.get("kind"), session.get("value")
    if not value:
        return None
    if agent == "claude" and kind == "id":
        return ["claude", "--resume", value]
    if agent == "codex" and kind == "id":
        return ["codex", "resume", value]
    # Their --resume value is optional, so it must be attached with = or it would be read as a prompt.
    if agent == "grok" and kind == "id":
        return ["grok", f"--resume={value}"]
    if agent == "omp" and kind == "path" and Path(value).is_file():
        return ["omp", f"--resume={value}"]
    return None


def workspace_name(workspace):
    cwd = workspace.get("identity_cwd") or ""
    return (workspace.get("custom_name") or (workspace.get("worktree_space") or {}).get("label")
            or ("~" if cwd == str(Path.home()) else Path(cwd).name) or "workspace")


def read_session(path):
    """Workspaces -> tabs -> {tree, panes: {key: {folder, agent, argv}}} from TUI session.json."""
    raw = json.loads(Path(path).read_text())
    workspaces = []
    for workspace in raw.get("workspaces", []):
        tabs = []
        for tab in workspace.get("tabs", []):
            panes = {}
            for key, pane in tab["panes"].items():
                session = pane.get("agent_session") or {}
                folder = pane.get("cwd") or str(Path.home())
                # A folder that no longer exists can't start a terminal; open in home and report it.
                gone = None if Path(folder).is_dir() else folder
                panes[str(key)] = {"folder": str(Path.home()) if gone else folder, "missing": gone,
                                   "agent": session.get("agent"), "argv": resume_argv(session)}
            tabs.append({"name": tab.get("custom_name") or "", "tree": tab["layout"], "panes": panes})
        workspaces.append({"name": workspace_name(workspace), "folder": workspace.get("identity_cwd") or str(Path.home()),
                           "tabs": tabs})
    return workspaces


def busy_agents(session):
    """TUI agents still working or waiting for the person: [(pane, agent, status)]."""
    agents = herdr("agent", "list", session=session["name"])["result"]["agents"]
    return [(a["pane_id"], a.get("agent"), a.get("agent_status", "unknown")) for a in agents if a.get("agent_status") not in IDLE]


def inside(session):
    """True when this process runs in a pane of that TUI session, so stopping it would end us.
    HERDR_* variables alone don't prove it: they leak into anything started from a TUI pane, the app included."""
    pane = os.environ.get("HERDR_PANE_ID")
    if not pane or not session.get("running"):
        return False
    try:
        shell = herdr("pane", "process-info", "--pane", pane, session=session["name"])["result"]["process_info"]["shell_pid"]
    except (Failure, KeyError, TypeError):
        return False
    pid = os.getpid()
    for _ in range(64):
        if pid == shell:
            return True
        parent = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if not parent.isdigit() or int(parent) <= 1:
            return False
        pid = int(parent)
    return False


# --- Building the app layout -----------------------------------------------------------------

def identifier(prefix):
    return prefix + uuid.uuid4().hex


def in_login_shell(argv):
    """Run argv the way a Herdr tab does: through the login shell, which stays open after it exits."""
    # SHELL can be missing when Herdr TUI was started by a service; the account's shell is what the app uses.
    shell = os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell or "/bin/sh"
    if Path(shell).name not in {"bash", "zsh", "sh", "dash", "ksh"}:
        return argv  # shortcut: fish/nu get the agent directly and the pane closes when it exits; add their syntax if asked.
    return [shell, "-lic", '"$@"; exec "$0" -li', shell, *argv]


def build_tree(node, terminals):
    """TUI split tree -> app layout node. Horizontal splits sit side by side (row)."""
    if "Pane" in node:
        return {"id": identifier("p"), "type": "block", "content": {"terminal": terminals[str(node["Pane"])]}}
    split = node["Split"]
    first, second = build_tree(split["first"], terminals), build_tree(split["second"], terminals)
    first["size"], second["size"] = {"weight": split["ratio"]}, {"weight": 1 - split["ratio"]}
    return {"id": identifier("s"), "type": "row" if split["direction"] == "Horizontal" else "column", "children": [first, second]}


def create(core, workspaces):
    """Start every pane's terminal, then write the spaces into the app's layout document.

    Terminals start without herdr.space/herdr.tab labels and get them only after the layout lists them:
    the app adopts a labelled terminal it doesn't know as an extra split."""
    spaces, labels, agents = [], {}, []
    for workspace in workspaces:
        space = {"id": identifier("sp"), "name": workspace["name"], "folder": workspace["folder"], "tabs": []}
        for tab in workspace["tabs"]:
            tab_id, terminals = identifier("tb"), {}
            for key, pane in tab["panes"].items():
                params = {"cwd": pane["folder"], "keep": True, "no_parent": True, "no_notify": True}
                if pane["argv"]:
                    params["argv"] = in_login_shell(pane["argv"])
                address = core("terminal.run", **params)["address"]
                terminals[key] = address
                labels[address] = {"herdr.space": space["id"], "herdr.tab": tab_id}
                if pane["argv"]:
                    agents.append((address, pane["argv"][0], space["name"]))
            root = build_tree(tab["tree"], terminals)
            if root["type"] == "block":
                root = {"id": tab_id, "type": "row", "children": [root]}
            root["id"] = tab_id
            space["tabs"].append({"id": tab_id, "name": tab["name"], "root": root})
        spaces.append(space)
    for attempt in range(10):
        document = core("doc.get", name="herdr-app")
        value = document.get("value") or {"spaces": []}
        value.setdefault("spaces", []).extend(spaces)
        try:
            core("doc.set", name="herdr-app", value=value, version=document["version"])
            break
        except Failure as error:
            if "conflict" not in str(error).lower() or attempt == 9:
                raise
    for address, label in labels.items():
        core("terminal.label", terminal=address, labels=label)
    return spaces, agents


def started(core, agents, seconds=15, settle=4):
    """Agents not running in their pane: never started within `seconds` (a shell profile can take over first),
    or gone `settle` seconds later (a resume that fails, such as a conversation that was never saved, exits at once)."""
    def running(address, name):
        terminal = core("terminal.get", terminal=address)
        foreground = terminal.get("foreground") or {}
        # Claude's process name is its version, so the program shows in argv, not the name.
        names = {Path(a).name for a in (foreground.get("argv") or [])[:2]} | {Path(foreground.get("name") or "").name}
        return bool(terminal.get("status")) or name in names
    waiting = {address: (name, space) for address, name, space in agents}
    deadline = time.monotonic() + seconds
    while waiting and time.monotonic() < deadline:
        waiting = {a: v for a, v in waiting.items() if not running(a, v[0])}
        time.sleep(0.5)
    time.sleep(settle)
    failed = dict(waiting) | {a: (n, s) for a, n, s in agents if a not in waiting and not running(a, n)}
    return [f"{space}: {name} ({address}), see that pane" for address, (name, space) in failed.items()]


# --- TUI settings -> app ------------------------------------------------------------------

# Built-in TUI palettes (herdrdev/herdr src/app/state.rs): accent, panel, selection, surface0,
# overlay0, text, subtext0, mauve, green, yellow, red, blue, teal.
PALETTES = {
    "catppuccin": "89b4fa 181825 313244 313244 6c7086 cdd6f4 a6adc8 cba6f7 a6e3a1 f9e2af f38ba8 89b4fa 94e2d5",
    "catppuccin-latte": "1e66f5 eff1f5 bdd0f5 ccd0da 9ca0b0 4c4f69 6c6f85 8839ef 40a02b df8e1d d20f39 1e66f5 179299",
    "tokyo-night": "7aa2f7 1a1b26 2d3650 24283b 565f89 c0caf5 a9b1d6 bb9af7 9ece6a e0af68 f7768e 7aa2f7 7dcfff",
    "tokyo-night-day": "2e7de9 e1e2e7 b6cae7 c4c8da 8990b3 3760bf 6172b0 7847bd 587539 8c6c3e f52a65 2e7de9 118c74",
    "dracula": "bd93f9 282a36 463f5d 44475a 6272a4 f8f8f2 d2d2dc ff79c6 50fa7b f1fa8c ff5555 8be9fd 8be9fd",
    "nord": "88c0d0 2e3440 40505d 3b4252 4c566a eceff4 d8dee9 b48ead a3be8c ebcb8b bf616a 81a1c1 8fbcbb",
    "gruvbox": "d79921 282828 4b3f27 3c3836 928374 ebdbb2 d5c4a1 d3869b b8bb26 fabd2f fb4934 83a598 8ec07c",
    "gruvbox-light": "076678 fbf1c7 ebdbb2 ebdbb2 928374 3c3836 504945 8f3f71 79740e b57614 9d0006 076678 427b58",
    "one-dark": "61afef 282c34 334659 2c313a 5c6370 abb2bf 969ca8 c678dd 98c379 e5c07b e06c75 61afef 56b6c2",
    "one-light": "4078f2 fafafa cddbf8 f0f0f1 a0a1a7 383a42 686b77 a626a4 50a14f c18401 e45649 4078f2 0184bc",
    "solarized": "268bd2 002b36 083e55 073642 586e75 93a1a1 839496 d33682 859900 b58900 dc322f 268bd2 2aa198",
    "solarized-light": "268bd2 fdf6e3 c9dcdf eee8d5 93a1a1 657b83 839496 d33682 859900 b58900 dc322f 268bd2 2aa198",
    "kanagawa": "7e9cd8 1f1f28 32384b 2a2a37 727169 dcd7ba c8c3aa 957fb8 76946a c0a36e c34043 7e9cd8 7fb4ca",
    "kanagawa-lotus": "4d699b f2ecbc dcd5ac dcd5ac a09cac 545464 43436c 624c83 6f894e 77713f c84053 4d699b 4e8ca2",
    "rose-pine": "c4a7e7 191724 3b344b 1f1d2e 6e6a86 e0def4 c8c5dc c4a7e7 31748f f6c177 eb6f92 31748f 9ccfd8",
    "rose-pine-dawn": "907aa9 faf4ed f2e9e1 f2e9e1 9893a5 464261 797593 907aa9 286983 ea9d34 b4637a 286983 56949f",
    "vesper": "ffc799 1a1a1a 232323 232323 5c5c5c ffffff a0a0a0 ffd1a8 99ffe4 ffc799 ff8080 b0b0b0 66ddcc",
}
THEME_ALIASES = {"catppuccin-mocha": "catppuccin", "latte": "catppuccin-latte", "light": "catppuccin-latte",
                 "tokyonight": "tokyo-night", "tokyo-day": "tokyo-night-day", "gruvbox-dark": "gruvbox",
                 "onedark": "one-dark", "onelight": "one-light", "solarized-dark": "solarized",
                 "lotus": "kanagawa-lotus", "rosepine": "rose-pine", "dawn": "rose-pine-dawn"}

# TUI defaults (`herdr --default-config`, 0.9.5) and the app command for each action. Actions with no
# app command (worktrees, detach, reload, notifications, scrollback, pane cycling, resize mode) are reported.
DEFAULT_KEYS = {
    "help": "prefix+?", "settings": "prefix+s", "workspace_picker": "prefix+w", "goto": "prefix+g",
    "new_workspace": "prefix+shift+n", "new_worktree": "prefix+shift+g", "rename_workspace": "prefix+shift+w",
    "close_workspace": "prefix+shift+d", "new_tab": "prefix+c", "rename_tab": "prefix+shift+t", "previous_tab": "prefix+p",
    "next_tab": "prefix+n", "switch_tab": "prefix+1..9", "close_tab": "prefix+shift+x", "rename_pane": "prefix+shift+p",
    "focus_pane_left": "prefix+h", "focus_pane_down": "prefix+j", "focus_pane_up": "prefix+k", "focus_pane_right": "prefix+l",
    "split_vertical": "prefix+v", "split_horizontal": "prefix+minus", "close_pane": "prefix+x", "zoom": "prefix+z",
    "toggle_sidebar": "prefix+b", "detach": "prefix+q", "reload_config": "prefix+shift+r", "open_notification_target": "prefix+o",
    "edit_scrollback": "prefix+e", "cycle_pane_next": "prefix+tab", "cycle_pane_previous": "prefix+shift+tab", "resize_mode": "prefix+r",
}
APP_COMMANDS = {
    "help": "app.help", "settings": "app.settings", "workspace_picker": "mod.open:picker", "goto": "app.palette",
    "new_workspace": "space.new", "rename_workspace": "space.rename", "close_workspace": "space.close",
    "previous_workspace": "space.prev", "next_workspace": "space.next", "previous_agent": "agent.prev", "next_agent": "agent.next",
    "new_tab": "tab.new", "rename_tab": "tab.rename", "previous_tab": "tab.prev", "next_tab": "tab.next", "close_tab": "tab.close",
    "rename_pane": "pane.rename", "split_vertical": "pane.split:right", "split_horizontal": "pane.split:down",
    "close_pane": "pane.close", "zoom": "pane.zoom", "fullscreen": "pane.zoom", "toggle_sidebar": "layout.toggle:sidebar",
    **{f"focus_pane_{d}": f"pane.go:{d}" for d in ["left", "down", "up", "right"]},
    **{f"swap_pane_{d}": f"pane.swap:{d}" for d in ["left", "down", "up", "right"]},
    "switch_tab": "tab.select", "switch_workspace": "space.select", "focus_agent": "agent.select",
}
KEY_NAMES = {"minus": "-", "comma": ",", "period": ".", "slash": "/", "backslash": "\\", "quote": "'", "semicolon": ";",
             "backtick": "`", "plus": "+", "return": "enter", "esc": "escape", "bs": "backspace"}
MODIFIERS = {"ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt", "option": "alt", "meta": "alt",
             "cmd": "cmd", "command": "cmd", "super": "cmd"}


def keystroke(combo):
    """TUI `ctrl+shift+o` -> app `ctrl-shift-o`; None for what the app can't express."""
    *modifiers, key = combo.strip().lower().split("+")
    key = KEY_NAMES.get(key, key)
    if not key or any(m not in MODIFIERS for m in modifiers):
        return None
    return "-".join([MODIFIERS[m] for m in modifiers] + [key])


def convert_keys(keys):
    """TUI [keys] (defaults plus the person's changes) -> ({app keystroke: command}, [skipped actions]).
    `prefix+x` becomes the two-key sequence `<prefix> x`, as in TUI."""
    prefix = keys.get("prefix", "ctrl+b")
    prefixes = [p for p in map(keystroke, [prefix] if isinstance(prefix, str) else prefix) if p]
    bindings, skipped = {}, []
    for action, value in {**DEFAULT_KEYS, **keys}.items():
        if action in ("prefix", "indexed", "command") or not value:
            continue
        if action not in APP_COMMANDS:
            skipped.append(action)
            continue
        for combo in [value] if isinstance(value, str) else value:
            indexed = range(1, 10) if "1..9" in combo else [None]
            for n in indexed:
                text = combo.replace("1..9", str(n)) if n else combo
                stroke = keystroke(text.removeprefix("prefix+"))
                if stroke is None:
                    skipped.append(action)
                    continue
                command = f"{APP_COMMANDS[action]}:{n}" if n else APP_COMMANDS[action]
                for full in [f"{p} {stroke}" for p in prefixes] if text.startswith("prefix+") else [stroke]:
                    bindings[full] = command
    if keys.get("command"):
        skipped.append("custom [[keys.command]]")
    return bindings, sorted(set(skipped))


def theme_file(name):
    accent, background, selection, surface, overlay, text, subtext, mauve, green, yellow, red, blue, teal = \
        ["#" + c for c in PALETTES[name].split()]
    normal = [surface, red, green, yellow, blue, mauve, teal, subtext]
    return {"background": background, "foreground": text, "selection": selection, "cursor": accent,
            "ansi": normal + [overlay] + normal[1:7] + [text], "colors": {"accent": accent}}


def read_settings(config_path):
    if not config_path.is_file():
        return None
    config = tomllib.loads(config_path.read_text())
    theme_config = config.get("theme") or {}
    name = lambda n: THEME_ALIASES.get(n, n)
    theme = name(theme_config.get("name") or "catppuccin")
    if theme_config.get("auto_switch") and theme_config.get("dark_name") and theme_config.get("light_name"):
        theme = {"dark": name(theme_config["dark_name"]), "light": name(theme_config["light_name"])}
    if not all(n in PALETTES for n in ([theme] if isinstance(theme, str) else theme.values())):
        theme = None  # `terminal` follows the host terminal; the app's default is the closest thing.
    keys, skipped = convert_keys(config.get("keys") or {})
    worktrees = (config.get("worktrees") or {}).get("directory")
    return {"theme": theme, "keys": keys, "skipped_keys": skipped, "worktrees": worktrees}


def apply_settings(app_home, settings):
    """Write theme files, settings.json and keys.json. What the person already set in the app wins."""
    settings_path, keys_path = app_home / "settings.json", app_home / "keys.json"
    current = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    keys = json.loads(keys_path.read_text()) if keys_path.exists() else {}
    kept = []
    theme = settings["theme"]
    if theme:
        for n in [theme] if isinstance(theme, str) else theme.values():
            path = app_home / "themes" / f"{n}.json"
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(theme_file(n), indent=2) + "\n")
        if current.setdefault("theme", theme) != theme:
            kept.append("theme")
    if settings["worktrees"] and current.setdefault("worktrees", {"directory": settings["worktrees"]})["directory"] != settings["worktrees"]:
        kept.append("worktrees.directory")
    shortcuts = keys.setdefault("global", {})
    taken = sorted(k for k, command in settings["keys"].items() if shortcuts.get(k, command) != command)
    shortcuts.update({k: command for k, command in settings["keys"].items() if k not in taken})
    settings_path.write_text(json.dumps(current, indent=2) + "\n")
    keys_path.write_text(json.dumps(keys, indent=2) + "\n")
    return {"theme": theme, "keys": len(settings["keys"]) - len(taken), "kept_app_settings": kept,
            "keys_already_used": taken, "not_converted": settings["skipped_keys"]}


# --- Commands ---------------------------------------------------------------------------------

def plan(session):
    session_dir = Path(session["session_dir"])
    workspaces = read_session(session_dir / "session.json")
    panes = [p for w in workspaces for t in w["tabs"] for p in t["panes"].values()]
    return {"session": session["name"], "running": session.get("running", False),
            "sessions": [s["name"] for s in herdr("session", "list", "--json")["sessions"]],
            "workspaces": [{"name": w["name"], "panes": sum(len(t["panes"]) for t in w["tabs"]),
                            "agents": [p["agent"] for t in w["tabs"] for p in t["panes"].values() if p["agent"]],
                            "tabs": [{"name": t["name"], "panes": len(t["panes"]),
                                      "agents": [p["agent"] for p in t["panes"].values() if p["agent"]]} for t in w["tabs"]]}
                           for w in workspaces],
            "agents_resumed": sum(1 for p in panes if p["argv"]),
            "agents_without_resume": sorted({p["agent"] for p in panes if p["agent"] and not p["argv"]}),
            "missing_programs": sorted({p["argv"][0] for p in panes if p["argv"] and not shutil.which(p["argv"][0])}),
            "missing_folders": sorted({p["missing"] for p in panes if p["missing"]}),
            "busy": [list(b) for b in busy_agents(session)] if session.get("running") else [],
            "already_migrated": (DATA / f"{session['name']}.json").exists(),
            "settings": read_settings(session_dir / "config.toml") or read_settings(Path.home() / ".config/herdr/config.toml")}


def pick(workspaces, only, agents):
    """Only what was chosen: "2" is workspace 2, "3.1" tab 1 of workspace 3 (1-based, plan order); None = everything.
    Without agents every pane gets a shell."""
    if only is not None:
        chosen = {}  # workspace number -> tab numbers, or None for all its tabs
        for item in filter(None, (s.strip() for s in only.split(","))):
            w, dot, t = item.partition(".")
            ok = w.isdigit() and 1 <= int(w) <= len(workspaces)
            ok = ok and (not dot or t.isdigit() and 1 <= int(t) <= len(workspaces[int(w) - 1]["tabs"]))
            if not ok:
                raise Failure(f"--only takes workspaces like 2 and tabs like 3.1, numbered as in the plan; got {item!r}.")
            if not t:
                chosen[int(w)] = None
            elif chosen.get(int(w), set()) is not None:
                chosen.setdefault(int(w), set()).add(int(t))
        if not chosen:
            raise Failure("--only needs at least one workspace or tab.")
        workspaces = [{**w, "tabs": [t for j, t in enumerate(w["tabs"], 1) if chosen[i] is None or j in chosen[i]]}
                      for i, w in enumerate(workspaces, 1) if i in chosen]
    if not agents:
        for pane in (p for w in workspaces for t in w["tabs"] for p in t["panes"].values()):
            pane["argv"] = None
    return workspaces


def run(args):
    session = find_session(args.session)
    me_inside = os.environ.get("HERDR_TUI_TO_DESKTOP_CHILD") == "inside" or inside(session)
    if me_inside and not args.detach:
        raise Failure("This runs inside the TUI session it would stop. Run it again with --detach.")
    if (DATA / f"{session['name']}.json").exists() and not args.again:
        raise Failure(f"Session {session['name']} was already migrated ({DATA / session['name']}.json). Use --again to repeat it.")
    pick(read_session(Path(session["session_dir"]) / "session.json"), args.only, True)  # a bad --only fails before the stop
    if session.get("running"):
        # Run from a TUI agent, it waits for that agent's own turn to end, so allow time for it.
        deadline = time.monotonic() + (max(args.wait, 30) if me_inside else args.wait) * 60
        while (busy := busy_agents(session)) and time.monotonic() < deadline:
            time.sleep(5)
        if busy:
            raise Failure("Busy in Herdr TUI; nothing was changed: " + ", ".join(f"{p} {a} {s}" for p, a, s in busy))
        if me_inside:
            time.sleep(3)  # Let the agent that started this finish writing its turn before its pane closes.
        # shortcut: an agent that starts working between this check and the stop is ended with the session.
        herdr("session", "stop", session["name"])
        for _ in range(40):
            if not find_session(session["name"]).get("running"):
                break
            time.sleep(0.25)
        else:
            raise Failure("The TUI session did not stop; nothing was created in the app.")
    session_dir = Path(session["session_dir"])
    workspaces = pick(read_session(session_dir / "session.json"), args.only, args.agents)
    backup = DATA / time.strftime("backup-%Y%m%d-%H%M%S")
    backup.mkdir(parents=True, exist_ok=True)
    shutil.copy2(session_dir / "session.json", backup / "session.json")
    app_home = DATA.parent.parent
    for name in ["settings.json", "keys.json"]:
        if (app_home / name).exists():
            shutil.copy2(app_home / name, backup / name)
    core = Core()
    try:
        spaces, agents = create(core, workspaces)
        failed = started(core, agents)
    finally:
        core.close()
    if args.only is None:  # after part of a session, the rest can still be moved later
        (DATA / f"{session['name']}.json").write_text(json.dumps({"spaces": [s["id"] for s in spaces], "backup": str(backup)}, indent=2))
    result = {"spaces": len(spaces), "terminals": sum(len(t["panes"]) for w in workspaces for t in w["tabs"]),
              "agents_resumed": len(agents) - len(failed), "agents_not_started": failed, "backup": str(backup)}
    if args.settings:
        settings = read_settings(session_dir / "config.toml") or read_settings(Path.home() / ".config/herdr/config.toml")
        result["settings"] = apply_settings(app_home, settings) if settings else "no config.toml found"
    return result


def show(result, as_json):
    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    for key, value in result.items():
        print(f"{key}: {json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ["plan", "run"]:
        command = commands.add_parser(name)
        command.add_argument("--session", help="Herdr TUI session name (default: the default session)")
        command.add_argument("--json", action="store_true")
    run_parser = commands.choices["run"]
    run_parser.add_argument("--settings", action="store_true", help="also bring theme, keys and worktree folder")
    run_parser.add_argument("--only", help="only these workspaces and tabs, numbered as in the plan: 1,3.2 is workspace 1 and tab 2 of workspace 3")
    run_parser.add_argument("--no-agents", dest="agents", action="store_false", help="open shells instead of resuming agents")
    run_parser.add_argument("--wait", type=float, default=0, help="minutes to wait for busy agents (default 0)")
    run_parser.add_argument("--detach", action="store_true", help="survive this terminal closing; log to the data folder")
    run_parser.add_argument("--again", action="store_true", help="migrate a session that was already migrated")
    args = parser.parse_args()
    if args.command == "run" and args.detach and not os.environ.get("HERDR_TUI_TO_DESKTOP_CHILD"):
        try:
            # Decided here: once detached, the child is no longer under the TUI pane.
            mine = "inside" if inside(find_session(args.session)) else "outside"
        except Failure as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        DATA.mkdir(parents=True, exist_ok=True)
        log = DATA / "run.log"
        subprocess.Popen([sys.executable, *sys.argv], stdin=subprocess.DEVNULL, stdout=log.open("a"), stderr=subprocess.STDOUT,
                         start_new_session=True, env={**os.environ, "HERDR_TUI_TO_DESKTOP_CHILD": mine})
        print(f"Running in the background; progress in {log}. Finish your turn: the migration waits until you are idle.")
        return 0
    try:
        show(plan(find_session(args.session)) if args.command == "plan" else run(args), args.json)
    except Failure as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
