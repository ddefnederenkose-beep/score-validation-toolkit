"""Tek dosyalik, cevrimdisi HTML rapor. Harici baglanti, yazi tipi ya da betik yoktur.

Rapora ham satir, yerel dosya yolu ya da gizli bilgi gomulmez: yalnizca sayimlar, ozetler,
dosya adlari ve SHA-256 ozetleri yer alir. Butun metinler kacislanir.
"""

from __future__ import annotations

import json
from html import escape as E

REASONS = {
    "NO_PRICE_SYMBOL": "Fiyat dosyasında sembol yok",
    "NO_PRICE_DAY": "O gün için fiyat yok",
    "OUT_OF_SESSION": "Sinyal seans kapanışından sonra geldi; pencere sonraki seansa taşınmaz",
    "LEAK_AFTER_ENTRY": "Sinyal giriş fiyatından sonra kullanılabilir oldu (sızıntı)",
    "OVERLAP": "Aynı sembol ve türde önceki olayın penceresiyle çakışıyor",
    "NO_ESTIMATION": "Piyasa modeli için yeterli geçmiş yok (beta tahmin edilemedi)",
    "SESSION_END": "Hedef pencere seans kapanışını aşıyor",
    "PENDING": "Hedef pencere henüz oluşmadı (bekliyor)",
    "DATA_GAP": "Pencerede eksik bar var",
    "NO_PRE_WINDOW": "Olay öncesi pencere yok (seans başı ya da eksik bar)",
    "NO_CONTROL": "Yeterli kontrol penceresi yok",
    "NO_DIRECTION": "Yönlü hedef için yön boş",
    "NO_BENCHMARK": "Referans endeks eşleşmiyor",
    "TOO_FEW_NAMES": "Kesitte yeterli hisse yok",
    "CONSTANT": "Skor ya da hedef sabit; IC tanımsız",
}
DECISION = {
    "reject": ("Doğrulandı", "ok"), "no_reject": ("Doğrulanmadı", "neutral"),
    "insufficient_data": ("Yetersiz veri", "wait"), "not_computable": ("Hesaplanamadı", "wait"),
    "reject_below_min_effect": ("Anlamlı ama asgari etkinin altında", "neutral"),
}
HEADLINE = {
    "confirmed": "En az bir ana hipotez, çoklu test düzeltmesinden sonra doğrulandı.",
    "not_confirmed": "Ana hipotezlerin hiçbiri doğrulanmadı.",
    "insufficient_data": "Planın asgari örnek koşulu karşılanmadı. Karar beklemede.",
    "partly_insufficient": "Ana hipotezlerin bir kısmı için veri yetersiz; kalanlar doğrulanmadı.",
    "blocked": "Kilit denetimi başarısız. Resmî karar üretilmedi.",
    "confirmed_unreliable": "Ana hipotez istatistiksel eşiği geçti, ancak yöntem denetimi kaldı. Sonuç doğrulama sayılmaz.",
    "confirmed_conditional": "Ana hipotez istatistiksel eşiği geçti, ancak yöntem denetimi tamamlanmadı. Koşullu sonuç; doğrulama sayılmaz.",
}
PLAIN = {
    "confirmed": "Planlanan ana ölçüde, tesadüfle açıklanması zor bir ilişki görüldü.",
    "confirmed_unreliable": "Sayısal eşik geçildi, ama yöntem denetimi bu veride ölçümün yanıltıcı olabileceğini gösterdi. Bu sonuç kanıt olarak kullanılmamalıdır.",
    "confirmed_conditional": "Sayısal eşik geçildi, ama yöntem denetiminin bir kısmı yapılmadı ya da kabul kriterini karşılamadı. Eksikler tamamlanana kadar bu sonuç doğrulama olarak kullanılmamalıdır.",
    "not_confirmed": "Planlanan ana ölçüde, tesadüften ayırt edilebilen bir ilişki görülmedi. Bu, ilişkinin olmadığını kanıtlamaz.",
    "insufficient_data": "Planın istediği en az gün ya da olay sayısına ulaşılmadı. Henüz bir sonuç yok.",
    "partly_insufficient": "Ana hipotezlerin bir kısmı için veri yetmedi; sınanabilenlerde ilişki görülmedi.",
}
GATE = {"pass": ("Geçti", "ok", "Bilinen hata türleri bu veride görülmedi. Bu, yöntemin her koşulda doğru olduğunu kanıtlamaz."),
        "fail": ("Kaldı", "bad", "En az bir denetim, yöntemin bu veride etki olmayan yerde etki bulduğunu gösterdi."),
        "partial": ("Eksik", "wait", "Kalan denetim yok, ama bir kısmı yapılmadı, belirsiz kaldı ya da kabul kriterini karşılamadı. Koşulsuz doğrulama verilmez.")}
GLOSSARY = [
    ("Hipotez", "Veriye bakmadan önce yazılıp kilitlenen iddia. Sonradan değiştirilemez."),
    ("Ufuk", "Sinyalden sonra bakılan süre, bar sayısı olarak."),
    ("Etki", "Ölçülen büyüklük. Olayda kontrol pencerelerine göre fark, skorda ortalama sıralama ilişkisi."),
    ("p değeri", "Gerçekte hiçbir ilişki olmasaydı bu kadar büyük bir etkinin tesadüfen görülme olasılığı. Küçük olması ilişkinin büyük ya da kullanışlı olduğunu göstermez."),
    ("Düzeltilmiş p", "Aynı anda birden çok iddia sınandığı için sıkılaştırılmış p değeri."),
    ("Kontrol penceresi", "Aynı hissenin, sinyal olmayan geçmiş günlerdeki karşılaştırma dönemi."),
    ("AUC", "Alarm barlarının alarmsız barlardan daha hareketli olma olasılığı; 0,5 fark yok demektir."),
    ("Plasebo testi", "Etkinin olmaması gereken bir yerde aynı ölçümü yapmak. Orada da etki çıkıyorsa ölçüm yanıltıcıdır."),
    ("Yanlış doğrulama oranı", "Hiçbir etki olmayan yapay veride yöntemin yine de \"doğrulandı\" deme sıklığı."),
    ("IC", "Skor sıralaması ile sonraki getiri sıralaması arasındaki korelasyon; -1 ile 1 arasındadır."),
]
TARGET = {
    "parkinson_delta_vs_control": "Parkinson oynaklığındaki artış, kontrol pencerelerine göre",
    "abs_car_vs_control": "Mutlak kümülatif anormal getiri, kontrol pencerelerine göre",
    "car": "Yönle çarpılmış kümülatif anormal getiri", "ic": "Günlük ortalama Spearman IC",
    "quantile_spread": "En yüksek ve en düşük dilimin getiri farkı",
}
DIR = {"positive": "pozitif (tek taraflı)", "negative": "negatif (tek taraflı)", "two_sided": "çift taraflı"}

CSS = """
:root{--ink:#14202b;--mut:#5b6672;--line:#d9dee4;--bg:#fff;--soft:#f4f6f8;--ok:#0b6b53;--bad:#a4262c;--wait:#8a5a00}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 20px 60px}h1{font-size:26px;margin:0 0 6px}h2{font-size:18px;margin:34px 0 10px;border-bottom:1px solid var(--line);padding-bottom:6px}
p{margin:8px 0}.mut{color:var(--mut)}.tags span{display:inline-block;border:1px solid var(--line);border-radius:4px;padding:2px 8px;margin:0 6px 6px 0;font-size:13px}
.box{border:1px solid var(--line);border-left-width:6px;border-radius:6px;padding:12px 16px;margin:14px 0;background:var(--soft)}
.box.ok{border-left-color:var(--ok)}.box.bad{border-left-color:var(--bad);background:#fdf1f1}.box.wait{border-left-color:var(--wait)}.box.neutral{border-left-color:var(--mut)}
table{border-collapse:collapse;width:100%;margin:10px 0;font-size:14px}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{font-weight:600;background:var(--soft)}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.pill{display:inline-block;border-radius:10px;padding:1px 9px;font-size:13px;border:1px solid}.pill.ok{color:var(--ok)}.pill.neutral{color:var(--mut)}.pill.wait{color:var(--wait)}.pill.bad{color:var(--bad)}
code{font-family:ui-monospace,Consolas,monospace;font-size:13px;word-break:break-all}svg{max-width:100%;height:auto}
.scroll{overflow-x:auto}@media print{main{max-width:none}h2{break-after:avoid}table{break-inside:avoid}}
"""


