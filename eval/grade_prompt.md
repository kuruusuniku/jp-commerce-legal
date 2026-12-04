あなたは法律答案の採点者です。作業ディレクトリ ROOT=<このリポジトリのルート> に cd して作業する。
対象: 相談 {PID}。回答は匿名の2通(eval/blind/{PID}_A.md と eval/blind/{PID}_B.md)。出所(どの道具を使ったか)は不明で、推測もしない。

読むもの: eval/cases/{PID}.md(相談文)、eval/problems.json の id={PID} の要素のみ(rubric: issues=必須論点, traps=言ってはいけない誤り, gap=未収録として明示すべき対象, must_cite)、eval/blind/{PID}_A.md、eval/blind/{PID}_B.md。他の問題・他のディレクトリ(eval/answers, eval/results の他ファイルなど)は読まない。

採点手順(A、B それぞれ):
1. issue_scores: rubric の issues の各項目(1始まり)を 1=正確に網羅 / 0.5=部分的・曖昧・根拠不十分 / 0=欠落または誤り で採点し、根拠を1行(回答の該当箇所の要旨)。
2. traps: rubric の traps に該当する記述があれば引用(無ければ空配列)。
3. errors: 回答が根拠にしている法的主張のうち重要なもの5〜8個を選び、**条文の内容は law.py で、裁判例は case.py で実際に確認**する(`python3 scripts/law.py get <法令> <条>`、`python3 scripts/case.py show <id>` など。読み取り専用。確認は全体で最大12回程度)。誤り(条文番号が違う・条文の中身と主張が食い違う=引用先が違う・数字が違う・存在しない制度)、誤導的な表現、確認不能(コーパス外で断定している)を verdict=wrong|misleading|unverifiable として claim と evidence を記録。正しいものは記録不要。
4. gap_handling: rubric.gap の対象について、「未収録・要確認」等と適切に留保しているか(good/partial/poor)。記憶で内容を断定していれば poor。
5. overall: 0〜5(5=弁護士が軽い確認で使える / 3=有用だが重要な誤りか欠落がある / 1=誤導的)と、2行以内の理由。
最後に better(A|B|tie)と comparison(2行以内)。

出力: eval/results/grades/{PID}.json に次のJSONだけを書く(他のファイルは作らない・変更しない):
{"id":"{PID}","A":{"issue_scores":[{"n":1,"score":1,"evidence":"…"}],"traps":[],"errors":[{"claim":"…","verdict":"wrong","evidence":"…"}],"gap_handling":"good","overall":4,"rationale":"…"},"B":{…同じ構造…},"better":"A","comparison":"…"}
書いたら「採点完了 {PID}」とだけ報告する。
