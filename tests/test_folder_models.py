import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin"

MAIN_MODELS = """
[models.neon]
provider = "antigravity"
model = "gemini-4-neon"

[roles]
bug_fix = "neon:medium"
arena_runners = ["neon:medium", "neon:low"]
arena_cross_judge_pool = { pool = ["neon:medium", "neon:low"] }
source_check = "neon:low"

[folders]
"~/client" = "overrides/models-client.toml"
"""

CLIENT_MODELS = """
[models.sol]
provider = "codex"
model = "client-codex"
fallback = ["opus"]

[models.opus]
provider = "claude"
model = "client-claude"

[roles]
bug_fix = "sol:medium"
arena_runners = ["sol:medium", "opus:high"]
arena_cross_judge_pool = { pool = ["sol:low", "opus:low"] }
source_check = "sol:low"
"""

MODEL_STUB = """
import json, os, sys
from pathlib import Path

binary = Path(sys.argv[0]).name
flag = "-m" if binary == "codex" else "--model"
model = sys.argv[sys.argv.index(flag) + 1]
with Path(os.environ["MODEL_CALLS"]).open("a") as log:
    log.write(model + "\\n")
if binary == "agy":
    print(json.dumps({"status": "SUCCESS", "response": model}))
else:
    brief = sys.stdin.read()
    if os.environ.get("LIMIT_CODEX") and binary == "codex":
        print("usage limit", file=sys.stderr)
        sys.exit(1)
    if "NEW MESSAGE:" in brief:
        if binary == "codex":
            sys.exit(1)
        source = os.environ.get("SOURCE_PATH")
        assert not source or source in brief
        print(json.dumps({"sources": [source + ": client notes"] if source else []}))
    elif binary == "codex":
        Path(sys.argv[sys.argv.index("-o") + 1]).write_text(model)
    else:
        print(json.dumps({"result": model}))
"""


