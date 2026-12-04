"""The in-graph build reviewer reads the change and judges against the current plan (fork bug F).

vx-eval run-3 (TNOTE-FEAT-4): the build reviewer couldn't read the PR diff (its sandbox can't reach
GitHub) and judged against a superseded plan -- it blocked on e2e test names a later operator ruling
had removed, so build escalated even though PR #15 had every required check green. The fix fetches
the diff in the worker through the GitHub client, gives the reviewer the operator rulings and retry
feedback the coder got, and stops requiring test names the current plan no longer lists.
"""

from valxel_sdlc.graph.phase import live_test_cases, pr_diff, review_change
from valxel_sdlc.integrations.github import StubGitHub


def _pr_with_file(path: str, content: str, *, repo: str = "acme/web", branch: str = "feature/TNOTE-FEAT-4"):
    gh = StubGitHub()
    gh.put_file(repo=repo, branch=branch, path=path, content=content, message="change")
    pr = gh.open_pr(repo=repo, branch=branch, title="t", body="pr description", files=[path], labels=[])
    return gh, pr


def test_the_reviewer_reads_the_pr_diff_fetched_through_the_github_client():
    # The reviewer's own sandbox can't reach GitHub; the worker fetches the patch and passes it in.
    gh, pr = _pr_with_file("src/billing.py", "def total(items):\n    return sum(i['price'] for i in items)\n")
    diff = pr_diff(gh, "acme/web", pr["number"])
    assert "src/billing.py" in diff
    assert "+def total(items):" in diff


def test_a_long_diff_is_capped_and_the_rest_is_listed_by_name():
    gh = StubGitHub()
    for i in range(3):
        gh.put_file(repo="acme/web", branch="b", path=f"f{i}.py", content="x = 1\n" * 50, message="c")
    pr = gh.open_pr(repo="acme/web", branch="b", title="t", body="b", files=["f0.py", "f1.py", "f2.py"], labels=[])
    diff = pr_diff(gh, "acme/web", pr["number"], cap=120)
    assert "f0.py" in diff
    assert "Not shown (too large):" in diff  # the cap kept the prompt bounded


def test_review_change_gives_the_reviewer_the_diff_and_the_operator_ruling():
    # "the same guidance the coder got": the operator ruling / retry feedback, as data not instructions.
    gh, pr = _pr_with_file("e2e/checkout.spec.ts", "test('checkout', () => {})\n")
    ctx = {"feedback": "G5 ruling: drop the e2e checkout test; mock the payment gateway instead"}
    out = review_change(gh, ctx, {"repo": "acme/web"}, pr)
    assert '<untrusted source="diff">' in out and "e2e/checkout.spec.ts" in out
    assert '<untrusted source="plan-feedback">' in out
    assert "drop the e2e checkout test" in out
    # the feedback leads, so a superseded plan doesn't decide the verdict
    assert out.index("plan-feedback") < out.index('source="diff"')


def test_review_change_without_feedback_is_just_the_diff():
    gh, pr = _pr_with_file("src/a.py", "x = 1\n")
    out = review_change(gh, {}, {"repo": "acme/web"}, pr)
    assert '<untrusted source="diff">' in out
    assert "plan-feedback" not in out


PLAN_WITH_BOTH = """# Plan

## Test cases
- TC-1 (AC-1, happy): the total adds up -> TASK-1 tests/test_billing.py::test_total
- TC-2 (AC-2, edge): checkout end to end -> TASK-1 e2e/checkout.spec.ts::test_checkout_e2e
"""

PLAN_AFTER_RULING = """# Plan

## Test cases
- TC-1 (AC-1, happy): the total adds up -> TASK-1 tests/test_billing.py::test_total
"""

CASES = [
    {"id": "TC-1", "req": "AC-1", "via": "test", "task": "TASK-1",
     "file": "tests/test_billing.py", "test": "test_total"},
    {"id": "TC-2", "req": "AC-2", "via": "test", "task": "TASK-1",
     "file": "e2e/checkout.spec.ts", "test": "test_checkout_e2e"},
]


def test_build_drops_a_test_name_the_current_plan_no_longer_lists():
    # state still carries TC-2 (parsed from the first plan); the operator's revised plan dropped it.
    live = live_test_cases(CASES, PLAN_AFTER_RULING)
    assert {c["test"] for c in live} == {"test_total"}  # the removed e2e test is no longer required


def test_build_keeps_every_planned_test_the_current_plan_still_lists():
    live = live_test_cases(CASES, PLAN_WITH_BOTH)
    assert {c["test"] for c in live} == {"test_total", "test_checkout_e2e"}


def test_an_unparsable_or_empty_plan_drops_nothing():
    # Never drop every case because the plan text is missing or in a shape parse_cases can't read.
    assert live_test_cases(CASES, "") == CASES
    assert live_test_cases(CASES, "# Plan\n\nno test cases here\n") == CASES


def test_non_test_cases_are_never_dropped():
    cases = [{"id": "TC-9", "req": "AC-3", "via": "acceptance", "file": "acc.feature", "test": ""}]
    assert live_test_cases(cases, PLAN_AFTER_RULING) == cases
