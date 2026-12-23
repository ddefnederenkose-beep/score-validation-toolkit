"""23 Aralik bagimsiz incelemesinin uc bulgusu ve karar tutarliligi.

1. Yontem denetimi eksikken kosulsuz 'confirmed' verilmez.
2. Yontem denetimi dosyasi uretildigi kilitli plana, yontem surumune ve (veri denetiminde) veri
   ozetlerine baglidir; uyumsuz dosya reddedilir.
3. Kabul kriteri (gozlenen oran <= esik) ile istatistiksel belirsizlik ayri degerlendirilir.
"""

import asyncio
import copy
import json
import re
import sys

import pytest

from svk.cli import DEMO_PLANS, main
from svk.contracts import validate_plan
from svk.report import HEADLINE
from svk.runner import evaluate_gate
from svk.simulation import fpr_row


def _demo(tmp_path, case, capsys, reps=0):
    out = tmp_path / case
    assert main(["demo", "--case", case, "--out", str(out)] + (["--audit-reps", str(reps)] if reps else [])) == 0
    capsys.readouterr()
    return out, next((out / "locks").glob("*.lock"))


def _run(out, lock, sig, capsys, *extra, name="r"):
    code = main(["run", "--lock", str(lock), "--signals", str(out / sig), "--prices", str(out / "bars.csv"),
                 "--out", str(out / f"{name}.html"), "--json", str(out / f"{name}.json"), "--synthetic", *extra])
    io = capsys.readouterr()
    res = json.loads((out / f"{name}.json").read_text(encoding="utf-8")) if code == 0 else None
    return code, io, res


def _write_audit(path, lock, null_k, reps=1000, **over):
    """Elle kurulan denetim dosyasi: sayimlar testte belirlenir, baglama gercek kilitten alinir."""
    from svk.cli import bind_audit
    from svk.lock import load_lock
    plan, info = load_lock(lock)
    world = "Rastgele zamanlı alarm" if plan["signal_kind"] == "event" else "Bilgisiz, kalıcı skor"
    a = {"label": str(reps), "reps": reps, "gate_worlds": [world],
         "null_worlds": {world: {"reps": reps, "families": {f: fpr_row(null_k, reps, v["alpha"])
                                                             for f, v in plan["families"].items()}}}}
    bind_audit(a, info, plan)
    a["binding"].update(over)
    path.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------- bulgu 1

def test_finding1_missing_audit_never_gives_unconditional_confirmation(tmp_path, capsys):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    code, io, res = _run(out, lock, "events.csv", capsys)
    assert code == 0 and res["decision"] == "confirmed_conditional" and res["gate"]["status"] == "partial"
    assert any(c["code"] == "SYNTHETIC_NULL" and c["status"] == "not_run" for c in res["gate"]["checks"])
    # denetim tamamlaninca ayni veri ve kilitle kosulsuz dogrulama
    code, io, res = _run(out, lock, "events.csv", capsys, "--audit", str(_write_audit(out / "a.json", lock, 40)), name="r2")
    assert res["decision"] == "confirmed" and res["gate"]["status"] == "pass"
    # tekrar sayisi yetersiz bir denetim eksik sayilir
    code, io, res = _run(out, lock, "events.csv", capsys, "--audit", str(_write_audit(out / "b.json", lock, 2, reps=50)), name="r3")
    assert res["decision"] == "confirmed_conditional"


def test_finding1_gate_switched_off_in_plan_is_conditional_too():
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["gate"] = {"enabled": False}
    g = evaluate_gate(validate_plan(plan), {}, None)
    assert g["status"] == "partial" and g["checks"][0]["code"] == "GATE_OFF"


def test_finding1_score_needs_both_synthetic_and_own_data_audit(tmp_path, capsys):
    out, lock = _demo(tmp_path, "score", capsys)
    audit = _write_audit(out / "a.json", lock, 30)
    code, io, res = _run(out, lock, "scores.csv", capsys, "--audit", str(audit))
    assert res["decision"] == "confirmed_conditional"
    assert {c["code"]: c["status"] for c in res["gate"]["checks"]} == {"SYNTHETIC_NULL": "pass", "DATA_SHUFFLE": "not_run"}


# ---------------------------------------------------------------- bulgu 2

