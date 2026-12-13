"""服务层：照片查询、相册、时间线、统计、设置、评分、标签。"""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

VIDEO_SUFFIXES = {
    ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".flv", ".3gp", ".mpg", ".mpeg", ".ts",
}

PHOTO_FIELDS = """
    i.id, i.path, i.size, i.date,
    m.taken_at, m.taken_ts, m.width, m.height, m.format,
    m.camera_make, m.camera_model, m.lens, m.iso, m.f_number,
    m.exposure_time, m.focal_length, m.hue_bucket,
    IFNULL(r.favorite, 0), IFNULL(r.stars, 0), m.duration
"""

PHOTO_JOINS = """
    FROM image i
    LEFT JOIN image_meta m ON m.image_id = i.id
    LEFT JOIN image_rating r ON r.image_id = i.id
"""


def _row_to_photo(row) -> Dict:
    (pid, path, size, date, taken_at, taken_ts, width, height, fmt,
     make, model, lens, iso, f_number, exposure, focal, hue, fav, stars) = row[:19]
    duration = row[19] if len(row) > 19 else None
    return {
        "id": pid,
        "name": os.path.basename(path),
        "path": path,
        "dir": os.path.dirname(path),
        "size": size,
        "bytes": size,
        "date": date,
        "taken_at": taken_at,
        "taken_ts": taken_ts,
        "width": width,
        "height": height,
        "format": fmt,
        "camera": model or make,
        "camera_make": make,
        "lens": lens,
        "iso": iso,
        "f_number": f_number,
        "exposure_time": exposure,
        "focal_length": focal,
        "hue": hue,
        "duration": duration,
        "is_video": path.lower().endswith(tuple(VIDEO_SUFFIXES)),
        "favorite": bool(fav),
        "stars": stars or 0,
        "thumb": f"/api/v1/photos/{pid}/thumb?size=256",
        "file": f"/api/v1/photos/{pid}/file",
    }


def _like_prefix(prefix: str) -> str:
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _encode_cursor(taken_ts: Optional[int], pid: int) -> str:
    raw = json.dumps([taken_ts or 0, pid]).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(cursor: Optional[str]) -> Tuple[int, int]:
    if not cursor:
        return (0, 0)
    try:
        ts, pid = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
        return int(ts), int(pid)
    except Exception:  # noqa: BLE001
        return (0, 0)


def attach_tags(conn, photos: List[Dict]) -> None:
    """给一批照片补上 tags（一次查询，避免 N+1）。"""
    if not photos:
        return
    ids = [int(p["id"]) for p in photos]
    marks = ",".join("?" * len(ids))
    try:
        rows = conn.execute(
            f"""SELECT it.image_id, t.name FROM image_tag it
                JOIN tag t ON t.id = it.tag_id WHERE it.image_id IN ({marks})""",
            ids,
        ).fetchall()
    except Exception:  # noqa: BLE001  上游表不存在时静默跳过
        for photo in photos:
            photo["tags"] = []
        return
    bucket: Dict[int, List[str]] = {}
    for image_id, name in rows:
        bucket.setdefault(int(image_id), []).append(name)
    for photo in photos:
        photo["tags"] = bucket.get(int(photo["id"]), [])


def _disabled_roots(conn) -> List[str]:
    try:
        rows = conn.execute(
            "SELECT path FROM extra_path WHERE IFNULL(disabled, 0) != 0"
        ).fetchall()
    except Exception:  # noqa: BLE001
        return []
    return [str(r[0]) for r in rows if r[0]]


def _table_exists(conn, name: str) -> bool:
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name = ?", (name,)
        ).fetchone()
        return bool(row)
    except Exception:  # noqa: BLE001
        return False


def _album_subtree_ids(conn, album_id: int):
    try:
        rows = conn.execute(
            """WITH RECURSIVE sub(id) AS (
                   SELECT id FROM album WHERE id = ?
                   UNION ALL
                   SELECT a.id FROM album a JOIN sub s ON a.parent_id = s.id
               ) SELECT id FROM sub""",
            (int(album_id),),
        ).fetchall()
        return [int(r[0]) for r in rows]
    except Exception:  # noqa: BLE001
        return [int(album_id)]


