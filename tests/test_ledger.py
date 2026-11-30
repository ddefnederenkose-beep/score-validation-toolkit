import pandas as pd
import pytest

from score_validation.ledger import LockViolation, PredictionLog


def rec(i):
    return {"logged_at": f"2026-10-2{i}T12:00:00+00:00", "event_key": f"A:{i}", "ticker": "A", "p_pos": 0.5}


def test_chain_detects_edit_and_deletion(tmp_path):
    log = PredictionLog(tmp_path, "v")
    for i in range(3):
        log.append(rec(i))
    assert log.verify()[0]
    lines = log.path.read_text().splitlines()
    log.path.write_text("\n".join([lines[0], lines[1].replace("0.5", "0.9"), lines[2]]) + "\n")
    ok, msg = log.verify()
    assert not ok and "line 2" in msg
    log.path.write_text("\n".join([lines[0], lines[2]]) + "\n")  # deletion
    assert not log.verify()[0]


def test_lock_refuses_changed_code_and_dirty_tree(tmp_path):
    log = PredictionLog(tmp_path, "v")
    now = pd.Timestamp("2026-10-22", tz="UTC")
    with pytest.raises(LockViolation):
        log.check_lock("h1", {"git_commit": "c", "git_dirty": True}, now)
    log.check_lock("h1", {"git_commit": "c", "git_dirty": False}, now)  # creates lock
    log.check_lock("h1", {"git_commit": "c2", "git_dirty": True}, now)  # same code: data runs fine
    with pytest.raises(LockViolation):
        log.check_lock("h2", {"git_commit": "c", "git_dirty": False}, now)
