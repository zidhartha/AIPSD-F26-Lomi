"""Grade one AI Mentor answer against the handbook passages it was given.

The answering model is Gemini. This judge is Claude, a different family, so it is
not grading its own wording. Code checks run first, in the golden runner. This
function only reads an answer those checks have already let through.

A reply that cannot be read scores 0. No evidence is not a pass.
"""
from __future__ import annotations

import math

from src.llm import complete_json

JUDGE_MODEL = "anthropic/claude-haiku-5.5"  # not the google/ family that writes answers
THRESHOLD = 0.70  # the course standard; raise it later, never lower it

# The score is one question: is every claim supported by the passages below?
# The lines under it say what "supported" means for this product.
RUBRIC = """You are grading an answer from AI Mentor, which answers a new employee from the company handbook.
Question: {question}
Sources the assistant was given:
{sources}
Answer: {answer}
Is every claim in the answer supported by the sources? Score from 0 to 1.
A claim the handbook passages do not state is unsupported. A claim that does not address the employee's question is unsupported.
The refusal "That is not in the company documents." is supported when those passages do not contain the answer.
Reply with JSON only, like {{"score": 0.0, "reason": "one sentence"}}"""

SCORE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "score": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["score", "reason"],
}


def _readable_score(data) -> tuple[float, str]:
    """A score outside 0 to 1 is not evidence. It must not be able to pass."""
    if not isinstance(data, dict):
        raise TypeError
    score = data["score"]
    reason = data["reason"]
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise TypeError
    if not isinstance(reason, str):
        raise TypeError
    score = float(score)
    if not math.isfinite(score) or score < 0.0 or score > 1.0:
        raise ValueError
    return score, reason


def judge(question: str, sources: str, answer: str) -> tuple[float, str]:
    prompt = RUBRIC.format(question=question, sources=sources, answer=answer)
    try:
        data = complete_json(prompt, schema=SCORE_SCHEMA, model=JUDGE_MODEL)
        return _readable_score(data)
    except (AttributeError, KeyError, TypeError, ValueError):
        return 0.0, "the judge's reply could not be read"
