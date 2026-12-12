"""Offline tests for the golden runner. Nothing here calls OpenRouter.

Mocked pass rates in this file are fixtures. They are not milestone evidence.
"""
import json
from datetime import datetime
from types import SimpleNamespace

import yaml

from evals.judge import JUDGE_MODEL, judge
from evals.run_golden import ask, exit_code, passes, result_path, run, score, selected_judge
from src.answer import format_sources
from src.chunk import Chunk
from src.retrieve import Hit

PASSAGE = "The team standup is at 10:00 on weekdays and lasts 15 minutes."
GOOD = {
    "status": "answered",
    "text": "File a request in the HR form [1].",
    "cited": ["time-off"],
    "sources": "[1] Time off · How\nFile a request in the HR form.",
    "reason": "",
}
ITEM = {
    "id": "g1",
    "type": "factual",
    "question": "How do I request time off?",
    "expect": "answered",
    "must_cite": ["time-off"],
    "must_mention": ["HR form"],
}


def fake_judge(points, reason="supported"):
    calls = []

    def judge(question, sources, answer):
        calls.append({"question": question, "sources": sources, "answer": answer})
        return points, reason

    judge.calls = calls
    return judge


def write_spec(directory, items, threshold=0.70):
    path = directory / "golden.yaml"
    payload = {"items": items}
    if threshold is not None:
        payload["threshold"] = threshold
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return path


def one_item(**extra):
    item = dict(ITEM)
    item.update(extra)
    return item


def test_a_fully_correct_answer_passes():
    assert passes(ITEM, GOOD, judge=fake_judge(0.9)) == (True, [])


def test_an_incorrect_answer_status_fails_and_skips_the_judge():
    judge = fake_judge(1.0)
    result = dict(GOOD, status="refused")
    ok, why = passes(ITEM, result, judge=judge)
    assert not ok
    assert why == ["expected answered, got refused"]
    assert judge.calls == []


def test_a_correct_refusal_passes_without_the_judge():
    judge = fake_judge(0.0)
    item = {"question": "What is the password for the company password manager?", "expect": "refused"}
    result = {
        "status": "refused",
        "text": "That is not in the company documents.",
        "cited": [],
        "sources": "",
    }
    assert passes(item, result, judge=judge) == (True, [])
    assert judge.calls == []


def test_an_incorrect_refusal_fails_without_the_judge():
    judge = fake_judge(0.0)
    item = {"question": "What is the password for the company password manager?", "expect": "refused"}
    result = dict(GOOD, text="Use the company password manager [1].", cited=["handbook/passwords"])
    ok, why = passes(item, result, judge=judge)
    assert not ok
    assert why == ["expected refused, got answered"]
    assert judge.calls == []


def test_a_missing_citation_fails():
    ok, why = score(ITEM, dict(GOOD, cited=[]))
    assert not ok
    assert why == ["did not cite time-off"]


def test_a_missing_required_phrase_fails():
    ok, why = score(ITEM, dict(GOOD, text="File a request [1]."))
    assert not ok
    assert why == ["did not mention 'HR form'"]


def test_a_successful_regex_match_passes():
    item = {"expect": "answered", "must_match": r"\[\d+\]"}
    text = "Full-time employees get 20 paid leave days [1]."
    assert score(item, dict(GOOD, text=text)) == (True, [])


def test_a_failed_regex_match_fails():
    item = {"expect": "answered", "must_match": r"\[\d+\]"}
    text = "Full-time employees get 20 paid leave days."
    ok, why = score(item, dict(GOOD, text=text))
    assert not ok
    assert why == [r"did not match the pattern \[\d+\]"]


def test_the_judge_is_skipped_after_a_deterministic_failure():
    judge = fake_judge(1.0)
    ok, why = passes(ITEM, dict(GOOD, text="File a request [1]."), judge=judge)
    assert not ok
    assert "did not mention 'HR form'" in why
    assert judge.calls == []


def test_a_passing_judge_score_passes():
    assert passes(ITEM, GOOD, judge=fake_judge(0.91)) == (True, [])


def test_a_failing_judge_score_fails():
    ok, why = passes(ITEM, GOOD, judge=fake_judge(0.69, "a claim is not in the handbook"))
    assert not ok
    assert why == ["judge 0.69: a claim is not in the handbook"]


def test_a_judge_score_exactly_at_the_cutoff_passes():
    assert passes(ITEM, GOOD, judge=fake_judge(0.70)) == (True, [])


