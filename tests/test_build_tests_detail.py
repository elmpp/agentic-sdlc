from valxel_sdlc.graph.phase import _tests_detail


def test_a_failing_task_says_why():
    # vx-eval TNOTE-FEAT-3: build escalated with only "tests failing" and the coder's reasons were lost.
    assert "failed: errors.test.ts" in _tests_detail({"tests": {"passed": False, "failed": ["errors.test.ts"]}})
    assert "no structured result" in _tests_detail({"tests": {"passed": False, "error": "no structured result: x"}})
    assert "gave up" in _tests_detail({"tests": {"passed": False}, "summary": "gave up: npm missing"})
    assert "ran no tests" in _tests_detail({})
