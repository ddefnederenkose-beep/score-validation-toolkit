"""Kilit, varsayilan parametreleri ve yontem surumunu sabitler; rapor kullanilan yontemi gosterir.

1. Yeni kilit etkin plani (varsayilanlar doldurulmus) ve yontem surumunu tasir. Yazilimin
   varsayilanlari sonradan degisse de kilitli planin hesabi degismez.
2. Sabitleme oncesi (bicim 1) kilitler degistirilmez. Hangi yontemle kullanildiklari kilitten
   belirlenemiyorsa varsayim yapilmaz: acik beyan olmadan calistirilmaz.
3. Rapor, her hipotez icin plandaki alani degil gercekten kullanilan yontemi yazar.
"""

import copy
import json
import re

import pytest

from svk import METHOD_VERSION, SUPPORTED_LOCK_METHODS, contracts
from svk.cli import DEMO_PLANS, main
from svk.lock import (LockError, canonical, create_lock, declaration_path, declare_method, load_lock, plan_hash,
                      sha256_bytes, undetermined_fields)
from svk.report import METHOD_LABEL


def _demo(tmp_path, case, capsys):
    out = tmp_path / case
    assert main(["demo", "--case", case, "--out", str(out)]) == 0
    capsys.readouterr()
    return out, next((out / "locks").glob("*.lock"))


def _run(out, lock, sig, capsys, *extra, name="r"):
    code = main(["run", "--lock", str(lock), "--signals", str(out / sig), "--prices", str(out / "bars.csv"),
                 "--out", str(out / f"{name}.html"), "--json", str(out / f"{name}.json"), "--synthetic", *extra])
    io = capsys.readouterr()
    p = out / f"{name}.json"
    return code, io, (json.loads(p.read_text(encoding="utf-8")) if p.exists() else None)


def _write(lock_path, lock):
    """Kilidi ve tek satirlik defterini tutarli bicimde yazar (eski bicim ya da degistirilmis surum)."""
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=1), encoding="utf-8")
    body = {k: lock[k] for k in ("plan_id", "plan_sha256", "source_sha256", "locked_at_utc", "svk_version",
                                 "approver", "method_version", "effective_sha256") if k in lock}
    body["prev"] = "0" * 64
    body["entry_sha256"] = sha256_bytes(canonical(body))
    (lock_path.parent / "ledger.jsonl").write_text(json.dumps(body, ensure_ascii=False, sort_keys=True) + "\n",
                                                   encoding="utf-8")


def _as_format1(lock_path):
    """Ayni plani, 23 Aralik oncesinin kilit bicimiyle yazar."""
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    for k in ("lock_format", "method_version", "effective_sha256", "effective_plan"):
        lock.pop(k)
    _write(lock_path, lock)
    return lock_path.read_bytes()


# ---------------------------------------------------------------- bulgu 1: sabitleme

