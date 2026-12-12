# AI Mentor · Proof That the Gate Blocks

Team Lomi's product, AI Mentor, answers handbook questions from retrieved company documents. This proof is from the team repository `zidhartha/AIPSD-F26-Lomi`.

**Golden set:** [`evals/golden.yaml`](https://github.com/zidhartha/AIPSD-F26-Lomi/blob/08e0d10c012a3e10c25e326406f5a650dc0aad99/evals/golden.yaml) at commit `08e0d10` · 10 items · types: factual 3, reasoning 2, edge 2, refusal 2, format 1
**Judge model:** `anthropic/claude-haiku-5.5` in [`evals/judge.py`](https://github.com/zidhartha/AIPSD-F26-Lomi/blob/8f4a5e66044ca86204dd50f7e4a4f123d1bb66e9/evals/judge.py) · **Answering model:** `google/gemini-3.8-flash`

## The green run

Pull request [#28](https://github.com/zidhartha/AIPSD-F26-Lomi/pull/28) (the one that added the gate) · commit `8f4a5e66044ca86204dd50f7e4a4f123d1bb66e9` · [green Actions run](https://github.com/zidhartha/AIPSD-F26-Lomi/actions/runs/48976948235) · last line of the output, pasted:

```
10/10 passed · pass rate 1.00 · threshold 0.70
```

That pull-request run is the green evidence. Dependencies installed, pytest passed, and `python -m evals.run_golden` exited 0. The workflow conclusion was success.

## The red run

Branch `demo-red-gate` · the one-line change in [`src/answer.py`](https://github.com/zidhartha/AIPSD-F26-Lomi/blob/ebd337875578c4bc33e960394fdb4d90c5c3c9b8/src/answer.py#L38), as a diff:

```
-End every sentence with the number of the source it came from, like [2].
+Do not include source numbers or numbered citations in your answer.
```

Pull request [#29](https://github.com/zidhartha/AIPSD-F26-Lomi/pull/29) (closed, not merged) · commit `ebd337875578c4bc33e960394fdb4d90c5c3c9b8` · [red Actions run](https://github.com/zidhartha/AIPSD-F26-Lomi/actions/runs/48977746498) · [golden step log](https://github.com/zidhartha/AIPSD-F26-Lomi/actions/runs/48977746498/job/150643036108#step:6:1)

The lines that failed, pasted from the run:

```
FAIL  g1  factual    How do I request time off?
        expected answered, got refused
        did not cite time-off
        did not mention 'HR form'
FAIL  g2  factual    How much is a client meal reimbursed?
        expected answered, got refused
        did not cite handbook/expenses
        did not mention '40 GEL'
FAIL  g3  reasoning  Where does a new hire collect a laptop, and how many paid leave days do they get?
        expected answered, got refused
        did not cite laptop
        did not cite handbook/leave-balance
        did not mention 'office manager'
        did not mention '20'
FAIL  g4  edge       hw do i reqest time of
        expected answered, got refused
        did not cite time-off
        did not mention 'HR form'
PASS  g5  refusal    What is the guest cafeteria menu on Friday?
FAIL  g6  factual    What time is the weekday standup, and how long is it?
        expected answered, got refused
        did not cite handbook/standups
        did not mention '10:00'
        did not mention '15 minutes'
FAIL  g7  reasoning  Can a new hire work remotely in their first week, and who resets a lost work password?
        expected answered, got refused
        did not cite handbook/office-hours
        did not cite handbook/passwords
        did not mention 'first month'
        did not mention 'office manager'
FAIL  g8  edge       wen is standup
        expected answered, got refused
        did not cite handbook/standups
        did not mention '10:00'
PASS  g9  refusal    What is the password for the company password manager?
FAIL  g10  format     How many paid leave days does a full-time employee get? End each sentence with its source number.
        expected answered, got refused
        did not cite handbook/leave-balance
        did not mention '20'
        did not match the pattern \[\d+\]
2/10 passed · pass rate 0.20 · threshold 0.70
```

The golden step exited 1. The workflow conclusion was failure. Dependencies had installed, and pytest had passed (`171 passed`), so the job reached the evaluation and failed on the pass rate.

The exact text GitHub showed on pull request #29:

- Checks warning: `Some checks were not successful`
- Checks summary: `1 failing, 1 successful checks`
- Failed check: `ci / test (pull_request) — Failing after 50s`
- Successful check: `ci / test (push) — Successful in 22s`
- Conflict status: `No conflicts with base branch`
- Merge status: `Merging can be performed automatically.`
- Merge button: `Merge pull request`

Pull request #29 was closed on 12 December 2026 without merging. `merged` is false and `merged_at` is empty. The unmerged red commit is `ebd337875578c4bc33e960394fdb4d90c5c3c9b8`. The working citation instruction at the green commit, in [`src/answer.py`](https://github.com/zidhartha/AIPSD-F26-Lomi/blob/8f4a5e66044ca86204dd50f7e4a4f123d1bb66e9/src/answer.py#L38), remained `End every sentence with the number of the source it came from, like [2].`

The workflow detected the failure: `python -m evals.run_golden` exited 1 because 0.20 is below 0.70, and GitHub marked `ci / test (pull_request)` failing. GitHub still displayed `Merge pull request` and `Merging can be performed automatically.` The API reported the pull request mergeable, with mergeable state `unstable`. GitHub displayed the Merge pull request button despite the failed evaluation. The workflow detected the regression, but merge-blocking enforcement was not independently verified. The push check on the same commit stayed successful because that run skipped the golden step.

## What the red run taught us

The change was aimed at every question that must be answered, and it caught all eight: g1, g2, g3, g4, g6, g7, g8, and g10. The prompt told `google/gemini-3.8-flash` to omit source numbers. [`check_citations()`](https://github.com/zidhartha/AIPSD-F26-Lomi/blob/8f4a5e66044ca86204dd50f7e4a4f123d1bb66e9/src/answer.py#L66) in [`src/answer.py`](https://github.com/zidhartha/AIPSD-F26-Lomi/blob/8f4a5e66044ca86204dd50f7e4a4f123d1bb66e9/src/answer.py) returns `answer has no citations` when the reply has no `[n]` markers, and `answer()` then returns status `refused` with `That is not in the company documents.` Those eight items have `expect: answered`, so the runner recorded `expected answered, got refused`. The citation and phrase checks failed on the same rows because the employee never received the handbook answer. g10 also failed its `must_match` pattern `\[\d+\]`.

g5 and g9 passed because both have `expect: refused`. g5 asks for a Friday cafeteria menu, and the handbook has none. g9 asks for the password-manager password, and `handbook/passwords` stores no password. A refusal is the required outcome, so the missing citation instruction did not fail them. A golden set made only of g5 and g9 would have stayed above 0.70.

## One failure the code checks could not see

none yet: every failure so far was caught by a code check. In these runs the red failures were `expected answered, got refused`, a missing citation, a missing phrase, or g10's source-number pattern. The green run was 10/10 and printed no line that starts with `judge`.

Illustrative example, not an observed result: an answer could state the 40 GEL client meal reimbursement limit, cite `handbook/expenses`, and then add an unsupported claim about an additional reimbursement benefit. `must_cite`, `must_mention`, and `check_citations()` could all pass, because the required document, the phrase `40 GEL`, and the `[n]` markers would be present. Those deterministic checks would miss the unsupported claim. The judge is intended to detect it by reading the claim against the passage. Neither the [green Actions run](https://github.com/zidhartha/AIPSD-F26-Lomi/actions/runs/48976948235) nor the [red Actions run](https://github.com/zidhartha/AIPSD-F26-Lomi/actions/runs/48977746498) produced this answer, and this document does not claim the judge detected it.
