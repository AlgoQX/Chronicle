"""Why-not witness: admissible paths first, then the downstream model's own steps on one row."""
from __future__ import annotations

import json

import pytest

from investigator.whynot import parse, render
from chronicle_platform.runtime import Runtime
from chronicle_platform.scenarios import run_scenario


def test_parse_join_and_where():
    sql = render("select s.*, p.district from {{ ref('stg') }} s join {{ source('ref', 'pincodes') }} p "
                 "on s.dest_pin = p.pincode -- comment\nwhere s.status <> 'TEST' and (a > 1)", "2026-12-20")
    q = parse(sql)
    assert q["from"] == "main.stg" and q["alias"] == "s"
    assert q["joins"] == [("inner", "ref.pincodes", "p", "s.dest_pin = p.pincode")]
    assert q["where"] == ["s.status <> 'TEST'", "(a > 1)"]


def test_quoted_and_is_not_a_split():
    q = parse("select * from main.t where note = 'salt and pepper' and n > 1")
    assert q["where"] == ["note = 'salt and pepper'", "n > 1"]


@pytest.mark.parametrize("sql", [
    "select region, count(*) from main.t group by 1",
    "select * from main.a union all select * from main.b",
    "with x as (select 1) select * from x",
])
def test_unknown_shapes_are_not_understood(sql):
    assert parse(sql) is None


@pytest.fixture(scope="module")
def new_pins_report(tmp_path_factory):
    rt = Runtime(tmp_path_factory.mktemp("wn") / "rt")
    inc = run_scenario("new_pins", seed=7, runtime=rt)
    return json.loads((rt.root / "reports" / f"{inc}.json").read_text())


def test_witness_names_the_failing_join(new_pins_report):
    f = next(f for f in new_pins_report["findings"] if f.get("first_violated"))
    w = f["why_not"]
    assert w["verdict"] == "witness"
    assert not any(p["holds"] for p in w["paths"]), "filter, rejection and downstream presence all checked first"
    assert w["failed_steps"] == ["inner join ref.pincodes on s.dest_pin = p.pincode"]
    # every other evaluated step passed for this row
    assert all(s["result"] for s in w["steps"] if s["step"] not in w["failed_steps"])
    assert w["evidence"] in {e["id"] for e in new_pins_report["evidence"]}


@pytest.mark.parametrize("sql", [
    "select * from main.t where a = 1 or b = 2",                   # precedence
    "select * from main.t where d between 1 and 3",                # BETWEEN would split on its AND
    "select * from main.t s left join main.p p on s.a = p.a",      # other join types
    "select * from main.t s full join main.p p on s.a = p.a",
    "select * from main.t s, main.p p where s.a = p.a",            # comma join
    "select * from main.t where a in (select a from main.u)",      # subquery
    "select * from main.t s join main.p p using (a)",
])
def test_unsupported_shapes_fail_closed(sql):
    assert parse(render(sql, "2026-12-20")) is None


def test_comment_markers_inside_strings_survive():
    q = parse(render("select * from main.t where note = 'a--b' and n > 1 -- real comment", "2026-12-20"))
    assert q["where"] == ["note = 'a--b'", "n > 1"]


def test_witness_confirms_with_the_scoped_query(new_pins_report):
    w = next(f for f in new_pins_report["findings"] if f.get("first_violated"))["why_not"]
    assert w["scoped_query_keeps_event"] is False
