"""带进度的扫描器：统计 → 增量索引 → 清理失效行。"""

import os
import threading
import time
from datetime import datetime
from typing import Dict, List

from scripts.iib.gallery import formats

STATE: Dict = {
    "running": False,
    "paused": False,
    "cancel": False,
    "phase": "idle",
    "total": 0,
    "done": 0,
    "added": 0,
    "removed": 0,
    "current": "",
    "started": None,
    "finished": None,
    "error": None,
}

_lock = threading.Lock()
_thread = None


def status() -> Dict:
    return dict(STATE)


def _reset(phase: str = "count") -> None:
    STATE.update(
        running=True, paused=False, cancel=False, phase=phase, total=0, done=0,
        added=0, removed=0, current="", started=datetime.now().isoformat(timespec="seconds"),
        finished=None, error=None,
    )


def start(roots: List[str]) -> Dict:
    global _thread
    with _lock:
        if STATE["running"]:
            return {"started": False, "already": True}
        _reset()
        _thread = threading.Thread(target=_run, args=(list(roots),), name="gallery-scan", daemon=True)
        _thread.start()
    return {"started": True}


def pause() -> Dict:
    if STATE["running"]:
        STATE["paused"] = True
    return status()


def resume() -> Dict:
    STATE["paused"] = False
    return status()


def cancel() -> Dict:
    STATE["cancel"] = True
    STATE["paused"] = False
    return status()


def _wait_if_paused() -> bool:
    """返回 False 表示被取消。"""
    while STATE["paused"] and not STATE["cancel"]:
        time.sleep(0.25)
    return not STATE["cancel"]


def _run(roots: List[str]) -> None:
    from scripts.iib.db.datamodel import DataBase
    from scripts.iib.gallery import store

    conn = DataBase.get_conn()
    try:
        files: List[str] = []
        for root in roots:
            if not os.path.isdir(root):
                continue
            for base, dirs, names in os.walk(root):
                dirs[:] = [
                    d for d in dirs
                    if not d.startswith(".") and not _excluded(d)
                ]
                for name in names:
                    if os.path.splitext(name)[1].lower() in formats.ALL_MEDIA_EXTS:
                        files.append(os.path.join(base, name))
                if STATE["cancel"]:
                    break

        STATE["phase"] = "index"
        STATE["total"] = len(files)
        known = {row[0] for row in conn.execute("SELECT path FROM image")}

        for path in files:
            if not _wait_if_paused():
                break
            STATE["current"] = path
            try:
                stat = os.stat(path)
            except OSError:
                STATE["done"] += 1
                continue
            date = formats.safe_time_str(stat.st_mtime) or "1970-01-01 00:00:00"
            row = conn.execute(
                "SELECT id, size, date FROM image WHERE path = ?", (path,)
            ).fetchone()
            if row and row[1] == stat.st_size and row[2] == date:
                STATE["done"] += 1
                continue
            try:
                store._index_file(conn, path)
                STATE["added"] += 1
            except Exception:  # noqa: BLE001
                pass
            STATE["done"] += 1
            # 分批提交，避免长时间持有写事务让前端读取排队
            if STATE["done"] % 20 == 0:
                conn.commit()
                time.sleep(0.005)

        if not STATE["cancel"]:
            STATE["phase"] = "cleanup"
            removed = 0
            for path in list(known):
                if not os.path.exists(path) and any(
                    os.path.normcase(path).startswith(os.path.normcase(r.rstrip("\\/")) + os.sep)
                    for r in roots
                ):
                    row = conn.execute("SELECT id FROM image WHERE path = ?", (path,)).fetchone()
                    if not row:
                        continue
                    image_id = row[0]
                    for table in ("image_tag", "image_meta", "image_rating", "album_image"):
                        try:
                            conn.execute(f"DELETE FROM {table} WHERE image_id = ?", (image_id,))
                        except Exception:  # noqa: BLE001
                            pass
                    try:
                        conn.execute("DELETE FROM image_fts WHERE rowid = ?", (image_id,))
                    except Exception:  # noqa: BLE001
                        pass
                    conn.execute("DELETE FROM image WHERE id = ?", (image_id,))
                    removed += 1
            conn.commit()
            STATE["removed"] = removed

            STATE["phase"] = "meta"
            from scripts.iib.gallery import meta as meta_mod

            meta_mod.sync_meta(conn, limit=100000, roots=roots)

        STATE["phase"] = "done"
        STATE["finished"] = datetime.now().isoformat(timespec="seconds")
    except Exception as exc:  # noqa: BLE001
        STATE["error"] = f"{type(exc).__name__}: {exc}"
        STATE["phase"] = "error"
    finally:
        STATE["running"] = False
        STATE["current"] = ""


def _excluded(name: str) -> bool:
    try:
        from scripts.iib import tool

        return tool._is_excluded_dir(name)
    except Exception:  # noqa: BLE001
        return False
