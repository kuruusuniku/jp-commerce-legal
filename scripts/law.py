#!/usr/bin/env python3
"""法令コーパス検索CLI。回答に使う条文は必ずここで取得した本文を原典とする(記憶で引用しない)。

  law.py list                                 # 収録法令・施行日・施行予定の改正
  law.py toc  特商法                           # 条文見出し一覧
  law.py get  特商法 12の6 [12の7 ...]          # 条文本文 (委任先と施行予定の改正も表示)
  law.py get  民法 548の2 --para 1             # 項だけ
  law.py search "返品 特約 通信販売" [--law 特商法] [-n 8] [--suppl]
"""
from __future__ import annotations

import argparse
import re
import sys

from lawlib import db
from legalref import Refs, article_title_from_num, parse_article_spec


def hdr(r) -> str:
    return f"【{r['title']}】{r['law_num']} / 施行 {r['enforcement_date']} / {r['revision_id']}"


def cmd_list(c, refs, a):
    print(f"{'tier':4} {'施行日':10} {'条文数':>6}  法令名 (略称)  / 施行予定の改正")
    for r in c.execute("SELECT * FROM laws WHERE rev_kind='current' ORDER BY tier, law_key"):
        n = c.execute("SELECT COUNT(*) FROM articles WHERE law_id=? AND rev_kind='current' AND is_suppl=0", (r["law_id"],)).fetchone()[0]
        up = c.execute("SELECT * FROM laws WHERE law_id=? AND rev_kind='upcoming'", (r["law_id"],)).fetchone()
        ab = (r["abbrev"] or "").split(",")[0]
        print(f"{r['tier']:4} {r['enforcement_date']:10} {n:6d}  {r['title'][:46]}{'（' + ab + '）' if ab else ''}"
              + (f"  ⚠ 施行予定 {up['enforcement_date']}" if up else ""))


def need_law(refs, name):
    lid = refs.resolve(name)
    if not lid:
        cands = refs.candidates(name)
        sys.exit(f"法令名を解決できない: {name!r}" + (f"  候補: {cands[:8]}" if cands else "  (law.py list で確認)"))
    return lid


def cmd_toc(c, refs, a):
    lid = need_law(refs, a.law)
    r = refs.laws[lid]
    print(hdr(r))
    for x in c.execute("SELECT article_num,article_title,caption,chapter_path FROM articles WHERE law_id=? AND rev_kind='current' AND is_suppl=0 ORDER BY id", (lid,)):
        print(f"{x['article_title']}{x['caption']}")


def delegates(c, refs, lid, art_title, num):
    """同梱の施行令・施行規則のうち、本法の当該条を『法第○条』で参照している条文"""
    out = []
    pat = re.compile("法" + re.escape(art_title) + r"(?!の[〇一二三四五六七八九十百])")
    for fid in refs.family(lid):
        if fid == lid:
            continue
        rows = c.execute("SELECT article_title,caption,text FROM articles WHERE law_id=? AND rev_kind='current' AND is_suppl=0 AND text LIKE ?",
                         (fid, f"%法{art_title}%")).fetchall()
        for x in rows:
            if pat.search(x["text"]):
                out.append((refs.laws[fid]["title"], x["article_title"], x["caption"]))
    return out


def cmd_get(c, refs, a):
    lid = need_law(refs, a.law)
    r = refs.laws[lid]
    print(hdr(r))
    up = c.execute("SELECT * FROM laws WHERE law_id=? AND rev_kind='upcoming'", (lid,)).fetchone()
    kind = "upcoming" if a.upcoming else "current"
    if a.upcoming and not up:
        sys.exit("施行予定版は無い")
    specs = list(a.articles)
    if not specs:
        rows = c.execute("SELECT * FROM articles WHERE law_id=? AND rev_kind=? AND is_suppl=0 ORDER BY id", (lid, kind)).fetchall()
        if len(rows) > 40:
            sys.exit(f"本則が{len(rows)}条ある。条番号を指定するか law.py toc を使う")
        for x in rows:
            print(f"\n{x['article_title']}{x['caption']}\n{x['text']}")
        return
    for spec in specs:
        if spec.startswith("別表"):
            rows = c.execute("SELECT * FROM articles WHERE law_id=? AND rev_kind=? AND article_title LIKE ? ORDER BY id", (lid, kind, spec + "%")).fetchall()
            num = spec
        else:
            num = parse_article_spec(spec)
            if not num:
                print(f"?? 条番号を解釈できない: {spec}")
                continue
            rows = c.execute("SELECT * FROM articles WHERE law_id=? AND rev_kind=? AND article_num=? ORDER BY is_suppl", (lid, kind, num)).fetchall()
        main = [x for x in rows if not x["is_suppl"]]
        if not main and not (a.suppl and rows):
            print(f"\n✗ {r['title']} {article_title_from_num(num) if num[0].isdigit() else num} は存在しない (本則に該当条なし)")
            continue
        x = (main or rows)[0]
        print(f"\n{x['article_title']}{x['caption']}" + (f"   〔{x['chapter_path']}〕" if x['chapter_path'] else ""))
        text = x["text"]
        if a.para:
            paras = re.split(r"\n(?=[２-９0-9]+　)", text)
            idx = a.para - 1
            text = paras[idx] if 0 <= idx < len(paras) else f"(第{a.para}項は存在しない: 全{len(paras)}項)"
        print(text)
        if not a.upcoming:
            if up:
                ux = c.execute("SELECT text FROM articles WHERE law_id=? AND rev_kind='upcoming' AND article_num=? AND is_suppl=0", (lid, num)).fetchone()
                if ux is None:
                    print(f"\n⚠ 施行予定({up['enforcement_date']}・{up['amendment_law_title']})で削除される可能性")
                elif ux["text"] != x["text"]:
                    print(f"\n⚠ この条は {up['enforcement_date']} 施行予定の改正({up['amendment_law_title']})で変わる。施行予定版:\n{ux['text']}")
            dl = delegates(c, refs, lid, x["article_title"], num)
            if dl and not a.no_delegates:
                print("\n→ 委任先・関連(同梱の施行令/規則で『法" + x["article_title"] + "』を参照):")
                for t, at, cap in dl[:10]:
                    print(f"   {t} {at}{cap}")
    if up and not a.upcoming:
        print(f"\n[注意] この法令には施行予定の改正版あり: {up['enforcement_date']} ({up['amendment_law_title']})  → --upcoming で全文参照")


