import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mods/herdr-tui-to-desktop"))
import migrate as m  # noqa: E402


class FakeCore:
    """herdr-core: terminals, the layout document and the order of calls."""

    def __init__(self):
        self.calls, self.terminals, self.document, self.version = [], {}, {"spaces": [{"id": "mine", "tabs": []}]}, 1

    def __call__(self, method, **params):
        self.calls.append(method)
        if method == "terminal.run":
            address = f"t{len(self.terminals) + 1}"
            argv = params.get("argv") or ["bash"]
            self.terminals[address] = {"foreground": {"argv": argv[4:] or argv}, "labels": {}, "params": params}
            return {"address": address}
        if method == "terminal.label":
            self.terminals[params["terminal"]]["labels"].update(params["labels"])
            return {}
        if method == "terminal.get":
            return self.terminals[params["terminal"]]
        if method == "doc.get":
            return {"version": self.version, "value": json.loads(json.dumps(self.document))}
        if method == "doc.set":
            assert params["version"] == self.version
            self.document, self.version = params["value"], self.version + 1
            return {}
        raise AssertionError(method)


class MigrateTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.omp_file = self.temp / "omp-session.jsonl"
        self.omp_file.write_text("{}\n")
        tree = {"Split": {"direction": "Horizontal", "ratio": 0.6, "first": {"Pane": 1},
                          "second": {"Split": {"direction": "Vertical", "ratio": 0.4, "first": {"Pane": 2}, "second": {"Pane": 3}}}}}
        session = {"workspaces": [{"custom_name": "api", "identity_cwd": "/src", "tabs": [{"custom_name": "build", "layout": tree, "panes": {
            "1": {"cwd": "/src", "agent_session": {"agent": "omp", "kind": "path", "value": str(self.omp_file)}},
            "2": {"cwd": "/src/a", "agent_session": {"agent": "claude", "kind": "id", "value": "abc"}},
            "3": {"cwd": "/src/b", "agent_session": {"agent": "aider", "kind": "id", "value": "x"}}}}]}]}
        (self.temp / "session.json").write_text(json.dumps(session))
        self.workspaces = m.read_session(self.temp / "session.json")

    def test_each_agent_gets_its_resume_command_and_others_a_shell(self):
        panes = self.workspaces[0]["tabs"][0]["panes"]
        self.assertEqual(panes["1"]["argv"], ["omp", f"--resume={self.omp_file}"])
        self.assertEqual(panes["2"]["argv"], ["claude", "--resume", "abc"])
        self.assertIsNone(panes["3"]["argv"])
        self.assertIsNone(m.resume_argv({"agent": "omp", "kind": "path", "value": str(self.temp / "deleted.jsonl")}))
        # /src doesn't exist here: the pane opens in home and the plan reports the folder.
        self.assertEqual((panes["1"]["folder"], panes["1"]["missing"]), (str(Path.home()), "/src"))

    def test_layout_keeps_nested_splits_and_labels_after_the_document(self):
        core = FakeCore()
        with patch.dict(m.os.environ, {"SHELL": "/bin/zsh"}):
            spaces, agents = m.create(core, self.workspaces)
        root = core.document["spaces"][1]["tabs"][0]["root"]
        self.assertEqual(core.document["spaces"][0]["id"], "mine")
        self.assertEqual((root["type"], [c["size"]["weight"] for c in root["children"]]), ("row", [0.6, 0.4]))
        column = root["children"][1]
        self.assertEqual((column["type"], [round(c["size"]["weight"], 2) for c in column["children"]]), ("column", [0.4, 0.6]))
        # The app adopts a labelled terminal it doesn't know as an extra split, so labels come after doc.set.
        self.assertLess(core.calls.index("doc.set"), core.calls.index("terminal.label"))
        self.assertEqual(core.terminals["t1"]["labels"], {"herdr.space": spaces[0]["id"], "herdr.tab": root["id"]})
        self.assertEqual(core.terminals["t1"]["params"]["argv"][:3], ["/bin/zsh", "-lic", '"$@"; exec "$0" -li'])
        self.assertNotIn("argv", core.terminals["t3"]["params"])
        self.assertEqual([name for _, name, _ in agents], ["omp", "claude"])

    def test_agent_that_exits_right_after_starting_is_reported(self):
        core = FakeCore()
        core.terminals = {"t1": {"foreground": {"argv": ["omp"]}}, "t2": {"foreground": {"name": "2.1.3", "argv": ["claude"]}}}
        real_get = core.__call__

        def exits(method, **params):
            result = real_get(method, **params)
            if method == "terminal.get" and params["terminal"] == "t2":
                core.terminals["t2"] = {"foreground": {"argv": ["/bin/sh", "-li"]}}  # seen once, then gone
            return result
        with patch.object(m.time, "sleep"):
            failed = m.started(exits, [("t1", "omp", "api"), ("t2", "claude", "api")])
        self.assertEqual(failed, ["api: claude (t2), see that pane"])

    def test_pick_moves_only_chosen_workspaces_and_tabs_and_can_leave_agents(self):
        tab2 = {**self.workspaces[0]["tabs"][0], "name": "deploy"}
        two = self.workspaces + [{**self.workspaces[0], "name": "web", "tabs": self.workspaces[0]["tabs"] + [tab2]}]
        self.assertEqual([w["name"] for w in m.pick(two, "2", True)], ["web"])
        self.assertEqual([t["name"] for t in m.pick(two, "2.2", True)[0]["tabs"]], ["deploy"])
        self.assertEqual(len(m.pick(two, "2.1,2", True)[0]["tabs"]), 2)  # the whole workspace wins over one of its tabs
        self.assertEqual(len(m.pick(two, None, True)), 2)
        for bad in ["3", "1.2", "x", "2.", ""]:
            with self.assertRaises(m.Failure):
                m.pick(two, bad, True)
        shells = m.pick(self.workspaces, None, False)
        self.assertEqual([p["argv"] for p in shells[0]["tabs"][0]["panes"].values()], [None, None, None])

    def test_prefix_keys_become_two_key_sequences(self):
        keys, skipped = m.convert_keys({"prefix": "ctrl+a", "next_tab": ["prefix+n", "ctrl+alt+]"], "close_pane": "",
                                        "open_worktree": "prefix+shift+o"})
        self.assertEqual(keys["ctrl-a n"], "tab.next")
        self.assertEqual(keys["ctrl-alt-]"], "tab.next")
        self.assertEqual(keys["ctrl-a -"], "pane.split:down")
        self.assertEqual(keys["ctrl-a 3"], "tab.select:3")
        self.assertNotIn("pane.close", keys.values())
        self.assertIn("open_worktree", skipped)
        self.assertFalse([k for k in keys if k.startswith("ctrl-b")])

    def test_settings_keep_what_the_app_already_has(self):
        home = self.temp / "app"
        home.mkdir()
        (home / "settings.json").write_text('{"theme": "graphite"}')
        (home / "keys.json").write_text('{"global": {"ctrl-b c": "app.help"}}')
        (self.temp / "config.toml").write_text('[theme]\nname = "vesper"\n[worktrees]\ndirectory = "~/wt"\n')
        result = m.apply_settings(home, m.read_settings(self.temp / "config.toml"))
        settings, keys = json.loads((home / "settings.json").read_text()), json.loads((home / "keys.json").read_text())
        self.assertEqual((settings["theme"], settings["worktrees"]), ("graphite", {"directory": "~/wt"}))
        self.assertEqual((result["kept_app_settings"], result["keys_already_used"]), (["theme"], ["ctrl-b c"]))
        self.assertEqual(keys["global"]["ctrl-b c"], "app.help")
        self.assertEqual(keys["global"]["ctrl-b n"], "tab.next")
        self.assertTrue((home / "themes/vesper.json").exists())


if __name__ == "__main__":
    unittest.main()
