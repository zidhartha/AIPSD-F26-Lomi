"""Retention and deletion. These use temporary files and do not touch logs/."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.act import _log as log_tool
from src.answer import REFUSAL, Answer, _log as log_answer
from src.forget import RETENTION_DAYS, append_log, forget
from src.llm import log_usage


def _at(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")


def _line(marker: str, days_ago: int) -> str:
    return json.dumps({"ts": _at(days_ago), "marker": marker})


def test_retention_is_30_days():
    assert RETENTION_DAYS == 30


def test_a_new_record_drops_entries_older_than_30_days(tmp_path):
    path = tmp_path / "answers.jsonl"
    path.write_text(_line("expired", 31) + "\n" + _line("kept", 1) + "\n", encoding="utf-8")
    append_log(path, {"ts": _at(0), "marker": "new"})
    text = path.read_text(encoding="utf-8")
    assert "expired" not in text
    assert "kept" in text
    assert "new" in text


def test_forget_empties_all_three_logs_and_nothing_else(tmp_path):
    logs = [tmp_path / name for name in ("answers.jsonl", "usage.jsonl", "tools.jsonl")]
    for path in logs:
        path.write_text(_line("synthetic", 0) + "\n", encoding="utf-8")
    other = tmp_path / "notes.txt"
    other.write_text("leave this", encoding="utf-8")
    removed = forget(logs)
    assert removed == {"answers.jsonl": 1, "usage.jsonl": 1, "tools.jsonl": 1}
    assert all(path.read_text(encoding="utf-8") == "" for path in logs)
    assert other.read_text(encoding="utf-8") == "leave this"


def test_each_writer_drops_an_expired_line(tmp_path, monkeypatch):
    answers = tmp_path / "answers.jsonl"
    usage = tmp_path / "usage.jsonl"
    tools = tmp_path / "tools.jsonl"
    for path in (answers, usage, tools):
        path.write_text(_line("expired", 31) + "\n", encoding="utf-8")
    monkeypatch.setattr("src.answer.ANSWER_LOG", answers)
    monkeypatch.setattr("src.llm.LOG_PATH", usage)
    monkeypatch.setattr("src.act.TOOL_LOG", tools)
    log_answer("synthetic question", 5, [], Answer("refused", REFUSAL, reason="test"))
    log_usage(
        SimpleNamespace(model="offline/extractive", usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1)),
        latency_ms=0,
    )
    log_tool({"name": "search_handbook", "arguments": "{}"}, None, 0.0)
    for path in (answers, usage, tools):
        assert "expired" not in path.read_text(encoding="utf-8")
