// One window: what Herdr TUI has, what to bring, then "Move".
// All the work is in migrate.py; this only shows its plan and runs it.
import { View, div, image, svg } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { appHome, theme, exec, closeOverlay, props, nextCommand } from "herdr";

// shortcut: Herdr's icons drawn with currentColor (the rest are full colour); update when Herdr adds agents.
const MONO = new Set(["shell", "agent", "grok", "opencode", "cursor", "copilot", "goose", "hermes"]);

const PYTHONS = ["python3", "python3.14", "python3.13", "python3.12", "python3.11", "/opt/homebrew/bin/python3"];
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const tally = names => Object.entries(names.reduce((c, a) => ({ ...c, [a]: (c[a] ?? 0) + 1 }), {}));

export default class MoveFromTui extends View {
  init(_props, cx) {
    this.plan = null;
    this.result = null;
    this.error = "";
    this.busy = false;
    this.session = null;  // the default session until the person picks another
    this.reset();
    this.load(cx);
    // While agents are still busy in Herdr TUI, check again until they are done.
    cx.timer.every(5000, cx => { if (this.plan?.busy?.length && !this.busy && !this.result) this.load(cx); });
    // `herdr-tui-to-desktop.move` presses the button; `herdr-tui-to-desktop.session:<name>` picks a session.
    cx.spawn(async cx => {
      for (;;) {
        const command = await nextCommand();
        if (command === "move" && this.ready()) this.move(cx);
        if (command.startsWith("session:")) this.pick(command.slice(8), cx);
      }
    });
  }

  reset() {
    this.skipped = new Set();  // "workspace.tab" indexes left in Herdr TUI
    this.open = new Set();     // workspace indexes unfolded to show their tabs
    this.agents = true;
    this.settings = true;
  }

  tabOn(i, j) {
    return !this.skipped.has(`${i}.${j}`);
  }

  // The workspaces that move, each with the indexes of its tabs that move.
  chosen() {
    return this.plan.workspaces.map((w, i) => ({ w, i, tabs: w.tabs.map((_, j) => j).filter(j => this.tabOn(i, j)) }))
      .filter(c => c.tabs.length);
  }

  setWorkspace(i, on) {
    this.plan.workspaces[i].tabs.forEach((_, j) => on ? this.skipped.delete(`${i}.${j}`) : this.skipped.add(`${i}.${j}`));
  }

  ready() {
    return Boolean(this.plan && !this.plan.busy.length && !this.plan.already_migrated && !this.busy && !this.result && this.chosen().length);
  }

  sessionArgs() {
    return this.session ? ["--session", this.session] : [];
  }

  pick(name, cx) {
    this.session = name;
    this.plan = null;
    this.reset();
    this.load(cx);
    cx.notify();
  }

  async python() {
    for (const name of PYTHONS) {
      try {
        const probe = await exec(name, ["-c", "import sys; print(sys.version_info >= (3, 11))"]);
        if (probe.stdout.trim() === "True") return name;
      } catch { /* not installed under this name */ }
    }
    throw new Error("Install Python 3.11 or newer, then open this again.");
  }

  async call(args) {
    const python = this.pythonName ??= await this.python();
    const out = await exec(python, [`${appHome()}/mods/herdr-tui-to-desktop/migrate.py`, ...args, "--json"], { timeout: 120000 });
    if (out.code !== 0) throw new Error((out.stderr || out.stdout).replace(/^error: /, "").trim());
    return JSON.parse(out.stdout);
  }

  load(cx) {
    cx.spawn(async cx => {
      try { this.plan = await this.call(["plan", ...this.sessionArgs()]); this.error = ""; }
      catch (error) { this.error = String(error.message ?? error); }
      cx.notify();
    });
  }

  move(cx) {
    const p = this.plan;
    const only = this.chosen().flatMap(({ w, i, tabs }) => tabs.length === w.tabs.length ? [`${i + 1}`] : tabs.map(j => `${i + 1}.${j + 1}`));
    const args = ["run", ...this.sessionArgs(),
      ...(this.skipped.size ? ["--only", only.join(",")] : []),
      ...(this.agents ? [] : ["--no-agents"]),
      ...(this.settings && p.settings ? ["--settings"] : [])];
    this.busy = true;
    this.error = "";
    cx.notify();
    cx.spawn(async cx => {
      try { this.result = await this.call(args); }
      catch (error) { this.error = String(error.message ?? error); }
      this.busy = false;
      cx.notify();
    });
  }

