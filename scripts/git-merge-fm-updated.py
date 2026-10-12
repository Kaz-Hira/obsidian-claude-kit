#!/usr/bin/env python3
"""frontmatter の `updated:` だけを自動解決する git マージドライバ。

Vault の pre-commit は保存のたびに frontmatter の `updated` を書き換える。
そのためブランチを分けると、触ったノートが軒並み「updated だけが違う」衝突になる。
実測(2026-08-07)では未統合10本の衝突5ハンク中4つがこれだった。

このドライバは通常の3-wayマージを行い、**残った衝突のうち両側とも `updated:` 行
だけで構成されているものに限り**、新しい方のタイムスタンプを採って解消する。
中身のある衝突には触らない(マーカーを残して人間に返す)。

    usage: git-merge-fm-updated.py <ancestor> <current> <other> [marker-size] [path]

git からは `.gitattributes` の `merge=fm-updated` 経由で呼ばれる。
current(%A)を上書きし、衝突が残れば exit 1、全部解消できたら exit 0。
"""

import re
import subprocess
import sys

UPDATED_RE = re.compile(r'^\s*updated:\s*(.+?)\s*$')


def timestamp_of(lines):
    """行群が `updated:` 1行だけなら、その値を返す。違えば None。"""
    body = [ln for ln in lines if ln.strip()]
    if len(body) != 1:
        return None
    m = UPDATED_RE.match(body[0])
    if not m:
        return None
    return m.group(1).strip().strip('"').strip("'")


def split_conflicts(lines, size):
    """衝突ブロックを (開始, 終了, ours, theirs) で列挙する。zdiff3 の base 節にも対応。"""
    start_re = re.compile(r'^<{%d}' % size)
    base_re = re.compile(r'^\|{%d}' % size)
    sep_re = re.compile(r'^={%d}' % size)
    end_re = re.compile(r'^>{%d}' % size)

    i = 0
    while i < len(lines):
        if not start_re.match(lines[i]):
            i += 1
            continue
        ours, theirs = [], []
        j = i + 1
        # ours(+ base があれば読み飛ばす)
        while j < len(lines) and not sep_re.match(lines[j]):
            if base_re.match(lines[j]):
                j += 1
                while j < len(lines) and not sep_re.match(lines[j]):
                    j += 1
                break
            ours.append(lines[j])
            j += 1
        if j >= len(lines):
            return
        j += 1  # ======= を飛ばす
        while j < len(lines) and not end_re.match(lines[j]):
            theirs.append(lines[j])
            j += 1
        if j >= len(lines):
            return
        yield i, j, ours, theirs
        i = j + 1


def main():
    if len(sys.argv) < 4:
        print(__doc__, file=sys.stderr)
        return 2
    ancestor, current, other = sys.argv[1:4]
    size = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4].isdigit() else 7

    # 1) 通常の3-wayマージ。衝突が無ければここで終わり
    style = '--zdiff3' if has_zdiff3() else '--diff3'
    proc = subprocess.run(
        ['git', 'merge-file', '--marker-size=%d' % size, style, current, ancestor, other],
        capture_output=True, text=True,
    )
    if proc.returncode == 0:
        return 0
    if proc.returncode < 0:          # merge-file 自体が異常終了
        sys.stderr.write(proc.stderr)
        return 1

    # 2) 残った衝突のうち `updated:` だけのものを新しい方に寄せる
    with open(current, encoding='utf-8') as f:
        lines = f.read().splitlines(keepends=True)

    resolutions = []
    for start, end, ours, theirs in split_conflicts(lines, size):
        a, b = timestamp_of(ours), timestamp_of(theirs)
        if a is None or b is None:
            continue
        winner = ours if a >= b else theirs
        resolutions.append((start, end, winner))

    if not resolutions:
        return 1

    for start, end, winner in reversed(resolutions):
        lines[start:end + 1] = winner

    with open(current, 'w', encoding='utf-8') as f:
        f.write(''.join(lines))

    # 3) まだ衝突が残っていれば人間に返す
    remaining = any(True for _ in split_conflicts(lines, size))
    return 1 if remaining else 0


def has_zdiff3():
    """git 2.35+ なら zdiff3 が使える(リポジトリ既定の conflictstyle に合わせる)。"""
    out = subprocess.run(['git', '--version'], capture_output=True, text=True).stdout
    m = re.search(r'(\d+)\.(\d+)', out)
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (2, 35)


if __name__ == '__main__':
    sys.exit(main())
