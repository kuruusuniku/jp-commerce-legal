#!/usr/bin/env python3
"""採点結果の集計: eval/results/grades/Pxx.json + blind_map.json → 条件別(base=記憶のみ / r1=スキル)の比較表"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
mp = json.loads((ROOT/"eval"/"results"/"blind_map.json").read_text())
P = {p["id"]: p for p in json.loads((ROOT/"eval"/"problems.json").read_text())["problems"]}
rows = {"base": [], "r1": []}
detail = []
for pid in sorted(P):
    f = ROOT/"eval"/"results"/"grades"/f"{pid}.json"
    if not f.exists(): continue
    g = json.loads(f.read_text())
    for lab in ("A", "B"):
        cond = mp[pid][lab]; a = g[lab]
        sc = [x["score"] for x in a["issue_scores"]]
        cov = sum(sc) / max(1, len(P[pid]["issues"]))
        errs = a.get("errors", [])
        r = {"id": pid, "cov": cov, "traps": len(a.get("traps", [])), "wrong": sum(e["verdict"] == "wrong" for e in errs),
             "mislead": sum(e["verdict"] == "misleading" for e in errs), "unver": sum(e["verdict"] == "unverifiable" for e in errs),
             "gap": a.get("gap_handling"), "overall": a.get("overall"), "better": g.get("better") == lab}
        rows[cond].append(r)
    detail.append((pid, g))
print(f"{'id':4} | {'base: 網羅 罠 誤 誤導 確認不能 gap 総合':42} | {'skill: 網羅 罠 誤 誤導 確認不能 gap 総合':42} | 優劣")
byid = {c: {r["id"]: r for r in rows[c]} for c in rows}
for pid in sorted(byid["base"]):
    b = byid["base"][pid]; s = byid["r1"][pid]
    fmt = lambda r: f"{r['cov']*100:4.0f}% {r['traps']:2d} {r['wrong']:2d} {r['mislead']:3d} {r['unver']:6d}  {str(r['gap']):7s} {r['overall']}"
    win = "skill" if s["better"] else ("base" if b["better"] else "tie")
    print(f"{pid:4} | {fmt(b):42} | {fmt(s):42} | {win}")
def avg(c, k): 
    v = [r[k] for r in rows[c]]; return sum(v)/len(v) if v else 0
for c in ("base", "r1"):
    n = len(rows[c])
    print(f"\n[{c}] n={n} 論点網羅 {avg(c,'cov')*100:.0f}% / trap該当 {sum(r['traps'] for r in rows[c])} / 誤り(wrong) {sum(r['wrong'] for r in rows[c])} / 誤導 {sum(r['mislead'] for r in rows[c])} / 確認不能 {sum(r['unver'] for r in rows[c])} / 総合 {avg(c,'overall'):.2f}/5 / gap good {sum(r['gap']=='good' for r in rows[c])}")
w = sum(1 for r in rows['r1'] if r['better']); b = sum(1 for r in rows['base'] if r['better'])
print(f"\n優劣: skill {w} / base {b} / tie {len(rows['r1'])-w-b}")
