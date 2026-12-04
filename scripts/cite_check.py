#!/usr/bin/env python3
"""回答ドラフトの引用検証 (ハルシネーション検出)。

  cite_check.py draft.md            # ファイル
  cat draft.md | cite_check.py -    # 標準入力
  オプション: --json 機械可読出力 / --strict 警告(⚠)でも終了コード1

検証内容
 1. 条文引用  : 『特商法第12条の6第1項第2号』等を抽出し、収録法令の本則に条・項・号が実在するか
 2. 裁判例引用: 『最高裁令和2年7月21日判決』『令和2(受)1234』等を抽出し、裁判例コーパスに実在するか
                (無い=原典未確認。モデルの記憶による引用の可能性が高い)
 3. 引用文    : 「」内の12字以上が、条文または裁判例の本文に実在するか(捏造・意訳の検出)
終了コード 0=重大な不備なし / 1=存在しない条文・裁判例が引用されている
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata

from lawlib import CASE_DIR, NUM_RE, db, kanji_to_int
from legalref import Refs, article_title_from_num


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


_SMALL = str.maketrans("ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮ", "あいうえおつやゆよわアイウエオツヤユヨワ")


def compact(s: str) -> str:
    return re.sub(r"[\s　、。，．,.・「」『』（）()〔〕\[\]【】]", "", nfkc(s)).translate(_SMALL)


def build_law_regex(refs: Refs):
    names = sorted({nfkc(a) for a in refs.alias}, key=len, reverse=True)
    esc = "|".join(re.escape(n) for n in names)
    return re.compile(rf"(?P<same>同法施行令|同法施行規則|同法|同施行令|同施行規則)|(?P<law>{esc})")


ART = re.compile(
    rf"(?:第(?P<m1>{NUM_RE})|(?<![0-9])(?P<m2>[0-9]+))条(?![件約例文])(?P<subs>(?:の{NUM_RE}(?![年月日週円万%％部類かヶ箇]))*)"
    rf"(?:第(?P<para>{NUM_RE})項)?(?:第(?P<item>{NUM_RE})号)?"
)


def to_num(m) -> str:
    main = m.group("m1") or m.group("m2")
    subs = [x for x in (m.group("subs") or "").split("の") if x]
    return "_".join([str(kanji_to_int(main))] + [str(kanji_to_int(x)) for x in subs])


def _snippet(text: str, para, item, n: int = 46) -> str:
    """引用された項・号の冒頭を返す(主張と条文の中身が合っているかを、書き手が目で確認するため)"""
    from legalref import _kanji_num_str
    lines = text.split("\n")
    # 項の範囲を切り出す(第1項は番号表記なし、第2項以降は『２　』等で始まる行)
    paras, cur = [[]], 0
    for ln in lines:
        mm = re.match(r"([２-９]|[0-9]{1,2}|[０-９]{1,2})　", ln)
        if mm and not ln.startswith(" "):
            paras.append([ln]); cur += 1
        else:
            paras[cur].append(ln)
    pi = (para or 1) - 1
    if pi >= len(paras):
        return ""
    block = paras[pi]
    if item:
        key = "  " + _kanji_num_str(item) + "　"
        for ln in block:
            if ln.startswith(key):
                return f"第{item}号「{ln[len(key):][:n]}…」"
        return ""
    if para:
        return f"第{para}項「{re.sub(r'^[０-９0-9]+　', '', block[0])[:n]}…」"
    return ""


def check_laws(text: str, c, refs: Refs):
    t = nfkc(text)
    lawre = build_law_regex(refs)
    events = []
    for m in lawre.finditer(t):
        events.append((m.start(), "law", m))
    for m in ART.finditer(t):
        events.append((m.start(), "art", m))
    events.sort(key=lambda x: (x[0], 0 if x[1] == "law" else 1))
    alias_n = {nfkc(a): i for a, i in refs.alias.items()}
    cur = None  # law_id
    cur_pos = 0
    last_para_break = 0
    results = []
    covered_until = -1
    for pos, kind, m in events:
        if pos < covered_until:
            continue
        # 段落(空行)をまたいだら現在の法令をリセット
        if "\n\n" in t[last_para_break:pos]:
            cur = None
        last_para_break = pos
        if kind == "law":
            covered_until = m.end()
            if m.group("same"):
                if cur is None:
                    continue
                cur_pos = m.end()
                s = m.group("same")
                if s.endswith("施行令") or s.endswith("施行規則"):
                    suf = "施行令" if s.endswith("施行令") else "施行規則"
                    base = cur
                    fam = [i for i in refs.family(base) if refs.laws[i]["title"].endswith(suf)]
                    cur = fam[0] if fam else cur
                continue
            if re.match(r"(?:等)?の一部を改正|の整備に関する法律|の施行に伴う", t[m.end(): m.end() + 12]):
                continue  # 『民法等の一部を改正する法律』の「民法」は引用元の法令名ではない
            cur = alias_n.get(m.group("law"), cur)
            cur_pos = m.end()
            continue
        # article
        covered_until = m.end()
        num = to_num(m)
        raw = m.group(0)
        left = t[max(0, pos - 30): pos]
        um = re.search(r"([一-龥ァ-ヶー]{2,}(?:法律|法|施行令|施行規則|規則|条例|政令|省令))$", left)
        if um and not (cur is not None and cur_pos == pos):
            results.append({"cite": um.group(1) + raw, "law": None, "status": "unknown_law",
                            "msg": "収録外の法令の条文(原典で未確認)。引用するなら『未収録・要確認』と明示し、条番号を断定しない"})
            cur = None  # 以降の『同法』『第N条』を前の収録法令に誤帰属させない
            continue
        if cur is not None and re.search(r"[。\n]", t[cur_pos:pos]):
            cur = None  # 文や行をまたいだ裸の条番号は、誤った法令に当てないため法令名不明とする
        if cur is None:
            results.append({"cite": raw, "law": None, "status": "unattributed", "msg": "法令名が特定できない(同じ文に法令名がない。『同法』か法令名を書く)"})
            continue
        law = refs.laws[cur]
        row = c.execute("SELECT * FROM articles WHERE law_id=? AND rev_kind='current' AND article_num=? AND is_suppl=0", (cur, num)).fetchone()
        r = {"cite": f"{law['title']}{raw}", "law": law["title"], "law_id": cur, "num": num, "article": article_title_from_num(num),
             "para": kanji_to_int(m.group("para")) if m.group("para") else None, "status": "ok", "msg": ""}
        if row is None:
            # 条が無い→ 附則 / 施行予定版にだけ有るかを案内
            up = c.execute("SELECT 1 FROM articles WHERE law_id=? AND rev_kind='upcoming' AND article_num=? AND is_suppl=0", (cur, num)).fetchone()
            r["status"] = "upcoming_only" if up else "missing"
            r["msg"] = "現行法に無く施行予定版にのみ存在" if up else f"{law['title']} に {article_title_from_num(num)} は存在しない(現行本則)"
        else:
            r["caption"] = row["caption"]
            st = json.loads(row["structure"] or "{}")
            p = m.group("para")
            if p:
                pn = kanji_to_int(p)
                if pn > row["n_para"] and row["n_para"] > 0:
                    r["status"] = "missing"
                    r["msg"] = f"{article_title_from_num(num)}は全{row['n_para']}項。第{pn}項は存在しない"
                elif m.group("item"):
                    inn = kanji_to_int(m.group("item"))
                    n_items = st.get(str(pn), 0)
                    if inn > n_items:
                        r["status"] = "missing"
                        r["msg"] = f"第{pn}項の号は{n_items}個。第{inn}号は存在しない"
            elif m.group("item"):
                inn = kanji_to_int(m.group("item"))
                if row["n_para"] <= 1 and inn > st.get("1", 0):
                    r["status"] = "missing"
                    r["msg"] = f"号は{st.get('1', 0)}個。第{inn}号は存在しない"
        if row is not None and (m.group("para") or m.group("item")) and r["status"] == "ok":
            r["snippet"] = _snippet(row["text"], kanji_to_int(m.group("para")) if m.group("para") else None,
                                    kanji_to_int(m.group("item")) if m.group("item") else None)
        results.append(r)
    return results


COURT_ABBR = [
    (r"最高裁(?:判所)?(?:大法廷|第[一二三]小法廷)?", "最高裁判所"), (r"最[判決]", "最高裁判所"),
    (r"知財高(?:裁|判|決)", "知的財産高等裁判所"), (r"知的財産高等裁判所", "知的財産高等裁判所"),
    (r"(東京|大阪|名古屋|福岡|札幌|仙台|広島|高松)高(?:等裁判所|裁|判|決)", None), (r"(東京|大阪|名古屋|福岡|札幌|仙台|広島|高松|京都|神戸|横浜|さいたま|千葉|[^\s、。]{1,3})地(?:方裁判所|裁|判|決)", None),
]
DATE = re.compile(r"(令和|平成|昭和)(元|\d+)年(\d+)月(\d+)日")
CASENO = re.compile(r"(令和|平成|昭和)(元|\d+)\(([ぁ-んァ-ヶ一-龥]{1,3})\)\s*(\d+)")
ERA = {"令和": 2018, "平成": 1988, "昭和": 1925}


def iso(m) -> str:
    y = ERA[m.group(1)] + (1 if m.group(2) == "元" else int(m.group(2)))
    return f"{y:04d}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"


def check_cases(text: str, c):
    t = nfkc(text)
    res = []
    seen = set()
    for m in DATE.finditer(t):
        ctx = t[max(0, m.start() - 24): m.end() + 40]
        # 裁判例の文脈(裁判所名 or 判決/決定)のみ対象。改正・施行日などは除外
        pre = t[max(0, m.start() - 20): m.start()]
        post = t[m.end(): m.end() + 14]
        court_hit = re.search(r"(最高裁|最判|最決|[^\s、。]{1,3}(?:高裁|地裁|高判|地判|高決|地決|支部)|知財高|高等裁判所|地方裁判所|裁判所)", pre)
        verdict = re.match(r"\s*(?:第[一二三]小法廷|大法廷)?\s*(判決|決定|判)", post)
        if not (court_hit and (verdict or "裁" in pre)):
            continue
        d = iso(m)
        key = (d, court_hit.group(0))
        if key in seen:
            continue
        seen.add(key)
        rows = c.execute("SELECT * FROM cases WHERE decision_date=?", (d,)).fetchall()
        cname = re.sub(r"^[^ぁ-んァ-ヶ一-龥]+", "", court_hit.group(0))  # 『「( などの前置記号を除く
        hit = None
        for r in rows:
            ct = r["court"]
            if ("最" in cname and "最高裁" in ct) or ("知財高" in cname and "知的財産高等" in ct):
                hit = r
            else:
                loc = re.match(r"(東京|大阪|名古屋|福岡|札幌|仙台|広島|高松|京都|神戸|横浜|さいたま|千葉)", cname)
                if loc and loc.group(1) in ct:
                    hit = r
                elif not loc and cname.rstrip("判決裁") and cname[:2] in ct:
                    hit = r
            if hit:
                break
        if hit:
            res.append({"cite": ctx.strip(), "status": "ok", "case_id": hit["case_id"], "msg": f"{hit['court']} {hit['case_no']} {hit['case_name']}"})
        else:
            res.append({"cite": f"{cname}{m.group(0)}", "status": "not_in_corpus",
                        "msg": "裁判例コーパスに無い。原典未確認(記憶由来の可能性)。引用するなら『コーパス未収録・要原典確認』と明示"})
    for m in CASENO.finditer(t):
        no = f"{m.group(1)}{m.group(2)}({m.group(3)}){m.group(4)}"
        r = c.execute("SELECT * FROM cases WHERE case_no=? OR case_no LIKE ?", (no, no + "等%")).fetchone()  # 『…31866等』(併合事件)も一致
        res.append({"cite": no, "status": "ok" if r else "not_in_corpus",
                    "msg": (f"{r['court']} {r['decision_date']}" if r else "事件番号がコーパスに無い")})
    return res


def check_quotes(text: str, c):
    """「…」で括られた12字以上の引用が条文/裁判例の本文に実在するか"""
    qs = [q for q in re.findall(r"「([^「」]{12,})」", nfkc(text))]
    if not qs:
        return []
    corpus = []
    for r in c.execute("SELECT text FROM articles"):
        corpus.append(compact(r[0]))
    big = "\n".join(corpus)
    case_txt = []
    for p in (CASE_DIR / "txt").glob("*.txt"):
        case_txt.append(compact(p.read_text(encoding="utf-8")))
    bigc = "\n".join(case_txt)
    out = []
    for q in qs:
        cq = compact(q)
        if cq in big:
            out.append({"cite": q[:60], "status": "ok", "msg": "条文本文に実在"})
        elif cq in bigc:
            out.append({"cite": q[:60], "status": "ok", "msg": "裁判例本文に実在"})
        else:
            out.append({"cite": q[:60], "status": "quote_not_found", "msg": "条文・裁判例のいずれにも一字一句は存在しない(意訳・捏造の疑い。引用符を外すか原文に直す)"})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--no-quotes", action="store_true")
    a = ap.parse_args()
    text = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8").read()
    c = db()
    refs = Refs(c)
    laws = check_laws(text, c, refs)
    cases = check_cases(text, c)
    quotes = [] if a.no_quotes else check_quotes(text, c)
    if a.json:
        print(json.dumps({"laws": laws, "cases": cases, "quotes": quotes}, ensure_ascii=False, indent=1))
    else:
        icon = {"ok": "✓", "missing": "✗", "unattributed": "?", "unknown_law": "⚠", "upcoming_only": "⚠", "not_in_corpus": "⚠", "quote_not_found": "⚠"}
        def show(title, rows, dedupe=True):
            if not rows:
                return
            print(f"\n## {title}")
            seen = set()
            for r in rows:
                k = (r["cite"], r["status"])
                if dedupe and k in seen:
                    continue
                seen.add(k)
                cap = f"（{r['caption'].strip('（）')}）" if r.get("caption") and r["status"] == "ok" else ""
                sn = f"\n      ↳ {r['snippet']}" if r.get("snippet") else ""
                print(f" {icon[r['status']]} {r['cite']}{cap}  {r['msg']}{sn}")
        show("条文引用", laws)
        show("裁判例引用", cases)
        show("引用文(「」)", quotes)
        n_ok = sum(r["status"] == "ok" for r in laws + cases + quotes)
        n_bad = sum(r["status"] == "missing" for r in laws)
        n_warn = sum(r["status"] not in ("ok", "missing") for r in laws + cases + quotes)
        print(f"\n== 条文 {len(laws)} 件(✗{n_bad}) / 裁判例 {len(cases)} 件 / 引用文 {len(quotes)} 件 | ✓{n_ok} ⚠/?{n_warn} ✗{n_bad}")
    bad = any(r["status"] == "missing" for r in laws)
    warn = any(r["status"] not in ("ok",) for r in laws + cases + quotes)
    sys.exit(1 if bad or (a.strict and warn) else 0)


if __name__ == "__main__":
    main()
