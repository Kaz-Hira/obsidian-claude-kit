---
description: 調べてまとめたノートを、対象の版の変化に合わせて再調査・表の作り直し・改訂履歴つきで改訂する
argument-hint: "[ノート名 | --due]"
allowed-tools: WebSearch, WebFetch, Read, Edit, Glob, Grep, Bash(git -C {{VAULT}}:*), Bash(gh api:*), Bash(gh release:*), Bash(brew info:*), Bash(curl:*), Bash(date:*), Bash(grep:*), Bash(uv run:*)
---

`/research` やクリップで**外部の情報を集めてまとめたノート**を、今の事実に合わせて改訂する。
対象(ツール・モデル・規約・制度)の版が変わったら表を作り直し、何が変わったかを
ノートの中の**改訂履歴**と git の両方に残す。

`/refresh` との違い: `/refresh` は手元で実測できる主張(自作システム・インストール済みツール)を直す。
`/revise` は **Web にしか正解がない主張**を直し、版と履歴を管理する。

引数: **$ARGUMENTS**
- ノート名 → そのノートを改訂する
- `--due` または空 → 候補を出す(手順0)

## 版管理の約束(frontmatter と改訂履歴)

```yaml
researched: 2026-10-14        # 最後に Web で調べ直した日(初回調査日は created が持つ)
revision: 2                   # 改訂番号。/research の初版が 1
versions:                     # このノートが依拠している版。「名前 版」の文字列で書く
  - Ollama 0.19.0
  - Qwen3.5
  - GC2026 応募要項 2026-09-01版
reviewed: 2026-10-14          # /refresh と共通。中身を確認した日(vault-lifecycle.py が見る)
```

- `versions` は**版が上がると中身が変わりうるもの**だけ。版のない話題(制度の一般論など)は省略してよい
- 本文の末尾(出典の後)に `## 改訂履歴` を置く。**新しい版を上に**:

```markdown
## 改訂履歴

| rev | 日付 | 版 | 変わったこと | 前の版 |
|---|---|---|---|---|
| 2 | 2026-10-14 | Ollama 0.19.0 → 0.21.2 | decode の表を作り直し(MLX 130→142 tok/s)。旧 llama.cpp バックエンドの行を削除 | `a1b2c3d` |
| 1 | 2026-08-08 | Ollama 0.19.0 | 初版 | — |
```

- 「前の版」は**改訂直前にそのノートを最後に触ったコミット**。古い表は本文に残さず、
  `git -C ~/Documents/Obsidian_Vault show <hash>:"<パス>"` で取り出す
  (同じ数値を2か所に持たない規約のため。履歴の行には変化の要約と主要な数値だけ書く)

## 手順

0. **候補出し(引数が空 / `--due`)**: `researched:` か `versions:` を持つノートを集め、
   `researched` の古い順に5件、`versions` を添えて出す。どれを改訂するか本人に選んでもらう。
   ```
   grep -rlE '^(researched|versions):' --include='*.md' ~/Documents/Obsidian_Vault/{Reference,Inbox,Projects,Study,System}
   ```
1. **前提を確認する。** 対象ノートを読み、未コミットの変更がないか見る:
   `git -C ~/Documents/Obsidian_Vault status --porcelain -- "<パス>"`。
   変更があれば**止めて本人に聞く**(前の版のハッシュが嘘になる)。なければ
   `git -C ~/Documents/Obsidian_Vault log -1 --format=%h -- "<パス>"` を「前の版」として控える
2. **版を安く確かめる(再調査より先)。** `versions` の各項目の最新版を、軽い手段から引く:

   | 対象 | 手段 |
   |---|---|
   | GitHub のソフト | `gh api repos/<owner>/<repo>/releases/latest --jq '.tag_name + " " + .published_at'` |
   | Homebrew | `brew info --json=v2 <name>` の `versions.stable` |
   | PyPI / npm | `curl -s https://pypi.org/pypi/<pkg>/json` の `info.version` / `curl -s https://registry.npmjs.org/<pkg>/latest` |
   | モデル・規約・制度 | 出典欄の公式ページを `WebFetch`(版・改定日・更新日を読む) |

   `versions` がまだ無いノート(初回の改訂)は、本文から依拠している版を拾って作る。
   **全部同じ版で、出典も変わっていなければ**手順3〜5を飛ばし、`reviewed` と `researched` だけ今日にして
   改訂履歴に行は足さない(報告で「版の変化なし」と書く)
3. **変わったところだけ再調査する。** 版が上がった対象について、リリースノート・changelog・改定箇所を
   `WebFetch` で一次資料から読む。加えて `WebSearch` で「<対象> <新しい版> 変更点」を1〜2本。
   ノートの主張を1つずつ **不変 / 更新 / 廃止 / 新規** に振り分ける。
   裏取りの規律は `/research` と同じ(URL の実在と、その URL がその主張を支えているかは別)
4. **表を作り直す。** 古い表に列や注記を継ぎ足すのでなく、**今の版の表として丸ごと書き直す**。
   - 版で軸そのものが変わった(項目の新設・廃止)なら列や行の構成から変えてよい
   - 表の外の文章(要点・詳細・この環境への適用)にある**古い数値を grep で洗って揃える**。
     要点の結論が変わったら書き換える——表だけ新しく要点が古いのが一番害が大きい
   - 同じ数値を引用している他のノートがあれば `grep -rn '<古い数値>' ~/Documents/Obsidian_Vault` で探し、
     直すかリンクに置き換える案を出す(他ノートの書き換えは承認を取る)
   - 出典欄に新しく使った資料を足し、取り下げた資料は消す
5. **版を記録する。** frontmatter の `revision` を+1(無ければ、初版を1として2)、`versions` を新しい版に、
   `researched` と `reviewed` を今日に。`## 改訂履歴` に行を足す(無ければ作り、初版の行も補う)。
   1 改訂で変えた主張が多いときは「変わったこと」を3点までに絞り、細部は git の差分に任せる
6. **コミットする(main に載せるまでが完了)。** そのノートだけをステージする:
   ```
   git -C ~/Documents/Obsidian_Vault add -- "<パス>"
   git -C ~/Documents/Obsidian_Vault commit -m "docs(<フォルダ>): <タイトル>を<新しい版>に合わせて改訂する(rev N)"
   ```
   他ノートを直したならそれも同じコミットに入れる。本人が別に作業中のファイルは巻き込まない

## 報告のしかた

ノートごとに:

- **版**: 旧 → 新(変化なしならそう書く)
- **変わった主張**: 更新・廃止・新規を合わせて3行まで
- **作り直した表**: どの表か、構成を変えたか
- **前の版の取り出し方**: `git show <hash>:"<パス>"` の1行
- 再調査で裏取りできず保留した主張があれば、保留と明記する(その主張は書き換えない)
