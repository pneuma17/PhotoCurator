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
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
