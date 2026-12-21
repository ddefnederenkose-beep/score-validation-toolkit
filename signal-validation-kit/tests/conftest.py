import json

import pytest

from svk import SCHEMA_VERSION


def base_plan(**kw):
    p = {"schema_version": SCHEMA_VERSION, "plan_id": "t1", "owner": "test", "timezone": "Europe/Istanbul",
         "signal_kind": "event", "bar_minutes": 5, "session": {"open": "10:00", "close": "18:00"},
         "benchmark_symbol": "INDEX", "families": {"A": {"alpha": 0.05, "adjust": "holm"}},
         "hypotheses": [{"id": "H1", "event_type": "anomaly", "target": "parkinson_delta_vs_control",
                         "horizons": [3, 6, 12], "primary": 6, "direction": "positive", "family": "A",
                         "min_days": 20, "min_events": 30}]}
    p.update(kw)
    return p


@pytest.fixture
def plan_dict():
    return base_plan()


@pytest.fixture
def demo(tmp_path_factory):
    """Sentetik anomali ornegi: plan, kilit, CSV dosyalari ve komut satiri sonucu."""
    from svk.cli import main
    out = tmp_path_factory.mktemp("demo")
    assert main(["demo", "--case", "anomaly", "--out", str(out)]) == 0
    return out, json.loads((out / "result.json").read_text(encoding="utf-8"))
