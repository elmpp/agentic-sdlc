"""A person resolving a build escalation hands back a build whose pull requests are still open: they
must reach the merge train (an escalated build returns before it records them)."""
from conftest import approve


def _drive_to_build_escalation(engine, fid):
    for _ in range(40):
        v = engine.view(fid)
        esc = [p for p in v["pending"] if p.get("type") == "escalation"]
        if esc:
            return v, esc[0]
        gate = next((p["gate"] for p in v["pending"] if p.get("gate")), None)
        assert gate, v["pending"]
        approve(engine, fid, gate)
    raise AssertionError("no escalation")


def test_resolving_a_build_escalation_merges_the_open_pull_requests(engine, services):
    fid = engine.start(product_id="FARM", title="Offline crop log", description="Log crop observations offline",
                       simulate_faults={"build": 9})["feature_id"]
    v, esc = _drive_to_build_escalation(engine, fid)
    assert esc["phase"] == "build"
    assert not v.get("pull_requests")  # the bug: an escalated build records none
    open_prs = [p for p in services.github.prs.values() if p["branch"] == f"feature/{fid}" and p["state"] == "open"]
    assert open_prs, "the coders opened pull requests before the build escalated"

    v = engine.decide(fid, esc["interrupt_id"], {"decision": "resolved", "approver": "dev",
                                                  "feedback": "tests pass locally; take it as is"})
    assert v["phase_status"]["build"] == "resolved"
    assert {f"{p['repo']}#{p['number']}" for p in open_prs} <= set(v["pull_requests"])
    assert v["change_set"]["merge_order"]
    assert any(e.get("status") == "pull_requests_recovered" or "pull_requests_recovered" in str(e)
               for e in v.get("events") or [])

    v = engine.auto_drive(fid)
    assert all(pr["state"] == "merged" for pr in v["pull_requests"].values())


def test_resolving_a_build_with_no_open_pull_requests_changes_nothing(services):
    from valxel_sdlc.graph.gates import resolved_build

    state = {"feature_id": "FARM-FEAT-99", "product_id": "FARM", "tasks": [{"id": "T1", "repo": "acme/farm-api"}]}
    assert resolved_build(services, state) == {}
