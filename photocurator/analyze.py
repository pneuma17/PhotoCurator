"""사진 내용 분석: CLIP 임베딩, 화질 지표, 썸네일 생성."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from . import indexer  # noqa: F401  (HEIC 지원 등록)

MODEL = ("ViT-B-32", "laion2b_s34b_b79k")
THUMB_SIZE = 480
QUALITY_SIZE = 1024


def _quality(im: Image.Image):
    g = im.convert("L")
    g.thumbnail((QUALITY_SIZE, QUALITY_SIZE))
    a = np.asarray(g, dtype=np.float32)
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    return float(lap.var()), float(a.mean() / 255), float((a < 8).mean()), float((a > 247).mean())


def _load(path: Path, thumb_path: Path, preprocess):
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
        if not thumb_path.exists():
            t = im.copy()
            t.thumbnail((THUMB_SIZE, THUMB_SIZE))
            t.save(thumb_path, "JPEG", quality=80)
        return preprocess(im), _quality(im)
    except Exception as e:
        print(f"  읽기 실패: {path.name} ({e})")
        return None


def analyze(conn, root: Path, thumbs: Path, batch: int = 32):
    rows = conn.execute(
        "SELECT sha256, MIN(path) path FROM files WHERE kind = 'photo' "
        "AND sha256 NOT IN (SELECT sha256 FROM analysis) GROUP BY sha256").fetchall()
    if not rows:
        return 0, "-"
    import open_clip
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, _, preprocess = open_clip.create_model_and_transforms(MODEL[0], pretrained=MODEL[1], device=device)
    model.eval()
    thumbs.mkdir(parents=True, exist_ok=True)

    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for i in range(0, len(rows), batch):
            chunk = rows[i:i + batch]
            loaded = list(pool.map(lambda r: _load(root / r["path"], thumbs / f"{r['sha256']}.jpg", preprocess), chunk))
            ok = [(r, x) for r, x in zip(chunk, loaded) if x]
            if not ok:
                continue
            with torch.no_grad():
                emb = model.encode_image(torch.stack([x[0] for _, x in ok]).to(device)).float()
                emb = torch.nn.functional.normalize(emb, dim=-1).cpu().numpy().astype(np.float32)
            conn.executemany(
                "INSERT OR REPLACE INTO analysis VALUES (?,?,?,?,?,?)",
                [(r["sha256"], e.tobytes(), *x[1]) for (r, x), e in zip(ok, emb)])
            conn.commit()
            done += len(ok)
            print(f"  {done}/{len(rows)}", flush=True)
    return done, device
