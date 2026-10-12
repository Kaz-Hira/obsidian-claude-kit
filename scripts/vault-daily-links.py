#!/usr/bin/env python3
"""日記ノートに「その日の作業」節を、git から機械的に書き込む。

日記(daily/diary/YYYY-MM-DD.md)は書いた日しか中身が無く、その日に作った/直した
ノートへの導線が残らなかった。作業の記録は git に全部あるので、そこから導出する。

  機械が書ける  … その日の Vault コミット(件名)と、触ったノートへのリンク、
                  dotfiles の作業(件名のみ)、今日の未コミットの編集
  人が書く      … Diary / Memo の本文

`<!-- daily:auto:start -->` 〜 `end` の間だけを冪等に置換する(vault-hot-auto.py と
同じイディオム)。初回はマーカーを「## ✅ 今日のタスク」の直前に差し込み、
見出しが無ければ末尾に足す。

方針:
- 日記ノートが【存在する日だけ】書く。ノートを新規作成しない(器は /daily と
  Periodic Notes が作るもので、ここで作るとテンプレが適用されなくなる)
- リンクは【今も存在するノート】にだけ張る。消した/改名前のノートを指すと
  リンク切れを毎日作ることになる
- 変化が無ければ書かない(git の差分ノイズと Obsidian の再読込を増やさない)

  vault-daily-links.py              # 直近7日の日記を更新
  vault-daily-links.py --days 30    # 遡る日数を変える
  vault-daily-links.py --date 2026-10-10 --dry-run   # 1日分を表示だけ
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path
import os


def _envpath(var: str, default: str) -> Path:
    """環境変数 var があればそれを、無ければ default を使う(~ は展開する)。"""
    return Path(os.environ.get(var) or default).expanduser()


VAULT = _envpath("VAULT", "~/Documents/Obsidian_Vault")
DOTFILES = _envpath("DOTFILES", "~/dotfiles")
DIARY = VAULT / "daily" / "diary"
START = "<!-- daily:auto:start -->"
END = "<!-- daily:auto:end -->"
HEADING = "## 🔗 この日の作業"
ANCHOR = re.compile(r"^## ✅ 今日のタスク", re.MULTILINE)

MAX_COMMITS = 15        # 1日に並べるコミット数
MAX_LINKS_PER_COMMIT = 6
MAX_WIP = 10            # 今日の未コミット編集
MAX_PAST_LINKS = 6      # 「30日前/1年前」に並べるノート数
LOOKBACK = ((30, "30日前"), (365, "1年前"))
PAST_WINDOW = 7         # 過去のこの日にコミットが無ければ前後この日数で探す

# リンクを張らないもの: 日記・週次そのもの、構造ファイル、テンプレ
SKIP_PREFIX = ("daily/", "template/", "attachments/", ".")
SKIP_FILES = {"hot.md", "CLAUDE.md"}


def sh(args: list[str], cwd: Path) -> str:
    try:
        r = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"git 実行失敗: {e}") from e
    if r.returncode != 0:
        raise RuntimeError(f"git 失敗 ({' '.join(args[:3])}): {r.stderr.strip()[:200]}")
    return r.stdout


def linkable(path: str) -> bool:
    if not path.endswith(".md") or path in SKIP_FILES:
        return False
    if path.startswith(SKIP_PREFIX):
        return False
    return (VAULT / path).exists()


def build_stem_index() -> dict[str, int]:
    """basename の重複数。重複する名前はパス付きでリンクする(曖昧リンクを作らない)"""
    counts: dict[str, int] = {}
    for p in VAULT.rglob("*.md"):
        rel = p.relative_to(VAULT).as_posix()
        if rel.startswith("."):
            continue
        counts[p.stem] = counts.get(p.stem, 0) + 1
    return counts


def wikilink(path: str, stems: dict[str, int]) -> str:
    stem = Path(path).stem
    target = stem if stems.get(stem, 0) <= 1 else path[:-3]
    return f"[[{target}]]" if target == stem else f"[[{target}|{stem}]]"


def commits_by_day(repo: Path, since: dt.date, with_files: bool) -> dict[str, list[dict]]:
    """{日付: [{subject, files: [(status, path)]}]}。日付は author date(ローカル時刻)"""
    fmt = "--pretty=format:\x1e%ad\x1f%s"
    args = ["git", "-c", "core.quotepath=false", "log", f"--since={since.isoformat()} 00:00",
            "--date=format-local:%Y-%m-%d", "--no-merges", fmt]
    if with_files:
        args += ["--name-status", "-M"]
    out = sh(args, repo)
    days: dict[str, list[dict]] = {}
    for rec in out.split("\x1e"):
        if not rec.strip():
            continue
        head, _, rest = rec.partition("\n")
        day, _, subj = head.partition("\x1f")
        files: list[tuple[str, str]] = []
        for ln in rest.splitlines():
            parts = ln.split("\t")
            if len(parts) < 2:
                continue
            status = parts[0][:1]
            path = parts[-1]  # rename(R100\told\tnew) は新しい名前を採る
            if status == "D":
                continue
            files.append(("A" if status == "A" else "M", path))
        days.setdefault(day, []).append({"subject": subj.strip(), "files": files})
    return days


def wip_today() -> list[str]:
    """今日の未コミット編集(mtime が今日の .md)。コミットされたら commit 側に移る"""
    out = sh(["git", "-c", "core.quotepath=false", "status", "--porcelain", "-uall"], VAULT)
    today = dt.date.today()
    paths: list[str] = []
    for ln in out.splitlines():
        path = ln[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip('"')
        if not linkable(path) or path.endswith("-RSS.md"):
            continue  # RSS 要約は自動生成物で、その日の作業ではない
        mtime = dt.date.fromtimestamp((VAULT / path).stat().st_mtime)
        if mtime == today:
            paths.append(path)
    return paths


def render(day: str, vault_c: list[dict], dot_c: list[dict], wip: list[str],
           stems: dict[str, int]) -> list[str]:
    rows: list[str] = []
    # git log は新しい順。日記は上から時系列で読むので古い順に並べ直す
    for c in list(reversed(vault_c))[:MAX_COMMITS]:
        files = OrderedDict()
        for status, path in c["files"]:
            if linkable(path):
                files[path] = status
        # 新規ノートを先に出す(大きなコミットだと更新側の MOC 等で上限が埋まるため)
        ordered = sorted(files.items(), key=lambda kv: kv[1] != "A")
        links = [("🆕" if st == "A" else "") + wikilink(p, stems) for p, st in ordered]
        line = f"- {c['subject']}"
        if links:
            shown = links[:MAX_LINKS_PER_COMMIT]
            more = len(links) - len(shown)
            line += " — " + " ".join(shown) + (f" (他 {more} 件)" if more > 0 else "")
        rows.append(line)
    if len(vault_c) > MAX_COMMITS:
        rows.append(f"- (他 {len(vault_c) - MAX_COMMITS} コミット)")
    if wip:
        shown = [wikilink(p, stems) for p in wip[:MAX_WIP]]
        more = len(wip) - len(shown)
        rows.append("- ✏️ 未コミットの編集 — " + " ".join(shown) + (f" (他 {more} 件)" if more > 0 else ""))
    if dot_c:
        rows.append("- ⚙️ 環境(dotfiles)")
        for c in list(reversed(dot_c))[:MAX_COMMITS]:
            rows.append(f"    - {c['subject']}")
    return rows


def past_rows(day: dt.date, vault_days: dict[str, list[dict]], stems: dict[str, int]) -> list[str]:
    """30日前・1年前のこの日に触ったノート。作ったきりのノートへ向こうから戻ってくる経路"""
    rows: list[str] = []
    for delta, label in LOOKBACK:
        # Vault のコミットは毎日ではない(8/20〜9/14 は0件)。ちょうど N 日前だけを見ると
        # 大半の日が空振りするので、前後 PAST_WINDOW 日で一番近いコミット日を採る
        center = day - dt.timedelta(days=delta)
        past, commits = "", []
        for off in sorted(range(-PAST_WINDOW, PAST_WINDOW + 1), key=abs):
            cand = (center + dt.timedelta(days=off)).isoformat()
            if vault_days.get(cand):
                past, commits = cand, vault_days[cand]
                break
        files: OrderedDict[str, str] = OrderedDict()
        for c in commits:
            for status, path in c["files"]:
                if linkable(path):
                    # 一度でも新規作成なら 🆕 を優先して残す
                    files[path] = "A" if status == "A" or files.get(path) == "A" else "M"
        if not files:
            continue
        ordered = sorted(files.items(), key=lambda kv: kv[1] != "A")
        links = [("🆕" if st == "A" else "") + wikilink(p, stems) for p, st in ordered]
        shown = links[:MAX_PAST_LINKS]
        more = len(links) - len(shown)
        label_at = label if past == center.isoformat() else f"{label}ごろ"
        rows.append(f"- 🕰 {label_at}({past}・{len(commits)}コミット) — " + " ".join(shown)
                    + (f" (他 {more} 件)" if more > 0 else ""))
    return rows


def apply(text: str, rows: list[str]) -> str:
    block = "\n".join([
        START,
        "<!-- vault-daily-links.py が生成。手で書かない(次回の実行で上書きされる)。🆕=この日に新規作成 / 🕰=過去のこの日 -->",
        *rows,
        END,
    ])
    if START in text and END in text:
        return re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, text, flags=re.DOTALL)
    section = f"{HEADING}\n\n{block}\n\n"
    m = ANCHOR.search(text)
    if m:
        return text[:m.start()] + section + text[m.start():]
    return text.rstrip("\n") + "\n\n" + section


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7, help="何日遡るか(既定 7)")
    ap.add_argument("--date", help="この日だけ処理する(YYYY-MM-DD)")
    ap.add_argument("--dry-run", action="store_true", help="書かずに生成結果を表示する")
    args = ap.parse_args()

    today = dt.date.today()
    if args.date:
        targets = [dt.date.fromisoformat(args.date)]
    else:
        targets = [today - dt.timedelta(days=i) for i in range(args.days)]
    targets = [d for d in targets if (DIARY / f"{d.isoformat()}.md").exists()]
    if not targets:
        return 0

    since = min(targets)
    # 「1年前のこの日」まで引けるよう、Vault は1年余分に遡る
    vault_days = commits_by_day(VAULT, since - dt.timedelta(days=max(d for d, _ in LOOKBACK) + PAST_WINDOW), with_files=True)
    try:
        dot_days = commits_by_day(DOTFILES, since, with_files=False)
    except RuntimeError:
        dot_days = {}  # dotfiles は付録。読めなくても Vault 側は書く
    stems = build_stem_index()
    wip = wip_today()

    changed = 0
    for d in targets:
        key = d.isoformat()
        rows = render(key, vault_days.get(key, []), dot_days.get(key, []),
                      wip if d == today else [], stems)
        rows += past_rows(d, vault_days, stems)
        note = DIARY / f"{key}.md"
        text = note.read_text(encoding="utf-8")
        if not rows and START not in text:
            continue  # 作業の無い日に空の節を作らない
        if not rows:
            rows = ["- (この日のコミットは無い)"]
        new = apply(text, rows)
        if args.dry_run:
            print(f"== {key}\n" + "\n".join(rows))
            continue
        if new != text:
            note.write_text(new, encoding="utf-8")
            changed += 1
    if changed:
        print(f"日記 {changed} 件の「この日の作業」を更新しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
