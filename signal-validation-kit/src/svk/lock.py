"""Plan kilidi: standart ozet, kilit dosyasi, zincirli kayit defteri ve degisiklik takibi.

Bir ozet tek basina planin veriden once yazildigini kanitlamaz. Bunu kanitlayan sey, kilit
kaydinin kurumun kendi surum gecmisinde (ornegin bir git deposunda) veriden once yer almasidir.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from . import LEGACY_METHOD_VERSION, METHOD_VERSION, SUPPORTED_LOCK_METHODS, __version__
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
    if ledger.exists():
        rows = verify_ledger(ledger)
        if not any(r["plan_sha256"] == recorded and r["plan_id"] == lock["plan_id"] for r in rows):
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
        # bicim 1 (surum sabitlenmeden once): kilit degistirilmez; son sabitlenmemis surumun
        # davranisiyla calisir, guncel varsayilanlar sessizce uygulanmaz
        plan = validate_plan(embedded, legacy=True)
        info.update(lock_format=1, method_version=LEGACY_METHOD_VERSION, effective_sha256=plan_hash(plan))
    return plan, info
