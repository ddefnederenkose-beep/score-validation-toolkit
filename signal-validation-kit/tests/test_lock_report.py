"""Kilit, degisen plan, tek dosyalik rapor ve tekrar uretim."""

import json
import re

import pytest

from svk.cli import main
from svk.lock import LockError, create_lock, load_lock, verify_ledger


def test_lock_roundtrip_and_ledger_chain(tmp_path, plan_dict):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan_dict), encoding="utf-8")
    lock = create_lock(p, tmp_path / "locks")
    plan, info = load_lock(lock, p)
    assert info["ledger"] == "dogrulandi" and plan["plan_id"] == "t1"
    assert create_lock(p, tmp_path / "locks") == lock            # ayni plan: yeni satir yazilmaz
    assert len(verify_ledger(tmp_path / "locks" / "ledger.jsonl")) == 1
    # bosluk ve alan sirasi ozeti degistirmez
    p.write_text(json.dumps(dict(reversed(list(plan_dict.items()))), indent=4), encoding="utf-8")
    load_lock(lock, p)


def test_changed_plan_is_refused_with_diff(tmp_path, plan_dict):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan_dict), encoding="utf-8")
    lock = create_lock(p, tmp_path / "locks")
    plan_dict["hypotheses"][0]["horizons"] = [3, 6, 9]          # tek ufuk degisti
    p.write_text(json.dumps(plan_dict), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock, p)
    assert e.value.code == "PLAN_CHANGED"
    assert e.value.detail["diff"] == [{"path": "hypotheses[0].horizons[2]", "old": 12, "new": 9}]
    with pytest.raises(LockError) as e:                         # ayni kimlikle yeniden kilitlenemez
        create_lock(p, tmp_path / "locks")
    assert e.value.code == "LOCK_EXISTS"


