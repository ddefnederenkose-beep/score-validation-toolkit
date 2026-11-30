"""Point-in-time guards: a feature for a target event may only use records known before a cutoff,
and never the target's own outcome.

NEW CODE, adapted from the pattern in earnings-engine ``src/earnings/features.py``
(``FeatureBuilder.build`` and ``LeakageError``). The rules, made generic:

1. **Effective cutoff** = min(requested cutoff, event time - lag). A caller cannot push it later.
2. A record is **visible** only if its ``known_at`` <= cutoff.
3. The **target's own record is never visible**, even if a bug or a duplicate record would let it
   pass rule 2: same id, or (optionally) same entity with an event time within ``dup_window``
   (the same event stored under another id, e.g. from a second data source).
4. **Provenance check**: list the ids that fed a feature; if the target id is among them, raise
   :class:`LeakageError`. With rules 1-3 this must be unreachable -- it is defence in depth.

Times are compared as UTC int64 nanoseconds (:func:`to_ns`), because pandas 2 keeps per-column
units (us vs ns) and comparing columns with different units can silently mis-order them.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

import numpy as np
import pandas as pd


class LeakageError(AssertionError):
    """A target's own outcome (or something known after the cutoff) reached its features."""


def to_utc(ts: datetime | pd.Timestamp | str) -> pd.Timestamp:
    """A timestamp in UTC; naive timestamps are taken to be UTC already."""
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def to_ns(col: pd.Series | Iterable) -> np.ndarray:
    """UTC instants as int64 nanoseconds, with the unit pinned (see module docstring)."""
    return pd.to_datetime(pd.Series(col), utc=True).dt.as_unit("ns").astype("int64").to_numpy()


def effective_cutoff(
    event_time: datetime | pd.Timestamp | str,
    lag: pd.Timedelta,
    requested: datetime | pd.Timestamp | str | None = None,
) -> pd.Timestamp:
    """min(requested, event_time - lag), in UTC. ``requested=None`` means event_time - lag."""
    eff = to_utc(event_time) - lag
    return eff if requested is None else min(to_utc(requested), eff)


def visible_mask(
    ids: np.ndarray,
    known_at_ns: np.ndarray,
    cutoff: pd.Timestamp,
    target_id: object,
    *,
    entities: np.ndarray | None = None,
    event_ns: np.ndarray | None = None,
    target_entity: object = None,
    target_time: pd.Timestamp | None = None,
    dup_window: pd.Timedelta | None = None,
) -> np.ndarray:
    """Boolean mask of records a feature for ``target_id`` may use (rules 2 and 3).

    The duplicate rule applies only when ``entities``, ``event_ns``, ``target_entity``,
    ``target_time`` and ``dup_window`` are all given.
    """
    visible = (np.asarray(known_at_ns) <= to_utc(cutoff).value) & (np.asarray(ids) != target_id)
    dup_args = (entities, event_ns, target_entity, target_time, dup_window)
    if all(a is not None for a in dup_args):
        same = np.asarray(entities) == target_entity
        close = np.abs(np.asarray(event_ns) - to_utc(target_time).value) < dup_window.value
        visible &= ~(same & close)
    return visible


def check_provenance(target_id: object, used_ids: Iterable[object]) -> frozenset:
    """The ids that fed a feature, as a frozenset; raises :class:`LeakageError` if the target's
    own id is among them."""
    prov = frozenset(used_ids)
    if target_id in prov:
        raise LeakageError(f"target {target_id} leaked into its own features")
    return prov
