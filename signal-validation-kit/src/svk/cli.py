"""Komut satiri arayuzu.

Cikis kodlari: 0 tamam, 1 girdi ya da plan hatasi, 2 kilit denetimi basarisiz (rapor yine yazilir).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from .contracts import PlanError, validate_plan
from .io import InputError
from .lock import FORMAT1_CHOICES, LockError, create_lock, declare_method, load_lock

DEMO_PLANS = {
    "anomaly": {
        "schema_version": SCHEMA_VERSION, "plan_id": "demo-anomaly-v1", "owner": "ornek-analist",
        "timezone": "Europe/Istanbul", "signal_kind": "event", "bar_minutes": 5,
        "session": {"open": "10:00", "close": "18:00"}, "benchmark_symbol": "INDEX",
        "signal_name": "Sentetik anomali alarmı",
        "signal_description": "Kurgusal bir alarm. Rastgele bir anda, tek bir hisse için çalar. Her kayıtta bir yön "
                              "alanı vardır ama bu örnekteki hipotez yönü kullanmaz. Her alarmdan sonraki altı barda (30 dakika) "
                              "hisseye özgü oynaklık bilerek yüzde 30 artırılmıştır. Gerçek bir "
                              "sistemin çıktısı değildir.",
        "families": {"A": {"alpha": 0.05, "adjust": "holm"}},
        "hypotheses": [{
            "id": "H1", "event_type": "anomaly", "target": "parkinson_delta_vs_control",
            "horizons": [3, 6, 12], "primary": 6, "direction": "positive", "family": "A",
            "min_days": 20, "min_events": 30,
            "text": "Alarmdan sonraki 30 dakikada oynaklık, aynı hissenin alarm olmayan geçmiş günlerdeki aynı saatine göre artar."}],
        "notes": "Ornek taslak. Kurum onayi degildir.",
    },
    "score": {
        "schema_version": SCHEMA_VERSION, "plan_id": "demo-score-v1", "owner": "ornek-analist",
        "timezone": "Europe/Istanbul", "signal_kind": "score", "bar_minutes": 1440,
        "session": {"open": "10:00", "close": "18:00"},
        "signal_name": "Sentetik günlük skor",
        "signal_description": "Kurgusal bir skor. Her işlem günü kapanıştan hemen önce 30 hissenin "
                              "her birine 0 ile 100 arasında bir değer verir; yüksek değer iyi "
                              "anlamına gelir. Örnek veride skor, ertesi günün hisseye özgü "
                              "getirisiyle bilerek ilişkilendirilmiştir (hedef IC yaklaşık 0,15). "
                              "Gerçek bir sistemin çıktısı değildir.",
        "families": {"A": {"alpha": 0.05, "adjust": "holm"}},
        "hypotheses": [{"id": "H1", "signal_id": "demo", "target": "ic", "horizons": [1, 5],
                        "primary": 1, "direction": "positive", "family": "A", "min_days": 20,
                        "text": "Skoru yüksek hisseler, sonraki günde skoru düşük hisselerden daha yüksek getiri sağlar (sıralama ilişkisi)."},
                       {"id": "H2", "signal_id": "demo", "target": "quantile_spread", "horizons": [1],
                        "primary": 1, "direction": "positive", "family": "A", "min_days": 20,
                        "text": "En yüksek skorlu beşte birlik dilimin ertesi gün getirisi, en düşük dilimden yüksektir."}],
        "notes": "Ornek taslak. Kurum onayi degildir.",
    },
}
DEMO_PLANS["race"] = {
    **{k: v for k, v in DEMO_PLANS["anomaly"].items() if k != "hypotheses"},
    "plan_id": "demo-race-v1",
    "signal_name": "Sentetik tetiklenen alarm",
    "signal_description": "Kurgusal bir alarm. Bir barın fiyat aralığı, önceki altı barın ortalama aralığının "
                          "3,5 katını aşınca çalar. Alarmın, fiyatın zaten gösterdiği hareketin ötesinde bir "
                          "bilgisi yoktur ve sonrasına hiçbir etki gömülmemiştir. Bu örnek, böyle bir alarmın "
                          "basit bir rakip kuralla yarıştırıldığında doğrulanmadığını gösterir. Gerçek bir "
                          "sistemin çıktısı değildir.",
    "hypotheses": [{**DEMO_PLANS["anomaly"]["hypotheses"][0], "versus": "naive_trigger",
                    "text": "Alarmdan sonraki 30 dakikadaki oynaklık artışı, aynı sıklıkta çalan basit bir "
                            "fiyat aralığı kuralının ardından görülen artıştan büyüktür."}],
}
DEMO_WORLDS = {"anomaly": {"vol_effect": 0.3, "n_days": 40},
               "race": {"alarm": "triggered", "trigger_mult": 3.5, "n_days": 60, "n_symbols": 10},
               "score": {"kind": "score", "n_symbols": 30, "n_days": 60, "score_ic": 0.15}}


def default_audit(plan: dict, reps: int, seed: int, with_power: bool = True) -> dict:
    """Planin sinyal turune uyan etkisiz dunyalarda yanlis pozitif orani ve guc egrisi."""
    from .simulation import fpr_audit, power_curve
    fixed = []
    if plan["signal_kind"] == "event":
        nulls = {"Rastgele zamanlı alarm": {},
                 "Fiyat hareketiyle tetiklenen alarm": {"alarm": "triggered", "trigger_mult": 3.5}}
        notes = {"Fiyat hareketiyle tetiklenen alarm":
                 "Alarmın, fiyatın zaten gösterdiği hareketin ötesinde bilgisi yoktur. Bu dünyada "
                 "doğrulama çıkması, yöntemin alarmı değil oynaklığın kalıcılığını ölçtüğünü gösterir."}
        base, param, vals = {}, "vol_effect", [0.05, 0.1, 0.2, 0.3]
        if any(h.get("versus") for h in plan["hypotheses"]):
            # yarista alarmin, basit kuralin kendiliginden elde ettigi artisi gecmesi gerekir
            vals = [0.3, 0.6, 1.0, 1.5]
            notes["Rastgele zamanlı alarm"] = (
                "Güç eğrisindeki etki, rastgele zamanlı bir alarmın ardına gömülen oynaklık artışıdır. "
                "Alarm ancak bu artış, basit kuralın ardından kendiliğinden görülen artışı geçerse kazanır.")
        fixed = sorted({h["versus"] for h in plan["hypotheses"] if h.get("versus") in ("range_rule", "range_volume_rule")})
        if fixed:
            # sabit esikli kiyas kurali: alarm kismen ayni fiyat hareketinden turese de fiyat disi
            # bilgisi yoksa yarisi kazanmamali. Ayni oranin daha secici hali olan alarm bilgi amaclidir.
            rb = plan["rival"]
            nulls = {"Rastgele zamanlı alarm": {},
                     "Kıyas kuralının gürültülü hali": {"alarm": "mixed", "price_weight": 0.6,
                                                        "mix_bar": rb["bar_minutes"] // plan["bar_minutes"],
                                                        "mix_lookback": rb["lookback_bars"]},
                     "Kıyas kuralının daha seçici hali": {"alarm": "mixed", "price_weight": 1.0, "event_rate": 0.2,
                                                          "mix_bar": rb["bar_minutes"] // plan["bar_minutes"],
                                                          "mix_lookback": rb["lookback_bars"]}}
            notes = {"Rastgele zamanlı alarm": notes["Rastgele zamanlı alarm"],
                     "Kıyas kuralının gürültülü hali":
                     "Alarm, kıyas kuralının baktığı aralık oranının gürültü eklenmiş halinden türer; fiyat dışı "
                     "bilgisi yoktur ve sonrasına etki gömülmemiştir.",
                     "Kıyas kuralının daha seçici hali":
                     "Alarm tamamen fiyattan, kıyas kuralının baktığı aynı aralık oranından türer, ama daha seyrek çalar "
                     "(yalnızca en uç oranlarda). Fiyat dışı bilgisi yoktur. Bilgi amaçlıdır, karara bağlanmaz: bu "
                     "dünyada yarışın sık kazanılması beklenir ve yarışın neyi gösterdiğini hatırlatır. Yarışı kazanmak, "
                     "alarmın bu kıyas kuralından daha iyi an seçtiğini gösterir; alarmın fiyat dışı bilgi taşıdığını "
                     "tek başına kanıtlamaz."}
        if all(h["target"] == "car" for h in plan["hypotheses"]):
            # yonlu getiri iddiasinda guc, gomulu yonlu getiriyle olculur (bar basina, oran olarak)
            param, vals = "drift_effect", [0.0001, 0.0002, 0.0004, 0.0008]
    else:
        base = {"kind": "score", "n_symbols": 30, "n_days": 60}
        nulls = {"Bilgisiz, kalıcı skor": dict(base)}
        notes, param, vals = {}, "score_ic", [0.03, 0.06, 0.1, 0.15]
    # karara baglanan dunyalar: yontemin temel kalibrasyonu. Tetiklenen alarm dunyasi rakipsiz
    # olcumde bilgi amaclidir (o durumu gercek veride plasebo testleri yakalar); yarista karara girer.
    gate_worlds = list(nulls)
    if plan["signal_kind"] == "event" and not any(h.get("versus") for h in plan["hypotheses"]):
        gate_worlds = ["Rastgele zamanlı alarm"]
    elif plan["signal_kind"] == "event" and fixed:
        gate_worlds = ["Rastgele zamanlı alarm", "Kıyas kuralının gürültülü hali"]
    a = {"label": f"{reps}", "reps": reps, "seed": seed, "notes": notes, "gate_worlds": gate_worlds,
         "null_worlds": {n: fpr_audit(plan, w, reps, seed) for n, w in nulls.items()}}
    if with_power:
        a["power"] = power_curve(plan, base, param, vals, [30, 60], max(50, reps // 2), seed + 1)
    return a


def bind_audit(audit: dict, info: dict, plan: dict, *, signals=None, prices=None, calendar=None) -> dict:
    """Denetimi uretildigi kilitli plana ve yontem surumune, veri denetimini veri ozetlerine baglar."""
    from . import METHOD_VERSION
    from .lock import sha256_file
    audit["binding"] = {"plan_id": info["plan_id"], "plan_sha256": info["plan_sha256"],
                        "signal_kind": plan["signal_kind"], "svk_version": __version__,
                        "method_version": METHOD_VERSION, "schema_version": SCHEMA_VERSION,
                        "effective_sha256": info["effective_sha256"]}
    if "data_placebo" in audit:
        audit["data_placebo"]["binding"] = {
            "signals_sha256": sha256_file(signals), "prices_sha256": sha256_file(prices),
            "calendar_sha256": sha256_file(calendar) if calendar else None}
    return audit


def _fpr_line(r: dict, reps: int) -> str:
    from .simulation import audit_row
    r = audit_row(r["false_rejects"], reps, r["alpha"], r.get("tested_reps"))    # sayimdan, kapiyla ayni yorum
    den = r["denominator"]
    if not den:
        return f"SINANMADI: {reps} tekrarin hicbirinde bu aile sinanamadi; oran hesaplanmadi, denetim kanit sayilmaz"
    crit = "kriter karsilandi" if r["criterion"] == "met" else "KRITER KARSILANMADI"
    stat = {"above": "aralik kriterin ustunde", "below": "aralik kriterin altinda",
            "consistent": "aralik kriteri iceriyor"}[r["statistical"]]
    tested = f"  (sinanan tekrar: {r['tested_reps']}/{reps})" if "tested_reps" in r else ""
    return (f"{r['false_rejects']}/{den} = {r['rate']:.3f}  [{r['ci'][0]:.3f}, {r['ci'][1]:.3f}]  "
            f"kriter {r['alpha']:g}: {crit}; {stat}{tested}")


def _write_report(res: dict, out: Path) -> None:
    from .report import render
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(res), encoding="utf-8")


def cmd_demo(a) -> int:
    from .runner import run
    from .synth import make_world, write_csv
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    plan_path = out / "plan.json"
    plan_path.write_text(json.dumps(DEMO_PLANS[a.case], ensure_ascii=False, indent=1), encoding="utf-8")
    lock = create_lock(plan_path, out / "locks", approver="ornek")
    plan = validate_plan(DEMO_PLANS[a.case])
    panel, sig, _ = make_world(plan, DEMO_WORLDS[a.case], a.seed)
    sp, pp = write_csv(panel, sig, plan, out, plan["signal_kind"])
    audit = default_audit(plan, a.audit_reps, plan["simulation"]["pilot_seed"]) if a.audit_reps else None
    if audit:
        if plan["signal_kind"] == "score":
            from .io import load_prices, load_signals
            from .simulation import shuffle_audit
            audit["data_placebo"] = shuffle_audit(plan, load_prices(pp, plan)[0], load_signals(sp, plan)[0],
                                                  a.audit_reps, plan["simulation"]["pilot_seed"])
        bind_audit(audit, load_lock(lock)[1], plan, signals=sp, prices=pp)
        (out / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")
    res = run(lock_path=lock, signals=sp, prices=pp, synthetic=True, audit=audit)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    _write_report(res, out / "report.html")
    print(f"tamam: {out / 'report.html'}  karar: {res['decision']}")
    return 0


_LEVEL = {"error": "HATA  ", "warn": "UYARI ", "info": "BILGI "}


def _print_findings(findings) -> None:
    for f in findings:
        print(f"{_LEVEL[f['level']]}[{f['code']}] {f['text']}")


def cmd_lint(a) -> int:
    from .contracts import validate_plan
    from .planning import lint_plan
    plan = load_lock(a.lock)[0] if a.lock else validate_plan(json.loads(Path(a.plan).read_text(encoding="utf-8")))
    findings = lint_plan(plan)
    if a.json:
        Path(a.json).write_text(json.dumps(findings, ensure_ascii=False, indent=1), encoding="utf-8")
    _print_findings(findings)
    n = {k: sum(f["level"] == k for f in findings) for k in _LEVEL}
    print(f"plan denetimi: {n['error']} hata, {n['warn']} uyari, {n['info']} bilgi")
    return 1 if n["error"] else 0


def cmd_sufficiency(a) -> int:
    from .contracts import validate_plan
    from .planning import dims_from_data, sufficiency
    plan = load_lock(a.lock)[0] if a.lock else validate_plan(json.loads(Path(a.plan).read_text(encoding="utf-8")))
    dims = {}
    if a.signals and a.prices:
        from .io import load_prices, load_signals
        panel, _ = load_prices(a.prices, plan, a.calendar)
        sig, _ = load_signals(a.signals, plan)
        dims = dims_from_data(plan, panel, sig)
    n_sym = a.symbols or dims.get("n_symbols")
    if not n_sym:
        raise InputError("NO_DIMENSIONS", "hisse sayisi icin --symbols ya da --signals ile --prices verin")
    have = dims.get("n_days_data")
    days = [int(x) for x in a.days.split(",")] if a.days else sorted({have, 2 * have} if have else {30, 60, 120})
    if max(days) > 750:
        raise InputError("TOO_MANY_DAYS", "gun sayisi 750 degerini asamaz")
    effects = [float(x) for x in a.effects.split(",")] if a.effects else None
    rate = a.event_rate if a.event_rate is not None else dims.get("event_rate")
    out = sufficiency(plan, n_symbols=n_sym, days=days, effects=effects, event_rate=rate, reps=a.reps,
                      seed=plan["simulation"]["pilot_seed"] + 2, target_power=a.power)
    out["data"] = dims
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"etki olcusu: {out['unit']}")
    print(f"{n_sym} hisse" + (f", verideki sure {have} gun" if have else "") + f", her hucre {a.reps} sentetik deneme")
    print("etki      " + "".join(f"{d:>5} gun" for d in out["days"]) + f"   yuzde {a.power * 100:.0f} guc icin")
    for ans in out["answers"]:
        cells = "".join(f"{r['power'] * 100:>8.0f}%" for r in out["rows"] if r["effect"] == ans["effect"])
        need = f"{ans['days_needed']} gun" if ans["days_needed"] else "bu aralikta ulasilmadi"
        print(f"{ans['effect']:<10g}{cells}   {need}")
    print("Not: sentetik dunyada olculmustur; gercek veride oynaklik ve alarm dagilimi farkliysa sonuc degisir.")
    return 0


def cmd_lock(a) -> int:
    from .contracts import validate_plan
    from .planning import lint_plan
    findings = lint_plan(validate_plan(json.loads(Path(a.plan).read_text(encoding="utf-8"))))
    _print_findings([f for f in findings if f["level"] != "info"])
    if any(f["level"] == "error" for f in findings) and not a.allow_errors:
        raise PlanError("plan denetimi hata buldu; kilit olusturulmadi (ayrinti: svk lint). "
                        "Bilerek kilitlemek icin --allow-errors")
    p = create_lock(a.plan, a.out, approver=a.approver)
    plan, info = load_lock(p)
    print(f"kilit: {p}\nplan_sha256: {info['plan_sha256']}\nkilit zamani (UTC): {info['locked_at_utc']}")
    print("Bu dosyayi ve ledger.jsonl dosyasini veriyi acmadan once kurumun surum gecmisine ekleyin.")
    return 0


def cmd_verify(a) -> int:
    plan, info = load_lock(a.lock, a.plan)
    print(f"gecerli: {info['plan_id']}  {info['plan_sha256']}  defter: {info['ledger']}")
    return 0


def cmd_declare_method(a) -> int:
    declared = {k: v for k, v in (("event_method", a.event_method), ("score_method", a.score_method)) if v}
    p = declare_method(a.lock, declared, a.by)
    plan, info = load_lock(a.lock)
    print(f"beyan: {p}\n{info['plan_id']}: " + ", ".join(f"{k} = {v}" for k, v in declared.items())
          + f"\netkin plan ozeti: {info['effective_sha256']}")
    print("Kilit dosyasi degismedi. Beyan dosyasini ve ledger.jsonl dosyasini surum gecmisine ekleyin.")
    return 0


def cmd_run(a) -> int:
    from .runner import run
    audit = json.loads(Path(a.audit).read_text(encoding="utf-8")) if a.audit else None
    res = run(lock_path=a.lock, plan_path=a.plan, signals=a.signals, prices=a.prices,
              exploratory=a.exploratory, synthetic=a.synthetic, audit=audit, calendar=a.calendar)
    if a.run_id:
        res["run_id"] = a.run_id
    _write_report(res, Path(a.out))
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if res["status"] == "blocked":
        print(f"ENGELLENDI [{res['lock']['code']}]: {res['lock']['message']}. Uyari raporu: {a.out}", file=sys.stderr)
        return 2
    print(f"tamam: {a.out}  karar: {res['decision']}")
    return 0


def cmd_audit(a) -> int:
    plan, info = load_lock(a.lock)
    sim = plan["simulation"]
    reps = a.reps or (sim["final_reps"] if a.final else sim["pilot_reps"])
    seed = sim["final_seed"] if a.final else sim["pilot_seed"]
    audit = default_audit(plan, reps, seed, not a.no_power)
    audit["label"] = f"{reps} ({'nihai' if a.final else 'pilot'} tohum {seed})"
    if a.signals and a.prices and plan["signal_kind"] == "score":
        from .io import load_prices, load_signals
        from .simulation import shuffle_audit
        panel, _ = load_prices(a.prices, plan, a.calendar)
        sig, _ = load_signals(a.signals, plan)
        audit["data_placebo"] = shuffle_audit(plan, panel, sig, a.shuffle_reps, seed)
        for f, r in audit["data_placebo"]["families"].items():
            print(f"kendi veride kesit ici karistirma / aile {f}: {_fpr_line(r, a.shuffle_reps)}")
    bind_audit(audit, info, plan, signals=a.signals, prices=a.prices, calendar=a.calendar)
    Path(a.out).write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")
    for n, w in audit["null_worlds"].items():
        for f, r in w["families"].items():
            print(f"{n} / aile {f}: {_fpr_line(r, w['reps'])}")
    return 0


def cmd_mcp(a) -> int:
    from .mcp_server import serve
    serve(a.config)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="svk", description="Sinyal dogrulama kiti")
    ap.add_argument("--version", action="version", version=f"svk {__version__} (sema {SCHEMA_VERSION})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("demo", help="sentetik ornek uretir, kilitler, calistirir")
    s.add_argument("--case", choices=sorted(DEMO_PLANS), default="anomaly")
    s.add_argument("--out", required=True)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--audit-reps", type=int, default=0)
    s.set_defaults(fn=cmd_demo)
    s = sub.add_parser("lock", help="plani kilitler")
    s.add_argument("--plan", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--approver", default="")
    s.add_argument("--allow-errors", action="store_true", help="plan denetimi hata bulsa da kilitler")
    s.set_defaults(fn=cmd_lock)
    s = sub.add_parser("lint", help="plan denetcisi: kilitten once tasarim zayifliklarini listeler")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--plan")
    g.add_argument("--lock")
    s.add_argument("--json")
    s.set_defaults(fn=cmd_lint)
    s = sub.add_parser("sufficiency", help="veri yeterliligi: hangi etki kac gunde yakalanir")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--plan")
    g.add_argument("--lock")
    s.add_argument("--out", required=True)
    s.add_argument("--signals", help="verilirse hisse, gun ve alarm sikligi veriden okunur")
    s.add_argument("--prices")
    s.add_argument("--calendar")
    s.add_argument("--symbols", type=int)
    s.add_argument("--event-rate", type=float, help="hisse-gun basina alarm olasiligi")
    s.add_argument("--days", help="virgulle ayrilmis gun sayilari, or. 30,60,120")
    s.add_argument("--effects", help="virgulle ayrilmis etki buyuklukleri")
    s.add_argument("--reps", type=int, default=100)
    s.add_argument("--power", type=float, default=0.8)
    s.set_defaults(fn=cmd_sufficiency)
    s = sub.add_parser("verify", help="kilidi (ve istenirse plan dosyasini) denetler")
    s.add_argument("--lock", required=True)
    s.add_argument("--plan")
    s.set_defaults(fn=cmd_verify)
    s = sub.add_parser("declare-method", help="23 Aralik oncesi bir kilidin hangi yontemle kullanildigini "
                                              "kilide dokunmadan beyan eder (bir kez)")
    s.add_argument("--lock", required=True)
    s.add_argument("--event-method", choices=sorted(FORMAT1_CHOICES["event_method"]))
    s.add_argument("--score-method", choices=sorted(FORMAT1_CHOICES["score_method"]))
    s.add_argument("--by", required=True, help="beyan eden kisi")
    s.set_defaults(fn=cmd_declare_method)
    s = sub.add_parser("run", help="analizi calistirir ve HTML rapor yazar")
    s.add_argument("--lock")
    s.add_argument("--plan")
    s.add_argument("--signals", required=True)
    s.add_argument("--prices", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--json")
    s.add_argument("--calendar", help="islem takvimi (date sutunlu CSV); verilmezse gunler fiyat dosyasindan cikarilir")
    s.add_argument("--run-id", help=argparse.SUPPRESS)
    s.add_argument("--audit")
    s.add_argument("--exploratory", action="store_true")
    s.add_argument("--synthetic", action="store_true")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("audit", help="yontem denetimi: yanlis pozitif orani ve guc egrisi")
    s.add_argument("--lock", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--reps", type=int)
    s.add_argument("--final", action="store_true")
    s.add_argument("--no-power", action="store_true")
    s.add_argument("--signals", help="verilirse (fiyatla birlikte) kendi veride kesit ici karistirma denetimi eklenir; yalnizca skor")
    s.add_argument("--prices")
    s.add_argument("--calendar")
    s.add_argument("--shuffle-reps", type=int, default=200)
    s.set_defaults(fn=cmd_audit)
    s = sub.add_parser("mcp", help="yerel MCP sunucusunu (stdio) baslatir")
    s.add_argument("--config", required=True)
    s.set_defaults(fn=cmd_mcp)
    a = ap.parse_args(argv)
    if a.cmd == "run" and not a.exploratory and not a.lock:
        ap.error("--lock gerekli (kilitsiz calistirma icin --plan ile --exploratory)")
    if a.cmd == "run" and a.exploratory and not a.plan:
        ap.error("--exploratory icin --plan gerekli")
    try:
        return a.fn(a)
    except LockError as e:
        print(f"KILIT HATASI [{e.code}]: {e}", file=sys.stderr)
        return 2
    except (PlanError, InputError, FileNotFoundError, json.JSONDecodeError) as e:
        code = getattr(e, "code", None)
        print(f"HATA [{code}]: {e}" if code else f"HATA: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
