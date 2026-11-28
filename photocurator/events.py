"""촬영 시각과 위치로 사진을 이벤트(나들이·여행·행사)로 나누고 앨범 이름 초안을 만든다."""
import math
import time
from collections import Counter

ITEMS_SQL = """
SELECT f.item_key, f.sha256, f.name, f.url, f.kind, f.taken_ts, f.lat, f.lon,
       a.sharpness, a.sha256 IS NOT NULL AS has_thumb, s.is_best
FROM files f LEFT JOIN analysis a USING (sha256) LEFT JOIN similar s USING (item_key)
WHERE f.taken_ts IS NOT NULL
GROUP BY f.item_key ORDER BY f.taken_ts, f.name
"""
FAR_KM = 30          # 집에서 이보다 멀면 '여행 중'으로 본다
NEAR_KM = 5          # 집에서 이보다 가까우면 지명을 붙이지 않는다
TRIP_GAP = 36 * 3600  # 여행 중에는 이만큼 끊겨도 같은 이벤트
BEST_PER_EVENT = 2

PROVINCES = {"Seoul": "서울", "Busan": "부산", "Daegu": "대구", "Incheon": "인천", "Gwangju": "광주",
             "Daejeon": "대전", "Ulsan": "울산", "Sejong": "세종", "Gyeonggi": "경기", "Gangwon": "강원",
             "Chungcheongbuk": "충북", "North Chungcheong": "충북", "Chungcheongnam": "충남",
             "South Chungcheong": "충남", "Jeollabuk": "전북", "North Jeolla": "전북", "Jeollanam": "전남",
             "South Jeolla": "전남", "Gyeongsangbuk": "경북", "North Gyeongsang": "경북",
             "Gyeongsangnam": "경남", "South Gyeongsang": "경남", "Jeju": "제주"}


def _km(a, b):
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371 * math.hypot(x, math.radians(b[0] - a[0]))


def _place_names(points):
    """좌표 -> 지명. PC에 내장된 지명 데이터만 쓰며 좌표를 외부로 보내지 않는다."""
    if not points:
        return {}
    try:
        import reverse_geocoder as rg
    except ImportError:
        return {}
    out = {}
    for p, r in zip(points, rg.search(points, mode=1, verbose=False)):
        if r["cc"] == "KR":
            province = next((ko for en, ko in PROVINCES.items() if r["admin1"].startswith(en)), r["admin1"])
            town = r["name"].removesuffix("-si").removesuffix("-gun")
            out[p] = province if town == r["admin1"] else f"{province} {town}"
        else:
            out[p] = f"{r['name']} ({r['cc']})"
    return out


def build(conn, excluded, min_size: int, gap_hours: float):
    rows = [dict(r) for r in conn.execute(ITEMS_SQL) if r["item_key"] not in excluded]
    if not rows:
        return [], 0
    cells = Counter((round(r["lat"], 2), round(r["lon"], 2)) for r in rows if r["lat"])
    home = cells.most_common(1)[0][0] if cells else None
    dist = lambda r: _km(home, (r["lat"], r["lon"])) if home and r["lat"] else None
    far = lambda r: (dist(r) or 0) > FAR_KM

    groups, cur = [], [rows[0]]
    for a, b in zip(rows, rows[1:]):
        gap = b["taken_ts"] - a["taken_ts"]
        if gap > gap_hours * 3600 and not (far(a) and far(b) and gap < TRIP_GAP):
            groups.append(cur)
            cur = []
        cur.append(b)
    groups.append(cur)
    groups = [g for g in groups if len(g) >= min_size]

    # 이벤트의 대표 위치: 집에서 가장 먼 지점 (여행지 이름을 얻기 위함)
    centers = {}
    for i, g in enumerate(groups):
        located = [r for r in g if r["lat"]]
        if located:
            r = max(located, key=dist)
            if dist(r) >= NEAR_KM:
                centers[i] = ((round(r["lat"], 3), round(r["lon"], 3)), dist(r))
    names = _place_names(sorted({c for c, _ in centers.values()}))

    events = []
    for i, g in enumerate(groups):
        start, end = g[0]["taken_ts"], g[-1]["taken_ts"]
        center, km = centers.get(i, (None, None))
        place = names.get(center, "")
        days = (time.localtime(end).tm_yday - time.localtime(start).tm_yday) % 365 + 1
        photos = [r for r in g if r["has_thumb"]]
        # 베스트 후보: 유사 묶음에서 밀려난 사진을 빼고 가장 선명한 것
        ranked = sorted((r for r in photos if r["is_best"] != 0), key=lambda r: -r["sharpness"])
        best = {r["item_key"] for r in ranked[:BEST_PER_EVENT]}
        events.append({
            "id": str(start), "year": time.strftime("%Y", time.localtime(start)),
            "title": (time.strftime("%Y-%m", time.localtime(start)) + " " + place).strip(),
            "start": time.strftime("%Y-%m-%d %H:%M", time.localtime(start)),
            "end": time.strftime("%Y-%m-%d %H:%M" if days > 1 else "%H:%M", time.localtime(end)),
            "days": days, "km": round(km) if km else None, "count": len(g),
            "videos": sum(1 for r in g if r["kind"] == "video"),
            "first": g[0]["url"], "last": g[-1]["url"],
            "photos": [{"k": r["item_key"], "s": r["sha256"], "n": r["name"], "u": r["url"],
                        "b": r["item_key"] in best} for r in photos],
        })
    # 이름이 같으면 한 앨범으로 합쳐지므로, 초안 단계에서는 이름이 겹치지 않게 날짜를 붙인다
    seen = Counter(e["title"] for e in events)
    for e in events:
        placeless = len(e["title"]) == 7
        if placeless or seen[e["title"]] > 1:
            e["title"] += (" 이름없음 " if placeless else " ") + e["start"][8:10] + "일"
    return events, len(rows)
