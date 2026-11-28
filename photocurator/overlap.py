"""이 라이브러리의 사진 중 다른 라이브러리(예: Google Photos)에 이미 있는 것을 찾는다."""
import numpy as np

# 같은 사진을 다시 압축한 사본은 임베딩이 거의 같다. 연사의 다른 컷을 같은 사진으로
# 오인하지 않도록, 촬영 시각이 일치할 때만 기준을 조금 낮춘다.
SIM_ALONE = 0.985
SIM_WITH_TIME = 0.95
TIME_TOLERANCE = 2

OTHER_SQL = """
SELECT f.item_key, f.sha256, f.url, f.taken_ts, a.emb
FROM files f LEFT JOIN analysis a USING (sha256) GROUP BY f.item_key
"""
MINE_SQL = OTHER_SQL


def find(conn, other_conn):
    others = other_conn.execute(OTHER_SQL).fetchall()
    by_sha = {r["sha256"]: r for r in others}
    with_emb = [r for r in others if r["emb"]]
    other_emb = np.stack([np.frombuffer(r["emb"], dtype=np.float32) for r in with_emb]) if with_emb else None
    other_ts = np.array([r["taken_ts"] if r["taken_ts"] is not None else -1 for r in with_emb], dtype=np.int64)

    found = []
    for r in conn.execute(MINE_SQL).fetchall():
        hit = by_sha.get(r["sha256"])
        if hit:
            found.append((r["item_key"], "exact", 1.0, hit["url"]))
            continue
        if not r["emb"] or other_emb is None:
            continue
        sims = other_emb @ np.frombuffer(r["emb"], dtype=np.float32)
        best = int(sims.argmax())
        if sims[best] >= SIM_ALONE:
            found.append((r["item_key"], "similar", float(sims[best]), with_emb[best]["url"]))
        elif r["taken_ts"] is not None:
            # 해외에서 찍은 사진은 EXIF 시각이 시간대만큼 어긋나므로 15분 단위 차이는 같은 시각으로 본다
            dt = other_ts - r["taken_ts"]
            off = np.abs(dt) % 900
            same_time = ((np.minimum(off, 900 - off) <= TIME_TOLERANCE) & (np.abs(dt) <= 14 * 3600 + TIME_TOLERANCE)
                         & (other_ts >= 0) & (sims >= SIM_WITH_TIME))
            if same_time.any():
                best = int(np.where(same_time, sims, -1).argmax())
                found.append((r["item_key"], "similar", float(sims[best]), with_emb[best]["url"]))

    conn.execute("DELETE FROM overlap")
    conn.executemany("INSERT INTO overlap VALUES (?,?,?,?)", found)
    conn.commit()
    return {k: sum(1 for f in found if f[1] == k) for k in ("exact", "similar")}
