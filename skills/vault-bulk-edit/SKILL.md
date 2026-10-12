---
name: vault-bulk-edit
description: Obsidian Vault の多数のノートを一度に書き換える作業(uid ファイル名の一括リネーム、タグ体系の整理、不要ノートの退避、frontmatter の一括修正、巨大ノートの分割)を、リンク・索引・計測装置を壊さずに行う。ユーザーが「まとめてリネームして」「タグを整理して」「一括で直して」「Vault を掃除して」「uid のファイル名を直して」「ノートを退避して」と言ったとき、また3ファイル以上の frontmatter・リンク・ファイル名を機械的に書き換える必要が生じたときは、明示的に頼まれなくても使うこと。
allowed-tools: Bash, Read, Edit, Write, Glob, Grep
---

# Vault の一括メンテナンス

多数のノートを機械的に書き換える作業の手順。**壊れたことに後から気づく**のがこの作業の
最大のリスクなので、測定で挟んで進める。

対象は「3ファイル以上を同じ規則で書き換える」作業すべて。1〜2ファイルの手作業には使わない。

## 不変条件

一括編集の前後で、これらが**悪化していないこと**を確認する。改善は目的ではない。

| 量 | 許される変化 |
|---|---|
| リンク辺の数 | 減らない(意図して削った分を除く) |
| 新しいリンク切れ | ゼロ |
| 新しい孤立ノート | ゼロ |
| 索引の陳腐化パス | ゼロ |
| frontmatter の `uid` | 不変 |

## 手順

**測る → 計画を見る → 適用する → 差分で検証する → 索引を直す**。
このうち1つでも飛ばすと、静かに壊れたまま進む。

### 1. 測る(編集前に必ず)

```bash
cd /tmp && python3 ~/.claude/skills/vault-bulk-edit/scripts/verify.py --save /tmp/vb.json
```

### 2. 計画を見る(dry run)

書き換えスクリプトは**既定で dry run**にする。`--apply` を明示するまで書かない。
計画の出力を読み、見送られた件数とその理由まで確認する。

### 3. 適用する

### 4. 差分で検証する

```bash
cd /tmp && python3 ~/.claude/skills/vault-bulk-edit/scripts/verify.py --diff /tmp/vb.json
```

退行があれば非ゼロで終了し、新しいリンク切れ・孤立を列挙する。
**`✅ 退行なし` が出るまでコミットしない。**

### 5. 索引を直す

ファイル名・パスを変えたなら再構築する。`references/reindex.md` を読む。

```bash
cd /tmp && uv run --quiet ~/.claude/vault-search/vault_search.py index --full
```

## スクリプト

### `scripts/fm.py` — frontmatter とタグの読み書き

frontmatter を自前でパースしない。**このパーサは3回書き直した結果**で、
素朴な正規表現が必ず壊れる2箇所(`\s*` が改行を食う / YAML 最終行に改行が無い)を
潰してある。詳細は `references/pitfalls.md` の 2・3。

```python
import sys; sys.path.insert(0, "{{CLAUDE_DIR}}/skills/vault-bulk-edit/scripts")
import fm
from pathlib import Path

for rel, path in fm.notes(Path(ROOT)):          # template/ と添付は除外済み
    front, body = fm.split(path.read_text(encoding="utf-8"))
    if front is None:
        continue
    tags = fm.tags(front)                        # リスト形式・1行形式の両方に対応
    title = fm.field(front, "title")             # 空欄でも次のキーを拾わない
    new = [t for t in tags if t != "捨てたいタグ"]
    if new != tags:
        fm.write(path, fm.set_tags(front, new), body)
```

単体で走らせるとタグ集計が出る。整理の前後で語彙の変化を見るのに使う。

```bash
python3 ~/.claude/skills/vault-bulk-edit/scripts/fm.py
```

### `scripts/rename_uid.py` — uid ファイル名を title にする

**この作業は再発する。** ノート生成側がファイル名に uid を使う限り定期的に溜まる。
Obsidian ではファイル名がそのままグラフのノードラベルになるので、放置すると
全体図が数字の羅列になる。

```bash
python3 ~/.claude/skills/vault-bulk-edit/scripts/rename_uid.py            # 計画
python3 ~/.claude/skills/vault-bulk-edit/scripts/rename_uid.py --apply    # 実行
```

