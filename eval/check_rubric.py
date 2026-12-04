#!/usr/bin/env python3
"""rubric の must_cite が収録コーパスに実在するか検証する (採点基準自体の誤りを防ぐ)。"""
import json, re, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
P = json.loads((ROOT/"eval"/"problems.json").read_text(encoding="utf-8"))
bad = 0
for p in P["problems"]:
    lines = []
    for c in p["must_cite"]:
        m = re.match(r"(\S+)\s+(.+)", c)
        lines.append(f"{m.group(1)}第{m.group(2)}")
    txt = "。\n".join(lines)
    r = subprocess.run([sys.executable, str(ROOT/"scripts"/"cite_check.py"), "-", "--json", "--no-quotes"], input=txt, text=True, capture_output=True)
    d = json.loads(r.stdout)
    oks = [x for x in d["laws"] if x["status"] == "ok"]
    if len(oks) != len(p["must_cite"]) or any(x["status"] != "ok" for x in d["laws"]):
        bad += 1
        print(p["id"], "NG", [(x["cite"], x["status"], x["msg"]) for x in d["laws"] if x["status"] != "ok"], len(oks), len(p["must_cite"]))
    else:
        print(p["id"], "OK", len(oks))
sys.exit(1 if bad else 0)
