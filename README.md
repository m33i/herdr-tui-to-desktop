# Herdr TUI → Herdr desktop

Move everything from classic Herdr (the terminal app) into the new Herdr desktop app: workspaces, tabs, splits, and every agent back on its same conversation.

![The mod window: what will move, and one Move everything button](preview.png)

## Use it

Paste this into your agent:

```text
Move my Herdr TUI into the Herdr app using github.com/m33i/herdr-tui-to-desktop
```

It shows you what will move and asks once. Then classic Herdr closes and everything opens in the app.

Prefer a button? Paste this into an agent running in the Herdr app instead:

```text
Read ~/.config/herdr-app/AGENTS.md, then add and open this mod: github.com/m33i/herdr-tui-to-desktop
```

It opens a window with what will move and one **Move everything** button. Later, find it in the command palette as *Move from classic Herdr*.

## What moves

| Classic Herdr | Herdr app |
| --- | --- |
| Workspaces, tabs and their names | Spaces and tabs |
| Splits, nested, with their proportions | The same layout |
| Claude, Codex, Grok and omp agents | The same agent in the same pane, on the same conversation |
| Other panes | A shell in the same folder |
| Theme, shortcuts (prefix keys too), worktree folder | The same, if you say yes; what you already set in the app wins |

Busy agents are never interrupted: the move waits until they are idle. Plugins, SSH machines and scrollback don't move. If anything goes wrong, open `herdr` and your classic session is exactly as it was.

## How it works

[`migrate.py`](mods/herdr-tui-to-desktop/migrate.py) (Python 3.11+, standard library) reads the classic `session.json`, stops classic Herdr, starts each pane in herdr-core with its agent's resume command, and writes the spaces into the app's layout document. [`SKILL.md`](SKILL.md) tells your agent how to run it, and [`RECIPE.md`](RECIPE.md) is the brief to rebuild the mod from scratch.

Tests: `python3 -m unittest discover -s tests`. Tested on Linux with Herdr app 0.1.21, herdr-core 0.1.23 and classic Herdr 0.9.5, with omp and Claude Code. Not tested yet: macOS, Codex, Grok.

MIT licensed. A community tool, not part of Herdr.
