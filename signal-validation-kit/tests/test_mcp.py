"""MCP: gercek bir stdio istemcisiyle komut satiri esligi, reddedilen istekler, veri siniri."""

import asyncio
import json
import sys

import pytest

pytest.importorskip("mcp")

from svk.mcp_server import ToolRefusal, Workspace, do_run, do_summary, do_validate  # noqa: E402


TOOLS = ["server_info", "validate_inputs", "run_validation", "get_run_status", "get_report_summary",
         "explain_result", "check_sufficiency"]


@pytest.fixture
def ws_dir(demo, tmp_path):
    out, res = demo
    cfg = {"root": str(out), "runs_dir": "runs",
           "datasets": {"demo-anomali": {"signals": "events.csv", "prices": "bars.csv", "synthetic": True},
                        "kacak": {"signals": "../../etc/passwd", "prices": "bars.csv"}},
           "locks": {"demo-anomaly-v1": "locks/demo-anomaly-v1.lock"}}
    path = tmp_path / "local.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path, out, res


def _call_all(config, calls):
    from mcp import Client, StdioServerParameters

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "svk.cli", "mcp", "--config", str(config)])
        out = []
        async with Client(params) as c:
            names = [t.name for t in (await c.list_tools()).tools]
            for name, args in calls:
                if name == "_wait":
                    for _ in range(300):
                        st = (await c.call_tool("get_run_status", {"run_id": out[-1]["run_id"]})).structured_content
                        if st["status"] not in ("queued", "running"):
                            break
                        await asyncio.sleep(0.1)
                    out.append(st)
                elif name == "_summary":
                    out.append((await c.call_tool("get_report_summary", {"run_id": out[-1]["run_id"]})).structured_content)
                else:
                    out.append((await c.call_tool(name, args)).structured_content)
        return names, out
    return asyncio.run(go())


def test_stdio_client_matches_cli(ws_dir):
    """Ek MCP kosulu: ayni girdiyle komut satiri ve gercek MCP istemcisi ayni kararlari, ornek
    sayilarini ve sayisal alanlari verir."""
    config, out, res = ws_dir
    ids = {"dataset_id": "demo-anomali", "lock_id": "demo-anomaly-v1"}
    names, r = _call_all(config, [("server_info", {}), ("validate_inputs", ids), ("run_validation", ids),
                                  ("_wait", {}), ("_summary", {}), ("run_validation", ids)])
    assert names == TOOLS
    info, val, start, done, summary, again = r
    assert info["datasets"] == ["demo-anomali", "kacak"] and val["ok"] and val["located"] == res["flow"]["located"]
    assert done["status"] == "completed" and summary["decision"] == res["decision"]
    assert len(summary["hypotheses"]) == len(res["members"])
    for h, m in zip(summary["hypotheses"], res["members"]):
        assert (h["id"], h["horizon_bars"], h["n"], h["eligible_days"], h["decision"]) == (
            m["hypothesis"], m["horizon"], m["n"], m["n_days"], m["decision"])
        assert h["effect"] == m["effect"] and h["p_adjusted"] == m["p_adj"]
    assert again == {"run_id": start["run_id"], "status": "completed", "reused": True, "error_code": None}
    # yanitlarda yol, ham satir ya da HTML yok
    blob = json.dumps(r, ensure_ascii=False)
    assert str(out) not in blob and "<html" not in blob and "S01" not in blob
    assert (out / "runs" / start["run_id"] / "report.html").is_file()


def test_refusals(ws_dir):
    config, out, _ = ws_dir
    ws = Workspace(config)
    for ds, lk, code in [("baska-calisma", "demo-anomaly-v1", "UNKNOWN_DATASET"),
                         ("demo-anomali", "yok", "UNKNOWN_LOCK"),
                         ("../../etc/passwd", "demo-anomaly-v1", "INVALID_DATASET_ID"),
                         ("demo-anomali", "locks/x.lock", "INVALID_LOCK_ID"),
                         ("demo-anomali; rm -rf /", "demo-anomaly-v1", "INVALID_DATASET_ID"),
                         ("kacak", "demo-anomaly-v1", "OUTSIDE_ROOT")]:
        with pytest.raises(ToolRefusal) as e:
            do_run(ws, ds, lk)
        assert e.value.code == code
    with pytest.raises(ToolRefusal) as e:
        do_summary(ws, "../runs")
    assert e.value.code == "INVALID_RUN_ID"
    with pytest.raises(ToolRefusal) as e:
        do_summary(ws, "r0000000000000000")
    assert e.value.code == "UNKNOWN_RUN"


