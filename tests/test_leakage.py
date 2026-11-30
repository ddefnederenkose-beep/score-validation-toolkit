"""New tests for score_validation.leakage. Scenarios mirror earnings-engine tests/test_asof.py
(target never visible, cutoff cannot be pushed past event - lag, duplicate under another id,
known exactly at the cutoff), rewritten for the generic functions."""

import numpy as np
import pandas as pd
import pytest

from score_validation.leakage import (
    LeakageError,
    check_provenance,
    effective_cutoff,
    to_ns,
    visible_mask,
)

LAG = pd.Timedelta(hours=1)
EVENT = pd.Timestamp("2026-06-10 20:30", tz="UTC")

IDS = np.array(["A:old", "B:peer", "C:late", "A:target", "A:dup"])
ENT = np.array(["A", "B", "C", "A", "A"])
EVT = to_ns(["2026-03-10 12:00", "2026-06-02 12:00", "2026-06-10 11:00",
             "2026-06-10 20:30", "2026-06-10 20:31"])
KNOWN = to_ns(["2026-03-11 20:00", "2026-06-03 20:00", "2026-06-11 20:00",
               "2026-06-11 20:00", "2026-06-01 00:00"])  # A:dup has a corrupt, early known_at


def _mask(cutoff, **dup):
    return visible_mask(IDS, KNOWN, cutoff, "A:target", **dup)


def test_effective_cutoff_cannot_be_pushed_past_event_minus_lag():
    assert effective_cutoff(EVENT, LAG) == EVENT - LAG
    assert effective_cutoff(EVENT, LAG, requested="2027-01-01") == EVENT - LAG
    earlier = pd.Timestamp("2026-06-01", tz="UTC")
    assert effective_cutoff(EVENT, LAG, requested=earlier) == earlier


def test_naive_times_are_treated_as_utc():
    assert effective_cutoff("2026-06-10 20:30", LAG) == EVENT - LAG


def test_only_records_known_by_the_cutoff_are_visible_and_never_the_target():
    cut = effective_cutoff(EVENT, LAG)
    visible = set(IDS[_mask(cut)])
    assert "A:target" not in visible
    assert "C:late" not in visible  # known after the cutoff
    assert {"A:old", "B:peer"} <= visible


def test_target_hidden_even_when_the_cutoff_is_far_in_the_future():
    visible = set(IDS[_mask(pd.Timestamp("2030-01-01", tz="UTC"))])
    assert "A:target" not in visible


def test_duplicate_of_the_target_under_another_id_is_hidden_when_dup_rule_is_on():
    cut = effective_cutoff(EVENT, LAG)
    assert "A:dup" in set(IDS[_mask(cut)])  # without the rule its early known_at lets it through
    dup = {"entities": ENT, "event_ns": EVT, "target_entity": "A", "target_time": EVENT,
           "dup_window": pd.Timedelta(days=2)}
    visible = set(IDS[_mask(cut, **dup)])
    assert "A:dup" not in visible and "A:target" not in visible
    assert "A:old" in visible  # same entity, but months earlier: not a duplicate


def test_record_known_exactly_at_the_cutoff_is_visible_and_one_ns_later_is_not():
    ids, known = np.array(["x"]), to_ns(["2026-06-10 20:00"])
    at = pd.Timestamp("2026-06-10 20:00", tz="UTC")
    assert visible_mask(ids, known, at, "t")[0]
    assert not visible_mask(ids, known, at - pd.Timedelta(1, "ns"), "t")[0]


def test_check_provenance_raises_on_the_target_and_returns_the_ids_otherwise():
    assert check_provenance("t", ["a", "b", "a"]) == frozenset({"a", "b"})
    with pytest.raises(LeakageError):
        check_provenance("t", ["a", "t"])


def test_to_ns_pins_units_across_columns():
    us = pd.Series(pd.to_datetime(["2026-01-01"], utc=True)).dt.as_unit("us")
    ns = pd.Series(pd.to_datetime(["2026-01-01"], utc=True)).dt.as_unit("ns")
    assert to_ns(us)[0] == to_ns(ns)[0]