def query_photos(conn, params: Dict[str, Any]) -> Dict:
    where, args = [], []
    q = (params.get("q") or "").strip()

    joins = PHOTO_JOINS
    disabled_roots = _disabled_roots(conn)
    for root_path in disabled_roots:
        where.append("i.path NOT LIKE ? ESCAPE '\\'")
        args.append(_like_prefix(root_path.rstrip("\\/") + os.sep))

    if q:
        like = f"%{q.lower()}%"
        if _table_exists(conn, "image_tag") and _table_exists(conn, "tag"):
            where.append(
                """(i.id IN (SELECT it.image_id FROM image_tag it JOIN tag t ON t.id = it.tag_id
                            WHERE LOWER(t.name) LIKE ? OR IFNULL(t.pinyin, '') LIKE ?)
                    OR i.id IN (SELECT rowid FROM image_fts WHERE image_fts MATCH ?))"""
            )
            args.extend([like, like, _fts_query(q)])
        else:
            where.append("i.id IN (SELECT rowid FROM image_fts WHERE image_fts MATCH ?)")
            args.append(_fts_query(q))

    if params.get("album_scope") == "all":
        where.append("i.id IN (SELECT image_id FROM album_image)")
    elif params.get("album_id"):
        album_ids = [int(params["album_id"])]
        if str(params.get("album_recursive", "")).lower() in ("1", "true", "yes"):
            album_ids = _album_subtree_ids(conn, album_ids[0])
        where.append(
            "i.id IN (SELECT image_id FROM album_image WHERE album_id IN ("
            + ",".join("?" * len(album_ids))
            + "))"
        )
        args.extend(album_ids)
    if params.get("tag"):
        where.append("i.id IN (SELECT it.image_id FROM image_tag it JOIN tag t ON t.id=it.tag_id WHERE t.name = ?)")
        args.append(params["tag"])
    if params.get("root"):
        where.append("i.path LIKE ? ESCAPE '\\'")
        args.append(_like_prefix(params["root"].rstrip("\\/") + os.sep))
    if params.get("dir"):
        base = os.path.normpath(params["dir"]).rstrip("\\/") + os.sep
        if str(params.get("dir_subtree", "")).lower() in ("1", "true", "yes"):
            where.append("i.path LIKE ? ESCAPE '\\'")
            args.append(_like_prefix(base))
        else:
            where.append("i.path LIKE ? ESCAPE '\\' AND instr(substr(i.path, ?), '\\') = 0")
            args.append(_like_prefix(base))
            args.append(len(base) + 1)
    if params.get("camera"):
        where.append("(m.camera_model LIKE ? OR m.camera_make LIKE ?)")
        args.extend([f"%{params['camera']}%"] * 2)
    if params.get("format"):
        fmt = str(params["format"]).upper()
        if fmt in ("HEIC", "HEIF"):
            where.append("UPPER(m.format) IN ('HEIC','HEIF')")
        else:
            where.append("UPPER(m.format) = ?")
            args.append(fmt)
    if params.get("date_from"):
        where.append("COALESCE(m.taken_ts, 0) >= ?")
        args.append(int(_ts(params["date_from"])))
    if params.get("date_to"):
        where.append("COALESCE(m.taken_ts, 0) <= ?")
        args.append(int(_ts(params["date_to"])))
    if params.get("min_width"):
        where.append("IFNULL(m.width,0) >= ?")
        args.append(int(params["min_width"]))
    if params.get("min_size"):
        where.append("IFNULL(i.size,0) >= ?")
        args.append(int(params["min_size"]))
    if params.get("max_size"):
        where.append("IFNULL(i.size,0) <= ?")
        args.append(int(params["max_size"]))
    ratio = params.get("ratio")
    if ratio == "landscape":
        where.append("m.width > m.height")
    elif ratio == "portrait":
        where.append("m.width < m.height")
    elif ratio == "square":
        where.append("m.width = m.height")
    if params.get("favorite"):
        where.append("IFNULL(r.favorite,0) = 1")
    if params.get("min_stars"):
        where.append("IFNULL(r.stars,0) >= ?")
        args.append(int(params["min_stars"]))
    if params.get("hue"):
        hues = [int(h) for h in str(params["hue"]).split(",") if h.strip().isdigit()]
        if hues:
            where.append(f"m.hue_bucket IN ({','.join('?' * len(hues))})")
            args.extend(hues)

    # 重复折叠：只保留每个 pixel_hash 的第一张
    collapse = str(params.get("collapse", "")).lower() in ("1", "true", "yes")
    if collapse:
        where.append(
            """(i.id NOT IN (SELECT image_id FROM image_hash)
                OR i.id = (SELECT MIN(i2.id) FROM image_hash h2
                           JOIN image i2 ON i2.id = h2.image_id
                           WHERE h2.pixel_sha = (
                               SELECT pixel_sha FROM image_hash h3 WHERE h3.image_id = i.id)))"""
        )

    ts, pid = _decode_cursor(params.get("cursor"))
    if ts or pid:
        where.append("(COALESCE(m.taken_ts, 0) < ? OR (COALESCE(m.taken_ts, 0) = ? AND i.id < ?))")
        args.extend([ts, ts, pid])

    limit = max(1, min(int(params.get("limit") or 100), 500))
    sql = f"SELECT {PHOTO_FIELDS} {joins}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sort = str(params.get("sort") or "taken_desc")
    order = {
        "taken_desc": "COALESCE(NULLIF(m.taken_ts, 0), CAST(strftime('%s', COALESCE(m.taken_at, i.date)) AS INTEGER), 0) DESC, i.id DESC",
        "taken_asc": "COALESCE(m.taken_ts, 0) ASC, i.id ASC",
        "name_asc": "i.path ASC",
        "name_desc": "i.path DESC",
        "size_desc": "i.size DESC",
        "size_asc": "i.size ASC",
        "added_desc": "i.id DESC",
        "stars_desc": "IFNULL(r.stars,0) DESC, i.id DESC",
    }.get(sort, "COALESCE(m.taken_ts, 0) DESC, i.id DESC")
    sql += f" ORDER BY {order} LIMIT ? OFFSET ?"
    offset = max(0, int(params.get("offset") or 0))
    args.extend([limit + 1, offset])

    rows = conn.execute(sql, args).fetchall()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [_row_to_photo(r) for r in rows]
    next_cursor = None
    if has_more and items:
        last = items[-1]
        next_cursor = _encode_cursor(last["taken_ts"], last["id"])
    attach_tags(conn, items)
    return {"items": items, "next_cursor": next_cursor, "count": len(items)}


def _fts_query(q: str) -> str:
    tokens = [t for t in q.replace('"', " ").split() if t]
    return " ".join(f'"{t}"*' for t in tokens) or '""'


def _ts(value: str) -> float:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except Exception:  # noqa: BLE001
        try:
            return datetime.strptime(str(value)[:10], "%Y-%m-%d").timestamp()
        except Exception:  # noqa: BLE001
            return 0