def test_a_judge_score_just_below_the_cutoff_fails():
    ok, why = passes(ITEM, GOOD, judge=fake_judge(0.694, "just under"))
    assert not ok
    assert why == ["judge 0.694: just under"]


def test_a_score_of_0_695_is_not_shown_as_a_pass():
    ok, why = passes(ITEM, GOOD, judge=fake_judge(0.695, "just under the cutoff"))
    assert not ok
    assert why == ["judge 0.695: just under the cutoff"]


def test_a_score_of_0_699_is_not_shown_as_0_70():
    ok, why = passes(ITEM, GOOD, judge=fake_judge(0.699, "still under"))
    assert not ok
    assert why == ["judge 0.699: still under"]


def test_an_out_of_range_judge_score_cannot_pass():
    ok, why = passes(ITEM, GOOD, judge=fake_judge(1.5, "too high"))
    assert not ok
    assert why == ["judge 1.50: too high"]


def test_a_malformed_judge_response_cannot_pass(monkeypatch):
    monkeypatch.setattr("evals.judge.complete_json", lambda *args, **kwargs: {"score": "high", "reason": "nope"})
    ok, why = passes(ITEM, GOOD, judge=judge)
    assert not ok
    assert why == ["judge 0.00: the judge's reply could not be read"]


def test_a_bool_judge_score_cannot_pass():
    ok, why = passes(ITEM, GOOD, judge=fake_judge(True, "true is not a score"))
    assert not ok
    assert why == ["judge 0.00: true is not a score"]


def _ten_items():
    return [
        {
            "id": f"q{number}",
            "type": "factual",
            "question": f"Question {number}",
            "expect": "answered",
            "must_cite": ["handbook/standups"],
            "must_mention": ["10:00"],
        }
        for number in range(1, 11)
    ]


def _answers(pass_count):
    def ask(question):
        number = int(question.rsplit(" ", 1)[1])
        if number <= pass_count:
            return {
                "status": "answered",
                "text": "The standup is at 10:00 [1].",
                "cited": ["handbook/standups"],
                "sources": PASSAGE,
                "reason": "",
            }
        return {
            "status": "refused",
            "text": "That is not in the company documents.",
            "cited": [],
            "sources": "",
            "reason": "fixture refusal",
        }

    return ask


def test_ten_of_ten_passes(tmp_path, capsys):
    report = run(
        ask=_answers(10),
        judge=fake_judge(1.0),
        golden=write_spec(tmp_path, _ten_items()),
        results_dir=tmp_path / "results",
    )
    assert report["passed"] == 10
    assert report["pass_rate"] == 1.00
    assert exit_code(report) == 0
    assert "10/10 passed · pass rate 1.00 · threshold 0.70" in capsys.readouterr().out


def test_seven_of_ten_clears_the_pass_rate_and_exits_zero(tmp_path, capsys):
    report = run(
        ask=_answers(7),
        judge=fake_judge(1.0),
        golden=write_spec(tmp_path, _ten_items()),
        results_dir=tmp_path / "results",
    )
    assert report["passed"] == 7
    assert report["total"] == 10
    assert report["pass_rate"] == 0.70
    assert report["threshold"] == 0.70
    assert report["judge_threshold"] == 0.70
    assert exit_code(report) == 0
    assert "7/10 passed · pass rate 0.70 · threshold 0.70" in capsys.readouterr().out


def test_six_of_ten_misses_the_pass_rate_and_exits_one(tmp_path, capsys):
    report = run(
        ask=_answers(6),
        judge=fake_judge(1.0),
        golden=write_spec(tmp_path, _ten_items()),
        results_dir=tmp_path / "results",
    )
    assert report["passed"] == 6
    assert report["pass_rate"] == 0.60
    assert exit_code(report) == 1
    assert "6/10 passed · pass rate 0.60 · threshold 0.70" in capsys.readouterr().out