def test_tampered_lock_and_ledger(tmp_path, plan_dict):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan_dict), encoding="utf-8")
    lock = create_lock(p, tmp_path / "locks")
    obj = json.loads(lock.read_text(encoding="utf-8"))
    obj["plan"]["families"]["A"]["alpha"] = 0.2                 # kilidin icindeki plan oynandi
    lock.write_text(json.dumps(obj), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_TAMPERED"
    obj["plan_sha256"] = "0" * 64                               # ozet de degistirildi: defter yakalar
    from svk.lock import plan_hash
    obj["plan_sha256"] = plan_hash(obj["plan"])
    lock.write_text(json.dumps(obj), encoding="utf-8")
    with pytest.raises(LockError) as e:
        load_lock(lock)
    assert e.value.code == "LOCK_NOT_IN_LEDGER"


def test_cli_blocks_changed_plan_and_writes_warning_report(demo, tmp_path, capsys):
    """Kabul 03: kopya planda tek ufuk degisir; komut satiri hata verir, HTML uyari gosterir."""
    out, _ = demo
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    plan["hypotheses"][0]["horizons"] = [3, 6, 9]
    changed = tmp_path / "plan2.json"
    changed.write_text(json.dumps(plan), encoding="utf-8")
    rc = main(["run", "--lock", str(out / "locks" / "demo-anomaly-v1.lock"), "--plan", str(changed),
               "--signals", str(out / "events.csv"), "--prices", str(out / "bars.csv"),
               "--out", str(tmp_path / "blocked.html"), "--json", str(tmp_path / "blocked.json"), "--synthetic"])
    assert rc == 2
    assert "PLAN_CHANGED" in capsys.readouterr().err
    html = (tmp_path / "blocked.html").read_text(encoding="utf-8")
    assert "KİLİT UYARISI" in html and "hypotheses[0].horizons[2]" in html and "Resmî karar üretilmedi" in html
    res = json.loads((tmp_path / "blocked.json").read_text(encoding="utf-8"))
    assert res["status"] == "blocked" and "members" not in res  # sonuc hesaplanmadi


def test_report_is_single_offline_file(demo):
    """Kabul 05: harici istek yok, betik yok, yerel yol yok, Turkce karakterler yerinde."""
    out, res = demo
    html = (out / "report.html").read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>") and '<meta charset="utf-8">' in html
    for bad in ("http://", "https://", "//", "<script", "<link", "<img", "<iframe", "@import", "url(", "src="):
        assert bad not in html.replace("</", "<_"), bad
    assert str(out) not in html and "/tmp/" not in html and "/home/" not in html
    for word in ("Doğrulandı", "Yöntem denetimi", "Veri kalitesi ve örneklem akışı", "SENTETİK VERİ", "KİLİTLİ PLAN"):
        assert word in html
    assert "<svg" in html and res["meta"]["signals_sha256"] in html
    # test edilen sinyali aciklayan bolum: plandaki aciklama, tur, sayimlar ve sinanan iddia
    assert "Test edilen sinyal" in html and "Sentetik anomali alarmı" in html
    assert "Kurgusal bir alarm" in html and "anomaly (163)" in html
    assert "Bu sinyal için sınanan iddialar" in html and "alarm olmayan geçmiş günlerdeki aynı saatine göre artar" in html
    assert "@media print" in html


def test_report_escapes_text(demo, tmp_path):
    from svk.report import render
    _, res = demo
    res["plan"]["owner"] = '<script>alert(1)</script>'
    res["meta"]["signals_name"] = '"><img src=x>'
    html = render(res)
    assert "<script>" not in html and "<img" not in html


def test_same_inputs_same_numbers(demo, tmp_path):
    out, res = demo
    assert main(["run", "--lock", str(out / "locks" / "demo-anomaly-v1.lock"), "--signals", str(out / "events.csv"),
                 "--prices", str(out / "bars.csv"), "--out", str(tmp_path / "again.html"),
                 "--json", str(tmp_path / "again.json"), "--synthetic"]) == 0
    again = json.loads((tmp_path / "again.json").read_text(encoding="utf-8"))
    assert again["members"] == res["members"]
    assert (tmp_path / "again.html").read_text(encoding="utf-8") == (out / "report.html").read_text(encoding="utf-8")


def test_exploratory_run_is_labelled(demo, tmp_path):
    out, _ = demo
    assert main(["run", "--plan", str(out / "plan.json"), "--exploratory", "--signals", str(out / "events.csv"),
                 "--prices", str(out / "bars.csv"), "--out", str(tmp_path / "x.html"), "--synthetic"]) == 0
    html = (tmp_path / "x.html").read_text(encoding="utf-8")
    assert "KEŞİF (kilitsiz)" in html and "doğrulayıcı kanıt sayılmaz" in html


def test_unknown_plan_field_is_an_error(tmp_path, plan_dict):
    plan_dict["horizon"] = 5
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan_dict), encoding="utf-8")
    assert main(["lock", "--plan", str(p), "--out", str(tmp_path / "locks")]) == 1


def test_unreliable_method_is_not_reported_as_confirmed(tmp_path):
    """Uctan uca: tetiklenen alarmda komut satiri 'confirmed' yerine 'confirmed_unreliable'
    verir; rapor ustte sade ozetle bunu soyler ve plasebo tablosunu gosterir."""
    import copy
    import json

    from svk.cli import DEMO_PLANS, main
    from svk.contracts import validate_plan
    from svk.synth import make_world, write_csv

    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["plan_id"] = "tetik-v1"
    pj = tmp_path / "plan.json"
    pj.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"alarm": "triggered", "trigger_mult": 3.5, "n_days": 40}, 5)
    sp, pp = write_csv(panel, sig, vp, tmp_path, "event")
    assert main(["lock", "--plan", str(pj), "--out", str(tmp_path / "locks")]) == 0
    out, js = tmp_path / "r.html", tmp_path / "r.json"
    assert main(["run", "--lock", str(tmp_path / "locks" / "tetik-v1.lock"), "--signals", str(sp),
                 "--prices", str(pp), "--out", str(out), "--json", str(js), "--synthetic"]) == 0
    res = json.loads(js.read_text(encoding="utf-8"))
    assert res["decision"] == "confirmed_unreliable" and res["gate"]["status"] == "fail"
    html = out.read_text(encoding="utf-8")
    for text in ("Üç satırda durum", "Kanıt sayılmaz", "Bu rapor neyi söylemez", "Sinyalden önceki pencere",
                 "Sonuç doğrulama sayılmaz", "Terimler"):
        assert text in html
