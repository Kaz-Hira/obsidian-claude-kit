# 変更履歴

形式は [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/) に従い、
バージョンは [Semantic Versioning](https://semver.org/lang/ja/) に従います。

## [Unreleased]

## [0.2.0] - 2026-10-15

v0.1.0 以降に稼働環境へ足したものを同期した。軸は「作ったノートを使い、古びたら直し、要らなければ捨てる」側の強化。

### 追加

- **ライフサイクルのコマンド** — `/refresh`(使われているのに古いノートを更新)、
  `/retire`(誰にも使われず古いノートを統合・昇格・恒久化・破棄に振る)、
  `/drill`(期限切れの Anki カードをターミナルで出題)。候補は `vault-lifecycle.py`、
  Anki の学習実績は `vault-study-status.py`(読み取り専用)が出す
- **`/botsu`** — 捨てた試作・設計案を、ボツ図鑑に1件300字で残す
- **`/integrate`** — worktree に溜まった未統合ブランチを、衝突の少ない順に main へ合流させる
- **`git-merge-fm-updated.py`** — 両側とも frontmatter の `updated:` 行だけの衝突を、
  新しい方を採って解く git マージドライバ。中身のある衝突は人間に返す
- **日記の自動リンク** — Stop 時に `vault-daily-links.py` が、その日の作業とノートへの
  リンクを日記に書く(日記が無い日は作らない)
- **`vault-bulk-edit` スキル** — uid ファイル名の一括リネーム・タグ整理・巨大ノートの分割を、
  リンクと索引を壊さずに行う
- **`obsidian-blog` の推敲手順** — AI っぽさの点検(`ai-tells.md`)、読者役レビュー
  (`reader-review.md`)、本人の声との照合(`voice-check.md`)。声の基準 `voice.md` は雛形のみ同梱
- **`/revise`** — `/research` のノートに `revision` / `versions` と改訂履歴の表を持たせ、
  ツールやモデルの版が変わったら表を作り直して改訂する
- **Zenn 公開ワークフロー** — `vault-zenn-sync.py`。Vault の `Blog/` を正本に Zenn の記事を書き出す

### 変更

- **ダッシュボード** — 未統合ブランチは「3本以上、または最古が14日以上」で、最古の日数と
  worktree 本数を添えて出す。失敗記録を残さずに止まったジョブ(成功が途絶えたもの)も出す。
  Vault を開かなかった日は数えないので、留守のあとに誤って鳴らない
- **moc-audit** — 対象を Reference/System/Study から Blog/Projects/Memo にも広げた。
  ハブは MOC・Home・ブログ管理カンバン・タグで集める `.base`
- **週次ダイジェスト** — 振り返りを GTD の5項目から消費の3項目に絞った(6週で記入0/30だったため)
- **fact-checker** — 同じ元ネタの記事は何本あっても裏付け1件と数え、証明できないことを1行添える。
  **code-reviewer** — 依頼と関係ない「ついでの修正」や先回りの共通化を指摘する
- **hot.md の注入** — frontmatter と運用ルールの前置きを省き、本文だけを渡す
- `/dispatch` `/research` から Gemini CLI(agy)を外し、幅出しは WebSearch と Google AI Mode に寄せた

### 修正

- **サーキットブレーカが開いたまま戻らない。** 連続失敗で止めたジョブは成功しない限り閉じないのに、
  開いている間は一度も走らないため、一時的なエラー3回で hot-auto が38日間止まっていた。
  最後の失敗から6時間経ったら1回だけ試す半開状態を足した
- 週次ダイジェストで、日本語ファイル名のノートが git のパスクォートで丸ごと落ちていた
  (`core.quotepath=false` を指定)。常設バッファの Inbox ノートを滞留と誤検出していた
- Zenn が異体字セレクタ付きの絵文字を黙って弾くので、同期時の検査で止める
- 同期スクリプト: `Path()` で包まれていない文字列リテラルの個人パスも置き換える

## [0.1.0] - 2026-08-01

最初の公開。稼働中の Obsidian Vault 運用環境から切り出したもの。

### 追加

- **スラッシュコマンド 11** — `/save` `/triage` `/lint` `/weekly-review` `/vsearch`
  `/suggest-links` `/research` `/hot` `/daily` `/anki` `/dispatch`
- **フック 9** — SessionStart でのホットキャッシュ注入・ダッシュボード通知・RSS 収集・
  週次ノート生成、PostToolUse での lint とリンク提案、PreToolUse でのフォルダガードと
  破壊的 git 操作の阻止、Stop でのキャッシュ更新促し
- **スキル 8** — `defuddle` `obsidian-blog` `voice` `moc-audit` `vault-automation`
  `obsidian-bases` `obsidian-cli` `diagnosing-bugs`
- **サブエージェント 5** — `note-synthesizer` `vault-structure-reviewer` `fact-checker`
  `code-reviewer` `security-reviewer`
- **スクリプト 11** — lint / MOC 監査 / セマンティック検索インデックス / RSS 要約 /
  週次ダイジェスト / Anki 生成 / 自動タグ付け ほか
- `install.sh` — 既存ファイルを退避してから配置し、`settings.json` は既存キーを
  残したままマージする。`--dry-run` で事前確認できる
- `tools/sync-from-source.py` — 稼働環境からの同期。個人パスの置換漏れが1件でもあれば
  異常終了する
- `docs/vault-conventions.md` — Vault 側に置く `CLAUDE.md` の雛形と、その設計理由

### 設計上の判断

- **成功したときだけスタンプを進める。** 以前は `touch $STAMP` を実行前に行っていたため、
  ジョブが失敗してもガード窓が閉じて再試行されず、RSS 収集が3日間サイレントで
  落ちていた。`vault_bg_run` はロック・成功時刻・失敗記録を3ファイルに分け、
  連続失敗はサーキットブレーカで止めてダッシュボードに出す
- **Vault の外では黙る。** 全フックが `vault_scope_check` を通り、cwd が Vault 配下で
  なければ即 exit 0 する(symlink 経由でも実パスで判定)
- **通知は最大3行。** 無条件に出すと警報疲れを起こし、本当に見るべき1行が埋もれる

### 修正

- Vault の走査対象から `.claude` を除外。Claude Code の worktree
  (`.claude/worktrees/`)には Vault の複製が丸ごと入るため、lint は同じノートを
  二重に指摘し、埋め込み索引は同じ本文を二重にベクトル化していた
  (`vault-lint` / `vault-moc-audit` / `vault-suggest-links` / `vault-autotag` /
  `vault_search` の5つに同じ欠陥があった)

[Unreleased]: https://github.com/Kaz-Hira/obsidian-claude-kit/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Kaz-Hira/obsidian-claude-kit/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Kaz-Hira/obsidian-claude-kit/releases/tag/v0.1.0
