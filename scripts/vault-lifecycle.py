#!/usr/bin/env python3
"""ノートのライフサイクル(消費・更新・淘汰)を実測する。読み取り専用。

この Vault には「入れる」(research/triage/voice/defuddle)と「整理する」
(lint/moc-audit/suggest-links)は揃っていたが、**入れたあとの一生**——
使われているか、古びていないか、もう捨ててよいか——を測る軸が無かった。

## なぜ `updated:` を鮮度に使わないか(2026-08-03)

`updated:` は .githooks/pre-commit が**ステージされた .md 全部に一律スタンプ**する。
実測では39ノートが `2026-07-24 10:33:11` で同一だった。つまりこれは
「機械が触った日」であって「知識が確認された日」ではない。淘汰の判断に使うと、
一括コミットしただけの陳腐なノートが全部「新しい」ことになる。

代わりに2つの軸を使う:

- **touched** = git の実コミット履歴。ただし**一括コミットは数えない**(下記)
- **reviewed** = frontmatter `reviewed:`。人(または /refresh)が「今も正しい」と
  確認した日。これだけが唯一の**意味的な**鮮度。空でよい。打たれた瞬間に効き始める

## なぜ一括コミットを除外するか(2026-08-03)

素朴に「最後のコミット日」を使ったら 158 ノート中 154 が「健全」になり、
要更新も淘汰候補も 0 件になった。測れていないのを健康と誤読する典型。
原因は git 側も掃き寄せで汚れていたこと——実測でこうなっていた:

    109 ファイル  chore: /lint の指摘を解消 …
    106 ファイル  first commit
     33 ファイル  feat: System/ フォルダ再編 …

100 ファイルを1コミットで撫でた事実は、その1枚1枚の内容を確認した証拠には
ならない。そこで **`BULK_COMMIT_MD` 枚を超えるコミットは関与に数えない**。
数枚だけ触ったコミットは「そのノートに向き合った」と見なせるので数える。
どの実質コミットにも当たらないノートは `created` まで落ちる——それが正しい。
生まれてから一度も個別に見直されていない、というのが事実だからだ。

## なぜ消費カウンタを手で持たないか

「使った回数」を手で記帳する仕組みは必ず廃れる(この Vault は既に
「無条件通知による警報疲れ」で一度失敗している)。消費は導出する——
被リンク数と MOC 収録は、そのノートが実際に知識ネットワークの荷重を
受けているかの実測になる。記帳負担ゼロで、嘘をつかない。

  vault-lifecycle.py                 # 人間向けサマリ
  vault-lifecycle.py --json          # コマンドが食う用
  vault-lifecycle.py --bucket refresh --limit 5
"""

from __future__ import annotations  # 3.9 で起動されても PEP 604 で落ちないように

import argparse
import datetime as dt
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
import os


def _envpath(var: str, default: str) -> Path:
    """環境変数 var があればそれを、無ければ default を使う(~ は展開する)。"""
    return Path(os.environ.get(var) or default).expanduser()


VAULT = _envpath("VAULT", "~/Documents/Obsidian_Vault")
SCRIPTS = _envpath("CLAUDE_DIR", "~/.claude") / "scripts"
MOC_AUDIT = SCRIPTS / "vault-moc-audit.py"

# ライフサイクルの対象フォルダ。daily/ は日記(古びるものではなく記録)、
# MOC/ は構造、Inbox/ は /triage の担当、template/ は器なので全部対象外。
SCOPE_FOLDERS = {"Reference", "System", "Study", "Memo", "Blog", "Projects"}

