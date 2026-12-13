"""图库模块单元测试：schema / 元数据 / 查询 / 相册 / 回收站。"""

import os
import sqlite3
from datetime import datetime

import pytest
from PIL import Image

from scripts.iib.gallery import meta as meta_mod
from scripts.iib.gallery import service, store
from scripts.iib.gallery.schema import migrate


@pytest.fixture()
def env(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute(
        """CREATE TABLE image (id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE,
           exif TEXT, size INTEGER, date TEXT, exif_edited INTEGER DEFAULT 0)"""
    )
    conn.execute(
        "CREATE TABLE extra_path (path TEXT PRIMARY KEY, type TEXT NOT NULL, alias TEXT DEFAULT '')"
    )
    conn.commit()
    migrate(conn)

    root = tmp_path / "photos"
    root.mkdir()
    ids = []
    colors = [(210, 60, 30), (30, 90, 200), (40, 160, 90)]
    for i, color in enumerate(colors, start=1):
        path = root / f"img{i}.jpg"
        Image.new("RGB", (640, 480), color).save(path, "JPEG")
        conn.execute(
            "INSERT INTO image(path, exif, size, date) VALUES (?,?,?,?)",
            (str(path), "", path.stat().st_size, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        ids.append(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    conn.commit()
    store.add_root(conn, str(root), "测试图库", "#4c9aff", "phone")
    meta_mod.sync_meta(conn)
    yield conn, root, ids
    conn.close()


def test_meta_synced(env):
    conn, _root, ids = env
    rows = conn.execute("SELECT image_id, width, height, format, hue_bucket FROM image_meta").fetchall()
    assert len(rows) == len(ids)
    assert all(r[1] == 640 and r[2] == 480 for r in rows)
    assert all(r[3] == "JPEG" for r in rows)
    assert conn.execute("SELECT COUNT(*) FROM image_fts").fetchone()[0] == len(ids)


def test_query_filters(env):
    conn, _root, ids = env
    res = service.query_photos(conn, {"limit": 10})
    assert res["count"] == len(ids)

    service.set_rating(conn, [ids[0]], True, 5)
    fav = service.query_photos(conn, {"favorite": 1})
    assert [p["id"] for p in fav["items"]] == [ids[0]]
    stars = service.query_photos(conn, {"min_stars": 4})
    assert len(stars["items"]) == 1

    by_name = service.query_photos(conn, {"q": "img2"})
    assert [p["name"] for p in by_name["items"]] == ["img2.jpg"]

    portrait = service.query_photos(conn, {"ratio": "portrait"})
    assert portrait["count"] == 0


def test_albums_and_smart(env):
    conn, _root, ids = env
    album = service.create_album(conn, "旅行")
    service.add_album_members(conn, album["id"], ids[:2])
    listing = service.list_albums(conn)["items"]
    assert listing[0]["count"] == 2
    photos = service.album_photos(conn, album["id"], {"limit": 10})
    assert len(photos["items"]) == 2

    smart = service.create_album(conn, "全部横图", kind="smart", rule={"size": {"ratio": "landscape"}})
    smart_photos = service.album_photos(conn, smart["id"], {"limit": 10})
    assert len(smart_photos["items"]) == len(ids)

    service.delete_album(conn, album["id"])
    assert conn.execute("SELECT COUNT(*) FROM image").fetchone()[0] == len(ids)


def test_recycle_roundtrip(env):
    conn, root, ids = env
    target = conn.execute("SELECT path FROM image WHERE id = ?", (ids[0],)).fetchone()[0]
    result = store.recycle_images(conn, [ids[0]])
    assert result["moved"] == [ids[0]]
    assert not os.path.exists(target)
    assert os.path.exists(os.path.join(root, ".iib_recycle"))

    entry = conn.execute("SELECT id FROM recycle_entry").fetchone()[0]
    store.restore_recycle(conn, [entry])
    assert os.path.exists(target)
    row = conn.execute("SELECT id FROM image WHERE path = ?", (target,)).fetchone()
    assert row is not None
    assert conn.execute("SELECT COUNT(*) FROM image_meta WHERE image_id = ?", (row[0],)).fetchone()[0] == 1


def test_settings_roundtrip(env):
    conn, _root, _ids = env
    conn.execute(
        """CREATE TABLE global_setting (setting_json TEXT, name TEXT PRIMARY KEY,
           created_time TEXT, modified_time TEXT)"""
    )
    defaults = service.get_settings(conn)
    assert defaults["thumb"] == "256"
    service.save_settings(conn, {"thumb": "512"})
    assert service.get_settings(conn)["thumb"] == "512"