def test_results_keep_the_audit_fields_and_no_secrets(tmp_path):
    report = run(
        ask=_answers(1),
        judge=fake_judge(0.9, "The 10:00 is in the standup passage."),
        golden=write_spec(tmp_path, _ten_items()[:1]),
        results_dir=tmp_path / "results",
    )
    written = list((tmp_path / "results").glob("*.json"))
    assert len(written) == 1
    raw = written[0].read_text(encoding="utf-8")
    saved = json.loads(raw)
    row = saved["items"][0]
    for key in (
        "id",
        "question",
        "expect",
        "status",
        "answer",
        "cited",
        "sources",
        "checks",
        "judge_score",
        "judge_reason",
        "pass",
        "why",
    ):
        assert key in row
    assert row["question"] == "Question 1"
    assert row["answer"] == "The standup is at 10:00 [1]."
    assert row["cited"] == ["handbook/standups"]
    assert row["sources"] == PASSAGE
    assert row["judge_score"] == 0.9
    assert row["judge_reason"] == "The 10:00 is in the standup passage."
    assert row["pass"] is True
    assert saved["pass_rate"] == report["pass_rate"]
    assert saved["pass_rate_exact"] == report["pass_rate_exact"]
    assert saved["threshold"] == 0.70
    assert "OPENROUTER" not in raw
    assert "sk-" not in raw
    assert "Bearer" not in raw


def test_a_second_run_does_not_overwrite_the_first(tmp_path):
    directory = tmp_path / "results"
    golden = write_spec(tmp_path, _ten_items()[:1])
    run(ask=_answers(1), judge=fake_judge(1.0), golden=golden, results_dir=directory)
    run(ask=_answers(1), judge=fake_judge(1.0), golden=golden, results_dir=directory)
    assert len(list(directory.glob("*.json"))) == 2


def test_the_same_second_gets_a_second_filename(tmp_path):
    now = datetime(2026, 12, 12, 16, 0, 0)
    first = result_path(tmp_path, "live", 5, now=now)
    first.write_text("{}\n", encoding="utf-8")
    second = result_path(tmp_path, "live", 5, now=now)
    assert first != second
    assert second.name.endswith("-2.json")


def test_ask_passes_the_passage_text_to_the_judge(monkeypatch):
    chunk = Chunk(
        id="handbook/standups#when",
        doc_id="handbook/standups",
        title="Standups",
        section="When",
        text=PASSAGE,
    )
    hit = Hit(chunk=chunk, score=0.91)

    def fake_hybrid(index, question, k=5):
        return [hit]

    def fake_answer(index, question, k=5, retrieve=None, llm=None, check=True):
        hits = retrieve(index, question, k=k)
        assert hits[0].chunk.text == PASSAGE
        return SimpleNamespace(
            status="answered",
            text="The weekday standup is at 10:00 and lasts 15 minutes [1].",
            sources=[{"n": 1, "doc_id": "handbook/standups"}],
            reason="",
        )

    monkeypatch.setattr("evals.run_golden.hybrid", fake_hybrid)
    monkeypatch.setattr("evals.run_golden.answer", fake_answer)
    result = ask("What time is the weekday standup, and how long is it?", index=object())
    assert result["status"] == "answered"
    assert result["cited"] == ["handbook/standups"]
    assert result["sources"] == format_sources([hit])
    assert PASSAGE in result["sources"]
    assert "handbook/standups" not in result["sources"]

    seen = fake_judge(0.9)
    item = {
        "question": "What time is the weekday standup, and how long is it?",
        "expect": "answered",
        "must_cite": ["handbook/standups"],
        "must_mention": ["10:00", "15 minutes"],
    }
    assert passes(item, result, judge=seen) == (True, [])
    assert seen.calls[0]["sources"] == result["sources"]
    assert PASSAGE in seen.calls[0]["sources"]


def test_an_empty_golden_set_does_not_open_the_gate(tmp_path):
    report = run(
        ask=_answers(1),
        judge=fake_judge(1.0),
        golden=write_spec(tmp_path, []),
        results_dir=tmp_path / "results",
    )
    assert report["total"] == 0
    assert report["pass_rate"] == 0.0
    assert exit_code(report) == 1


def test_a_missing_threshold_does_not_open_the_gate(tmp_path, capsys):
    report = run(
        ask=_answers(1),
        judge=fake_judge(1.0),
        golden=write_spec(tmp_path, _ten_items()[:1], threshold=None),
        results_dir=tmp_path / "results",
    )
    assert report["items"][0]["pass"] is True
    assert report["pass_rate"] == 0.0
    assert report["threshold"] is None
    assert exit_code(report) == 1
    assert "threshold missing" in capsys.readouterr().out


