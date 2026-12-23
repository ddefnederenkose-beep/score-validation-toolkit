import sys, glob, pickle, numpy as np, json
from cand import CANDS, decide
from svk.stats import binom_ci
names = sys.argv[1].split(","); eff = sys.argv[2]; cands = sys.argv[3].split(";") if len(sys.argv) > 3 and sys.argv[3] else list(CANDS)
import os
SRC = os.environ.get("SRC", "")
limit = int(sys.argv[4]) if len(sys.argv) > 4 else 10**9
res = {}
for nm in names:
    data = []
    for f in sorted(glob.glob(f"/tmp/inf/{SRC}d_{nm}_{eff}_*.pkl")):
        if len(pickle.load(open(f, "rb"))[0][0]) != 5: continue
        data += pickle.load(open(f, "rb"))
    data = data[:limit]
    if not data: continue
    row = {}
    for c in cands:
        fam = prim = 0; single05 = single017 = nt = 0
        for i, rep in enumerate(data):
            a, b, ps, tested = decide(rep, CANDS[c], i)
            fam += a; prim += b
            if tested[1]:
                nt += 1; single05 += ps[1] <= 0.05; single017 += ps[1] <= 0.05 / 3
        n = len(data)
        row[c] = {"n": n, "fam": fam, "prim": prim, "tested": nt, "p05": single05, "p017": single017}
    res[nm] = row
    print(f"\n== {nm} etki {eff}  tekrar {len(data)}", flush=True)
    for c, r in row.items():
        lo, hi = binom_ci(r["fam"], r["n"])
        print(f"{c:16s} aile {r['fam']:5d} = %{100*r['fam']/r['n']:5.2f} [{100*lo:4.1f},{100*hi:4.1f}]  ana ufuk Holm %{100*r['prim']/r['n']:5.2f}  tekil p<=.05 %{100*r['p05']/max(r['tested'],1):5.2f}  p<=.0167 %{100*r['p017']/max(r['tested'],1):5.2f}  sinanan {r['tested']}", flush=True)
json.dump(res, open(f"/tmp/inf/res_{'_'.join(names)[:40]}_{eff}.json", "w"))
