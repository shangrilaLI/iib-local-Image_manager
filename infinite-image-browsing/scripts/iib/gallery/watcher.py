"""文件系统监听：定期比对目录快照，自动索引新增/修改、清理删除。"""

import os
import threading
import time
from datetime import datetime
from typing import Dict

from scripts.iib.gallery import formats

STATE: Dict = {
    "enabled": False,
    "revision": 0,
    "last_change": None,
    "checked_at": None,
    "indexed": 0,
    "removed": 0,
    "error": None,
}

INTERVAL = 5
_snapshot: Dict[str, tuple] = {}
_started = {"value": False}


def status() -> Dict:
    return dict(STATE, watched=len(_snapshot))


def start() -> None:
    if _started["value"]:
        return
    _started["value"] = True
    threading.Thread(target=_loop, name="gallery-watcher", daemon=True).start()


def _excluded(name: str) -> bool:
    try:
        from scripts.iib import tool

        return tool._is_excluded_dir(name)
    except Exception:  # noqa: BLE001
        return False


def _loop() -> None:
    from scripts.iib.db.datamodel import DataBase
    from scripts.iib.gallery import scanner, service, store

    while True:
        time.sleep(INTERVAL)
        try:
            conn = DataBase.get_conn()
            settings = service.get_settings(conn)
            enabled = bool(settings.get("watch"))
            STATE["enabled"] = enabled
            if not enabled:
                continue
            if scanner.status().get("running"):
                continue

            roots = [r["path"] for r in store.list_roots(conn) if not r["disabled"]]
            if not roots:
                continue

            first_run = not _snapshot
            changed = removed = 0
            seen = set()
            for root in roots:
                if not os.path.isdir(root):
                    continue
                for base, dirs, names in os.walk(root):
                    dirs[:] = [d for d in dirs if not d.startswith(".") and not _excluded(d)]
                    for name in names:
                        if os.path.splitext(name)[1].lower() not in formats.ALL_MEDIA_EXTS:
                            continue
                        full = os.path.join(base, name)
                        try:
                            stat = os.stat(full)
                        except OSError:
                            continue
                        seen.add(full)
                        key = (stat.st_size, int(stat.st_mtime))
                        if _snapshot.get(full) == key:
                            continue
                        _snapshot[full] = key
                        if first_run:
                            continue
                        try:
                            store._index_file(conn, full)
                            changed += 1
                        except Exception:  # noqa: BLE001
                            pass

            all_roots = store.list_roots(conn)
            keep_prefixes = [
                os.path.normcase(r["path"].rstrip("\\/") + os.sep)
                for r in all_roots
                if r["disabled"] or not os.path.isdir(r["path"])
            ]

            def _under_kept(path: str) -> bool:
                norm = os.path.normcase(path)
                return any(norm.startswith(prefix) for prefix in keep_prefixes)

            for full in list(_snapshot.keys()):
                if full in seen:
                    continue
                # 停用的根目录、或暂不可用的盘：保留索引与相册关联，不删行
                if _under_kept(full):
                    continue
                del _snapshot[full]
                if first_run:
                    continue
                row = conn.execute("SELECT id FROM image WHERE path = ?", (full,)).fetchone()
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

            if changed or removed:
                conn.commit()
                STATE["revision"] = int(STATE["revision"]) + 1
                STATE["last_change"] = datetime.now().isoformat(timespec="seconds")
                STATE["indexed"] = int(STATE["indexed"]) + changed
                STATE["removed"] = int(STATE["removed"]) + removed
                try:
                    from scripts.iib.gallery import meta as meta_mod

                    meta_mod.sync_meta(conn, limit=200)
                except Exception:  # noqa: BLE001
                    pass
            STATE["checked_at"] = datetime.now().isoformat(timespec="seconds")
            STATE["error"] = None
        except Exception as exc:  # noqa: BLE001
            STATE["error"] = f"{type(exc).__name__}: {exc}"