def test_finding2_audit_of_another_plan_is_rejected(tmp_path, capsys):
    """Incelemedeki ornek: anomali planinin denetimi skor analizine verilir."""
    a_out, a_lock = _demo(tmp_path, "anomaly", capsys)
    s_out, s_lock = _demo(tmp_path, "score", capsys)
    wrong = _write_audit(a_out / "a.json", a_lock, 40)
    code, io, _ = _run(s_out, s_lock, "scores.csv", capsys, "--audit", str(wrong))
    assert code == 1 and "[AUDIT_PLAN_MISMATCH]" in io.err and not (s_out / "r.json").exists()


def test_finding2_audit_must_be_bound_to_method_version_and_data(tmp_path, capsys):
    out, lock = _demo(tmp_path, "score", capsys)
    old = _write_audit(out / "old.json", lock, 30, method_version="2026-12-01.0")
    assert _run(out, lock, "scores.csv", capsys, "--audit", str(old))[1].err.count("[AUDIT_VERSION_MISMATCH]") == 1
    bare = json.loads(old.read_text(encoding="utf-8"))
    del bare["binding"]
    (out / "bare.json").write_text(json.dumps(bare), encoding="utf-8")
    code, io, _ = _run(out, lock, "scores.csv", capsys, "--audit", str(out / "bare.json"))
    assert code == 1 and "[AUDIT_UNBOUND]" in io.err
    # kendi veride karistirma denetimi: ayni kilit, baska veri dosyasi
    assert main(["audit", "--lock", str(lock), "--out", str(out / "full.json"), "--reps", "200", "--no-power",
                 "--signals", str(out / "scores.csv"), "--prices", str(out / "bars.csv"), "--shuffle-reps", "200"]) == 0
    capsys.readouterr()
    code, io, res = _run(out, lock, "scores.csv", capsys, "--audit", str(out / "full.json"), name="ok")
    assert code == 0 and {c["code"] for c in res["gate"]["checks"]} == {"SYNTHETIC_NULL", "DATA_SHUFFLE"}
    assert all(c["status"] != "not_run" for c in res["gate"]["checks"])
    other = out / "scores2.csv"
    lines = (out / "scores.csv").read_text(encoding="utf-8").splitlines()
    other.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    code, io, _ = _run(out, lock, "scores2.csv", capsys, "--audit", str(out / "full.json"), name="bad")
    assert code == 1 and "[AUDIT_DATA_MISMATCH]" in io.err


# ---------------------------------------------------------------- bulgu 3

def test_finding3_acceptance_criterion_and_statistical_uncertainty_are_separate():
    r = fpr_row(102, 2000, 0.05)                    # incelemedeki ornek: yuzde 5,1
    assert r["criterion"] == "not_met" and r["statistical"] == "consistent"
    assert fpr_row(100, 2000, 0.05)["criterion"] == "met"           # tam esik: karsilandi
    assert fpr_row(60, 2000, 0.05) == {**fpr_row(60, 2000, 0.05), "criterion": "met", "statistical": "below"}
    assert fpr_row(160, 2000, 0.05)["statistical"] == "above"

    vp = validate_plan(DEMO_PLANS["anomaly"])

    def gate(k):
        return evaluate_gate(vp, {}, {"null_worlds": {"w": {"reps": 2000, "families": {"A": {"false_rejects": k}}}}})
    g = gate(102)
    assert g["status"] == "partial" and g["checks"][0]["status"] == "criterion_not_met"
    assert "Kabul kriteri karşılanmadı" in g["checks"][0]["detail"] and "102/2000" in g["checks"][0]["detail"]
    assert gate(100)["status"] == "pass" and gate(160)["status"] == "fail"
    # dosyadaki turetilmis alanlar yaniltici olsa da sayimdan yeniden hesaplanir
    lying = {"null_worlds": {"w": {"reps": 2000, "families": {"A": {
        "false_rejects": 102, "rate": 0.01, "ci": [0.0, 0.02], "criterion": "met", "statistical": "below"}}}}}
    assert evaluate_gate(vp, {}, lying)["status"] == "partial"


def test_finding3_criterion_not_met_makes_the_decision_conditional(tmp_path, capsys):
    out, lock = _demo(tmp_path, "anomaly", capsys)
    code, io, res = _run(out, lock, "events.csv", capsys, "--audit", str(_write_audit(out / "a.json", lock, 51)))
    assert res["decision"] == "confirmed_conditional"
    html = (out / "r.html").read_text(encoding="utf-8")
    assert "Karşılanmadı" in html and "Kriterden ayırt edilemiyor" in html and "Kriter karşılanmadı" in html


# ---------------------------------------------------------------- tutarlilik

