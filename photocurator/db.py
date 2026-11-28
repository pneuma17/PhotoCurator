import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,   -- 추출 폴더 기준 상대 경로
    folder      TEXT NOT NULL,          -- Takeout 폴더명 (연도 폴더 또는 앨범명)
    name        TEXT NOT NULL,
    ext         TEXT NOT NULL,
    kind        TEXT NOT NULL,          -- photo | video
    size        INTEGER NOT NULL,
    mtime       REAL NOT NULL,
    sha256      TEXT NOT NULL,
    width       INTEGER,
    height      INTEGER,
    taken_ts    INTEGER,                -- 촬영 시각 (UTC epoch)
    taken_src   TEXT,                   -- sidecar | exif
    lat         REAL,
    lon         REAL,
    url         TEXT,                   -- Google Photos 항목 URL
    sidecar     TEXT,                   -- 매칭된 메타데이터 JSON 상대 경로
    item_key    TEXT NOT NULL           -- Google Photos 항목 식별자 (url, 없으면 sha256)
);
CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256);
CREATE INDEX IF NOT EXISTS idx_files_item ON files(item_key);
CREATE INDEX IF NOT EXISTS idx_files_taken ON files(taken_ts);

-- 사진 내용 분석 결과 (내용이 같으면 한 번만 계산)
CREATE TABLE IF NOT EXISTS analysis (
    sha256      TEXT PRIMARY KEY,
    emb         BLOB NOT NULL,          -- CLIP 임베딩 (float32, 정규화됨)
    sharpness   REAL NOT NULL,          -- 라플라시안 분산 (긴 변 1024px 기준)
    brightness  REAL NOT NULL,          -- 0~1
    clip_lo     REAL NOT NULL,          -- 거의 검은 픽셀 비율
    clip_hi     REAL NOT NULL           -- 거의 흰 픽셀 비율
);

-- 의미 없는 사진 후보 (junk 명령이 매번 새로 만든다)
CREATE TABLE IF NOT EXISTS junk (
    sha256      TEXT PRIMARY KEY,
    reason      TEXT NOT NULL,          -- screenshot | document | accident | dark | blurry
    value       REAL NOT NULL           -- 분류 확률 또는 해당 화질 지표 값
);

-- 라이브러리 설정 (사진 폴더 위치 등)
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- 다른 라이브러리에 이미 있는 사진 (overlap 명령이 매번 새로 만든다)
CREATE TABLE IF NOT EXISTS overlap (
    item_key    TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,          -- exact (같은 파일) | similar (같은 사진의 다른 화질)
    sim         REAL NOT NULL,
    other_url   TEXT
);

-- 유사 사진 묶음 (group 명령이 매번 새로 만든다)
CREATE TABLE IF NOT EXISTS similar (
    item_key    TEXT PRIMARY KEY,
    group_id    INTEGER NOT NULL,
    score       REAL NOT NULL,
    is_best     INTEGER NOT NULL
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
