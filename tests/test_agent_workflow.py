from bughound_agent import BugHoundAgent
from llm_client import MockClient


def test_workflow_runs_in_offline_mode_and_returns_shape():
    agent = BugHoundAgent(client=None)  # heuristic-only
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    assert isinstance(result, dict)
    assert "issues" in result
    assert "fixed_code" in result
    assert "risk" in result
    assert "logs" in result

    assert isinstance(result["issues"], list)
    assert isinstance(result["fixed_code"], str)
    assert isinstance(result["risk"], dict)
    assert isinstance(result["logs"], list)
    assert len(result["logs"]) > 0


def test_offline_mode_detects_print_issue():
    agent = BugHoundAgent(client=None)
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    assert any(issue.get("type") == "Code Quality" for issue in result["issues"])


def test_offline_mode_proposes_logging_fix_for_print():
    agent = BugHoundAgent(client=None)
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    fixed = result["fixed_code"]
    assert "logging" in fixed
    assert "logging.info(" in fixed


def test_mock_client_forces_llm_fallback_to_heuristics_for_analysis():
    # MockClient returns non-JSON for analyzer prompts, so agent should fall back.
    agent = BugHoundAgent(client=MockClient())
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    assert any(issue.get("type") == "Code Quality" for issue in result["issues"])
    # Ensure we logged the fallback path
    assert any("Falling back to heuristics" in entry.get("message", "") for entry in result["logs"])


class ScriptedClient:
    """Offline client returning canned analyzer JSON, then a canned fix."""

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        if "Return ONLY valid JSON" in system_prompt:
            return '[{"type": "Code Quality", "severity": "Low", "msg": "print"}]'
        return "import logging\n\ndef f():\n    logging.info('hi')\n    return True\n"


def test_print_to_logging_fix_is_deferred_to_human_in_both_modes():
    code = "def f():\n    print('hi')\n    return True\n"
    for client in (None, ScriptedClient()):
        result = BugHoundAgent(client=client).run(code)
        assert result["risk"]["should_autofix"] is False
        assert any("Human review recommended" in e["message"] for e in result["logs"])


class FailingClient:
    """Simulates an API failure such as a wrong model name (404)."""

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        raise RuntimeError("Gemini call failed (model=bad-model): 404 NOT_FOUND")


def test_api_error_is_logged_with_cause_and_agent_falls_back_safely():
    code = "def f():\n    print('hi')\n    return True\n"
    result = BugHoundAgent(client=FailingClient()).run(code)

    messages = [e["message"] for e in result["logs"]]
    # The real cause must be visible in the trace, not hidden as "not parseable JSON".
    assert any("404 NOT_FOUND" in m for m in messages)
    assert not any("not parseable JSON" in m for m in messages)
    # Heuristics still ran, and the guardrail still defers to a human.
    assert any(i.get("type") == "Code Quality" for i in result["issues"])
    assert result["risk"]["should_autofix"] is False
