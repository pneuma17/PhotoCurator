"""검토에서 제외하지 않은 사진만 업로드용 폴더로 복사한다. 원본은 건드리지 않는다."""
import json
import shutil
from pathlib import Path


def copy_keepers(conn, root: Path, decisions: Path, dest: Path):
    excluded = {it["item_key"] for it in json.loads(decisions.read_text(encoding="utf-8"))}
    # 동영상은 검토 페이지에 나오지 않으므로, 다른 곳에 같은 파일이 있으면 자동으로 제외한다
    excluded |= {r[0] for r in conn.execute(
        "SELECT o.item_key FROM overlap o JOIN files f USING (item_key) WHERE o.kind = 'exact' AND f.kind = 'video'")}
    rows = conn.execute("SELECT item_key, MIN(path) path, size FROM files GROUP BY item_key ORDER BY path").fetchall()
    keep = [r for r in rows if r["item_key"] not in excluded]
    copied = skipped = 0
    for n, r in enumerate(keep, 1):
        src, dst = root / r["path"], dest / r["path"]
        if dst.exists() and dst.stat().st_size == r["size"]:
            skipped += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
        if n % 200 == 0:
            print(f"  {n}/{len(keep)}", flush=True)
    return {"total": len(rows), "excluded": len(rows) - len(keep), "copied": copied, "skipped": skipped,
            "bytes": sum(r["size"] for r in keep)}