def test_new_lock_pins_effective_plan_and_method_version(tmp_path, capsys):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    d = json.loads(lock.read_text(encoding="utf-8"))
    assert d["lock_format"] == 2 and d["method_version"] == METHOD_VERSION
    assert "inference" not in d["plan"]                                   # yazilan plan oldugu gibi
    assert d["effective_plan"]["inference"]["event_method"] == "control_attribution"
    assert d["effective_plan"]["control"]["lookback_days"] == 20 and d["effective_plan"]["gate"]["enabled"] is True
    assert d["effective_sha256"] == plan_hash(d["effective_plan"]) and d["plan_sha256"] == plan_hash(d["plan"])
    row = json.loads((lock.parent / "ledger.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["effective_sha256"] == d["effective_sha256"] and row["method_version"] == METHOD_VERSION
    plan, info = load_lock(lock)
    assert info["lock_format"] == 2 and info["method_version"] == METHOD_VERSION
    assert canonical(plan) == canonical(d["effective_plan"])


def test_changed_software_defaults_do_not_change_a_locked_plan(tmp_path, capsys, monkeypatch):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    code, _, before = _run(out, lock, "events.csv", capsys, name="once")
    assert code == 0
    # yazilim guncellendi: varsayilanlar degisti
    new = copy.deepcopy(contracts.DEFAULTS)
    new["inference"].update(n_resamples=199, event_method="bootstrap_t", seed=77)
    new["control"].update(lookback_days=7, min_controls=2)
    new["gate"].update(placebo_alpha=0.5)
    monkeypatch.setattr(contracts, "DEFAULTS", new)
    assert contracts.validate_plan(copy.deepcopy(DEMO_PLANS["anomaly"]))["control"]["lookback_days"] == 7
    plan, _ = load_lock(lock)
    assert plan["inference"]["n_resamples"] == 999 and plan["inference"]["event_method"] == "control_attribution"
    assert plan["control"]["lookback_days"] == 20 and plan["gate"]["placebo_alpha"] == 0.05
    code, _, after = _run(out, lock, "events.csv", capsys, name="sonra")
    assert code == 0 and after["decision"] == before["decision"]
    for a, b in zip(before["members"], after["members"]):
        assert (a["effect"], a["se"], a["p"], a["method"]) == (b["effect"], b["se"], b["p"], b["method"])


def test_field_added_after_locking_gets_its_legacy_value_not_the_new_default(tmp_path, capsys):
    """Kilit olusturulduktan sonra eklenen bir alan, alan yokkenki davranisla dolar."""
    out, lock = _demo(tmp_path, "anomaly", capsys)
    d = json.loads(lock.read_text(encoding="utf-8"))
    del d["effective_plan"]["inference"]["event_method"]           # bu alan eklenmeden once kilitlenmis gibi
    d["effective_sha256"] = plan_hash(d["effective_plan"])
    _write(lock, d)
    plan, _ = load_lock(lock)
    assert plan["inference"]["event_method"] == contracts.LEGACY_DEFAULTS[("inference", "event_method")] == "bootstrap_t"
    # her LEGACY_DEFAULTS alani gercek bir plan alanidir
    for (sec, key) in contracts.LEGACY_DEFAULTS:
        assert key in contracts.DEFAULTS[sec]


# Ornek anomali verisi (svk demo --case anomaly, tohumlu ve tekrarlanabilir) icin iki eski surumun
# urettigi duzeltilmis p degerleri (ufuk 3, 6, 12). Kaynak: ea7997e ve 7e565b2 ile alinan ciktilar.
GOLDEN_P_ADJ = {"bootstrap_t": [0.003, 0.003, 0.003],            # ea7997e ve oncesi
                "control_attribution": [0.003, 0.003, 0.008]}    # 7e565b2


def test_old_format_lock_without_recorded_method_is_not_run_on_an_assumption(tmp_path, capsys):
    """Regresyon: 7e565b2 ile olusturulan kilit cb67ec1'de sessizce bootstrap_t ile hesaplaniyor,
    12 barlik duzeltilmis p 0,008'den 0,003'e degisiyordu. Artik varsayim yok."""
    out, lock = _demo(tmp_path, "anomaly", capsys)
    raw = _as_format1(lock)
    assert undetermined_fields(json.loads(raw)["plan"]) == ["event_method"]
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_METHOD_AMBIGUOUS" and e.value.detail["undetermined"] == ["event_method"]
    code, io, res = _run(out, lock, "events.csv", capsys, name="belirsiz")
    assert code == 2 and "LOCK_METHOD_AMBIGUOUS" in io.err
    assert res["decision"] == "blocked" and "members" not in res            # hicbir sayi uretilmedi
    html = (out / "belirsiz.html").read_text(encoding="utf-8")
    assert "LOCK_METHOD_AMBIGUOUS" in html and "bootstrap_t" in html and "control_attribution" in html
    assert main(["audit", "--lock", str(lock), "--out", str(out / "a.json"), "--reps", "2", "--no-power"]) == 2
    assert "LOCK_METHOD_AMBIGUOUS" in capsys.readouterr().err and not (out / "a.json").exists()
    assert lock.read_bytes() == raw


@pytest.mark.parametrize("method", ["control_attribution", "bootstrap_t"])
def test_declared_method_reproduces_the_results_of_the_version_that_used_it(tmp_path, capsys, method):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    code, _, pinned = _run(out, lock, "events.csv", capsys, name="bicim2")    # bicim 2, guncel yontem
    raw = _as_format1(lock)
    assert main(["declare-method", "--lock", str(lock), "--event-method", method, "--by", "test"]) == 0
    capsys.readouterr()
    assert lock.read_bytes() == raw                                           # kilit degismedi
    rows = [json.loads(x) for x in (lock.parent / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["type"] == "method_declaration" and rows[-1]["declared"] == {"event_method": method}
    plan, info = load_lock(lock)
    assert info["lock_format"] == 1 and info["method_version"] is None and info["method_basis"] == "declared"
    assert plan["inference"]["event_method"] == method
    code, _, res = _run(out, lock, "events.csv", capsys, name="beyan")
    assert code == 0 and [m["method"] for m in res["members"]] == [method] * 3
    assert [m["p_adj"] for m in res["members"]] == GOLDEN_P_ADJ[method]       # eski surumun sonucu
    if method == "control_attribution":
        assert [(m["effect"], m["se"], m["p"]) for m in res["members"]] == [(m["effect"], m["se"], m["p"]) for m in pinned["members"]]
        assert info["effective_sha256"] == pinned["lock"]["effective_sha256"]
    else:
        assert info["effective_sha256"] != pinned["lock"]["effective_sha256"]
    html = (out / "beyan.html").read_text(encoding="utf-8")
    assert "beyana göre alındı" in html and f"event_method = {method}" in html and "doğrulanamaz" in html
    # beyan bir kez yapilir
    other = "bootstrap_t" if method == "control_attribution" else "control_attribution"
    assert main(["declare-method", "--lock", str(lock), "--event-method", other, "--by", "test"]) == 2
    assert "DECLARATION_EXISTS" in capsys.readouterr().err
    assert create_lock(out / "plan.json", lock.parent) == lock and lock.read_bytes() == raw


def test_declaration_is_bound_to_the_lock_and_the_ledger(tmp_path, capsys):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    _as_format1(lock)
    declare_method(lock, {"event_method": "bootstrap_t"}, "test")
    p = declaration_path(lock)
    d = json.loads(p.read_text(encoding="utf-8"))
    d["declared"]["event_method"] = "control_attribution"                     # beyan sonradan degistirildi
    p.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "DECLARATION_INVALID"
    d["declared"] = {"event_method": "bootstrap_t"}
    d["plan_sha256"] = "0" * 64                                               # baska kilidin beyani
    p.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "DECLARATION_INVALID"


def test_declaration_is_refused_where_it_is_not_needed_or_wrong(tmp_path, capsys):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    with pytest.raises(LockError) as e:                                       # bicim 2: yontem kilitte
        declare_method(lock, {"event_method": "bootstrap_t"}, "test")
    assert e.value.code == "DECLARATION_NOT_NEEDED"
    _as_format1(lock)
    for bad in ({}, {"score_method": "newey_west"}, {"event_method": "hac"}):
        with pytest.raises(LockError) as e:
            declare_method(lock, bad, "test")
        assert e.value.code == "DECLARATION_INVALID"
    assert not declaration_path(lock).exists()


def test_old_format_lock_runs_without_declaration_when_nothing_is_undetermined(tmp_path, capsys):
    # (a) plan yontemi acikca yaziyor
    out, _ = _demo(tmp_path, "anomaly", capsys)
    p = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    p.update(plan_id="acik-yontem", inference={"event_method": "bootstrap_t"})
    (out / "p2.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    assert main(["lock", "--plan", str(out / "p2.json"), "--out", str(out / "l2")]) == 0
    capsys.readouterr()
    lock = out / "l2" / "acik-yontem.lock"
    raw = _as_format1(lock)
    code, _, res = _run(out, lock, "events.csv", capsys, name="acik")
    assert code == 0 and res["lock"]["method_basis"] == "plan" and lock.read_bytes() == raw
    assert [m["p_adj"] for m in res["members"]] == GOLDEN_P_ADJ["bootstrap_t"]
    # (b) yalniz yaris hipotezi: olay yontemi sonucu etkilemez
    out, lock = _demo(tmp_path, "race", capsys)
    _as_format1(lock)
    code, _, res = _run(out, lock, "events.csv", capsys, name="yaris")
    assert code == 0 and {m["method"] for m in res["members"]} == {"bootstrap_diff"}


def test_old_format_score_lock_is_also_undetermined(tmp_path, capsys):
    """Skor varsayilani da 21 Aralik'ta degisti (Newey-West -> permutasyon)."""
    out, lock = _demo(tmp_path, "score", capsys)
    _as_format1(lock)
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_METHOD_AMBIGUOUS" and e.value.detail["undetermined"] == ["score_method"]
    declare_method(lock, {"score_method": "newey_west"}, "test")
    code, _, res = _run(out, lock, "scores.csv", capsys, name="nw")
    assert code == 0 and {m["method"] for m in res["members"]} == {"newey_west"}


def test_format1_lock_shipped_on_21_december_is_untouched_and_needs_a_declaration():
    from pathlib import Path
    lock = Path(__file__).parent / "fixtures" / "kilit-bicim1-21-aralik.lock"
    before = lock.read_bytes()
    assert b"effective_plan" not in before
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_METHOD_AMBIGUOUS" and lock.read_bytes() == before
    assert not declaration_path(lock).exists()


def test_shipped_example_lock_is_in_the_pinned_format():
    from pathlib import Path
    plan, info = load_lock(Path(__file__).parent.parent / "examples" / "ornek-kilit.lock")
    assert info["lock_format"] == 2 and info["method_version"] in SUPPORTED_LOCK_METHODS


def test_lock_from_an_unsupported_method_version_is_blocked_not_silently_recomputed(tmp_path, capsys):
    assert METHOD_VERSION in SUPPORTED_LOCK_METHODS
    out, lock = _demo(tmp_path, "anomaly", capsys)
    d = json.loads(lock.read_text(encoding="utf-8"))
    d["method_version"] = "2031-01-01.1"
    _write(lock, d)
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_METHOD_UNSUPPORTED"
    code, _, res = _run(out, lock, "events.csv", capsys, name="b")
    assert code == 2 and res["decision"] == "blocked" and res["lock"]["code"] == "LOCK_METHOD_UNSUPPORTED"


def test_edited_effective_plan_or_method_version_is_detected(tmp_path, capsys):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    orig = json.loads(lock.read_text(encoding="utf-8"))
    d = copy.deepcopy(orig)
    d["effective_plan"]["inference"]["n_resamples"] = 99              # ozet guncellenmedi
    lock.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_TAMPERED"
    d["effective_sha256"] = plan_hash(d["effective_plan"])            # ozet de degistirildi, defter tutmuyor
    lock.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_NOT_IN_LEDGER"
    d = copy.deepcopy(orig)
    d["method_version"] = "2026-12-23.2"                              # surum degistirildi, defter tutmuyor
    lock.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_NOT_IN_LEDGER"
    d = copy.deepcopy(orig)
    d["effective_plan"]["hypotheses"][0]["primary"] = 3               # yazilan planla celisiyor
    d["effective_sha256"] = plan_hash(d["effective_plan"])
    lock.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_TAMPERED"


def test_audit_of_the_same_plan_locked_with_another_method_is_rejected(tmp_path, capsys):
    from svk.cli import bind_audit
    from svk.simulation import fpr_row
    out, lock = _demo(tmp_path, "anomaly", capsys)
    plan, info = load_lock(lock)
    world = "Rastgele zamanlı alarm"
    a = {"label": "1000", "reps": 1000, "gate_worlds": [world],
         "null_worlds": {world: {"reps": 1000, "families": {"A": fpr_row(30, 1000, 0.05)}}}}
    bind_audit(a, info, plan)
    (out / "a.json").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
    code, _, res = _run(out, lock, "events.csv", capsys, "--audit", str(out / "a.json"), name="yeni")
    assert code == 0 and res["decision"] == "confirmed"
    _as_format1(lock)                                                 # ayni plan ozeti, eski bicim
    declare_method(lock, {"event_method": "bootstrap_t"}, "test")     # baska yontem beyan edildi
    code, io, _ = _run(out, lock, "events.csv", capsys, "--audit", str(out / "a.json"), name="eski")
    assert code == 1 and "AUDIT_PLAN_MISMATCH" in io.err


# ---------------------------------------------------------------- bulgu 2: kullanilan yontem

def _inference_cell(html):
    m = re.search(r"Çıkarım \(kullanılan yöntem\)</t[dh]>\s*<td[^>]*>(.*?)</td>", html, re.S)
    assert m, "rapor satiri bulunamadi"
    return m.group(1)


@pytest.mark.parametrize("case,sig,method,placebo", [
    ("race", "events.csv", "bootstrap_diff", None),
    ("anomaly", "events.csv", "control_attribution", "control_attribution"),
    ("score", "scores.csv", "symbol_permutation", None),
])
def test_report_names_the_method_actually_used_per_hypothesis(tmp_path, capsys, case, sig, method, placebo):
    out, lock = _demo(tmp_path, case, capsys)
    code, _, res = _run(out, lock, sig, capsys)
    assert code == 0 and {m["method"] for m in res["members"]} == {method}
    cell = _inference_cell((out / "r.html").read_text(encoding="utf-8"))
    ids = ", ".join(dict.fromkeys(m["hypothesis"] for m in res["members"]))
    assert f"<b>{ids}:</b> {METHOD_LABEL[method]}" in cell
    others = {k: v for k, v in METHOD_LABEL.items() if k != method and v not in METHOD_LABEL[method]}
    hyp_part = cell.split("<br>")[0]
    assert not any(v in hyp_part for v in others.values())
    if case == "race":
        assert METHOD_LABEL["control_attribution"] not in cell            # bulgu: yanlis aciklama
        assert res["plan"]["inference"]["event_method"] == "control_attribution"   # plan alani boyle olsa da
    if placebo:
        assert {r["method"] for r in res["placebo"]} == {placebo} and "Plasebo testleri:" in cell
    assert res["meta"]["method_version"] == METHOD_VERSION and res["lock"]["method_version"] == METHOD_VERSION


def test_mixed_plan_lists_each_hypothesis_with_its_own_method(tmp_path, capsys):
    out, _ = _demo(tmp_path, "race", capsys)
    p = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    h2 = copy.deepcopy(p["hypotheses"][0])
    h2.pop("versus")
    h2["id"] = "H2"
    p["hypotheses"].append(h2)
    p["plan_id"] = "karisik"
    (out / "karisik.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    assert main(["lock", "--plan", str(out / "karisik.json"), "--out", str(out / "locks")]) == 0
    capsys.readouterr()
    code, _, res = _run(out, out / "locks" / "karisik.lock", "events.csv", capsys, name="k")
    assert code == 0
    assert {(m["hypothesis"], m["method"]) for m in res["members"]} == {("H1", "bootstrap_diff"), ("H2", "control_attribution")}
    cell = _inference_cell((out / "k.html").read_text(encoding="utf-8"))
    assert f'<b>H1:</b> {METHOD_LABEL["bootstrap_diff"]}' in cell and f'<b>H2:</b> {METHOD_LABEL["control_attribution"]}' in cell