def _num(x, digits=4):
    if x is None:
        return "–"
    if isinstance(x, float):
        if x != 0 and abs(x) < 10 ** -digits:
            return f"{x:.2e}".replace(".", ",")
        return f"{x:.{digits}f}".replace(".", ",")
    return str(x)


def _pct(x):
    return "–" if x is None else f"%{100 * x:.1f}".replace(".", ",")


def _table(head, rows, num_cols=()):
    h = "".join(f'<th class="{"n" if i in num_cols else ""}">{E(str(c))}</th>' for i, c in enumerate(head))
    body = ""
    for r in rows:
        body += "<tr>" + "".join(
            f'<td class="{"n" if i in num_cols else ""}">{c if isinstance(c, _Raw) else E(str(c))}</td>'
            for i, c in enumerate(r)) + "</tr>"
    return f'<div class="scroll"><table><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table></div>'


class _Raw(str):
    """Zaten guvenli HTML."""


def _forest(members):
    """Her (hipotez, ufuk) icin etki ve %95 araligi. Renk tek anlatim araci degildir: karar
    ayrica sekil ve metinle de verilir."""
    rows = [m for m in members if m.get("effect") is not None]
    if not rows:
        return ""
    vals = [v for m in rows for v in ([m["effect"]] + (m["ci"] or []))] + [0.0]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or 1.0
    lo, hi = lo - pad, hi + pad
    W, left, rowh = 760, 190, 30
    H = 40 + rowh * len(rows)
    x = lambda v: left + (v - lo) / (hi - lo) * (W - left - 20)  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Etki ve güven aralıkları">',
           f'<line x1="{x(0):.1f}" y1="14" x2="{x(0):.1f}" y2="{H - 22}" stroke="#5b6672" stroke-dasharray="4 3"/>',
           f'<text x="{x(0):.1f}" y="{H - 6}" font-size="12" text-anchor="middle" fill="#5b6672">0</text>']
    for i, m in enumerate(rows):
        y = 30 + rowh * i
        rej = m["decision"] == "reject"
        col = "#0b6b53" if rej else "#5b6672"
        label = f'{m["hypothesis"]} · {m["horizon"]} bar' + (" (ana)" if m["primary"] else "")
        out.append(f'<text x="8" y="{y + 4}" font-size="13" fill="#14202b">{E(label)}</text>')
        if m["ci"]:
            out.append(f'<line x1="{x(m["ci"][0]):.1f}" y1="{y}" x2="{x(m["ci"][1]):.1f}" y2="{y}" stroke="{col}" stroke-width="2"/>')
        cx = x(m["effect"])
        out.append(f'<rect x="{cx - 5:.1f}" y="{y - 5}" width="10" height="10" fill="{col}"/>' if rej else
                   f'<circle cx="{cx:.1f}" cy="{y}" r="5" fill="#fff" stroke="{col}" stroke-width="2"/>')
    out.append("</svg>")
    return "".join(out) + '<p class="mut">Dolu kare: doğrulandı. Boş daire: doğrulanmadı ya da veri yetersiz. Çizgi, tek hipotez için %95 aralıktır; aile geneli için düzeltilmiş değildir.</p>'


def _power_svg(pc):
    rows = pc["rows"]
    days = sorted({r["n_days"] for r in rows})
    effs = sorted({r["effect"] for r in rows})
    W, H, L, B_ = 640, 300, 56, 40
    x = lambda v: L + (effs.index(v) / max(1, len(effs) - 1)) * (W - L - 110)  # noqa: E731
    y = lambda p: 16 + (1 - p) * (H - B_ - 16)  # noqa: E731
    dash = ["", "6 4", "2 3", "8 3 2 3"]
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Güç eğrisi">']
    for p in (0, 0.5, 0.8, 1):
        out.append(f'<line x1="{L}" y1="{y(p):.1f}" x2="{W - 110}" y2="{y(p):.1f}" stroke="#d9dee4"/>'
                   f'<text x="{L - 6}" y="{y(p) + 4:.1f}" font-size="12" text-anchor="end" fill="#5b6672">%{int(p * 100)}</text>')
    for e in effs:
        out.append(f'<text x="{x(e):.1f}" y="{H - 18}" font-size="12" text-anchor="middle" fill="#5b6672">{_num(e, 2 if abs(e) >= 0.01 else 5)}</text>')
    out.append(f'<text x="{(L + W - 110) / 2}" y="{H - 2}" font-size="12" text-anchor="middle" fill="#5b6672">gömülü etki ({E(pc["param"])})</text>')
    for i, d in enumerate(days):
        pts = [(x(r["effect"]), y(r["power"])) for r in rows if r["n_days"] == d]
        out.append(f'<polyline fill="none" stroke="#14202b" stroke-width="2" stroke-dasharray="{dash[i % 4]}" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}"/>')
        out += [f'<circle cx="{a:.1f}" cy="{b:.1f}" r="3" fill="#14202b"/>' for a, b in pts]
        out.append(f'<text x="{pts[-1][0] + 8:.1f}" y="{pts[-1][1] + 4:.1f}" font-size="12" fill="#14202b">{d} gün</text>')
    out.append("</svg>")
    return "".join(out)


def _audit_html(a):
    if not a:
        return ('<div class="box wait"><b>Yöntem denetimi bu çalıştırmaya eklenmedi.</b> '
                'Yanlış pozitif oranı ve güç eğrisi için <code>svk audit</code> çalıştırıp çıktısını '
                '<code>--audit</code> ile verin.</div>')
    from .simulation import audit_row
    crit = {"met": ("Karşılandı", "ok"), "not_met": ("Karşılanmadı", "bad"), "not_tested": ("Sınanmadı", "wait")}
    stat = {"above": ("Kriterin üstünde", "bad"), "consistent": ("Kriterden ayırt edilemiyor", "wait"),
            "below": ("Kriterin altında", "ok"), "not_tested": ("Sınanmadı", "wait")}

    def cells(k, reps, alpha, tested=None):
        r = audit_row(int(k), int(reps), alpha, tested)   # dosyadaki turetilmis alanlara degil sayima bakilir
        if not r["denominator"]:
            return [reps, r["denominator"], r["false_rejects"], "–", _pct(alpha),
                    _Raw(f'<span class="pill {crit["not_tested"][1]}">{crit["not_tested"][0]}</span>'), "–",
                    _Raw(f'<span class="pill {stat["not_tested"][1]}">{stat["not_tested"][0]}</span>')]
        return [reps, r["denominator"], r["false_rejects"], _pct(r["rate"]), _pct(alpha),
                _Raw(f'<span class="pill {crit[r["criterion"]][1]}">{crit[r["criterion"]][0]}</span>'),
                f'{_pct(r["ci"][0])} – {_pct(r["ci"][1])}',
                _Raw(f'<span class="pill {stat[r["statistical"]][1]}">{stat[r["statistical"]][0]}</span>')]

    cols = ["Tekrar", "Sınanan tekrar", "Yanlış doğrulama", "Oran", "Kriter", "Kabul kriteri", "%95 aralık", "İstatistiksel durum"]
    gw = a.get("gate_worlds") or list(a.get("null_worlds", {}))
    rows = [[name if name in gw else name + " (bilgi amaçlı, karara bağlanmaz)", f]
            + cells(r["false_rejects"], w["reps"], r["alpha"], r.get("tested_reps"))
            for name, w in a.get("null_worlds", {}).items() for f, r in w["families"].items()]
    h = (f'<p>Etkisiz sentetik dünyalarda bütün karar süreci {E(str(a.get("label", "")))} tekrar edildi. Yanlış pozitif, '
         'ailede en az bir hipotezin doğrulanmış sayılmasıdır. İki soru ayrı yanıtlanır. <b>Kabul kriteri</b> kesin bir '
         'kuraldır: gözlenen oran kriteri aşıyorsa karşılanmamıştır (örneğin yüzde 5,1, yüzde 5 kriterini karşılamaz). '
         '<b>İstatistiksel durum</b> ise bu tekrar sayısıyla oranın kriterden ayırt edilip edilemediğini söyler.</p>')
    if a.get("binding"):
        bd = a["binding"]
        h += (f'<p class="mut">Bu denetim şu plana ve yönteme bağlıdır: plan <code>{E(str(bd.get("plan_id")))}</code>, '
              f'özet <code>{E(str(bd.get("plan_sha256"))[:16])}…</code>, yöntem sürümü <code>{E(str(bd.get("method_version")))}</code>. '
              'Başka bir planın, sürümün ya da verinin denetimi kabul edilmez.</p>')
    h += _table(["Etkisiz dünya", "Aile"] + cols, rows, (2, 3, 4, 5, 6, 8))
    h += ('<p class="mut">Sınanan tekrar: ailede en az bir hipotezin yeterli veriyle gerçekten sınandığı tekrar sayısı. '
          'Sınanmayan tekrar yanlış doğrulama üretemez; oran her yerde (bu tablo, komut satırı, karar kapısı) sınanan tekrarlar '
          'üzerinden hesaplanır. Hiçbir tekrar sınanmadıysa oran yazılmaz. Sayı planda istenen asgari tekrarın altındaysa sayım '
          'kanıt sayılmaz ve denetim yapılmamış kabul edilir. Yanlış doğrulama, ana analizle aynı kuralla sayılır: istatistiksel '
          'eşiği geçen ama planın asgari etkisinin altında kalan sonuç doğrulama değildir.</p>')
    if a.get("data_placebo"):
        dp = a["data_placebo"]
        prow = [[f] + cells(r["false_rejects"], dp["reps"], r["alpha"], r.get("tested_reps")) for f, r in dp["families"].items()]
        h += ("<h3>Kendi veride kesit içi karıştırma</h3><p>Çalışılan verinin kendisinde, her kesitte skorlar hisseler "
              "arasında rastgele dağıtıldı ve karar süreci yeniden çalıştırıldı. Getiriler gerçek kalır, skor ile hisse "
              "arasındaki bağ kopar. Bu denetim gerçek sonuca bakmaz.</p>"
              + _table(["Aile"] + cols, prow, (1, 2, 3, 4, 5, 7))
              + '<p class="mut">Karıştırma her kesitte bağımsızdır; skorun günden güne kalıcılığını korumaz.</p>')
    for name, note in a.get("notes", {}).items():
        h += f'<p class="mut"><b>{E(name)}:</b> {E(note)}</p>'
    if a.get("power"):
        h += "<h3>Güç eğrisi</h3><p>Ana ufukta, düzeltmeden sonra doğrulama oranı. Hedef güç %80.</p>" + _power_svg(a["power"])
        h += _table(["Gün", "Etki", "Güç", "%95 aralık"],
                    [[r["n_days"], _num(r["effect"], 2 if abs(r["effect"]) >= 0.01 else 5), _pct(r["power"]), f'{_pct(r["ci"][0])} – {_pct(r["ci"][1])}']
                     for r in a["power"]["rows"]], (0, 1, 2, 3))
    return h