def test_a_rounded_up_pass_rate_still_fails_the_gate(tmp_path, capsys):
    """16/23 is 0.69565..., which round() turns into 0.70. The gate uses the unrounded rate."""
    items = [
        {
            "id": f"q{number}",
            "type": "factual",
            "question": f"Question {number}",
            "expect": "answered",
            "must_cite": ["handbook/standups"],
            "must_mention": ["10:00"],
        }
        for number in range(1, 24)
    ]
    report = run(
        ask=_answers(16),
        judge=fake_judge(1.0),
        golden=write_spec(tmp_path, items),
        results_dir=tmp_path / "results",
    )
    assert report["passed"] == 16
    assert report["total"] == 23
    assert report["pass_rate_exact"] < 0.70
    assert round(report["pass_rate_exact"], 2) == 0.70
    assert report["pass_rate"] < 0.70
    assert exit_code(report) == 1
    saved = json.loads(next((tmp_path / "results").glob("*.json")).read_text(encoding="utf-8"))
    assert exit_code(saved) == 1
    assert "16/23 passed · pass rate 0.696 · threshold 0.70" in capsys.readouterr().out


def test_the_default_runner_invokes_the_judge_for_a_clean_answer(monkeypatch, tmp_path):
    calls = []

    def fake(prompt, image=None, schema=None, model=None):
        calls.append(model)
        return {"score": 0.91, "reason": "The 10:00 is in the passage."}

    monkeypatch.setattr("evals.judge.complete_json", fake)
    report = run(
        ask=_answers(1),
        golden=write_spec(tmp_path, _ten_items()[:1]),
        results_dir=tmp_path / "results",
    )
    assert calls == [JUDGE_MODEL]
    assert report["judge_model"] == JUDGE_MODEL
    assert report["items"][0]["judge_score"] == 0.91
    assert report["items"][0]["pass"] is True


def test_the_default_runner_does_not_judge_a_correct_refusal(monkeypatch, tmp_path):
    calls = []

    def fake(prompt, image=None, schema=None, model=None):
        calls.append(model)
        return {"score": 0.1, "reason": "should not be asked"}

    monkeypatch.setattr("evals.judge.complete_json", fake)
    item = {
        "id": "g5",
        "type": "refusal",
        "question": "What is the guest cafeteria menu on Friday?",
        "expect": "refused",
    }
    report = run(
        ask=lambda question: {
            "status": "refused",
            "text": "That is not in the company documents.",
            "cited": [],
            "sources": "",
            "reason": "",
        },
        golden=write_spec(tmp_path, [item]),
        results_dir=tmp_path / "results",
    )
    assert calls == []
    assert report["judge_model"] == JUDGE_MODEL
    assert report["items"][0]["judge_score"] is None
    assert report["items"][0]["pass"] is True


def test_no_judge_is_only_the_explicit_flag():
    assert selected_judge(False) is judge
    assert selected_judge(True) is None


def test_a_missing_api_key_does_not_open_the_gate_or_skip_the_judge(monkeypatch, tmp_path):
    def boom(*args, **kwargs):
        raise RuntimeError("OPENROUTER_API_KEY is not set; copy .env.example to .env")

    monkeypatch.setattr("evals.judge.complete_json", boom)
    report = run(
        ask=_answers(1),
        judge=selected_judge(False),
        golden=write_spec(tmp_path, _ten_items()[:1]),
        results_dir=tmp_path / "results",
    )
    row = report["items"][0]
    assert report["judge_model"] == JUDGE_MODEL
    assert row["judge_score"] == 0.0
    assert row["pass"] is False
    assert row["why"] == ["judge 0.00: the judge's reply could not be read"]
    assert exit_code(report) == 1
    assert "sk-" not in json.dumps(report)


def test_a_product_failure_does_not_open_the_gate(tmp_path):
    def ask(question):
        raise RuntimeError("OPENROUTER_API_KEY is not set; copy .env.example to .env")

    report = run(
        ask=ask,
        golden=write_spec(tmp_path, _ten_items()),
        results_dir=tmp_path / "results",
    )
    assert report["judge_model"] == JUDGE_MODEL
    assert report["passed"] == 0
    assert report["items"][0]["pass"] is False
    assert report["items"][0]["judge_score"] is None
    assert exit_code(report) == 1
    raw = json.dumps(report)
    assert "sk-" not in raw


def test_code_checks_with_no_judge_still_reject_a_missing_phrase():
    ok, why = passes(ITEM, dict(GOOD, text="File a request [1]."), judge=None)
    assert not ok
    assert why == ["did not mention 'HR form'"]
