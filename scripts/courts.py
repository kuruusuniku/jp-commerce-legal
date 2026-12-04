"""裁判所 裁判例検索(https://www.courts.go.jp/hanrei/)の検索結果/詳細ページのパーサ。標準ライブラリのみ。
サイトへの負荷を避けるため、必ず sleep を挟み、取得済みはキャッシュする。"""
from __future__ import annotations

import html
import re
import time
import urllib.parse
import urllib.request

from lawlib import UA

BASE = "https://www.courts.go.jp"
# 検索画面ごとの courtCaseType (サイトのリンクから確認)
SEARCH = {
    "all": ("search1", None),       # 統合検索
    "supreme": ("search2", "1"),    # 最高裁判所判例集
    "high": ("search3", "2"),       # 高等裁判所判例集
    "lower": ("search4", "3"),      # 下級裁判所裁判例速報
    "ip": ("search7", "6 7"),       # 知的財産裁判例集
}
_last = [0.0]


def http_get(url: str, binary: bool = False, delay: float = 1.2):
    wait = delay - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                data = r.read()
            _last[0] = time.time()
            return data if binary else data.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(3 * (i + 1))


def strip(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def search(kind: str, q1: str, q2: str = "", offset: int = 0) -> tuple[int, list[dict]]:
    page, cct = SEARCH[kind]
    params = {"query1": q1}
    if q2:
        params["query2"] = q2
    if cct:
        params["courtCaseType"] = cct
    if offset:
        params["offset"] = str(offset)
    url = f"{BASE}/hanrei/{page}/index.html?{urllib.parse.urlencode(params)}"
    h = http_get(url)
    total = 0
    m = re.search(r"(\d[\d,]*)件中", h)
    if m:
        total = int(m.group(1).replace(",", ""))
    rows = []
    for tr in re.findall(r"<tr>\s*<th[^>]*>(.*?)</tr>", h, re.S):
        a = re.search(r'href="[^"]*?/(\d+)/(detail\d)/index\.html"', tr)
        if not a:
            continue
        ps = [strip(p) for p in re.findall(r"<p>(.*?)</p>", tr, re.S)]
        pdf = re.search(r'href="[^"]*hanrei-pdf-(\d+)\.pdf"', tr)
        rows.append({"case_id": a.group(1), "detail": a.group(2), "ps": [p for p in ps if p],
                     "pdf_id": pdf.group(1) if pdf else a.group(1), "list_url": url})
    return total, rows


def detail(case_id: str, detail_type: str) -> dict:
    url = f"{BASE}/hanrei/{case_id}/{detail_type}/index.html"
    h = http_get(url)
    d = {"source_url": url}
    for dt_, dd in re.findall(r"<dl>\s*<dt>(.*?)</dt>\s*<dd>(.*?)</dd>\s*</dl>", h, re.S):
        k = strip(dt_)
        if k == "全文" or k.startswith("全文"):
            continue
        d[k] = strip(dd)
    return d


def pdf_url(pdf_id: str) -> str:
    return f"{BASE}/assets/hanrei/hanrei-pdf-{pdf_id}.pdf"
