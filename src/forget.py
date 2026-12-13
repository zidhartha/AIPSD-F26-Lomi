"""Retention and deletion for the three logs.

Stored about a person:
- logs/answers.jsonl stores the question text. It has no user id.
- logs/usage.jsonl stores model name, token counts, cost, and latency. It has no question and no user id.
- logs/tools.jsonl stores the tool name, its arguments, and a hash of the caller when one was given. It does not store the raw id.

Retention is RETENTION_DAYS. Writing a new record rewrites that file and drops lines whose timestamp is older than 30 days. A line with no readable timestamp is kept until deletion.

Deletion is the whole of each log, not one user. answers.jsonl and usage.jsonl cannot be split by person, and the tool-log hash cannot be matched to a person from this command.

    python -m src.forget

That empties the three files on disk. Copies of answers.jsonl and usage.jsonl already committed, including 0a326ca, stay in git history. tools.jsonl is gitignored and is not in that history. This command does not rewrite git history.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

RETENTION_DAYS = 30


def log_paths() -> list[Path]:
    return [
        Path(os.environ.get("MENTOR_ANSWER_LOG", "logs/answers.jsonl")),
        Path(os.environ.get("MENTOR_USAGE_LOG", "logs/usage.jsonl")),
        Path(os.environ.get("AIMENTOR_TOOL_LOG", "logs/tools.jsonl")),
    ]


def _stamp(line: str) -> datetime | None:
    try:
        record = json.loads(line)
        raw = record.get("ts")
        if not isinstance(raw, str):
            return None
        stamp = datetime.fromisoformat(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def _fresh(path: Path, now: datetime) -> list[str]:
    if not path.exists():
        return []
    cutoff = now - timedelta(days=RETENTION_DAYS)
    kept = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        stamp = _stamp(line)
        if stamp is None or stamp >= cutoff:
            kept.append(line)
    return kept


def append_log(path: Path, record: dict, now: datetime | None = None) -> None:
    """Write one record and drop entries older than RETENTION_DAYS from this file."""
    moment = now or datetime.now(timezone.utc)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = _fresh(path, moment)
    lines.append(json.dumps(record))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def forget(paths: list[Path] | None = None) -> dict[str, int]:
    """Delete every record in the three logs. Returns how many lines each file held."""
    removed = {}
    for path in paths if paths is not None else log_paths():
        count = 0
        if path.exists():
            count = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
            path.write_text("", encoding="utf-8")
        removed[path.name] = count
    return removed


if __name__ == "__main__":
    for name, count in forget().items():
        print(f"{name} {count}")
