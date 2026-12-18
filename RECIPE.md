# Move from classic Herdr

A small window for people coming from classic Herdr (the TUI). It shows what their classic session holds, then one **Move everything** button closes classic Herdr and opens every workspace, tab and split in the app, with each agent back on its same conversation.

![Move from classic Herdr](preview.png)

## What you see

A 560 × 400 dialog on the theme's `popover` background, 22px padding, 14px gaps:

1. Title, 20px semibold: "Move from classic Herdr", or "Everything is here" after a move.
2. A `surface` card, 9px corners, 14px padding. When there is more than one classic session, a row of session chips first (11.5px; the shown one on `selected`, the others on `raised` with `muted` text). Then 12.5px lines: workspaces and panes, and how many agents reopen; in `muted`, agent kinds that can't be resumed; in `blocked`, missing folders or programs; in `working`, how many agents are still busy.
3. When classic has a `config.toml`: a 16px checkbox (on by default, `accent`) "Also bring the <theme> theme and N shortcuts".
4. A `muted` note: classic Herdr closes, and running `herdr` brings it back.
5. Errors in a `blocked` card.
6. Bottom right, a `solid` button: **Move everything** (faded while it can't run), **Moving…**, then **Done**.

After a move the card lists spaces, panes and agents moved in `done`, each agent that didn't start in `blocked`, and how many shortcuts kept the app's own action.

## How it behaves

- Opening it reads the plan for the classic session you run in (else the default one). Clicking a chip reads that session instead.
- While any classic agent is working or waiting for the person, the button stays faded and the plan is read again every 5 seconds; it enables itself once they are idle. Nothing interrupts an agent.
- Move runs the whole migration; it takes a few seconds. A session moved before can't be moved again from here.
- `herdr-tui-to-desktop.move` presses the button and `herdr-tui-to-desktop.session:<name>` picks a session, for key bindings and `herdr-app do`.
- The palette lists it as "Move from classic Herdr".

## Built from

- `mods/herdr-tui-to-desktop/mod.json`: `place: "none"`, overlay 560 × 400, one palette entry (`mod.open`).
- `main.js`: a `View` from `gpui-kit` with `h_flex`/`v_flex` from `gpui-base`; uses `exec`, `appHome`, `theme`, `props`, `closeOverlay` and `nextCommand` from `herdr`. It finds Python 3.11+ (`python3`, `python3.14`…`python3.11`, Homebrew's) and runs `migrate.py plan --json` and `migrate.py run [--session S] [--settings] --json` from its own folder, with a 2-minute exec timeout.
- `migrate.py` (standard library only) does the work:
  - Reads the classic `session.json` (`<session dir>/session.json`, from `herdr session list --json`): workspaces, tabs, split trees (`Split {direction, ratio, first, second}` / `Pane n`) and each pane's `cwd` and `agent_session`.
  - Resume commands: `claude --resume <id>`, `codex resume <id>`, `grok --resume=<id>`, `omp --resume=<session file>`. Other agents get a shell.
  - Stops classic with `herdr session stop <name>` once `herdr agent list` shows every agent idle or done.
  - Starts each pane with herdr-core `terminal.run {cwd, keep, no_parent, no_notify, argv?}` over `hc connect`; agents run through the login shell (`$SHELL -lic '"$@"; exec "$0" -li' $SHELL <argv>`) so the pane keeps a shell after the agent exits.
  - Writes the spaces into the `herdr-app` document (`doc.get`, then `doc.set` with its version): Horizontal splits are `row`s, Vertical ones `column`s, ratios become `size.weight`s.
  - Only then labels each terminal `herdr.space` / `herdr.tab` with `terminal.label`.
  - With `--settings`: classic built-in themes become `themes/<name>.json`, `[keys]` (classic defaults plus the person's changes) become `keys.json` global bindings with `prefix+x` as the two-key sequence `ctrl-b x`, and `worktrees.directory` carries over. Existing app choices win.
- It runs `herdr`, `hc` and Python, and reads files outside its folder: the classic session and config, and the app's settings, keys and themes. No network.

## Watch out

- Label terminals after the layout lists them. The app adopts a `herdr.space`-labelled terminal it doesn't know as an extra split, so labelling at `terminal.run` gives each pane a ghost twin.
- A resume that fails (a conversation never saved) shows the agent for a moment and then exits. Check that it is still running a few seconds later before calling it started.
- `HERDR_*` variables leak into everything started from a classic pane, the app included. Deciding "am I inside classic?" from them stops the wrong thing; check whether the process descends from the pane's shell.
- An agent that runs the migration from inside classic Herdr must detach (`run --detach`) and end its turn: stopping classic ends its pane. The detached run waits for that agent to be idle too.
- `SHELL` can be unset when classic was started by a service; use the account's shell.
- Classic themes only color panels, so terminal ANSI colors are derived from the same palette, not copied.
- Classic actions with no app command (worktree new/open/remove, detach, reload, notifications, scrollback editing, pane cycling, resize mode) and custom `[[keys.command]]` bindings are reported, not converted.

## Done when

- `herdr-app check mods/herdr-tui-to-desktop` passes and the dialog renders the plan for a real classic session.
- With an isolated classic session holding a three-pane nested split and an idle agent, Move everything leaves classic stopped and shows the same layout and proportions in the app, the agent on its earlier conversation, and no extra splits.
- While an agent is working in classic, the button stays faded and nothing is stopped.
- `python3 -m unittest discover -s tests` passes.
