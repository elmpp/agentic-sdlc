"""Deterministic deploy facts and rollback plan for the release (REL) document.

The release role is told what already deployed; it does not call a tool to fetch it. The gateway
runs one text completion per agent call, so a tool the model "calls" is never executed: its call
used to land in the document body, leaving REL with no deploy result and no rollback plan (fork bug
K). These helpers read ``state["deployments"]`` and the OpenChoreo binding and make the REL document
carry the real deploy status and a rollback plan whatever the writer produced.
"""

from __future__ import annotations

import re

from ..agents.parse import merge_sections, split_sections

# A ComponentRelease name ending in sequence 1 ("app-r1", "tnote-home-20261203-1"): the first
# release of the component, so there is nothing to roll back to.
_RELEASE_SEQ = re.compile(r"(?:^|[-_])r?(\d+)$")

# The OpenChoreo binding state (openchoreo.deployment) read as a health word.
_HEALTH = {"ready": "healthy", "progressing": "not ready yet", "failed": "unhealthy", "absent": "not deployed"}


def _norm(heading: str) -> str:
    return heading.strip().strip("*_").rstrip(":").strip().lower()


def _first_release(release: str) -> bool:
    m = _RELEASE_SEQ.search(release or "")
    return bool(m) and m.group(1) == "1"


def deployment_rows(services, ctx: dict) -> list[dict]:
    """Real deploy status per deployed component: environment, ComponentRelease, binding state and
    endpoint URL. Read from the OpenChoreo binding where it can be, falling back to what the deploy
    step recorded in state. Resource bindings (databases, queues) are left out."""
    rows: list[dict] = []
    client = getattr(services, "openchoreo", None)
    for d in ctx.get("deployments") or []:
        if d.get("kind") == "resource":
            continue
        component = d.get("component") or d.get("repo") or ""
        env = d.get("env") or ""
        status: dict = {}
        if client is not None and component and env:
            try:
                status = client.deployment(component=component, env=env,
                                           project=d.get("project"), namespace=d.get("namespace")) or {}
            except Exception:  # an unreadable binding falls back to what deploy recorded, never a stuck release
                status = {}
        rows.append({
            "repo": d.get("repo") or component,
            "component": component,
            "env": env,
            "release": status.get("release") or d.get("release") or "",
            "state": status.get("state") or "",
            "url": status.get("url") or "",
        })
    return rows


def rollback_plan(ctx: dict, rows: list[dict]) -> list[str]:
    """Deterministic rollback steps. A first release removes the ReleaseBinding (Undeploy); a later
    one repoints the binding at the previous ComponentRelease."""
    steps: list[str] = []
    if ctx.get("flag"):
        steps.append(f"turn off feature flag {ctx['flag']}")
    for r in rows:
        if _first_release(r["release"]):
            steps.append(f"{r['component']}: remove the ReleaseBinding (set its state to Undeploy)")
        else:
            steps.append(f"{r['component']}: repoint the binding at the previous ComponentRelease")
    if not steps:
        steps.append("revert the change set in reverse merge order")
    return steps


def _deployment_section(rows: list[dict]) -> str:
    if not rows:
        return "## Deployment\n- Nothing runs in a runtime for this release: it publishes packages only.\n"
    out = ["## Deployment"]
    for r in rows:
        state = r["state"] or "unknown"
        bits = [r["repo"], f"environment {r['env'] or 'unknown'}",
                f"ComponentRelease {r['release']}" if r["release"] else "ComponentRelease unknown",
                f"binding {state}", f"health {_HEALTH.get(state, state)}"]
        if r["url"]:
            bits.append(f"endpoint {r['url']}")
        out.append("- " + ", ".join(bits))
    return "\n".join(out) + "\n"


def _ensure_checklist_rollback(content: str, plan: list[str]) -> str:
    """Make the Checklist section carry a checked 'Rollback plan:' line (the release check requires
    it and fails any unchecked item). Other checklist items the writer wrote are kept."""
    line = "- [x] Rollback plan: " + "; ".join(plan)
    _, sections = split_sections(content)
    body = next((text for h, text in sections if _norm(h) == "checklist"), None)
    if body is None:
        return merge_sections(content, "## Checklist\n" + line + "\n")
    kept = [ln for ln in body.splitlines()[1:] if ln.strip() and "rollback plan" not in ln.lower()]
    return merge_sections(content, "## Checklist\n" + "\n".join(kept + [line]) + "\n")


def with_facts(services, ctx: dict, content: str) -> str:
    """The REL document with authoritative deploy facts and a rollback plan merged in, so it carries
    the real deploy status whether or not the writer produced them (fork bug K)."""
    rows = deployment_rows(services, ctx)
    content = (content or "").strip()
    if not content.lstrip().startswith("#"):  # the writer produced no document (e.g. only a tool call)
        title = ctx.get("title") or ctx.get("feature_id") or "release"
        content = (f"# Release: {title}\n\n{content}").strip() + "\n"
    content = merge_sections(content, _deployment_section(rows))
    return _ensure_checklist_rollback(content, rollback_plan(ctx, rows))
