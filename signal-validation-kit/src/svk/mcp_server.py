"""Yerel MCP sunucusu (stdio). Komut satiriyla ayni ``runner.run`` islevini cagirir.

Sinirlar:
* Arac girdileri yalnizca kimliktir (veri kumesi, kilit, calistirma). Serbest dosya yolu, URL,
  komut ya da ifade kabul edilmez.
* Kimlikler yerel ayar dosyasindaki kayitlara cozulur; cozulen her yol izinli kokun icinde
  olmak zorundadir.
* Asistan plan yazamaz, kilit olusturamaz, ufuk degistiremez. Kilit yalnizca komut satirinda,
  analistin denetiminde olusur.
* Yanitlarda ham satir, dosya yolu ya da HTML bulunmaz: yalnizca kodlar, sayimlar ve ozet.
* Standart cikti yalnizca MCP mesajlari tasir. Gunlukler standart hataya, ham veri icermeden
  yazilir.
* Ag portu acilmaz, ag cagrisi yapilmaz.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from .lock import LockError, canonical, load_lock, sha256_bytes, sha256_file
from .mcp_models import Explanation, Info, RunState, Sufficiency, Summary, Validation

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
log = logging.getLogger("svk.mcp")


class ToolRefusal(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Workspace:
    """Yerel ayar: izinli kok, veri kumesi ve kilit kayitlari, calistirma klasoru."""

    def __init__(self, config_path: str | Path):
        cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
        self.root = Path(cfg["root"]).resolve(strict=True)
        self.datasets = cfg.get("datasets", {})
        self.locks = cfg.get("locks", {})
        # kilit kimligi -> yontem denetimi dosyasi (svk audit ciktisi). Yoksa sonuc kosullu kalir.
        self.audits = cfg.get("audits", {})
        lim = cfg.get("limits", {})
        self.max_bytes = int(lim.get("max_file_mb", 200)) * 1024 * 1024
        self.max_concurrent = int(lim.get("max_concurrent", 1))
        # 0: sinir yok, analiz sunucu sureci icinde calisir
        self.max_seconds = float(lim.get("max_run_seconds", 900))
        self.runs = self._inside(cfg.get("runs_dir", "runs"), must_exist=False)
        self.runs.mkdir(parents=True, exist_ok=True)
        self._sem = threading.Semaphore(self.max_concurrent)
        self._threads: dict[str, threading.Thread] = {}
        self._mutex = threading.Lock()
        for name in list(self.datasets) + list(self.locks):
            if not ID_RE.match(name):
                raise ValueError(f"gecersiz kimlik: {name!r}")

    def _inside(self, rel: str, must_exist: bool = True) -> Path:
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise ToolRefusal("OUTSIDE_ROOT")
        if must_exist and not p.is_file():
            raise ToolRefusal("FILE_MISSING")
        return p

    @staticmethod
    def _id(value, code):
        if not isinstance(value, str) or not ID_RE.match(value):
            raise ToolRefusal(code)
        return value

    def resolve(self, dataset_id: str, lock_id: str):
        ds = self.datasets.get(self._id(dataset_id, "INVALID_DATASET_ID"))
        if ds is None:
            raise ToolRefusal("UNKNOWN_DATASET")
        lk = self.locks.get(self._id(lock_id, "INVALID_LOCK_ID"))
        if lk is None:
            raise ToolRefusal("UNKNOWN_LOCK")
        sig, px, lock = self._inside(ds["signals"]), self._inside(ds["prices"]), self._inside(lk)
        cal = self._inside(ds["calendar"]) if ds.get("calendar") else None
        for f in (sig, px):
            if f.stat().st_size > self.max_bytes:
                raise ToolRefusal("FILE_TOO_LARGE")
        return sig, px, lock, bool(ds.get("synthetic", False)), cal

    def audit_for(self, lock_id: str) -> Path | None:
        rel = self.audits.get(lock_id)
        return self._inside(rel) if rel else None

    # --- calistirma kayitlari ---------------------------------------------------------------
    def run_dir(self, run_id: str) -> Path:
        return self.runs / self._id(run_id, "INVALID_RUN_ID")

    def status(self, run_id: str) -> dict:
        f = self.run_dir(run_id) / "status.json"
        if not f.is_file():
            raise ToolRefusal("UNKNOWN_RUN")
        st = json.loads(f.read_text(encoding="utf-8"))
        if st["status"] in {"queued", "running"} and st.get("pid") != os.getpid():
            st.update(status="error", error_code="INTERRUPTED")
        return st

    def _write_status(self, run_id: str, **kw):
        d = self.run_dir(run_id)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "status.json.tmp"
        tmp.write_text(json.dumps({"run_id": run_id, "pid": os.getpid(), **kw}), encoding="utf-8")
        tmp.replace(d / "status.json")


def _warnings(res: dict) -> list[str]:
    w = set()
    for m in res.get("members", []):
        if m["decision"] == "insufficient_data":
            w.add("MIN_SAMPLE")
        if m["decision"] == "not_computable":
            w.add("NOT_COMPUTABLE")
    q = res.get("quality", {})
    if q.get("prices", {}).get("invalid_ohlc") or q.get("prices", {}).get("duplicate_bars"):
        w.add("PRICE_QUALITY")
    if q.get("signals", {}).get("duplicate_rows") or q.get("signals", {}).get("bad_timestamps"):
        w.add("SIGNAL_QUALITY")
    if q.get("signals", {}).get("naive_timestamps") or q.get("prices", {}).get("naive_timestamps"):
        w.add("NAIVE_TIMESTAMPS")
    if res.get("flow", {}).get("excluded_at_location", {}).get("LEAK_AFTER_ENTRY"):
        w.add("LEAKAGE_EXCLUDED")
    if "audit" not in res:
        w.add("NO_METHOD_AUDIT")
    if any(o["verdict"] == "price_derived" for o in res.get("origin", [])):
        w.add("ALARM_PRICE_DERIVED")
    gate = res.get("gate", {}).get("status")
    if gate == "fail":
        w.add("METHOD_GATE_FAILED")
    elif gate == "partial":
        w.add("METHOD_GATE_PARTIAL")
    if any(c["status"] == "criterion_not_met" for c in res.get("gate", {}).get("checks", [])):
        w.add("AUDIT_CRITERION_NOT_MET")
    return sorted(w)


def summarize(res: dict, run_id: str) -> dict:
    """Asistana giden ozet: karar, sayimlar, uyari kodlari, yerel rapor kimligi."""
    if res["status"] == "blocked":
        return {"run_id": run_id, "status": "blocked", "decision": "blocked",
                "error_code": res["lock"]["code"], "report_id": f"{run_id}_html"}
    return {"run_id": run_id, "status": "completed", "decision": res["decision"],
            "data_label": res["meta"]["data_label"], "plan_id": res["plan"]["plan_id"],
            "hypotheses": [{"id": m["hypothesis"], "horizon_bars": m["horizon"], "primary": m["primary"],
                            "n": m["n"], "eligible_days": m["n_days"], "effect": m["effect"],
                            "p_adjusted": m.get("p_adj"), "decision": m["decision"]}
                           for m in res["members"]],
            "warnings": _warnings(res), "report_id": f"{run_id}_html"}


def explain(res: dict, run_id: str) -> dict:
    """Sonucun sade dille aciklamasi. Yalnizca karar, denetim sonuclari ve sabit metinler; satir yok."""
    if res["status"] == "blocked":
        return {"run_id": run_id, "status": "blocked", "decision": "blocked", "error_code": res["lock"]["code"],
                "headline": "Kilit denetimi başarısız. Resmî karar üretilmedi.",
                "next_step": "Plan bilinçli olarak değiştiyse yeni bir plan kimliğiyle yeni kilit oluşturun."}
    from .report import plain_summary
    ps = plain_summary(res)
    return {"run_id": run_id, "status": "completed", "decision": res["decision"], "headline": ps["headline"],
            "rows": [{k: r[k] for k in ("question", "status", "text")} for r in ps["rows"]],
            "gate_checks": res.get("gate", {}).get("checks", []),
            "not_claimed": ps["not_claimed"], "next_step": ps["next_step"]}


def do_explain(ws: Workspace, run_id: str) -> dict:
    st = ws.status(run_id)
    if st["status"] not in {"completed", "blocked"}:
        return {k: st[k] for k in ("run_id", "status", "error_code") if k in st}
    f = ws.run_dir(run_id) / "explain.json"
    if not f.is_file():     # onceki surumle uretilmis calistirma
        raise ToolRefusal("EXPLANATION_NOT_AVAILABLE")
    return json.loads(f.read_text(encoding="utf-8"))


SUFF_REPS = 40
SUFF_NOTE = ("Sentetik dünyada ölçülmüştür; hisse sayısı, gün sayısı ve alarm sıklığı veriden alınır, "
             "fiyat ve sinyal değerleri alınmaz. Gerçek veride oynaklık yapısı farklıysa sonuç değişir. "
             "Karar kapısının yaklaşık yüzde 5'lik eleme payı dahil değildir.")


def do_sufficiency(ws: Workspace, dataset_id: str, lock_id: str, wait: bool = False) -> dict:
    """Veri yeterliligini arka planda, ayri surecte hesaplar. Ilk cagri isi baslatir ve 'queued'
    dondurur; ayni girdilerle sonraki cagri 'running' ya da saklanan sonucu verir."""
    import subprocess
    import sys
    sig, px, lock, _, cal = ws.resolve(dataset_id, lock_id)
    try:
        _, info = load_lock(lock)
    except LockError as e:
        raise ToolRefusal(e.code) from None
    key = {"what": "sufficiency", "lock": sha256_file(lock), "effective": info["effective_sha256"],
           "signals": sha256_file(sig),
           "prices": sha256_file(px), "svk": __version__, "reps": SUFF_REPS}
    job = "s" + sha256_bytes(canonical(key))[:15]
    d = ws.run_dir(job)
    f, err = d / "sufficiency.json", d / "error.txt"

    def work():
        cmd = [sys.executable, "-m", "svk.cli", "sufficiency", "--lock", str(lock), "--signals", str(sig),
               "--prices", str(px), "--out", str(d / "partial.json"), "--reps", str(SUFF_REPS)] \
            + (["--calendar", str(cal)] if cal else [])
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               timeout=ws.max_seconds or None, text=True, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            err.write_text("TIMEOUT", encoding="utf-8")
            return
        if r.returncode == 0 and (d / "partial.json").is_file():
            os.replace(d / "partial.json", f)
        else:
            m = _CODE_RE.search(r.stderr or "")
            err.write_text(m.group(1) if m else "INPUT_ERROR", encoding="utf-8")

    with ws._mutex:
        t = ws._threads.get(job)
        if not f.is_file():
            if t is not None and t.is_alive():
                if not wait:
                    return {"status": "running"}
            elif err.is_file():
                code = err.read_text(encoding="utf-8").strip()
                err.unlink()            # bir sonraki cagri yeniden dener
                raise ToolRefusal(code)
            else:
                if sum(x.is_alive() for x in ws._threads.values()) >= ws.max_concurrent:
                    raise ToolRefusal("BUSY")
                d.mkdir(parents=True, exist_ok=True)
                t = threading.Thread(target=work, name=job, daemon=False)
                ws._threads[job] = t
                t.start()
                if not wait:
                    return {"status": "queued"}
    if not f.is_file():
        t.join()
        if not f.is_file():
            return do_sufficiency(ws, dataset_id, lock_id)
    out = json.loads(f.read_text(encoding="utf-8"))
    have = out["data"].get("n_days_data")
    at = {r["effect"]: r["power"] for r in out["rows"] if r["n_days"] == have}
    return {"status": "completed", "unit": out["unit"], "n_symbols": out["world"]["n_symbols"], "data_days": have,
            "located": out["data"].get("located"), "days_tried": out["days"], "target_power": out["target_power"],
            "reps": out["reps"], "note": SUFF_NOTE,
            "answers": [{"effect": a["effect"], "power_at_data_days": at.get(a["effect"]),
                         "days_needed": a["days_needed"]} for a in out["answers"]]}


def do_validate(ws: Workspace, dataset_id: str, lock_id: str) -> dict:
    from .io import InputError, load_prices, load_signals, locate
    sig, px, lock, _, cal = ws.resolve(dataset_id, lock_id)
    try:
        plan, info = load_lock(lock)
    except LockError as e:
        return {"ok": False, "lock_state": "blocked", "error_code": e.code}
    try:
        panel, pq = load_prices(px, plan, cal)
        s, sq = load_signals(sig, plan)
    except InputError as e:
        return {"ok": False, "lock_state": "locked", "error_code": e.code}
    loc = locate(s, panel, plan)
    counts = {k: v for k, v in {**{f"price_{a}": b for a, b in pq.items()},
                                **{f"signal_{a}": b for a, b in sq.items()}}.items()
              if isinstance(v, (int, float)) and not isinstance(v, bool)}
    excl = loc["reason"][loc["reason"] != ""].value_counts().to_dict()
    return {"ok": True, "lock_state": "locked", "plan_id": info["plan_id"], "ledger": info["ledger"],
            "counts": counts, "located": int((loc["reason"] == "").sum()),
            "excluded": {k: int(v) for k, v in excl.items()},
            "warnings": _warnings({"quality": {"prices": pq, "signals": sq}, "audit": 1})}


_CODE_RE = re.compile(r"^(?:HATA|KILIT HATASI|ENGELLENDI) \[([A-Z_]+)\]", re.M)


def _run_in_child(lock: Path, sig: Path, px: Path, synthetic: bool, d: Path, max_seconds: float,
                  cal: Path | None = None, audit: Path | None = None) -> dict:
    """Analizi ayri bir surecte, komut satirinin kendisiyle calistirir. Sure sinirini asan surec
    sonlandirilir. Alt surecin ciktisi MCP kanalina karismaz; hata metninden yalnizca koseli
    parantez icindeki hata kodu okunur."""
    import subprocess
    import sys
    out_json = d / "result.json"
    cmd = [sys.executable, "-m", "svk.cli", "run", "--lock", str(lock), "--signals", str(sig),
           "--prices", str(px), "--out", str(d / "report.html"), "--json", str(out_json), "--run-id", d.name]
    try:
        r = subprocess.run(cmd + (["--synthetic"] if synthetic else [])
                           + (["--calendar", str(cal)] if cal else [])
                           + (["--audit", str(audit)] if audit else []), stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=max_seconds,
                           text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise ToolRefusal("TIMEOUT") from None
    if r.returncode in (0, 2) and out_json.is_file():
        return json.loads(out_json.read_text(encoding="utf-8"))
    m = _CODE_RE.search(r.stderr or "")
    raise ToolRefusal(m.group(1) if m else ("INPUT_ERROR" if r.returncode == 1 else "INTERNAL_ERROR"))


def _lock_state(lock: Path) -> dict:
    """Kilidi, kayit defterini ve (varsa) yontem beyanini simdi dogrular ve sonucu onbellek
    anahtarina girecek bicimde ozetler. Kilit dosyasi ayni kalsa da defter ya da beyan degisince
    bu ozet degisir; boylece eski bir 'blocked' ya da 'completed' sonucu yeniden kullanilmaz."""
    try:
        _, info = load_lock(lock)
    except LockError as e:
        return {"ok": False, "error_code": e.code}
    return {"ok": True, "effective_sha256": info["effective_sha256"], "lock_format": info["lock_format"],
            "method_version": info.get("method_version"), "method_basis": info.get("method_basis"),
            "declared": info.get("declared"), "declared_by": info.get("declared_by"),
            "declared_at_utc": info.get("declared_at_utc"), "ledger": info["ledger"]}


def do_run(ws: Workspace, dataset_id: str, lock_id: str, wait: bool = False) -> dict:
    from .runner import run
    sig, px, lock, synthetic, cal = ws.resolve(dataset_id, lock_id)
    audit = ws.audit_for(lock_id)
    from . import METHOD_VERSION
    # onbellekten sonuc donmeden once kilit, defter ve yontem beyani her cagrida yeniden dogrulanir
    key = {"lock": sha256_file(lock), "lock_state": _lock_state(lock), "synthetic": bool(synthetic),
           "signals": sha256_file(sig), "prices": sha256_file(px),
           "svk": __version__, "method": METHOD_VERSION, **({"calendar": sha256_file(cal)} if cal else {}),
           **({"audit": sha256_file(audit)} if audit else {})}
    run_id = "r" + sha256_bytes(canonical(key))[:15]
    with ws._mutex:
        try:
            st = ws.status(run_id)
            if st["status"] in {"queued", "running", "completed", "blocked"}:
                return {"run_id": run_id, "status": st["status"], "reused": True}
        except ToolRefusal:
            pass
        alive = sum(t.is_alive() for t in ws._threads.values())
        if alive >= ws.max_concurrent:
            raise ToolRefusal("BUSY")
        ws._write_status(run_id, status="queued")

        def work():
            from .report import render
            try:
                ws._write_status(run_id, status="running")
                d = ws.run_dir(run_id)
                if ws.max_seconds:
                    res = _run_in_child(lock, sig, px, synthetic, d, ws.max_seconds, cal, audit)
                else:
                    res = run(lock_path=lock, signals=sig, prices=px, synthetic=synthetic, calendar=cal,
                              audit=json.loads(audit.read_text(encoding="utf-8")) if audit else None)
                    res["run_id"] = run_id
                    (d / "report.html").write_text(render(res), encoding="utf-8")
                (d / "summary.json").write_text(json.dumps(summarize(res, run_id)), encoding="utf-8")
                (d / "explain.json").write_text(json.dumps(explain(res, run_id)), encoding="utf-8")
                ws._write_status(run_id, status=res["status"],
                                 **({"error_code": res["lock"]["code"]} if res["status"] == "blocked" else {}))
            except Exception as e:  # ham veri gunluge yazilmaz: yalnizca hata turu
                code = getattr(e, "code", None) or "INTERNAL_ERROR"
                log.error("run %s failed: %s", run_id, type(e).__name__)
                ws._write_status(run_id, status="error", error_code=code)

        t = threading.Thread(target=work, name=run_id, daemon=False)
        ws._threads[run_id] = t
        t.start()
    if wait:
        t.join()
        return {"run_id": run_id, "status": ws.status(run_id)["status"], "reused": False}
    return {"run_id": run_id, "status": "queued", "reused": False}


def do_status(ws: Workspace, run_id: str) -> dict:
    st = ws.status(run_id)
    return {k: st[k] for k in ("run_id", "status", "error_code") if k in st}


def do_summary(ws: Workspace, run_id: str) -> dict:
    st = ws.status(run_id)
    if st["status"] not in {"completed", "blocked"}:
        return {k: st[k] for k in ("run_id", "status", "error_code") if k in st}
    return json.loads((ws.run_dir(run_id) / "summary.json").read_text(encoding="utf-8"))


def build_server(config_path: str | Path):
    from mcp.server.mcpserver import MCPServer
    ws = Workspace(config_path)

    server = MCPServer(
        "svk", version=__version__,
        instructions=("Yerel sinyal dogrulama kiti. Yalnizca kayitli veri kumesi ve kilit kimlikleriyle "
                      "calisir. Plan yazmaz, kilit olusturmaz, ufuk degistirmez. Sonucu yorumlarken explain_result "
                      "aracinin metnine bagli kalin; rapordan fazlasini iddia etmeyin."))

    def guarded(model, fn, *a):
        try:
            return model(**fn(ws, *a))
        except ToolRefusal as e:
            return model(**({"ok": False} if model is Validation else {}), status="refused", error_code=e.code)

    @server.tool(description="Surum ve kayitli veri kumesi ile kilit kimliklerini dondurur.")
    def server_info() -> Info:
        return Info(svk_version=__version__, schema_version=SCHEMA_VERSION,
                    datasets=sorted(ws.datasets), locks=sorted(ws.locks))

    @server.tool(description="Kilidi denetler, sonra sema ve zaman tutarliligini kontrol eder. "
                             "Satir ornegi yerine uyari kodu ve toplu sayi dondurur.")
    def validate_inputs(dataset_id: str, lock_id: str) -> Validation:
        return guarded(Validation, do_validate, dataset_id, lock_id)

    @server.tool(description="Kayitli veri kumesi ve kilitle dogrulamayi baslatir. run_id ve durum "
                             "dondurur. Ayni girdilerde tamamlanmis isi bulur, uzerine yazmaz.")
    def run_validation(dataset_id: str, lock_id: str) -> RunState:
        return guarded(RunState, do_run, dataset_id, lock_id)

    @server.tool(description="Calistirma durumunu dondurur: queued, running, completed, blocked ya da error.")
    def get_run_status(run_id: str) -> RunState:
        return guarded(RunState, do_status, run_id)

    @server.tool(description="Tamamlanan calistirma icin karar, ornek sayilari, uyari kodlari ve yerel "
                             "rapor kimligini dondurur. Ham satir ya da HTML dondurmez.")
    def get_report_summary(run_id: str) -> Summary:
        return guarded(Summary, do_summary, run_id)

    @server.tool(description="Tamamlanan calistirmanin sonucunu sade dille aciklar: uc satirlik durum, "
                             "karara baglanan denetimler, raporun soylemedikleri ve onerilen sonraki adim. "
                             "Metinler sabittir; ham veri dondurmez.")
    def explain_result(run_id: str) -> Explanation:
        return guarded(Explanation, do_explain, run_id)

    @server.tool(description="Kayitli veri kumesinin boyutlariyla (hisse, gun, alarm sikligi) sentetik "
                             "denemeler yapar: hangi buyuklukte etki bu veriyle yuzde kac olasilikla "
                             "yakalanir, yetmiyorsa kac gun gerekir. Ilk cagri isi baslatir (queued); "
                             "sonuc icin ayni girdilerle bir iki dakika sonra yeniden cagirin.")
    def check_sufficiency(dataset_id: str, lock_id: str) -> Sufficiency:
        return guarded(Sufficiency, do_sufficiency, dataset_id, lock_id)

    return server, ws


def serve(config_path: str | Path) -> None:
    import sys
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    server, _ = build_server(config_path)
    server.run("stdio")