# ---------------------------------------------------------------- 相册
_ALBUM_PALETTE = ["#4c9aff", "#f5b942", "#6ad39a", "#b47cff", "#e35d6a", "#3fb3b3", "#e8873a"]
_ALBUM_ICONS = [
    ("旅行", "\u2708"), ("出游", "\u2708"), ("海边", "\u2248"), ("海", "\u2248"),
    ("风景", "\u26f0"), ("壁纸", "\u2726"), ("截图", "\u25a3"), ("表情", "\u263a"),
    ("家人", "\u2665"), ("朋友", "\u263a"), ("美食", "\u2740"), ("猫", "\u25cf"),
    ("狗", "\u25cf"), ("工作", "\u25a4"), ("文档", "\u25a4"), ("夜景", "\u263e"),
]


def _default_icon(name: str, kind: str = "manual") -> str:
    if kind == "smart":
        return "\u25c7"
    for key, icon in _ALBUM_ICONS:
        if key in (name or ""):
            return icon
    return "\u25a2"


def _default_color(name: str) -> str:
    total = sum(ord(ch) for ch in (name or ""))
    return _ALBUM_PALETTE[total % len(_ALBUM_PALETTE)]


def list_albums(conn) -> Dict:
    disabled = _disabled_roots(conn)
    excl = ""
    excl_args: List[str] = []
    if disabled:
        excl = " AND " + " AND ".join(["i2.path NOT LIKE ? ESCAPE '\\'"] * len(disabled))
        excl_args = [_like_prefix(r.rstrip("\\/") + os.sep) for r in disabled]
    rows = conn.execute(
        f"""SELECT a.id, a.parent_id, a.name, a.description, a.kind, a.rule_json, a.cover_image_id,
                   a.created_at, a.color, a.icon,
                   (SELECT COUNT(*) FROM album_image ai
                      JOIN image i2 ON i2.id = ai.image_id
                     WHERE ai.album_id = a.id{excl}) AS cnt,
                   (SELECT COUNT(*) FROM album a2 WHERE a2.parent_id = a.id) AS subs
            FROM album a ORDER BY a.sort_order, a.name""",
        excl_args,
    ).fetchall()
    albums = []
    for r in rows:
        album = {
            "id": r[0], "parent_id": r[1], "name": r[2], "description": r[3],
            "kind": r[4], "rule": json.loads(r[5]) if r[5] else None,
            "cover_image_id": r[6], "created_at": r[7],
            "count": r[10], "subs": r[11],
            "color": r[8] or _default_color(r[2]),
            "icon": r[9] or _default_icon(r[2], r[4]),
        }
        if album["count"] == 0 and album["kind"] == "smart" and album["rule"]:
            album["count"] = len(_smart_ids(conn, album["rule"]))
        album["cover"] = _album_cover(conn, album)
        albums.append(album)
    return {"items": albums, "count": len(albums)}


def _album_cover(conn, album: Dict) -> Optional[str]:
    image_id = album.get("cover_image_id")
    if not image_id:
        if album["kind"] == "smart" and album.get("rule"):
            ids = _smart_ids(conn, album["rule"])[:1]
            image_id = ids[0] if ids else None
        else:
            row = conn.execute(
                "SELECT image_id FROM album_image WHERE album_id = ? ORDER BY added_at DESC, position DESC LIMIT 1",
                (album["id"],),
            ).fetchone()
            image_id = row[0] if row else None
    if not image_id:
        return None
    row = conn.execute("SELECT id FROM image WHERE id = ?", (image_id,)).fetchone()
    return f"/api/v1/photos/{image_id}/thumb?size=512" if row else None


