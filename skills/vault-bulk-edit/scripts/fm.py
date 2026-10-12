#!/usr/bin/env python3
"""frontmatter と tags の読み書き。一括編集の土台。

このパーサは3回書き直した結果できている。素朴に書くと必ず以下で壊れる:

  1. `^title:\\s*(.+)$` は `\\s` が改行を食うので、title が空のとき
     次の行(`aliases:`)を値として拾う。→ `[^\\S\\n]*` を使う。
  2. tags のリストブロックを `((?:\\s*-\\s*.+\\n)*)` で取ると、
     frontmatter の最終行に改行が無いとき最後のタグを落とす。
     → 行単位で走査する。
  3. `tags: [a, b]` / `tags: a` の1行形式が混在する。→ 両方扱う。

いずれも実際に Vault 全体の集計を狂わせた。自前で書き直さず、ここを使う。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
import os

FM_RE = re.compile(r"^---\n(.*?)\n---\n?", re.S)


def split(text: str) -> tuple[str | None, str]:
    """(frontmatter, body) に分ける。frontmatter が無ければ (None, text)。"""
    m = FM_RE.match(text)
    return (m.group(1), text[m.end():]) if m else (None, text)


def field(fm: str, key: str) -> str:
    """スカラー値を1つ取る。空欄なら "" を返す(次のキーを拾わない)。"""
    m = re.search(rf"^{re.escape(key)}:[^\S\n]*(\S.*)$", fm, re.M)
    return m.group(1).strip().strip("\"'") if m else ""


def _tag_block(fm: str) -> tuple[int, int, list[str]] | None:
    """`tags:` のリストブロックを (開始行, 終了行, タグ列) で返す。行単位で走査する。"""
    lines = fm.split("\n")
    for i, line in enumerate(lines):
        if not re.match(r"^tags:\s*$", line):
            continue
        j = i + 1
        while j < len(lines) and re.match(r"^\s*-\s*", lines[j]):
            j += 1
        vals = [re.sub(r"^\s*-\s*", "", x).strip().strip("\"'") for x in lines[i + 1:j]]
        return i, j, [v for v in vals if v]
    return None


def tags(fm: str) -> list[str]:
    """リスト形式・1行形式・単一値のいずれでもタグを返す。"""
    if fm is None:
        return []
    blk = _tag_block(fm)
    if blk:
        return blk[2]
    inline = re.search(r"^tags:[^\S\n]*(\S.*)$", fm, re.M)
    if not inline:
        return []
    raw = inline.group(1).strip().strip("[]")
    return [x.strip().strip("\"'") for x in raw.split(",") if x.strip()]


def set_tags(fm: str, new: list[str]) -> str:
    """タグを差し替えた frontmatter を返す。リスト形式に正規化する。"""
    lines = fm.split("\n")
    blk = _tag_block(fm)
    if blk:
        i, j, _ = blk
        lines[i:j] = ["tags:"] + [f"  - {t}" for t in new]
        return "\n".join(lines)
    inline = re.search(r"^tags:[^\S\n]*\S.*$", fm, re.M)
    repl = "\n".join(["tags:"] + [f"  - {t}" for t in new])
    if inline:
        return fm[:inline.start()] + repl + fm[inline.end():]
    return fm.rstrip("\n") + "\n" + repl


def write(path: Path, fm: str, body: str) -> None:
    """frontmatter を書き戻す。本文先頭の余分な改行は落とす。"""
    path.write_text(f"---\n{fm}\n---\n{body.lstrip(chr(10))}", encoding="utf-8")


SKIP_DIRS = {".git", ".obsidian", ".claude", ".trash", ".grok", "node_modules", "attachments"}


def notes(root: Path, include_template: bool = False):
    """Vault 内の .md を走査する。除外は Obsidian 側の索引対象と揃える。"""
    skip = set(SKIP_DIRS) if include_template else SKIP_DIRS | {"template"}
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root)
        if any(part in skip or part.startswith(".") for part in rel.parts[:-1]):
            continue
        yield rel, p


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else
                os.path.expanduser(os.environ.get("VAULT") or "~/Documents/Obsidian_Vault"))
    import collections
    counter: collections.Counter = collections.Counter()
    untagged = []
    for rel, p in notes(root):
        fm, _ = split(p.read_text(encoding="utf-8", errors="replace"))
        ts = tags(fm) if fm else []
        counter.update(ts)
        if not ts:
            untagged.append(str(rel))
    print(f"notes={sum(1 for _ in notes(root))}  distinct_tags={len(counter)}  "
          f"total={sum(counter.values())}")
    print(f"\nno tags: {len(untagged)}")
    for u in untagged[:20]:
        print("   ", u)
    print("\ntop tags:")
    for t, c in counter.most_common(25):
        print(f"  {c:>4}  {t}")
