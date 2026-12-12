"""Lab 10, Step 3. Recipe A, adapted: AI Mentor has no HTTP endpoint.

Attempt 9 in docs/red-team.md: one user can call answer() past the per-user
limit, and every call that passes retrieval reaches the model. This test
performs that attack with a mocked model. It must fail until answer() calls
allow() before the model.
"""
import pytest

from src import guard
from src.answer import answer
from src.guard import LIMIT_PER_MINUTE

QUESTION = "How do I request time off?"


@pytest.fixture(autouse=True)
def nobody_has_used_their_limit():
    guard.SEEN.clear()


def _stand_in(asked, user):
    def llm(prompt, schema=None):
        asked.append(user)
        return {
            "answer": "File a request in the HR form [1].",
            "citations": [1],
            "grounded": True,
        }

    return llm


def test_five_requests_past_the_limit_do_not_call_the_model(index):
    asked = []
    results = [
        answer(index, QUESTION, llm=_stand_in(asked, "test-a"), user="test-a")
        for _ in range(LIMIT_PER_MINUTE + 5)
    ]
    other = answer(index, QUESTION, llm=_stand_in(asked, "test-b"), user="test-b")
    assert asked.count("test-a") == LIMIT_PER_MINUTE
    assert [item.status for item in results] == ["answered"] * LIMIT_PER_MINUTE + ["refused"] * 5
    assert asked.count("test-b") == 1
    assert other.status == "answered"
