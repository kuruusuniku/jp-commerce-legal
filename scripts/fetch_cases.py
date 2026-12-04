#!/usr/bin/env python3
"""裁判例の取得パイプライン (裁判所 裁判例検索 → PDF → テキスト → 採点 → 採用)。
   .venv/bin/python scripts/fetch_cases.py            # 全フェーズ (キャッシュ有)
   .venv/bin/python scripts/fetch_cases.py --phase search|download|select
PDF原本は corpus/cases/pdf に無改変で保存 (裁判所サイトの利用条件: 無断改変不可)。テキストは検索用の派生物。"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

import courts
from lawlib import CASE_DIR, CASE_META, ROOT, load_json, save_json

CAND = CASE_DIR / "candidates.json"
MANI = ROOT / "manifests" / "case_queries.json"
ERA = {"令和": 2018, "平成": 1988, "昭和": 1925}


def to_iso(s: str) -> str:
    m = re.search(r"(令和|平成|昭和)(元|\d+)年(\d+)月(\d+)日", s)
    if not m:
        return ""
    y = ERA[m.group(1)] + (1 if m.group(2) == "元" else int(m.group(2)))
    return f"{y:04d}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"


def parse_row(r: dict) -> dict:
    ps = r["ps"]
    p0 = ps[0] if ps else ""
    m = re.match(r"(\S+)\s*(.*)", p0)
    case_no, name = (m.group(1), m.group(2)) if m else ("", p0)
    p1 = ps[1] if len(ps) > 1 else ""
    court = ""
    cm = re.search(r"日\s*(\S+?(?:裁判所|高等裁判所|地方裁判所|支部|小法廷|大法廷)\S*)", p1)
    if cm:
        court = cm.group(1)
    rest = " ".join(ps[2:])
    return {"case_no": case_no, "case_name": name, "decision_date": to_iso(p1), "date_text": re.match(r"(\S+日)", p1).group(1) if re.match(r"(\S+日)", p1) else "",
            "court": court, "row_text": p1, "extra": rest}


def phase_search(mani):
    cand = load_json(CAND, {})
    for q in mani["queries"]:
        key = f'{q["kind"]}|{q["q1"]}|{q["q2"]}'
        done = cand.setdefault("_done", {})
        if key in done:
            continue
        got = 0
        for page in range(mani.get("pages", 2)):
            total, rows = courts.search(q["kind"], q["q1"], q["q2"], offset=30 * page)
            for r in rows:
                c = cand.setdefault(r["case_id"], {"case_id": r["case_id"], "detail": r["detail"], "pdf_id": r["pdf_id"], **parse_row(r), "matches": []})
                m = {"topic": q["topic"], "q1": q["q1"], "q2": q["q2"]}
                if m not in c["matches"]:
                    c["matches"].append(m)
                got += 1
            if len(rows) < 30 or 30 * (page + 1) >= total:
                break
        done[key] = got
        print(f"[search] {key}: {got} 件 (total {total})", flush=True)
        save_json(CAND, cand)
    return cand


def pdf_to_text(path: Path) -> str:
    import logging
    for n in ("pypdf", "pdfminer"):
        logging.getLogger(n).setLevel(logging.CRITICAL)
    try:
        import pypdf
        rd = pypdf.PdfReader(str(path))
        txt = "\n".join((p.extract_text() or "") for p in rd.pages)
        if len(txt.strip()) > 200:
            return txt
    except Exception:  # noqa: BLE001
        pass
    try:
        from pdfminer.high_level import extract_text
        return extract_text(str(path))
    except Exception:  # noqa: BLE001
        return ""


def _extract_one(args):
    pdf, txt = args
    t = pdf_to_text(Path(pdf))
    Path(txt).write_text(t, encoding="utf-8")
    return Path(txt).stem, len(t)


def priority(cand) -> list[str]:
    """精度の高い(ヒット件数の少ない)問い合わせにヒットし、上級審・複数問い合わせにヒットするものを優先"""
    done = cand.get("_done", {})
    pr = {}
    for cid, c in cand.items():
        if cid.startswith("_"):
            continue
        sc = 0.0
        for m in c["matches"]:
            got = done.get(f'{next((q["kind"] for q in load_json(MANI)["queries"] if q["q1"] == m["q1"] and q["q2"] == m["q2"]), "all")}|{m["q1"]}|{m["q2"]}', 60)
            sc += 1.0 / (got + 5)
        if c["detail"] in ("detail2", "detail3"):
            sc += 1.0
        pr[cid] = sc
    return sorted(pr, key=lambda k: -pr[k])


def phase_download(limit: int | None):
    cand = load_json(CAND, {})
    (CASE_DIR / "pdf").mkdir(parents=True, exist_ok=True)
    (CASE_DIR / "txt").mkdir(parents=True, exist_ok=True)
    n = 0
    for cid in priority(cand):
        c = cand[cid]
        pdf = CASE_DIR / "pdf" / f'{c["pdf_id"]}.pdf'
        if pdf.exists() or (CASE_DIR / "txt" / f"{cid}.txt").exists():
            continue
        if limit is not None and n >= limit:
            break
        try:
            data = courts.http_get(courts.pdf_url(c["pdf_id"]), binary=True)
        except Exception as e:  # noqa: BLE001
            print(f"[download] 失敗 {cid}: {e}", flush=True)
            continue
        pdf.write_bytes(data)
        n += 1
        print(f"[download] {cid} {c['court']} {c['date_text']} {c['case_no']} {len(data)//1024}KB", flush=True)


def phase_extract():
    from concurrent.futures import ProcessPoolExecutor
    cand = load_json(CAND, {})
    todo = []
    for cid, c in cand.items():
        if cid.startswith("_"):
            continue
        pdf = CASE_DIR / "pdf" / f'{c["pdf_id"]}.pdf'
        txt = CASE_DIR / "txt" / f"{cid}.txt"
        if pdf.exists() and not txt.exists() and pdf.stat().st_size < 4_000_000:
            todo.append((str(pdf), str(txt)))
    print(f"[extract] {len(todo)} 件を並列抽出", flush=True)
    with ProcessPoolExecutor(max_workers=6) as ex:
        for cid, n in ex.map(_extract_one, todo):
            print(f"[extract] {cid} {n}字", flush=True)


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def phase_select(mani):
    cand = load_json(CAND, {})
    scored: dict[str, list[tuple[int, str]]] = {}
    for cid, c in cand.items():
        if cid.startswith("_"):
            continue
        p = CASE_DIR / "txt" / f"{cid}.txt"
        if not p.exists():
            continue
        t = norm(p.read_text(encoding="utf-8"))
        if len(t) < 300:
            continue
        best: dict[str, int] = {}
        for m in c["matches"]:
            s = t.count(norm(m["q1"])) + (sum(t.count(norm(x)) for x in m["q2"].split()) if m["q2"] else 0)
            anc = mani.get("anchors", {}).get(m["topic"])
            if anc and len(re.findall(anc, t)) < mani.get("min_anchor", 2):
                continue  # 話題の核となる語(法令名など)が本文に十分出てこない=無関係
            best[m["topic"]] = max(best.get(m["topic"], 0), s)
        c["scores"] = best
        c["n_chars"] = len(t)
        for topic, s in best.items():
            scored.setdefault(topic, []).append((s, cid))
    keep: dict[str, set[str]] = {}
    for topic, lst in scored.items():
        lst.sort(reverse=True)
        for rank, (s, cid) in enumerate(lst):
            top_court = cand[cid]["detail"] in ("detail2", "detail3")  # 最高裁・高裁判例集は順位に関わらず採用
            if s >= mani["min_score"] and (rank < mani["keep_per_topic"] or top_court):
                keep.setdefault(cid, set()).add(topic)
    meta = load_json(CASE_META, {"cases": {}})
    meta["cases"] = {k: v for k, v in meta["cases"].items() if k in keep}  # 採用基準を満たさなくなったものは外す
    for cid, topics in keep.items():
        c = cand[cid]
        rec = meta["cases"].get(cid, {})
        if "detail_fields" not in rec:
            try:
                rec["detail_fields"] = courts.detail(cid, c["detail"])
            except Exception as e:  # noqa: BLE001
                print("detail失敗", cid, e)
                rec["detail_fields"] = {}
        d = rec["detail_fields"]
        rec.update({
            "case_id": cid, "detail_type": c["detail"], "pdf_id": c["pdf_id"], "case_no": d.get("事件番号") or c["case_no"],
            "case_name": d.get("事件名") or c["case_name"], "decision_date": to_iso(d.get("裁判年月日", "")) or c["decision_date"],
            "court": (d.get("裁判所名") or c["court"]).strip(), "result": d.get("結果", ""),
            "category": " ".join(x for x in (d.get("権利種別"), d.get("訴訟類型")) if x),
            "summary": "\n".join(f"【{k}】{d[k]}" for k in ("判示事項", "裁判要旨", "参照法条", "要旨") if d.get(k)),
            "ref_laws": d.get("参照法条", ""),
            "source_url": d.get("source_url", ""), "pdf_url": courts.pdf_url(c["pdf_id"]), "n_chars": c.get("n_chars", 0),
            "topics": sorted(topics), "scores": c.get("scores", {}),
            "fetched_at": rec.get("fetched_at") or dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        })
        meta["cases"][cid] = rec
        save_json(CASE_META, meta)
        print(f"[select] {cid} {rec['court']} {rec['decision_date']} {rec['case_no']} {rec['case_name'][:20]} {sorted(topics)}", flush=True)
    save_json(CAND, cand)
    print(f"採用 {len(meta['cases'])} 件 / 候補 {len([k for k in cand if not k.startswith('_')])} 件")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["search", "download", "extract", "select", "all"], default="all")
    ap.add_argument("--limit", type=int, help="downloadの最大件数")
    a = ap.parse_args()
    mani = load_json(MANI)
    if a.phase in ("search", "all"):
        phase_search(mani)
    if a.phase in ("download", "all"):
        phase_download(a.limit)
    if a.phase in ("extract", "all"):
        phase_extract()
    if a.phase in ("select", "all"):
        phase_select(mani)


if __name__ == "__main__":
    main()
