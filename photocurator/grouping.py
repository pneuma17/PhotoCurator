"""비슷한 시각에 찍힌 비슷한 사진을 묶고 그룹마다 best 1장을 고른다."""
import numpy as np

ITEMS_SQL = """
SELECT f.item_key, f.sha256, MIN(f.path) path, f.name, f.url, f.taken_ts, f.width, f.height, f.size,
       a.emb, a.sharpness, a.brightness, a.clip_lo, a.clip_hi
FROM files f JOIN analysis a USING (sha256)
WHERE f.kind = 'photo' AND f.taken_ts IS NOT NULL
GROUP BY f.item_key ORDER BY f.taken_ts, f.name
"""


def load_items(conn):
    items = [dict(r) for r in conn.execute(ITEMS_SQL)]
    for it in items:
        it["emb"] = np.frombuffer(it["emb"], dtype=np.float32)
    return items


def _score(it, group):
    """그룹 안에서의 상대 점수 (0~1). 선명도 위주, 해상도와 노출을 보조로 본다."""
    sharp = it["sharpness"] / max(g["sharpness"] for g in group)
    pixels = (it["width"] or 0) * (it["height"] or 0)
    res = pixels / max(max((g["width"] or 0) * (g["height"] or 0) for g in group), 1)
    exposure = 1.0 - min(1.0, abs(it["brightness"] - 0.45) * 1.5 + it["clip_lo"] + it["clip_hi"])
    return 0.6 * sharp + 0.2 * res + 0.2 * exposure


def build_groups(conn, threshold: float, window: int):
    """window초 이내에 찍혔고 임베딩 유사도가 threshold 이상인 사진을 연쇄적으로 묶는다."""
    items = load_items(conn)
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, it in enumerate(items):
        j = i - 1
        while j >= 0 and it["taken_ts"] - items[j]["taken_ts"] <= window:
            if float(it["emb"] @ items[j]["emb"]) >= threshold:
                parent[find(i)] = find(j)
            j -= 1

    groups = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)
    groups = [g for g in groups.values() if len(g) > 1]

    conn.execute("DELETE FROM similar")
    for gid, group in enumerate(groups, 1):
        scored = sorted(((_score(it, group), it) for it in group), key=lambda x: -x[0])
        conn.executemany("INSERT INTO similar VALUES (?,?,?,?)",
                         [(it["item_key"], gid, s, int(n == 0)) for n, (s, it) in enumerate(scored)])
    conn.commit()
    return len(items), groups
