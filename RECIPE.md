# Herdr TUI to Desktop

A window for people coming from Herdr TUI. It shows what their TUI session holds, lets them pick the workspaces, tabs, agents and keybinds to bring, then closes Herdr TUI and opens it all in the app, each agent back on its same conversation.

![Herdr TUI to Desktop](preview.png)

## What you see

A 640 × 640 dialog on the theme's `popover` background, 22px padding, 12px gaps:

1. Title, 20px semibold: "Move from Herdr TUI", or "Everything is here" after a move. When there is more than one TUI session, on the right a `dim` "TUI session" label and a segmented picker (the shown session on `raised`, the others `muted` on `surface`).
2. A `muted` line: "Pick what comes over. Herdr TUI closes; run herdr to get it back."
3. A `surface` card, 10px corners, of workspaces:
   - Header row: a check for all of them, "Workspaces", `dim` "N of M", and on the right "Keep spaces, tabs and splits".
   - One row per workspace: check, a ▸/▾ fold, name, `dim` "N tabs · N panes" (or "1 of 2 tabs" when only some tabs are picked), and on the right its agents.
   - Unfolded, one row per tab: check, tab name (or "Tab N"), `dim` "N panes", and on the right each pane: agents and shells.
   - Checks are 16px, `accent` when on; a workspace or the header with only some picked shows "–". The list scrolls past 280px.
4. An "Agents" row (bordered, 10px corners): check, the picked agents as icon + name (`claude ×4`), and on the right "Keep conversations", or "Open shells instead" when off.
5. When Herdr TUI has a `config.toml`, a "Theme and shortcuts" row the same way: "<theme> theme · N shortcuts", and "Keep look and keybinds", or "Use the app's" when off.
6. Notes under them: agent kinds that can't be resumed (`muted`); missing folders or programs (`blocked`); busy agents (`working`); a session already moved (`blocked`). Errors in a `blocked` card.
7. Bottom: on the left a `muted` summary that follows the checks ("5 spaces · 11 panes · 8 agents", "no agents", or "Nothing selected"); on the right a `solid` button: **Move everything**, or **Move selected** once anything is unchecked (faded while it can't run), **Moving…**, then **Done**.

Agent icons are Herdr's own `icons/<agent>.svg`: full-colour ones with `image()`, the ones drawn with `currentColor` (grok, opencode, cursor, copilot, goose, hermes, shell) with `svg()` in the text colour.

After a move the card lists spaces, panes and agents moved in `done`, each agent that didn't start in `blocked`, and how many shortcuts kept the app's own action.

## How it behaves

- Opening it reads the plan for the TUI session you run in (else the default one), everything checked and folded. Picking another session reads that one and resets the checks.
- While any TUI agent is working or waiting for the person, the button stays faded and the plan is read again every 5 seconds; it enables itself once they are idle. Nothing interrupts an agent.
- Move runs the migration with what is checked; it takes a few seconds. A session moved whole can't be moved again from here; after a partial move the rest can still be moved.
- `herdr-tui-to-desktop.move` presses the button and `herdr-tui-to-desktop.session:<name>` picks a session, for key bindings and `herdr-app do`.
- The palette lists it as "Move from Herdr TUI".

## Built from

- `mods/herdr-tui-to-desktop/mod.json`: `place: "none"`, overlay 640 × 640, one palette entry (`mod.open`).
- `main.js`: a `View` from `gpui-kit` (`div`, `image`, `svg`) with `h_flex`/`v_flex` from `gpui-base`; uses `exec`, `appHome`, `theme`, `props`, `closeOverlay` and `nextCommand` from `herdr`. It finds Python 3.11+ (`python3`, `python3.14`…`python3.11`, Homebrew's) and runs `migrate.py plan --json` and `migrate.py run [--session S] [--only 1,3.2] [--no-agents] [--settings] --json` from its own folder, with a 2-minute exec timeout. `--only` is sent only when something is unchecked: a whole workspace as its number, single tabs as `workspace.tab`, both 1-based in plan order.
- `migrate.py` (standard library only) does the work:
  - Reads the TUI `session.json` (`<session dir>/session.json`, from `herdr session list --json`): workspaces, tabs, split trees (`Split {direction, ratio, first, second}` / `Pane n`) and each pane's `cwd` and `agent_session`. The plan lists each workspace's tabs with their pane count and agents.
  - `--only` keeps the chosen workspaces and tabs and is checked before Herdr TUI is stopped; `--no-agents` gives every pane a shell.
  - Resume commands: `claude --resume <id>`, `codex resume <id>`, `grok --resume=<id>`, `omp --resume=<session file>`. Other agents get a shell.
  - Stops Herdr TUI with `herdr session stop <name>` once `herdr agent list` shows every agent idle or done.
  - Starts each pane with herdr-core `terminal.run {cwd, keep, no_parent, no_notify, argv?}` over `hc connect`; agents run through the login shell (`$SHELL -lic '"$@"; exec "$0" -li' $SHELL <argv>`) so the pane keeps a shell after the agent exits.
  - Writes the spaces into the `herdr-app` document (`doc.get`, then `doc.set` with its version): Horizontal splits are `row`s, Vertical ones `column`s, ratios become `size.weight`s.
  - Only then labels each terminal `herdr.space` / `herdr.tab` with `terminal.label`.
  - With `--settings`: TUI built-in themes become `themes/<name>.json`, `[keys]` (TUI defaults plus the person's changes) become `keys.json` global bindings with `prefix+x` as the two-key sequence `ctrl-b x`, and `worktrees.directory` carries over. Existing app choices win.
- It runs `herdr`, `hc` and Python, and reads files outside its folder: the TUI session and config, and the app's settings, keys and themes. No network.

## Watch out

- Label terminals after the layout lists them. The app adopts a `herdr.space`-labelled terminal it doesn't know as an extra split, so labelling at `terminal.run` gives each pane a ghost twin.
- A resume that fails (a conversation never saved) shows the agent for a moment and then exits. Check that it is still running a few seconds later before calling it started.
- `HERDR_*` variables leak into everything started from a TUI pane, the app included. Deciding "am I inside Herdr TUI?" from them stops the wrong thing; check whether the process descends from the pane's shell.
- An agent that runs the migration from inside Herdr TUI must detach (`run --detach`) and end its turn: stopping Herdr TUI ends its pane. The detached run waits for that agent to be idle too.
- `SHELL` can be unset when Herdr TUI was started by a service; use the account's shell.
- TUI themes only color panels, so terminal ANSI colors are derived from the same palette, not copied.
- TUI actions with no app command (worktree new/open/remove, detach, reload, notifications, scrollback editing, pane cycling, resize mode) and custom `[[keys.command]]` bindings are reported, not converted.

## Done when

- `herdr-app check mods/herdr-tui-to-desktop` passes and the dialog renders the plan for a real TUI session, with agent icons in each tab.
- With an isolated TUI session holding a three-pane nested split and an idle agent, Move everything leaves Herdr TUI stopped and shows the same layout and proportions in the app, the agent on its earlier conversation, and no extra splits.
- Unchecking one tab of a workspace and a whole other workspace moves only the rest, and the summary matches what appears in the app.
- While an agent is working in Herdr TUI, the button stays faded and nothing is stopped.
- `python3 -m unittest discover -s tests` passes.