TOKEN_SPLIT = re.compile(r"[\s　,、]+")


def cmd_search(c, refs, a):
    toks = [t for t in TOKEN_SPLIT.split(a.query) if t]
    long_t = [t for t in toks if len(t) >= 3]
    short_t = [t for t in toks if len(t) < 3]
    ids = None
    if a.law:
        lid = need_law(refs, a.law)
        ids = refs.family(lid) if not a.only_law else [lid]
    cond_law = f" AND a.law_id IN ({','.join('?' * len(ids))})" if ids else ""
    supp = "" if a.suppl else " AND a.is_suppl=0"
    rows, note = [], ""
    # 1) 全語を含む(AND)
    if long_t:
        m = " AND ".join('"' + t.replace('"', '""') + '"' for t in long_t)
        sql = ("SELECT a.*, bm25(articles_fts,6.0,3.0,1.0) AS sc FROM articles_fts f JOIN articles a ON a.id=f.rowid "
               "WHERE articles_fts MATCH ? AND a.rev_kind='current'" + supp + cond_law)
        args = [m] + (ids or [])
        for t in short_t:
            sql += " AND (a.text LIKE ? OR a.caption LIKE ?)"
            args += [f"%{t}%", f"%{t}%"]
        rows = c.execute(sql + " ORDER BY sc LIMIT ?", args + [a.n]).fetchall()
    else:
        sql = "SELECT a.*, 0 AS sc FROM articles a WHERE a.rev_kind='current'" + supp + cond_law
        args = list(ids or [])
        for t in short_t:
            sql += " AND (a.text LIKE ? OR a.caption LIKE ?)"
            args += [f"%{t}%", f"%{t}%"]
        rows = c.execute(sql + " LIMIT ?", args + [a.n]).fetchall()
    # 2) 該当なし → いずれかの語を含む(OR)を、含まれる語数で順位付け
    if not rows and len(toks) > 1:
        note = "(全語を含む条文なし → いずれかの語を含む条文を、含有語数順に表示)"
        cond = " OR ".join(["a.text LIKE ? OR a.caption LIKE ?"] * len(toks))
        args = [x for t in toks for x in (f"%{t}%", f"%{t}%")] + list(ids or [])
        cand = c.execute(f"SELECT a.* FROM articles a WHERE a.rev_kind='current'{supp} AND ({cond}){cond_law}", args).fetchall()
        def score(x):
            return sum((1 if t in x["text"] else 0) + (2 if t in x["caption"] else 0) for t in toks)
        rows = sorted(cand, key=score, reverse=True)[: a.n]
    if not rows:
        print("該当なし (語を言い換える/--law を外す。法文は『撤回等』『解除』のように日常語と違う語を使う)")
        return
    if note:
        print(note)
    for x in rows:
        lt = refs.laws[x["law_id"]]["title"]
        txt = x["text"].replace("\n", " ")
        pos = min([txt.find(t) for t in toks if txt.find(t) >= 0] or [0])
        snip = txt[max(0, pos - 40): pos + 110]
        suppl = f" [附則:{x['suppl_label']}]" if x["is_suppl"] else ""
        print(f"- {lt[:34]} {x['article_title']}{x['caption']}{suppl}\n    …{snip}…")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("toc"); p.add_argument("law")
    p = sub.add_parser("get"); p.add_argument("law"); p.add_argument("articles", nargs="*", help="省略すると本則の全文(40条以内の小さな法令・条番号のない政令/省令向け)")
    p.add_argument("--para", type=int); p.add_argument("--upcoming", action="store_true")
    p.add_argument("--suppl", action="store_true"); p.add_argument("--no-delegates", action="store_true")
    p = sub.add_parser("search"); p.add_argument("query")
    p.add_argument("--law"); p.add_argument("--only-law", action="store_true", help="--law の施行令・規則を含めない")
    p.add_argument("-n", type=int, default=8); p.add_argument("--suppl", action="store_true")
    a = ap.parse_args()
    c = db()
    refs = Refs(c)
    {"list": cmd_list, "toc": cmd_toc, "get": cmd_get, "search": cmd_search}[a.cmd](c, refs, a)


if __name__ == "__main__":
    main()
