---
description: worktree に溜まった未統合ブランチを、衝突の少ない順に main へ合流させる
allowed-tools: Read, Edit, Glob, Grep, Bash(git:*), Bash(gh:*), Bash(python3 {{CLAUDE_DIR}}/scripts/vault-lint.py:*)
---

未統合のブランチを main に合流させる。引数: **$ARGUMENTS**(ブランチ名を渡すとそれだけ。無ければ全件)

worktree を切って作業したまま合流させないと、ノートは**書かれているのにグラフから見えない**状態で滞留する。2026-08-07 の実測では10本・34コミットが最長9日間放置されていた。このコマンドは「溜まったものを流す」ための定型手順で、**判断が要るところだけ人間に返す**のが役目。

## 0. 前提を確認する(ここで止まることが多い)

```
git status --porcelain | wc -l     # 0 でなければ先に進まない
git log -1 --format='%ad' --date=relative main
```

- **作業ツリーが汚れていたらマージしない。** 未コミットの変更とマージ結果が混ざると、どちらが原因で壊れたか分からなくなる。**勝手にコミットも stash もしない** — 何を1コミットにまとめるかは本人の判断
- **main が直近に動いていたら、別セッションが作業中の可能性を疑う。** 同時に触ると衝突ではなく取りこぼしが起きる

## 1. バックログを測る

```
for b in $(git branch --format='%(refname:short)' | grep -v '^main$'); do
  a=$(git rev-list --count main..$b); [ "$a" != 0 ] && echo "$b +$a"
done
```

各ブランチについて、**実際にマージせずに**衝突を先に見る。

```
git merge-tree --write-tree main <branch> | grep '^CONFLICT' || echo clean
```

## 2. 衝突なしを小さい順に流す

規模の小さいものから入れる。1本ごとにコミットを分け、**まとめて1コミットにしない**(後から二分探索できなくなる)。

```
git merge --no-ff <branch> -m "merge: <ブランチの意図を一文で>"
python3 {{CLAUDE_DIR}}/scripts/vault-lint.py --only critical
```

- lint が重大を出したら**そのマージを戻して**(`git reset --hard ORIG_HEAD` は本人に確認)原因を先に潰す
- 1本入るたびに他のブランチの衝突判定は変わる。**毎回測り直す**

## 3. 衝突ありは中身だけを見る

`.gitattributes` の `merge=fm-updated` により、frontmatter の `updated:` だけの衝突は自動で新しい方に寄る(ドライバ: `~/.claude/scripts/git-merge-fm-updated.py`)。**残るのは中身の衝突だけ**なので、それを人間に見せて判断を仰ぐ。

- 箇条書きの追加同士がぶつかっているだけなら**両採用**が正しいことが多い(MOC・早見表・索引系)
- 同じ節を別々に書き直している場合は、**どちらの構成を採るか**を聞く。勝手に混ぜない

## 4. 後片づけ

マージが済んだら worktree とブランチを畳む。**独自コミットが残っていないことを確認してから**(`git branch -d` は未マージなら失敗する。`-D` は使わない)。

```
git worktree remove .claude/worktrees/<名前>
git branch -d <branch>
```

GitHub 側に DRAFT PR が残っている場合は、push で自動的に閉じるものと、手で閉じる必要があるものがある。`gh pr list --state open` で確認し、**閉じる前に PR のタイトルが中身と合っているか見る**(1本目のコミット名のまま肥大している PR が実在した)。

## 報告のしかた

「何本入れて、何本残したか」を先に言う。残した理由(衝突の中身・判断待ち)を1行ずつ。lint の結果は件数だけでよく、重大が0なら詳細は要らない。