def _mcp(config, calls):
    from mcp import Client, StdioServerParameters

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "svk.cli", "mcp", "--config", str(config)])
        out = {}
        async with Client(params) as c:
            for ids in calls:
                rid = (await c.call_tool("run_validation", ids)).structured_content["run_id"]
                for _ in range(600):
                    st = (await c.call_tool("get_run_status", {"run_id": rid})).structured_content
                    if st["status"] not in ("queued", "running"):
                        break
                    await asyncio.sleep(0.1)
                out[ids["lock_id"]] = (st, (await c.call_tool("get_report_summary", {"run_id": rid})).structured_content,
                                       (await c.call_tool("explain_result", {"run_id": rid})).structured_content, rid)
        return out
    return asyncio.run(go())


def test_html_cli_and_mcp_report_the_same_decision(tmp_path, capfd):
    capsys = capfd          # MCP istemcisi gercek stderr ister; yakalama dosya tanimlayici duzeyinde
    pytest.importorskip("mcp")
    from svk.synth import make_world, write_csv
    root = tmp_path
    cases = {}
    out, lock = _demo(root, "anomaly", capsys)
    cases["tam"] = (out, lock, "events.csv", _write_audit(out / "denetim-tam.json", lock, 40), "confirmed")
    cases["kosullu"] = (out, lock, "events.csv", None, "confirmed_conditional")
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["plan_id"] = "tetik-v1"
    vp = validate_plan(plan)
    t = root / "tetik"
    t.mkdir()
    (t / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    panel, sig, _ = make_world(vp, {"alarm": "triggered", "trigger_mult": 3.5}, 5)
    write_csv(panel, sig, vp, t, "event")
    assert main(["lock", "--plan", str(t / "plan.json"), "--out", str(t / "locks")]) == 0
    tl = t / "locks" / "tetik-v1.lock"
    cases["guvenilmez"] = (t, tl, "events.csv", _write_audit(t / "a.json", tl, 40), "confirmed_unreliable")
    r_out, r_lock = _demo(root, "race", capsys)
    cases["yaris"] = (r_out, r_lock, "events.csv", None, "not_confirmed")
    capsys.readouterr()

    cfg = {"root": str(root), "runs_dir": "runs", "datasets": {}, "locks": {}, "audits": {}}
    seen = {}
    for name, (out, lock, sigf, audit, expected) in cases.items():
        code, io, res = _run(out, lock, sigf, capsys, *(["--audit", str(audit)] if audit else []), name=name)
        html = (out / f"{name}.html").read_text(encoding="utf-8")
        cli = re.search(r"karar: (\S+)", io.out).group(1)
        meta = re.search(r'<meta name="svk-decision" content="([^"]+)">', html).group(1)
        assert code == 0 and cli == res["decision"] == meta == expected
        assert HEADLINE[expected] in html
        assert sum(h in html for h in HEADLINE.values()) == 1          # tek bir baslik karari
        rel = lambda p: str(p.relative_to(root))  # noqa: E731
        cfg["datasets"][f"veri-{name}"] = {"signals": rel(out / sigf), "prices": rel(out / "bars.csv"), "synthetic": True}
        cfg["locks"][f"kilit-{name}"] = rel(lock)
        if audit:
            cfg["audits"][f"kilit-{name}"] = rel(audit)
        seen[name] = res
    (root / "local.json").write_text(json.dumps(cfg), encoding="utf-8")
    got = _mcp(root / "local.json", [{"dataset_id": f"veri-{n}", "lock_id": f"kilit-{n}"} for n in cases])
    for name, (_, _, _, _, expected) in cases.items():
        st, summary, explain, rid = got[f"kilit-{name}"]
        assert st["status"] == "completed"
        assert summary["decision"] == explain["decision"] == expected
        assert explain["headline"] == HEADLINE[expected]
        mcp_html = (root / "runs" / rid / "report.html").read_text(encoding="utf-8")
        assert f'<meta name="svk-decision" content="{expected}">' in mcp_html
        for h, m in zip(summary["hypotheses"], seen[name]["members"]):
            assert (h["decision"], h["p_adjusted"], h["effect"]) == (m["decision"], m["p_adj"], m["effect"])
    assert "METHOD_GATE_PARTIAL" in got["kilit-kosullu"][1]["warnings"]
    assert "METHOD_GATE_FAILED" in got["kilit-guvenilmez"][1]["warnings"]
    assert not {"METHOD_GATE_PARTIAL", "METHOD_GATE_FAILED"} & set(got["kilit-tam"][1]["warnings"])


def test_mcp_rejects_a_mismatched_audit_instead_of_running(tmp_path, capsys):
    pytest.importorskip("mcp")
    from svk.mcp_server import Workspace, do_run, do_status
    a_out, a_lock = _demo(tmp_path, "anomaly", capsys)
    s_out, s_lock = _demo(tmp_path, "score", capsys)
    wrong = _write_audit(a_out / "a.json", a_lock, 40)
    cfg = {"root": str(tmp_path), "runs_dir": "runs",
           "datasets": {"skor": {"signals": "score/scores.csv", "prices": "score/bars.csv", "synthetic": True}},
           "locks": {"skor-kilidi": str(s_lock.relative_to(tmp_path))},
           "audits": {"skor-kilidi": str(wrong.relative_to(tmp_path))}}
    (tmp_path / "local.json").write_text(json.dumps(cfg), encoding="utf-8")
    ws = Workspace(tmp_path / "local.json")
    r = do_run(ws, "skor", "skor-kilidi", wait=True)
    assert r["status"] == "error" and do_status(ws, r["run_id"])["error_code"] == "AUDIT_PLAN_MISMATCH"


# ---------------------------------------------------------------- bulgu 4 (alarm kaynagi)

def _gate_with_origin(verdict, gated=True):
    vp = validate_plan(DEMO_PLANS["anomaly"])
    audit = {"null_worlds": {"w": {"reps": 1000, "families": {"A": {"false_rejects": 40}}}}}
    placebo = [{"kind": k, "hypothesis": "H1", "status": "pass", "n": 50, "p_adj": 0.5} for k in ("pre", "symbol", "day")]
    origin = {"event_type": "anomaly", "gated": gated, "verdict": verdict, "best_lag": 0,
              "lags": [{"lag": 0, "auc": 0.58}]}
    return evaluate_gate(vp, {"placebo": placebo, "origin": [origin]}, audit)


def test_finding4_unclear_or_missing_alarm_origin_cannot_give_unconditional_confirmation():
    """Diger butun denetimler gecse bile, alarm teshisinin gerekli oldugu planda yalnizca acik bir
    'bag gorulmedi' sonucu kosulsuz dogrulamaya izin verir."""
    assert _gate_with_origin("not_detected")["status"] == "pass"
    for verdict, status in (("unclear", "inconclusive"), ("not_run", "not_run")):
        g = _gate_with_origin(verdict)
        assert g["status"] == "partial"
        assert [c["status"] for c in g["checks"] if c["code"] == "ALARM_ORIGIN"] == [status]
    assert _gate_with_origin("price_derived")["status"] == "fail"
    # teshisin gerekli olmadigi planda (yaris) kapiya girmez
    for verdict in ("unclear", "not_run", "price_derived"):
        g = _gate_with_origin(verdict, gated=False)
        assert g["status"] == "pass" and not any(c["code"] == "ALARM_ORIGIN" for c in g["checks"])


def test_finding4_plan_where_diagnosis_cannot_run_is_conditional_end_to_end(tmp_path, capsys):
    """20 olaydan azinda teshis yapilamaz (not_run). Sentetik denetim gecse de karar kosullu
    kalir; rapor nedenini yazar."""
    from svk.synth import make_world, write_csv
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan.update(plan_id="az-olay-v1")
    plan["hypotheses"][0].update(min_events=10, min_days=5)
    vp = validate_plan(plan)
    out = tmp_path / "az"
    out.mkdir()
    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    # az olayli dunya: teshis icin 20 olay gerekir, burada daha azi kalir; etki buyuk
    panel, sig, _ = make_world(vp, {"n_days": 34, "n_symbols": 2, "event_rate": 0.25, "vol_effect": 3.0}, 3)
    write_csv(panel, sig, vp, out, "event")
    assert main(["lock", "--plan", str(out / "plan.json"), "--out", str(out / "locks")]) == 0
    lock = out / "locks" / "az-olay-v1.lock"
    capsys.readouterr()
    code, io, res = _run(out, lock, "events.csv", capsys, "--audit", str(_write_audit(out / "a.json", lock, 40)))
    assert code == 0 and res["origin"][0]["verdict"] == "not_run"
    origin = [c for c in res["gate"]["checks"] if c["code"] == "ALARM_ORIGIN"]
    assert origin and origin[0]["status"] == "not_run" and res["gate"]["status"] != "pass"
    assert res["decision"] != "confirmed"
    if res["decision"].startswith("confirmed"):
        assert "Alarmın kaynağı" in (out / "r.html").read_text(encoding="utf-8")
