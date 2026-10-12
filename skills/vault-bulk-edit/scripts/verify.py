#!/usr/bin/env python3
"""リンクグラフを測る。一括編集の**前後で必ず走らせて差分を見る**。

    verify.py --save before.json      # 編集前
    ...一括編集...
    verify.py --diff before.json      # 編集後。壊した箇所が出る

素朴に書くと必ず誤検知するので、以下を全部やっている:

  * frontmatter を先に落とす — `uid: "202607..."` を本文扱いしない
  * コードフェンスと inline code を落とす — 手順書の `[[例]]` を辺に数えない
  * 索引に .base / .canvas / 画像 / aliases を入れる —
    `[[決定録.base]]`(拡張子つき)や `[[foo.png]]` が全部リンク切れに見える
  * 日記テンプレの前日/翌日リンク(`2026-08-09` 等)は別枠で数える —
    これは常に大量に出るので、本物のリンク切れに混ぜると気づけない
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path
import os

SKIP_DIRS = {".git", ".obsidian", ".claude", ".trash", ".grok", "node_modules"}
LINKABLE = {".md", ".base", ".canvas", ".png", ".jpg", ".jpeg", ".gif",
            ".webp", ".svg", ".pdf"}
FENCE = re.compile(r"```.*?```|~~~.*?~~~|`[^`\n]*`", re.S)
LINK = re.compile(r"!?\[\[([^\]\[#|]+)")
FM = re.compile(r"^---\n(.*?)\n---", re.S)
DATEISH = re.compile(r"\d{4}-\d{2}(-\d{2})?|\d{4}-W\d{2}")


def scan(root: Path) -> dict:
    files = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in LINKABLE:
            continue
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        files.append(rel.as_posix())

    # 解決できる名前の集合。alias も入れる
    index = set()
    for f in files:
        base = f.rsplit("/", 1)[-1]
        index |= {base, base.rsplit(".", 1)[0], f, f.rsplit(".", 1)[0]}
    md = [f for f in files if f.endswith(".md")]
    for f in md:
        m = FM.match((root / f).read_text(encoding="utf-8", errors="replace"))
        if not m:
            continue
        blk = re.search(r"^aliases:\s*\n((?:\s*-\s*.+\n)+)", m.group(1), re.M)
        if blk:
            index |= {x.strip().strip("\"'")
                      for x in re.findall(r"-\s*(.+)", blk.group(1))}

    by_stem = {}
    for f in md:
        by_stem.setdefault(f.rsplit("/", 1)[-1][:-3], f)

    out = collections.defaultdict(set)
    broken = collections.defaultdict(set)
    ghost = 0
    for f in md:
        if f.startswith("template/"):
            continue
        text = (root / f).read_text(encoding="utf-8", errors="replace")
        text = FM.sub("", text, count=1)
        text = FENCE.sub("", text)
        for m in LINK.finditer(text):
            t = m.group(1).strip()
            if not t:
                continue
            if t in by_stem and by_stem[t] != f:
                out[f].add(by_stem[t])
            elif t in index:
                pass                      # 画像 / .base / alias。辺には数えない
            elif DATEISH.fullmatch(t):
                ghost += 1                # 日記テンプレの前日/翌日
            else:
                broken[f].add(t)

    adj = collections.defaultdict(set)
    for a, bs in out.items():
        for b in bs:
            adj[a].add(b)
            adj[b].add(a)

    seed = {f for f in md if f.startswith("MOC/")} | {"Home.md"}
    seen, stack = set(seed), list(seed)
    while stack:
        x = stack.pop()
        for y in out.get(x, ()):
            if y not in seen:
                seen.add(y)
                stack.append(y)

    real = [f for f in md if not f.startswith("template/")]
    return {
        "notes": len(real),
        "edges": sum(len(v) for v in out.values()),
        "orphans": sorted(f for f in real if not adj[f]),
        "broken": {k: sorted(v) for k, v in sorted(broken.items())},
        "broken_count": sum(len(v) for v in broken.values()),
        "ghost_date_links": ghost,
        "unreachable": sorted(f for f in real
                              if f not in seen and not f.startswith("daily/")),
        "hubs": [[f, len([1 for s in out.values() if f in s])]
                 for f in sorted(md, key=lambda x: -len([1 for s in out.values() if x in s]))[:10]],
    }


def summary(d: dict) -> str:
    return (f"notes={d['notes']}  edges={d['edges']}  orphans={len(d['orphans'])}  "
            f"broken={d['broken_count']}  unreachable={len(d['unreachable'])}  "
            f"ghost_dates={d['ghost_date_links']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.expanduser(os.environ.get("VAULT") or "~/Documents/Obsidian_Vault"))
    ap.add_argument("--save", metavar="FILE", help="現在の測定値を保存(編集前に実行)")
    ap.add_argument("--diff", metavar="FILE", help="保存した測定値と比較(編集後に実行)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    cur = scan(Path(a.root))
    if a.json:
        print(json.dumps(cur, ensure_ascii=False, indent=1))
        return 0
    print(summary(cur))

    if a.save:
        Path(a.save).write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
        print(f"saved -> {a.save}")
        return 0

    if a.diff:
        old = json.loads(Path(a.diff).read_text(encoding="utf-8"))
        print(f"before: {summary(old)}")
        bad = False
        for k in ("notes", "edges"):
            if cur[k] < old[k]:
                print(f"  ⚠ {k}: {old[k]} -> {cur[k]}  ({cur[k]-old[k]})")
                bad = True
        new_broken = {f: sorted(set(v) - set(old["broken"].get(f, [])))
                      for f, v in cur["broken"].items()}
        new_broken = {f: v for f, v in new_broken.items() if v}
        if new_broken:
            bad = True
            print("  ⚠ 新しいリンク切れ:")
            for f, v in new_broken.items():
                print(f"      {f}: {v}")
        new_orph = set(cur["orphans"]) - set(old["orphans"])
        if new_orph:
            print(f"  ⚠ 新しい孤立: {sorted(new_orph)}")
            bad = True
        print("  ✅ 退行なし" if not bad else "  ❌ 上を直してからコミットする")
        return 1 if bad else 0

    for f in cur["orphans"]:
        print("  orphan:", f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