  line(text, color, size) {
    return div().text_size(size ?? 12.5).text_color(color ?? theme().muted).child(text);
  }

  check(id, on, onClick, partly) {
    const t = theme(), filled = on || partly;
    return div().id(id).size(16).flex_shrink_0().rounded(4).border_1().border_color(filled ? t.accent : t.border).bg(filled ? t.accent : t.background)
      .text_color(t.accent_foreground).text_size(11).flex().items_center().justify_center().cursor_pointer()
      .on_click((_e, cx) => { onClick(); cx.notify(); }).child(on ? "✓" : partly ? "–" : "");
  }

  icons(names) {
    const t = theme();
    return h_flex().gap(10).children(tally(names).map(([name, n]) => h_flex().gap(5).items_center()
      .child(MONO.has(name) ? svg(`icons/${name}.svg`).size(14).text_color(name === "shell" ? t.muted : t.foreground) : image(`icons/${name}.svg`).size(14))
      .child(div().text_size(11.5).text_color(t.muted).child(n > 1 ? `${name} ×${n}` : name))));
  }

  option(id, on, toggle, title, detail, outcome) {
    const t = theme();
    return h_flex().gap(12).items_center().px(12).py(10).rounded(10).border_1().border_color(t.border)
      .child(this.check(id, on, toggle))
      .child(v_flex().flex_1().gap(3).child(this.line(title, on ? t.foreground : t.muted, 13)).child(detail))
      .child(this.line(outcome, on ? t.foreground : t.dim, 12));
  }

  workspaces() {
    const t = theme(), p = this.plan, all = !this.skipped.size, chosen = this.chosen();
    const rows = p.workspaces.map((w, i) => {
      const on = w.tabs.filter((_, j) => this.tabOn(i, j)).length, open = this.open.has(i);
      return v_flex().border_t_1().border_color(t.border)
        .child(h_flex().gap(10).items_center().px(12).py(8)
          .child(this.check(`w-${i}`, on === w.tabs.length, () => this.setWorkspace(i, on !== w.tabs.length), on > 0))
          .child(h_flex().id(`fold-${i}`).flex_1().gap(8).items_center().cursor_pointer()
            .on_click((_e, cx) => { open ? this.open.delete(i) : this.open.add(i); cx.notify(); })
            .child(div().w(10).text_size(10).text_color(t.dim).child(open ? "▾" : "▸"))
            .child(this.line(w.name, on ? t.foreground : t.muted, 13))
            .child(this.line(on && on < w.tabs.length ? `${on} of ${plural(w.tabs.length, "tab")}` :
              `${plural(w.tabs.length, "tab")} · ${plural(w.panes, "pane")}`, t.dim, 11.5))
            .child(div().flex_1())
            .when(!open, el => el.child(this.icons(w.agents)))))
        .when(open, el => el.children(w.tabs.map((tab, j) => h_flex().gap(10).items_center().pl(38).pr(12).pb(7)
          .child(this.check(`t-${i}-${j}`, this.tabOn(i, j), () => this.tabOn(i, j) ? this.skipped.add(`${i}.${j}`) : this.skipped.delete(`${i}.${j}`)))
          .child(this.line(tab.name || `Tab ${j + 1}`, this.tabOn(i, j) ? t.foreground : t.muted, 12))
          .child(this.line(plural(tab.panes, "pane"), t.dim, 11.5))
          .child(div().flex_1())
          .child(this.icons([...tab.agents, ...Array(tab.panes - tab.agents.length).fill("shell")])))));
    });
    return v_flex().rounded(10).bg(t.surface)
      .child(h_flex().gap(10).items_center().px(12).py(9)
        .child(this.check("all", all, () => p.workspaces.forEach((_, i) => this.setWorkspace(i, !all)), chosen.length > 0))
        .child(this.line("Workspaces", t.foreground, 13))
        .child(this.line(`${chosen.length} of ${p.workspaces.length}`, t.dim, 12))
        .child(div().flex_1())
        .child(this.line("Keep spaces, tabs and splits", t.foreground, 12)))
      .child(v_flex().id("workspaces").max_h(280).overflow_y_scroll().children(rows));
  }