def create_album(conn, name: str, parent_id: Optional[int] = None,
                 kind: str = "manual", rule: Optional[Dict] = None,
                 description: str = "") -> Dict:
    if not name.strip():
        raise ValueError("相册名不能为空")
    if parent_id:
        _check_depth(conn, parent_id)
    cur = conn.execute(
        """INSERT INTO album(parent_id, name, description, kind, rule_json, created_at)
           VALUES (?,?,?,?,?,?)""",
        (parent_id, name.strip(), description, kind,
         json.dumps(rule, ensure_ascii=False) if rule else None,
         datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    return {"id": cur.lastrowid}


def _check_depth(conn, parent_id: int, max_depth: int = 5) -> None:
    """parent 自身深度 + 1 不能超过 max_depth（最多 5 层）。"""
    depth, current = 1, parent_id
    while current:
        row = conn.execute("SELECT parent_id FROM album WHERE id = ?", (current,)).fetchone()
        if not row:
            break
        current = row[0]
        depth += 1
        if depth > max_depth:
            raise ValueError(f"相册最多 {max_depth} 层")
    if depth > max_depth:
        raise ValueError(f"相册最多 {max_depth} 层")


def update_album(conn, album_id: int, **fields) -> None:
    allowed = {"name", "description", "cover_image_id", "parent_id", "sort_order", "rule_json", "color", "icon"}
    if fields.get("parent_id") is not None:
        pid = int(fields["parent_id"])
        if pid == int(album_id):
            raise ValueError("不能把相册移到自己下面")
        seen = set()
        cur = pid
        row = conn.execute("SELECT parent_id FROM album WHERE id = ?", (cur,)).fetchone()
        if not row:
            raise ValueError("父相册不存在")
        while cur:
            if int(cur) == int(album_id):
                raise ValueError("不能把相册移到自己的子相册下")
            if cur in seen:
                break
            seen.add(cur)
            nxt = conn.execute("SELECT parent_id FROM album WHERE id = ?", (cur,)).fetchone()
            cur = nxt[0] if nxt and nxt[0] else None
        _check_depth(conn, pid)

    sets, args = [], []
    for key, value in fields.items():
        if key in allowed and value is not None:
            if key == "rule_json" and isinstance(value, dict):
                value = json.dumps(value, ensure_ascii=False)
            sets.append(f"{key} = ?")
            args.append(value)
    if not sets:
        return
    args.append(album_id)
    conn.execute(f"UPDATE album SET {', '.join(sets)} WHERE id = ?", args)
    conn.commit()


def delete_album(conn, album_id: int) -> None:
    """只删分组，不动图片。"""
    conn.execute("DELETE FROM album_image WHERE album_id = ?", (album_id,))
    children = [r[0] for r in conn.execute("SELECT id FROM album WHERE parent_id = ?", (album_id,))]
    for child in children:
        delete_album(conn, child)
    conn.execute("DELETE FROM album WHERE id = ?", (album_id,))
    conn.commit()


def existing_ids(conn, ids: List[int]) -> List[int]:
    """过滤掉不存在的 image id，避免向 album_image / image_tag / image_rating 写孤儿行。"""
    clean = []
    for value in ids or []:
        try:
            clean.append(int(value))
        except (TypeError, ValueError):
            continue
    if not clean:
        return []
    marks = ",".join("?" * len(clean))
    rows = conn.execute(f"SELECT id FROM image WHERE id IN ({marks})", clean).fetchall()
    valid = {int(r[0]) for r in rows}
    return [i for i in clean if i in valid]


def add_album_members(conn, album_id: int, image_ids: List[int]) -> Dict:
    row = conn.execute("SELECT kind FROM album WHERE id = ?", (album_id,)).fetchone()
    if not row:
        raise ValueError("相册不存在")
    if row[0] == "smart":
        raise ValueError("智能相册由规则决定成员，不能手动加图")
    requested = len(image_ids or [])
    image_ids = existing_ids(conn, image_ids)
    now = datetime.now().isoformat(timespec="seconds")
    added = 0
    for image_id in image_ids:
        try:
            cur = conn.execute(
                "INSERT OR IGNORE INTO album_image(album_id, image_id, added_at) VALUES (?,?,?)",
                (album_id, int(image_id), now),
            )
            added += cur.rowcount
        except Exception:  # noqa: BLE001
            continue
    conn.commit()
    return {"added": added, "missing": max(0, requested - len(image_ids))}


def add_folder_to_album(conn, album_id: int, path: str, recursive: bool = True) -> Dict:
    """把某个目录下的图片整体加进相册（默认含子目录）。"""
    row = conn.execute("SELECT kind FROM album WHERE id = ?", (album_id,)).fetchone()
    if not row:
        raise ValueError("相册不存在")
    if row[0] == "smart":
        raise ValueError("智能相册由规则决定成员，不能手动加图")

    base = os.path.normpath(path)
    if not os.path.isdir(base):
        raise ValueError("目录不存在")
    prefix = base.rstrip("\\/") + os.sep
    if recursive:
        rows = conn.execute(
            "SELECT id FROM image WHERE path LIKE ? ESCAPE '\\'", (_like_prefix(prefix),)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id FROM image WHERE path LIKE ? ESCAPE '\\' AND instr(substr(path, ?), '\\') = 0",
            (_like_prefix(prefix), len(prefix) + 1),
        ).fetchall()
    ids = [r[0] for r in rows]
    if not ids:
        return {"matched": 0, "added": 0, "path": base}
    result = add_album_members(conn, album_id, ids)
    return {"matched": len(ids), "added": result["added"], "path": base, "recursive": recursive}


def remove_album_members(conn, album_id: int, image_ids: List[int]) -> Dict:
    removed = 0
    for image_id in image_ids:
        cur = conn.execute(
            "DELETE FROM album_image WHERE album_id = ? AND image_id = ?", (album_id, int(image_id))
        )
        removed += cur.rowcount
    conn.commit()
    return {"removed": removed}


def album_photos(conn, album_id: int, params: Dict) -> Dict:
    row = conn.execute("SELECT kind, rule_json FROM album WHERE id = ?", (album_id,)).fetchone()
    if not row:
        raise ValueError("相册不存在")
    kind, rule_json = row
    params = dict(params)
    params["album_id"] = None
    if kind == "smart" and rule_json:
        ids = _smart_ids(conn, json.loads(rule_json))
        return _photos_by_ids(conn, ids, params)

    order = params.get("order") or "taken"
    if order in ("position", "added"):
        if order == "position":
            sql = "SELECT image_id FROM album_image WHERE album_id = ? ORDER BY position, added_at"
        else:
            sql = "SELECT image_id FROM album_image WHERE album_id = ? ORDER BY added_at DESC, image_id DESC"
        ids = [r[0] for r in conn.execute(sql, (album_id,))]
        return _photos_by_ids(conn, ids, params)

    params["album_id"] = album_id
    return query_photos(conn, params)


def reorder_album(conn, album_id: int, ids: List[int]) -> Dict:
    for position, image_id in enumerate(ids):
        conn.execute(
            "UPDATE album_image SET position = ? WHERE album_id = ? AND image_id = ?",
            (position, album_id, int(image_id)),
        )
    conn.commit()
    return {"ok": True, "positions": len(ids)}


def _photos_by_ids(conn, ids: List[int], params: Optional[Dict] = None) -> Dict:
    if not ids:
        return {"items": [], "next_cursor": None, "count": 0}
    marks = ",".join("?" * len(ids))
    sql = f"SELECT {PHOTO_FIELDS} {PHOTO_JOINS} WHERE i.id IN ({marks})"
    args: List[Any] = list(ids)
    for root_path in _disabled_roots(conn):
        sql += " AND i.path NOT LIKE ? ESCAPE '\\'"
        args.append(_like_prefix(root_path.rstrip("\\/") + os.sep))
    rows = conn.execute(sql, args).fetchall()
    by_id = {row[0]: row for row in rows}
    ordered = [by_id[i] for i in ids if i in by_id]
    items = [_row_to_photo(r) for r in ordered]
    attach_tags(conn, items)
    return {"items": items, "next_cursor": None, "count": len(items)}


def _smart_ids(conn, rule: Dict) -> List[int]:
    params = {
        "root": (rule.get("root_ids") or [None])[0],
        "camera": (rule.get("camera") or [None])[0],
        "format": (rule.get("formats") or [None])[0],
        "min_width": (rule.get("size") or {}).get("min_width"),
        "ratio": (rule.get("size") or {}).get("ratio"),
        "favorite": (rule.get("rating") or {}).get("favorite"),
        "min_stars": (rule.get("rating") or {}).get("min_stars"),
        "hue": ",".join(str(h) for h in (rule.get("hue") or [])),
        "tag": (rule.get("tags") or [None])[0],
    }
    date_rule = rule.get("date") or {}
    if date_rule.get("relative_days"):
        params["date_from"] = (datetime.now() - timedelta(days=int(date_rule["relative_days"]))).date().isoformat()
    else:
        params["date_from"] = date_rule.get("from")
        params["date_to"] = date_rule.get("to")
    if rule.get("path_contains") and params["root"]:
        params["root"] = os.path.join(params["root"], rule["path_contains"][0])
    result = query_photos(conn, {**params, "limit": 500})
    return [p["id"] for p in result["items"]]


def list_folders(conn, path: str = "") -> Dict:
    """列出目录：空路径给根目录，否则给该目录下的直接子目录（带图片数）。"""
    from scripts.iib.gallery.store import _root_usage

    if not path:
        roots = []
        for root in conn.execute(
            "SELECT path, alias, color, IFNULL(disabled,0) FROM extra_path WHERE IFNULL(disabled,0)=0 ORDER BY path"
        ):
            count, size = _root_usage(conn, root[0])
            roots.append({
                "path": root[0], "name": root[1] or os.path.basename(root[0].rstrip("\\/")),
                "color": root[2] or "#d03f0a", "count": count, "size": size,
                "disabled": bool(root[3]),
            })
        return {"path": "", "parent": None, "items": roots}

    base = os.path.normpath(path)
    disabled_prefixes = []
    for (root_path, disabled) in conn.execute(
        "SELECT path, IFNULL(disabled,0) FROM extra_path"
    ).fetchall():
        if disabled:
            disabled_prefixes.append(os.path.normcase(os.path.normpath(root_path).rstrip("\\/") + os.sep))
    norm_base = os.path.normcase(base)
    if any(norm_base == p.rstrip(os.sep) or norm_base.startswith(p) for p in disabled_prefixes):
        return {"path": path, "parent": None, "items": [], "items_photos": [], "count": 0}
    prefix = base.rstrip("\\/") + os.sep
    rows = conn.execute(
        "SELECT path FROM image WHERE path LIKE ? ESCAPE '\\'", (_like_prefix(prefix),)
    ).fetchall()
    dirs: Dict[str, int] = {}
    for (full,) in rows:
        rest = full[len(prefix):]
        if os.sep in rest:
            name = rest.split(os.sep)[0]
            dirs[name] = dirs.get(name, 0) + 1
    items = [
        {"path": os.path.join(base, name), "name": name, "count": count}
        for name, count in sorted(dirs.items(), key=lambda kv: kv[0].lower())
    ]
    direct = conn.execute(
        "SELECT COUNT(*) FROM image WHERE path LIKE ? ESCAPE '\\' AND instr(substr(path, ?), '\\') = 0",
        (_like_prefix(prefix), len(prefix) + 1),
    ).fetchone()[0]
    return {"path": base, "parent": os.path.dirname(base) or None,
            "items": items, "photos_here": direct}


# ---------------------------------------------------------------- 时间线
def timeline(conn, params: Dict) -> Dict:
    bucket = params.get("bucket") or "day"
    params = dict(params)
    params["limit"] = min(int(params.get("limit") or 300), 500)
    photos = query_photos(conn, params)["items"]
    fmt = "%Y-%m-%d" if bucket == "day" else "%Y-%m" if bucket == "month" else "%Y"
    groups: Dict[str, List[Dict]] = {}
    for p in photos:
        key = (p["taken_at"] or p["date"] or "")[:len("2024-12-09") if bucket == "day" else 7 if bucket == "month" else 4]
        groups.setdefault(key or "未知", []).append(p)
    return {
        "groups": [
            {"key": k, "count": len(v), "items": v}
            for k, v in sorted(groups.items(), reverse=True)
        ]
    }


# ---------------------------------------------------------------- 评分 / 标签
def set_rating(conn, image_ids: List[int], favorite: Optional[bool] = None,
               stars: Optional[int] = None) -> Dict:
    image_ids = existing_ids(conn, image_ids)
    if not image_ids:
        return {"updated": 0}
    now = datetime.now().isoformat(timespec="seconds")
    for image_id in image_ids:
        conn.execute(
            """INSERT INTO image_rating(image_id, favorite, stars, rated_at)
               VALUES (?, COALESCE(?,0), COALESCE(?,0), ?)
               ON CONFLICT(image_id) DO UPDATE SET
                   favorite = COALESCE(?, favorite),
                   stars = COALESCE(?, stars),
                   rated_at = ?""",
            (int(image_id), int(bool(favorite)) if favorite is not None else None,
             stars if stars is not None else None, now,
             int(bool(favorite)) if favorite is not None else None,
             stars if stars is not None else None, now),
        )
    conn.commit()
    return {"updated": len(image_ids)}


_TAG_ICONS = {
    "风景": "\u26f0", "旅行": "\u2708", "截图": "\u25a3", "壁纸": "\u2726",
    "表情包": "\u263a", "家人": "\u2665", "朋友": "\u263a", "美食": "\u2740",
    "猫": "\u25cf", "狗": "\u25cf", "工作": "\u25a4", "夜景": "\u263e",
    "建筑": "\u25a4", "天空": "\u2601", "花": "\u2740", "车": "\u25b2",
    "文档": "\u25a4", "收藏": "\u2605", "待整理": "\u2691", "人物": "\u263a",
}


def _default_tag_color(name: str) -> str:
    total = sum(ord(ch) for ch in (name or ""))
    return _ALBUM_PALETTE[total % len(_ALBUM_PALETTE)]


def list_tags(conn) -> Dict:
    rows = conn.execute(
        """SELECT t.name, t.type, COUNT(it.image_id), IFNULL(t.color, ''), IFNULL(t.icon, ''),
                  IFNULL(t.pinyin, '')
           FROM tag t LEFT JOIN image_tag it ON it.tag_id = t.id
           GROUP BY t.id ORDER BY COUNT(it.image_id) DESC LIMIT 500"""
    ).fetchall()
    return {"items": [
        {
            "name": r[0], "type": r[1], "count": r[2],
            "color": r[3] or _default_tag_color(r[0]),
            "icon": r[4] or _TAG_ICONS.get(r[0], ""),
            "pinyin": r[5] or "",
        }
        for r in rows
    ]}


def rename_tag(conn, old_name: str, new_name: str, color: Optional[str] = None, icon: Optional[str] = None) -> Dict:
    """重命名标签；若目标名已存在则合并（image_tag 改指，旧标签删除）。"""
    old = conn.execute(
        "SELECT id, type FROM tag WHERE name = ? ORDER BY (type = 'custom') DESC", (old_name,)
    ).fetchone()
    if not old:
        raise ValueError("标签不存在")
    old_id = old[0]
    tag_type = old[1]
    new_name = (new_name or "").strip()
    # 只有自定义标签允许改名；AI/系统标签只允许改颜色和图标
    if tag_type == "custom" and new_name and new_name != old_name:
        exists = conn.execute(
            "SELECT id FROM tag WHERE name = ? AND type = 'custom'", (new_name,)
        ).fetchone()
        if exists:
            new_id = exists[0]
            conn.execute(
                "UPDATE OR IGNORE image_tag SET tag_id = ? WHERE tag_id = ?", (new_id, old_id)
            )
            conn.execute("DELETE FROM image_tag WHERE tag_id = ?", (old_id,))
            conn.execute("DELETE FROM tag WHERE id = ?", (old_id,))
            conn.execute(
                "UPDATE tag SET count = (SELECT COUNT(*) FROM image_tag WHERE tag_id = ?) WHERE id = ?",
                (new_id, new_id),
            )
            target_id = new_id
        else:
            conn.execute("UPDATE tag SET name = ? WHERE id = ?", (new_name, old_id))
            target_id = old_id
    else:
        target_id = old_id

    if color is not None:
        conn.execute("UPDATE tag SET color = ? WHERE id = ?", (color or None, target_id))
    if icon is not None:
        conn.execute("UPDATE tag SET icon = ? WHERE id = ?", (icon or None, target_id))
    conn.commit()
    row = conn.execute(
        "SELECT name, IFNULL(color,''), IFNULL(icon,'') FROM tag WHERE id = ?", (target_id,)
    ).fetchone()
    return {"name": row[0], "color": row[1], "icon": row[2]}


def similar_photos(conn, phash: int, threshold: int = 8, limit: int = 60) -> Dict:
    """按 pHash 汉明距离找相似图。"""
    rows = conn.execute(
        "SELECT image_id, phash FROM image_hash WHERE phash IS NOT NULL"
    ).fetchall()
    if not rows:
        return {"items": [], "count": 0, "threshold": threshold}
    target = int(phash) & ((1 << 64) - 1)
    scored = []
    for image_id, value in rows:
        distance = bin((int(value) & ((1 << 64) - 1)) ^ target).count("1")
        if distance <= threshold:
            scored.append((distance, image_id))
    scored.sort()
    top = scored[:limit]
    ids = [image_id for _d, image_id in top]
    distances = {image_id: distance for distance, image_id in top}
    result = _photos_by_ids(conn, ids)
    for photo in result["items"]:
        photo["distance"] = distances.get(photo["id"], -1)
    result["items"].sort(key=lambda p: p["distance"])
    return {"items": result["items"], "count": len(result["items"]), "threshold": threshold}


# ---------------------------------------------------------------- 统计
def stats(conn) -> Dict:
    excl, excl_args = "", []
    for root in _disabled_roots(conn):
        excl += " AND i.path NOT LIKE ? ESCAPE '\\'"
        excl_args.append(_like_prefix(root.rstrip("\\/") + os.sep))

    total = conn.execute(f"SELECT COUNT(*) FROM image i WHERE 1=1{excl}", excl_args).fetchone()[0]
    size = conn.execute(
        f"SELECT IFNULL(SUM(i.size),0) FROM image i WHERE 1=1{excl}", excl_args
    ).fetchone()[0]
    by_format = conn.execute(
        f"""SELECT IFNULL(m.format,'未知'), COUNT(*) FROM image_meta m
            JOIN image i ON i.id = m.image_id WHERE 1=1{excl}
            GROUP BY m.format ORDER BY COUNT(*) DESC""",
        excl_args,
    ).fetchall()
    by_camera = conn.execute(
        f"""SELECT COALESCE(m.camera_model, m.camera_make, '未知'), COUNT(*) FROM image_meta m
            JOIN image i ON i.id = m.image_id WHERE 1=1{excl}
            GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 10""",
        excl_args,
    ).fetchall()
    roots = []
    for root in conn.execute(
        "SELECT path FROM extra_path WHERE IFNULL(disabled,0)=0"
    ):
        prefix = root[0].rstrip("\\/") + os.sep
        row = conn.execute(
            "SELECT COUNT(*), IFNULL(SUM(size),0) FROM image WHERE path LIKE ? ESCAPE '\\'",
            (_like_prefix(prefix),),
        ).fetchone()
        roots.append({"path": root[0], "name": os.path.basename(root[0]) or root[0],
                      "count": row[0], "size": row[1]})
    today = datetime.now().date()
    heat = {}
    rows = conn.execute(
        f"""SELECT m.taken_ts FROM image_meta m JOIN image i ON i.id = m.image_id
            WHERE m.taken_ts IS NOT NULL{excl}""",
        excl_args,
    ).fetchall()
    for (ts,) in rows:
        try:
            day = datetime.fromtimestamp(ts).date()
        except (OverflowError, OSError, ValueError):
            continue
        if (today - day).days <= 365:
            key = day.isoformat()
            heat[key] = heat.get(key, 0) + 1
    dups = conn.execute(
        f"""SELECT COUNT(*) FROM (
              SELECT h.pixel_sha FROM image_hash h JOIN image i ON i.id = h.image_id
              WHERE h.pixel_sha IS NOT NULL{excl}
              GROUP BY h.pixel_sha HAVING COUNT(*) > 1
           )""",
        excl_args,
    ).fetchone()[0] if _has_table(conn, "image_hash") else 0
    fav = conn.execute(
        f"""SELECT COUNT(*) FROM image_rating r JOIN image i ON i.id = r.image_id
            WHERE r.favorite = 1{excl}""",
        excl_args,
    ).fetchone()[0]
    return {
        "total": total, "size": size, "favorites": fav,
        "albums": conn.execute("SELECT COUNT(*) FROM album").fetchone()[0],
        "duplicate_groups": dups,
        "by_format": [{"name": r[0], "count": r[1]} for r in by_format],
        "by_camera": [{"name": r[0], "count": r[1]} for r in by_camera],
        "by_root": roots,
        "heatmap": heat,
    }


def _has_table(conn, name: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone())


# ---------------------------------------------------------------- 设置
DEFAULT_SETTINGS: Dict[str, Any] = {
    "lang": "中文",
    "start": "相册画廊",
    "thumb": "256",
    "density": 190,
    "bucket": "天",
    "collapse": True,
    "lqip": True,
    "fastview": False,
    "zoomMin": 100,
    "zoomMax": 500,
    "clickToNext": True,
    "watch": False,
    "fill": "完整显示",
    "gps": False,
    "color": True,
    "cacheMax": "8 GB",
    "listen": "127.0.0.1",
    "remote": False,
    "autoScan": True,
    "scanInterval": "90 秒",
    "excludes": [],
    "theme": "跟随系统",
    "similarThreshold": 8,
    "hideAlbumExport": True,
    "wd14Paths": "二次元",
    "wd14Threshold": "0.45",
    "wd14MaxTags": 8,
    "cardStyle": {
        "albumTimeline": {"info": False, "fill": "contain", "border": "#31353b", "bg": "theme"},
        "albumGrid": {"info": False, "fill": "contain", "border": "#31353b", "bg": "theme"},
        "folderTimeline": {"info": False, "fill": "contain", "border": "#31353b", "bg": "theme"},
        "folderGrid": {"info": True, "fill": "contain", "border": "#31353b", "bg": "theme"},
    },
}


DEAD_SETTINGS = ("slide", "layout", "phash", "autoHash", "port", "ai", "backup")


def get_settings(conn) -> Dict:
    data = dict(DEFAULT_SETTINGS)
    try:
        row = conn.execute(
            "SELECT setting_json FROM global_setting WHERE name = 'gallery.settings'"
        ).fetchone()
        if row and row[0]:
            data.update(json.loads(row[0]))
    except Exception:  # noqa: BLE001
        pass
    for key in DEAD_SETTINGS:
        data.pop(key, None)
    return data


def save_settings(conn, patch: Dict) -> Dict:
    data = get_settings(conn)
    for key, value in (patch or {}).items():
        if key in DEFAULT_SETTINGS:
            data[key] = value
    if "excludes" in (patch or {}):
        _apply_excludes(data.get("excludes") or [])
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        """INSERT INTO global_setting(name, setting_json, created_time, modified_time)
           VALUES ('gallery.settings', ?, ?, ?)
           ON CONFLICT(name) DO UPDATE SET
               setting_json = excluded.setting_json,
               modified_time = excluded.modified_time""",
        (json.dumps(data, ensure_ascii=False), now, now),
    )
    conn.commit()
    return data


def _apply_excludes(items: List[str]) -> None:
    """把自定义排除规则推给扫描层（tool.EXTRA_EXCLUDES）。"""
    try:
        from scripts.iib import tool

        tool.EXTRA_EXCLUDES = {str(x).strip().lower() for x in items if str(x).strip()}
    except Exception:  # noqa: BLE001
        pass


def init_excludes(conn) -> None:
    try:
        _apply_excludes(get_settings(conn).get("excludes") or [])
    except Exception:  # noqa: BLE001
        pass


def parse_interval(value) -> int:
    """把 '90 秒' / '5 分钟' / '30 分钟' 解析成秒。"""
    text = str(value or "").strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    try:
        number = int(digits or 90)
    except ValueError:
        number = 90
    if "分钟" in text or "min" in text.lower():
        number *= 60
    return max(30, min(number, 24 * 3600))


# ---------------------------------------------------------------- 批量操作
def batch_update(conn, ids: List[int], *, album_id: Optional[int] = None,
                 add_tags: Optional[List[str]] = None,
                 remove_tags: Optional[List[str]] = None,
                 favorite: Optional[bool] = None,
                 stars: Optional[int] = None) -> Dict:
    ids = existing_ids(conn, ids)
    result = {"updated": 0, "tags_added": 0, "tags_removed": 0}
    if not ids:
        return result

    if favorite is not None or stars is not None:
        set_rating(conn, ids, favorite, stars)

    if album_id:
        add_album_members(conn, int(album_id), ids)

    for name in add_tags or []:
        result["tags_added"] += _tag_images(conn, ids, name, add=True)
    for name in remove_tags or []:
        result["tags_removed"] += _tag_images(conn, ids, name, add=False)

    conn.commit()
    result["updated"] = len(ids)
    return result


def _tag_images(conn, ids: List[int], name: str, add: bool) -> int:
    name = (name or "").strip().lstrip("#")
    if not name:
        return 0
    row = conn.execute(
        "SELECT id FROM tag WHERE name = ? ORDER BY (type = 'custom') DESC LIMIT 1", (name,)
    ).fetchone()
    if row is None:
        if not add:
            return 0
        cur = conn.execute(
            "INSERT INTO tag(name, score, type, count) VALUES (?, 0, 'custom', 0)", (name,)
        )
        tag_id = cur.lastrowid
    else:
        tag_id = row[0]
    changed = 0
    for image_id in ids:
        if add:
            cur = conn.execute(
                "INSERT OR IGNORE INTO image_tag(image_id, tag_id) VALUES (?, ?)",
                (int(image_id), tag_id),
            )
        else:
            cur = conn.execute(
                "DELETE FROM image_tag WHERE image_id = ? AND tag_id = ?",
                (int(image_id), tag_id),
            )
        changed += cur.rowcount
    conn.execute(
        "UPDATE tag SET count = (SELECT COUNT(*) FROM image_tag WHERE tag_id = ?) WHERE id = ?",
        (tag_id, tag_id),
    )
    return changed


# ---------------------------------------------------------------- 缓存 / 备份
def cache_info() -> Dict:
    from scripts.iib.tool import get_cache_dir

    base = os.path.join(get_cache_dir() or "", "gallery")
    total, files = 0, 0
    if base and os.path.isdir(base):
        for dirpath, _dirnames, filenames in os.walk(base):
            for name in filenames:
                try:
                    total += os.path.getsize(os.path.join(dirpath, name))
                    files += 1
                except OSError:
                    pass
    return {"dir": base, "bytes": total, "files": files}


def clear_cache() -> Dict:
    import shutil

    info = cache_info()
    removed = 0
    try:
        if info["dir"] and os.path.isdir(info["dir"]):
            shutil.rmtree(info["dir"], ignore_errors=True)
            removed = info["bytes"]
    except OSError:
        pass
    return {"removed_bytes": removed}


def backup_now() -> Dict:
    from scripts.iib.db.datamodel import DataBase
    from scripts.iib.tool import backup_db_file

    path = DataBase.get_db_file_path()
    try:
        backup_db_file(path)
        folder = os.path.join(os.path.dirname(path), "iib_db_backup")
        try:
            files = [
                os.path.join(folder, name)
                for name in os.listdir(folder)
                if os.path.isfile(os.path.join(folder, name))
            ]
            files.sort(key=os.path.getmtime, reverse=True)
            for old in files[7:]:
                os.remove(old)
        except OSError:
            pass
        return {"ok": True, "db": path}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def list_backups() -> Dict:
    from scripts.iib.db.datamodel import DataBase

    db = DataBase.get_db_file_path()
    folder = os.path.join(os.path.dirname(db), "iib_db_backup")
    items = []
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder), reverse=True)[:20]:
            full = os.path.join(folder, name)
            if os.path.isfile(full):
                items.append({"name": name, "bytes": os.path.getsize(full)})
    return {"dir": folder, "items": items}


