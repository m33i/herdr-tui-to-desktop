---
name: herdr-tui-to-desktop
description: Move a person's classic Herdr (TUI) session into the Herdr desktop app - workspaces, tabs, splits, each agent on its same conversation, and optionally theme and shortcuts. Use when someone asks to migrate, move or switch from Herdr TUI / classic herdr to the Herdr app.
---

# Move classic Herdr into the Herdr app

The person should not have to type commands. You run everything and talk to them in plain words.

## 1. Get the script

```sh
curl -fsSL https://raw.githubusercontent.com/m33i/herdr-tui-to-desktop/main/mods/herdr-tui-to-desktop/migrate.py -o /tmp/herdr-migrate.py
```

It needs Python 3.11+, `herdr` (classic) and `hc` (herdr-core) on PATH. If `hc` or `herdr-app` is missing, ask the person to install the app from https://herdr.dev/download and open it once, then continue.

## 2. Show what will move

```sh
python3 /tmp/herdr-migrate.py plan --json
```

Tell the person, in one short message:

- how many workspaces, tabs and panes move, and that splits keep their proportions;
- how many agents reopen on their same conversation (`agents_resumed`), and which kinds can't be resumed (`agents_without_resume`) - those panes get a shell in their folder;
- anything to know first: `missing_folders` (those panes open in the home folder), `missing_programs`, `already_migrated`;
- agents still busy (`busy`). If you run inside classic Herdr, your own pane is in that list; that is expected.
- the theme and shortcut count from `settings`; shortcuts the app already uses keep the app's action.

Then ask one question: move everything now, and bring the theme and shortcuts too?

## 3. Move

If you run inside classic Herdr (`HERDR_PANE_ID` is set and you are in a classic pane):

```sh
python3 /tmp/herdr-migrate.py run --detach --settings
```

It waits until every agent, you included, is idle, then closes classic Herdr. **End your turn right away** with: "When I finish this message, classic Herdr closes and everything reopens in the Herdr app, me included. Continue there."

Otherwise:

```sh
python3 /tmp/herdr-migrate.py run --settings --wait 30 --json
```

Leave out `--settings` if the person said no to theme and shortcuts. Report the result in a sentence or two: spaces created, agents reopened, anything in `agents_not_started` (usually a shell profile that takes over new shells), the settings that were kept, and actions with no app equivalent (`not_converted`).

## Rules

- Never interrupt a busy agent to speed things up. The script refuses while any agent is busy.
- If something fails, nothing in classic Herdr is lost: running `herdr` brings the session back. The backup folder is in the result.
- `run` refuses a session that was already migrated; pass `--again` only if the person asks to repeat it.
