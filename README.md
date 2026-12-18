# Herdr TUI to Desktop

Move your Herdr TUI session into the Herdr desktop app: workspaces, tabs, splits, and every agent back on its same conversation.

![Herdr TUI to Desktop](preview.png)

## use it

Paste this into your agent:

```text
Move my Herdr TUI into the Herdr app using github.com/m33i/herdr-tui-to-desktop
```

It shows you what will move and asks once. Then Herdr TUI closes and everything opens in the app.

Prefer to pick what comes over? Paste this into an agent running in the Herdr app:

```text
Read ~/.config/herdr-app/AGENTS.md, then add and open this mod: github.com/m33i/herdr-tui-to-desktop
```

A window opens where you choose the workspaces, tabs, agents and keybinds to bring. Open it again later from the command palette: *Move from Herdr TUI*.

## what moves

| Herdr TUI | Herdr app |
| --- | --- |
| Workspaces and tabs | Spaces and tabs, same names |
| Splits | The same layout and proportions |
| Claude, Codex, Grok and Pi (omp) agents | The same agent, on the same conversation |
| Other panes | A shell in the same folder |
| Theme and keybinds | The same, if you want them |

Busy agents are never interrupted: the move waits until they're idle. If anything goes wrong, run `herdr` and your TUI session is as it was.

## contributing

Issues and pull requests are welcome. The work is in [`migrate.py`](mods/herdr-tui-to-desktop/migrate.py) (Python 3.11+, standard library only) and the window in [`main.js`](mods/herdr-tui-to-desktop/main.js). Run the tests with:

```sh
python3 -m unittest discover -s tests
```

## license

[MIT](LICENSE). A community tool, not part of Herdr.
