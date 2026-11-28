import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from . import takeout

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # HEIC 크기/EXIF만 못 읽을 뿐 나머지는 동작
    pass

EXIF_IFD = 0x8769
EXIF_DATETIME_ORIGINAL = 36867


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _image_info(path: Path):
    """(width, height, EXIF 촬영 시각 epoch 또는 None)"""
    try:
        with Image.open(path) as im:
            width, height = im.size
            ts = None
            raw = im.getexif().get_ifd(EXIF_IFD).get(EXIF_DATETIME_ORIGINAL)
            if raw:
                try:
                    ts = int(time.mktime(time.strptime(str(raw)[:19], "%Y:%m:%d %H:%M:%S")))
                except (ValueError, OverflowError):
                    pass
            return width, height, ts
    except Exception:
        return None, None, None


def _process(root: Path, media: Path, sidecar):
    st = media.stat()
    ext = media.suffix.lower()
    kind = "photo" if ext in takeout.PHOTO_EXT else "video"
    sha = _sha256(media)
    width = height = exif_ts = None
    if kind == "photo":
        width, height, exif_ts = _image_info(media)
    meta = takeout.read_sidecar(sidecar) if sidecar else None
    taken_ts, taken_src = (meta["taken_ts"], "sidecar") if meta and meta["taken_ts"] else (exif_ts, "exif" if exif_ts else None)
    url = meta["url"] if meta else None
    return {
        "path": media.relative_to(root).as_posix(),
        "folder": media.parent.name,
        "name": media.name,
        "ext": ext,
        "kind": kind,
        "size": st.st_size,
        "mtime": st.st_mtime,
        "sha256": sha,
        "width": width,
        "height": height,
        "taken_ts": taken_ts,
        "taken_src": taken_src,
        "lat": meta["lat"] if meta else None,
        "lon": meta["lon"] if meta else None,
        "url": url,
        "sidecar": sidecar.relative_to(root).as_posix() if meta else None,
        "item_key": url or "sha:" + sha,
    }


COLUMNS = ["path", "folder", "name", "ext", "kind", "size", "mtime", "sha256", "width", "height",
           "taken_ts", "taken_src", "lat", "lon", "url", "sidecar", "item_key"]


def build_index(conn, root: Path, workers: int = 8):
    """root를 훑어 DB를 갱신한다. 크기와 수정 시각이 같은 파일은 건너뛴다."""
    known = {r["path"]: (r["size"], r["mtime"]) for r in conn.execute("SELECT path, size, mtime FROM files")}
    todo, seen = [], set()
    for media, sidecar in takeout.scan(root):
        rel = media.relative_to(root).as_posix()
        seen.add(rel)
        st = media.stat()
        if known.get(rel) != (st.st_size, st.st_mtime):
            todo.append((media, sidecar))

    sql = (f"INSERT INTO files ({','.join(COLUMNS)}) VALUES ({','.join(':' + c for c in COLUMNS)}) "
           f"ON CONFLICT(path) DO UPDATE SET {','.join(f'{c}=excluded.{c}' for c in COLUMNS if c != 'path')}")
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(lambda a: _process(root, *a), todo):
            conn.execute(sql, row)
            done += 1
            if done % 200 == 0:
                conn.commit()
                print(f"  {done}/{len(todo)}", flush=True)

    gone = [(p,) for p in known if p not in seen]
    conn.executemany("DELETE FROM files WHERE path = ?", gone)
    conn.commit()
    return {"scanned": len(seen), "indexed": done, "skipped": len(seen) - done, "removed": len(gone)}
