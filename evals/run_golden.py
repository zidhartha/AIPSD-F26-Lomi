"""Run the golden set, then the judge, and save the result.

    python -m src.index
    python -m evals.run_golden
    python -m evals.run_golden --no-judge
    MENTOR_OFFLINE=1 python -m evals.run_golden

Code checks run first. The judge reads an answer only after those checks pass,
and only when the question expects an answer. A refusal is decided by code.

Two numbers are both 0.70 and they are not the same check.
THRESHOLD in evals/judge.py is the cutoff for one judge score.
threshold in evals/golden.yaml is the share of questions that must pass.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from evals.judge import JUDGE_MODEL, THRESHOLD, judge
from src.answer import answer, format_sources
from src.index import load
from src.llm import CHAT_MODEL, OFFLINE, embed_model_name
from src.retrieve import hybrid

GOLDEN = Path("evals/golden.yaml")
RESULTS = Path("evals/results")
UNREADABLE = "the judge's reply could not be read"


def ask(question: str, k: int = 5, index=None) -> dict:
    """Send one question through AI Mentor and describe what came back.

    status    "answered" or "refused"
    text      the answer the employee would read
    cited     document ids the answer cites ([] if none)
    sources   the handbook passages the answering model was given, not the ids
    """
    index = load() if index is None else index
    hits = hybrid(index, question, k=k)
    result = answer(index, question, k=k, retrieve=lambda *_args, **_kwargs: hits)
    cited = []
    for source in getattr(result, "sources", None) or []:
        if isinstance(source, dict) and source.get("doc_id"):
            cited.append(source["doc_id"])
    text = getattr(result, "text", None)
    return {
        "status": getattr(result, "status", None),
        "text": text if isinstance(text, str) else "",
        "cited": cited,
        "sources": format_sources(hits),
        "reason": getattr(result, "reason", "") or "",
    }


_ask = ask


def score(item: dict, result: dict) -> tuple[bool, list[str]]:
    """The code checks: free, instant, the same every time. Every reason for a failure is kept."""
    if not isinstance(result, dict):
        return False, ["the product did not return an answer"]
    why = []
    status = result.get("status")
    if status != item.get("expect"):
        why.append(f"expected {item.get('expect')}, got {status}")
    if item.get("expect") == "answered":
        cited = result.get("cited")
        if not isinstance(cited, list):
            cited = []
        why += [f"did not cite {c}" for c in item.get("must_cite", []) if c not in cited]
        text = result.get("text")
        if not isinstance(text, str):
            text = ""
        why += [f"did not mention '{m}'" for m in item.get("must_mention", []) if m.lower() not in text.lower()]
        pattern = item.get("must_match")
        if pattern:
            try:
                matched = re.search(pattern, text) is not None
            except re.error:
                matched = False
            if not matched:
                why.append(f"did not match the pattern {pattern}")
    return (not why), why


def _format_judge_points(points: float) -> str:
    """Two decimals, unless those digits would hide a miss of the cutoff.

    0.40 stays 0.40. 0.695 and 0.699 stay below 0.70 on the page, because a
    failure message that says 0.70 looks like a pass.
    """
    places = 2
    if points < THRESHOLD and THRESHOLD - points < 0.01:
        places = 3
    rendered = f"{points:.{places}f}"
    while points < THRESHOLD and float(rendered) >= THRESHOLD and places < 8:
        places += 1
        rendered = f"{points:.{places}f}"
    return rendered


def _judge_failure(points, reason) -> str | None:
    """None means this score clears the judge cutoff. Anything else is a failure line."""
    if not isinstance(reason, str) or not reason:
        reason = UNREADABLE
    if isinstance(points, bool) or not isinstance(points, (int, float)) or not math.isfinite(points):
        return f"judge 0.00: {reason}"
    if points < THRESHOLD or points > 1.0:
        return f"judge {_format_judge_points(float(points))}: {reason}"
    return None


def passes(item: dict, result: dict, judge=judge) -> tuple[bool, list[str]]:
    ok, why = score(item, result)
    if ok and judge and item.get("expect") == "answered":
        try:
            points, reason = judge(item.get("question", ""), result.get("sources") or "", result.get("text") or "")
        except Exception:
            points, reason = 0.0, UNREADABLE
        failure = _judge_failure(points, reason)
        if failure:
            ok, why = False, [failure]
    return ok, why


def _gate_rate(report: dict):
    """The pass rate the gate compares. Rounding is for the printed line and the file."""
    rate = report.get("pass_rate_exact")
    if isinstance(rate, bool) or not isinstance(rate, (int, float)):
        rate = report.get("pass_rate")
    return rate


def exit_code(report: dict) -> int:
    """0 when the unrounded pass rate clears the golden threshold. Anything incomplete exits 1."""
    rate = _gate_rate(report)
    threshold = report.get("threshold")
    total = report.get("total")
    if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
        return 1
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate):
        return 1
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        return 1
    return 0 if rate >= threshold else 1


def _display_rate(exact: float, threshold) -> str:
    """Two decimals, matching the official summary, unless that would look like a pass."""
    rendered = f"{exact:.2f}"
    if _valid_threshold(threshold) and exact < float(threshold) <= float(rendered):
        for places in range(3, 8):
            rendered = f"{exact:.{places}f}"
            if float(rendered) < float(threshold):
                return rendered
    return rendered


def _valid_threshold(value) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and 0.0 <= float(value) <= 1.0
    )


def result_path(directory: Path, mode: str, k: int, now: datetime | None = None) -> Path:
    """One file per run. A second run in the same second gets a new name."""
    stamp = (now or datetime.now()).strftime("%Y-%m-%d-%H%M%S")
    candidate = directory / f"{stamp}-{mode}-k{k}.json"
    extra = 2
    while candidate.exists():
        candidate = directory / f"{stamp}-{mode}-k{k}-{extra}.json"
        extra += 1
    return candidate


def run(
    k: int = 5,
    ask=None,
    judge=judge,
    golden: Path | None = None,
    results_dir: Path | None = None,
) -> dict:
    spec_path = golden or GOLDEN
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        spec = {}
    items = spec.get("items")
    if not isinstance(items, list):
        items = []
    threshold = spec.get("threshold")
    threshold_ok = _valid_threshold(threshold)
    if ask is None:
        index = load()

        def product(question: str, _index=index, _k=k) -> dict:
            return _ask(question, k=_k, index=_index)
    else:
        product = ask
    rows = []
    for item in items:
        if not isinstance(item, dict):
            rows.append(
                {
                    "id": None,
                    "type": None,
                    "question": None,
                    "expect": None,
                    "pass": False,
                    "why": ["the golden item could not be read"],
                    "checks": ["the golden item could not be read"],
                    "status": None,
                    "answer": "",
                    "cited": [],
                    "sources": "",
                    "reason": "",
                    "judge_score": None,
                    "judge_reason": None,
                }
            )
            print("FAIL  ?")
            continue
        try:
            result = product(item.get("question", ""))
        except Exception as error:
            result = {
                "status": None,
                "text": "",
                "cited": [],
                "sources": "",
                "reason": f"the product could not answer ({type(error).__name__})",
            }
        if not isinstance(result, dict):
            result = {}
        recorded: dict = {}

        def watching(question, sources, answer, _judge=judge, _recorded=recorded):
            try:
                points, reason = _judge(question, sources, answer)
            except Exception:
                points, reason = 0.0, UNREADABLE
            _recorded["score"] = points
            _recorded["reason"] = reason
            return points, reason

        _checks_ok, checks = score(item, result)
        ok, why = passes(item, result, judge=watching if judge else None)
        rows.append(
            {
                "id": item.get("id"),
                "type": item.get("type"),
                "question": item.get("question"),
                "expect": item.get("expect"),
                "pass": ok,
                "why": why,
                "checks": checks,
                "status": result.get("status"),
                "answer": result.get("text") if isinstance(result.get("text"), str) else "",
                "cited": result.get("cited") if isinstance(result.get("cited"), list) else [],
                "sources": result.get("sources") if isinstance(result.get("sources"), str) else "",
                "reason": result.get("reason") if isinstance(result.get("reason"), str) else "",
                "judge_score": recorded.get("score"),
                "judge_reason": recorded.get("reason"),
            }
        )
        label = item.get("id") or "?"
        kind = item.get("type") or ""
        print(f"{'PASS' if ok else 'FAIL'}  {label}  {kind:<9}  {item.get('question')}")
        for line in why:
            print(f"        {line}")
    passed = sum(bool(row["pass"]) for row in rows)
    total = len(rows)
    if not threshold_ok:
        exact_rate = 0.0
        threshold = None
    elif total == 0:
        exact_rate = 0.0
    else:
        exact_rate = passed / total
    shown_rate = _display_rate(exact_rate, threshold) if threshold_ok else f"{exact_rate:.2f}"
    report = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "offline" if OFFLINE else "live",
        "chat_model": "offline/extractive" if OFFLINE else CHAT_MODEL,
        "embed_model": embed_model_name(),
        "k": k,
        "passed": passed,
        "total": total,
        "pass_rate": float(shown_rate),
        "pass_rate_exact": exact_rate,
        "threshold": threshold,
        "judge_model": JUDGE_MODEL if judge else None,
        "judge_threshold": THRESHOLD,
        "items": rows,
    }
    directory = results_dir or RESULTS
    directory.mkdir(parents=True, exist_ok=True)
    result_path(directory, report["mode"], k).write_text(
        json.dumps(report, indent=1) + "\n",
        encoding="utf-8",
    )
    shown = f"{threshold:.2f}" if threshold_ok else "missing"
    print(f"\n{passed}/{total} passed · pass rate {shown_rate} · threshold {shown}")
    return report


def selected_judge(no_judge: bool):
    """The real judge. --no-judge is the only way to turn it off."""
    if no_judge:
        return None
    return judge


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--no-judge", action="store_true")
    args = parser.parse_args()
    report = run(k=args.k, judge=selected_judge(args.no_judge))
    sys.exit(exit_code(report))
