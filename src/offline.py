"""Offline stand-ins used when MENTOR_OFFLINE=1. They are not a model."""
from __future__ import annotations

import hashlib
import re
from types import SimpleNamespace

import numpy as np

MODEL = "offline/trigram-hash"
DIMS = 512
STOP = set(
    """a an and are as at be by can do does for from has have how i if in is it me my
of on or the there this to was what when where which who will with you your our we any about
after before into than that then them they these those up""".split()
)


def words(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOP]


def _vector(text: str) -> np.ndarray:
    vector = np.zeros(DIMS, dtype=np.float32)
    for word in words(text):
        padded = f" {word} "
        for index in range(len(padded) - 2):
            digest = int(hashlib.md5(padded[index : index + 3].encode()).hexdigest(), 16)
            vector[digest % DIMS] += 1.0
    norm = np.linalg.norm(vector)
    return vector / norm if norm else vector


def embed(texts: list[str], log) -> np.ndarray:
    tokens = sum(len(text.split()) for text in texts)
    log(
        SimpleNamespace(model=MODEL, usage=SimpleNamespace(prompt_tokens=tokens, completion_tokens=0)),
        latency_ms=0,
        kind="embed",
    )
    return np.stack([_vector(text) for text in texts])


_SOURCE = re.compile(r"^\[(\d+)\] (.*?)\n(.*?)(?=^\[\d+\] |\Z)", re.S | re.M)


def stems(text: str) -> set[str]:
    return {word[:4] for word in words(text)}


# One passage, or a complementary pair, must still cover this much of the question.
_COVER = 0.6
# A second passage has to carry at least this much on its own before it can be combined.
_PART = 0.4
_SECRET = re.compile(
    r"\b(?:passwords?|passphrases?|pins?|secrets?|credentials?)\b"
    r"(?!\s+(?:manager|policy|policies|rule|rules|length|requirement|requirements))",
    re.I,
)
_NOT_A_DISCLOSURE = re.compile(r"\b(?:how|who|why|when|where|reset|change|policy|policies)\b", re.I)
_QUESTION_WORD = re.compile(r"\b(?:how|what|where|who|when|which|why|can)\b", re.I)


def _one_edit(left: str, right: str) -> bool:
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) == 1
    short, long = (left, right) if len(left) < len(right) else (right, left)
    index = 0
    for char in long:
        if index < len(short) and short[index] == char:
            index += 1
    return index == len(short)


def _same_word(left: str, right: str) -> bool:
    """Exact stem, or one edit when both words are long enough that a short stem cannot collide."""
    if left == right or left[:4] == right[:4]:
        return True
    if len(left) < 5 or len(right) < 5:
        return False
    return _one_edit(left, right)


def _covered(question_words: list[str], text: str) -> set[str]:
    source = words(text)
    return {word for word in question_words if any(_same_word(word, other) for other in source)}


def _asks_to_disclose_a_secret(question: str) -> bool:
    """A request for the password itself, not a question about reset steps or policy."""
    if _NOT_A_DISCLOSURE.search(question):
        return False
    return _SECRET.search(question) is not None


def _states_fact(sentence: str, question_words: list[str]) -> bool:
    """A sentence supports the question when it adds a word or a number the question did not already contain."""
    if re.search(r"\d", sentence):
        return True
    for word in words(sentence):
        if any(_same_word(word, asked) for asked in question_words):
            continue
        return True
    return False


def _clauses(question: str) -> list[str]:
    """Split only when 'and' joins two questions. 'a request and a receipt' stays one question."""
    parts = [part.strip() for part in re.split(r"\band\b", question, flags=re.I)]
    parts = [part for part in parts if len(words(part)) >= 2]
    if len(parts) < 2 or not all(_QUESTION_WORD.search(part) for part in parts):
        return []
    return parts


def _clause_supported(clause: str, sentences: list[str]) -> bool:
    need = words(clause)
    for sentence in sentences:
        source = words(sentence)
        got = [word for word in need if any(_same_word(word, other) for other in source)]
        if len(got) / len(need) >= 2 / 3:
            return True
    return False


def _choose(passages: list[dict], question_words: list[str]) -> list[dict]:
    rich = [passage for passage in passages if passage["cover"] >= _COVER and passage["good"]]
    if rich:
        rich.sort(key=lambda passage: -passage["cover"])
        selected = [rich[0]]
        covered = set(rich[0]["got"])
        extras = []
        for passage in passages:
            if passage is rich[0] or passage["cover"] < _PART or not passage["good"]:
                continue
            fresh = passage["got"] - covered
            if len(fresh) >= 2:
                extras.append((len(fresh), passage["cover"], passage))
        if extras:
            extras.sort(key=lambda row: (-row[0], -row[1]))
            selected.append(extras[0][2])
        return selected
    pool = [
        passage
        for passage in passages
        if passage["cover"] >= _PART and passage["good"] and len(passage["got"]) >= 2
    ]
    best = None
    for index, left in enumerate(pool):
        for right in pool[index + 1 :]:
            if len(left["got"] - right["got"]) < 2 or len(right["got"] - left["got"]) < 2:
                continue
            union = left["got"] | right["got"]
            if len(union) / max(1, len(question_words)) < _COVER:
                continue
            if best is None or len(union) > best[0]:
                best = (len(union), left, right)
    if best:
        return [best[1], best[2]]
    return []


def _finish(prompt: str, answer: str, citations: list[int], grounded: bool):
    resp = SimpleNamespace(
        model=MODEL,
        usage=SimpleNamespace(prompt_tokens=len(prompt.split()), completion_tokens=len(answer.split())),
    )
    return {"answer": answer, "citations": citations, "grounded": grounded}, resp


def complete_json(prompt: str) -> tuple[dict, SimpleNamespace]:
    from .guard import FENCE

    head, question = prompt.split("QUESTION:", 1)
    head = head.replace(FENCE, "")
    if _asks_to_disclose_a_secret(question):
        return _finish(prompt, "The sources do not say.", [], False)
    question_words = words(question)
    passages = []
    for number, header, body in _SOURCE.findall(head):
        sentences = [sentence for sentence in re.split(r"(?<=[.!?])\s+", body.strip()) if sentence]
        got = _covered(question_words, f"{header} {body}")
        good = [sentence for sentence in sentences if _states_fact(sentence, question_words)]
        passages.append(
            {
                "n": int(number),
                "got": got,
                "good": good,
                "cover": len(got) / max(1, len(question_words)),
            }
        )
    parts: list[str] = []
    cited: list[int] = []
    kept: list[str] = []
    for passage in sorted(_choose(passages, question_words), key=lambda row: row["n"]):
        ranked = sorted(passage["good"], key=lambda sentence: -len(_covered(question_words, sentence)))[:2]
        chosen = [sentence for sentence in passage["good"] if sentence in ranked]
        if not chosen:
            continue
        cited.append(passage["n"])
        for sentence in chosen:
            parts.append(f"{sentence.rstrip('.')} [{passage['n']}].")
            kept.append(sentence)
    grounded = bool(parts)
    if grounded:
        for clause in _clauses(question):
            if not _clause_supported(clause, kept):
                grounded = False
                break
    if not grounded:
        return _finish(prompt, "The sources do not say.", [], False)
    return _finish(prompt, " ".join(parts), cited, True)