def test_broken_lock_is_blocked_not_run(ws_dir):
    config, out, _ = ws_dir
    lock = out / "locks" / "demo-anomaly-v1.lock"
    obj = json.loads(lock.read_text(encoding="utf-8"))
    obj["plan"]["hypotheses"][0]["horizons"] = [3, 6, 9]
    lock.write_text(json.dumps(obj), encoding="utf-8")
    ws = Workspace(config)
    assert do_validate(ws, "demo-anomali", "demo-anomaly-v1") == {
        "ok": False, "lock_state": "blocked", "error_code": "LOCK_TAMPERED"}
    r = do_run(ws, "demo-anomali", "demo-anomaly-v1", wait=True)
    assert r["status"] == "blocked"
    s = do_summary(ws, r["run_id"])
    assert s["decision"] == "blocked" and s["error_code"] == "LOCK_TAMPERED" and "hypotheses" not in s


def test_server_has_no_tool_that_writes_plans_or_locks(ws_dir):
    from svk.mcp_server import build_server
    server, _ = build_server(ws_dir[0])
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == set(TOOLS)


def test_file_size_limit_refuses(ws_dir, tmp_path):
    config, out, _ = ws_dir
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["limits"] = {"max_file_mb": 0}
    small = tmp_path / "small.json"
    small.write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(ToolRefusal) as e:
        do_run(Workspace(small), "demo-anomali", "demo-anomaly-v1", wait=True)
    assert e.value.code == "FILE_TOO_LARGE"


def test_failure_log_and_status_carry_no_raw_data(ws_dir, monkeypatch, caplog):
    """Calistirma hata verirse gunluge ve durum dosyasina yalnizca hata turu ve kodu yazilir;
    hata mesajindaki veri satiri hicbir yere sizmaz."""
    config, out, _ = ws_dir
    import svk.runner

    def boom(**kw):
        raise ValueError("2026-01-05T10:05:00+03:00,S01,101.25,GIZLI-SATIR")

    monkeypatch.setattr(svk.runner, "run", boom)
    ws = Workspace(config)
    ws.max_seconds = 0                      # sunucu sureci icinde calistir ki sahte hata devreye girsin
    with caplog.at_level("DEBUG"):
        r = do_run(ws, "demo-anomali", "demo-anomaly-v1", wait=True)
    assert r["status"] == "error"
    status_text = (ws.run_dir(r["run_id"]) / "status.json").read_text(encoding="utf-8")
    for text in (caplog.text, status_text, json.dumps(do_summary(ws, r["run_id"]))):
        assert "GIZLI" not in text and "101.25" not in text and "S01" not in text
    assert "ValueError" in caplog.text and "INTERNAL_ERROR" in status_text


def test_time_limit_stops_the_run(ws_dir, tmp_path):
    """Sure siniri: analiz ayri surecte calisir; siniri asan surec sonlandirilir ve durum
    TIMEOUT olur. Sinir yeterliyken ayni girdiler normal tamamlanir."""
    config, out, res = ws_dir
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["limits"], cfg["runs_dir"] = {"max_run_seconds": 0.05}, "runs-kisa"
    short = tmp_path / "short.json"
    short.write_text(json.dumps(cfg), encoding="utf-8")
    ws = Workspace(short)
    r = do_run(ws, "demo-anomali", "demo-anomaly-v1", wait=True)
    assert r["status"] == "error" and ws.status(r["run_id"])["error_code"] == "TIMEOUT"
    ok = do_run(Workspace(config), "demo-anomali", "demo-anomaly-v1", wait=True)
    assert ok["status"] == "completed"
    assert do_summary(Workspace(config), ok["run_id"])["decision"] == res["decision"]


