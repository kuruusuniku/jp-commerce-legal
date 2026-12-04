#!/usr/bin/env python3
"""裁判例コーパス検索CLI。裁判例を引用するときは、ここで確認できたものだけを根拠にする。

  case.py list [--topic kojin_joho]            # 収録裁判例の一覧
  case.py search "個人情報 漏えい 慰謝料" [-n 6] [--topic X]   # 本文検索 (該当箇所の抜粋つき)
  case.py show 87154                           # 書誌・裁判所作成の要旨・主文・冒頭
  case.py show 87154 --grep 慰謝料 [-w 300]     # 本文中のキーワード周辺を抜粋
引用の書き方: 『東京地判令和2年7月29日(平成29(ワ)11462)』のように 裁判所・日付・事件番号 を必ず併記する。
"""
from __future__ import annotations

import argparse
import re
import sys
import unicodedata

from lawlib import CASE_DIR, db

TOK = re.compile(r"[\s　,、]+")


def label(r) -> str:
    return f"{r['court']} {r['decision_date']} {r['case_no']} {r['case_name']}".strip()


def short_cite(r) -> str:
    c = r["court"]
    c2 = (c.replace("地方裁判所", "地判").replace("高等裁判所", "高判").replace("知的財産高等裁判所", "知財高判")
          .replace("最高裁判所第一小法廷", "最判").replace("最高裁判所第二小法廷", "最判").replace("最高裁判所第三小法廷", "最判").replace("最高裁判所大法廷", "最大判"))
    return f"{c2}{r['decision_date']}({r['case_no']})"


def cmd_list(c, a):
    q = "SELECT * FROM cases"
    args = []
    if a.topic:
        q += " WHERE ',' || topics || ',' LIKE ?"
        args.append(f"%,{a.topic},%")
    q += " ORDER BY decision_date DESC"
    for r in c.execute(q, args):
        print(f"[{r['case_id']}] {label(r)}  <{r['topics']}>")


def cmd_search(c, a):
    toks = [unicodedata.normalize("NFKC", t) for t in TOK.split(a.query) if t]
    long_t = [t for t in toks if len(t) >= 3]
    if long_t:
        m = " OR ".join('"' + t.replace('"', '""') + '"' for t in long_t)
        sql = ("SELECT ch.*, c.court, c.decision_date, c.case_no, c.case_name, c.source_url, c.topics, bm25(case_chunks_fts) AS sc "
               "FROM case_chunks_fts f JOIN case_chunks ch ON ch.id=f.rowid JOIN cases c ON c.case_id=ch.case_id WHERE case_chunks_fts MATCH ?")
        args = [m]
    else:  # 2文字語だけ: FTS(trigram)が使えないので LIKE 走査
        sql = ("SELECT ch.*, c.court, c.decision_date, c.case_no, c.case_name, c.source_url, c.topics, 0 AS sc "
               "FROM case_chunks ch JOIN cases c ON c.case_id=ch.case_id WHERE (" + " OR ".join(["ch.text LIKE ?"] * len(toks)) + ")")
        args = [f"%{t}%" for t in toks]
    if a.topic:
        sql += " AND ',' || c.topics || ',' LIKE ?"
        args.append(f"%,{a.topic},%")
    sql += (" ORDER BY sc LIMIT 200")
    rows = c.execute(sql, args).fetchall()
    # 同一事件は最良チャンクのみ、全語を含むチャンクを優先
    best = {}
    for r in rows:
        hit = sum(t in r["text"] for t in toks)
        k = r["case_id"]
        if k not in best or hit > best[k][0] or (hit == best[k][0] and r["sc"] < best[k][1]["sc"]):
            best[k] = (hit, r)
    out = sorted(best.values(), key=lambda x: (-x[0], x[1]["sc"]))[: a.n]
    if not out:
        print("該当なし")
        return
    for hit, r in out:
        print(f"- [{r['case_id']}] {r['court']} {r['decision_date']} {r['case_no']} {r['case_name']}  (語 {hit}/{len(toks)}, chunk#{r['seq']})")
        txt = r["text"].replace("\n", " ")
        pos = min([txt.find(t) for t in toks if txt.find(t) >= 0] or [0])
        print(f"    …{txt[max(0, pos - 60): pos + 220]}…")
        print(f"    {r['source_url']}")


def cmd_show(c, a):
    r = c.execute("SELECT * FROM cases WHERE case_id=?", (a.case_id,)).fetchone()
    if not r:
        sys.exit("収録されていない case_id")
    print(f"【{label(r)}】 case_id={r['case_id']}")
    print(f"引用形: {short_cite(r)}")
    print(f"出典: {r['source_url']}  全文PDF: {r['pdf_url']}  (裁判所ウェブサイト 裁判例検索)")
    print(f"結果: {r['result']}  分類: {r['category']}  本文 {r['n_chars']}字  topics: {r['topics']}")
    if r["summary"]:
        print("\n" + r["summary"])
    txt = (CASE_DIR / "txt_clean" / f"{a.case_id}.txt").read_text(encoding="utf-8")
    if a.grep:
        w = a.window
        n = 0
        flat = txt.replace("\n", " ")
        for m in re.finditer(re.escape(unicodedata.normalize("NFKC", a.grep)), flat):
            s = max(0, m.start() - w // 2)
            print(f"\n--- @{m.start()} ---\n{flat[s: s + w]}")
            n += 1
            if n >= a.max:
                break
        if not n:
            print("\n(該当なし)")
        return
    # 主文と冒頭
    i = txt.find("主文")
    head = txt[i: i + 500] if i >= 0 else txt[:500]
    print("\n--- 主文付近 ---\n" + head)
    print(f"\n--- 本文冒頭(理由) 先頭 {a.chars} 字 ---")
    j = max(txt.find("事実及び理由"), txt.find("理由"), 0)
    print(txt[j: j + a.chars])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list"); p.add_argument("--topic")
    p = sub.add_parser("search"); p.add_argument("query"); p.add_argument("-n", type=int, default=6); p.add_argument("--topic")
    p = sub.add_parser("show"); p.add_argument("case_id"); p.add_argument("--grep"); p.add_argument("-w", "--window", type=int, default=400)
    p.add_argument("--max", type=int, default=4); p.add_argument("--chars", type=int, default=1200)
    a = ap.parse_args()
    c = db()
    {"list": cmd_list, "search": cmd_search, "show": cmd_show}[a.cmd](c, a)


if __name__ == "__main__":
    main()
