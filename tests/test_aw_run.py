import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

BIN = Path(__file__).resolve().parents[1] / "bin" / "aw-run"
loader = importlib.machinery.SourceFileLoader("aw_run", str(BIN))
spec = importlib.util.spec_from_loader("aw_run", loader)
aw_run = importlib.util.module_from_spec(spec)
loader.exec_module(aw_run)

SESSION = "11111111-2222-3333-4444-555555555555"
FIRST = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
SECOND = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


class TeamMode(unittest.TestCase):
    def mode(self, *, providers=("codex",), pool=False, herdr=True, **flags):
        defaults = dict(role="feature_refactoring", teammate=None, dismiss=None, fresh=False,
                        read_only=False, all=False, index=None, resolve=False)
        args = SimpleNamespace(**(defaults | flags))
        seats = [{"provider": provider} for provider in providers]
        return aw_run.team_mode(args, seats, pool, herdr)

    def test_default_calls_run_one_shot_in_herdr(self):
        for role in ("feature_refactoring", "bug_fix", "perf_issue", "hillclimb",
                     "hardest_tasks", "delegate", "judgment_prose"):
            for provider in ("codex", "claude", "antigravity", "inherit", "grok"):
                with self.subTest(role=role, provider=provider):
                    self.assertIsNone(self.mode(role=role, providers=(provider,)))

    def test_non_teammate_flags_run_one_shot(self):
        for options in (
            {"fresh": True}, {"read_only": True}, {"herdr": False}, {"pool": True},
            {"all": True}, {"index": 0}, {"resolve": True}, {"dismiss": ""},
            {"providers": ("codex", "claude")},
        ):
            with self.subTest(**options):
                self.assertIsNone(self.mode(**options))

    def test_an_explicit_teammate_name_wins(self):
        self.assertEqual(self.mode(teammate="second-builder"), "second-builder")

    def test_explicit_teammate_without_a_name_uses_the_role(self):
        for role in ("judgment_prose", "bug_fix"):
            with self.subTest(role=role):
                self.assertEqual(self.mode(role=role, teammate=""), role)