NOT_CLAIMED = [
    "Sinyalin para kazandırdığını ya da kazandırmadığını söylemez; işlem maliyeti hesaba katılmamıştır.",
    "Neden-sonuç ilişkisi kurmaz; yalnızca sinyal ile sonraki fiyat davranışı arasındaki istatistiksel ilişkiye bakar.",
    "Yalnızca planda yazılı iddiaları, yalnızca bu dönemde ve bu hisselerde sınar. Başka dönem için garanti vermez.",
    "\"Doğrulanmadı\" sonucu sinyalin işe yaramadığını kanıtlamaz; veri azsa gerçek bir ilişki de görülmeyebilir.",
]
NEXT = {
    "confirmed": "Sonucu bağımsız bir dönemde, yeni bir kilitle tekrarlayın. Tek bir dönem kalıcılığı göstermez.",
    "confirmed_unreliable": "Kalan denetimi inceleyin. Alarm fiyat hareketinden türüyorsa, kuralına yakın bir rakiple yarış planı (versus) kilitleyin.",
    "confirmed_conditional": "Eksik denetimleri tamamlayın: bu kilit için svk audit çalıştırıp çıktısını --audit ile verin (skorda --signals ve --prices ile). Kabul kriteri karşılanmadıysa daha çok tekrarla (--final) yeniden ölçün.",
    "not_confirmed": "Veri yeterliliği hesabıyla (svk sufficiency) bu veri boyutunda hangi büyüklükte bir etkinin yakalanabildiğine bakın.",
    "insufficient_data": "Plan değiştirilmeden, veri biriktikçe aynı kilitle yeniden çalıştırın.",
    "partly_insufficient": "Plan değiştirilmeden, veri biriktikçe aynı kilitle yeniden çalıştırın.",
}


def plain_summary(res: dict) -> dict:
    """Teknik bilgi gerektirmeyen ozet. Rapor ve MCP ayni metni buradan alir."""
    pq, flow = res["quality"]["prices"], res["flow"]
    share = flow["located"] / max(flow["rows_valid"], 1)
    badpx = (pq.get("invalid_ohlc", 0) + pq.get("duplicate_bars", 0)) / max(pq.get("rows_in", 1), 1)
    gaps = pq.get("calendar_days_without_prices", 0)
    q_ok = share >= 0.9 and badpx <= 0.01 and not gaps
    q_txt = (f'Sinyal kayıtlarının {_pct(share)} kadarı fiyatla eşleşti; hatalı ya da yinelenen fiyat satırı oranı {_pct(badpx)}.'
             + (f' Takvimde olup fiyatı olmayan {gaps} gün var.' if gaps else "")
             + ("" if q_ok else " Sonuçları yorumlamadan önce veri kalitesi bölümüne bakın."))
    dec = res["decision"].replace("exploratory_", "")
    r_lab, r_cls = {"confirmed": ("Doğrulandı", "ok"), "confirmed_unreliable": ("Kanıt sayılmaz", "bad"),
                    "confirmed_conditional": ("Koşullu", "wait"),
                    "not_confirmed": ("Doğrulanmadı", "neutral")}.get(dec, ("Veri yetersiz", "wait"))
    rows = [{"question": "Veri kalitesi", "status": "Uygun" if q_ok else "Dikkat", "cls": "ok" if q_ok else "wait", "text": q_txt}]
    g = res.get("gate")
    if g:
        lab, cls, txt = GATE[g["status"]]
        failed = [c["label"] for c in g["checks"] if c["status"] == "fail"]
        if failed:
            txt += " Kalan: " + "; ".join(failed) + "."
        missing = [c["label"] for c in g["checks"] if c["status"] == "not_run"]
        if missing:
            txt += " Yapılmayan: " + "; ".join(missing) + "."
        vague = [c["label"] for c in g["checks"] if c["status"] == "inconclusive"]
        if vague:
            txt += " Belirsiz kalan: " + "; ".join(vague) + "."
        unmet = [c["label"] for c in g["checks"] if c["status"] == "criterion_not_met"]
        if unmet:
            txt += " Kabul kriterini karşılamayan: " + "; ".join(unmet) + "."
        rows.append({"question": "Yöntemin güvenilirliği", "status": lab, "cls": cls, "text": txt})
    rows.append({"question": "Sonuç", "status": r_lab, "cls": r_cls, "text": PLAIN[dec]})
    return {"headline": HEADLINE[dec], "rows": rows, "not_claimed": list(NOT_CLAIMED), "next_step": NEXT[dec],
            "exploratory": res["decision"].startswith("exploratory_")}


