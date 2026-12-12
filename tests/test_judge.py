"""Judge unit tests. The model call is fake. No key and no network.

The official template's passes() and score() tests belong with the runner
upgrade. They are not here yet.
"""
import json

import pytest

from evals.judge import JUDGE_MODEL, RUBRIC, SCORE_SCHEMA, judge
from src import llm


def test_a_supported_handbook_answer_returns_the_score_and_reason(monkeypatch):
    def fake(prompt, image=None, schema=None, model=None):
        return {"score": 0.9, "reason": "The 20 days are in the leave-balance passage."}

    monkeypatch.setattr("evals.judge.complete_json", fake)
    score, reason = judge(
        "How many paid leave days does a full-time employee get?",
        "[1] Leave balance\nFull-time employees get 20 paid leave days.",
        "Full-time employees get 20 paid leave days [1].",
    )
    assert score == 0.9
    assert reason == "The 20 days are in the leave-balance passage."


def test_an_unsupported_claim_returns_the_low_score(monkeypatch):
    def fake(prompt, image=None, schema=None, model=None):
        return {"score": 0.2, "reason": "40 GEL is not in the sources."}

    monkeypatch.setattr("evals.judge.complete_json", fake)
    score, reason = judge("How much is a client meal reimbursed?", "sources", "A client meal is 400 GEL.")
    assert score == 0.2
    assert reason == "40 GEL is not in the sources."


def test_an_integer_score_and_its_reason_are_parsed(monkeypatch):
    def fake(prompt, image=None, schema=None, model=None):
        return {"score": 1, "reason": "Every sentence is in the standup passage."}

    monkeypatch.setattr("evals.judge.complete_json", fake)
    assert judge("When is standup?", "10:00", "Standup is at 10:00 [1].") == (
        1.0,
        "Every sentence is in the standup passage.",
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"reason": "the score field is missing"},
        {"score": "high", "reason": "not a number"},
        ["not", "a", "dict"],
        "not json",
    ],
)
def test_a_malformed_reply_scores_zero(monkeypatch, payload):
    monkeypatch.setattr("evals.judge.complete_json", lambda *args, **kwargs: payload)
    assert judge("q", "sources", "answer") == (0.0, "the judge's reply could not be read")


@pytest.mark.parametrize("score", [-0.01, 1.01, 2, float("nan"), float("inf"), True, False])
def test_a_score_outside_0_to_1_cannot_pass(monkeypatch, score):
    monkeypatch.setattr(
        "evals.judge.complete_json",
        lambda *args, **kwargs: {"score": score, "reason": "out of range"},
    )
    assert judge("q", "sources", "answer") == (0.0, "the judge's reply could not be read")


def test_the_cutoff_scores_stay_readable(monkeypatch):
    seen = {}

    def fake(prompt, image=None, schema=None, model=None):
        return {"score": seen["score"], "reason": "inside the range"}

    monkeypatch.setattr("evals.judge.complete_json", fake)
    for score in (0.0, 0.70, 1, 1.0):
        seen["score"] = score
        assert judge("q", "sources", "answer") == (float(score), "inside the range")


def test_answer_and_extract_call_shapes_keep_the_default_model(monkeypatch, tmp_path):
    """answer() passes (prompt, schema=...). extract() passes (prompt, image=..., schema=...)."""
    seen = _install_fake_client(monkeypatch, tmp_path, reported_model=None)
    schema = {"type": "object"}
    assert llm.complete_json("handbook question", schema=schema) == {"ok": True}
    assert seen["model"] == llm.CHAT_MODEL
    assert llm.complete_json("notice", image=b"jpeg-bytes", schema=schema) == {"ok": True}
    assert seen["model"] == llm.CHAT_MODEL


def test_an_unreadable_model_error_scores_zero(monkeypatch):
    def fake(prompt, image=None, schema=None, model=None):
        raise ValueError("the judge's reply could not be parsed")

    monkeypatch.setattr("evals.judge.complete_json", fake)
    assert judge("q", "sources", "answer") == (0.0, "the judge's reply could not be read")


def test_the_judge_sends_claude_the_schema_and_the_handbook_passages(monkeypatch):
    seen = {}

    def fake(prompt, image=None, schema=None, model=None):
        seen["prompt"] = prompt
        seen["schema"] = schema
        seen["model"] = model
        return {"score": 1.0, "reason": "supported"}

    monkeypatch.setattr("evals.judge.complete_json", fake)
    monkeypatch.setattr(llm, "get_client", lambda: (_ for _ in ()).throw(AssertionError("network")))
    question = "What time is the weekday standup?"
    sources = "[1] Standups\nThe team standup is at 10:00 on weekdays and lasts 15 minutes."
    answer = "The weekday standup is at 10:00 and lasts 15 minutes [1]."
    judge(question, sources, answer)
    assert seen["model"] == JUDGE_MODEL == "anthropic/claude-haiku-5.5"
    assert not JUDGE_MODEL.startswith("google/")
    assert seen["schema"] is SCORE_SCHEMA
    assert seen["schema"]["required"] == ["score", "reason"]
    assert question in seen["prompt"]
    assert sources in seen["prompt"]
    assert answer in seen["prompt"]
    assert "new employee" in RUBRIC
    assert "company handbook" in RUBRIC
    assert "That is not in the company documents." in RUBRIC


def _install_fake_client(monkeypatch, tmp_path, reported_model):
    seen = {}
    monkeypatch.setattr(llm, "OFFLINE", False)
    monkeypatch.setattr(llm, "LOG_PATH", tmp_path / "usage.jsonl")
    monkeypatch.setattr(llm, "get_client", lambda: (_ for _ in ()).throw(AssertionError("network")))

    class Message:
        content = '{"ok": true}'

    class Choice:
        message = Message()

    class Response:
        choices = [Choice()]
        model = reported_model
        usage = None

    class Completions:
        def create(self, **kwargs):
            seen.update(kwargs)
            return Response()

    class Chat:
        completions = Completions()

    class Client:
        chat = Chat()

    monkeypatch.setattr(llm, "client", Client())
    return seen


def test_complete_json_keeps_the_answering_model_when_model_is_omitted(monkeypatch, tmp_path):
    seen = _install_fake_client(monkeypatch, tmp_path, reported_model=None)
    assert llm.complete_json("hello", schema={"type": "object"}) == {"ok": True}
    assert seen["model"] == llm.CHAT_MODEL
    logged = json.loads((tmp_path / "usage.jsonl").read_text(encoding="utf-8"))
    assert logged["model"] == llm.CHAT_MODEL


def test_the_log_keeps_the_model_name_the_response_reports(monkeypatch, tmp_path):
    _install_fake_client(monkeypatch, tmp_path, reported_model="provider-reported-id")
    llm.complete_json("grade this", model=JUDGE_MODEL)
    logged = json.loads((tmp_path / "usage.jsonl").read_text(encoding="utf-8"))
    assert logged["model"] == "provider-reported-id"


def test_complete_json_sends_and_logs_an_explicit_judge_model(monkeypatch, tmp_path):
    seen = _install_fake_client(monkeypatch, tmp_path, reported_model=None)
    llm.complete_json("grade this", schema=SCORE_SCHEMA, model=JUDGE_MODEL)
    assert seen["model"] == JUDGE_MODEL
    assert seen["response_format"]["json_schema"]["schema"] is SCORE_SCHEMA
    logged = json.loads((tmp_path / "usage.jsonl").read_text(encoding="utf-8"))
    assert logged["model"] == JUDGE_MODEL
    assert logged["cost_usd"] == 0.0