置換するのは `[[uid` の直後が `]` `|` `#` `^` のときだけ。これをやらないと
frontmatter の `uid: "20260723144342"` まで壊す。title が空・名前が衝突・
`-RSS` などの自動生成物は自動で見送る。表示名は `[[uid|表示名]]` の別名形式が
保持されるので**見た目は変わらない**。

実行後は必ず索引を全再構築する。

### `scripts/verify.py` — リンクグラフを測る

前後比較のほか、単体でも現況を出す。自前で書き直さない —
誤検知を生む5つの取りこぼし(frontmatter・コードフェンス・`.base`・添付・alias)を
全部対処済みで、日記テンプレの日付リンクも本物のリンク切れと分けて数える。

## よくある作業のレシピ

### タグ体系の整理

1. `fm.py` で語彙を出し、**1回しか使われていないタグ**と名前空間の無いタグを見る
2. 規約(project CLAUDE.md)が定める直交タグ以外のフラットタグは、名前空間へ寄せるか捨てる
3. テンプレート由来の自動付与タグは**テンプレも直す**。直さないと再発する
4. `template/` が索引対象だと Templater 構文がタグになる → `app.json` の
   `userIgnoreFilters` に入れる(`references/pitfalls.md` の 7)

### ノートの退避

削除ではなく `.trash/cleanup-YYYYMMDD/` へ移す。Vault の慣習で、復元可能。

```bash
D=".trash/cleanup-$(date +%Y%m%d)"; mkdir -p "$D"; mv "対象.md" "$D/"
```

退避する前に**被リンクを確認し、実体のあるノートへ付け替える**。
`verify.py --diff` が新しいリンク切れとして検出するので、見落としても止まる。

### 巨大ノートの分割

**大きいことは分割の理由にならない。** 分けるのは「**中身の寿命が混ざっている**」とき。
決定録に実装ログが混ざっている、正本に撤去済みの記述が混ざっている、といった場合に
寿命の違う側を切り出す。単一トピックの取説は大きくても分けない。

切り出したら、元ノートに導線を1行残し、MOC に新ノートを収録する。

### 「重複ノート」の統合

**統合の前に本文レベルで重複率を測る。** 見出しが似ていても本文が違うことが多く、
統合すると片方の見方が失われる。重複率が低ければ、統合せず
**関係を明記した相互リンク**を張る(手順↔理屈、一覧↔詳細、1変数↔2変数など)。
実例は `references/pitfalls.md` の 10。

## 注意

- **計測装置を壊さないか、事前に1度考える。** 一括編集は `file.mtime` を全件書き換える。
  鮮度を測る `.base` や Dataview があるなら、`file.mtime` ではなく frontmatter の
  `updated` を見るように直しておく(`references/pitfalls.md` の 1)
- **設定ファイルを書いたら実画面で確認する。** `graph.json` は新規ビューの既定値でしかなく、
  開いているビューは `workspace.json` 側の状態を持つ。`obsidian eval` で実効値を読む
- **リンク切れを機械的に潰さない。** ブログ記事内の例示リンクなど、意図的なものがある
- **シェル変数は必ずクォートする。** この Vault のファイル名には空白・全角括弧・`！` が入る。
  可能なら Python で完結させる
- 破壊的な git 操作(force push / reset --hard / clean)は実行前に必ず確認を取る

## Additional Resources

### Reference Files

- **`references/pitfalls.md`** — 実際に踏んだ11の失敗と原因。**新しい一括作業の前に読む**
- **`references/reindex.md`** — セマンティック索引の再構築、陳腐化検知、増分と全再構築の使い分け

### Scripts

- **`scripts/fm.py`** — frontmatter / タグの正しいパーサ。単体実行でタグ集計
- **`scripts/rename_uid.py`** — uid ファイル名 → title のリネームとリンク追随
- **`scripts/verify.py`** — リンクグラフの測定と前後比較

### 関連スキル

- `vault-automation` — フック・バックグラウンドジョブ・`vault-*.py` の作成
- `vsearch` — 意味検索。統合先や関連ノートを探すときに使う
- `obsidian-bases` — `.base` の編集。計測装置を直すときに使う
- `moc-audit` — MOC から**直接**リンクされていないノートの検出。`verify.py` の
  `unreachable`(MOC/Home から**推移的に**到達できないノート)とは軸が違う
- `run-obsidian-vault` — 一括編集のあと、実際の画面で描画を確認する