def _line_svg(xs, ys, *, lo=None, hi=None, ref=None, vline=None, xlab="", ylab="", ticks=None, label="Çizgi grafik"):
    """Tek serili cizgi grafik. ys icinde None olabilir (bosluk). ref: yatay kesikli cizgi;
    vline: dikey isaret; lo/hi: seritin alt ve ust siniri."""
    pts = [(x, y) for x, y in zip(xs, ys) if y is not None]
    if len(pts) < 2:
        return ""
    W, H, L, R, T, B_ = 680, 280, 56, 16, 30, 44
    vals = [y for _, y in pts] + ([ref] if ref is not None else []) \
        + [v for v in (lo or []) if v is not None] + [v for v in (hi or []) if v is not None]
    y0, y1 = min(vals), max(vals)
    pad = (y1 - y0) * 0.08 or 0.1
    y0, y1 = y0 - pad, y1 + pad
    x0, x1 = min(xs), max(xs)
    X = lambda v: L + (v - x0) / max(x1 - x0, 1e-9) * (W - L - R)  # noqa: E731
    Y = lambda v: T + (y1 - v) / (y1 - y0) * (H - T - B_)  # noqa: E731
    o = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(label)}" style="max-width:{W}px">']
    for i in range(5):
        v = y0 + (y1 - y0) * i / 4
        o.append(f'<line x1="{L}" y1="{Y(v):.1f}" x2="{W - R}" y2="{Y(v):.1f}" stroke="#e6eaee"/>'
                 f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" font-size="12" text-anchor="end" fill="#5b6672">{_num(v, 2)}</text>')
    if lo and hi:
        band = [(x, a, b) for x, a, b in zip(xs, lo, hi) if a is not None and b is not None]
        if len(band) > 1:
            path = " ".join(f"{X(x):.1f},{Y(b):.1f}" for x, _, b in band) + " " + \
                " ".join(f"{X(x):.1f},{Y(a):.1f}" for x, a, _ in reversed(band))
            o.append(f'<polygon points="{path}" fill="#14202b" fill-opacity="0.10"/>')
    if ref is not None:
        o.append(f'<line x1="{L}" y1="{Y(ref):.1f}" x2="{W - R}" y2="{Y(ref):.1f}" stroke="#5b6672" stroke-dasharray="5 4"/>')
    if vline is not None:
        o.append(f'<line x1="{X(vline):.1f}" y1="{T}" x2="{X(vline):.1f}" y2="{H - B_}" stroke="#b3261e" stroke-dasharray="3 3"/>')
    seg, segs = [], []
    for x, y in zip(xs, ys):
        if y is None:
            if seg:
                segs.append(seg)
            seg = []
        else:
            seg.append((x, y))
    if seg:
        segs.append(seg)
    for sg in segs:
        o.append(f'<polyline fill="none" stroke="#14202b" stroke-width="2" points="{" ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in sg)}"/>')
    for tx, tl in (ticks or []):
        o.append(f'<text x="{X(tx):.1f}" y="{H - B_ + 16}" font-size="12" text-anchor="middle" fill="#5b6672">{E(str(tl))}</text>')
    o.append(f'<text x="{(L + W - R) / 2}" y="{H - 6}" font-size="12" text-anchor="middle" fill="#5b6672">{E(xlab)}</text>')
    if ylab:
        o.append(f'<text x="{L}" y="14" font-size="12" fill="#5b6672">{E(ylab)}</text>')
    o.append("</svg>")
    return "".join(o)


def _health_html(res: dict) -> str:
    """Sinyal sagligi: betimleyici, karara girmez."""
    from .health import FLAG_TEXT
    hl = res.get("health")
    if not hl:
        return ""
    h = ('<h2>Sinyal sağlığı</h2><p>Bu bölüm betimleyicidir: hipotez testi değildir ve karara girmez. '
         'İşaretlenen gün "burada bir sorun var" demek değildir, "buraya bakın" demektir.</p>')

    def flag_table(flags, fmt):
        if not flags:
            return '<p class="mut">İşaretlenen gün yok.</p>'
        more = f'<p class="mut">İlk 15 satır gösteriliyor; toplam {len(flags)}.</p>' if len(flags) > 15 else ""
        return _table(["Gün", "Ne görüldü", "Değer"],
                      [[f["day"], FLAG_TEXT[f["code"]], fmt(f)] for f in flags[:15]], (2,)) + more

    for sc in hl.get("scores", []):
        n = len(sc["days"])
        h += (f'<h3>Skor: {E(sc["signal_id"])}</h3>'
              + _table(["Gösterge", "Değer"],
                       [["Skor olan gün sayısı", n], ["Günlük hisse sayısı (ortanca)", _num(sc["median_names"], 0)],
                        ["Günden güne sıralama benzerliği (ortanca)", _num(sc["median_rank_corr"], 2)],
                        ["Bir hissede en uzun değişmeyen seri (gün)", sc["longest_unchanged_run"]]], (1,)))
        idx = list(range(n))
        step = max(1, n // 6)
        svg = _line_svg(idx, sc["rank_corr"], xlab="gün", ylab="bir önceki günle sıralama korelasyonu",
                        ticks=[(i, sc["days"][i][5:]) for i in range(0, n, step)], label="Günden güne sıralama benzerliği")
        if svg:
            h += ("<p>Sıralama benzerliği, hisselerin skor sırasının bir önceki güne ne kadar benzediğidir "
                  "(1 = aynı sıra). Ani bir düşüş, skorun hesaplanma biçiminin değişmiş olabileceğini gösterir; "
                  "öyleyse öncesi ve sonrası tek bir dönem gibi sınanmamalıdır.</p>" + svg)
        h += flag_table(sc["flags"], lambda f: _num(f["value"], 2))
    ev = hl.get("events")
    if ev:
        hours = ", ".join(f"{k}:00 → {v}" for k, v in sorted(ev["by_hour"].items(), key=lambda kv: int(kv[0])))
        h += ("<h3>Alarm sıklığı</h3>"
              + _table(["Gösterge", "Değer"],
                       [["Gün başına alarm (ortanca)", _num(ev["median_per_day"], 1)],
                        ["Bir günde en çok alarm", ev["max_per_day"]], ["Hiç alarm olmayan gün", ev["days_without"]],
                        ["Alarmı olan hisse sayısı", ev["n_symbols_with_events"]],
                        ["En çok alarm veren hissenin payı", _pct(ev["top_symbol_share"])],
                        ["Saate göre alarm sayısı", hours]], (1,))
              + flag_table(ev["flags"], lambda f: _num(f["value"], 0)))
    for et, rows in (hl.get("profile") or {}).items():
        if not rows:
            continue
        xs = [r["offset"] for r in rows]
        svg = _line_svg(xs, [r["mean"] for r in rows], lo=[r["mean"] - 2 * r["se"] for r in rows],
                        hi=[r["mean"] + 2 * r["se"] for r in rows], ref=1.0, vline=-0.5,
                        xlab="giriş barına göre bar (0 = alarmdan sonraki ilk tam bar)", ylab="olağan düzeye oran",
                        ticks=[(x, x) for x in xs if x % 3 == 0], label="Olay zamanı profili")
        h += (f"<h3>Olay zamanı profili: {E(et)}</h3>"
              "<p>Alarmın çevresinde, bar bar ortalama fiyat aralığı; aynı hissenin aynı saatteki olağan düzeyine oran "
              "olarak (1 = olağan). Kırmızı çizgi, alarmın çaldığı barı (-1) alarmdan sonraki ilk tam bardan (0) ayırır. "
              "Çizginin solundaki yükseliş, hareketin alarmla aynı barda ya da ondan önce başladığını gösterir; "
              "yalnızca sağında yükseliş varsa hareket alarmı izlemiştir. Gölge, olayları bağımsız sayan "
              "kaba bir belirsizlik bandıdır; karar için hipotez sonuçlarına bakın.</p>" + svg)
    return h


def _plain_summary(res: dict) -> str:
    ps = plain_summary(res)
    return ("<h2>Üç satırda durum</h2>" + _table(
        ["Soru", "Durum", "Açıklama"],
        [[r["question"], _Raw(f'<span class="pill {r["cls"]}">{E(r["status"])}</span>'), r["text"]] for r in ps["rows"]])
            + f'<p><b>Önerilen sonraki adım:</b> {E(ps["next_step"])}</p>'
            + '<div class="box neutral"><b>Bu rapor neyi söylemez</b><ul>'
            + "".join(f"<li>{E(t)}</li>" for t in ps["not_claimed"]) + "</ul></div>")


ORIGIN = {"price_derived": ("Fiyat hareketinden türüyor", "bad",
                            "Alarm, çaldığı andaki fiyat hareketinden büyük ölçüde tahmin edilebiliyor. Böyle bir alarmın "
                            "ardından görülen oynaklık, alarmın bilgisi olmadan da beklenir; çünkü büyük hareketlerin "
                            "ardından oynaklık kendiliğinden yüksek kalır. Alarmla aynı ölçüde hareketli ama alarm "
                            "çalmamış bar neredeyse bulunmadığından, eşleştirmeli bir karşılaştırma da kurulamaz. "
                            "Geçerli tasarım, alarmı kuralına yakın basit bir rakiple yarıştırmaktır (versus)."),
          "not_detected": ("Bağ görülmedi", "ok",
                           "Alarmın çaldığı barlar, alarm olmayan barlardan belirgin biçimde daha hareketli değil. "
                           "Bu, alarmın başka bir fiyat özelliğinden türemediğini kanıtlamaz; yalnızca fiyat "
                           "aralığı sınanmıştır."),
          "unclear": ("Belirsiz", "wait", "Zayıf bir bağ var, ancak eşik düzeyinde değil."),
          "not_run": ("Yapılmadı", "wait", "Günlük veride ya da 20'den az olayda teşhis yapılmaz.")}


def _origin_html(res: dict) -> str:
    """Alarm teshisi: alarm fiyat hareketinden mi turuyor?"""
    h = ""
    for o in res.get("origin", []):
        lab, cls, txt = ORIGIN[o["verdict"]]
        h += (f'<h3>Alarmın kaynağı: {E(o["event_type"])} <span class="pill {cls}">{lab}</span></h3>'
              f"<p>{txt}</p>")
        rows = [[{0: "Alarmın çaldığı bar", -1: "Bir önceki bar", -2: "İki önceki bar"}[x["lag"]], x["n"],
                 _num(x["auc"], 3), "–" if not x["ci"] else f'{_num(x["ci"][0], 3)} – {_num(x["ci"][1], 3)}',
                 "–" if x["top5_share"] is None else _pct(x["top5_share"]),
                 "–" if x["comparable_share"] is None else _pct(x["comparable_share"])] for x in o["lags"]]
        if o["verdict"] != "not_run":
            h += (_table(["Bakılan bar", "Alarm", "AUC", "%95 aralık", "En hareketli %5'te çalan", "Benzeri bulunan"],
                         rows, (1, 2, 3, 4, 5))
                  + f'<p class="mut">Ölçü: barın fiyat aralığı bölü önceki {o["lookback_bars"]} barın ortalama aralığı. '
                    "AUC, rastgele bir alarm barının rastgele bir alarmsız bardan daha hareketli olma olasılığıdır: "
                    "0,5 bağ yok, 1 alarm hep en hareketli barlarda demektir; 0,60 üstü \"türüyor\" sayılır. "
                    "\"Benzeri bulunan\", alarmsız barların en hareketli yüzde 1'inin altında kalan alarmların payıdır. "
                    "Teşhis yalnızca alarmın çaldığı bara ve öncesine bakar; hipotezin ölçtüğü sonraki pencereye bakmaz.</p>")
    return h


METHOD_LABEL = {
    "control_attribution": "kontrol katkılı gün kümesi testi (kontrol pencerelerinin gürültüsü kendi günlerine "
                           "yazılır; p değeri t dağılımı ile işaret çevirmeli wild bootstrap sonucunun büyüğüdür)",
    "bootstrap_t": "gün kümeli bootstrap-t",
    "bootstrap_diff": "iki olay kümesinin farkı için gün kümeli bootstrap-t (alarm ve rakip kural aynı günlerle "
                      "birlikte yeniden örneklenir)",
    "symbol_permutation": "hisseler arası permütasyon testi (skor geçmişi hisseler arasında yer değiştirir)",
    "newey_west": "Newey-West standart hatalı t testi",
}


def _inference_line(res: dict) -> str:
    """Her hipotez icin gercekten kullanilan yontem; plan alanindan degil, sonuc kayitlarindan."""
    plan, inf = res["plan"], res["plan"]["inference"]
    used: dict[str, list[str]] = {}
    for m in res.get("members", []):
        hs = used.setdefault(m.get("method", "?"), [])
        if m["hypothesis"] not in hs:
            hs.append(m["hypothesis"])
    lines = [f'<b>{E(", ".join(hs))}:</b> {E(METHOD_LABEL.get(k, k))}' for k, hs in used.items()]
    pk = sorted({r.get("method") for r in res.get("placebo") or [] if r.get("method")})
    if pk:
        lines.append("<b>Plasebo testleri:</b> " + E("; ".join(METHOD_LABEL.get(k, k) for k in pk)))
    ok = sorted({o.get("method") for o in res.get("origin") or [] if o.get("method") and o.get("verdict") != "not_run"})
    if ok:
        lines.append("<b>Alarm teşhisi:</b> " + E("; ".join(METHOD_LABEL.get(k, k) for k in ok)))
    tail = f'{inf["n_resamples"]} yeniden örnekleme, tohum {inf["seed"]}'
    if any(k in ("bootstrap_t", "bootstrap_diff") for k in list(used) + pk + ok):
        tail += f', blok {inf["block_days"]} gün'
    return _Raw("<br>".join(lines + [E(tail)]))


def _method_version_line(res: dict) -> str:
    lock, run_v = res["lock"], res["meta"].get("method_version", "–")
    fmt = lock.get("lock_format")
    if fmt is None:
        return f"{run_v} (kilitsiz çalıştırma)"
    if fmt == 1:
        head = "Kilit yöntem sürümünü taşımıyor (23 Aralık 2026 öncesi kilit biçimi). "
        if lock.get("method_basis") == "declared":
            dec = ", ".join(f"{k} = {v}" for k, v in lock["declared"].items())
            return (head + f"Kullanılan yöntem kilitten belirlenemediği için beyana göre alındı: {dec} "
                    f'(beyan eden: {lock.get("declared_by") or "–"}, {lock.get("declared_at_utc") or "–"} UTC). '
                    f"Bu beyan kilitten doğrulanamaz. Çalıştıran yazılım: {run_v}")
        return head + f"Yöntem planda açıkça yazılı ya da plan bu seçimden etkilenmiyor. Çalıştıran yazılım: {run_v}"
    lv = lock.get("method_version")
    return f"kilit: {lv}; çalıştıran yazılım: {run_v}" + ("" if lv == run_v else " (kilitteki parametrelerle)")


def _gate_html(res: dict) -> str:
    g = res.get("gate")
    if not g:
        return ""
    pill = {"pass": ("Geçti", "ok"), "fail": ("Kaldı", "bad"), "not_run": ("Yapılmadı", "wait"),
            "criterion_not_met": ("Kriter karşılanmadı", "wait"), "inconclusive": ("Belirsiz", "wait")}
    h = ("<h3>Karara bağlanan denetimler</h3><p>Koşulsuz doğrulama yalnızca aşağıdakilerin hepsi yapılıp geçtiğinde "
         "verilir. Biri kalırsa sonuç kanıt sayılmaz; biri yapılmadıysa ya da kabul kriterini karşılamadıysa sonuç "
         "koşullu kalır. Kural planda kilitlidir.</p>"
         + _table(["Denetim", "Sonuç", "Ayrıntı"],
                  [[c["label"], _Raw(f'<span class="pill {pill[c["status"]][1]}">{pill[c["status"]][0]}</span>'), c["detail"]]
                   for c in g["checks"]]))
    if res.get("placebo"):
        h += ("<h3>Plasebo testleri: etkinin olmaması gereken yerler</h3>"
              "<p>Aynı ölçüm, alarmın etkisinin bulunmaması gereken üç yerde tekrarlandı. Sinyalden önceki pencerede etki "
              "çıkması, alarmın geleceği öngörmek yerine zaten olmuş bir fiyat hareketine tepki verdiğini gösterir; "
              "bu durumda alarm sonrası ölçüm alarmı değil hareketin kendi devamını ölçer.</p>"
              + _table(["Hipotez", "Plasebo", "Ufuk (bar)", "Sahte olay", "Etki", "Düzeltilmiş p", "Sonuç"],
                       [[r["hypothesis"], PLACEBO[r["kind"]], r["horizon"], r["n"], _num(r["effect"], 5), _num(r["p_adj"]),
                         _Raw(f'<span class="pill {pill[r["status"]][1]}">{pill[r["status"]][0]}</span>')]
                        for r in res["placebo"]], (2, 3, 4, 5)))
    return h


PLACEBO = {"pre": "Sinyalden önceki pencere", "symbol": "Aynı an, başka hisse",
           "day": "Aynı hisse ve saat, bir önceki gün"}


def render(res: dict) -> str:
    """Sonuc nesnesinden HTML metni."""
    meta, lock = res["meta"], res["lock"]
    blocked = res["status"] == "blocked"
    head = HEADLINE["blocked"] if blocked else HEADLINE[res["decision"].replace("exploratory_", "")]
    cls = "bad" if blocked else {"confirmed": "ok", "not_confirmed": "neutral", "confirmed_unreliable": "bad",
                                 "confirmed_conditional": "wait"}.get(
        res["decision"].replace("exploratory_", ""), "wait")
    lock_label = {"locked": "KİLİTLİ PLAN", "exploratory": "KEŞİF (kilitsiz)", "blocked": "KİLİT UYARISI"}[lock["state"]]
    p = ['<!doctype html><html lang="tr"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         f'<meta name="svk-decision" content="{E(res["decision"])}">',
         f'<title>Sinyal doğrulama raporu</title><style>{CSS}</style></head><body><main>',
         '<h1>Sinyal doğrulama raporu</h1>',
         f'<p class="tags"><span>{E(meta["data_label"])} VERİ</span><span>{lock_label}</span>'
         f'<span>svk {E(meta["svk_version"])}</span><span>şema {E(meta["schema_version"])}</span></p>',
         f'<div class="box {cls}"><b>{E(head)}</b></div>']
    if blocked:
        p.append(f'<div class="box bad"><b>{E(lock["message"])}</b> (kod: <code>{E(lock["code"])}</code>)<br>'
                 f'Kilitli plan kimliği: <code>{E(str(lock.get("old_id", "–")))}</code><br>'
                 f'Sunulan plan kimliği: <code>{E(str(lock.get("new_id", "–")))}</code><br>'
                 + ('Kilit dosyası değiştirilmedi ve hiçbir sonuç hesaplanmadı.</div>'
                    if lock["code"] in ("LOCK_METHOD_AMBIGUOUS", "LOCK_METHOD_UNSUPPORTED", "DECLARATION_INVALID") else
                    'Değişiklik bilinçliyse yeni bir <code>plan_id</code> ile yeni kilit oluşturun. Eski kilit ve kaydı silinmez.</div>'))
        if lock.get("diff"):
            p.append("<h2>Değişen alanlar</h2>" + _table(
                ["Alan", "Kilitli değer", "Yeni değer"],
                [[d["path"], json.dumps(d["old"], ensure_ascii=False), json.dumps(d["new"], ensure_ascii=False)]
                 for d in lock["diff"]]))
        p.append(_repro(res) + "</main></body></html>")
        return "".join(p)
    plan = res["plan"]
    p.append(_plain_summary(res))
    if lock["state"] == "exploratory":
        p.append('<div class="box wait"><b>Bu çalıştırma keşif amaçlıdır.</b> Plan kilitlenmeden çalıştırıldı; sonuçlar doğrulayıcı kanıt sayılmaz.</div>')
    # test edilen sinyal
    sq0, ev = res["quality"]["signals"], plan["signal_kind"] == "event"
    bar0 = "gün" if plan["bar_minutes"] == 1440 else f'{plan["bar_minutes"]} dakikalık bar'
    p.append("<h2>Test edilen sinyal</h2>")
    if plan.get("signal_description"):
        p.append(f'<p>{E(plan["signal_description"])}</p>')
    else:
        p.append('<p class="mut">Planda sinyal açıklaması verilmemiş (<code>signal_description</code>).</p>')
    kind_txt = ("Olay: belirli bir anda, belirli bir hisse için oluşan tekil kayıt (örneğin bir alarm). "
                "Her olayın ardından gelen fiyat penceresine bakılır." if ev else
                "Sürekli skor: her kesitte hisse başına bir değer. Aynı andaki hisseler skora göre "
                "sıralanır ve bu sıralamanın sonraki getiriyi sıralayıp sıralamadığına bakılır.")
    types = ", ".join(f"{k} ({v})" for k, v in sorted(sq0.get("by_type", {}).items())) or "–"
    rows0 = [["Ad", plan.get("signal_name", "–")], ["Tür", kind_txt],
             ["Olay türleri (adet)" if ev else "Skor kimlikleri (satır)", types],
             ["Geçerli kayıt", sq0["rows_valid"]], ["Hisse sayısı", sq0.get("n_symbols", "–")],
             ["Kayıt olan gün sayısı", sq0.get("n_days", "–")],
             ["İlk ve son kayıt", f'{sq0.get("first_signal", "–")} → {sq0.get("last_signal", "–")}'],
             ["Fiyatla eşleştirme", f'Giriş, kaydın kullanılabilir olduğu andan sonraki ilk tam {bar0}dır.'
              if plan["entry"]["rule"] == "next_full_bar" else "Giriş, kaydın gününün kapanış fiyatıdır."]]
    if ev:
        rows0.insert(3, ["Yön bilgisi olan olay", f'{sq0.get("with_direction", 0)} / {sq0["rows_valid"]}'])
    p.append(_table(["Alan", "Değer"], rows0))
    p.append(_origin_html(res))
    p.append("<h3>Bu sinyal için sınanan iddialar</h3><ul>" + "".join(
        f'<li><b>{E(h["id"])}:</b> {E(h.get("text") or TARGET[h["target"]])}'
        f' <span class="mut">(ölçü: {E(TARGET[h["target"]])}; ana ufuk {h["primary"]} bar; yön {DIR[h["direction"]]})</span></li>'
        for h in plan["hypotheses"]) + "</ul>")
    p.append('<p class="mut">Sinyalin nasıl üretildiği bu aracın bilgisi dışındadır; buradaki açıklama planı yazan kişinin beyanıdır.</p>')
    # plan ozeti
    p.append("<h2>Kilitli plan</h2>")
    bar = "günlük" if plan["bar_minutes"] == 1440 else f'{plan["bar_minutes"]} dakika'
    p.append(_table(["Alan", "Değer"], [
        ["Plan kimliği", plan["plan_id"]], ["Sorumlu", plan["owner"]],
        ["Plan özeti (SHA-256)", _Raw(f'<code>{E(str(lock.get("plan_sha256", "kilitsiz")))}</code>')],
        ["Kilit zamanı (UTC)", lock.get("locked_at_utc", "–")], ["Kayıt defteri", {"dogrulandi": "doğrulandı", "yok": "yok"}.get(lock.get("ledger"), "–")],
        ["Sinyal türü", "olay" if plan["signal_kind"] == "event" else "sürekli skor"],
        ["Bar süresi", bar], ["Seans", f'{plan["session"]["open"]}–{plan["session"]["close"]} ({plan["timezone"]})'],
        ["Giriş kuralı", f'{plan["entry"]["rule"]}, gecikme {plan["entry"]["delay_seconds"]} sn'],
        ["Referans endeks", plan.get("benchmark_symbol", "–")],
        ["Etkin plan özeti (varsayılanlarla)", _Raw(f'<code>{E(str(lock.get("effective_sha256", "–")))}</code>')],
        ["Yöntem sürümü", _method_version_line(res)],
        ["Çıkarım (kullanılan yöntem)", _inference_line(res)],
        ["Kontrol eşleştirmesi", f'{plan["control"]["match"]}, geriye {plan["control"]["lookback_days"]} gün, en az {plan["control"]["min_controls"]} pencere'],
    ]))
    p.append(_table(["Kimlik", "Hedef", "Ufuklar (bar)", "Ana ufuk", "Yön", "Aile", "Asgari gün / olay"],
                    [[h["id"], TARGET[h["target"]], ", ".join(map(str, h["horizons"])), h["primary"],
                      DIR[h["direction"]], f'{h["family"]} (eşik {_pct(plan["families"][h["family"]]["alpha"])}, {plan["families"][h["family"]].get("adjust", "holm")})',
                      f'{h["min_days"]} / {h["min_events"]}'] for h in plan["hypotheses"]]))
    # veri kalitesi
    pq, sq, flow = res["quality"]["prices"], res["quality"]["signals"], res["flow"]
    p.append("<h2>Veri kalitesi ve örneklem akışı</h2>")
    if "calendar_days" in pq:
        cls_ = "wait" if pq["calendar_days_without_prices"] or pq["off_calendar_bars"] else "ok"
        p.append(f'<div class="box {cls_}"><b>İşlem takvimi dosyası kullanıldı.</b> Fiyat aralığındaki takvim günü: {pq["calendar_days"]}. '
                 f'Takvimde olup fiyatı olmayan gün: {pq["calendar_days_without_prices"]} (boş gün olarak tutuldu, pencereler üstünden atlamaz). '
                 f'Takvimde olmayan günlere ait atılan bar: {pq["off_calendar_bars"]}.'
                 + (f' Takvimde erken kapanış saati verilen yarım gün: {pq["half_days"]}; bu günlerde kapanıştan sonraya ait atılan bar: '
                    f'{pq["after_early_close_bars"]}. Erken kapanışı aşan pencereler "seans sonu" gerekçesiyle dışlanır.' if "half_days" in pq else "")
                 + '</div>')
    p.append(_table(["Fiyat dosyası", "Sayı"], [
        ["Gelen satır", pq["rows_in"]], ["Kullanılan bar", pq["rows_used"]],
        ["Okunamayan zaman damgası", pq["bad_timestamps"]], ["Saat dilimi olmayan damga (plan saat dilimi varsayıldı)", pq["naive_timestamps"]],
        ["Yinelenen bar (ilki tutuldu)", pq["duplicate_bars"]], ["Geçersiz OHLC", pq["invalid_ohlc"]],
        ["Seans ızgarası dışında", pq["outside_session_grid"]], ["Veri kesiminden sonra", pq.get("after_cutoff", 0)],
        ["Sembol / gün / gün başına bar", f'{pq["symbols"]} / {pq["days"]} / {pq["bars_per_day"]}'],
        ["Izgara kapsamı", _pct(pq["grid_coverage"])], ["İlk ve son bar", f'{pq["first_bar"]} → {pq["last_bar"]}'],
    ], (1,)))
    srows = [["Gelen satır", sq["rows_in"]], ["Geçerli satır", sq["rows_valid"]],
             ["Okunamayan zaman damgası", sq["bad_timestamps"]], ["Saat dilimi olmayan damga", sq["naive_timestamps"]],
             ["Yinelenen satır (ilki tutuldu)", sq["duplicate_rows"]],
             ["Erişim gecikmesi nedeniyle kaydırılan (available_at)", sq.get("shifted_by_available_at", 0)],
             ["available_at, timestamp'ten önce (yok sayıldı)", sq.get("available_before_timestamp", 0)],
             ["Evren dışı", sq.get("outside_universe", 0)], ["Yinelenen kimlik", sq.get("duplicate_ids", 0)],
             ["Izgaraya yerleşen", flow["located"]]]
    for sev, n in (sq.get("by_severity") or {}).items():
        srows.append([f'Önem derecesi: {sev}', n])
    for code, n in sorted(flow["excluded_at_location"].items()):
        srows.append([f'Dışlanan: {REASONS.get(code, code)}', n])
    p.append(_table(["Sinyal dosyası", "Sayı"], srows, (1,)))
    leak = flow["excluded_at_location"].get("LEAK_AFTER_ENTRY", 0)
    if plan["entry"]["rule"] == "next_full_bar":
        p.append('<p class="mut">Sızıntı denetimi: giriş, sinyalin kullanılabilir olduğu andan kesinlikle sonra başlayan ilk tam bardır. Bu kuralda bir sinyal kendi giriş fiyatından sonra gelemez; geç gelen sinyalin girişi ileri kayar ve yukarıda sayılır.</p>')
    else:
        p.append(f'<div class="box {"bad" if leak else "ok"}"><b>Sızıntı denetimi:</b> giriş fiyatından sonra kullanılabilir olan {leak} kayıt analiz dışında bırakıldı.</div>')
    if res.get("staleness") and res["staleness"]["unchanged_share"] is not None:
        st = res["staleness"]
        p.append(f'<p><b>Bayatlık göstergesi:</b> bir önceki gözlemle aynı kalan skorların payı {_pct(st["unchanged_share"])}; bütün hisselerin aynı kaldığı kesit sayısı {st["frozen_cross_sections"]}. Aynı değerin tekrarı güncelleme yapılmadığını kanıtlamaz, bakılması gereken yeri gösterir.</p>')
    p.append(_health_html(res))
    # hipotezler
    p.append("<h2>Hipotez sonuçları</h2>" + _forest(res["members"]))
    rows = []
    for m in res["members"]:
        lab, c = DECISION[m["decision"]]
        rows.append([m["hypothesis"], f'{m["horizon"]}{" (ana)" if m["primary"] else ""}', m["n"], m["n_days"],
                     _num(m["effect"], 5), "–" if not m["ci"] else f'{_num(m["ci"][0], 5)} – {_num(m["ci"][1], 5)}',
                     _num(m["p"]), _num(m.get("p_adj")), _Raw(f'<span class="pill {c}">{lab}</span>')])
    p.append(_table(["Hipotez", "Ufuk (bar)", "Örnek", "Gün", "Etki", "%95 aralık", "Ham p", "Düzeltilmiş p", "Karar"], rows, (2, 3, 4, 5, 6, 7)))
    rel = [m for m in res["members"] if m.get("control_level") is not None]
    if rel:
        hy = {h["id"]: h for h in plan["hypotheses"]}
        p.append("<h3>Olağan düzeye göre etki</h3>" + _table(
            ["Hipotez", "Ufuk (bar)", "Etki", "Kontrol pencerelerinde olağan düzey", "Göreli etki", "Planda istenen asgari"],
            [[m["hypothesis"], f'{m["horizon"]}{" (ana)" if m["primary"] else ""}', _num(m["effect"], 5),
              _num(m["control_level"], 5), "–" if m.get("effect_rel") is None else _pct(m["effect_rel"]),
              "–" if hy[m["hypothesis"]].get("min_effect_rel") is None else _pct(hy[m["hypothesis"]]["min_effect_rel"])]
             for m in rel], (1, 2, 3, 4, 5)))
        p.append('<p class="mut">Göreli etki = ortalama etki / aynı hissenin alarmsız geçmiş günlerde aynı saatteki ortalama düzeyi. '
                 'Mutlak harekette düzey ortalama mutlak anormal getiri, oynaklıkta sonraki pencerenin oynaklığıdır. '
                 'Planda asgari göreli etki yazılıysa, istatistiksel eşiği geçen ama bu oranın altında kalan sonuç doğrulama sayılmaz.</p>')
    p.append('<p class="mut">Örnek: olay çalışmasında olay sayısı, skor çalışmasında kesit sayısı. Hesaplanamayan ya da verisi yetersiz üyeler aile boyutunu azaltmaz. Sonuç nedensellik göstermez.</p>')
    if res.get("breakdowns"):
        p.append("<h3>Alt gruplara göre döküm (betimleyici)</h3>"
                 '<div class="box neutral">Bu tablolar yalnızca betimleyicidir. Ana ufukta, analize giren olayların alt gruplardaki '
                 'ortalama etkisini gösterir. p değeri verilmez, karara ve çoklu test düzeltmesine girmez; alt gruplar arasında '
                 'fark olduğu buradan iddia edilemez. Standart hata gün kümelidir ve küçük gruplarda güvenilmezdir.</div>')
        for hid in dict.fromkeys(b_["hypothesis"] for b_ in res["breakdowns"]):
            for b_ in (x for x in res["breakdowns"] if x["hypothesis"] == hid):
                p.append(f'<p><b>{E(hid)}</b> · {E(b_["dimension"])} · ana ufuk {b_["horizon"]} bar</p>' + _table(
                    ["Grup", "Olay", "Gün", "Ortalama etki", "Standart hata", "Göreli etki"],
                    [[r["label"], r["n"], r["n_days"], _num(r["mean"], 5), _num(r["se"], 5),
                      "–" if r["effect_rel"] is None else _pct(r["effect_rel"])] for r in b_["rows"]], (1, 2, 3, 4, 5)))
    for dc in res.get("decay") or []:
        if not dc["n_common"]:
            continue
        vals = [r["mean"] for r in dc["rows"]]
        top = max(abs(v) for v in vals) or 1.0
        W, H, n = 420, 150, len(vals)
        xs = [50 + i * (W - 80) / max(n - 1, 1) for i in range(n)]
        ys = [H / 2 - v / top * (H / 2 - 24) for v in vals]
        svg = (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Ufka göre ortalama" style="max-width:{W}px">'
               f'<line x1="30" y1="{H / 2}" x2="{W - 10}" y2="{H / 2}" stroke="#5b6672" stroke-dasharray="4 3"/>'
               + (f'<polyline fill="none" stroke="#14202b" stroke-width="2" points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))}"/>' if n > 1 else "")
               + "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#14202b"/>'
                         f'<text x="{x:.1f}" y="{H - 4}" font-size="12" text-anchor="middle" fill="#5b6672">{r["k"]} bar</text>'
                         f'<text x="{x:.1f}" y="{y - 9:.1f}" font-size="12" text-anchor="middle" fill="#14202b">{_num(v, 4)}</text>'
                         for x, y, v, r in zip(xs, ys, vals, dc["rows"])) + "</svg>")
        p.append(f'<h3>Sönümlenme: {E(dc["hypothesis"])}, ortak örneklem</h3>'
                 f'<p>Bütün ufukların hesaplanabildiği aynı {dc["n_common"]} kesitte, ufka göre ortalama '
                 f'{"IC" if dc["target"] == "ic" else "dilim farkı"}. Ufuklar aynı kesitlerle karşılaştırıldığı için fark örneklem '
                 'değişiminden gelmez.</p>' + svg
                 + _table(["Ufuk (bar)", "Ortak kesitte ortalama", "Ortak kesit", "Ufkun kendi kesit sayısı"],
                          [[r["k"], _num(r["mean"], 5), dc["n_common"], r["n_own"]] for r in dc["rows"]], (0, 1, 2, 3))
                 + '<p class="mut">Betimleyicidir, ayrı bir test değildir; karar yukarıdaki tablodadır.</p>')
    vs = [m for m in res["members"] if m.get("versus")]
    if vs:
        p.append("<h3>Basit kurala karşı yarış</h3>"
                 '<p>Bu hipotezlerde etki, alarmın tek başına ölçüsü değil, basit bir rakip kurala göre farkıdır. '
                 'İki küme aynı kontrol pencereleriyle ölçülür; doğrulama, alarmdan sonra görülen etkinin rakip kuraldan sonra '
                 'görülenden büyük olduğu anlamına gelir.</p>')
        for rule in dict.fromkeys(m["versus"]["rule"] for m in vs):
            grp = [m for m in vs if m["versus"]["rule"] == rule]
            v0 = grp[0]["versus"]
            if rule == "naive_trigger":
                p.append(f'<p><b>Rakip kural (sıklığı eşitlenmiş aralık kuralı):</b> bir barın fiyat aralığı, önceki {v0["lookback_bars"]} barın '
                         f'ortalama aralığının {_num(v0["threshold"], 2)} katını aşarsa alarm sayılır. Eşik, rakip kural aynı veride gerçek '
                         'alarmlarla aynı sayıda alarm üretecek şekilde, yalnızca fiyat aralıklarına bakılarak seçilir.</p>')
            else:
                p.append(f'<p><b>Rakip kural (sabit eşik):</b> {v0["bar_minutes"]} dakikalık barın aralığı (en yüksek − en düşük), aynı seanstaki '
                         f'önceki {v0["lookback_bars"]} barın ortalama aralığının {_num(v0["range_mult"], 2)} katını aşarsa'
                         + (f' ve barın hacmi önceki {v0["lookback_bars"]} barın ortalama hacminin {_num(v0["volume_mult"], 2)} katını aşarsa'
                            if rule == "range_volume_rule" else "")
                         + ' kural çalar. Kural bar kapandığında bilinir; ölçüm bir sonraki fiyat barından başlar. Eşik planda '
                         f'yazılıdır, veriye göre ayarlanmaz. Kuralın ham sinyal sayısı {v0.get("n_fired", "–")}; aynı hissede en uzun '
                         'pencere bitmeden gelen yinelemeler alarmlardaki kuralla atılır.'
                         + (f' Bir alarmın penceresi içinde (alarmdan sonra, en uzun ufuk bitene kadar) çalan {v0.get("n_after_alarm", 0)} '
                            'kıyas sinyali yarışa alınmadı: bu sinyaller alarmın işaret ettiği hareketin içindedir ve alarmın '
                            'etkisini rakibe yazardı.' if plan["rival"].get("skip_after_alarm") else
                            ' Alarmın penceresi içinde çalan kıyas sinyalleri de yarışa dahildir (planda böyle seçilmiş).')
                         + '</p>')
            fixed = rule != "naive_trigger"
            head = ["Hipotez", "Ufuk (bar)", "Alarm sayısı", "Rakip sinyal sayısı",
                    "Alarma yakın rakip sinyal" if fixed else "Ortak bar", "Ayrışan olay", "Alarm etkisi", "Rakip etkisi", "Fark"]
            rows_ = [[m["hypothesis"], m["horizon"], m["n"], m["versus"]["n_rival"], m["versus"]["shared"], m["versus"]["distinct"],
                      _num(m["versus"]["effect_alarm"], 5), _num(m["versus"]["effect_rival"], 5), _num(m["effect"], 5)] for m in grp]
            p.append(_table(head, rows_, (1, 2, 3, 4, 5, 6, 7, 8)))
            if fixed:
                p.append(_table(["Hipotez", "Ufuk (bar)", "Rakip kuralın çalmadığı anlardaki alarm", "Bu alarmların ortalama etkisi"],
                                [[m["hypothesis"], m["horizon"], m["versus"].get("n_alarm_only"), _num(m["versus"].get("effect_alarm_only"), 5)]
                                 for m in grp], (1, 2, 3))
                         + '<p class="mut">Betimleyicidir: rakip kuralın yakın zamanda çalmadığı anlardaki alarmların kontrol pencerelerine göre '
                         'ortalama etkisi. Ayrı bir test değildir.</p>')
            if any(m["versus"].get("rival_short") for m in grp):
                p.append('<div class="box wait"><b>Rakip kural yeterince çalmadı.</b> Rakip kuralın analize giren sinyal sayısı planda '
                         'istenen asgari olay sayısının altında kaldığı ufuklarda fark sınanmadı; sonuç "yetersiz veri"dir.</div>')
            if any(m["versus"]["same_rule"] for m in grp):
                p.append(f'<div class="box wait"><b>Alarm ile rakip kural neredeyse aynı anlarda çalıyor.</b> '
                         f'İki kümenin ayrıştığı olay sayısı planda istenen en az {plan["control"]["rival_min_distinct"]} olayın altında '
                         'kaldığı ufuklarda fark sınanmadı ve p değeri 1 yazıldı. Bu, alarmın işe yaramadığını değil, '
                         'bu basit kuraldan ayırt edilemediğini gösterir.</div>')
        p.append('<p class="mut">Ortak ya da yakın sinyaller farkta büyük ölçüde birbirini götürür; karşılaştırmayı ayrışan olaylar belirler. '
                 'Yarışı kazanmak, alarmın bu basit kurallardan daha iyi an seçtiğini gösterir; alarmın fiyat dışı bir bilgi taşıdığını '
                 'tek başına kanıtlamaz, çünkü daha seçici bir fiyat kuralı da bu kuralları geçebilir.</p>')
    ex = []
    for m in res["members"]:
        for code, n in sorted(m["excluded"].items()):
            ex.append([m["hypothesis"], m["horizon"], REASONS.get(code, code), n])
    if ex:
        p.append("<h3>Hipotez bazında dışlananlar</h3>" + _table(["Hipotez", "Ufuk", "Gerekçe", "Sayı"], ex, (1, 3)))
    p.append("<h2>Yöntem denetimi</h2>" + _gate_html(res) + _audit_html(res.get("audit")))
    p.append("<h2>Yöntem sınırları</h2><ul>"
             + ("<li>Anormal getiri piyasa modeliyle hesaplandı: hisse getirisi eksi (alfa + beta × endeks getirisi). Alfa ve beta her olay için yalnızca önceki "
                f'{plan["abnormal_return"]["estimation_days"]} günün getirilerinden tahmin edilir; olay günü tahmine girmez.</li>'
                if plan["abnormal_return"]["model"] == "market_model" else
                "<li>Anormal getiri, hisse getirisi eksi endeks getirisidir (beta 1 varsayımı). Piyasa modeli planda <code>abnormal_return.model: market_model</code> ile seçilebilir.</li>") + 
             "<li>İşlem takvimi, verilmişse takvim dosyasından, verilmemişse fiyat dosyasındaki günlerden alınır. Takvim verilmezse fiyatı hiç olmayan bir işlem günü fark edilmez. Yarım gün ve işlem durması eksik bar olarak görünür ve sayılır.</li>"
             "<li>Kontrol pencereleri yalnızca geçmişten seçilir. Alarmı tetikleyen fiyat hareketinin kendisi oynaklığı yükseltiyorsa, eşleştirme kuralı bunu tam ayıramayabilir; yöntem denetimindeki tetiklenen alarm dünyasına bakın. Böyle alarmlarda hipoteze <code>versus</code> eklenerek alarm basit bir rakip kuralla yarıştırılabilir (<code>naive_trigger</code>: sıklığı eşitlenmiş aralık kuralı; <code>range_rule</code>, <code>range_volume_rule</code>: planda yazılı sabit eşikli kıyas kuralları).</li>"
             "<li>Tavan ya da taban kilitli barlarda yüksek ve düşük eşittir, Parkinson oynaklığı sıfır çıkar.</li></ul>")
    p.append("<h2>Terimler</h2>" + _table(["Terim", "Anlamı"], [[a, b] for a, b in GLOSSARY]))
    p.append(_repro(res) + "</main></body></html>")
    return "".join(p)


def _repro(res):
    m = res["meta"]
    return "<h2>Tekrar üretim bilgisi</h2>" + _table(["Alan", "Değer"], [
        ["Sinyal dosyası", m["signals_name"]], ["Sinyal özeti (SHA-256)", _Raw(f'<code>{E(m["signals_sha256"])}</code>')],
        *([["Takvim dosyası", m["calendar_name"]], ["Takvim özeti (SHA-256)", _Raw(f'<code>{E(m["calendar_sha256"])}</code>')]] if m.get("calendar_sha256") else []),
        ["Fiyat dosyası", m["prices_name"]], ["Fiyat özeti (SHA-256)", _Raw(f'<code>{E(m["prices_sha256"])}</code>')],
        ["Ortam", f'Python {m["python"]}, numpy {m["numpy"]}, pandas {m["pandas"]}'],
        ["Çalıştırma kimliği", res.get("run_id", "–")]])
