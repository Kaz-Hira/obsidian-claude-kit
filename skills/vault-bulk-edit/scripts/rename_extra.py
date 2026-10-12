#!/usr/bin/env python3
"""uid 以外の「一目で分からない」ファイル名を直し、リンクを追随させる。

`vault-bulk-edit` の `rename_uid.py` は uid 名(数字だけ)しか扱わない。
こちらはその補完で、以下をやる。

  1. title が空・曖昧なノートの frontmatter `title:` を埋める
     (rename_uid.py は title をファイル名にするので、**先に**走らせる)
  2. 英語 snake_case / 全角アンダースコア / 誤字を含むファイル名をリネームし、
     `[[...]]` を追随させる

    rename_extra.py            # 計画を表示するだけ(既定)
    rename_extra.py --apply    # 実行

安全のために守っていること(rename_uid.py と同じ):
  * 置換するのは `[[stem` の直後が `]` `|` `#` `^` のときだけ。
    これで `[[線形代数]]` を直しても `[[線形代数II_固有値と一次変換_解法まとめ]]` を壊さない。
  * 表示名は `[[stem|表示名]]` の別名形式が保たれるので、本文の見た目は変わらない。
  * リネーム先が既に存在する場合は見送る。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

SKILL = _envpath("CLAUDE_DIR", "~/.claude") / "skills/vault-bulk-edit/scripts"
sys.path.insert(0, str(SKILL))
import fm  # noqa: E402


def _envpath(var: str, default: str) -> Path:
    """環境変数 var があればそれを、無ければ default を使う(~ は展開する)。"""
    return Path(os.environ.get(var) or default).expanduser()


# ---------------------------------------------------------------- 1. title 補完
# rename_uid.py が title をファイル名にするので、これらは先に埋める必要がある。
TITLE_FIXES = {
    # パス: 新しい title           # 理由
    "Study/202604241622.md": "化学 分野マップ",          # 旧 "化学"(範囲が広すぎる)
    "Study/202605123453.md": "GCP デジタルアクセスの壁",  # 旧 "GCP"(見出しは別物)
    "Reference/20260804153724.md": "深度推定とリフォーカスの実装調査",  # 旧: 空
}

# ---------------------------------------------------------------- 2. リネーム表
RENAMES = {
    # --- Study: 英語 snake_case で中身が読めない ---
    "Study/03_catr_02_echor_explanation.md": "Study/cat・echo コマンド 標準IOとトレイト境界.md",
    "Study/05_wcr_explanation.md": "Study/wc コマンド テキスト統計とマルチバイト文字.md",
    "Study/06_uniqr_explanation.md": "Study/uniq コマンド 重複行の排除とパイプライン.md",
    "Study/08_cutr_explanation.md": "Study/cut コマンド 文字列分割とパース処理.md",
    # --- Study: 日付プレフィックス・誤字・全角記号 ---
    "Study/2026.05.08_軌道.md": "Study/混成軌道.md",
    "Study/循環少数・２変数関数の極限.md": "Study/循環小数・2変数関数の極限とグラフ導出.md",   # 少数→小数
    "Study/高階微分方程式_特殊階.md": "Study/高階微分方程式の特殊解.md",                     # 特殊階→特殊解
    "Study/コンピューターアーキテクチャ＿範囲まとめ.md": "Study/コンピュータアーキテクチャ 範囲まとめ.md",
    # --- Study: 科目名だけで「何のノートか」が分からない受け皿 ---
    # frontmatter に subject/exam_date/mastery を持つ「間違いノート」。
    # 科目そのものの解説ノートと紛らわしいので用途を名前に出す。
    "Study/線形代数.md": "Study/線形代数 間違いノート.md",
    "Study/英語.md": "Study/英語 間違いノート.md",
    "Study/システムプログラミング.md": "Study/システムプログラミング 間違いノート.md",
    "Study/山椒魚.md": "Study/山椒魚(井伏鱒二).md",
    # --- Reference: 英語の符牒で中身が読めない ---
    "Reference/Ponytail.md": "Reference/Ponytail 設定とエージェント運用の一般則.md",
    "Reference/AI_team.md": "Reference/AI社員チーム設計(Discord受付).md",
    "Reference/Fable_loop.md": "Reference/Fable 5 自己改善ループ運用.md",
    "Reference/Agentic_OS.md": "Reference/Agentic OS構築ガイド(Fable 5).md",
    "Reference/agents_tools.md": "Reference/マルチエージェント協調ツール比較.md",
    # --- Projects ---
    "Projects/photo_plugin_app_design.md": "Projects/写真編集アプリ設計書(Mac RAW現像).md",
    "Projects/期末対策.md": "Projects/2026前期末対策カンバン.md",  # [[2026期末対策]](予定表)と紛らわしい
}

# あえて触らないもの:
#   Reference/agents_tools_usage.md — グローバル CLAUDE.md が `Reference/agents_tools_usage.md`
#     を正本として名指ししている。リネームすると Vault 外の契約が切れる。
#   Inbox/*-RSS.md — 自動生成物。生成側がパスで管理している。
#   Study/コンピュータアーキテクチャ.md — 科目の解説本体(325行)。名前で用が足りている。


def sync_title(path: Path) -> None:
    """frontmatter の `title:` をファイル名に合わせる。frontmatter が無ければ何もしない。"""
    front, body = fm.split(path.read_text(encoding="utf-8"))
    if front is None:
        return
    stem = path.stem
    if fm.field(front, "title") == stem:
        return
    new_front, n = re.subn(r"^title:.*$", f"title: {stem}", front, count=1, flags=re.M)
    if n == 0:                                # title: 行が無い(カンバン等)なら先頭に足す
        new_front = f"title: {stem}\n" + front.lstrip("\n")
    fm.write(path, new_front, body)


def rewrite_links(root: Path, pairs: list[tuple[str, str]], apply: bool) -> list[str]:
    """`[[旧stem]]` を `[[新stem]]` に。直後が ] | # ^ のときだけ触る。"""
    touched = []
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root)
        if any(x in fm.SKIP_DIRS or x.startswith(".") for x in rel.parts[:-1]):
            continue
        text = original = p.read_text(encoding="utf-8", errors="replace")
        for old, new in pairs:
            old_stem = Path(old).stem
            new_stem = Path(new).stem
            text = re.sub(
                r"(!?\[\[)((?:[^\]\[|#^]*/)?)" + re.escape(old_stem) + r"(?=[\]|#^])",
                lambda m, s=new_stem: m.group(1) + m.group(2) + s, text)
        if text != original:
            touched.append(rel.as_posix())
            if apply:
                p.write_text(text, encoding="utf-8")
    return touched


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.expanduser(os.environ.get("VAULT") or "~/Documents/Obsidian_Vault"))
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    root = Path(a.root)

    # --- 1. title 補完 -------------------------------------------------
    print("=== title 補完 ===")
    for relpath, title in TITLE_FIXES.items():
        path = root / relpath
        if not path.exists():
            print(f"  見送り {relpath}  (存在しない)")
            continue
        front, body = fm.split(path.read_text(encoding="utf-8"))
        if front is None:
            print(f"  見送り {relpath}  (frontmatter なし)")
            continue
        cur = fm.field(front, "title") or ""
        print(f"  {relpath}\n    title: {cur!r} -> {title!r}")
        if a.apply:
            new_front = re.sub(r"^title:.*$", f"title: {title}", front,
                               count=1, flags=re.M)
            if new_front == front:            # title: 行が無い場合は先頭に足す
                new_front = f"title: {title}\n" + front
            fm.write(path, new_front, body)

    # --- 2. リネーム ---------------------------------------------------
    pairs, skipped = [], []
    for old, new in RENAMES.items():
        if not (root / old).exists():
            skipped.append((old, "存在しない"))
        elif (root / new).exists():
            skipped.append((old, f"衝突: {new}"))
        else:
            pairs.append((old, new))

    print(f"\n=== リネーム計画: {len(pairs)} 件 ===")
    for old, new in pairs:
        print(f"  {old}\n    -> {new}")
    if skipped:
        print(f"\n=== 見送り: {len(skipped)} 件 ===")
        for old, why in skipped:
            print(f"  {old}  ({why})")

    touched = rewrite_links(root, pairs, a.apply)
    print(f"\n=== リンク追随: {len(touched)} ファイル ===")
    for t in touched:
        print(f"  {t}")

    if not a.apply:
        print("\n(dry run — 実行するには --apply)")
        return 0

    for old, new in pairs:
        r = subprocess.run(["git", "mv", "--", old, new], cwd=root,
                           capture_output=True, text=True)
        if r.returncode != 0:                 # 未追跡ファイルは git mv が失敗する
            os.rename(root / old, root / new)
        # frontmatter の title を新しいファイル名に合わせる。
        # ここを揃えないと Bases / Dataview の一覧に旧名が出続ける。
        sync_title(root / new)
    print(f"\n適用: {len(pairs)} 件をリネーム")
    print("次にやること: rename_uid.py --apply → verify.py --diff → 索引の全再構築")
    return 0


if __name__ == "__main__":
    sys.exit(main())
