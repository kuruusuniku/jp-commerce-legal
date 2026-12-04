#!/usr/bin/env python3
"""論点ノート(knowledge/issues/*.md)の検索・検証・刻印。= 知識層(M2)の読み書きと陳腐化管理。

  notes.py find "返品 8日"          # 日常語・論点語でノートを探す (aliases/title/本文を採点)
  notes.py show tsuhan-henpin        # ノート全文
  notes.py list                      # ノート一覧と状態
  notes.py check [id ...]            # 参照条文・裁判例の実在 / 本文の引用検証 / 条文が改正されて陳腐化していないか
  notes.py stamp [id ...]            # check が通ったノートに『検証日・条文ハッシュ』を刻印 (書込み経路の最後に必ず実行)

ノートの front matter (1行1項目):
  id / title / aliases(カンマ区切り) / statutes(『法令名 条番号』を ; 区切り) / cases(case_id をカンマ区切り) / status
  verified_at / hashes (stamp が自動記入: 法令ID#条番号=条文テキストのsha1先頭10桁)
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import re
import subprocess
import sys

from lawlib import ROOT, db
from legalref import Refs, parse_article_spec

NOTES = ROOT / "knowledge" / "issues"


def parse(path):
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n(.*)", raw, re.S)
    if not m:
        return None
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return {"path": path, "fm": fm, "body": m.group(2), "raw": raw}


def load_all(ids=None):
    out = []
    for p in sorted(NOTES.glob("*.md")):
        n = parse(p)
        if n and (not ids or n["fm"].get("id") in ids):
            out.append(n)
    return out


def split_list(v: str, seps=";"):
    return [x.strip() for x in re.split(f"[{seps}]", v) if x.strip()]


def sha(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:10]


def cmd_list(a):
    for n in load_all():
        fm = n["fm"]
        print(f"{fm.get('id'):28} {fm.get('status', '?'):9} 検証 {fm.get('verified_at', '-'):10} {fm.get('title')}")


def cmd_find(a):
    q = [t for t in re.split(r"[\s　,、]+", a.query) if t]
    res = []
    for n in load_all():
        fm = n["fm"]
        score = 0
        hay_alias = (fm.get("aliases", "") + "," + fm.get("title", "") + "," + fm.get("id", ""))
        for t in q:
            if t in hay_alias:
                score += 5
            score += min(n["body"].count(t), 4)
        if score:
            res.append((score, n))
    res.sort(key=lambda x: -x[0])
    if not res:
        print("該当ノートなし → 一次資料(law.py / case.py)で直接調べ、新規ノート化を検討")
        return
    for s, n in res[: a.n]:
        fm = n["fm"]
        print(f"[{s:2d}] {fm['id']}  {fm.get('title')}\n      statutes: {fm.get('statutes', '')}\n      → notes.py show {fm['id']}")


def cmd_show(a):
    for n in load_all([a.id]):
        print(n["raw"])
        return
    sys.exit("ノートが無い")


def verify(n, c, refs):
    """returns (problems:list[str], hashes:dict, upcoming:list[str])"""
    probs, hashes, upc = [], {}, []
    fm = n["fm"]
    for s in split_list(fm.get("statutes", "")):
        m = re.match(r"(\S+)\s+(.+)", s)
        if not m:
            probs.append(f"statutes の書式不正: {s!r}")
            continue
        law, art = m.group(1), m.group(2)
        lid = refs.resolve(law)
        if not lid:
            probs.append(f"法令名を解決できない: {law}")
            continue
        for one in re.split(r"[,、]", art):
            one = one.strip()
            if one.startswith("別表"):
                row = c.execute("SELECT text FROM articles WHERE law_id=? AND rev_kind='current' AND article_title LIKE ?", (lid, one + "%")).fetchone()
                key = f"{lid}#{one}"
            else:
                num = parse_article_spec(one)
                row = c.execute("SELECT text FROM articles WHERE law_id=? AND rev_kind='current' AND article_num=? AND is_suppl=0", (lid, num)).fetchone() if num else None
                key = f"{lid}#{num}"
            if not row:
                probs.append(f"✗ 実在しない条文: {law} {one}")
                continue
            hashes[key] = sha(row["text"])
            if not one.startswith("別表"):
                up = c.execute("SELECT text FROM articles WHERE law_id=? AND rev_kind='upcoming' AND article_num=? AND is_suppl=0", (lid, num)).fetchone()
                u = c.execute("SELECT enforcement_date FROM laws WHERE law_id=? AND rev_kind='upcoming'", (lid,)).fetchone()
                if u and (up is None or up["text"] != row["text"]):
                    upc.append(f"{law} {one} は {u['enforcement_date']} 施行予定の改正で変わる")
    for cid in split_list(fm.get("cases", ""), ",;"):
        if not c.execute("SELECT 1 FROM cases WHERE case_id=?", (cid,)).fetchone():
            probs.append(f"✗ 収録されていない裁判例 case_id={cid}")
    return probs, hashes, upc


def body_check(n):
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "cite_check.py"), "-", "--json"], input=n["body"], text=True, capture_output=True)
    import json
    try:
        d = json.loads(p.stdout)
    except Exception:  # noqa: BLE001
        return ["cite_check 実行失敗: " + p.stderr[:200]]
    out = []
    for r in d["laws"]:
        if r["status"] == "missing":
            out.append(f"✗ 本文の条文引用が不正: {r['cite']} ({r['msg']})")
        elif r["status"] == "unattributed":
            out.append(f"? 法令名不明の条文引用: {r['cite']}")
    for r in d["cases"]:
        if r["status"] == "not_in_corpus":
            out.append(f"⚠ 本文の裁判例がコーパス外: {r['cite']}")
    for r in d["quotes"]:
        if r["status"] == "quote_not_found":
            out.append(f"⚠ 本文の引用文が原典に無い: 「{r['cite']}」")
    return out


def cmd_check(a, stamp=False):
    c = db()
    refs = Refs(c)
    bad_total = 0
    for n in load_all(a.ids):
        fm = n["fm"]
        probs, hashes, upc = verify(n, c, refs)
        probs += body_check(n)
        stale = []
        old = dict(x.split("=", 1) for x in split_list(fm.get("hashes", "")) if "=" in x)
        for k, v in hashes.items():
            if k in old and old[k] != v:
                stale.append(f"条文が改正されている(再検証要): {k}")
        hard = [p for p in probs if p.startswith("✗")]
        state = "NG" if hard else ("STALE" if stale else ("WARN" if probs or upc else "OK"))
        print(f"[{state:5}] {fm.get('id')}  ({len(hashes)}条文)")
        for p in probs + stale:
            print("        ", p)
        for u in upc:
            print("         ⏳", u)
        bad_total += bool(hard)
        if stamp:
            if hard:
                print("         → 刻印しない(✗あり)")
                continue
            lines = n["raw"].split("\n", 1)[0:1]
            raw = n["raw"]
            raw = re.sub(r"^(verified_at|hashes|upcoming):.*\n", "", raw, flags=re.M)
            add = f"verified_at: {dt.date.today().isoformat()}\nhashes: {'; '.join(f'{k}={v}' for k, v in sorted(hashes.items()))}\n"
            if upc:
                add += f"upcoming: {' / '.join(upc)}\n"
            raw = raw.replace("\n---\n", "\n" + add + "---\n", 1)
            n["path"].write_text(raw, encoding="utf-8")
            print("         → 刻印 OK")
    sys.exit(1 if bad_total else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("find"); p.add_argument("query"); p.add_argument("-n", type=int, default=5)
    p = sub.add_parser("show"); p.add_argument("id")
    p = sub.add_parser("check"); p.add_argument("ids", nargs="*")
    p = sub.add_parser("stamp"); p.add_argument("ids", nargs="*")
    a = ap.parse_args()
    if a.cmd == "list":
        cmd_list(a)
    elif a.cmd == "find":
        cmd_find(a)
    elif a.cmd == "show":
        cmd_show(a)
    elif a.cmd == "check":
        cmd_check(a)
    elif a.cmd == "stamp":
        cmd_check(a, stamp=True)


if __name__ == "__main__":
    main()
