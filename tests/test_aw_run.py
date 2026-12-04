import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BIN = Path(__file__).resolve().parents[1] / "bin" / "aw-run"
loader = importlib.machinery.SourceFileLoader("aw_run", str(BIN))
spec = importlib.util.spec_from_loader("aw_run", loader)
aw_run = importlib.util.module_from_spec(spec)
loader.exec_module(aw_run)

SESSION = "11111111-2222-3333-4444-555555555555"
FIRST = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
SECOND = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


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


if __name__ == "__main__":
    unittest.main()