# 陳腐化速度の既定値(日)。frontmatter の `decay:` が明示されていればそちらが勝つ。
# 「そのフォルダの知識は何日で嘘になりうるか」で決めてある。
DECAY_PRESETS = {"fast": 90, "slow": 365, "never": 0}
FOLDER_DECAY = {
    "Projects": "fast",     # 進行中の計画。60日動かなければ計画自体が死んでいる
    "System": "fast",       # 自作システムの取説。実装が変われば即座に嘘になる
    "Reference": "fast",    # 外部知識。ツール・バージョン依存が多い
    "Study": "slow",        # 概念・理論。教科書的な内容は年単位で保つ
    "Memo": "never",        # 個人メモ。古びるという概念が無い
    "Blog": "never",        # 公開記事は書いた時点の記録。後から鮮度を問わない
}
PROJECTS_DECAY_DAYS = 60    # Projects だけ fast より更に短い

RETIRE_QUIET_DAYS = 90      # 消費ゼロのノートを淘汰候補に載せるまでの無風日数

# 淘汰の対象外フォルダ。Blog は公開済みの成果物で、誰も引いていなくても
# 消してよいものではない(記事は Vault の外に読者がいる)。
# Memo は**対象に含める**——`decay` は「内容が腐るか」の軸であって
# 「使われているか」の軸ではないので、混ぜると無題の断片が永久に居座る。
# 個別に残したいメモは frontmatter に `decay: never` と明示すれば外れる。
RETIRE_EXEMPT_FOLDERS = {"Blog"}

# これを超える .md を一度に触ったコミットは「掃き寄せ」とみなし、個々のノートへの
# 関与として数えない。実測の分布(109 / 106 / 33 / 30 / 27 / 24 / 23 / 13 / 11 / 8 / 6…)
# には 13 と 8 の間に切れ目がある。10 は「MOC未収録9件を解消」のような
# 意図的な複数ノート編集は拾い、lint 一括修正や first commit は落とす位置。
BULK_COMMIT_MD = 10

DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def load_moc_audit():
    """vault-moc-audit.py をモジュールとして読む。

    ノートの収集・frontmatter パース・リンク抽出を再実装しないため。
    ファイル名にハイフンが入るので通常の import はできない。
    """
    spec = importlib.util.spec_from_file_location("vault_moc_audit", MOC_AUDIT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"読み込めない: {MOC_AUDIT}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git_last_touched() -> tuple[dict[str, dt.date], int]:
    """.md ごとに「最後に**実質的に**コミットされた日」を1パスで引く。

    ファイルごとに git log を呼ぶと 200 回のプロセス起動になるので、全履歴を
    一度だけ舐める。BULK_COMMIT_MD 枚を超えるコミットは掃き寄せとして丸ごと捨てる
    (理由はモジュール冒頭)。新しい順に来るので、生き残った中の最初の出現が答え。

    日本語ファイル名が8進エスケープで出ないよう core.quotepath=false は必須。
    返り値: ({rel: date}, 捨てた一括コミット数)
    """
    # %ad + --date=short で日付を git に整形させる。エポック秒を自前で
    # datetime に直すとタイムゾーンの扱いが曖昧になる(ruff DTZ006)。
    cmd = [
        "git", "-C", str(VAULT), "-c", "core.quotepath=false",
        "log", "--format=\x01%ad", "--date=short",
        "--name-only", "--no-renames", "--", "*.md",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if p.returncode != 0:
        print(f"  ! git log 失敗 rc={p.returncode}", file=sys.stderr)
        return {}, 0

    out: dict[str, dt.date] = {}
    bulk = 0
    cur: dt.date | None = None   # 関数内のアノテーションは実行時に評価されない(3.9 でも安全)
    files: list[str] = []

    def flush() -> None:
        nonlocal bulk
        if cur is None or not files:
            return
        if len(files) > BULK_COMMIT_MD:
            bulk += 1
            return
        for rel in files:
            out.setdefault(rel, cur)

    for line in p.stdout.splitlines():
        if line.startswith("\x01"):
            flush()
            files = []
            try:
                cur = dt.date.fromisoformat(line[1:].strip())
            except ValueError:
                cur = None
            continue
        rel = line.strip()
        if rel:
            files.append(rel)
    flush()
    return out, bulk


def parse_date(val) -> dt.date | None:
    """frontmatter の日付らしき値から date を取り出す。時刻や引用符は無視する。"""
    if not isinstance(val, str):
        return None
    m = DATE_RE.search(val)
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def decay_days(note, folder: str) -> tuple[str, int, bool]:
    """(decay ラベル, 期限日数, 本人が明示したか) を返す。期限 0 は「古びない」。

    明示フラグを別に返すのは淘汰の判定に要るため。フォルダ既定の never
    (Memo など)と、本人が書いた never(「これは残す」の意思表示)を
    同じに扱うと、無題の断片が永久に淘汰候補から外れてしまう。
    """
    raw = note.fm.get("decay")
    label = raw.lower() if isinstance(raw, str) and raw else None
    declared = label in DECAY_PRESETS
    if not declared:
        label = FOLDER_DECAY.get(folder, "slow")
    if label == "fast" and folder == "Projects":
        return label, PROJECTS_DECAY_DAYS, declared
    return label, DECAY_PRESETS[label], declared


def analyze(today: dt.date | None = None) -> dict:
    """ノートごとのライフサイクル指標を返す。表示はしない。

    返り値: {"notes": [...], "refresh": [...], "retire": [...], "counts": {...}}
    """
    today = today or dt.date.today()
    ma = load_moc_audit()
    notes = ma.collect()
    idx = ma.build_index(notes)
    touched, bulk_skipped = git_last_touched()

    # 被リンク数を数える。Vault 全体(daily や MOC からの参照も消費に数える——
    # 日記から引かれているノートは実際に使われている)
    inbound: dict[str, int] = {}
    for n in notes:
        for target in n.links:
            resolved = idx.get(target.strip())
            if resolved is not None and resolved.path != n.path:
                key = str(resolved.rel)
                inbound[key] = inbound.get(key, 0) + 1

    moc_linked: set[str] = set()
    for m in (n for n in notes if n.folder == "MOC"):
        for target in m.links:
            resolved = idx.get(target.strip())
            if resolved is not None:
                moc_linked.add(str(resolved.rel))

    rows = []
    for n in notes:
        if n.folder not in SCOPE_FOLDERS or n.is_structural:
            continue
        rel = str(n.rel)
        label, limit, decay_declared = decay_days(n, n.folder)
        reviewed = parse_date(n.fm.get("reviewed"))
        last_commit = touched.get(rel)
        created = parse_date(n.fm.get("created"))

        # 鮮度の基準日: 意味的な確認(reviewed)を最優先。無ければ実コミット、
        # それも無ければ(未コミットの新規ノート)作成日。
        basis = reviewed or last_commit or created
        basis_kind = "reviewed" if reviewed else ("commit" if last_commit else "created")
        age = (today - basis).days if basis else None

        in_moc = rel in moc_linked
        links_in = inbound.get(rel, 0)
        # 消費 = 知識ネットワークからの荷重。MOC 収録は「意図的に導線を張った」
        # 証拠なので被リンク2本ぶんに数える
        uses = links_in + (2 if in_moc else 0)

        overdue = 0
        if limit and age is not None and age > limit:
            overdue = age - limit

        rows.append({
            "rel": rel,
            "stem": n.stem,
            "folder": n.folder,
            "decay": label,
            "decay_declared": decay_declared,
            "limit_days": limit,
            "basis": basis.isoformat() if basis else None,
            "basis_kind": basis_kind,
            "age_days": age,
            "overdue_days": overdue,
            "reviewed": reviewed.isoformat() if reviewed else None,
            "inbound": links_in,
            "in_moc": in_moc,
            "uses": uses,
        })

    # 要更新: 使われているのに期限切れ。害が最大なのでここが最優先。
    # 並びは overdue そのものでなく uses で重み付けする——誰も見ていない
    # 古いノートより、10箇所から引かれている古いノートの方が先に直すべき。
    refresh = [r for r in rows if r["overdue_days"] > 0 and r["uses"] >= 1]
    refresh.sort(key=lambda r: (r["overdue_days"] * (1 + r["uses"]), r["overdue_days"]),
                 reverse=True)

    # 淘汰候補: 誰からも参照されず(MOC にも載らず)、長く動いていない。
    # 本人が `decay: never` と書いたものと Blog は外す。ここは「捨てろ」ではなく
    # 「まだ要るか確認しろ」の一覧で、実際の処分は /retire が承認を取ってから行う。
    retire = [
        r for r in rows
        if r["uses"] == 0
        and not (r["decay"] == "never" and r["decay_declared"])
        and r["folder"] not in RETIRE_EXEMPT_FOLDERS
        and r["age_days"] is not None and r["age_days"] >= RETIRE_QUIET_DAYS
    ]
    retire.sort(key=lambda r: r["age_days"], reverse=True)

    # 健全に回っているもの: 期限内 かつ 消費あり。これが増えるのが最終目標。
    # 消費の多い順に並べる——このリストの上位が「この Vault の荷重を受けている柱」で、
    # 壊すと影響が大きい。改修や統合を考えるときの優先度でもある。
    healthy = [r for r in rows if r["overdue_days"] == 0 and r["uses"] >= 1]
    healthy.sort(key=lambda r: r["uses"], reverse=True)

    counts = {
        "scope": len(rows),
        "healthy": len(healthy),
        "refresh": len(refresh),
        "retire": len(retire),
        "unused": len([r for r in rows if r["uses"] == 0]),
        "reviewed": len([r for r in rows if r["reviewed"]]),
        "declared_decay": len([r for r in rows if r["decay"] != FOLDER_DECAY.get(r["folder"], "slow")]),
        "bulk_commits_skipped": bulk_skipped,
    }
    return {"notes": rows, "refresh": refresh, "retire": retire,
            "healthy": healthy, "counts": counts, "today": today.isoformat()}


def fmt_row(r: dict) -> str:
    bits = [f"{r['folder']}/{r['stem']}"]
    if r["overdue_days"]:
        bits.append(f"期限+{r['overdue_days']}日")
    if r["age_days"] is not None:
        bits.append(f"{r['age_days']}日前({r['basis_kind']})")
    bits.append(f"被リンク{r['inbound']}" + ("+MOC" if r["in_moc"] else ""))
    return "  - " + " / ".join(bits)


def main() -> int:
    ap = argparse.ArgumentParser(description="ノートのライフサイクルを実測する(読み取り専用)")
    ap.add_argument("--json", action="store_true", help="機械可読で出す")
    ap.add_argument("--bucket", choices=["refresh", "retire", "healthy"],
                    help="そのバケットだけ出す")
    ap.add_argument("--limit", type=int, default=10, help="各バケットの表示上限")
    args = ap.parse_args()

    r = analyze()

    if args.json:
        if args.bucket:
            print(json.dumps(r[args.bucket][: args.limit], ensure_ascii=False, indent=2))
        else:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    if args.bucket:
        for row in r[args.bucket][: args.limit]:
            print(fmt_row(row))
        return 0

    c = r["counts"]
    print(f"♻️  ライフサイクル({r['today']} 時点 / 対象 {c['scope']} ノート)")
    print()
    print(f"  健全(消費あり×期限内)  {c['healthy']:>3} 件")
    print(f"  要更新(消費あり×期限切) {c['refresh']:>3} 件")
    print(f"  淘汰候補(消費ゼロ×無風) {c['retire']:>3} 件")
    print(f"  未参照(被リンク0)       {c['unused']:>3} 件")
    print(f"  reviewed: 済み           {c['reviewed']:>3} 件")
    print()
    if r["refresh"]:
        print(f"🔧 要更新(上位 {min(args.limit, len(r['refresh']))} 件 / `/refresh` で回す)")
        for row in r["refresh"][: args.limit]:
            print(fmt_row(row))
        print()
    if r["retire"]:
        print(f"🗑️  淘汰候補(上位 {min(args.limit, len(r['retire']))} 件 / `/retire` で捌く)")
        for row in r["retire"][: args.limit]:
            print(fmt_row(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
