"""Fork bug L: at G6 a plain component deployed before production was provisioned must still be
promoted to production. The release phase decides what to promote from each component's current
pipeline (its lane runtime, which is what G6 promotes against), not the pipeline recorded when the
component was deployed, which can be shorter."""

from types import SimpleNamespace

from valxel_sdlc.graph.infra import promotable_components

THREE = ["dev", "staging", "production"]


def _lane(pipeline):
    return SimpleNamespace(runtime={"pipeline": list(pipeline)})


def test_promotes_plain_component_deployed_before_production_existed():
    # tnote-home was deployed to dev while the pipeline had only dev; staging and production were
    # provisioned afterwards (run-3 did this by hand). Its record still carries the one-env pipeline.
    deployments = {"tnote-home": {"repo": "tnote-home", "env": "dev", "pipeline": ["dev"]}}
    lanes = {"tnote-home": _lane(THREE)}

    # The old rule read the record's own (now stale) pipeline, saw dev as the last environment, so it
    # promoted nothing and the feature recorded release.production=false.
    old_rule = sorted(r for r, d in deployments.items()
                      if d.get("env") != (d.get("pipeline") or ["dev"])[-1])
    assert old_rule == []

    assert promotable_components(deployments, lanes) == ["tnote-home"]


def test_promotes_component_sitting_at_staging():
    deployments = {"web": {"repo": "web", "env": "staging", "pipeline": THREE}}
    assert promotable_components(deployments, {"web": _lane(THREE)}) == ["web"]


def test_does_not_repromote_a_component_already_at_production():
    deployments = {"web": {"repo": "web", "env": "production", "pipeline": THREE}}
    assert promotable_components(deployments, {"web": _lane(THREE)}) == []


def test_component_with_no_lane_falls_back_to_the_full_pipeline():
    # A deployment whose repo matches no lane (e.g. a bound resource) still promotes from a
    # pre-production environment: the fallback is the default dev->staging->production pipeline.
    deployments = {"resource:db": {"repo": "resource:db", "env": "staging", "pipeline": ["dev", "staging"]}}
    assert promotable_components(deployments, {}) == ["resource:db"]


def test_promotes_every_deployed_component_not_yet_at_production():
    deployments = {
        "api": {"repo": "api", "env": "staging", "pipeline": THREE},
        "web": {"repo": "web", "env": "dev", "pipeline": ["dev"]},        # pipeline grew after deploy
        "done": {"repo": "done", "env": "production", "pipeline": THREE},  # already live
    }
    lanes = {r: _lane(THREE) for r in deployments}
    assert promotable_components(deployments, lanes) == ["api", "web"]