def test_explain_result_gives_fixed_plain_text_without_data(ws_dir):
    """Aciklama araci rapordaki sade ozetle ayni metni verir; ham satir, yol ya da HTML tasimaz."""
    from svk.report import NOT_CLAIMED, plain_summary
    config, out, res = ws_dir
    ids = {"dataset_id": "demo-anomali", "lock_id": "demo-anomaly-v1"}
    _, r = _call_all(config, [("run_validation", ids), ("_wait", {})])
    run_id = r[0]["run_id"]
    _, (ex, bad) = _call_all(config, [("explain_result", {"run_id": run_id}), ("explain_result", {"run_id": "yok"})])
    assert ex["status"] == "completed" and ex["decision"] == res["decision"]
    assert ex["not_claimed"] == NOT_CLAIMED and ex["next_step"]
    assert [x["question"] for x in ex["rows"]] == ["Veri kalitesi", "Yöntemin güvenilirliği", "Sonuç"]
    assert {c["code"] for c in ex["gate_checks"]} >= {"PLACEBO_PRE", "PLACEBO_SYMBOL", "PLACEBO_DAY"}
    assert bad["status"] == "refused" and bad["error_code"]
    blob = json.dumps(ex, ensure_ascii=False)
    assert str(out) not in blob and "<" not in blob and "S01" not in blob


def test_check_sufficiency_runs_in_background_and_caches(ws_dir, monkeypatch):
    import svk.mcp_server as m
    from svk.mcp_server import do_sufficiency
    monkeypatch.setattr(m, "SUFF_REPS", 4)
    ws = Workspace(ws_dir[0])
    first = do_sufficiency(ws, "demo-anomali", "demo-anomaly-v1")
    assert first == {"status": "queued"}
    assert do_sufficiency(ws, "demo-anomali", "demo-anomaly-v1")["status"] in {"running", "completed"}
    done = do_sufficiency(ws, "demo-anomali", "demo-anomaly-v1", wait=True)
    assert done["status"] == "completed" and done["n_symbols"] == 8 and done["data_days"] == 40
    assert done["days_tried"] == [40, 80] and len(done["answers"]) == 4 and done["reps"] == 4
    assert all(0 <= a["power_at_data_days"] <= 1 for a in done["answers"])
    assert do_sufficiency(ws, "demo-anomali", "demo-anomaly-v1") == done        # saklanan sonuc
    with pytest.raises(ToolRefusal):
        do_sufficiency(ws, "kacak", "demo-anomaly-v1")


# ---------------------------------------------------------------- onbellek ve yontem beyani

