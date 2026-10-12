#!/usr/bin/env python3
"""uid 名のノートを title にリネームし、リンクを追随させる。

    rename_uid.py                 # 計画を表示するだけ(既定)
    rename_uid.py --apply         # 実行

**この作業は再発する。** ノート生成側(`/research` 等)がファイル名に uid を使う限り
定期的に溜まる。Obsidian ではファイル名がそのままグラフのノードラベルになるので、
`20260723144342` のままだと全体図を開いても何のノードか読めない。

安全のために守っていること:

  * 置換するのは `[[uid` の直後が `]` `|` `#` `^` のときだけ。
    これをやらないと frontmatter の `uid: "20260723144342"` まで壊す。
  * title が空、または既存ノートと衝突する場合はリネームしない。
  * `-RSS` などの自動生成物は触らない(生成側がパスで管理している)。
  * 表示名は `[[uid|表示名]]` の別名形式が保持されるので、**見た目は変わらない**。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fm  # noqa: E402

UID_NAME = re.compile(r"^[0-9]{8,14}$")
MACHINE = re.compile(r"-RSS$")          # 自動生成物。生成側がパスで管理している
FORBIDDEN = re.compile(r'[\\/:*?"<>|\[\]#^]')


def sanitize(title: str, limit: int = 80) -> str:
    """ファイル名に使えない文字を落とす。`/` は `・` に置き換える(消すと語が繋がる)。"""
    t = FORBIDDEN.sub("・", title).strip().rstrip(".")
    return re.sub(r"\s+", " ", t)[:limit]


def build_plan(root: Path) -> tuple[dict, list]:
    existing = {p.stem for p in root.rglob("*.md")
                if not any(x.startswith(".") for x in p.relative_to(root).parts)}
    plan, skipped = {}, []
    for rel, path in fm.notes(root):
        stem = path.stem
        if not UID_NAME.match(stem) or MACHINE.search(stem):
            continue
        front, _ = fm.split(path.read_text(encoding="utf-8", errors="replace"))
        title = sanitize(fm.field(front, "title")) if front else ""
        if not title:
            skipped.append((rel, "title が空"))
            continue
        if title in existing:
            skipped.append((rel, f"衝突: {title}"))
            continue
        existing.add(title)
        plan[stem] = (rel.as_posix(), f"{rel.parent.as_posix()}/{title}.md".lstrip("./"))
    return plan, skipped


def rewrite_links(root: Path, plan: dict, apply: bool) -> list:
    touched = []
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root)
        if any(x in fm.SKIP_DIRS or x.startswith(".") for x in rel.parts[:-1]):
            continue
        text = original = p.read_text(encoding="utf-8", errors="replace")
        for uid, (_, new) in plan.items():
            stem = new.rsplit("/", 1)[-1][:-3]
            # [[uid]] [[uid|x]] [[uid#x]] [[uid^x]] ![[...]] パス付き のみ。
            # 直後が ] | # ^ でないものは触らない(frontmatter の uid: を守る)
            text = re.sub(
                r"(!?\[\[)((?:[^\]\[|#^]*/)?)" + re.escape(uid) + r"(?=[\]|#^])",
                lambda m, s=stem: m.group(1) + m.group(2) + s, text)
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

    plan, skipped = build_plan(root)
    print(f"=== リネーム計画: {len(plan)} 件 ===")
    for uid, (old, new) in plan.items():
        print(f"  {old}\n    -> {new}")
    if skipped:
        print(f"\n=== 見送り: {len(skipped)} 件 ===")
        for rel, why in skipped:
            print(f"  {rel}  ({why})")
    if not plan:
        return 0

    touched = rewrite_links(root, plan, a.apply)
    print(f"\n=== リンク追随: {len(touched)} ファイル ===")

    if not a.apply:
        print("\n(dry run — 実行するには --apply)")
        return 0

    for uid, (old, new) in plan.items():
        r = subprocess.run(["git", "mv", "--", old, new], cwd=root,
                           capture_output=True, text=True)
        if r.returncode != 0:              # 未追跡ファイルは git mv が失敗する
            os.rename(root / old, root / new)
    print(f"\n適用: {len(plan)} 件をリネーム")

    # 旧 uid へのリンクが残っていないか自己検証する
    left = subprocess.run(
        ["grep", "-rEoh", r"\[\[[0-9]{8,14}[]|#^]", "--include=*.md",
         "--exclude-dir=.git", "--exclude-dir=.claude", "--exclude-dir=.trash", "."],
        cwd=root, capture_output=True, text=True).stdout.split()
    stale = [x for x in left if re.search(r"\[\[(" + "|".join(map(re.escape, plan)) + r")",
                                          x)] if plan else []
    print(f"旧 uid への残存リンク: {len(stale)} 件" + (f"  {stale[:5]}" if stale else " ✅"))
    print("\n次にやること: セマンティック索引の再構築(references/reindex.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