class HerdrPlacementAndLifecycle(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.tools = self.home / "bin"
        self.tools.mkdir()
        self.registry = self.home / ".config/agent-workflows/models.toml"
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text("""
[models.sol]
provider = "codex"
model = "test-codex"

[roles]
bug_fix = "sol:medium"
""")
        self.hc_log = self.home / "hc-calls.jsonl"
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.tools),
            "AW_HERDR": "1",
            "HC_TERMINAL_ID": "t1",
            "HC_LOG": str(self.hc_log),
        }
        self.fake("codex", "")

    def fake(self, name, source):
        path = self.tools / name
        path.write_text(f"#!{sys.executable}\n" + source)
        path.chmod(0o755)

    def cli(self, *args, stdin="", env=None):
        return subprocess.run([sys.executable, str(BIN), *args], input=stdin, text=True,
                              capture_output=True, cwd=self.home, env=env or self.env, timeout=10)

    def hc_calls(self):
        return [json.loads(line) for line in self.hc_log.read_text().splitlines()]

    def install_run_hc(self):
        self.fake("hc", """
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
with Path(os.environ["HC_LOG"]).open("a") as log:
    log.write(json.dumps(args) + "\\n")
action = args[0]
if action == "ls":
    print(json.dumps({"terminals": []}))
elif action == "run":
    print(json.dumps({"address": "t2"}))
elif action == "get":
    print(json.dumps({"state": "live", "address": args[1], "status": {"state": "idle"}, "labels": {}}))
elif action == "send":
    sessions = Path.home() / ".codex" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    rollout = sessions / "rollout-test.jsonl"
    rows = [
        {"type": "response_item", "payload": {"type": "message", "role": "user",
         "content": [{"type": "input_text", "text": args[2]}]}},
        {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "Done."}},
    ]
    rollout.write_text("\\n".join(map(json.dumps, rows)) + "\\n")
    print(json.dumps({"wait": {"reason": "status", "status": "done"}}))
elif action == "kill":
    print(json.dumps({"ok": True}))
""")

    def test_default_run_attaches_one_shot_and_kills_on_completion(self):
        self.install_run_hc()
        result = self.cli("bug_fix", "--lead", stdin="Fix the bug")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "Done."), result.stderr)
        calls = self.hc_calls()
        run_call = next(call for call in calls if call[0] == "run")
        run_flags = run_call[:run_call.index("--")]
        self.assertIn("--rm", run_flags)
        self.assertNotIn("--no-parent", run_flags)
        self.assertNotIn("--outlive-parent", run_flags)
        self.assertNotIn("--label", run_flags)
        self.assertFalse(any("herdr.space=" in arg or "herdr.tab=" in arg for arg in run_flags))
        self.assertNotIn(["get", "t1", "--json"], calls)
        self.assertIn(["kill", "t2"], calls)

    def test_explicit_teammate_attaches_with_rm_and_stays_alive(self):
        self.install_run_hc()
        result = self.cli("bug_fix", "--lead", "--teammate", stdin="Fix the bug")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "Done."), result.stderr)
        calls = self.hc_calls()
        run_call = next(call for call in calls if call[0] == "run")
        run_flags = run_call[:run_call.index("--")]
        self.assertIn("--rm", run_flags)
        self.assertNotIn("--no-parent", run_flags)
        self.assertNotIn("--outlive-parent", run_flags)
        labels = {run_flags[i + 1].split("=", 1)[0]: run_flags[i + 1].split("=", 1)[1]
                  for i, arg in enumerate(run_flags) if arg == "--label"}
        self.assertEqual(labels["aw.team"], "bug_fix")
        self.assertEqual(labels["aw.cwd"], str(self.home.resolve()))
        self.assertEqual(labels["aw.provider"], "codex")
        self.assertEqual(labels["aw.registry"], str(self.registry.resolve()))
        self.assertIn("aw.session", labels)
        self.assertNotIn("herdr.space", labels)
        self.assertNotIn("herdr.tab", labels)
        self.assertNotIn(["get", "t1", "--json"], calls)
        self.assertFalse(any(call[0] == "kill" for call in calls))

    def install_dismiss_hc(self):
        self.fake("hc", """
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
with Path(os.environ["HC_LOG"]).open("a") as log:
    log.write(json.dumps(args) + "\\n")
action = args[0]
if action == "ls":
    print(json.dumps({"terminals": [{"address": "t2", "state": "live"}]}))
elif action == "get":
    print(json.dumps({"state": "live", "address": "t2", "labels": {"aw.cwd": os.environ["TEAM_CWD"]}}))
elif action == "kill":
    mode = os.environ["KILL_MODE"]
    if mode == "not_found":
        print(json.dumps({"error": {"kind": "not_found", "message": "t2 was removed"}}))
        sys.exit(3)
    elif mode == "error":
        print(json.dumps({"error": {"kind": "internal", "message": "daemon failed"}}))
        sys.exit(1)
    else:
        print(json.dumps({"ok": True}))
elif action == "rm":
    if os.environ.get("RM_MODE") == "not_found":
        print(json.dumps({"error": {"kind": "not_found", "message": "t2 was removed"}}))
        sys.exit(3)
    print(json.dumps({"ok": True}))
""")

    def test_dismiss_handles_rm_not_found_and_non_rm_and_errors(self):
        self.install_dismiss_hc()
        base_env = self.env | {"TEAM_CWD": str(self.home.resolve())}

        self.hc_log.unlink(missing_ok=True)
        result = self.cli("bug_fix", "--dismiss", env=base_env | {"KILL_MODE": "not_found"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dismissed teammate bug_fix in t2", result.stderr)
        calls = self.hc_calls()
        self.assertIn(["kill", "t2", "--json"], calls)
        self.assertNotIn(["rm", "t2", "--json"], calls)

        for rm_mode in ("ok", "not_found"):
            with self.subTest(rm_mode=rm_mode):
                self.hc_log.unlink(missing_ok=True)
                result = self.cli("bug_fix", "--dismiss",
                                  env=base_env | {"KILL_MODE": "ok", "RM_MODE": rm_mode})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("dismissed teammate bug_fix in t2", result.stderr)
                calls = self.hc_calls()
                self.assertIn(["kill", "t2", "--json"], calls)
                self.assertIn(["rm", "t2", "--json"], calls)

        self.hc_log.unlink(missing_ok=True)
        result = self.cli("bug_fix", "--dismiss", env=base_env | {"KILL_MODE": "error"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("daemon failed", result.stderr)
        calls = self.hc_calls()
        self.assertIn(["kill", "t2", "--json"], calls)
        self.assertNotIn(["rm", "t2", "--json"], calls)


def assistant(message_id, stop_reason, *blocks):
    return {"type": "assistant", "message": {"id": message_id, "stop_reason": stop_reason, "content": list(blocks)}}


def text(value):
    return {"type": "text", "text": value}


def claude_user(content):
    return {"type": "user", "message": {"role": "user", "content": content}}


STATUS = [
    claude_user(f"review the change\n\n<!-- aw-run {FIRST} -->"),
    assistant("m1", "tool_use", {"type": "thinking", "thinking": "..."}),
    assistant("m1", "tool_use", text("Almost done: checking the cache, then writing up.")),
    assistant("m1", "tool_use", {"type": "tool_use", "id": "t1", "name": "Read", "input": {}}),
    {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1"}]}},
]
FINAL = [assistant("m2", "end_turn", {"type": "thinking", "thinking": "..."}), assistant("m2", "end_turn", text("I found two problems."))]
CLOSED = [{"type": "system", "subtype": "turn_duration"}]


class ClaudeTranscript(unittest.TestCase):
    def read(self, rows, nonce=FIRST, **kwargs):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "projects" / "-work" / f"{SESSION}.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": home}):
                return aw_run.claude_transcript(SESSION, nonce, 0, **kwargs)[0]

    def test_a_mid_turn_status_line_is_never_the_answer(self):
        self.assertEqual(self.read(STATUS), "")
        self.assertEqual(self.read(STATUS, settled=False), "")

    def test_the_answer_waits_for_the_turn_to_close(self):
        self.assertEqual(self.read(STATUS + FINAL), "")
        self.assertEqual(self.read(STATUS + FINAL + CLOSED), "I found two problems.")

    def test_an_unclosed_final_message_counts_once_the_wait_runs_out(self):
        self.assertEqual(self.read(STATUS + FINAL, settled=False), "I found two problems.")

    def test_an_open_follow_up_turn_has_no_answer(self):
        previous = STATUS + FINAL + CLOSED
        follow_up = claude_user([text(f"check another file\n\n<!-- aw-run {SECOND} -->")])
        self.assertEqual(self.read(previous, SECOND), "")
        self.assertEqual(self.read(previous + [follow_up], SECOND), "")
        rows = previous + [follow_up, assistant("m3", "tool_use", text("Checking one more file."))]
        self.assertEqual(self.read(rows, SECOND, settled=False), "")

    def test_a_closed_follow_up_turn_returns_its_own_answer(self):
        previous = STATUS + FINAL + CLOSED
        follow_up = claude_user([text(f"check another file\n\n<!-- aw-run {SECOND} -->")])
        rows = previous + [follow_up, assistant("m3", "end_turn", text("I found one more."))]
        self.assertEqual(self.read(rows, SECOND), "")
        self.assertEqual(self.read(rows + CLOSED, SECOND), "I found one more.")
        self.assertEqual(self.read(rows + CLOSED, FIRST), "I found two problems.")


def codex_message(role, value):
    return {"type": "response_item", "payload": {"type": "message", "role": role,
            "content": [{"type": "input_text" if role == "user" else "output_text", "text": value}]}}


def codex_completed(answer):
    return {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": answer}}


CODEX_FIRST = [codex_message("user", f"reply with ALPHA\n\n<!-- aw-run {FIRST} -->"), codex_completed("ALPHA")]
CODEX_FOLLOW_UP = codex_message("user", f"reply with BETA\n\n<!-- aw-run {SECOND} -->")


class CodexTranscript(unittest.TestCase):
    def read(self, rows, nonce):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "sessions" / "rollout-work.jsonl"
            path.parent.mkdir()
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with patch.dict(os.environ, {"CODEX_HOME": home}):
                return aw_run.codex_transcript(SESSION, nonce, 0)[0]

    def test_a_child_thread_cannot_answer_for_its_parent(self):
        parent_meta = {"type": "session_meta", "payload": {"id": SESSION}}
        child_meta = {"type": "session_meta", "payload": {"parent_thread_id": SESSION}}
        with tempfile.TemporaryDirectory() as home:
            sessions = Path(home) / "sessions"
            sessions.mkdir()
            parent = sessions / "rollout-parent.jsonl"
            child = sessions / "rollout-child.jsonl"
            parent.write_text("".join(json.dumps(row) + "\n" for row in [parent_meta, *CODEX_FIRST]))
            child_rows = [child_meta, CODEX_FIRST[0], codex_completed("reviewer response")]
            child.write_text("".join(json.dumps(row) + "\n" for row in child_rows))
            with patch.dict(os.environ, {"CODEX_HOME": home}):
                for first, second in ((child, parent), (parent, child)):
                    with self.subTest(first=first.name), patch.object(Path, "glob", return_value=iter((first, second))):
                        answer, _ = aw_run.codex_transcript(SESSION, FIRST, 0)
                        self.assertEqual(answer, "ALPHA")

    def test_an_open_follow_up_turn_has_no_answer(self):
        self.assertEqual(self.read(CODEX_FIRST, SECOND), "")
        rows = CODEX_FIRST + [CODEX_FOLLOW_UP, codex_message("assistant", "Working on it.")]
        self.assertEqual(self.read(rows, SECOND), "")

    def test_a_closed_follow_up_turn_returns_its_own_answer(self):
        rows = CODEX_FIRST + [CODEX_FOLLOW_UP, codex_completed("BETA")]
        self.assertEqual(self.read(rows, SECOND), "BETA")
        self.assertEqual(self.read(rows, FIRST), "ALPHA")

    def test_an_interrupted_turn_has_no_answer_even_after_a_later_turn(self):
        next_turn = {"type": "event_msg", "payload": {"type": "task_started"}}
        rows = CODEX_FIRST + [CODEX_FOLLOW_UP, next_turn, codex_message("user", "try again"), codex_completed("GAMMA")]
        self.assertEqual(self.read(rows, SECOND), "")


class AntigravityTranscript(unittest.TestCase):
    def read(self, rows, nonce=FIRST):
        with tempfile.TemporaryDirectory() as home:
            root = Path(home)
            path = root / "brain" / SESSION / ".system_generated/logs/transcript_full.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with patch.object(aw_run, "AGY_STATE", root):
                return aw_run.antigravity_transcript(SESSION, nonce, 0)[0]

    def user(self, nonce):
        return {"type": "USER_INPUT", "status": "DONE", "content": f"Do the work.\n<!-- aw-run {nonce} -->"}

    def answer(self, content, **fields):
        return {"type": "PLANNER_RESPONSE", "status": "DONE", "content": content, **fields}

    def test_a_mid_turn_status_line_is_never_the_answer(self):
        progress = self.answer("Checking the file.", tool_calls=[{"name": "read_file"}])
        self.assertEqual(self.read([self.user(FIRST), progress, {"type": "GENERIC", "content": "Tool output"}]), "")

    def test_an_open_follow_up_turn_has_no_answer(self):
        rows = [self.user(FIRST), self.answer("ONE"), self.user(SECOND),
                {**self.answer("Working."), "status": "RUNNING"}]
        self.assertEqual(self.read(rows, SECOND), "")

    def test_a_closed_follow_up_turn_returns_its_own_answer(self):
        rows = [self.user(FIRST), self.answer("ONE"), self.user(SECOND), self.answer("TWO")]
        self.assertEqual(self.read(rows, FIRST), "ONE")
        self.assertEqual(self.read(rows, SECOND), "TWO")


if __name__ == "__main__":
    unittest.main()
