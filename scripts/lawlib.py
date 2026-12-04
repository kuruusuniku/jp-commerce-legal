"""共通ライブラリ: パス、漢数字、法令XML(標準法令XMLスキーマ)のパース、DB接続。標準ライブラリのみ。"""
from __future__ import annotations

import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "corpus" / "laws" / "raw"
LAW_META = ROOT / "corpus" / "laws" / "meta.json"
CASE_DIR = ROOT / "corpus" / "cases"
CASE_META = CASE_DIR / "meta.json"
DB_PATH = ROOT / "index" / "legal.db"
MANIFEST = ROOT / "manifests" / "laws.json"

EGOV = "https://laws.e-gov.go.jp/api/2"
UA = "legal-ai-prototype/0.1 (research; contact: local)"

# ---------------------------------------------------------------- 漢数字
_DIGIT = {"〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_UNIT = {"十": 10, "百": 100, "千": 1000}
_FULL = str.maketrans("０１２３４５６７８９", "0123456789")


def kanji_to_int(s: str) -> int:
    s = s.translate(_FULL)
    if s.isdigit():
        return int(s)
    if not any(c in _UNIT for c in s):  # 位取り記数 (二〇二〇)
        return int("".join(str(_DIGIT[c]) for c in s))
    total, cur = 0, 0
    for ch in s:
        if ch in _DIGIT:
            cur = _DIGIT[ch]
        elif ch in _UNIT:
            total += (cur or 1) * _UNIT[ch]
            cur = 0
        else:
            raise ValueError(s)
    return total + cur


NUM_RE = r"[0-9０-９〇一二三四五六七八九十百千]+"


def article_num_from_text(main: str, subs: list[str]) -> str:
    """'第十二条の六' → '12_6' (e-Gov XML の Article/@Num と同形式)"""
    parts = [str(kanji_to_int(main))] + [str(kanji_to_int(x)) for x in subs]
    return "_".join(parts)


# ---------------------------------------------------------------- XML → 条文
SKIP_TAGS = {"Rt"}


def _text(el: ET.Element) -> str:
    out: list[str] = []

    def rec(e: ET.Element):
        if e.tag in SKIP_TAGS:
            return
        if e.text:
            out.append(e.text)
        for c in e:
            rec(c)
            if c.tail:
                out.append(c.tail)

    rec(el)
    return "".join(out).strip()


def _sentences(el: ET.Element | None) -> str:
    if el is None:
        return ""
    parts = []
    for ch in el:
        if ch.tag == "Sentence":
            parts.append(_text(ch))
        elif ch.tag == "Column":
            parts.append(_sentences(ch))
        else:
            t = _text(ch)
            if t:
                parts.append(t)
    return "".join(parts) if parts else _text(el)


def _table_text(ts: ET.Element) -> str:
    rows = []
    for tr in ts.iter("TableRow"):
        cells = [_text(c).replace("\n", " ") for c in tr.findall("TableColumn")]
        rows.append(" | ".join(cells))
    return "\n".join(rows)


def _render_item(el: ET.Element, depth: int, lines: list[str]):
    """Item / Subitem1..10 を再帰的に描画"""
    tag = el.tag
    title = el.find(f"{tag}Title")
    sent = el.find(f"{tag}Sentence")
    head = _text(title) if title is not None else ""
    body = _sentences(sent)
    lines.append("  " * depth + (head + "　" if head else "") + body)
    for ch in el:
        if ch.tag.startswith("Subitem"):
            _render_item(ch, depth + 1, lines)
        elif ch.tag == "TableStruct":
            lines.append(_table_text(ch))


def render_article(art: ET.Element) -> dict:
    caption = art.findtext("ArticleCaption") or ""
    title = art.findtext("ArticleTitle") or ""
    lines: list[str] = []
    structure: dict[str, int] = {}
    n_para = 0
    for p in art.findall("Paragraph"):
        n_para += 1
        pnum = p.get("Num") or str(n_para)
        pn = (p.findtext("ParagraphNum") or "").strip()
        ps = _sentences(p.find("ParagraphSentence"))
        lines.append((pn + "　" if pn else "") + ps)
        n_items = 0
        for ch in p:
            if ch.tag == "Item":
                n_items += 1
                _render_item(ch, 1, lines)
            elif ch.tag == "TableStruct":
                lines.append(_table_text(ch))
            elif ch.tag in ("AmendProvision", "Class", "List"):
                lines.append(_text(ch))
        structure[pnum] = n_items
    # 削除条文等 (Paragraph 無し) の場合
    if not n_para:
        t = _text(art)
        if caption:
            t = t.replace(caption, "", 1)
        if title:
            t = t.replace(title, "", 1)
        lines.append(t.strip())
    return {
        "article_num": art.get("Num") or "",
        "article_title": title,
        "caption": caption,
        "text": "\n".join(l for l in lines if l is not None),
        "n_para": n_para,
        "structure": structure,
    }


def _render_loose_paragraph(p: ET.Element) -> dict:
    lines = []
    pn = (p.findtext("ParagraphNum") or "").strip()
    lines.append((pn + "　" if pn else "") + _sentences(p.find("ParagraphSentence")))
    for ch in p:
        if ch.tag == "Item":
            _render_item(ch, 1, lines)
    return {"article_num": "p" + (p.get("Num") or "1"), "article_title": "(条番号なし)", "caption": "",
            "text": "\n".join(lines), "n_para": 1, "structure": {}}


def parse_law_xml(path: Path | str) -> dict:
    root = ET.parse(path).getroot()
    body = root.find("LawBody")
    title_el = body.find("LawTitle")
    info = {
        "title": _text(title_el),
        "abbrev": title_el.get("Abbrev") or "",
        "law_num": root.findtext("LawNum") or "",
        "articles": [],
    }

    def walk(node: ET.Element, trail: list[str], suppl: str):
        for ch in node:
            tag = ch.tag
            if tag in ("Part", "Chapter", "Section", "Subsection", "Division"):
                walk(ch, trail + [ch.findtext(f"{tag}Title") or ""], suppl)
            elif tag == "Article":
                a = render_article(ch)
                a.update(chapter_path=" > ".join(x for x in trail if x), is_suppl=1 if suppl else 0, suppl_label=suppl)
                info["articles"].append(a)
            elif tag == "Paragraph":  # 条番号を持たない本則(政令・省令の一項のみの法令)や附則
                a = _render_loose_paragraph(ch)
                a.update(chapter_path="", is_suppl=1 if suppl else 0, suppl_label=suppl)
                info["articles"].append(a)

    k = 0
    for ch in body:
        if ch.tag == "MainProvision":
            walk(ch, [], "")
        elif ch.tag == "SupplProvision":
            label = ch.findtext("SupplProvisionLabel") or "附則"
            amend = ch.get("AmendLawNum") or ""
            walk(ch, [], f"{label}({amend})" if amend else label)
        elif ch.tag in ("AppdxTable", "AppdxNote"):
            k += 1
            t = ch.findtext(f"{ch.tag}Title") or "別表"
            lines = []
            for sub in ch:
                if sub.tag == "TableStruct":
                    lines.append(_table_text(sub))
                elif sub.tag in ("Item", "Paragraph"):
                    if sub.tag == "Item":
                        _render_item(sub, 0, lines)
                    else:
                        lines.append(_sentences(sub.find("ParagraphSentence")))
                elif sub.tag not in (f"{ch.tag}Title", "RelatedArticleNum"):
                    lines.append(_text(sub))
            info["articles"].append({
                "article_num": f"appdx_{k}", "article_title": t, "caption": ch.findtext("RelatedArticleNum") or "",
                "text": "\n".join(lines), "n_para": 1, "structure": {}, "chapter_path": "別表", "is_suppl": 0, "suppl_label": ""})
    return info


# ---------------------------------------------------------------- DB
SCHEMA = """
CREATE TABLE IF NOT EXISTS laws(
  law_key TEXT, law_id TEXT, revision_id TEXT, rev_kind TEXT, title TEXT, abbrev TEXT, law_num TEXT,
  law_type TEXT, enforcement_date TEXT, amendment_law_title TEXT, tier TEXT, fetched_at TEXT, sha256 TEXT,
  PRIMARY KEY(law_id, rev_kind)
);
CREATE TABLE IF NOT EXISTS articles(
  id INTEGER PRIMARY KEY, law_id TEXT, rev_kind TEXT, article_num TEXT, article_title TEXT, caption TEXT,
  chapter_path TEXT, is_suppl INTEGER, suppl_label TEXT, text TEXT, n_para INTEGER, structure TEXT
);
CREATE INDEX IF NOT EXISTS ix_art ON articles(law_id, rev_kind, article_num);
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(title, caption, text, content='', tokenize='trigram');
CREATE TABLE IF NOT EXISTS cases(
  case_id TEXT PRIMARY KEY, detail_type TEXT, court TEXT, decision_date TEXT, case_no TEXT, case_name TEXT,
  category TEXT, result TEXT, summary TEXT, ref_laws TEXT, source_url TEXT, pdf_url TEXT, n_chars INTEGER,
  topics TEXT, fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS case_chunks(id INTEGER PRIMARY KEY, case_id TEXT, seq INTEGER, text TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS case_chunks_fts USING fts5(text, content='', tokenize='trigram');
"""


def db(create: bool = False) -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    if create:
        c.executescript(SCHEMA)
    return c


def load_json(p: Path, default=None):
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return default


def save_json(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