  plan_view() {
    const t = theme(), p = this.plan;
    const agents = this.chosen().flatMap(({ w, tabs }) => tabs.flatMap(j => w.tabs[j].agents));
    const notes = [];
    if (p.agents_without_resume.length) notes.push(this.line(`${p.agents_without_resume.join(", ")} can't be resumed; those panes get a shell.`));
    if (p.missing_folders.length) notes.push(this.line(`Missing folders get your home folder: ${p.missing_folders.join(", ")}`, t.blocked));
    if (p.missing_programs.length) notes.push(this.line(`Not installed: ${p.missing_programs.join(", ")}`, t.blocked));
    if (p.busy.length) notes.push(this.line(`Waiting for ${plural(p.busy.length, "busy agent")} to finish in Herdr TUI…`, t.working));
    if (p.already_migrated) notes.push(this.line("This session was already moved.", t.blocked));
    return v_flex().gap(10)
      .child(this.workspaces())
      .child(this.option("agents", this.agents, () => { this.agents = !this.agents; }, "Agents",
        agents.length ? this.icons(agents) : this.line("None in these workspaces", t.dim, 12),
        this.agents ? "Keep conversations" : "Open shells instead"))
      .when(Boolean(p.settings), el => el.child(this.option("settings", this.settings, () => { this.settings = !this.settings; },
        "Theme and shortcuts", this.line(`${p.settings.theme ?? "TUI"} theme · ${plural(Object.keys(p.settings.keys).length, "shortcut")}`, t.muted, 12),
        this.settings ? "Keep look and keybinds" : "Use the app's")))
      .children(notes);
  }

  render() {
    const t = theme(), p = this.plan, r = this.result;
    const ready = this.ready();
    const chosen = p ? this.chosen() : [], tabs = chosen.flatMap(({ w, tabs }) => tabs.map(j => w.tabs[j]));
    const agents = this.agents ? tabs.reduce((n, tab) => n + tab.agents.length, 0) : 0;
    const summary = !p || r ? "" : !chosen.length ? "Nothing selected" :
      `${plural(chosen.length, "space")} · ${plural(tabs.reduce((n, tab) => n + tab.panes, 0), "pane")} · ${agents ? plural(agents, "agent") : "no agents"}`;
    const label = this.busy ? "Moving…" : !p || !this.skipped.size ? "Move everything" : "Move selected";
    const button = (text, enabled, onClick) => h_flex().id("go").h(34).px(16).items_center().justify_center().rounded(8)
      .bg(t.solid).text_color(t.solid_foreground).text_size(12.5).font_medium().opacity(enabled ? 1 : 0.45)
      .when(enabled, el => el.cursor_pointer().hover(s => s.opacity(0.85)).on_click(onClick)).child(text);
    const close = () => props()?.overlay && closeOverlay(props().overlay);
    return v_flex().size_full().p(22).gap(12).bg(t.popover).text_color(t.foreground)
      .child(h_flex().justify_between().items_center()
        .child(div().text_size(20).font_semibold().child(r ? "Everything is here" : "Move from Herdr TUI"))
        .when(Boolean(p && p.sessions.length > 1 && !r), el => el.child(h_flex().gap(8).items_center()
          .child(this.line("TUI session", t.dim, 11.5))
          .child(h_flex().p(3).gap(2).rounded(8).bg(t.surface)
            .children(p.sessions.map(name => div().id(`session-${name}`).px(10).py(4).rounded(6).text_size(11.5).cursor_pointer()
              .bg(name === p.session ? t.raised : t.surface).text_color(name === p.session ? t.foreground : t.muted)
              .on_click((_e, cx) => this.pick(name, cx)).child(name)))))))
      .when(!r, el => el.child(this.line("Pick what comes over. Herdr TUI closes; run herdr to get it back.")))
      .when(!p && !this.error, el => el.child(this.line("Reading your TUI session…")))
      .when(Boolean(p && !r), el => el.child(this.plan_view()))
      .when(Boolean(r), el => el.child(v_flex().gap(7).p(14).rounded(9).bg(t.surface)
        .child(this.line(`${plural(r.spaces, "space")}, ${plural(r.terminals, "pane")} and ${plural(r.agents_resumed, "agent")} moved.`, t.done))
        .children(r.agents_not_started.map(a => this.line(`Didn't start: ${a}`, t.blocked)))
        .when(Boolean(r.settings?.keys_already_used?.length), el => el.child(this.line(`${plural(r.settings.keys_already_used.length, "shortcut")} already used here kept the app's action.`)))))
      .when(Boolean(this.error), el => el.child(div().p(11).rounded(8).bg(`${t.blocked}18`).text_size(12).text_color(t.blocked).child(this.error)))
      .child(div().flex_1())
      .child(h_flex().justify_between().items_center().gap(12)
        .child(this.line(summary, t.muted, 12))
        .child(r ? button("Done", true, close) : button(label, ready, (_e, cx) => this.move(cx))));
  }
}
