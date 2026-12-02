"""사용법: python -I -m photocurator [--lib 이름] <명령>

라이브러리(--lib)는 사진 보관처 하나를 뜻하며 data/<이름>/ 에 따로 기록된다.
  google (기본): Google Takeout으로 받은 사진
  그 밖의 이름: PC 폴더의 사진 (처음 index 할 때 --root 로 폴더 지정)
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

from . import db, indexer, takeout

PROJECT = Path(__file__).resolve().parent.parent
DATA = PROJECT / "data"
TAKEOUT_ZIPS = PROJECT / "takeout"
TAKEOUT_ROOT = PROJECT / "takeout" / "extracted"


def _root(conn, args) -> Path:
    """사진 폴더: --root > 지난번에 쓴 폴더 > (google이면) Takeout 기본 위치."""
    if args.root:
        return args.root.resolve()
    row = conn.execute("SELECT value FROM meta WHERE key = 'root'").fetchone()
    if row:
        return Path(row["value"])
    if args.lib == "google":
        return TAKEOUT_ROOT
    sys.exit(f"'{args.lib}' 라이브러리의 사진 폴더를 모릅니다. index 명령에 --root <폴더> 를 지정하세요.")


def _other(args, name):
    path = DATA / name / "photos.db"
    if name == args.lib or not path.exists():
        sys.exit(f"비교할 라이브러리가 없습니다: {name} (먼저 --lib {name} 으로 index, analyze 를 실행하세요)")
    return db.connect(path)


def cmd_extract(args):
    zips = sorted(TAKEOUT_ZIPS.glob("*.zip"))
    if not zips:
        sys.exit(f"zip 파일이 없습니다: {TAKEOUT_ZIPS}")
    TAKEOUT_ROOT.mkdir(parents=True, exist_ok=True)
    for z in zips:
        print(f"압축 해제: {z.name}")
        with zipfile.ZipFile(z) as zf:
            zf.extractall(TAKEOUT_ROOT)
    print(f"완료 -> {TAKEOUT_ROOT}")


def cmd_index(args):
    conn = db.connect(args.db)
    root = _root(conn, args)
    if not root.is_dir():
        sys.exit(f"폴더가 없습니다: {root}")
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('root', ?)", (str(root),))
    conn.commit()
    if args.include:
        missing = [n for n in args.include if not (root / n).is_dir()]
        if missing:
            sys.exit(f"폴더가 없습니다: {', '.join(missing)}")
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('include', ?)", (json.dumps(args.include, ensure_ascii=False),))
        conn.commit()
    row = conn.execute("SELECT value FROM meta WHERE key = 'include'").fetchone()
    include = json.loads(row["value"]) if row else None
    print(f"[{args.lib}] {root}" + (f" (하위 폴더: {', '.join(include)})" if include else ""))
    result = indexer.build_index(conn, root, include=include)
    print("스캔 {scanned}개 / 신규·변경 {indexed}개 / 건너뜀 {skipped}개 / 삭제됨 {removed}개".format(**result))
    if result["merged"]:
        print(f"앨범에만 있는 사본 {result['merged']}개를 라이브러리 원본과 같은 항목으로 합쳤습니다.")


def _gb(n):
    return f"{(n or 0) / 1e9:.2f} GB"


def cmd_stats(args):
    conn = db.connect(args.db)
    one = lambda sql: conn.execute(sql).fetchone()
    files, size = one("SELECT COUNT(*), SUM(size) FROM files")
    if not files:
        sys.exit("인덱스가 비어 있습니다. 먼저 index 를 실행하세요.")
    items, item_size = one("SELECT COUNT(*), SUM(size) FROM (SELECT MAX(size) AS size FROM files GROUP BY item_key)")
    print(f"[{args.lib}] 파일 {files}개 ({_gb(size)}) / 서로 다른 항목 {items}개 ({_gb(item_size)})")

    no_sidecar = one("SELECT COUNT(*) FROM files WHERE sidecar IS NULL")[0]
    no_url = one("SELECT COUNT(*) FROM files WHERE url IS NULL")[0]
    no_time = one("SELECT COUNT(*) FROM files WHERE taken_ts IS NULL")[0]
    print(f"Takeout 메타데이터 없음 {no_sidecar}개 / URL 없음 {no_url}개 / 촬영 시각 없음 {no_time}개")

    print("\n[종류별]")
    for r in conn.execute("SELECT kind, ext, COUNT(DISTINCT item_key) n, SUM(size) s FROM files GROUP BY kind, ext ORDER BY n DESC"):
        print(f"  {r['kind']:5} {r['ext']:6} {r['n']:6}개  {_gb(r['s'])}")

    print("\n[연도별 항목 수]")
    for r in conn.execute("SELECT strftime('%Y', taken_ts, 'unixepoch', 'localtime') y, COUNT(DISTINCT item_key) n "
                          "FROM files GROUP BY y ORDER BY y"):
        print(f"  {r['y'] or '알 수 없음'}: {r['n']}")

    folders = [r for r in conn.execute("SELECT folder, COUNT(*) n FROM files GROUP BY folder ORDER BY n DESC")
               if not takeout.is_year_folder(r["folder"])]
    print(f"\n[앨범·폴더 {len(folders)}개]")
    for r in folders[:30]:
        print(f"  {r['folder']}: {r['n']}")

    groups, extra, waste = _dupe_summary(conn)
    print(f"\n[완전 중복] {groups}개 그룹, 지울 수 있는 항목 {extra}개 ({_gb(waste)})")


DUPE_SQL = """
SELECT sha256, COUNT(DISTINCT item_key) n, MAX(size) size FROM files
GROUP BY sha256 HAVING n > 1 ORDER BY size * (n - 1) DESC
"""


def _dupe_summary(conn):
    rows = conn.execute(DUPE_SQL).fetchall()
    return len(rows), sum(r["n"] - 1 for r in rows), sum(r["size"] * (r["n"] - 1) for r in rows)


def cmd_dupes(args):
    conn = db.connect(args.db)
    rows = conn.execute(DUPE_SQL).fetchall()
    groups, extra, waste = _dupe_summary(conn)
    print(f"완전 중복 {groups}개 그룹, 지울 수 있는 항목 {extra}개 ({_gb(waste)})\n")
    for r in rows[: args.limit]:
        print(f"{r['sha256'][:12]}  {r['n']}개 항목  {r['size'] / 1e6:.1f} MB")
        for f in conn.execute("SELECT path, url FROM files WHERE sha256 = ? ORDER BY path", (r["sha256"],)):
            print(f"    {f['path']}\n      {f['url'] or '(URL 없음)'}")


def cmd_analyze(args):
    from . import analyze

    conn = db.connect(args.db)
    done, device = analyze.analyze(conn, _root(conn, args), args.dir / "thumbs")
    print(f"분석 완료: {done}장 (장치: {device})")


def cmd_group(args):
    from . import grouping

    conn = db.connect(args.db)
    total, groups = grouping.build_groups(conn, args.threshold, args.window)
    in_groups = sum(len(g) for g in groups)
    print(f"사진 {total}장 중 {in_groups}장이 {len(groups)}개 그룹으로 묶임 -> 삭제 후보 {in_groups - len(groups)}장")
    _write_review(conn, args)


def cmd_junk(args):
    from . import junk

    conn = db.connect(args.db)
    junk.classify(conn, args.min_prob, args.dark, args.blurry)
    for r in conn.execute("SELECT reason, COUNT(*) n FROM junk GROUP BY reason ORDER BY n DESC"):
        print(f"  {junk.KOREAN[r['reason']]}: {r['n']}장")
    _write_review(conn, args)


def cmd_overlap(args):
    from . import overlap

    conn = db.connect(args.db)
    counts = overlap.find(conn, _other(args, args.other))
    print(f"[{args.lib}] 사진 중 '{args.other}'에 이미 있는 것: 같은 파일 {counts['exact']}개, "
          f"같은 사진의 다른 화질 {counts['similar']}개")
    _write_review(conn, args)


def cmd_export(args):
    from . import export

    conn = db.connect(args.db)
    decisions = args.decisions or args.dir / "decisions.json"
    if not decisions.exists():
        sys.exit(f"제외 목록이 없습니다: {decisions}\n검토 페이지에서 내보낸 decisions.json 을 이 위치에 두세요. "
                 "(제외할 사진이 없어도 검토 페이지에서 한 번 내보내야 합니다)")
    r = export.copy_keepers(conn, _root(conn, args), decisions, args.dest.resolve())
    print(f"전체 {r['total']}개 중 제외 {r['excluded']}개 -> 유지 {r['total'] - r['excluded']}개 ({_gb(r['bytes'])})")
    print(f"복사 {r['copied']}개, 이미 있어 건너뜀 {r['skipped']}개 -> {args.dest.resolve()}")


def cmd_albums(args):
    from . import albums, events

    conn = db.connect(args.db)
    decisions = args.dir / "decisions.json"
    excluded = set()
    if decisions.exists():
        excluded = {it["item_key"] for it in json.loads(decisions.read_text(encoding="utf-8"))}
        print(f"삭제 목록의 {len(excluded)}장은 제외하고 계산합니다.")
    found, total = events.build(conn, excluded, args.min_size, args.gap_hours)
    covered = sum(e["count"] for e in found)
    print(f"항목 {total}개 중 {covered}개({covered * 100 // max(total, 1)}%)가 이벤트 {len(found)}개에 속함")
    for e in found:
        print(f"  {e['title']:28} {e['start']} ~ {e['end']}  {e['count']}개")
    out = args.dir / "albums.html"
    albums.write(out, args.lib, found, total)
    print(f"앨범 작업 페이지: {out}")


def cmd_videos(args):
    from . import videos

    conn = db.connect(args.db)
    root = _root(conn, args)
    out_dir = args.dir / "vreview"
    probe_path = args.dir / "probe.json"
    if not probe_path.exists():
        sys.exit(f"동영상 측정 결과가 없습니다: {probe_path}")
    probe = [d for d in json.loads(probe_path.read_text(encoding="utf-8")) if "err" not in d and d.get("dur")]
    signals = videos.build_signals(probe, root, out_dir)
    converted = {}
    manifest = args.dir / "video-archive" / "manifest.jsonl"
    if manifest.exists():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r["status"] != "failed":
                converted[r["path"]] = r
    other = DATA / args.other / "photos.db"
    in_other = {r[0] for r in db.connect(other).execute("SELECT sha256 FROM files")} if other.exists() else set()
    items = videos.assemble(probe, signals, root, converted, in_other)
    out = videos.write(out_dir, args.lib, items, root, PROJECT)
    drop = sum(1 for it in items if it["drop_why"])
    print(f"동영상 {len(items)}개, 이벤트 {items[-1]['event'] + 1}개, 근접 묶음에 속한 것 {sum(1 for it in items if it['cluster_n'] > 1)}개, "
          f"버림 추천 {drop}개, 올림 후보 {sum(1 for it in items if it['cand'])}개, 변환 완료 {sum(1 for it in items if it['converted'])}개")
    print(f"검토 페이지: {out}")


def cmd_picks(args):
    from . import picks

    conn = db.connect(args.db)
    items, auto_drop = picks.build(conn)
    out = picks.write(args.dir / "picks" / "picks.html", args.lib, items, auto_drop, _root(conn, args), args.budget)
    cands = sum(1 for it in items if it["r"] >= 0)
    print(f"사진 {len(items) + len(auto_drop)}장: 자동 버림 {len(auto_drop)}장, 유사 묶음의 대표가 아닌 것 {len(items) - cands}장, "
          f"올림 후보 {cands}장, 이벤트 {items[-1]['e'] + 1}개")
    print(f"추천 페이지: {out}")


def cmd_delete(args):
    from . import delete

    decisions = args.decisions or args.dir / "decisions.json"
    if not decisions.exists():
        sys.exit(f"삭제 목록이 없습니다: {decisions}\n검토 페이지에서 '목록 내보내기'로 받은 파일을 이 위치에 두세요.")
    delete.run(decisions, args.dir, args.limit, args.dry_run, not args.no_verify_name, args.browser, args.port)


def _write_review(conn, args):
    from . import review

    out = args.dir / "review.html"
    n = review.write(conn, out, args.lib, _root(conn, args))
    print(f"검토 페이지: {out}\n  묶음 {n['groups']}개(제외 추천 {n['drop']}장), "
          f"의미 없는 사진 후보 {n['junk']}장, 다른 곳에 이미 있음 {n['overlap']}장")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="photocurator", description="사진 정리 도구")
    parser.add_argument("--lib", default="google", help="라이브러리 이름 (기본: google)")
    parser.add_argument("--root", type=Path, help="사진 폴더 (한 번 지정하면 기억한다)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("extract", help="takeout 폴더의 zip을 모두 푼다").set_defaults(func=cmd_extract)
    p = sub.add_parser("index", help="미디어 파일을 해시하고 메타데이터와 함께 기록한다")
    p.add_argument("--include", nargs="+", metavar="폴더", help="사진 폴더 바로 아래에서 이 폴더들만 훑는다 (한 번 지정하면 기억한다)")
    p.set_defaults(func=cmd_index)
    sub.add_parser("stats", help="라이브러리 요약").set_defaults(func=cmd_stats)
    p = sub.add_parser("dupes", help="완전 중복(내용이 같은 서로 다른 항목) 목록")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_dupes)
    sub.add_parser("analyze", help="사진 임베딩·화질 지표·썸네일 계산").set_defaults(func=cmd_analyze)
    p = sub.add_parser("group", help="유사 사진을 묶고 best 1장을 골라 검토 페이지를 만든다")
    p.add_argument("--threshold", type=float, default=0.90, help="임베딩 유사도 기준 (높을수록 엄격)")
    p.add_argument("--window", type=int, default=120, help="같은 묶음으로 볼 최대 촬영 간격(초)")
    p.set_defaults(func=cmd_group)
    p = sub.add_parser("junk", help="스크린샷·문서·오촬영 등 의미 없는 사진 후보를 찾는다")
    p.add_argument("--min-prob", type=float, default=0.8, help="분류 확률 기준")
    p.add_argument("--dark", type=float, default=0.05, help="이 밝기 미만이면 후보 (0~1)")
    p.add_argument("--blurry", type=float, default=20, help="이 선명도 미만이면 후보")
    p.set_defaults(func=cmd_junk)
    p = sub.add_parser("overlap", help="다른 라이브러리에 이미 있는 사진을 찾는다")
    p.add_argument("other", nargs="?", default="google", help="비교할 라이브러리 (기본: google)")
    p.set_defaults(func=cmd_overlap)
    p = sub.add_parser("export", help="제외하지 않은 사진만 업로드용 폴더로 복사한다")
    p.add_argument("dest", type=Path, help="복사할 폴더")
    p.add_argument("--decisions", type=Path, help="제외 목록 파일 (기본: data/<lib>/decisions.json)")
    p.set_defaults(func=cmd_export)
    p = sub.add_parser("albums", help="사진을 이벤트로 나눠 앨범 이름 초안과 작업 페이지를 만든다")
    p.add_argument("--min-size", type=int, default=8, help="이벤트로 볼 최소 항목 수")
    p.add_argument("--gap-hours", type=float, default=6, help="이만큼 촬영이 끊기면 다른 이벤트")
    p.set_defaults(func=cmd_albums)
    p = sub.add_parser("picks", help="올릴 사진을 추천하고 이벤트별 확인 페이지를 쓴다")
    p.add_argument("--budget", type=float, default=1.0, help="Google에 올릴 사진의 기본 예산 GB (화면에서 바꿀 수 있다)")
    p.set_defaults(func=cmd_picks)
    p = sub.add_parser("videos", help="동영상 장면 띠와 추천을 만들고 검토 페이지를 쓴다")
    p.add_argument("--other", default="google", help="이미 있는지 대조할 라이브러리 (기본: google)")
    p.set_defaults(func=cmd_videos)
    p = sub.add_parser("delete", help="삭제 목록의 사진을 Google Photos 휴지통으로 보낸다 (브라우저 자동화)")
    p.add_argument("--decisions", type=Path, help="삭제 목록 파일 (기본: data/<lib>/decisions.json)")
    p.add_argument("--dry-run", action="store_true", help="사진을 열어 확인만 하고 삭제하지 않는다")
    p.add_argument("--limit", type=int, help="이번 실행에서 처리할 최대 장수")
    p.add_argument("--no-verify-name", action="store_true", help="파일명 대조를 생략한다")
    p.add_argument("--browser", help="Chrome/Edge 실행 파일 경로")
    p.add_argument("--port", type=int, default=9333)
    p.set_defaults(func=cmd_delete)

    args = parser.parse_args()
    args.dir = DATA / args.lib
    args.db = args.dir / "photos.db"
    args.func(args)


if __name__ == "__main__":
    main()
