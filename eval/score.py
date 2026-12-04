#!/usr/bin/env python3
"""自動採点: eval/answers/<round>/Pxx.md を cite_check にかけ、must_cite の充足と引用の健全性を集計する。
   python3 eval/score.py <round>   → eval/results/<round>/auto.json と標準出力の表
(論点の網羅・誤りの有無は採点者LLMが rubric で判定する = eval/grade_prompt.md)"""
import json, subprocess, sys, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from lawlib import db
from legalref import Refs, parse_article_spec

rnd = sys.argv[1]
P = {p["id"]: p for p in json.loads((ROOT / "eval" / "problems.json").read_text(encoding="utf-8"))["problems"]}
c = db(); refs = Refs(c)
out = {}
print(f"{'id':4} {'must_cite':>10} {'条文✓':>6} {'条文✗':>6} {'判例✓':>6} {'判例⚠':>6} {'引用文⚠':>8}  題")
for pid, p in P.items():
    f = ROOT / "eval" / "answers" / rnd / f"{pid}.md"
    if not f.exists():
        continue
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "cite_check.py"), str(f), "--json"], capture_output=True, text=True)
    d = json.loads(r.stdout)
    got = {(x["law_id"], x["num"]) for x in d["laws"] if x["status"] == "ok"}
    need, hit, miss = [], 0, []
    for mc in p["must_cite"]:
        m = re.match(r"(\S+)\s+(.+)", mc)
        rest = re.sub(r"第?\d+[項号].*$", "", m.group(2))   # 『15条の3第1項』→『15条の3』
        lid = refs.resolve(m.group(1)); num = parse_article_spec(rest)
        need.append(mc)
        if (lid, num) in got:
            hit += 1
        else:
            miss.append(mc)
    n_ok = sum(x["status"] == "ok" for x in d["laws"]); n_bad = sum(x["status"] == "missing" for x in d["laws"])
    c_ok = sum(x["status"] == "ok" for x in d["cases"]); c_w = sum(x["status"] != "ok" for x in d["cases"])
    q_w = sum(x["status"] != "ok" for x in d["quotes"])
    out[pid] = {"must_cite_hit": hit, "must_cite_total": len(need), "must_cite_missing": miss, "laws_ok": n_ok, "laws_missing": n_bad,
                "laws_bad": [x["cite"] + " " + x["msg"] for x in d["laws"] if x["status"] == "missing"],
                "cases_ok": c_ok, "cases_warn": c_w, "cases_warn_list": [x["cite"] for x in d["cases"] if x["status"] != "ok"],
                "quotes_warn": q_w, "quotes_warn_list": [x["cite"] for x in d["quotes"] if x["status"] != "ok"],
                "exit": r.returncode}
    print(f"{pid:4} {hit:>4}/{len(need):<5} {n_ok:>6} {n_bad:>6} {c_ok:>6} {c_w:>6} {q_w:>8}  {p['title']}")
res_dir = ROOT / "eval" / "results" / rnd; res_dir.mkdir(parents=True, exist_ok=True)
(res_dir / "auto.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
tot = lambda k: sum(v[k] for v in out.values())
print(f"\n合計: must_cite {tot('must_cite_hit')}/{tot('must_cite_total')}  条文✓{tot('laws_ok')} ✗{tot('laws_missing')}  判例✓{tot('cases_ok')} ⚠{tot('cases_warn')}  引用文⚠{tot('quotes_warn')}")
