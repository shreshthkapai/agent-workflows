import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin" / "aw-run"
loader = importlib.machinery.SourceFileLoader("aw_run", str(BIN))
spec = importlib.util.spec_from_loader("aw_run", loader)
aw_run = importlib.util.module_from_spec(spec)
loader.exec_module(aw_run)

SESSION = "11111111-2222-3333-4444-555555555555"


def assistant(message_id, stop_reason, *blocks):
    return {"type": "assistant", "message": {"id": message_id, "stop_reason": stop_reason, "content": list(blocks)}}


def text(value):
    return {"type": "text", "text": value}


STATUS = [
    {"type": "user", "message": {"role": "user", "content": "review the change"}},
    assistant("m1", "tool_use", {"type": "thinking", "thinking": "..."}),
    assistant("m1", "tool_use", text("Almost done: checking the cache, then writing up.")),
    assistant("m1", "tool_use", {"type": "tool_use", "id": "t1", "name": "Read", "input": {}}),
    {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1"}]}},
]
FINAL = [assistant("m2", "end_turn", {"type": "thinking", "thinking": "..."}), assistant("m2", "end_turn", text("I found two problems."))]
CLOSED = [{"type": "system", "subtype": "turn_duration"}]


class ClaudeTranscript(unittest.TestCase):
    def read(self, rows, **kwargs):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "projects" / "-work" / f"{SESSION}.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            os.environ["CLAUDE_CONFIG_DIR"] = home
            try:
                return aw_run.claude_transcript(SESSION, 0, **kwargs)[0]
            finally:
                del os.environ["CLAUDE_CONFIG_DIR"]

    def test_a_mid_turn_status_line_is_never_the_answer(self):
        self.assertEqual(self.read(STATUS), "")
        self.assertEqual(self.read(STATUS, settled=False), "")

    def test_the_answer_waits_for_the_turn_to_close(self):
        self.assertEqual(self.read(STATUS + FINAL), "")
        self.assertEqual(self.read(STATUS + FINAL + CLOSED), "I found two problems.")

    def test_an_unclosed_final_message_counts_once_the_wait_runs_out(self):
        self.assertEqual(self.read(STATUS + FINAL, settled=False), "I found two problems.")

    def test_a_new_turn_reopens_the_answer(self):
        rows = STATUS + FINAL + CLOSED + [assistant("m3", "tool_use", text("Checking one more file."))]
        self.assertEqual(self.read(rows), "")


if __name__ == "__main__":
    unittest.main()
