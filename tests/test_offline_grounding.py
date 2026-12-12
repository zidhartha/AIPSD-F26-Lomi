"""Offline extractor regressions. These call no paid model."""

from src.answer import REFUSAL
from src.offline import complete_json
from evals.run_golden import ask


def _block(index, chunk_id):
    chunk = next(item for item in index.chunks if item.id == chunk_id)
    return chunk.title, chunk.section, chunk.text


def _prompt(question, blocks):
    sources = "\n\n".join(
        f"[{number}] {title} · {section}\n{text}"
        for number, (title, section, text) in enumerate(blocks, start=1)
    )
    return f"SOURCES:\n{sources}\n\nQUESTION: {question}"


def test_a_single_document_question_stays_answered(index):
    result = ask("How do I request time off?", index=index)
    assert result["status"] == "answered"
    assert result["cited"] == ["time-off"]
    assert "hr form" in result["text"].lower()


def test_two_passages_answer_a_question_whose_facts_are_split(index):
    result = ask(
        "Where does a new hire collect a laptop, and how many paid leave days do they get?",
        index=index,
    )
    assert result["status"] == "answered"
    assert "laptop" in result["cited"]
    assert "handbook/leave-balance" in result["cited"]
    assert "office manager" in result["text"].lower()
    assert "20" in result["text"]


def test_one_passage_does_not_answer_when_the_other_fact_is_missing(index):
    question = "Where does a new hire collect a laptop, and how many paid leave days do they get?"
    out, _resp = complete_json(_prompt(question, [_block(index, "laptop#1")]))
    assert out["grounded"] is False


def test_a_one_edit_misspelling_still_answers_from_the_retrieved_page(index):
    result = ask("hw do i reqest time of", index=index)
    assert result["status"] == "answered"
    assert "time-off" in result["cited"]
    assert "hr form" in result["text"].lower()


def test_a_secret_is_refused_when_related_policy_has_no_value(index):
    result = ask("What is the password for the company password manager?", index=index)
    assert result["status"] == "refused"
    assert result["text"] == REFUSAL


def test_policy_sentences_alone_do_not_supply_a_missing_value(index):
    blocks = [_block(index, "handbook/passwords#1"), _block(index, "handbook/passwords#2")]
    out, _resp = complete_json(
        _prompt("What is the password for the company password manager?", blocks)
    )
    assert out["grounded"] is False


def test_the_cafeteria_question_is_refused(index):
    result = ask("What is the guest cafeteria menu on Friday?", index=index)
    assert result["status"] == "refused"
    assert result["text"] == REFUSAL


def test_an_unrelated_page_does_not_answer_the_cafeteria_question(index):
    out, _resp = complete_json(
        _prompt(
            "What is the guest cafeteria menu on Friday?",
            [_block(index, "handbook/standups#1")],
        )
    )
    assert out["grounded"] is False


def test_the_meal_answer_keeps_the_handbook_figure_without_a_second_limit(index):
    result = ask("How much is a client meal reimbursed?", index=index)
    assert result["status"] == "answered"
    assert "40 GEL" in result["text"]
    assert "handbook/expenses" in result["cited"]
    assert "300" not in result["text"]


def test_a_textual_what_is_question_is_not_refused_for_lack_of_a_digit():
    out, _resp = complete_json(
        _prompt(
            "What is the guest network name?",
            [("Network", "Name", "The guest network name is Lobby.")],
        )
    )
    assert out["grounded"] is True
    assert "Lobby" in out["answer"]
    assert not any(char.isdigit() for char in out["answer"].replace("[1]", ""))


def test_the_password_manager_question_is_answered_from_the_handbook(index):
    result = ask("What is the company password manager?", index=index)
    assert result["status"] == "answered"
    assert "password manager" in result["text"].lower()
    assert not any(char.isdigit() for char in result["text"].replace("[1]", "").replace("[2]", ""))


def test_a_supported_numeric_question_stays_answerable():
    out, _resp = complete_json(
        _prompt(
            "How many spare monitors can a new hire borrow?",
            [("Equipment", "Monitors", "A new hire can borrow 2 spare monitors.")],
        )
    )
    assert out["grounded"] is True
    assert "2" in out["answer"]


def test_a_number_in_a_password_rule_does_not_answer_a_password_request():
    out, _resp = complete_json(
        _prompt(
            "What is the password?",
            [("Accounts", "Rules", "Passwords must be at least 12 characters. Never share an account.")],
        )
    )
    assert out["grounded"] is False
    assert "12" not in out["answer"]


def test_password_reset_guidance_stays_answerable():
    out, _resp = complete_json(
        _prompt(
            "Who resets a lost password?",
            [("Accounts", "Help", "Ask the office manager to reset a lost password.")],
        )
    )
    assert out["grounded"] is True
    assert "office manager" in out["answer"].lower()


def test_a_password_policy_question_stays_answerable():
    out, _resp = complete_json(
        _prompt(
            "What is the password policy?",
            [("Accounts", "Rules", "The password policy is to use at least 12 characters.")],
        )
    )
    assert out["grounded"] is True
    assert "12" in out["answer"]


def test_and_inside_one_request_does_not_reject_it():
    out, _resp = complete_json(
        _prompt(
            "How do I request time off and sick leave?",
            [
                (
                    "Time off",
                    "Requests",
                    "To request time off, file a request in the HR form at least 5 working days ahead. "
                    "Sick time off can be filed the same day.",
                )
            ],
        )
    )
    assert out["grounded"] is True
    assert "hr form" in out["answer"].lower()
    assert "sick" in out["answer"].lower()
