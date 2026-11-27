# BugHound Mini Model Card (Reflection)

> Sections marked **[TODO: you]** need your own observations from Gemini mode,
> which I could not run (no API key / no network in my environment).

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
2. **Placeholder fix for bare except.** `flaky_try_except.py` / `mixed_issues.py`: the fix produces `except Exception as e:` with a `# [BugHound] log or handle the error` comment but still silently returns `None`/`0`. The error is still swallowed, and `e` is unused, so the real problem is not fixed. The risk scorer correctly refuses to auto-apply.
3. **Weird-input false alarm.** An empty file is reported as "high risk, no fix produced", though there is nothing to fix. The comments-only file is "low risk, auto-fix" with no changes. Both are harmless but misleading.
4. **Detection gaps.** `"print(" in code` also matches `blueprint(` and strings; `TODO` matches anywhere. The Gemini-mode format failures below were not tested.

---

## 6) Heuristic vs Gemini comparison

**[TODO: you]** Run `mixed_issues.py` and `print_spam.py` in Gemini mode and note:
- What Gemini detected that heuristics did not (heuristics only know three patterns).
- Whether any output failed JSON parsing and triggered the fallback (check the Agent Trace).
- How Gemini's fix differed (more or fewer lines changed than the regex rewrite).
- Whether the risk score matched your intuition.

Heuristics were deterministic and consistent for the three patterns they cover, in all offline runs above.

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
