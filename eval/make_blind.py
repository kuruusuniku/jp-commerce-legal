#!/usr/bin/env python3
"""採点用に base / r1 の回答を匿名化(A/B をランダム割当)して eval/blind/ に置く。対応表は eval/results/blind_map.json。"""
import json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
ids = sys.argv[1:]
mp_path = ROOT/"eval"/"results"/"blind_map.json"
mp = json.loads(mp_path.read_text()) if mp_path.exists() else {}
(ROOT/"eval"/"blind").mkdir(exist_ok=True)
rnd = random.Random(20261204)
for pid in sorted(set(json.loads((ROOT/"eval"/"problems.json").read_text())["problems"][i]["id"] for i in range(15))):
    if ids and pid not in ids: continue
    b = ROOT/"eval"/"answers"/"base"/f"{pid}.md"; r = ROOT/"eval"/"answers"/"r1"/f"{pid}.md"
    if not (b.exists() and r.exists()): continue
    order = ["base", "r1"]; rnd.shuffle(order)
    mp[pid] = {"A": order[0], "B": order[1]}
    for lab, cond in mp[pid].items():
        src = b if cond == "base" else r
        (ROOT/"eval"/"blind"/f"{pid}_{lab}.md").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
mp_path.parent.mkdir(exist_ok=True)
mp_path.write_text(json.dumps(mp, ensure_ascii=False, indent=1))
print(len(mp), "problems blinded")