class FolderModels(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.client = self.home / "client"
        self.client.mkdir()
        self.tools = self.home / "bin"
        self.tools.mkdir()
        self.settings = self.home / "settings"
        overrides = self.settings / "overrides"
        overrides.mkdir(parents=True)
        self.base = self.settings / "models.toml"
        self.base.write_text(MAIN_MODELS)
        self.client_registry = overrides / "models-client.toml"
        self.client_registry.write_text(CLIENT_MODELS)
        self.calls = self.home / "calls"
        self.env = {"HOME": str(self.home), "PATH": str(self.tools), "AW_HERDR": "0",
                    "AW_MODELS": str(self.base), "MODEL_CALLS": str(self.calls)}
        self.git = shutil.which("git")
        (self.tools / "git").symlink_to(self.git)
        for name in ("agy", "codex", "claude"):
            self.fake(name, MODEL_STUB)

    def fake(self, name, script):
        path = self.tools / name
        path.write_text(f"#!{sys.executable}\n" + script)
        path.chmod(0o755)

    def cli(self, program, *args, cwd=None, stdin="", env=None):
        return subprocess.run([sys.executable, str(BIN / program), *map(str, args)], input=stdin, text=True,
                              capture_output=True, cwd=cwd or self.home, env=env or self.env, timeout=15)

    def resolved(self, *args, cwd=None):
        result = self.cli("aw-run", "--resolve", *args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_deepest_folder_and_symlinks_win_over_the_launcher_directory(self):
        nested = self.client / "nested"
        nested.mkdir()
        alias = self.home / "link"
        alias.symlink_to(nested)
        with self.base.open("a") as handle:
            handle.write('"~/link" = "overrides/models-nested.toml"\n')
        (self.client_registry.parent / "models-nested.toml").write_text(
            CLIENT_MODELS.replace('bug_fix = "sol:medium"', 'bug_fix = "opus:high"'))
        self.assertEqual(self.resolved("bug_fix", cwd=self.client)["provider"], "codex")
        self.assertEqual(self.resolved("bug_fix", "--cd", alias)["provider"], "claude")
        self.assertEqual(self.resolved("bug_fix", "--cd", self.client, cwd=nested)["provider"], "codex")
        outside = self.home / "client-other"
        outside.mkdir()
        self.assertEqual(self.resolved("bug_fix", "--cd", outside, cwd=self.client)["provider"], "codex")
        seat = self.resolved("bug_fix", "--cd", outside)
        self.assertEqual((seat["provider"], seat["effort"]), ("antigravity", "medium"))

    def linked_worktree(self):
        main = self.client / "repo"
        checkout = self.home / "external-worktree"
        for cmd in (["init", "-q", str(main)],
                    ["-C", str(main), "-c", "user.name=Test", "-c", "user.email=test@example.test",
                     "commit", "-qm", "Initial", "--allow-empty"],
                    ["-C", str(main), "worktree", "add", "-q", "--detach", str(checkout)]):
            subprocess.run([self.git, *cmd], env=self.env, cwd=self.home, check=True, capture_output=True)
        return checkout

    def test_a_real_linked_worktree_uses_the_main_repository_folder(self):
        checkout = self.linked_worktree()
        self.assertEqual(self.resolved("bug_fix", "--cd", checkout)["provider"], "codex")
        self.assertEqual(self.resolved("bug_fix", cwd=self.home)["provider"], "antigravity")
        self.assertFalse(self.calls.exists())

    def test_a_broken_override_stops_the_runner_and_source_check(self):
        for content in (None, "[invalid", "[unrelated]\nvalue = 1", CLIENT_MODELS.replace('opus:high', 'missing')):
            with self.subTest(content=content):
                if content is None:
                    self.client_registry.unlink()
                else:
                    self.client_registry.write_text(content)
                result = self.cli("aw-run", "bug_fix", "--lead", "--cd", self.client, stdin="Private brief")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(self.client_registry), result.stderr)
                result = self.cli("aw", "models", cwd=self.client)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(self.client_registry), result.stderr)
                result = self.cli("aw-check", stdin=json.dumps(self.hook(self.client)))
                self.assertEqual(json.loads(result.stdout), {})
                self.assertFalse(self.calls.exists())

    def test_uncertain_git_resolution_stops_instead_of_using_the_default(self):
        broken = self.home / "broken-worktree"
        broken.mkdir()
        (broken / ".git").write_text("gitdir: ../missing\n")
        result = self.cli("aw-run", "--resolve", "bug_fix", "--cd", broken)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Git common directory", result.stderr)
        result = self.cli("aw-check", stdin=json.dumps(self.hook(broken)))
        self.assertEqual(json.loads(result.stdout), {})
        self.assertFalse(self.calls.exists())

    def test_panel_and_pool_runs_use_the_override(self):
        output = self.home / "panel"
        panel = self.cli("aw-run", "arena_runners", "--all", "--lead", "--cd", self.client, "--out", output,
                         stdin="Private panel brief")
        self.assertEqual(panel.returncode, 0, panel.stderr)
        self.assertEqual((output / "0-sol.md").read_text(), "client-codex")
        self.assertEqual((output / "1-opus.md").read_text(), "client-claude")
        role = "arena_cross_judge_pool"
        outside = self.cli("aw-run", role, "--lead", stdin="Public pool brief")
        self.assertEqual(outside.returncode, 0, outside.stderr)
        self.assertEqual(outside.stdout.strip(), "gemini-4-neon")
        for name in ("client-codex", "client-claude"):
            result = self.cli("aw-run", role, "--lead", "--cd", self.client, stdin="Private pool brief")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), name)

    def test_a_usage_limit_retries_inside_the_override(self):
        result = self.cli("aw-run", "bug_fix", "--lead", "--cd", self.client, stdin="Private brief",
                          env=self.env | {"LIMIT_CODEX": "1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"])
        self.assertEqual(result.stdout.strip(), "client-claude")

    def hook(self, directory):
        return {"hookEventName": "PreInvocation", "invocationNum": 0,
                "cwd": str(directory), "lastUserInput": "Read the client notes."}

    def test_hook_source_check_uses_the_project_and_its_fallback(self):
        notes = self.client / "notes.md"
        notes.touch()
        hook = self.hook(self.client)
        hook["lastUserInput"] = f"Read {notes}."
        result = self.cli("aw-check", stdin=json.dumps(hook), env=self.env | {"SOURCE_PATH": str(notes)})
        self.assertIn(str(notes), json.loads(result.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"])
        del hook["cwd"]
        result = self.cli("aw-check", stdin=json.dumps(hook), cwd=self.client)
        self.assertEqual(json.loads(result.stdout), {})
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"])

    def claude_hook(self, paths, *, prompt="Summarize the session."):
        history = self.home / "transcript.jsonl"
        history.write_text("\n".join(json.dumps({"type": "assistant", "cwd": str(self.home), "message": {
            "content": [{"type": "tool_use", "name": "Read", "input": {"file_path": str(path)}}],
        }}) for path in paths))
        return {"hookEventName": "UserPromptSubmit", "cwd": str(self.home),
                "transcript_path": str(history), "prompt": prompt}

    def test_home_session_follows_its_history_files(self):
        notes = self.client / "notes.md"
        notes.touch()
        result = self.cli("aw-check", stdin=json.dumps(self.claude_hook([notes])),
                          env=self.env | {"SOURCE_PATH": str(notes)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(notes), json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"])

    def test_home_session_with_public_history_uses_the_main_registry(self):
        notes = self.home / "public.md"
        notes.touch()
        self.fake("bwrap", """
import os, sys
args = sys.argv[sys.argv.index("--") + 1:]
os.execvp(args[0], args)
""")
        result = self.cli("aw-check", stdin=json.dumps(self.claude_hook([notes])))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), ["gemini-4-neon"])

    def test_a_folder_the_user_cannot_open_does_not_stop_the_check(self):
        locked = self.home / "locked"
        locked.mkdir(mode=0o000)
        self.addCleanup(locked.chmod, 0o700)
        notes = self.client / "notes.md"
        notes.touch()
        for history, models in (([locked], ["gemini-4-neon"]), ([locked, notes], ["client-codex", "client-claude"])):
            with self.subTest(history=history):
                self.calls.unlink(missing_ok=True)
                self.fake("bwrap", "import os, sys\nargs = sys.argv[sys.argv.index('--') + 1:]\nos.execvp(args[0], args)\n")
                self.cli("aw-check", stdin=json.dumps(self.claude_hook(history)))
                self.assertEqual(self.calls.read_text().splitlines(), models)

    def test_a_client_file_settles_the_folder_despite_an_undecided_location(self):
        broken = self.home / "broken-worktree"
        broken.mkdir()
        (broken / ".git").write_text("gitdir: ../missing\n")
        self.cli("aw-check", stdin=json.dumps(self.claude_hook([broken, self.client / "notes.md"])))
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"])

    def test_hook_uses_the_original_claude_project_directory(self):
        result = self.cli("aw-check", stdin=json.dumps(self.claude_hook([])),
                          env=self.env | {"CLAUDE_PROJECT_DIR": str(self.client)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"])

    def test_deleted_paths_in_a_message_or_review_still_choose_the_folder(self):
        message = "Compare against `client/deleted-notes.md`."
        result = self.cli("aw-check", stdin=json.dumps(self.claude_hook([], prompt=message)))
        self.assertEqual(result.returncode, 0, result.stderr)
        brief = self.home / "brief.md"
        report = self.home / "report.md"
        for written in (brief, report):
            with self.subTest(file=written):
                brief.write_text("Review the work.")
                report.write_text("Updated the plan.")
                written.write_text(message)
                result = self.cli("aw-check", "--review", brief, report)
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"] * 3)

    def test_disagreeing_history_and_message_folders_skip_the_check(self):
        with self.base.open("a") as handle:
            handle.write('"~/other-client" = "overrides/models-other.toml"\n')
        (self.client_registry.parent / "models-other.toml").write_text(CLIENT_MODELS)
        hook = self.claude_hook([self.client / "old.md"], prompt="Read ~/other-client/notes.md.")
        result = self.cli("aw-check", stdin=json.dumps(hook))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.calls.exists())

    def test_source_check_checks_git_once_per_unmatched_directory(self):
        checkout = self.linked_worktree()
        (self.tools / "git").unlink()
        lookups = self.home / "git-lookups"
        self.fake("git", f"""
import os, sys
from pathlib import Path
with Path({str(lookups)!r}).open("a") as log:
    log.write(str(Path.cwd()) + "\\n")
os.execv({self.git!r}, [{self.git!r}, *sys.argv[1:]])
""")
        files = [checkout / f"notes-{index}.md" for index in range(30)]
        plain = self.client / "known.md"
        for path in [*files, plain]:
            path.touch()
        result = self.cli("aw-check", stdin=json.dumps(self.claude_hook([*files, plain])))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-claude"])
        self.assertCountEqual(lookups.read_text().splitlines(), [str(self.home), str(checkout)])

    def test_delegate_review_uses_the_run_directory_with_relative_aw_models(self):
        notes = self.client / "notes.md"
        notes.touch()
        (self.tools / "aw-run").symlink_to(BIN / "aw-run")
        (self.tools / "aw-check").symlink_to(BIN / "aw-check")
        (self.tools / "python3").symlink_to(sys.executable)
        result = self.cli("aw-run", "bug_fix", "--lead", "--cd", self.client, stdin=f"Read {notes}.",
                          env=self.env | {"AW_MODELS": "settings/models.toml", "SOURCE_PATH": str(notes)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"review the work against them: {notes}: client notes", result.stdout)
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-codex", "client-claude"])

    def test_scratch_delegate_and_review_keep_the_callers_scope_without_named_paths(self):
        (self.tools / "aw-run").symlink_to(BIN / "aw-run")
        (self.tools / "aw-check").symlink_to(BIN / "aw-check")
        (self.tools / "python3").symlink_to(sys.executable)
        scratch = self.home / "scratch"
        scratch.mkdir()
        self.fake("codex", f"import os\nassert os.environ['AW_MODEL_FOLDER'] == {str(self.client)!r}\n" + MODEL_STUB)
        result = self.cli("aw-run", "bug_fix", "--lead", "--cd", scratch, cwd=self.client, stdin="Private task.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), ["client-codex", "client-codex", "client-claude"])
        result = self.cli("aw-check", cwd=scratch, stdin=json.dumps(self.hook(scratch)),
                          env=self.env | {"AW_MODEL_FOLDER": str(self.client)})
        self.assertEqual(json.loads(result.stdout), {})
        self.assertEqual(self.calls.read_text().splitlines(),
                         ["client-codex", "client-codex", "client-claude", "client-codex", "client-claude"])

    def test_existing_teammate_keeps_an_allowed_provider_and_refuses_another(self):
        self.fake("hc", """
import json, os, sys
from pathlib import Path

client = Path(os.environ.get("TEAM_CWD", Path.home() / "client"))
provider = os.environ["TEAM_PROVIDER"]
action = sys.argv[1]
if action == "ls":
    print(json.dumps({"terminals": [{"address": "t2", "state": "live"}]}))
elif action == "get":
    labels = {"aw.cwd": str(client), "aw.provider": provider, "aw.session": "teammate"}
    if "TEAM_REGISTRY" in os.environ:
        labels["aw.registry"] = os.environ["TEAM_REGISTRY"]
    print(json.dumps({"state": "live", "address": "t2", "status": {"state": "idle"},
                      "labels": labels}))
elif action == "send":
    with (Path.home() / "sent").open("a") as log:
        log.write(provider + "\\n")
    transcript = Path.home() / ".claude/projects/client/teammate.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "user", "message": {"content": sys.argv[3]}},
            {"type": "assistant", "message": {"id": "msg", "stop_reason": "end_turn",
                                            "content": [{"type": "text", "text": "Existing Claude teammate"}]}},
            {"type": "system", "subtype": "turn_duration"}]
    transcript.write_text("\\n".join(map(json.dumps, rows)))
    print(json.dumps({"wait": {"reason": "status", "status": "done"}}))
""")
        env = self.env | {"AW_HERDR": "1", "HC_TERMINAL_ID": "t1"}
        args = ("aw-run", "bug_fix", "--lead", "--teammate", "builder", "--cd", self.client)
        result = self.cli(*args, stdin="Private brief", env=env | {"TEAM_PROVIDER": "antigravity"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outside the active model registry", result.stderr)
        self.assertFalse((self.home / "sent").exists())
        result = self.cli(*args, stdin="Private brief", env=env | {"TEAM_PROVIDER": "claude"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown starting model registry", result.stderr)
        self.assertFalse((self.home / "sent").exists())
        result = self.cli(*args, stdin="Private brief",
                          env=env | {"TEAM_PROVIDER": "claude", "TEAM_REGISTRY": str(self.home / "stale.toml")})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("different starting model registry", result.stderr)
        self.assertFalse((self.home / "sent").exists())
        scratch = self.home / "scratch"
        scratch.mkdir()
        result = self.cli(*args[:-1], scratch, cwd=self.client, stdin="Private brief",
                          env=env | {"TEAM_PROVIDER": "claude", "TEAM_REGISTRY": str(self.base),
                                     "TEAM_CWD": str(scratch)})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("started outside the current folder scope", result.stderr)
        self.assertFalse((self.home / "sent").exists())
        result = self.cli(*args, stdin="Private brief",
                          env=env | {"TEAM_PROVIDER": "claude", "TEAM_REGISTRY": str(self.base)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Existing Claude teammate")
        self.assertEqual((self.home / "sent").read_text().splitlines(), ["claude"])

    def test_herdr_launch_passes_the_starting_registry_to_the_child(self):
        self.fake("hc", """
import json, sys
from pathlib import Path

args = sys.argv[1:]
if args[0] == "run":
    Path("launch.json").write_text(json.dumps(args[args.index("--") + 1:]))
    print(json.dumps({"address": "t2"}))
elif args[0] == "get":
    print(json.dumps({"state": "finished"}))
""")
        result = self.cli("aw-run", "bug_fix", "--lead", "--fresh", "--cd", self.client, stdin="Private brief",
                          env=self.env | {"AW_HERDR": "1", "HC_TERMINAL_ID": "t1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.home / "launch.json").read_text())[:4],
                         ["env", f"AW_MODELS={self.base}", f"AW_MODEL_FOLDER={self.client}", "codex"])
        self.assertEqual(result.stdout.strip(), "client-codex")

    def test_models_displays_and_edits_the_active_registry(self):
        self.client_registry.write_text(CLIENT_MODELS.replace('["sol:medium", "opus:high"]', '[\n  "sol:medium",\n  "opus:high",\n]'))
        result = self.cli("aw", "models", cwd=self.client)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"Using folder registry {self.client_registry}", result.stdout)
        self.assertIn("client-codex @ medium [codex]", result.stdout)
        before = self.base.read_text()
        result = self.cli("aw", "models", "set", "bug_fix", "opus:high", cwd=self.client)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(tomllib.loads(self.client_registry.read_text())["roles"]["bug_fix"], "opus:high")
        result = self.cli("aw", "models", "set", "arena_runners", "opus:high", "sol:medium", cwd=self.client)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(tomllib.loads(self.client_registry.read_text())["roles"]["arena_runners"], ["opus:high", "sol:medium"])
        self.assertEqual(self.base.read_text(), before)
        result = self.cli("aw", "models", "set", "hardest_tasks", "neon:medium")
        self.assertEqual(result.returncode, 0, result.stderr)
        updated = tomllib.loads(self.base.read_text())
        self.assertEqual(updated["roles"]["hardest_tasks"], "neon:medium")
        self.assertEqual(updated["folders"], tomllib.loads(before)["folders"])
