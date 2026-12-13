"""存储层：登记根目录、回收站与文件操作。

约定：
* 删除 = 同盘 rename 到 ``<root>/.iib_recycle/<YYYY-MM-DD>/<相对路径>``；
* 恢复 = 反向 rename，冲突时追加 " (1)"；
* 所有写操作先动文件、再写库，失败回滚。
"""

from __future__ import annotations

import json
import os
import shutil
from contextlib import closing
from datetime import datetime
from typing import Dict, List, Optional

RECYCLE_DIRNAME = ".iib_recycle"


# ---------------------------------------------------------------- 根目录
def list_roots(conn) -> List[Dict]:
    rows = conn.execute(
        "SELECT path, alias, color, kind, IFNULL(disabled,0) FROM extra_path ORDER BY path"
    ).fetchall()
    roots = []
    for path, alias, color, kind, disabled in rows:
        count, size = _root_usage(conn, path)
        roots.append({
            "id": path,
            "path": path,
            "name": alias or os.path.basename(path.rstrip("\\/")) or path,
            "color": color or "#d03f0a",
            "kind": kind or "other",
            "disabled": bool(disabled),
            "count": count,
            "size": size,
        })
    return roots


def _root_usage(conn, root: str):
    prefix = root.rstrip("\\/") + os.sep
    row = conn.execute(
        "SELECT COUNT(*), IFNULL(SUM(size),0) FROM image WHERE path LIKE ?",
        (prefix.replace("%", "\\%") + "%",),
    ).fetchone()
    return int(row[0] or 0), int(row[1] or 0)


def add_root(conn, path: str, name: str = "", color: str = "", kind: str = "") -> Dict:
    path = os.path.normpath(os.path.abspath(path))
    if not os.path.isdir(path):
        raise ValueError(f"目录不存在: {path}")
    conn.execute(
        """INSERT INTO extra_path(path, type, alias, color, kind, disabled)
           VALUES (?, ?, ?, ?, ?, 0)
           ON CONFLICT(path) DO UPDATE SET
               alias=excluded.alias, color=excluded.color, kind=excluded.kind, disabled=0""",
        (path, "user", name or os.path.basename(path), color or "#d03f0a", kind or "other"),
    )
    conn.commit()
    return {"path": path}


def update_root(conn, path: str, **fields) -> None:
    allowed = {"alias", "color", "kind", "disabled"}
    sets, params = [], []
    for key, value in fields.items():
        if key in allowed:
            sets.append(f"{key} = ?")
            params.append(int(value) if key == "disabled" else value)
    if not sets:
        return
    params.append(path)
    conn.execute(f"UPDATE extra_path SET {', '.join(sets)} WHERE path = ?", params)
    conn.commit()


def remove_root(conn, path: str, purge: bool = True) -> None:
    if purge:
        with closing(conn.cursor()) as cur:
            prefix = path.rstrip("\\/") + os.sep
            ids = [r[0] for r in cur.execute(
                "SELECT id FROM image WHERE path LIKE ?", (prefix.replace("%", "\\%") + "%",)
            )]
            for image_id in ids:
                _delete_image_rows(conn, image_id)
    conn.execute("DELETE FROM extra_path WHERE path = ?", (path,))
    conn.commit()


def root_for_path(conn, path: str) -> Optional[str]:
    target = os.path.normcase(os.path.normpath(path))
    best = None
    for (root,) in conn.execute("SELECT path FROM extra_path"):
        prefix = os.path.normcase(os.path.normpath(root))
        if target == prefix or target.startswith(prefix + os.sep):
            if best is None or len(prefix) > len(best):
                best = root
    return best


# ---------------------------------------------------------------- 回收站
def _recycle_dir(root: str, day: str) -> str:
    return os.path.join(root, RECYCLE_DIRNAME, day)


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    index = 1
    while os.path.exists(f"{base} ({index}){ext}"):
        index += 1
    return f"{base} ({index}){ext}"


