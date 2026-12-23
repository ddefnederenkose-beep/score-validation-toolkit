"""Plan kilidi: standart ozet, kilit dosyasi, zincirli kayit defteri ve degisiklik takibi.

Bir ozet tek basina planin veriden once yazildigini kanitlamaz. Bunu kanitlayan sey, kilit
kaydinin kurumun kendi surum gecmisinde (ornegin bir git deposunda) veriden once yer almasidir.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from . import METHOD_VERSION, SUPPORTED_LOCK_METHODS, __version__
from .contracts import validate_plan


class LockError(RuntimeError):
    """Kilit bozuk ya da plan kilitten sonra degismis."""

    def __init__(self, code: str, message: str, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.detail = detail or {}


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def plan_hash(plan: dict) -> str:
    return sha256_bytes(canonical(plan))


def _ledger_lines(ledger: Path) -> list[dict]:
    if not ledger.exists():
        return []
    return [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines() if x.strip()]


def verify_ledger(ledger: str | Path) -> list[dict]:
    """Zinciri dogrular; bozuksa LockError."""
    rows = _ledger_lines(Path(ledger))
    prev = "0" * 64
    for i, r in enumerate(rows):
        body = {k: v for k, v in r.items() if k != "entry_sha256"}
        if r.get("prev") != prev or sha256_bytes(canonical(body)) != r.get("entry_sha256"):
            raise LockError("LEDGER_BROKEN", f"kayit defteri {i + 1}. satirda bozuk")
        prev = r["entry_sha256"]
    return rows


def create_lock(plan_path: str | Path, out_dir: str | Path, approver: str = "",
                now: datetime | None = None) -> Path:
    """Plani dogrular, kilit dosyasini yazar, deftere bir satir ekler."""
    plan_path, out_dir = Path(plan_path), Path(out_dir)
    raw = plan_path.read_bytes()
    plan = json.loads(raw.decode("utf-8"))
    validate_plan(plan)
    out_dir.mkdir(parents=True, exist_ok=True)
    ph = plan_hash(plan)
    lock_path = out_dir / f"{plan['plan_id']}.lock"
    if lock_path.exists():
        old = json.loads(lock_path.read_text(encoding="utf-8"))
        if old["plan_sha256"] == ph:
            return lock_path
        raise LockError("LOCK_EXISTS", "bu plan kimligiyle baska bir kilit var; yeni surum icin "
                        "plan_id degistirin", {"old": old["plan_sha256"], "new": ph})
    when = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Kilit, plani yazildigi gibi (plan) ve varsayilanlari doldurulmus haliyle (effective_plan)
    # tasir. Hesap effective_plan ile yapilir: yazilimin varsayilanlari sonradan degisse de bu
    # kilidin parametreleri ve yontemi ayni kalir.
    effective = validate_plan(plan)
    eh = plan_hash(effective)
    lock = {"lock_format": 2, "plan_id": plan["plan_id"], "plan_sha256": ph,
            "source_sha256": sha256_bytes(raw), "locked_at_utc": when, "svk_version": __version__,
            "method_version": METHOD_VERSION, "effective_sha256": eh, "approver": approver,
            "plan": plan, "effective_plan": effective}
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=1), encoding="utf-8")
    ledger = out_dir / "ledger.jsonl"
    rows = verify_ledger(ledger)
    body = {"plan_id": plan["plan_id"], "plan_sha256": ph, "source_sha256": lock["source_sha256"],
            "locked_at_utc": when, "svk_version": __version__, "approver": approver,
            "method_version": METHOD_VERSION, "effective_sha256": eh,
            "prev": rows[-1]["entry_sha256"] if rows else "0" * 64}
    body["entry_sha256"] = sha256_bytes(canonical({k: v for k, v in body.items()}))
    with open(ledger, "a", encoding="utf-8") as f:
        f.write(json.dumps(body, ensure_ascii=False, sort_keys=True) + "\n")
    return lock_path


def plan_diff(old: dict, new: dict, prefix: str = "") -> list[dict]:
    """Iki plan arasinda degisen alanlar (yol, eski, yeni)."""
    out = []
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(set(old) | set(new)):
            out += plan_diff(old.get(k, "<yok>"), new.get(k, "<yok>"), f"{prefix}.{k}" if prefix else k)
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for i, (a, b) in enumerate(zip(old, new)):
            out += plan_diff(a, b, f"{prefix}[{i}]")
    elif old != new:
        out.append({"path": prefix, "old": old, "new": new})
    return out


# Bicim 1 kilitlerin kullanildigi donemde varsayilani degismis, sonucu etkileyen plan alanlari ve
# her degerin gecerli oldugu donem. Plan alani acikca yazmiyorsa hangi degerin kullanildigi
# kilitten belirlenemez.
FORMAT1_CHOICES = {
    "event_method": {"bootstrap_t": "7e565b2 oncesi surumler (23 Aralik 2026 ogleden sonrasina kadar)",
                     "control_attribution": "7e565b2 surumu (yontem 2026-12-23.3)"},
    "score_method": {"newey_west": "ilk surum 5f13cbc (21 Aralik 2026)",
                     "symbol_permutation": "b6da6e8 ve sonrasi"},
}


def undetermined_fields(raw_plan: dict) -> list[str]:
    """Bicim 1 bir kilidin planinda, degeri kilitten belirlenemeyen ve sonucu etkileyen alanlar."""
    inf = raw_plan.get("inference") or {}
    if raw_plan.get("signal_kind") == "event":
        # yaris (versus) hipotezleri fark testiyle sinanir; olay yontemi onlari etkilemez
        need = any("versus" not in h for h in raw_plan.get("hypotheses", []))
        return ["event_method"] if need and "event_method" not in inf else []
    return [] if "score_method" in inf else ["score_method"]


def declaration_path(lock_path: str | Path) -> Path:
    lock_path = Path(lock_path)
    return lock_path.with_name(lock_path.name + ".yontem.json")


def _read_declaration(lock_path: Path, recorded: str, need: list[str], rows: list[dict] | None) -> dict | None:
    p = declaration_path(lock_path)
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        dec = d["declared"]
    except (OSError, ValueError, KeyError) as e:
        raise LockError("DECLARATION_INVALID", "yontem beyani dosyasi okunamadi") from e
    if d.get("plan_sha256") != recorded or sorted(dec) != sorted(need) \
            or any(dec[k] not in FORMAT1_CHOICES[k] for k in dec):
        raise LockError("DECLARATION_INVALID", "yontem beyani bu kilide ait degil ya da gecersiz deger tasiyor")
    if rows is not None and not any(r.get("type") == "method_declaration" and r.get("plan_sha256") == recorded
                                    and r.get("declared") == dec for r in rows):
        raise LockError("DECLARATION_INVALID", "yontem beyani kayit defterinde yok ya da defterdekinden farkli")
    return d


def declare_method(lock_path: str | Path, declared: dict, by: str, now: datetime | None = None) -> Path:
    """Bicim 1 bir kilidin hangi yontemle kullanildigini, kilide dokunmadan, ayri bir beyan
    dosyasina ve kayit defterine yazar. Beyan bir kez yapilir; degistirilemez."""
    lock_path = Path(lock_path)
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if "effective_plan" in lock:
        raise LockError("DECLARATION_NOT_NEEDED", "bu kilit yontemini zaten tasiyor; beyan gerekmez")
    if plan_hash(lock["plan"]) != lock["plan_sha256"]:
        raise LockError("LOCK_TAMPERED", "kilit dosyasindaki plan kayitli ozetle uyusmuyor")
    need = undetermined_fields(lock["plan"])
    if not need:
        raise LockError("DECLARATION_NOT_NEEDED", "bu kilidin hesabi belirsiz bir varsayilana bagli degil")
    if sorted(declared) != sorted(need) or any(declared[k] not in FORMAT1_CHOICES[k] for k in declared):
        raise LockError("DECLARATION_INVALID", "beyan su alan(lar) icin gerekli: " + "; ".join(
            f"{k} = " + " | ".join(FORMAT1_CHOICES[k]) for k in need))
    if not by:
        raise LockError("DECLARATION_INVALID", "beyan eden kisi (--by) bos olamaz")
    path = declaration_path(lock_path)
    if path.exists():
        raise LockError("DECLARATION_EXISTS", "bu kilit icin yontem beyani zaten var; beyan degistirilemez")
    when = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    d = {"type": "method_declaration", "plan_id": lock["plan_id"], "plan_sha256": lock["plan_sha256"],
         "declared": dict(declared), "declared_by": by, "declared_at_utc": when,
         "note": "Kilit yontem surumunu tasimadigi icin bu deger kilitten dogrulanamaz; beyan edenin bildirimidir."}
    ledger = lock_path.parent / "ledger.jsonl"
    if ledger.exists():
        rows = verify_ledger(ledger)
        body = {**d, "prev": rows[-1]["entry_sha256"] if rows else "0" * 64}
        body["entry_sha256"] = sha256_bytes(canonical(body))
        with open(ledger, "a", encoding="utf-8") as f:
            f.write(json.dumps(body, ensure_ascii=False, sort_keys=True) + "\n")
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _keeps(raw, eff) -> bool:
    """Etkin plan, yazilan planin her degerini aynen tasiyor mu (yalniz eksikler doldurulmus)."""
    if isinstance(raw, dict):
        return isinstance(eff, dict) and all(k in eff and _keeps(v, eff[k]) for k, v in raw.items())
    if isinstance(raw, list):
        return isinstance(eff, list) and len(raw) == len(eff) and all(_keeps(a, b) for a, b in zip(raw, eff))
    return raw == eff


def load_lock(lock_path: str | Path, plan_path: str | Path | None = None) -> tuple[dict, dict]:
    """Kilidi okur ve denetler. (dogrulanmis plan, kilit bilgisi) dondurur.

    Denetimler: kilidin icindeki plan kayitli ozetle uyusuyor mu; yanindaki defter saglam mi ve
    bu kilidi iceriyor mu; verilen plan dosyasi kilitli planla ayni mi. Biri tutmazsa LockError.
    """
    lock_path = Path(lock_path)
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        embedded, recorded = lock["plan"], lock["plan_sha256"]
    except (OSError, ValueError, KeyError) as e:
        raise LockError("LOCK_UNREADABLE", "kilit dosyasi okunamadi") from e
    actual = plan_hash(embedded)
    info = {"plan_id": lock.get("plan_id"), "plan_sha256": recorded,
            "locked_at_utc": lock.get("locked_at_utc"), "approver": lock.get("approver", ""),
            "ledger": "yok"}
    if actual != recorded:
        raise LockError("LOCK_TAMPERED", "kilit dosyasindaki plan kayitli ozetle uyusmuyor",
                        {"old_id": recorded, "new_id": actual, "diff": []})
    ledger = lock_path.parent / "ledger.jsonl"
    rows = None
    if ledger.exists():
        rows = verify_ledger(ledger)
        if not any(r.get("type") is None and r["plan_sha256"] == recorded and r["plan_id"] == lock["plan_id"]
                   for r in rows):
            raise LockError("LOCK_NOT_IN_LEDGER", "kilit kayit defterinde yok",
                            {"old_id": recorded, "new_id": actual, "diff": []})
        info["ledger"] = "dogrulandi"
    if plan_path is not None:
        new = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        nh = plan_hash(new)
        if nh != recorded:
            raise LockError("PLAN_CHANGED", "plan kilitlendikten sonra degismis",
                            {"old_id": recorded, "new_id": nh, "diff": plan_diff(embedded, new)})
    if "effective_plan" in lock:
        # bicim 2: parametreler ve yontem surumu kilitte sabit
        eff, mv = lock["effective_plan"], lock.get("method_version")
        eh = plan_hash(eff)
        if eh != lock.get("effective_sha256") or not _keeps(embedded, eff):
            raise LockError("LOCK_TAMPERED", "kilit dosyasindaki etkin plan kayitli ozetle ya da planla uyusmuyor",
                            {"old_id": lock.get("effective_sha256"), "new_id": eh, "diff": []})
        if info["ledger"] == "dogrulandi" and not any(
                r["plan_sha256"] == recorded and r.get("effective_sha256") == eh
                and r.get("method_version") == mv for r in rows):
            raise LockError("LOCK_NOT_IN_LEDGER", "kilidin etkin plani ya da yontem surumu kayit defterindekiyle uyusmuyor",
                            {"old_id": recorded, "new_id": actual, "diff": []})
        if mv not in SUPPORTED_LOCK_METHODS:
            raise LockError("LOCK_METHOD_UNSUPPORTED",
                            f"kilit {mv} yontem surumuyle olusturulmus; bu yazilim ({METHOD_VERSION}) o surumun "
                            "hesabini yeniden uretemiyor. Kilidin olusturuldugu surumu kullanin ya da plani yeni "
                            "bir kimlikle yeniden kilitleyin", {"old_id": recorded, "new_id": actual, "diff": []})
        plan = validate_plan(eff, legacy=True)      # kilitten sonra eklenen alanlar eski davranisla dolar
        info.update(lock_format=2, method_version=mv, effective_sha256=eh)
    else:
        # bicim 1 (23 Aralik oncesi): kilit degistirilmez. Yontem surumu kayitli olmadigi icin,
        # sonucu etkileyen ve o donemde varsayilani degismis bir alan planda yazili degilse
        # varsayim yapilmaz: acik beyan yoksa calistirilmaz.
        need = undetermined_fields(embedded)
        info.update(lock_format=1, method_version=None, method_basis="plan")
        src = embedded
        if need:
            dec = _read_declaration(lock_path, recorded, need, rows if info["ledger"] == "dogrulandi" else None)
            if dec is None:
                opts = "; ".join(f"{k}: " + ", ".join(f"{v} ({w})" for v, w in FORMAT1_CHOICES[k].items()) for k in need)
                raise LockError(
                    "LOCK_METHOD_AMBIGUOUS",
                    "bu kilit yontem surumunu tasimiyor ve hangi yontemle kullanildigi kilitten belirlenemiyor "
                    f"({opts}). Varsayim yapilmadi. Kullanilan yontemi 'svk declare-method' ile beyan edin ya da "
                    "plani yeni bir kimlikle yeniden kilitleyin",
                    {"old_id": recorded, "new_id": actual, "diff": [], "undetermined": need})
            src = dict(embedded)
            src["inference"] = {**(embedded.get("inference") or {}), **dec["declared"]}
            info.update(method_basis="declared", declared=dec["declared"], declared_by=dec.get("declared_by", ""),
                        declared_at_utc=dec.get("declared_at_utc"))
        plan = validate_plan(src, legacy=True)
        info["effective_sha256"] = plan_hash(plan)
    return plan, info
