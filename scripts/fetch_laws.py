#!/usr/bin/env python3
"""e-Gov 法令API v2 から manifests/laws.json の法令(現行版 + 直近の施行予定版)を取得して corpus/laws に保存する。

  python3 scripts/fetch_laws.py            # 未取得/更新あり分のみ
  python3 scripts/fetch_laws.py --force    # 全件取り直し
  python3 scripts/fetch_laws.py --check    # 取得せず、現行リビジョンが変わっていないかだけ確認 (陳腐化チェック)
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request

from lawlib import EGOV, LAW_META, MANIFEST, RAW_DIR, UA, load_json, save_json


def get(url: str, binary: bool = False):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                data = r.read()
            return data if binary else json.loads(data)
        except Exception as e:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(2 * (i + 1))


def find_by_title(title: str, law_type: str | None = None):
    off, hits = 0, []
    while True:
        q = {"law_title": title, "limit": 100, "offset": off}
        d = get(f"{EGOV}/laws?{urllib.parse.urlencode(q)}")
        for l in d["laws"]:
            ri = l.get("current_revision_info") or l["revision_info"]
            if ri["law_title"] == title or title == (l["revision_info"]["law_title"]):
                hits.append(l)
        nxt = d.get("next_offset")
        if not nxt:
            break
        off = nxt
    return hits


def resolve(entry_title: str, law_id: str | None):
    if law_id:
        d = get(f"{EGOV}/law_revisions/{law_id}")
        return law_id, d
    hits = find_by_title(entry_title)
    if not hits:
        return None, None
    # 現行施行中のものを優先
    hits.sort(key=lambda l: (l["current_revision_info"] or l["revision_info"])["current_revision_status"] != "CurrentEnforced")
    lid = hits[0]["law_info"]["law_id"]
    return lid, get(f"{EGOV}/law_revisions/{lid}")


def build_targets():
    m = load_json(MANIFEST)
    out = []
    for e in m["laws"]:
        out.append({"key": e["key"], "title": e["title"], "law_id": e.get("law_id"), "tier": e["tier"], "main": True})
        for suf in e.get("with", []):
            out.append({"key": f'{e["key"]}:{suf}', "title": e["title"] + suf, "law_id": None, "tier": e["tier"], "main": False})
        for t in e.get("with_titles", []):
            short = t.replace(e["title"], "〜")
            out.append({"key": f'{e["key"]}:{short[:20]}', "title": t, "law_id": None, "tier": e["tier"], "main": False})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", help="key の前方一致で絞る")
    a = ap.parse_args()

    meta = load_json(LAW_META, {"laws": {}})
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    missing, changed = [], []
    for t in build_targets():
        if a.only and not t["key"].startswith(a.only):
            continue
        try:
            law_id, d = resolve(t["title"], t["law_id"])
        except Exception as e:  # noqa: BLE001
            print(f"!! {t['title']}: 解決失敗 {e}", file=sys.stderr)
            missing.append(t["title"])
            continue
        if not law_id:
            if t["main"]:
                print(f"!! 見つからない: {t['title']}")
            missing.append(t["title"])
            continue
        revs = d["revisions"]
        cur = next((r for r in revs if r["current_revision_status"] == "CurrentEnforced"), None)
        ups = sorted([r for r in revs if r["current_revision_status"] == "UnEnforced"], key=lambda r: r["amendment_enforcement_date"] or "9999")
        if not cur:
            print(f"!! 現行版なし(廃止?): {t['title']}")
            missing.append(t["title"])
            continue
        rec = meta["laws"].get(law_id, {})
        entry = {
            "key": t["key"], "tier": t["tier"], "law_id": law_id, "title": cur["law_title"], "abbrev": cur.get("abbrev") or "",
            "law_type": cur.get("law_type"),
            "current": {"revision_id": cur["law_revision_id"], "enforcement_date": cur["amendment_enforcement_date"],
                        "amendment_law_title": cur.get("amendment_law_title")},
            "upcoming": None,
        }
        if ups:
            u = ups[0]
            entry["upcoming"] = {"revision_id": u["law_revision_id"], "enforcement_date": u["amendment_enforcement_date"],
                                 "amendment_law_title": u.get("amendment_law_title")}
        old_cur = (rec.get("current") or {}).get("revision_id")
        if old_cur and old_cur != cur["law_revision_id"]:
            changed.append((cur["law_title"], old_cur, cur["law_revision_id"]))
        if a.check:
            tag = "CHANGED" if old_cur and old_cur != cur["law_revision_id"] else ("new" if not old_cur else "same")
            print(f"[{tag}] {cur['law_title'][:40]} {cur['law_revision_id']}")
            continue

        for kind in ("current", "upcoming"):
            r = entry[kind]
            if not r:
                continue
            path = RAW_DIR / f"{law_id}.{kind}.xml"
            if path.exists() and not a.force and (rec.get(kind) or {}).get("revision_id") == r["revision_id"]:
                r["sha256"] = rec[kind].get("sha256")
                r["fetched_at"] = rec[kind].get("fetched_at")
                continue
            data = get(f"{EGOV}/law_file/xml/{r['revision_id']}", binary=True)
            path.write_bytes(data)
            r["sha256"] = hashlib.sha256(data).hexdigest()
            r["fetched_at"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")
            print(f"  fetched {kind:8s} {entry['title'][:36]:36s} {r['enforcement_date']} {len(data)//1024}KB")
            time.sleep(0.4)
        meta["laws"][law_id] = entry
        save_json(LAW_META, meta)

    if not a.check:
        meta["updated_at"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")
        save_json(LAW_META, meta)
    print(f"\n法令 {len(meta['laws'])} 件 / 見つからない {len(missing)} 件 / 現行リビジョン変更 {len(changed)} 件")
    for m in missing:
        print("  missing:", m)
    for c in changed:
        print("  changed:", c)


if __name__ == "__main__":
    main()