# ---------------------------------------------------------------- 访问令牌
def list_tokens(conn) -> Dict:
    rows = conn.execute(
        "SELECT id, name, created_at, last_used_at, last_ip FROM api_token ORDER BY id DESC"
    ).fetchall()
    return {"items": [
        {"id": r[0], "name": r[1], "created_at": r[2], "last_used_at": r[3], "last_ip": r[4],
         "token_hint": "••••••••"}
        for r in rows
    ]}


def create_token(conn, name: str) -> Dict:
    import secrets

    token = secrets.token_urlsafe(24)
    now = datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO api_token(name, token, created_at) VALUES (?,?,?)", (name or "设备", token, now)
    )
    conn.commit()
    return {"id": cur.lastrowid, "name": name, "token": token}


def revoke_token(conn, token_id: int) -> Dict:
    conn.execute("DELETE FROM api_token WHERE id = ?", (int(token_id),))
    conn.commit()
    return {"ok": True}


def verify_token(conn, token: str, ip: str = "") -> bool:
    if not token:
        return False
    row = conn.execute("SELECT id FROM api_token WHERE token = ?", (token,)).fetchone()
    if not row:
        return False
    conn.execute(
        "UPDATE api_token SET last_used_at = ?, last_ip = COALESCE(NULLIF(?, ''), last_ip) WHERE id = ?",
        (datetime.now().isoformat(timespec="seconds"), ip or "", row[0]),
    )
    conn.commit()
    return True

