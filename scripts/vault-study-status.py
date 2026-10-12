#!/usr/bin/env python3
"""Anki の学習実績を読み取り専用で測る(想起ループの実測経路)。

なぜ要るか(2026-08-04 の実測):
    Vault → Anki は既に一方通行で動いていた。254枚が10デッキに入っている。
    しかし中身を数えると **189枚(74%)が一度も学習されていない**、復習待ちの
    47枚は **全部が期限切れ**、レビュー履歴のある日は 7/13・7/14・7/29・7/30 の
    4日だけだった。7/30 はコンピュータアーキテクチャの試験当日である。

    つまりこの Vault の学習は「間隔反復」ではなく「試験前夜の詰め込み」で、
    生成側(カードを作る)は自動化されているのに消費側(思い出す)は誰も
    測っていなかった。Inbox と同じ非対称がここにもあった。

設計方針:
    - **読み取り専用**。Anki の collection.anki2 には絶対に書かない。
      スキーマも同期状態も Anki 本体の持ち物で、壊すと復旧できない。
      書き戻しが要る日が来たら AnkiConnect を別途入れる(ここではやらない)。
    - **記帳させない**。`mastery: 0` が全ノートで 0 のまま死んだ前例がある。
      人間が手で入力する数値は必ず廃れるので、既に revlog に落ちている
      痕跡だけを読む。
    - 依存は標準ライブラリのみ(sqlite3)。uv も genanki も要らない。
    - analyze() = データ / main() = 表示 に分ける(vault-lifecycle.py と同じ)。
      呼び出し側(vault-weekly.py / vault-dashboard.sh)は analyze() だけ見る。

Anki が入っていない・プロファイルが無い場合は available=False を返して
静かに終わる。呼び出し側を落とさないこと。
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ANKI_ROOT = Path.home() / "Library" / "Application Support" / "Anki2"
STATE = Path(__file__).resolve().parent / ".vault-study.json"

# 「詰まっている論点」として出す上限。総量ではなく順番待ちを出す
STRUGGLE_PICK = 5

# デッキ名の階層区切り(Anki は \x1f で持つ)
DECK_SEP = "\x1f"


# --- collection の取得 -------------------------------------------------------

def collection_path() -> Path | None:
    """プロファイル配下の collection.anki2 を探す。複数あれば最終更新が新しい方。"""
    if not ANKI_ROOT.is_dir():
        return None
    cands = sorted(ANKI_ROOT.glob("*/collection.anki2"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


def snapshot(src: Path, workdir: str) -> Path:
    """collection をコピーしてから読む。

    Anki 起動中は DB がロックされるうえ、最近のコミットが -wal 側にしか無い。
    本体・-wal・-shm を揃えてコピーすれば、開いた瞬間に SQLite が WAL を
    replay してくれるので、起動中でも最新の状態が読める。
    元ファイルには一切触らない。
    """
    dst = Path(workdir) / "collection.anki2"
    shutil.copy2(src, dst)
    for suffix in ("-wal", "-shm"):
        side = src.with_name(src.name + suffix)
        if side.exists():
            shutil.copy2(side, Path(workdir) / (dst.name + suffix))
    return dst


# --- 期限の判定 --------------------------------------------------------------

def _is_due(ctype: int, due: int, today: int, now: int) -> bool:
    """カードが今この瞬間に出題されるべきか。

    Anki の due は type によって意味が変わる:
        type=2(復習)   → crt からの経過日数
        type=1/3(学習) → スケジューラによって epoch 秒のことがある
    大小で判別する(10億を超えていれば epoch とみなす)。
    """
    if ctype == 0:          # 新規は「期限」を持たない。別枠で数える
        return False
    if due > 1_000_000_000:
        return due <= now
    return due <= today


def _clean(s: str) -> str:
    """フィールドの HTML を落として1行にする。"""
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _deck_label(name: str) -> str:
    """\x1f 区切りのデッキ名から、末端(= 科目名)を取り出す。"""
    parts = [p for p in name.split(DECK_SEP) if p]
    return parts[-1] if parts else name


# --- 本体 --------------------------------------------------------------------

def analyze() -> dict:
    src = collection_path()
    if src is None:
        return {"available": False, "reason": "Anki のプロファイルが見つからない"}

    with tempfile.TemporaryDirectory(prefix="vault-study-") as workdir:
        try:
            db = snapshot(src, workdir)
        except OSError as e:
            return {"available": False, "reason": f"collection をコピーできない({e})"}
        try:
            with closing(sqlite3.connect(f"file:{db}?mode=rw", uri=True)) as con:
                con.row_factory = sqlite3.Row
                return _analyze_con(con)
        except sqlite3.Error as e:
            return {"available": False, "reason": f"collection を読めない({e})"}


def _analyze_con(con: sqlite3.Connection) -> dict:
    now = int(dt.datetime.now().timestamp())
    crt = con.execute("select crt from col").fetchone()[0]
    today = (now - crt) // 86400

    # デッキ名は collation(unicase)を要求するので、group by には使わない。
    # id で集計してから Python 側で名前を引く。
    decks = {r["id"]: _deck_label(r["name"])
             for r in con.execute("select id, name from decks")}

    per_deck: dict[str, dict[str, int]] = {}
    total = {"due": 0, "new": 0, "learning": 0, "total": 0}
    for r in con.execute("select did, type, due, lapses from cards"):
        label = decks.get(r["did"], "(不明)")
        d = per_deck.setdefault(label, {"due": 0, "new": 0, "learning": 0, "total": 0})
        d["total"] += 1
        total["total"] += 1
        if r["type"] == 0:
            d["new"] += 1
            total["new"] += 1
        else:
            if r["type"] in (1, 3):
                d["learning"] += 1
                total["learning"] += 1
            if _is_due(r["type"], r["due"], today, now):
                d["due"] += 1
                total["due"] += 1

    # --- レビュー履歴 -------------------------------------------------------
    days = [r[0] for r in con.execute(
        "select distinct date(id/1000,'unixepoch','localtime') from revlog "
        "order by 1 desc")]
    last_review = days[0] if days else None
    today_str = dt.date.today().isoformat()

    def _within(n: int) -> int:
        floor = (dt.date.today() - dt.timedelta(days=n - 1)).isoformat()
        return sum(1 for d in days if d >= floor)

    reviews_total = con.execute("select count(*) from revlog").fetchone()[0]
    # ease=1 は「もう一度」= 思い出せなかった回
    lapsed = con.execute("select count(*) from revlog where ease=1").fetchone()[0]

    # --- 詰まっている論点(lapses の多い順) ---------------------------------
    struggling = []
    q = ("select c.lapses, n.flds, c.did from cards c join notes n on n.id=c.nid "
         "where c.lapses > 0 order by c.lapses desc limit ?")
    for r in con.execute(q, (STRUGGLE_PICK,)):
        fields = r["flds"].split("\x1f")
        struggling.append({
            "lapses": r["lapses"],
            "question": _clean(fields[0]) if fields else "",
            "source": _clean(fields[2]) if len(fields) > 2 else "",
            "deck": decks.get(r["did"], "(不明)"),
        })

    last_drill = load_state().get("last_drill")
    # 「最後に思い出した日」= Anki のレビューと /drill の新しい方
    marks = [d for d in (last_review, last_drill) if d]
    last_recall = max(marks) if marks else None
    stale_days = None
    if last_recall:
        stale_days = (dt.date.today() - dt.date.fromisoformat(last_recall)).days

    return {
        "available": True,
        "today": today_str,
        "counts": total,
        "per_deck": dict(sorted(per_deck.items(),
                                key=lambda kv: -kv[1]["due"])),
        "reviews_total": reviews_total,
        "accuracy": round(1 - lapsed / reviews_total, 3) if reviews_total else None,
        "last_review": last_review,
        "last_drill": last_drill,
        "last_recall": last_recall,
        "stale_days": stale_days,
        "days_studied_7": _within(7),
        "days_studied_30": _within(30),
        "studied_today": last_recall == today_str,
        "struggling": struggling,
    }


# --- 出題(/drill 用) --------------------------------------------------------

def due_cards(limit: int = 10, mix: bool = True, include_new: bool = True,
              seed: int | None = None) -> list[dict]:
    """出題するカードを返す。

    期限切れを優先し、足りなければ新規で埋める。mix=True のとき、
    連続する問題ができるだけ違う科目になるようデッキ間でラウンドロビンする
    (インターリービング)。同じ科目を連続で解くと解法を考えずに手が動くので、
    練習として弱くなる。
    """
    src = collection_path()
    if src is None:
        return []
    rnd = random.Random(seed)

    with tempfile.TemporaryDirectory(prefix="vault-study-") as workdir:
        try:
            db = snapshot(src, workdir)
            con = sqlite3.connect(f"file:{db}?mode=rw", uri=True)
            con.row_factory = sqlite3.Row
        except sqlite3.Error:
            return []
        try:
            now = int(dt.datetime.now().timestamp())
            crt = con.execute("select crt from col").fetchone()[0]
            today = (now - crt) // 86400
            decks = {r["id"]: _deck_label(r["name"])
                     for r in con.execute("select id, name from decks")}

            rows = con.execute(
                "select c.id, c.did, c.type, c.due, c.lapses, n.flds "
                "from cards c join notes n on n.id=c.nid where c.queue != -1")
            pool_due: list[dict] = []
            pool_new: list[dict] = []
            for r in rows:
                fields = r["flds"].split("\x1f")
                item = {
                    "card_id": r["id"],
                    "deck": decks.get(r["did"], "(不明)"),
                    "question": _clean(fields[0]) if fields else "",
                    "answer": _clean(fields[1]) if len(fields) > 1 else "",
                    "source": _clean(fields[2]) if len(fields) > 2 else "",
                    "lapses": r["lapses"],
                    "state": "due" if r["type"] != 0 else "new",
                }
                if not item["question"] or not item["answer"]:
                    continue
                if _is_due(r["type"], r["due"], today, now):
                    pool_due.append(item)
                elif r["type"] == 0:
                    pool_new.append(item)
        finally:
            con.close()

    if not mix:
        pool_due.sort(key=lambda c: -c["lapses"])
        picked = pool_due[:limit]
        if include_new and len(picked) < limit:
            rnd.shuffle(pool_new)
            picked += pool_new[: limit - len(picked)]
        return picked

    # 混ぜるのは **並べ替えではなく選抜の時点**でやる。
    # 先につまずき順で上位 n 枚を取ってから並べ替えると、たまたま1科目が
    # 上位を占めたときに全部同じ科目になる(実際そうなった)。
    picked = _round_robin(pool_due, limit, rnd)
    if include_new and len(picked) < limit:
        picked += _round_robin(pool_new, limit - len(picked), rnd, shuffle_within=True)
    return picked


def _round_robin(pool: list[dict], limit: int, rnd: random.Random,
                 shuffle_within: bool = False) -> list[dict]:
    """デッキごとの列を作り、順に1枚ずつ取って limit 枚まで埋める。

    これがインターリービングの実装。連続する2問がなるべく違う科目になる。
    列の中の順番は、既習カードは「つまずいた回数が多い順」、
    未着手カードはランダム(どれから始めても同じなので偏らせない)。
    """
    if limit <= 0 or not pool:
        return []
    buckets: dict[str, list[dict]] = {}
    for c in pool:
        buckets.setdefault(c["deck"], []).append(c)
    for k in buckets:
        if shuffle_within:
            rnd.shuffle(buckets[k])
        else:
            buckets[k].sort(key=lambda c: -c["lapses"])
    order = list(buckets)
    rnd.shuffle(order)

    out: list[dict] = []
    while len(out) < limit and any(buckets[k] for k in order):
        for k in order:
            if len(out) >= limit:
                break
            if buckets[k]:
                out.append(buckets[k].pop(0))
    return out


# --- 実施日の記録 ------------------------------------------------------------

def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 壊れていたら無かったことにする
        return {}


def record_drill(n_asked: int, n_wrong: int) -> dict:
    """/drill を実施した事実だけを残す。

    Anki の DB には書かない。ここに残すのは「いつやったか」であって成績ではない
    (点数を手で管理する仕組みは必ず廃れる)。ダッシュボードの
    「n 日実施していない」判定だけがこれを読む。
    """
    st = load_state()
    today = dt.date.today().isoformat()
    st["last_drill"] = today
    hist = st.setdefault("history", [])
    hist.append({"date": today, "asked": n_asked, "wrong": n_wrong})
    st["history"] = hist[-60:]
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE)
    return st


# --- 表示 --------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Anki の学習実績を読み取り専用で測る")
    ap.add_argument("--json", action="store_true", help="機械可読で出す")
    ap.add_argument("--due", action="store_true", help="出題するカードを返す")
    ap.add_argument("--limit", type=int, default=10, help="--due の枚数")
    ap.add_argument("--no-mix", action="store_true", help="科目を混ぜない")
    ap.add_argument("--no-new", action="store_true", help="新規カードで埋めない")
    ap.add_argument("--record", nargs=2, metavar=("ASKED", "WRONG"),
                    help="/drill の実施を記録する")
    args = ap.parse_args()

    if args.record:
        st = record_drill(int(args.record[0]), int(args.record[1]))
        print(json.dumps(st["history"][-1], ensure_ascii=False))
        return 0

    if args.due:
        cards = due_cards(limit=args.limit, mix=not args.no_mix,
                          include_new=not args.no_new)
        print(json.dumps(cards, ensure_ascii=False, indent=2))
        return 0

    r = analyze()
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    if not r["available"]:
        print(f"Anki の実績を読めない: {r['reason']}")
        return 0

    c = r["counts"]
    print(f"■ 想起の状態({r['today']})")
    print(f"  期限切れ {c['due']} 枚 / 未着手 {c['new']} 枚 / 学習中 {c['learning']} 枚"
          f"(全 {c['total']} 枚)")
    if r["last_recall"]:
        print(f"  最後に思い出した日: {r['last_recall']}({r['stale_days']} 日前)"
              f" / 直近7日で {r['days_studied_7']} 日実施")
    else:
        print("  レビュー履歴なし")
    if r["accuracy"] is not None:
        print(f"  累計 {r['reviews_total']} 回 / 一発正答率 {r['accuracy']:.0%}")

    print("\n■ デッキ別(期限切れの多い順)")
    for name, d in r["per_deck"].items():
        if d["total"] == 0:
            continue
        print(f"  {name:<28} 期限 {d['due']:>3} / 未着手 {d['new']:>3} / 計 {d['total']:>3}")

    if r["struggling"]:
        print("\n■ 詰まっている論点(取りこぼした回数順)")
        for s in r["struggling"]:
            print(f"  ×{s['lapses']} [{s['deck']}] {s['question'][:44]}"
                  f"  ← {s['source']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
