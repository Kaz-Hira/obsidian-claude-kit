# セマンティック索引の再構築

`/vsearch` が使う索引(sqlite-vec + embeddinggemma)は**パスをキーにしている**。
リネーム・移動・削除を含む一括編集のあとは必ず更新する。忘れると
「存在しないノートが検索に出る」「新しいノートが引けない」状態が静かに続く。

## 実行

`sqlite_vec` は素の `python3` に入っていない。**`uv run` で起動する**。
`python3 vault_search.py` は `ModuleNotFoundError: No module named 'sqlite_vec'` で落ちる。

```bash
# 増分(追加・更新・削除を反映)。通常はこれ
cd /tmp && uv run --quiet ~/.claude/vault-search/vault_search.py index

# 全再構築。リネームを含む一括編集のあとはこちら
cd /tmp && uv run --quiet ~/.claude/vault-search/vault_search.py index --full
```

`cd /tmp` から実行するのは、ワークスペースを汚さないための Vault 共通のルール。

数分かかることがあるので、**バックグラウンドで走らせて他の作業を進める**。

## 陳腐化の検知

索引に残っているパスが実在するかを照合する。**編集後は必ず 0 件になっているべき**。

```bash
python3 - <<'PY'
import sqlite3, os
DB = os.path.expanduser("~/dotfiles/.claude/vault-search/vault.db")
ROOT = "{{VAULT}}"
db = sqlite3.connect(DB)
files = db.execute("SELECT count(*) FROM files").fetchone()[0]
chunks = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
stale = [p for (p,) in db.execute("SELECT path FROM files")
         if not os.path.exists(os.path.join(ROOT, p))]
print(f"索引 {files} ファイル / {chunks} チャンク / 陳腐化 {len(stale)} 件")
for p in stale[:10]:
    print("   ", p)
PY
```

## 増分と全再構築の使い分け

| 状況 | どちら |
|---|---|
| ノートを数枚編集した | 増分 |
| ノートを新規作成・削除した | 増分(削除も `removed:` で反映される) |
| **リネームした** | **全再構築** |
| ファイルを `.trash/` へ移した | 増分でよいが、直後に陳腐化検知で確認する |
| `ai: false` を付け外しした | 増分 |

リネームで全再構築を勧めるのは、増分だと旧パスの行が残る場合があるため。
迷ったら `--full` にする。コストは数分の再埋め込みだけで、壊れるものはない。

## 索引の対象

`vault_search.py` の定義:

- 除外ディレクトリ: `.trash` `.obsidian` `.grok` `.claude` `template` `attachments`
- `ai: false` の frontmatter を持つノートは索引しない

つまり **Study / Memo / daily / Inbox を含む Vault 全体**が対象になる。
「常時知識」の枠(`Reference` + `System` + `Blog`)より広い。
[[AIコンテキスト]] が本文を②層(必要時に `/vsearch` で引く)に置けるのはこのため。

`ai: false` は lint・status・suggest-links・セマンティック検索の**4つが読む荷重フラグ**。
飾りではないので、外すと索引にも入る。

## 検索

```bash
cd /tmp && uv run --quiet ~/.claude/vault-search/vault_search.py search "探したい意味" -k 8
```

単元名ではなく「解き方の言葉」でも当たる。詳細は `vsearch` スキル。