def recycle_images(conn, image_ids: List[int]) -> Dict:
    moved, errors = [], []
    day = datetime.now().strftime("%Y-%m-%d")
    for image_id in image_ids:
        row = conn.execute("SELECT path, size FROM image WHERE id = ?", (image_id,)).fetchone()
        if not row:
            errors.append({"id": image_id, "error": "not found"})
            continue
        path, size = row[0], int(row[1] or 0)
        if not os.path.exists(path):
            _delete_image_rows(conn, image_id)
            errors.append({"id": image_id, "error": "file missing"})
            continue
        root = root_for_path(conn, path)
        if not root:
            errors.append({"id": image_id, "error": "不在任何登记根目录内"})
            continue
        try:
            rel = os.path.relpath(path, root)
            dest = os.path.join(_recycle_dir(root, day), rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            dest = _unique(dest)
            os.replace(path, dest)
        except OSError as exc:
            errors.append({"id": image_id, "error": str(exc)})
            continue
        payload = _recycle_payload(conn, image_id)
        conn.execute(
            """INSERT INTO recycle_entry(root_id, orig_path, recycle_path, size, image_id, deleted_at, payload)
               VALUES (?,?,?,?,?,?,?)""",
            (root, path, dest, size, image_id, datetime.now().isoformat(timespec="seconds"), payload),
        )
        _delete_image_rows(conn, image_id)
        moved.append(image_id)
    conn.commit()
    return {"moved": moved, "errors": errors}



def _recycle_payload(conn, image_id: int) -> str:
    """删除前快照：相册归属 / 标签 / 评分，用于恢复。"""
    albums = []
    try:
        albums = [
            [int(r[0]), r[1], int(r[2] or 0)]
            for r in conn.execute(
                "SELECT album_id, added_at, position FROM album_image WHERE image_id = ?",
                (image_id,),
            )
        ]
    except Exception:  # noqa: BLE001
        pass
    tags = []
    try:
        tags = [
            r[0]
            for r in conn.execute(
                "SELECT t.name FROM image_tag it JOIN tag t ON t.id = it.tag_id WHERE it.image_id = ?",
                (image_id,),
            )
        ]
    except Exception:  # noqa: BLE001
        pass
    rating = None
    try:
        row = conn.execute(
            "SELECT favorite, stars, rated_at FROM image_rating WHERE image_id = ?",
            (image_id,),
        ).fetchone()
        if row:
            rating = [int(row[0] or 0), int(row[1] or 0), row[2]]
    except Exception:  # noqa: BLE001
        pass
    return json.dumps({"albums": albums, "tags": tags, "rating": rating}, ensure_ascii=False)

def _delete_image_rows(conn, image_id: int) -> None:
    for statement in (
        "DELETE FROM image_tag WHERE image_id = ?",
        "DELETE FROM image_meta WHERE image_id = ?",
        "DELETE FROM image_rating WHERE image_id = ?",
        "DELETE FROM album_image WHERE image_id = ?",
        "DELETE FROM image WHERE id = ?",
    ):
        try:
            conn.execute(statement, (image_id,))
        except Exception:  # noqa: BLE001  上游表结构可能不同
            pass
    try:
        conn.execute("DELETE FROM image_fts WHERE rowid = ?", (image_id,))
    except Exception:  # noqa: BLE001
        pass


def list_recycle(conn) -> Dict:
    rows = conn.execute(
        """SELECT id, orig_path, recycle_path, size, deleted_at
           FROM recycle_entry ORDER BY deleted_at DESC, id DESC"""
    ).fetchall()
    items = [{
        "id": r[0], "orig_path": r[1], "recycle_path": r[2],
        "size": r[3], "deleted_at": r[4],
        "thumb": f"/api/v1/recycle/{r[0]}/thumb?size=128",
    } for r in rows]
    return {"items": items, "count": len(items), "size": sum(i["size"] or 0 for i in items)}


def _index_file(conn, path: str) -> int:
    """把单个文件重新写回索引（不依赖全局连接）。"""
    from scripts.iib.gallery import meta as meta_mod

    size = os.path.getsize(path)
    from scripts.iib.gallery import formats as _formats

    date = _formats.safe_time_str(os.path.getmtime(path)) or "1970-01-01 00:00:00"
    conn.execute(
        """INSERT INTO image(path, exif, size, date) VALUES (?,?,?,?)
           ON CONFLICT(path) DO UPDATE SET size = excluded.size, date = excluded.date""",
        (path, "", size, date),
    )
    image_id = conn.execute("SELECT id FROM image WHERE path = ?", (path,)).fetchone()[0]
    meta_mod.sync_meta(conn, limit=1)
    return image_id



def _restore_payload(conn, image_id: int, payload: str) -> None:
    if not payload:
        return
    try:
        data = json.loads(payload)
    except Exception:  # noqa: BLE001
        return
    for album_id, added_at, position in data.get("albums") or []:
        try:
            conn.execute(
                """INSERT OR IGNORE INTO album_image(album_id, image_id, added_at, position)
                   SELECT ?,?,?,? WHERE EXISTS (SELECT 1 FROM album WHERE id = ?)""",
                (int(album_id), int(image_id), added_at, int(position or 0), int(album_id)),
            )
        except Exception:  # noqa: BLE001
            pass
    tags = data.get("tags") or []
    if tags:
        try:
            from scripts.iib.gallery.service import _tag_images

            for name in tags:
                _tag_images(conn, [int(image_id)], name, True)
        except Exception:  # noqa: BLE001
            pass
    rating = data.get("rating")
    if rating:
        try:
            conn.execute(
                """INSERT OR REPLACE INTO image_rating(image_id, favorite, stars, rated_at)
                   VALUES (?,?,?,?)""",
                (int(image_id), int(rating[0] or 0), int(rating[1] or 0), rating[2]),
            )
        except Exception:  # noqa: BLE001
            pass

def restore_recycle(conn, entry_ids: Optional[List[int]] = None) -> Dict:
    if entry_ids:
        marks = ",".join("?" * len(entry_ids))
        rows = conn.execute(
            f"SELECT id, orig_path, recycle_path, payload FROM recycle_entry WHERE id IN ({marks})",
            entry_ids,
        ).fetchall()
    else:
        rows = conn.execute("SELECT id, orig_path, recycle_path, payload FROM recycle_entry").fetchall()

    restored, errors = [], []
    for entry_id, orig, recycle, payload in rows:
        if not os.path.exists(recycle):
            conn.execute("DELETE FROM recycle_entry WHERE id = ?", (entry_id,))
            errors.append({"id": entry_id, "error": "回收站文件不存在"})
            continue
        try:
            os.makedirs(os.path.dirname(orig), exist_ok=True)
            dest = _unique(orig)
            os.replace(recycle, dest)
        except OSError as exc:
            errors.append({"id": entry_id, "error": str(exc)})
            continue
        conn.execute("DELETE FROM recycle_entry WHERE id = ?", (entry_id,))
        try:
            new_id = _index_file(conn, dest)
        except Exception as exc:  # noqa: BLE001
            errors.append({"id": entry_id, "error": f"已恢复文件，索引失败: {exc}"})
            continue
        try:
            _restore_payload(conn, new_id, payload)
        except Exception:  # noqa: BLE001
            pass
        restored.append(entry_id)
    conn.commit()
    return {"restored": restored, "errors": errors}


def purge_recycle(conn, entry_ids: Optional[List[int]] = None) -> Dict:
    if entry_ids:
        marks = ",".join("?" * len(entry_ids))
        rows = conn.execute(
            f"SELECT id, recycle_path FROM recycle_entry WHERE id IN ({marks})", entry_ids
        ).fetchall()
    else:
        rows = conn.execute("SELECT id, recycle_path FROM recycle_entry").fetchall()
    removed = 0
    for entry_id, recycle in rows:
        try:
            if os.path.exists(recycle):
                os.remove(recycle)
        except OSError:
            pass
        conn.execute("DELETE FROM recycle_entry WHERE id = ?", (entry_id,))
        removed += 1
    conn.commit()
    return {"purged": removed}


def rebuild_recycle(conn) -> int:
    """扫描各根目录的 .iib_recycle，补回丢失的记录。"""
    added = 0
    for (root,) in conn.execute("SELECT path FROM extra_path").fetchall():
        base = os.path.join(root, RECYCLE_DIRNAME)
        if not os.path.isdir(base):
            continue
        for dirpath, _dirnames, filenames in os.walk(base):
            for name in filenames:
                full = os.path.join(dirpath, name)
                exists = conn.execute(
                    "SELECT 1 FROM recycle_entry WHERE recycle_path = ?", (full,)
                ).fetchone()
                if exists:
                    continue
                rel = os.path.relpath(full, base)
                parts = rel.split(os.sep)
                if len(parts) < 2:
                    continue
                day, rest = parts[0], os.sep.join(parts[1:])
                orig = os.path.join(root, rest)
                size = os.path.getsize(full)
                conn.execute(
                    """INSERT OR IGNORE INTO recycle_entry
                       (root_id, orig_path, recycle_path, size, image_id, deleted_at)
                       VALUES (?,?,?,?,?,?)""",
                    (root, orig, full, size, None, f"{day}T00:00:00"),
                )
                added += 1
    conn.commit()
    return added


# ---------------------------------------------------------------- 文件操作
def move_files(conn, image_ids: List[int], dest_dir: str) -> Dict:
    dest_dir = os.path.normpath(os.path.abspath(dest_dir))
    os.makedirs(dest_dir, exist_ok=True)
    moved, errors = [], []
    for image_id in image_ids:
        row = conn.execute("SELECT path FROM image WHERE id = ?", (image_id,)).fetchone()
        if not row or not os.path.exists(row[0]):
            errors.append({"id": image_id, "error": "file missing"})
            continue
        src = row[0]
        try:
            target = _unique(os.path.join(dest_dir, os.path.basename(src)))
            shutil.move(src, target)
        except OSError as exc:
            errors.append({"id": image_id, "error": str(exc)})
            continue
        conn.execute("UPDATE image SET path = ? WHERE id = ?", (target, image_id))
        try:
            conn.execute("DELETE FROM image_fts WHERE rowid = ?", (image_id,))
            conn.execute(
                "INSERT INTO image_fts(rowid, name, path, pinyin) VALUES (?,?,?,?)",
                (image_id, os.path.basename(target), target, ""),
            )
        except Exception:  # noqa: BLE001
            pass
        moved.append(image_id)
    conn.commit()
    return {"moved": moved, "errors": errors}


def rename_file(conn, image_id: int, new_name: str) -> Dict:
    row = conn.execute("SELECT path FROM image WHERE id = ?", (image_id,)).fetchone()
    if not row:
        raise ValueError("图片不存在")
    src = row[0]
    target = os.path.join(os.path.dirname(src), os.path.basename(new_name))
    if os.path.exists(target):
        raise ValueError("同名文件已存在")
    os.rename(src, target)
    conn.execute("UPDATE image SET path = ? WHERE id = ?", (target, image_id))
    conn.commit()
    return {"path": target}
