#!/usr/bin/env python3
"""採用した裁判例(corpus/cases/meta.json + txt)を SQLite(FTS5 trigram)に取り込む。"""
from __future__ import annotations

import re
import unicodedata

from lawlib import CASE_DIR, CASE_META, db, load_json

HEAD = re.compile(r"^\s*(第\s*\d+|\d+\s|[（(]\d+[）)]|[ア-ン]\s|主\s*文|理\s*由|事実及び理由|事実及び争点|判\s*決|決\s*定)")
PAGENO = re.compile(r"^\s*[-－ー―]\s*\d+\s*[-－ー―]\s*$")


def clean(raw: str) -> str:
    t = unicodedata.normalize("NFKC", raw)
    t = re.sub(r"(?<=[\u3000-\u9fff\uff00-\uffef])[ \t]+(?=[\u3000-\u9fff\uff00-\uffef])", "", t)  # OCR由来の文字間空白を除去
    out, buf = [], ""
    for line in t.splitlines():
        if PAGENO.match(line) or not line.strip():
            continue
        if HEAD.match(line) and buf:
            out.append(buf)
            buf = ""
        buf += line.strip()
    if buf:
        out.append(buf)
    return "\n".join(out)


def chunks(text: str, size: int = 700):
    cur = ""
    for para in text.split("\n"):
        sents = re.split(r"(?<=。)", para)
        for s in sents:
            if len(cur) + len(s) > size and cur:
                yield cur
                cur = ""
            cur += s
        if len(cur) > size * 0.6:
            yield cur
            cur = ""
        else:
            cur += "\n" if cur else ""
    if cur.strip():
        yield cur


def main():
    meta = load_json(CASE_META, {"cases": {}})
    c = db(create=True)
    c.execute("DELETE FROM cases")
    c.execute("DELETE FROM case_chunks")
    c.execute("INSERT INTO case_chunks_fts(case_chunks_fts) VALUES('delete-all')")
    n_ch = 0
    for cid, r in meta["cases"].items():
        p = CASE_DIR / "txt" / f"{cid}.txt"
        if not p.exists():
            continue
        text = clean(p.read_text(encoding="utf-8"))
        c.execute("INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, r["detail_type"], r["court"], r["decision_date"], r["case_no"], r["case_name"], r.get("category", ""),
                   r.get("result", ""), r.get("summary", ""), r.get("ref_laws", ""), r.get("source_url", ""), r.get("pdf_url", ""),
                   len(text), ",".join(r.get("topics", [])), r.get("fetched_at", "")))
        for i, ch in enumerate(chunks(text)):
            cur = c.execute("INSERT INTO case_chunks(case_id,seq,text) VALUES(?,?,?)", (cid, i, ch))
            c.execute("INSERT INTO case_chunks_fts(rowid,text) VALUES(?,?)", (cur.lastrowid, ch))
            n_ch += 1
        (CASE_DIR / "txt_clean").mkdir(exist_ok=True)
        (CASE_DIR / "txt_clean" / f"{cid}.txt").write_text(text, encoding="utf-8")
    c.commit()
    print(f"cases ingested: {c.execute('SELECT COUNT(*) FROM cases').fetchone()[0]} 件 / chunks {n_ch}")


if __name__ == "__main__":
    main()
