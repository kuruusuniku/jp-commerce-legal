"""法令名(正式名・略称・旧称)の解決と条番号の正規化。law.py / cite_check.py が使う。"""
from __future__ import annotations

import re
import sqlite3

from lawlib import MANIFEST, NUM_RE, kanji_to_int, load_json


def _kanji_num_str(n: int) -> str:
    digits = "〇一二三四五六七八九"
    if n == 0:
        return "〇"
    out = ""
    for unit, name in ((1000, "千"), (100, "百"), (10, "十")):
        q, n = divmod(n, unit)
        if q:
            out += ("" if q == 1 else digits[q]) + name
    return out + (digits[n] if n else "")


def article_title_from_num(num: str) -> str:
    """'12_6' → '第十二条の六'"""
    parts = num.split("_")
    return "第" + _kanji_num_str(int(parts[0])) + "条" + "".join("の" + _kanji_num_str(int(p)) for p in parts[1:])


def parse_article_spec(s: str) -> str | None:
    """'12の6' '第十二条の六' '12_6' '12-6' '第12条' → '12_6'"""
    s = s.strip().replace("第", "").replace("条", "")
    s = s.replace("-", "の").replace("_", "の")
    m = re.fullmatch(rf"({NUM_RE})((?:の{NUM_RE})*)", s)
    if not m:
        return None
    subs = [x for x in m.group(2).split("の") if x]
    return "_".join([str(kanji_to_int(m.group(1)))] + [str(kanji_to_int(x)) for x in subs])


class Refs:
    def __init__(self, conn: sqlite3.Connection):
        self.c = conn
        self.manifest = {e["key"]: e for e in load_json(MANIFEST)["laws"]}
        self.alias: dict[str, str] = {}  # alias → law_id
        self.laws: dict[str, sqlite3.Row] = {}
        for r in conn.execute("SELECT * FROM laws WHERE rev_kind='current'"):
            self.laws[r["law_id"]] = r
            self._add(r["title"], r["law_id"])
            for ab in (r["abbrev"] or "").split(","):
                if ab.strip():
                    self._add(ab.strip(), r["law_id"])
            key = r["law_key"]
            base, _, suf = key.partition(":")
            ent = self.manifest.get(base)
            if ent:
                for al in (ent.get("title_aliases") or {}).get(r["title"], []):
                    self._add(al, r["law_id"])
                if not suf:
                    for al in ent.get("aliases", []):
                        self._add(al, r["law_id"])
                else:
                    sfx = "施行令" if r["title"].endswith("施行令") else "施行規則" if r["title"].endswith("施行規則") else None
                    if sfx:
                        for al in ent.get("aliases", []):
                            self._add(al + sfx, r["law_id"])
        self._sorted = sorted(self.alias, key=len, reverse=True)

    def _add(self, name: str, law_id: str):
        # 先勝ち (本法を優先するため、後から来た同名は無視)
        self.alias.setdefault(name, law_id)

    def resolve(self, name: str) -> str | None:
        name = name.strip().replace("　", "").replace(" ", "")
        if name in self.alias:
            return self.alias[name]
        cands = [i for a, i in self.alias.items() if name and name in a]
        cands = sorted(set(cands))
        return cands[0] if len(cands) == 1 else None

    def candidates(self, name: str) -> list[str]:
        return sorted({self.laws[i]["title"] for a, i in self.alias.items() if name in a and i in self.laws})

    def family(self, law_id: str) -> list[str]:
        """本法 + 同梱の施行令・施行規則などの law_id"""
        key = self.laws[law_id]["law_key"].split(":")[0]
        return [i for i, r in self.laws.items() if r["law_key"].split(":")[0] == key]
