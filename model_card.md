# BugHound Mini Model Card (Reflection)

---

## 1) What is this system?

**Name:** BugHound  
**Purpose:** Analyze a Python snippet, propose a fix, and run reliability checks before suggesting whether the fix should be auto-applied.

**Intended users:** Students learning agentic workflows and AI reliability concepts.

---

## 2) How does it work?

`BugHoundAgent.run()` executes five logged steps:

1. **PLAN** – logs the intent to scan and propose a fix (no logic).
2. **ANALYZE** – `analyze()` finds issues. With no client it uses `_heuristic_analyze` (regex/substring checks for `print(`, bare `except:`, `TODO`). With a client it asks the LLM for a JSON array, parses it (tolerating extra text around the array), and falls back to heuristics on an API error or unparseable output.
3. **ACT** – `propose_fix()` returns the original code if there are no issues; otherwise uses `_heuristic_fix` (offline) or the LLM fixer, falling back to heuristics on error or empty output.
4. **TEST** – `assess_risk()` scores the change from 0–100 and assigns low/medium/high.
5. **REFLECT** – if `should_autofix` is true the agent says it is safe to auto-apply, otherwise it recommends human review.

Heuristics are used in offline mode and as the fallback. Gemini is used for analysis and fixing only when a client is provided. The risk assessor is always rule-based, so it can override model confidence.

---

## 3) Inputs and outputs

**Inputs:** the four `sample_code/` files (`cleanish.py`, `print_spam.py`, `flaky_try_except.py`, `mixed_issues.py`), plus an empty string and a comments-only snippet. All are short scripts with one or two functions.

**Outputs (heuristic mode, observed):**

| Input | Issues | Risk |
|---|---|---|
| `cleanish.py` | none | low, 100, auto-fix |
| `print_spam.py` | Code Quality (Low) | low, 85, **review required** (after my guardrail; was 95 / auto-fix) |
| `flaky_try_except.py` | Reliability (High) | medium, 55, review |
| `mixed_issues.py` | Code Quality, Reliability, Maintainability | high, 30, review |
| empty string | none | high, 0, "No fix was produced" |
| comments only | none | low, 100, auto-fix |

Fixes proposed: `print(` → `logging.info(` (adds `import logging`), and bare `except:` → `except Exception as e:` with a placeholder comment.

---

## 4) Reliability and safety rules

**Rule A – Return statements removed** (`"return" in original and "return" not in fixed`, −30)
- *Why it matters:* a fix that drops returns changes what callers receive.
- *False positive:* a legitimate refactor that rewrites returns into a different form.
- *False negative:* it is a substring check, so a comment or string containing "return" hides a removed return, and removing one of several returns is not noticed.

**Rule B – Fixed code much shorter than original** (<50% of lines, −20)
- *Why it matters:* catches an LLM truncating or deleting large parts of the file.
- *False positive:* deleting a large block of dead code on purpose.
- *False negative:* a fix that rewrites logic without changing length.

**Rule C (added by me) – `print(` count decreased → human review.**
- *Why it matters:* `logging.info()` is hidden under Python's default WARNING level, so the program's visible output silently disappears while the old score read "low".
- *False positive:* code that already configures logging, or a print removed on purpose.
- *False negative:* other output-affecting changes (e.g. `sys.stdout.write`) are not covered.

---

## 5) Observed failure modes

1. **Unsafe confidence (fixed).** `print_spam.py`: the heuristic fix swaps every `print` for `logging.info`. Output vanishes by default, yet the report said low risk (95) and auto-fix. Now deferred to a human.
2. **Placeholder fix for bare except.** `flaky_try_except.py` / `mixed_issues.py`: the fix produces `except     Exception as e:` with a `# [BugHound] log or handle the error` comment but still silently returns `None`/`0`. The error is still swallowed, and `e` is unused, so the real problem is not fixed. The risk scorer correctly refuses to auto-apply.
3. **Real API errors were hidden.** In the starter code, GeminiClient returned
   an empty string on any error, so a 404 for a retired model name appeared in
   the trace as "LLM output was not parseable JSON". I changed GeminiClient to
   re-raise with the model name, and the trace now shows e.g. "404 NOT_FOUND ...
   gemini-2.5-flash is no longer available to new users". The app also kept
   showing normal-looking results from the heuristics, so a fallback could be
   mistaken for a Gemini answer.
4. **Heuristic fallback silently does nothing for Gemini's issue labels.**
   `_heuristic_fix` compares `type` to "Reliability" / "Code Quality" with exact
   case. Gemini returned "reliability" / "maintainability", so after a 503 on the
   fixer the fallback returned the original code unchanged, while the UI still
   called it a "Proposed fix" and the report still showed HIGH risk.

---

## 6) Heuristic vs Gemini comparison

I ran `mixed_issues.py` in both modes (Gemini model: gemini-3.8-flash).

**What Gemini detected that heuristics did not.** Heuristics found 3 issues
(print statements, bare `except:`, TODO). Gemini found 4: the TODO, the print
statement, the bare `except:` (noting that it also catches KeyboardInterrupt and
SystemExit), and a fourth "correctness" issue: catching all exceptions and
returning 0 hides unexpected errors such as TypeError instead of handling a
specific one like ZeroDivisionError. The heuristics have no rule that can notice
a swallowed error or a misleading return value; they only match three fixed
patterns.

**What heuristics caught consistently.** All three patterns, every time, with
no API dependence, and identical output on repeated runs.

**Differences in labelling.** Gemini rated the TODO Low (heuristics: Medium) and
labelled print statements "maintainability" rather than "Code Quality". Its type
labels were lowercase and free-form ("reliability", "correctness"), while the
heuristics use fixed capitalized labels.

**How the proposed fixes differed.** The Gemini fixer call failed with a
temporary 503 UNAVAILABLE, so the agent fell back to the heuristic fixer, which
returned the code unchanged (see section 5). I therefore have no Gemini-written
fix to compare against the regex rewrite (print -> logging.info, bare except ->
`except Exception as e:` placeholder). [TODO: retry once and add the comparison if
the model responds.]

**Did the risk scorer agree with my intuition?** Mostly. It scored mixed_issues
HIGH (30) in Gemini mode and HIGH (20) in heuristic mode, with no auto-fix, which
matches how I'd treat a file that swallows errors. But the score came entirely
from issue severities; with the unchanged fix it was penalizing code that had not
actually been modified.

---

## 7) Human-in-the-loop decision

**Scenario:** the fix changes what the program outputs or returns (print → logging, removed returns, swallowed exceptions).

- **Trigger:** the `print(` count decreases between original and fixed code (implemented as `requires_review`).
- **Where:** `risk_assessor.py`, because it runs on every fix regardless of whether heuristics or Gemini produced it. A score deduction alone was not enough since the level stayed "low", so the rule also blocks `should_autofix` directly.
- **Message shown:** "print() output was changed (e.g. to logging); visible output may change, so human review is required."
- **Tests:** `test_risk_assessor.py::test_print_replaced_by_logging_requires_human_review` and `test_agent_workflow.py::test_print_to_logging_fix_is_deferred_to_human_in_both_modes`. Both fail without the guardrail and pass with it, and run offline.

---

## 8) Improvement idea

Replace the substring `"return" in ...` check with a count of `return` statements (e.g. via `ast`), and add a changed-lines ratio so an LLM fix that rewrites most of a file is flagged as over-editing even when its length is similar. This is small and deterministic, and closes the main false negatives of Rules A and B.
