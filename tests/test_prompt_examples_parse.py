"""The worked examples in the format contracts (agents/formats.py) parse with the real parsers
(agents/parse.py), so an agent that copies the shown grammar passes the checks on its first try.

The contracts annotate a heading with an aside ('## Threats   (every product)'); a real document's
heading has no aside, which is what the parsers' section() reads. _doc() drops the asides so the
example bullets are parsed exactly as an agent would write them under a plain heading."""

import re

from valxel_sdlc.agents import formats
from valxel_sdlc.agents.parse import (CASE_KINDS, NFR_KINDS, parse_cases, parse_deferred, parse_endpoints,
                                      parse_nfrs, parse_tasks, parse_threats, parse_trace)


def _doc(phase: str) -> str:
    return re.sub(r"(?m)^(##[ \t]+[^\n]*?)[ \t]{2,}\(.*$", r"\1", formats.CONTRACTS[phase])


def test_the_threats_grammar_shows_a_line_that_parses_with_prevented_and_detected():
    parsed = parse_threats(_doc("architecture"))
    done = [t for t in parsed["threats"] if "<" not in t["prevented"] + t["detected"]]
    assert done, parsed  # a concrete worked example, not only the <placeholder> shape
    for t in done:
        assert t["who"] and t["prevented"] and t["detected"]


def test_the_test_case_grammar_shows_task_tests_with_snake_case_names():
    cases = parse_cases(_doc("plan"))
    assert cases
    for c in cases:
        assert re.fullmatch(r"(AC|NFR)-\d+", c["req"])  # exactly one requirement id per line
        assert c["kind"] in CASE_KINDS
    tests = [c for c in cases if c.get("via") == "test"]
    assert tests, cases  # the 'TASK-n <file>::<name>' example resolves: <name> has no spaces
    for c in tests:
        assert re.fullmatch(r"[a-z0-9_]+", c["test"]), c


def test_the_plan_tasks_block_is_valid_json_the_parser_reads():
    tasks = parse_tasks(_doc("plan"))
    assert tasks and tasks[0]["id"] == "TASK-1"


def test_the_traceability_and_deferred_examples_parse():
    assert ("NFR-1", "TASK-2", "") in parse_trace(_doc("plan"))  # one line, two tasks
    assert parse_deferred(_doc("plan"))


def test_the_nfr_example_parses_with_a_kind_from_the_constant():
    nfrs = parse_nfrs(_doc("spec"))
    assert nfrs
    for n in nfrs.values():
        assert n["kind"] in NFR_KINDS


def test_the_kind_lists_are_derived_from_the_parser_constants_not_a_copy():
    assert ", ".join(CASE_KINDS) in formats.CONTRACTS["plan"]
    assert ", ".join(NFR_KINDS) in formats.CONTRACTS["spec"]
    assert "@CASE_KINDS@" not in formats.CONTRACTS["plan"]  # the token was rendered
    assert "@NFR_KINDS@" not in formats.CONTRACTS["spec"]


def test_endpoints_that_call_nothing_are_empty_not_a_repo_named_none():
    for word in ("none", "nothing", "no repos", "No Repos", "NONE", "n/a"):
        [e] = parse_endpoints(f"## Endpoints\n- acme/web: project; calls {word}\n")
        assert e["calls"] == [], word
    [e] = parse_endpoints("## Endpoints\n- acme/web: project; calls cln-api, cln-bff\n")
    assert e["calls"] == ["cln-api", "cln-bff"]
