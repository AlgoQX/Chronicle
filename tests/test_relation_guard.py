"""Reconciliation refuses relations whose rows aren't plain stored data."""
from __future__ import annotations

import duckdb
import pytest

from investigator.tools import ToolError, Toolbox


class _Box(Toolbox):
    def __init__(self, con):  # no snapshot needed: only check_relation is under test
        self.con = con


@pytest.fixture()
def box():
    con = duckdb.connect()
    con.execute("create table main.plain(event_id varchar, batch_date date)")
    con.execute("create table main.gen(id int, event_id varchar generated always as ('e-' || id) virtual, batch_date date)")
    con.execute("create view main.ok_view as select * from main.plain where event_id is not null")
    con.execute("create view main.clock_view as select *, now() as seen from main.plain")
    yield _Box(con)
    con.close()


def test_plain_table_and_view_pass(box):
    box.check_relation("plain")
    box.check_relation("main.ok_view")


def test_generated_event_id_rejected(box):
    with pytest.raises(ToolError, match="generated column"):
        box.check_relation("main.gen")


def test_view_depending_on_clock_rejected(box):
    with pytest.raises(ToolError, match="view that depends on now"):
        box.check_relation("clock_view")
