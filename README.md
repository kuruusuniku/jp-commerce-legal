# legal-ai — 日本法 × Web商売 法律相談AI(プロトタイプ)

法令(e-Gov)と裁判例(裁判所)を外部記憶として引き、条文・判例の実在を機械検証しながら、法的見解・文書ドラフトを作るためのスキル一式。**結論は必ず弁護士が確認すること。**

- 設計(記憶5層・元ネタ・運用ループ・限界): [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 運用テスト結果: [eval/REPORT_r1.md](eval/REPORT_r1.md)
- スキル本体: [skills/jp-commerce-legal/SKILL.md](skills/jp-commerce-legal/SKILL.md)
- ノートの書き方: [docs/NOTE_WRITING_GUIDE.md](docs/NOTE_WRITING_GUIDE.md)

## セットアップ
リポジトリにはコード・スキル・論点ノートだけが入っています。法令・裁判例のデータ(索引DB・裁判例テキスト)は [Releases](https://github.com/kuruusuniku/jp-commerce-legal/releases) の `legal-ai-data-*.tar.gz` にあります。
```
git clone https://github.com/kuruusuniku/jp-commerce-legal.git && cd jp-commerce-legal
gh release download --pattern 'legal-ai-data-*.tar.gz*'   # または Releases から手動でダウンロード
shasum -a 256 -c legal-ai-data-*.tar.gz.sha256
tar xzf legal-ai-data-*.tar.gz                             # index/ と corpus/ が展開される
export LEGAL_AI_HOME="$PWD"
python3 scripts/law.py list                                # 動作確認
```
データを自分で取り直す場合は下の「更新する」を参照。Claude Code などでスキルとして使うときは `skills/jp-commerce-legal/` をスキルのフォルダに置くかリンクし、`LEGAL_AI_HOME` をこのリポジトリに向けてください。

データの出典: 法令は [e-Gov 法令検索](https://laws.e-gov.go.jp/)(法令API v2)、裁判例は [裁判所 裁判例検索](https://www.courts.go.jp/hanrei/)。裁判例PDFの原本は含めていません。収録時点以降の改正は反映されないため、`fetch_laws.py --check` で現行版かを確認してください。

## 使う(標準 python3 のみ)
```
python3 scripts/law.py list                         # 収録法令・施行予定
python3 scripts/law.py get 特商法 12の6 15の3        # 条文(委任先・施行予定の改正も表示)
python3 scripts/case.py search "個人情報 漏えい 慰謝料"
python3 scripts/notes.py find "返品"                 # 日常語→論点ノート
python3 scripts/cite_check.py draft.md               # 引用の実在・引用文の原文照合
```

## 更新する
```
python3 scripts/fetch_laws.py --check               # 法令の現行リビジョンが変わっていないか
python3 scripts/fetch_laws.py && python3 scripts/build_index.py   # 取り直して索引再構築
python3 scripts/notes.py check                      # 改正で陳腐化したノートの検出(STALE)
# 裁判例の追加(要 .venv: python3 -m venv .venv && .venv/bin/pip install pypdf pdfminer.six)
.venv/bin/python scripts/fetch_cases.py --phase search && .venv/bin/python scripts/fetch_cases.py --phase download --limit 300
.venv/bin/python scripts/fetch_cases.py --phase extract && .venv/bin/python scripts/fetch_cases.py --phase select && python3 scripts/ingest_cases.py
```

## 運用テストを再実行する
`eval/problems.json`(問題+rubric)→ 回答 `eval/answers/<round>/` → `eval/make_blind.py` → 採点(`eval/grade_prompt.md`)→ `eval/aggregate.py` / `eval/score.py <round>`