def _old_format_ws(tmp_path, with_ledger=True, synthetic=True):
    """Yontem surumu tasimayan (bicim 1) kilitli bir calisma alani."""
    from svk.cli import main
    from svk.lock import canonical, sha256_bytes
    out = tmp_path / "d"
    assert main(["demo", "--case", "anomaly", "--out", str(out)]) == 0
    lock = out / "locks" / "demo-anomaly-v1.lock"
    d = json.loads(lock.read_text(encoding="utf-8"))
    for k in ("lock_format", "method_version", "effective_sha256", "effective_plan"):
        d.pop(k)
    lock.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    ledger = lock.parent / "ledger.jsonl"
    if with_ledger:
        body = {k: d[k] for k in ("plan_id", "plan_sha256", "source_sha256", "locked_at_utc", "svk_version", "approver")}
        body["prev"] = "0" * 64
        body["entry_sha256"] = sha256_bytes(canonical(body))
        ledger.write_text(json.dumps(body, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    else:
        ledger.unlink()
    cfg = {"root": str(out), "runs_dir": "runs",
           "datasets": {"a": {"signals": "events.csv", "prices": "bars.csv", "synthetic": synthetic}},
           "locks": {"k": "locks/demo-anomaly-v1.lock"}}
    path = tmp_path / "local.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path, out, lock


def test_cache_blocked_result_is_not_reused_after_method_is_declared(tmp_path, capsys):
    """Yon 1: beyan yokken 'blocked'; beyan yapilinca ayni kilit dosyasiyla yeni calistirma."""
    from svk.lock import declare_method
    config, out, lock = _old_format_ws(tmp_path)
    raw = lock.read_bytes()
    ws = Workspace(config)
    r1 = do_run(ws, "a", "k", wait=True)
    assert r1["status"] == "blocked" and do_summary(ws, r1["run_id"])["error_code"] == "LOCK_METHOD_AMBIGUOUS"
    assert do_run(ws, "a", "k", wait=True) == {"run_id": r1["run_id"], "status": "blocked", "reused": True}
    declare_method(lock, {"event_method": "control_attribution"}, "test")
    assert lock.read_bytes() == raw
    r2 = do_run(ws, "a", "k", wait=True)
    assert r2["run_id"] != r1["run_id"] and r2 == {"run_id": r2["run_id"], "status": "completed", "reused": False}
    s = do_summary(ws, r2["run_id"])
    assert s["decision"] != "blocked" and [h["p_adjusted"] for h in s["hypotheses"]] == [0.003, 0.003, 0.008]
    assert do_run(ws, "a", "k", wait=True) == {"run_id": r2["run_id"], "status": "completed", "reused": True}
    # yeni bir sunucu sureci de (bos bellek, ayni runs klasoru) ayni dogrulamayi yapar
    assert do_run(Workspace(config), "a", "k", wait=True)["run_id"] == r2["run_id"]


@pytest.mark.parametrize("change", ["removed", "replaced", "edited", "ledger_broken"])
def test_cache_completed_result_is_not_reused_after_declaration_changes(tmp_path, capsys, change):
    """Yon 2: beyanla 'completed'; beyan kalkar, degisir ya da defter bozulursa eski sonuc donmez."""
    from svk.lock import declaration_path, declare_method
    config, out, lock = _old_format_ws(tmp_path, with_ledger=change in ("edited", "ledger_broken"))
    ws = Workspace(config)
    declare_method(lock, {"event_method": "control_attribution"}, "test")
    r1 = do_run(ws, "a", "k", wait=True)
    assert r1["status"] == "completed"
    assert [h["p_adjusted"] for h in do_summary(ws, r1["run_id"])["hypotheses"]] == [0.003, 0.003, 0.008]
    p = declaration_path(lock)
    if change == "removed":
        p.unlink()
        want, code = "blocked", "LOCK_METHOD_AMBIGUOUS"
    elif change == "replaced":                       # defter yokken beyan baska yontemle yeniden yapildi
        p.unlink()
        declare_method(lock, {"event_method": "bootstrap_t"}, "test")
        want, code = "completed", None
    elif change == "edited":                         # beyan dosyasi elle degistirildi, defter tutmuyor
        d = json.loads(p.read_text(encoding="utf-8"))
        d["declared"]["event_method"] = "bootstrap_t"
        p.write_text(json.dumps(d), encoding="utf-8")
        want, code = "blocked", "DECLARATION_INVALID"
    else:                                            # defter bozuldu
        f = lock.parent / "ledger.jsonl"
        f.write_text(f.read_text(encoding="utf-8").replace('"declared_by": "test"', '"declared_by": "baskasi"'),
                     encoding="utf-8")
        want, code = "blocked", "LEDGER_BROKEN"
    r2 = do_run(ws, "a", "k", wait=True)
    assert r2["run_id"] != r1["run_id"] and r2["status"] == want and r2["reused"] is False
    s = do_summary(ws, r2["run_id"])
    if code:
        assert s["decision"] == "blocked" and s["error_code"] == code and "hypotheses" not in s
    else:
        assert [h["p_adjusted"] for h in s["hypotheses"]] == [0.003, 0.003, 0.003]      # yeni beyanin sonucu
    assert do_run(ws, "a", "k", wait=True) == {"run_id": r2["run_id"], "status": want, "reused": True}


def test_cache_key_includes_the_synthetic_label(tmp_path, capsys):
    config, out, lock = _old_format_ws(tmp_path)
    from svk.lock import declare_method
    declare_method(lock, {"event_method": "control_attribution"}, "test")
    r1 = do_run(Workspace(config), "a", "k", wait=True)
    assert "SENTETİK" in (out / "runs" / r1["run_id"] / "report.html").read_text(encoding="utf-8")
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["datasets"]["a"]["synthetic"] = False
    config.write_text(json.dumps(cfg), encoding="utf-8")
    r2 = do_run(Workspace(config), "a", "k", wait=True)
    assert r2["run_id"] != r1["run_id"] and r2["reused"] is False and r2["status"] == "completed"
    html = (out / "runs" / r2["run_id"] / "report.html").read_text(encoding="utf-8")
    assert "GERÇEK" in html and "SENTETİK VERİ" not in html
