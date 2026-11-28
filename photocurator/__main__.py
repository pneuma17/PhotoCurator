"""사용법: python -I -m photocurator <extract|index|stats|dupes>"""
import argparse
import sys
import zipfile
from pathlib import Path

from . import db, indexer, takeout

PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_ZIPS = PROJECT / "takeout"
DEFAULT_ROOT = PROJECT / "takeout" / "extracted"
DEFAULT_DB = PROJECT / "data" / "photos.db"


def cmd_extract(args):
    zips = sorted(args.zips.glob("*.zip"))
    if not zips:
        sys.exit(f"zip 파일이 없습니다: {args.zips}")
    args.root.mkdir(parents=True, exist_ok=True)
    for z in zips:
        print(f"압축 해제: {z.name}")
        with zipfile.ZipFile(z) as zf:
            zf.extractall(args.root)
    print(f"완료 -> {args.root}")


def cmd_index(args):
    if not args.root.is_dir():
        sys.exit(f"폴더가 없습니다: {args.root} (먼저 extract 를 실행하세요)")
    conn = db.connect(args.db)
    result = indexer.build_index(conn, args.root)
    print("스캔 {scanned}개 / 신규·변경 {indexed}개 / 건너뜀 {skipped}개 / 삭제됨 {removed}개".format(**result))


def _gb(n):
    return f"{(n or 0) / 1e9:.2f} GB"


def cmd_stats(args):
    conn = db.connect(args.db)
    one = lambda sql: conn.execute(sql).fetchone()
    files, size = one("SELECT COUNT(*), SUM(size) FROM files")
    if not files:
        sys.exit("인덱스가 비어 있습니다. 먼저 index 를 실행하세요.")
    items, item_size = one("SELECT COUNT(*), SUM(size) FROM (SELECT MAX(size) AS size FROM files GROUP BY item_key)")
    print(f"파일 {files}개 ({_gb(size)}) / Google Photos 항목 {items}개 ({_gb(item_size)})")
    print("  ※ 같은 사진이 연도 폴더와 앨범 폴더에 함께 들어 있으면 파일은 여럿이지만 항목은 하나입니다.")

    no_sidecar = one("SELECT COUNT(*) FROM files WHERE sidecar IS NULL")[0]
    no_url = one("SELECT COUNT(*) FROM files WHERE url IS NULL")[0]
    no_time = one("SELECT COUNT(*) FROM files WHERE taken_ts IS NULL")[0]
    print(f"메타데이터 없음 {no_sidecar}개 / URL 없음 {no_url}개 / 촬영 시각 없음 {no_time}개")

    print("\n[종류별]")
    for r in conn.execute("SELECT kind, ext, COUNT(DISTINCT item_key) n, SUM(size) s FROM files GROUP BY kind, ext ORDER BY n DESC"):
        print(f"  {r['kind']:5} {r['ext']:6} {r['n']:6}개  {_gb(r['s'])}")

    print("\n[연도별 항목 수]")
    for r in conn.execute("SELECT strftime('%Y', taken_ts, 'unixepoch', 'localtime') y, COUNT(DISTINCT item_key) n "
                          "FROM files GROUP BY y ORDER BY y"):
        print(f"  {r['y'] or '알 수 없음'}: {r['n']}")

    albums = [r for r in conn.execute("SELECT folder, COUNT(*) n FROM files GROUP BY folder ORDER BY n DESC")
              if not takeout.is_year_folder(r["folder"])]
    print(f"\n[앨범 {len(albums)}개]")
    for r in albums[:30]:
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


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="photocurator", description="Google Photos Takeout 분석 도구")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="Takeout 압축을 푼 폴더")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("extract", help="takeout 폴더의 zip을 모두 푼다")
    p.add_argument("--zips", type=Path, default=DEFAULT_ZIPS)
    p.set_defaults(func=cmd_extract)
    sub.add_parser("index", help="미디어 파일을 해시하고 메타데이터와 함께 DB에 기록한다").set_defaults(func=cmd_index)
    sub.add_parser("stats", help="라이브러리 요약").set_defaults(func=cmd_stats)
    p = sub.add_parser("dupes", help="완전 중복(내용이 같은 서로 다른 항목) 목록")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_dupes)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
