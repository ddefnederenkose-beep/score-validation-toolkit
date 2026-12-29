#!/usr/bin/env python3
"""Cevrimdisi kurulum paketi hazirlar.

Internete acik bir makinede calistirilir; cikan klasor (ya da zip) internete kapali makineye
tasinir ve orada ag baglantisi olmadan kurulur. Hedef makinenin isletim sistemi ve Python surumu
bu makineninkinden farkli olabilir.

    python tools/cevrimdisi_paket.py --out svk-cevrimdisi                       # bu makine icin
    python tools/cevrimdisi_paket.py --out paket --platform win_amd64 --python 3.13
    python tools/cevrimdisi_paket.py --out paket --platform macosx_14_0_arm64 --python 3.12
    python tools/cevrimdisi_paket.py --out paket --platform manylinux_2_28_x86_64 --python 3.12

Paket yalnizca cekirdegi icerir (komut satiri ve HTML rapor). MCP baglantisi ve test araclari
dahil degildir.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQ = ROOT / "requirements-cekirdek.txt"

KURULUM = """SVK cevrimdisi kurulum
======================

Bu klasor internet baglantisi olmadan kurulur. Gerekli tek sey Python {py} (64 bit).
Hedef: {plat}

Linux / macOS:
    python3 -m venv svk-ortam
    svk-ortam/bin/python -m pip install --no-index --find-links tekerler -r requirements-cekirdek.txt
    svk-ortam/bin/python -m pip install --no-index --find-links tekerler --no-deps svk
    svk-ortam/bin/svk --version
    svk-ortam/bin/svk demo --case anomaly --out deneme

Windows (PowerShell ya da cmd):
    py -{py} -m venv svk-ortam
    svk-ortam\\Scripts\\python -m pip install --no-index --find-links tekerler -r requirements-cekirdek.txt
    svk-ortam\\Scripts\\python -m pip install --no-index --find-links tekerler --no-deps svk
    svk-ortam\\Scripts\\svk --version
    svk-ortam\\Scripts\\svk demo --case anomaly --out deneme

Beklenen son satir: "karar: confirmed_conditional" ve deneme klasorunde report.html.
"--no-index" pip'in internete cikmasini engeller; kurulum sirasinda ag gerekmez.

Dosya ozetleri OZETLER.txt icindedir (SHA-256). Kullanilan acik kaynak kutuphaneler ve lisanslari
LISANSLAR.md dosyasindadir.
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--platform", help="pip platform etiketi (or. win_amd64); bos ise bu makine")
    ap.add_argument("--python", help="hedef Python surumu (or. 3.13); bos ise bu makine")
    ap.add_argument("--zip", action="store_true", help="klasoru ayrica zip olarak da yaz")
    a = ap.parse_args()
    if bool(a.platform) != bool(a.python):
        ap.error("--platform ve --python birlikte verilir")
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        ap.error(f"{out} bos degil")
    wh = out / "tekerler"
    wh.mkdir(parents=True)
    pip = [sys.executable, "-m", "pip"]
    subprocess.run([*pip, "wheel", "--no-deps", "-q", "-w", str(wh), str(ROOT)], check=True)
    cmd = [*pip, "download", "-q", "-r", str(REQ), "-d", str(wh), "--only-binary=:all:"]
    if a.platform:
        cmd += ["--platform", a.platform, "--python-version", a.python, "--implementation", "cp"]
    subprocess.run(cmd, check=True)
    shutil.copy(REQ, out / REQ.name)
    shutil.copy(ROOT / "docs" / "bagimliliklar.md", out / "LISANSLAR.md")
    py = a.python or f"{sys.version_info.major}.{sys.version_info.minor}"
    (out / "KURULUM.txt").write_text(KURULUM.format(py=py, plat=a.platform or "bu paketi hazirlayan makineyle ayni"),
                                     encoding="utf-8")
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}"
             for p in sorted(out.rglob("*")) if p.is_file()]
    (out / "OZETLER.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if a.zip:
        shutil.make_archive(str(out), "zip", out.parent, out.name)
    print(f"{out}: {len(list(wh.iterdir()))} teker")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
