import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin"
CONVERSATION = "11111111-2222-3333-4444-555555555555"
CHECK_CONVERSATION = "22222222-2222-3333-4444-555555555555"


class AntigravityCLI(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.tools = self.home / "bin"
        self.tools.mkdir()
        self.registry = self.home / ".config/agent-workflows/models.toml"
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text("""
[models.helium]
provider = "antigravity"
model = "gemini-helium"
fallback = ["opus-agy"]

[models.opus-agy]
provider = "antigravity"
model = "claude-opus-5-5"
max_effort = "high"

[roles]
bug_fix = "helium"
hardest_tasks = "opus-agy:high"
source_check = "opus-agy:xhigh"
""")
        self.env = {"HOME": str(self.home), "PATH": str(self.tools), "AW_HERDR": "0"}

    def fake(self, name, source):
        path = self.tools / name
        path.write_text(f"#!{sys.executable}\n" + source)
        path.chmod(0o755)

    def cli(self, program, *args, stdin="", env=None):
        return subprocess.run([sys.executable, str(BIN / program), *args], input=stdin, text=True,
                              capture_output=True, cwd=self.home, env=env or self.env, timeout=10)

    def test_empty_response_with_denied_actions_is_a_failure(self):
        self.fake("agy", """
import json
print(json.dumps({"status": "SUCCESS", "response": "", "denied_actions": [
    {"action": "command", "display_name": "Bash"}, {"action": "write_file"}
]}))
""")
        result = self.cli("aw-run", "bug_fix", "--lead", stdin="Create a file")
        self.assertEqual(result.returncode, 1)
        self.assertIn("denied actions: Bash, write_file", result.stdout)

    def test_an_early_idle_report_does_not_end_a_herdr_run(self):
        self.fake("agy", "")
        self.fake("hc", f"""
import json, sys
from pathlib import Path
action, brief = sys.argv[1], Path("brief")
if action == "run":
    print(json.dumps({{"address": "t2"}}))
elif action == "get":
    print(json.dumps({{"state": "live", "status": {{"state": "working" if brief.exists() else "idle"}}}}))
elif action == "send":
    brief.write_text(sys.argv[3])
    print(json.dumps({{"wait": {{"reason": "status", "status": "idle"}}}}))
elif action == "wait":
    log = Path.home() / ".gemini/antigravity-cli/brain/{CONVERSATION}/.system_generated/logs/transcript_full.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({{"type": "USER_INPUT", "content": brief.read_text()}}) + "\\n"
                   + json.dumps({{"type": "PLANNER_RESPONSE", "status": "DONE", "content": "Fixed it."}}))
    print(json.dumps({{"reason": "status", "status": "done"}}))
""")
        result = self.cli("aw-run", "bug_fix", "--lead", "--fresh", stdin="Fix it",
                          env=self.env | {"AW_HERDR": "1", "HC_TERMINAL_ID": "t1"})
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "Fixed it."), result.stderr)

    def test_resolved_effort_and_json_quota_fallback(self):
        self.fake("agy", """
import json, sys
model = sys.argv[sys.argv.index("--model") + 1]
effort = sys.argv[sys.argv.index("--effort") + 1]
if model == "gemini-helium":
    print(json.dumps({"status": "ERROR", "error": {"code": "RESOURCE_EXHAUSTED"}}))
else:
    print(json.dumps({"status": "SUCCESS", "response": model + ":" + effort}))
""")
        result = self.cli("aw-run", "--resolve", "hardest_tasks", "--shift", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["effort"], "high")
        result = self.cli("aw-run", "bug_fix", "--lead", stdin="Answer briefly")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("hit a usage limit", result.stderr)
        self.assertEqual(result.stdout.strip(), "claude-opus-5-5:high")

    def test_long_headless_brief_reaches_agy_as_a_file(self):
        self.fake("agy", """
import json, shlex, sys
from pathlib import Path
prompt = shlex.split(sys.argv[sys.argv.index("-p") + 1])
print(json.dumps({"status": "SUCCESS", "response": Path(prompt[1]).read_text()[-12:]}))
""")
        result = self.cli("aw-run", "bug_fix", "--lead", stdin="x" * 150_000 + "END OF BRIEF")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "END OF BRIEF")

    def test_read_only_refuses_without_bwrap_even_in_herdr(self):
        self.fake("agy", "from pathlib import Path\nPath('ran-agy').touch()\n")
        self.fake("hc", "from pathlib import Path\nPath('ran-hc').touch()\n")
        env = self.env | {"HC_TERMINAL_ID": "t1", "AW_HERDR": "1"}
        result = self.cli("aw-run", "hardest_tasks", "--read-only", "--lead", stdin="Review", env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("read-only Antigravity requires bwrap", result.stderr)
        self.assertFalse((self.home / "ran-agy").exists())
        self.assertFalse((self.home / "ran-hc").exists())

    def test_writable_run_merges_permissions_and_disables_terminal_sandbox(self):
        settings_path = self.home / ".gemini/antigravity-cli/settings.json"
        settings_path.parent.mkdir(parents=True)
        settings_path.write_text(json.dumps({
            "permissions": {
                "allow": ["read_file(*)", "custom_tool(*)"],
                "deny": ["command(rm -rf *)"],
                "ask": ["command(git push*)"],
                "defaultMode": "ask",
            },
            "unrelated": True,
        }))
        self.fake("agy", """
import json, sys
print(json.dumps({"status": "SUCCESS", "response": json.dumps(sys.argv[1:])}))
""")
        result = self.cli("aw-run", "bug_fix", "--lead", stdin="Edit a file")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(result.stdout)
        self.assertEqual(argv[argv.index("--mode") + 1], "accept-edits")
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(self.home / ".local/state/agent-workflows/team"))
        self.assertIn("--no-server", argv)
        passed = json.loads(argv[argv.index("--settings") + 1])
        self.assertEqual(passed, {
            "permissions": {
                "allow": ["read_file(*)", "custom_tool(*)", "command(*)"],
                "deny": ["command(rm -rf *)"],
                "ask": ["command(git push*)"],
                "defaultMode": "ask",
            },
            "enableTerminalSandbox": False,
        })

    def test_read_only_run_keeps_auto_mode_and_merges_permissions(self):
        settings_path = self.home / ".gemini/antigravity-cli/settings.json"
        settings_path.parent.mkdir(parents=True)
        settings_path.write_text(json.dumps({
            "permissions": {
                "allow": ["custom_tool(*)"],
                "deny": ["command(rm -rf *)"],
                "ask": ["command(git push*)"],
            }
        }))
        self.fake("bwrap", """
import os, sys
from pathlib import Path
separator = sys.argv.index("--")
Path("bwrap-args").write_text("\\n".join(sys.argv[1:separator]))
args = sys.argv[separator + 1:]
os.execvp(args[0], args)
""")
        self.fake("agy", """
import json, sys
print(json.dumps({"status": "SUCCESS", "response": json.dumps(sys.argv[1:])}))
""")
        result = self.cli("aw-run", "hardest_tasks", "--read-only", "--lead", stdin="Review the diff")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / "bwrap-args").is_file())
        argv = json.loads(result.stdout)
        self.assertEqual(argv[argv.index("--mode") + 1], "auto")
        self.assertEqual(argv.count("--no-server"), 1)
        self.assertNotIn("--add-dir", argv)
        passed = json.loads(argv[argv.index("--settings") + 1])
        self.assertEqual(passed, {
            "permissions": {
                "allow": ["custom_tool(*)", "read_file(*)"],
                "deny": ["command(rm -rf *)"],
                "ask": ["command(git push*)"],
            }
        })
        self.assertNotIn("command(*)", passed["permissions"]["allow"])
        self.assertNotIn("enableTerminalSandbox", passed)

        for raw in ("[]", "{invalid"):
            with self.subTest(settings=raw):
                settings_path.write_text(raw)
                fallback = self.cli("aw-run", "hardest_tasks", "--read-only", "--lead", stdin="Review the diff")
                self.assertEqual(fallback.returncode, 0, fallback.stderr)
                fallback_argv = json.loads(fallback.stdout)
                self.assertEqual(json.loads(fallback_argv[fallback_argv.index("--settings") + 1]),
                                 {"permissions": {"allow": ["read_file(*)"]}})

    def test_gate_denies_then_allows_one_retry_in_the_same_conversation(self):
        payload = {"hookEventName": "PreToolUse", "conversationId": CONVERSATION, "toolCall": {
            "name": "run_command", "args": {"CommandLine": "git push origin nightly"},
        }}
        other = payload | {"conversationId": "33333333-3333-3333-3333-333333333333"}
        first, separate, retry, third = [self.cli("aw-gate", stdin=json.dumps(event))
                                         for event in (payload, other, payload, payload)]
        for result in (first, separate, retry, third):
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(first.stdout)["decision"], "deny")
        self.assertEqual(json.loads(separate.stdout)["decision"], "deny")
        self.assertEqual(json.loads(retry.stdout), {})
        self.assertEqual(json.loads(third.stdout)["decision"], "deny")

    def test_gate_preserves_the_existing_hook_exit_status(self):
        for session, tool in (("session_id", "tool_input"), ("sessionId", "toolInput")):
            with self.subTest(tool=tool):
                payload = {"hookEventName": "PreToolUse", session: tool, tool: {"command": "git push origin nightly"}}
                result = self.cli("aw-gate", stdin=json.dumps(payload))
                self.assertEqual(result.returncode, 2)
                self.assertEqual(json.loads(result.stdout)["decision"], "deny")

    def test_check_injects_on_invocation_zero_and_cleans_up_its_conversation(self):
        written = self.home / "roadmap.md"
        written.write_text("A roadmap.")
        history = self.home / f".gemini/antigravity-cli/brain/{CONVERSATION}/.system_generated/logs/transcript_full.jsonl"
        history.parent.mkdir(parents=True)
        history.write_text("\n".join(map(json.dumps, [
            {"type": "USER_INPUT", "content": "We discussed the roadmap last week."},
            {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "view_file", "args": {"Path": "roadmap.md"}}]},
        ])))
        self.fake("bwrap", """
import os, sys
args = sys.argv[sys.argv.index("--") + 1:]
os.execvp(args[0], args)
""")
        self.fake("agy", f"""
import json, os, sys
from pathlib import Path
assert os.environ["AW_CHECKING"] == "1"
if sys.argv[1:4] == ["conversations", "clean", "--yes"]:
    with Path("cleaned").open("a") as handle:
        handle.write(sys.argv[4] + "\\n")
else:
    assert sys.argv[sys.argv.index("--effort") + 1] == "high"
    prompt = sys.argv[sys.argv.index("-p") + 1]
    assert "We discussed the roadmap last week." in prompt
    assert "Revise the roadmap." in prompt or "Review the work." in prompt
    assert {str(written)!r} in prompt
    response = json.dumps({{"sources": [{str(written)!r} + ": roadmap"]}})
    Path({str(history.parents[3] / CHECK_CONVERSATION)!r}).mkdir()
    print(json.dumps({{"status": "SUCCESS", "conversation_id": {CHECK_CONVERSATION!r}, "response": response}}))
""")
        payload = {"hookEventName": "PreInvocation", "conversationId": CONVERSATION,
                   "transcriptPath": str(history), "invocationNum": 0,
                   "lastUserInput": "Revise the roadmap.", "cwd": str(self.home)}
        result = self.cli("aw-check", stdin=json.dumps(payload))
        self.assertEqual(json.loads(result.stdout), {
            "injectSteps": [{"systemMessage": {"systemMessage": f"Read these first, then carry on: {written}: roadmap"}}],
        })
        payload["invocationNum"] = 1
        self.assertEqual(json.loads(self.cli("aw-check", stdin=json.dumps(payload)).stdout), {})
        payload["invocationNum"] = 0
        disabled = self.cli("aw-check", stdin=json.dumps(payload), env=self.env | {"AW_CHECKING": "1"})
        self.assertEqual(json.loads(disabled.stdout), {})
        cleaned = self.home / "cleaned"
        self.assertEqual(cleaned.read_text().splitlines(), [CHECK_CONVERSATION])
        self.assertFalse((history.parents[3] / CHECK_CONVERSATION).exists())

        brief, report = self.home / "brief.md", self.home / "report.md"
        brief.write_text("Review the work.")
        report.write_text("Updated the plan.")
        result = self.cli("aw-check", "--review", str(brief), str(report),
                          env=self.env | {"ANTIGRAVITY_CONVERSATION_ID": CONVERSATION})
        self.assertIn(f"review the work against them: {written}: roadmap", result.stdout)
        self.assertEqual(cleaned.read_text().splitlines(), [CHECK_CONVERSATION, CHECK_CONVERSATION])
        self.assertTrue(history.is_file())

    def test_install_and_uninstall_preserve_the_users_hook(self):
        self.fake("agy", "")
        shipped = (BIN.parent / "config/models.toml").read_text()
        older = shipped[:shipped.index("[models.neon]")] + shipped[shipped.index("[roles]"):]
        self.registry.write_text(older)
        root = self.home / ".gemini/config"
        root.mkdir(parents=True)
        hooks = root / "hooks.json"
        user = {"personal": {"PreToolUse": [{"matcher": "run_command", "hooks": [{"command": "echo original"}]}]}}
        hooks.write_text(json.dumps(user))
        rules = root / "AGENTS.md"
        rules.write_text("User rules\n")
        result = self.cli("aw", "skills", "always", "workflow")
        self.assertEqual(result.returncode, 0, result.stderr)
        for _ in range(2):
            result = self.cli("aw", "install", "--skills", "workflow")
            self.assertEqual(result.returncode, 0, result.stderr)
        installed = json.loads(hooks.read_text())
        self.assertEqual(installed["personal"], user["personal"])
        self.assertEqual(set(installed["agent-workflows"]), {"PreToolUse", "PreInvocation"})
        self.assertEqual(installed["agent-workflows"]["PreToolUse"][0]["matcher"], "run_command")
        self.assertIn("subagent: false", (root / "agents/delegate.md").read_text())
        self.assertIn("disable-model-invocation: true", (root / "skills/workflow/SKILL.md").read_text())
        self.assertIn("agent-workflows:begin", rules.read_text())
        registry = tomllib.loads(self.registry.read_text())
        self.assertEqual(registry["models"]["neon"]["model"], "gemini-4-neon")
        self.assertEqual(registry["roles"], tomllib.loads(older)["roles"])
        result = self.cli("aw", "uninstall", "--runtime", "antigravity")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(hooks.read_text()), user)
        self.assertEqual(rules.read_text(), "User rules\n")
        self.assertFalse((root / "agents/delegate.md").exists())
        self.assertFalse((root / "skills/workflow/SKILL.md").exists())

    def test_limits_reports_percent_used_and_an_optional_reset(self):
        self.fake("agy", '''
print("Gemini Models\\tWeekly Limit Remaining\\t73%\\t2026-12-26T20:46:59Z")
print("Claude and GPT models\\tFive Hour Limit Remaining\\t99%\\t")
''')
        result = self.cli("aw", "limits")
        self.assertEqual(result.returncode, 0, result.stderr)
        gemini, claude = result.stdout.splitlines()
        self.assertIn("27%  resets", gemini)
        self.assertTrue(claude.endswith("1%"))


if __name__ == "__main__":
    unittest.main()
