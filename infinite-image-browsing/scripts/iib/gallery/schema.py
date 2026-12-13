"""图库数据库结构：幂等建表 + 版本迁移。

与上游 IIB 共用同一个 SQLite 文件（`iib.db`），只做加法：
新增 image_meta / album / album_image / image_rating / recycle_entry / image_fts，
并给 extra_path 补 color / kind / disabled 三列。
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

SCHEMA_VERSION = 1

_DDL = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS image_meta (
  image_id      INTEGER PRIMARY KEY,
  src_date      TEXT,            -- image.date 的副本，用于判断是否需要重解析
  taken_at      TEXT,
  taken_ts      INTEGER,
  width         INTEGER,
  height        INTEGER,
  orientation   INTEGER DEFAULT 1,
  format        TEXT,
  camera_make   TEXT,
  camera_model  TEXT,
  lens          TEXT,
  iso           INTEGER,
  f_number      REAL,
  exposure_time REAL,
  focal_length  REAL,
  gps_lat       REAL,
  gps_lon       REAL,
  has_exif      INTEGER DEFAULT 0,
  hue_bucket    INTEGER,
  palette       TEXT,
  meta_version  INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS image_meta_taken  ON image_meta(taken_ts DESC);
CREATE INDEX IF NOT EXISTS image_meta_camera ON image_meta(camera_model);
CREATE INDEX IF NOT EXISTS image_meta_hue    ON image_meta(hue_bucket);

CREATE TABLE IF NOT EXISTS album (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  parent_id      INTEGER REFERENCES album(id) ON DELETE CASCADE,
  name           TEXT NOT NULL,
  description    TEXT DEFAULT '',
  cover_image_id INTEGER,
  kind           TEXT NOT NULL DEFAULT 'manual',
  rule_json      TEXT,
  sort_order     INTEGER DEFAULT 0,
  created_at     TEXT
);
CREATE INDEX IF NOT EXISTS album_parent ON album(parent_id);

CREATE TABLE IF NOT EXISTS album_image (
  album_id INTEGER NOT NULL,
  image_id INTEGER NOT NULL,
  position INTEGER DEFAULT 0,
  added_at TEXT,
  PRIMARY KEY (album_id, image_id)
);
CREATE INDEX IF NOT EXISTS album_image_image ON album_image(image_id);

CREATE TABLE IF NOT EXISTS image_rating (
  image_id INTEGER PRIMARY KEY,
  favorite INTEGER DEFAULT 0,
  stars    INTEGER DEFAULT 0,
  rated_at TEXT
);
CREATE INDEX IF NOT EXISTS image_rating_stars ON image_rating(stars DESC);

CREATE TABLE IF NOT EXISTS recycle_entry (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  root_id      INTEGER NOT NULL,
  orig_path    TEXT NOT NULL,
  recycle_path TEXT NOT NULL UNIQUE,
  size         INTEGER DEFAULT 0,
  image_id     INTEGER,
  deleted_at   TEXT,
  payload      TEXT
);
CREATE INDEX IF NOT EXISTS recycle_deleted ON recycle_entry(deleted_at DESC);

CREATE TABLE IF NOT EXISTS api_token (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL,
  token        TEXT NOT NULL UNIQUE,
  created_at   TEXT,
  last_used_at TEXT,
  last_ip      TEXT
);
"""

_EXTRA_PATH_COLUMNS = [
    ("color", "TEXT"),
    ("kind", "TEXT"),
    ("disabled", "INTEGER DEFAULT 0"),
]

_TAG_COLUMNS = [("color", "TEXT"), ("icon", "TEXT"), ("pinyin", "TEXT")]
_META_COLUMNS = [("duration", "REAL")]
_ALBUM_COLUMNS = [("color", "TEXT"), ("icon", "TEXT")]


def _ensure_fts(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS image_fts USING fts5(
                   name, path, pinyin, tokenize='unicode61'
               )"""
        )
        return True
    except sqlite3.OperationalError:
        return False


def migrate(conn: sqlite3.Connection) -> int:
    """幂等迁移，返回当前 schema 版本。"""
    with closing(conn.cursor()) as cur:
        for statement in _DDL.split(";"):
            statement = statement.strip()
            if statement:
                cur.execute(statement)
        for name, decl in _EXTRA_PATH_COLUMNS:
            try:
                cur.execute(f"ALTER TABLE extra_path ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError:
                pass
        for name, decl in _TAG_COLUMNS:
            try:
                cur.execute(f"ALTER TABLE tag ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError:
                pass
        for name, decl in _META_COLUMNS:
            try:
                cur.execute(f"ALTER TABLE image_meta ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError:
                pass
        for name, decl in _ALBUM_COLUMNS:
            try:
                cur.execute(f"ALTER TABLE album ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError:
                pass
        try:
            cur.execute("ALTER TABLE recycle_entry ADD COLUMN payload TEXT")
        except sqlite3.OperationalError:
            pass
        cur.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = cur.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            cur.execute("INSERT INTO schema_version(version) VALUES (?)", (SCHEMA_VERSION,))
    _purge_orphans(conn)
    _backfill_tag_pinyin(conn)
    _ensure_fts(conn)
    conn.commit()
    return SCHEMA_VERSION


def _purge_orphans(conn: sqlite3.Connection) -> None:
    """清理指向已不存在图片的关联行（历史 bug/异常请求可能留下）。"""
    for table in ("image_tag", "image_rating", "album_image"):
        try:
            conn.execute(
                f"DELETE FROM {table} WHERE image_id NOT IN (SELECT id FROM image)"
            )
        except sqlite3.OperationalError:
            continue


def _backfill_tag_pinyin(conn: sqlite3.Connection) -> None:
    """给还没有拼音的标签补上全拼 + 首字母（小写，空格分隔）。"""
    try:
        from pypinyin import lazy_pinyin
    except Exception:  # noqa: BLE001
        return
    try:
        rows = conn.execute("SELECT id, name FROM tag WHERE pinyin IS NULL OR pinyin = ''").fetchall()
    except sqlite3.OperationalError:
        return
    for tid, name in rows:
        try:
            parts = lazy_pinyin(str(name or ""))
        except Exception:  # noqa: BLE001
            continue
        full = "".join(parts).lower()
        initials = "".join(p[0] for p in parts if p).lower()
        conn.execute("UPDATE tag SET pinyin = ? WHERE id = ?", (f"{full} {initials}", tid))


def fts_available(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT rowid FROM image_fts LIMIT 1").fetchall()
        return True
    except sqlite3.OperationalError:
        return False
