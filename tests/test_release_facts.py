"""Fork bug K: the release document must carry the real deploy status and a rollback plan, and the
traceability matrix must count a merged task's tests (which ran in CI) as run.

Before the fix the release writer's `openchoreo_status` tool was never executed, so REL contained only
the tool call: no deploy result, no rollback plan, and a release check failing "No rollback plan". And
the traceability matrix showed a merged task's test cases as "not run" when per-case branch evidence was
absent, so G6 could only pass with an override.
"""

from valxel_sdlc import traceability
from valxel_sdlc.agents.parse import parse_cases, section
from valxel_sdlc.evaluators import checks
from valxel_sdlc.graph import release_doc


class _OpenChoreo:
    """Returns the recorded binding for (component, env); 'absent' for anything else."""

    def __init__(self, bindings: dict):
        self._b = bindings

    def deployment(self, *, component, env, project=None, namespace=None):
        return self._b.get((component, env), {"state": "absent"})


class _Services:
    def __init__(self, openchoreo):
        self.openchoreo = openchoreo


# ---------------------------------------------------------------- the release document

def test_a_tool_call_only_draft_gets_the_real_deploy_facts_and_a_rollback_plan():
    ctx = {"title": "Tiny Notes home", "feature_id": "TNOTE-FEAT-4", "flag": "",
           "deployments": [{"repo": "valxel-eval/tnote-home", "component": "tnote-home",
                            "project": "tnote", "namespace": "default", "env": "staging",
                            "release": "tnote-home-20261203-1"}]}
    svc = _Services(_OpenChoreo({("tnote-home", "staging"): {
        "state": "ready", "release": "tnote-home-20261203-1",
        "url": "https://tnote-home.staging.example.internal"}}))
    # What the live model produced in run-3: an unexecuted tool call, nothing else.
    draft = '{"type":"tool_use","name":"openchoreo_status","input":{"component":"tnote-home"}}'

    doc = release_doc.with_facts(svc, ctx, draft)

    # The release check (which escalated "No rollback plan") is now satisfied.
    assert checks.run_checks("release", doc, ctx) == []
    # The deploy status is in the document: environment, ComponentRelease, binding state, health, endpoint.
    deployment = section(doc, "Deployment")
    assert "environment staging" in deployment
    assert "ComponentRelease tnote-home-20261203-1" in deployment
    assert "binding ready" in deployment and "health healthy" in deployment
    assert "endpoint https://tnote-home.staging.example.internal" in deployment
    # A first release rolls back by removing the binding; the checklist carries it, nothing unchecked.
    checklist = section(doc, "Checklist")
    assert "Rollback plan" in checklist and "remove the ReleaseBinding" in checklist
    assert "- [ ]" not in checklist


def test_a_later_release_repoints_and_keeps_the_writers_other_checklist_items():
    ctx = {"title": "x", "feature_id": "F", "flag": "f.notes",
           "deployments": [{"repo": "o/app", "component": "app", "env": "production", "release": "app-r2"}]}
    svc = _Services(_OpenChoreo({("app", "production"): {"state": "ready", "release": "app-r2", "url": ""}}))
    draft = "# Release: x\n## Checklist\n- [x] CI green on every change-set PR\n## Staging\n- app verified\n"

    doc = release_doc.with_facts(svc, ctx, draft)

    checklist = section(doc, "Checklist")
    assert "repoint the binding at the previous ComponentRelease" in checklist
    assert "turn off feature flag f.notes" in checklist  # a flagged release turns the flag off first
    assert "- [x] CI green on every change-set PR" in checklist  # the writer's own item is kept
    assert checks.run_checks("release", doc, ctx) == []


def test_a_package_only_release_still_gets_a_rollback_plan():
    ctx = {"title": "x", "feature_id": "F", "flag": "", "deployments": []}
    doc = release_doc.with_facts(_Services(_OpenChoreo({})), ctx, "")
    assert checks.run_checks("release", doc, ctx) == []
    assert "publishes packages only" in doc
    assert "revert the change set in reverse merge order" in section(doc, "Checklist")


# ---------------------------------------------------------------- the traceability matrix

PRD = ("# PRD\n## Goals\n- G1: Capture a note (measured by M1)\n"
       "## Acceptance criteria\n- AC-1 (G1): Given a user, when they add a note, then it is listed\n")
OPP = "# Brief\n## Success metrics\n- M1: notes captured per day\n"
PLAN = ("# Plan\n## Tasks\n```json\n{\"tasks\": [{\"id\": \"TASK-1\", \"repo\": \"o/home\", \"acs\": [\"AC-1\"]}]}\n```\n"
        "## Test cases\n- TC-1 (AC-1, happy): a note is listed -> TASK-1 src/app.test.tsx::adds_a_note\n")


def _state(merged: bool) -> dict:
    return {"feature_id": "TNOTE-FEAT-4", "title": "Tiny Notes home",
            "tasks": [{"id": "TASK-1", "repo": "o/home", "acs": ["AC-1"]}],
            "cases": parse_cases(PLAN),
            "pull_requests": {"o/home#1": {"repo": "o/home", "number": 1, "url": "u1",
                                           "task_id": "TASK-1", "merged": merged}},
            # The resolved build escalation dropped the per-case evidence, as in run-3.
            "case_evidence": {},
            "deployments": {"o/home": {"repo": "o/home", "env": "staging", "release": "r1"}},
            "quality": {}}


def _load(kind: str) -> str:
    return {"OPP": OPP, "PRD": PRD, "PLAN": PLAN}.get(kind, "")


def test_a_merged_tasks_tests_count_as_run_even_without_per_case_evidence():
    t = traceability.build(_state(merged=True), _load)
    [tc] = t["criteria"][0]["cases"]
    assert tc["id"] == "TC-1" and tc["status"] == "passed"
    assert t["complete"] and t["gaps"] == []


def test_an_unmerged_tasks_tests_still_count_as_not_run():
    # The leniency is only for CI that ran: an open PR's tests have not run, so the matrix stays blocked.
    t = traceability.build(_state(merged=False), _load)
    [tc] = t["criteria"][0]["cases"]
    assert tc["status"] == "pending"
    assert not t["complete"] and any("TC-1" in g for g in t["gaps"])
