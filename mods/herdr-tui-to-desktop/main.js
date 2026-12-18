// One window, one button: what classic Herdr has, then "Move everything".
// All the work is in migrate.py; this only shows its plan and runs it.
import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { appHome, theme, exec, closeOverlay, props, nextCommand } from "herdr";

const PYTHONS = ["python3", "python3.14", "python3.13", "python3.12", "python3.11", "/opt/homebrew/bin/python3"];
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

export default class MoveFromClassic extends View {
  init(_props, cx) {
    this.plan = null;
    this.result = null;
    this.error = "";
    this.busy = false;
    this.settings = true;
    this.session = null;  // the default session until the person picks another
    this.load(cx);
    // While agents are still busy in classic Herdr, check again until they are done.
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

  ready() {
    return Boolean(this.plan && !this.plan.busy.length && !this.plan.already_migrated && !this.busy && !this.result);
  }

  sessionArgs() {
    return this.session ? ["--session", this.session] : [];
  }

  pick(name, cx) {
    this.session = name;
    this.plan = null;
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
    this.busy = true;
    this.error = "";
    cx.notify();
    cx.spawn(async cx => {
      try { this.result = await this.call(["run", ...this.sessionArgs(), ...(this.settings && this.plan.settings ? ["--settings"] : [])]); }
      catch (error) { this.error = String(error.message ?? error); }
      this.busy = false;
      cx.notify();
    });
  }

  line(text, color) {
    return div().text_size(12.5).text_color(color ?? theme().muted).child(text);
  }

  summary() {
    const t = theme(), p = this.plan;
    const panes = p.workspaces.reduce((n, w) => n + w.panes, 0);
    const lines = [
      this.line(`${plural(p.workspaces.length, "workspace")} and ${plural(panes, "pane")}, splits included.`, t.foreground),
      this.line(`${plural(p.agents_resumed, "agent")} ${p.agents_resumed === 1 ? "reopens" : "reopen"} on the same conversation.`, t.foreground),
    ];
    if (p.agents_without_resume.length) lines.push(this.line(`${p.agents_without_resume.join(", ")} can't be resumed; those panes get a shell.`));
    if (p.missing_folders.length) lines.push(this.line(`Missing folders get your home folder: ${p.missing_folders.join(", ")}`, t.blocked));
    if (p.missing_programs.length) lines.push(this.line(`Not installed: ${p.missing_programs.join(", ")}`, t.blocked));
    if (p.busy.length) lines.push(this.line(`Waiting for ${plural(p.busy.length, "busy agent")} to finish in classic Herdr…`, t.working));
    return v_flex().gap(7).p(14).rounded(9).bg(t.surface)
      .when(p.sessions.length > 1, el => el.child(h_flex().gap(6).mb(4).children(p.sessions.map(name =>
        div().id(`session-${name}`).px(9).py(4).rounded(6).text_size(11.5).cursor_pointer()
          .bg(name === p.session ? t.selected : t.raised).text_color(name === p.session ? t.foreground : t.muted)
          .on_click((_e, cx) => this.pick(name, cx)).child(name)))))
      .children(lines);
  }

  render() {
    const t = theme(), p = this.plan, r = this.result;
    const ready = this.ready();
    const button = (label, enabled, onClick) => h_flex().id(label).h(34).px(14).items_center().justify_center().rounded(8)
      .bg(t.solid).text_color(t.solid_foreground).text_size(12.5).font_medium().opacity(enabled ? 1 : 0.45)
      .when(enabled, el => el.cursor_pointer().hover(s => s.opacity(0.85)).on_click(onClick)).child(label);
    const close = () => props()?.overlay && closeOverlay(props().overlay);
    return v_flex().size_full().p(22).gap(14).bg(t.popover).text_color(t.foreground)
      .child(div().text_size(20).font_semibold().child(r ? "Everything is here" : "Move from classic Herdr"))
      .when(!p && !this.error, el => el.child(this.line("Reading your classic session…")))
      .when(Boolean(p && !r), el => el
        .child(this.summary())
        .when(Boolean(p.settings), el => el.child(h_flex().id("settings").gap(9).items_center().cursor_pointer()
          .on_click((_e, cx) => { this.settings = !this.settings; cx.notify(); })
          .child(div().size(16).rounded(4).border_1().border_color(t.accent).bg(this.settings ? t.accent : t.background)
            .text_color(t.accent_foreground).text_size(11).flex().items_center().justify_center().child(this.settings ? "✓" : ""))
          .child(this.line(`Also bring the ${p.settings.theme ?? "classic"} theme and ${plural(Object.keys(p.settings.keys).length, "shortcut")}`, t.foreground))))
        .child(this.line(p.already_migrated ? "This session was already moved." :
          "Classic Herdr closes, then everything opens here. Your classic session stays saved: run herdr to get it back.")))
      .when(Boolean(r), el => el.child(v_flex().gap(7).p(14).rounded(9).bg(t.surface)
        .child(this.line(`${plural(r.spaces, "space")}, ${plural(r.terminals, "pane")} and ${plural(r.agents_resumed, "agent")} moved.`, t.done))
        .children(r.agents_not_started.map(a => this.line(`Didn't start: ${a}`, t.blocked)))
        .when(Boolean(r.settings?.keys_already_used?.length), el => el.child(this.line(`${plural(r.settings.keys_already_used.length, "shortcut")} already used here kept the app's action.`)))))
      .when(Boolean(this.error), el => el.child(div().p(11).rounded(8).bg(`${t.blocked}18`).text_size(12).text_color(t.blocked).child(this.error)))
      .child(div().flex_1())
      .child(h_flex().justify_end().gap(8)
        .child(r ? button("Done", true, close) : button(this.busy ? "Moving…" : "Move everything", ready, (_e, cx) => this.move(cx))));
  }
}
