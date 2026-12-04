#!/usr/bin/env python3
"""corpus/laws/raw の XML を SQLite(FTS5 trigram) に展開する。法令テーブルのみ再構築(裁判例テーブルは触らない)。"""
from __future__ import annotations

import json
import sys

from lawlib import LAW_META, RAW_DIR, db, load_json, parse_law_xml


def main():
    meta = load_json(LAW_META)
    if not meta:
        sys.exit("corpus/laws/meta.json が無い: 先に fetch_laws.py を実行")
    c = db(create=True)
    c.execute("DELETE FROM laws")
    c.execute("DELETE FROM articles")
    c.execute("INSERT INTO articles_fts(articles_fts) VALUES('delete-all')")
    n_art = 0
    for law_id, e in meta["laws"].items():
        for kind in ("current", "upcoming"):
            r = e.get(kind)
            if not r:
                continue
            p = RAW_DIR / f"{law_id}.{kind}.xml"
            if not p.exists():
                print("skip (no xml):", p.name)
                continue
            info = parse_law_xml(p)
            c.execute(
                "INSERT INTO laws VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (e["key"], law_id, r["revision_id"], kind, info["title"], info["abbrev"], info["law_num"], e.get("law_type"),
                 r["enforcement_date"], r.get("amendment_law_title"), e["tier"], r.get("fetched_at"), r.get("sha256")),
            )
            for a in info["articles"]:
                cur = c.execute(
                    "INSERT INTO articles(law_id,rev_kind,article_num,article_title,caption,chapter_path,is_suppl,suppl_label,text,n_para,structure)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (law_id, kind, a["article_num"], a["article_title"], a["caption"], a["chapter_path"], a["is_suppl"],
                     a["suppl_label"], a["text"], a["n_para"], json.dumps(a["structure"], ensure_ascii=False)),
                )
                c.execute("INSERT INTO articles_fts(rowid,title,caption,text) VALUES(?,?,?,?)",
                          (cur.lastrowid, a["article_title"], a["caption"], a["text"]))
                n_art += 1
    c.commit()
    nl = c.execute("SELECT COUNT(*) FROM laws WHERE rev_kind='current'").fetchone()[0]
    nu = c.execute("SELECT COUNT(*) FROM laws WHERE rev_kind='upcoming'").fetchone()[0]
    print(f"index built: 現行 {nl} 法令 / 施行予定版 {nu} 法令 / 条文行 {n_art}")


if __name__ == "__main__":
    main()
