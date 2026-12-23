"""Probe-choice experiment logic: eliminations follow predictions, greedy skips uninformative probes."""
from __future__ import annotations

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("probe_choice", Path(__file__).resolve().parents[1] / "bench" / "probe_choice.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


def test_uninformative_probes_eliminate_nothing():
    live = set(pc.RIVALS)
    assert pc.eliminate(live, "holidays", True) == set() and pc.eliminate(live, "refdata", False) == set()


def test_duplicates_seen_leaves_only_the_retry_bug():
    live = set(pc.RIVALS)
    assert live - pc.eliminate(live, "duplicates", True) == {"retry_replay_bug"}
    assert pc.eliminate(live, "duplicates", False) == {"retry_replay_bug"}


def test_greedy_never_picks_an_uninformative_probe_while_an_informative_one_remains():
    live = set(pc.RIVALS)
    assert pc.greedy_pick(live, list(pc.FIXED_ORDER)) not in ("holidays", "refdata")
    assert pc.greedy_pick({"post_ingest_deletion", "transient_network"}, ["holidays", "duplicates", "rows_after_run"]) == "rows_after_run"


def test_every_rival_is_singled_out_by_some_probe():
    for r in pc.RIVALS:
        if r == "transient_network":
            continue  # it predicts "no" everywhere: it survives until every other rival is eliminated
        assert any(pc.MENU[p][1][r] is True for p in pc.MENU)


def test_absent_measurement_eliminates_nothing():
    assert pc.eliminate(set(pc.RIVALS), "rows_after_run", None) == set()
