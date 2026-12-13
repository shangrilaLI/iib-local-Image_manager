"""`/api/v1` 路由：图库、相册、搜索、回收站、统计、设置。"""

from __future__ import annotations

import hashlib
import builtins
import io
import os
from pathlib import Path
import zipfile
import subprocess
import sys
import threading
from contextlib import closing
from typing import Dict, List, Optional

from fastapi import APIRouter, Body, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from urllib.parse import quote
from pydantic import BaseModel

from scripts.iib.db.datamodel import DataBase
from scripts.iib.gallery import formats
from scripts.iib.gallery import meta as meta_mod
from scripts.iib.gallery import service, store
from scripts.iib.gallery.formats import open_image
from scripts.iib.gallery.schema import migrate
from scripts.iib.tool import get_cache_dir

router = APIRouter()

_thumb_lock = threading.Lock()


def _conn():
    return DataBase.get_conn()


# ---------------------------------------------------------------- 媒体
def _thumb_path(path: str, size: int, mtime: float) -> str:
    base = get_cache_dir() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
    key = hashlib.md5(f"{path}|{mtime}|{size}".encode("utf-8")).hexdigest()
    folder = os.path.join(base, "gallery", key[:2])
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{key}.webp")


def _cache_limit_bytes() -> int:
    try:
        value = str(service.get_settings(_conn()).get("cacheMax", "8 GB"))
        num, unit = float(value.split()[0]), value.split()[-1].upper()
        return int(num * (1024 ** 3 if unit == "GB" else 1024 ** 2))
    except Exception:  # noqa: BLE001
        return 8 * 1024 ** 3


_thumb_writes = {"n": 0}


def _enforce_cache_limit() -> None:
    """按最久未用淘汰，把缓存压到上限的 90% 以下。"""
    import shutil

    base = os.path.join(get_cache_dir() or "", "gallery")
    if not os.path.isdir(base):
        return
    limit = _cache_limit_bytes()
    files, total = [], 0
    for dirpath, _dirnames, filenames in os.walk(base):
        for name in filenames:
            full = os.path.join(dirpath, name)
            try:
                stat = os.stat(full)
            except OSError:
                continue
            files.append((stat.st_mtime, stat.st_size, full))
            total += stat.st_size
    if total <= limit:
        return
    for _mtime, size, full in sorted(files):
        if total <= limit * 0.9:
            break
        try:
            os.remove(full)
            total -= size
        except OSError:
            pass


def _ensure_video_thumb(path: str, size: int) -> str:
    mtime = os.path.getmtime(path)
    target = _thumb_path(path, size, mtime)
    if os.path.exists(target):
        return target
    with _thumb_lock:
        if os.path.exists(target):
            return target
        from scripts.iib.gallery import formats as fmt

        img = fmt.video_frame(path).convert("RGB")
        img.thumbnail((size, size))
        tmp = target + ".tmp"
        img.save(tmp, "WEBP", quality=82, method=1)
        os.replace(tmp, target)
    return target


def _ensure_thumb(path: str, size: int) -> str:
    mtime = os.path.getmtime(path)
    target = _thumb_path(path, size, mtime)
    if os.path.exists(target):
        return target
    with _thumb_lock:
        if os.path.exists(target):
            return target
        with open_image(path) as img:
            img.draft("RGB", (size * 2, size * 2))
            img = img.convert("RGB")
            img.thumbnail((size, size))
            tmp = target + ".tmp"
            img.save(tmp, "WEBP", quality=82, method=1)
        os.replace(tmp, target)
        _thumb_writes["n"] += 1
        if _thumb_writes["n"] % 50 == 0:
            try:
                _enforce_cache_limit()
            except Exception:  # noqa: BLE001
                pass
    return target


@router.get("/folders")
def folders(path: str = ""):
    return service.list_folders(_conn(), path)


class RevealReq(BaseModel):
    path: str
    select: bool = True


class ExportAlbumReq(BaseModel):
    dest: str


@router.post("/albums/{album_id}/export")
def export_album(album_id: int, req: ExportAlbumReq):
    """相册导出为文件夹：复制（不移动）到目标目录，重名自动加后缀。"""
    import shutil

    dest = os.path.abspath(req.dest.strip())
    if not dest:
        raise HTTPException(400, "请填写目标目录")
    os.makedirs(dest, exist_ok=True)
    conn = _conn()
    rows = conn.execute(
        """SELECT i.path FROM album_image ai JOIN image i ON i.id = ai.image_id
           WHERE ai.album_id = ? ORDER BY ai.position, ai.image_id""",
        (int(album_id),),
    ).fetchall()
    copied = skipped = 0
    for (src,) in rows:
        if not src or not os.path.isfile(src):
            skipped += 1
            continue
        base = os.path.basename(src)
        target = os.path.join(dest, base)
        i = 1
        while os.path.exists(target):
            stem, ext = os.path.splitext(base)
            target = os.path.join(dest, f"{stem}_{i}{ext}")
            i += 1
        try:
            shutil.copy2(src, target)
            copied += 1
        except OSError:
            skipped += 1
    return {"dest": dest, "copied": copied, "skipped": skipped}


@router.get("/photos/download")
def download_photos(ids: str = Query(""), album_id: int = 0, name: str = Query("")):
    """打包下载：ids=1,2,3 或 album_id=1；返回 zip 流。"""
    conn = _conn()
    if album_id:
        rows = conn.execute(
            """SELECT i.path FROM album_image ai JOIN image i ON i.id = ai.image_id
               WHERE ai.album_id = ? ORDER BY ai.position, ai.image_id""",
            (int(album_id),),
        ).fetchall()
    else:
        id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()]
        if not id_list:
            raise HTTPException(400, "没有选择图片")
        marks = ",".join("?" * len(id_list))
        rows = conn.execute(f"SELECT path FROM image WHERE id IN ({marks})", id_list).fetchall()
    paths = [r[0] for r in rows if r[0] and os.path.isfile(r[0])]
    if not paths:
        raise HTTPException(404, "没有可下载的文件")
    buf = io.BytesIO()
    used = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for src in paths:
            base = os.path.basename(src)
            arc = base
            i = 1
            while arc in used:
                stem, ext = os.path.splitext(base)
                arc = f"{stem}_{i}{ext}"
                i += 1
            used.add(arc)
            zf.write(src, arc)
    buf.seek(0)
    filename = f"{name or ('album-' + str(album_id))}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/system/reveal")
def system_reveal(req: RevealReq):
    """在系统文件管理器中定位文件/打开文件夹（只允许库内路径）。"""
    target = os.path.abspath(req.path)
    if not os.path.exists(target):
        raise HTTPException(404, "路径不存在")
    conn = _conn()
    roots = [r["path"] for r in store.list_roots(conn)]
    try:
        roots.append(get_cache_dir())
    except Exception:  # noqa: BLE001
        pass
    try:
        roots.append(os.path.dirname(DataBase.get_db_file_path()))
    except Exception:  # noqa: BLE001
        pass
    norm = os.path.normcase(os.path.normpath(target))
    allowed = any(
        norm == os.path.normcase(os.path.normpath(r)) or
        norm.startswith(os.path.normcase(os.path.normpath(r.rstrip("\\/"))) + os.sep)
        for r in roots
    )
    if not allowed:
        raise HTTPException(403, "只允许打开库内路径")
    try:
        if os.name == "nt":
            if '"' in target:
                raise HTTPException(400, "路径包含非法字符")
            if os.path.isdir(target) or not req.select:
                folder = target if os.path.isdir(target) else os.path.dirname(target)
                subprocess.Popen(f'explorer "{folder}"')
            else:
                subprocess.Popen(f'explorer /select,"{target}"')
        elif sys.platform == "darwin":
            if req.select and os.path.isfile(target):
                subprocess.Popen(["open", "-R", target])
            else:
                subprocess.Popen(["open", target if os.path.isdir(target) else os.path.dirname(target)])
        else:
            subprocess.Popen(["xdg-open", target if os.path.isdir(target) else os.path.dirname(target)])
    except OSError as exc:
        raise HTTPException(500, f"打开失败: {exc}") from exc
    return {"ok": True, "path": target}


@router.get("/photos/{image_id}/thumb")
def photo_thumb(image_id: int, size: int = 256):
    size = max(64, min(int(size), 1024))
    row = _conn().execute("SELECT path FROM image WHERE id = ?", (image_id,)).fetchone()
    if not row or not os.path.exists(row[0]):
        raise HTTPException(404, "image not found")
    try:
        if formats.is_video(row[0]):
            thumb = _ensure_video_thumb(row[0], size)
        else:
            thumb = _ensure_thumb(row[0], size)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(415, f"cannot decode: {exc}") from exc
    return FileResponse(thumb, media_type="image/webp",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


VIDEO_EXTS = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".flv", ".3gp", ".mpg", ".mpeg", ".ts"}
VIDEO_MIME = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
    ".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".wmv": "video/x-ms-wmv", ".flv": "video/x-flv", ".3gp": "video/3gpp",
    ".mpg": "video/mpeg", ".mpeg": "video/mpeg", ".ts": "video/mp2t",
}

BROWSER_SAFE_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".webp", ".avif", ".bmp", ".ico"}


def _preview_path(path: str, max_side: int) -> str:
    base = get_cache_dir() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
    key = hashlib.md5(f"preview|{path}|{os.path.getmtime(path)}|{max_side}".encode()).hexdigest()
    folder = os.path.join(base, "gallery", "preview", key[:2])
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{key}.jpg")


@router.get("/photos/{image_id}/file")
def photo_file(image_id: int, format: str = "", max_side: int = Query(0, alias="max")):
    row = _conn().execute("SELECT path FROM image WHERE id = ?", (image_id,)).fetchone()
    if not row or not os.path.exists(row[0]):
        raise HTTPException(404, "image not found")
    path = row[0]

    # 快速连看：按长边降采样成 JPEG（缓存目录，可被“清理缓存”带走）
    if max_side:
        side = builtins.max(320, builtins.min(int(max_side), 4096))
        target = _preview_path(path, side)
        if not os.path.exists(target):
            with open_image(path) as img:
                img = img.convert("RGB")
                img.thumbnail((side, side))
                tmp = target + ".tmp"
                img.save(tmp, "JPEG", quality=86)
            os.replace(tmp, target)
        return FileResponse(target, media_type="image/jpeg")

    ext = os.path.splitext(path)[1].lower()
    if ext in VIDEO_EXTS:
        return FileResponse(path, media_type=VIDEO_MIME.get(ext, "video/mp4"))
    # 浏览器不认识的格式（HEIC/TIFF/JXL/RAW）统一转成 JPEG 再返回
    need_transcode = format == "jpeg" or ext not in BROWSER_SAFE_EXTS
    if need_transcode:
        target = _thumb_path(path, 2400, os.path.getmtime(path)).replace(".webp", ".jpg")
        if not os.path.exists(target):
            with open_image(path) as img:
                img.convert("RGB").save(target, "JPEG", quality=90)
        return FileResponse(target, media_type="image/jpeg")
    return FileResponse(path)


# ---------------------------------------------------------------- 照片
@router.get("/photos")
def list_photos(
    q: str = "", album_id: Optional[int] = None, tag: str = "", root: str = "",
    camera: str = "", format: str = "", date_from: str = "", date_to: str = "",
    min_width: Optional[int] = None, ratio: str = "", favorite: int = 0,
    min_stars: Optional[int] = None, hue: str = "", collapse: int = 0,
    cursor: str = "", limit: int = 100, sort: str = "taken_desc", dir: str = "",
    min_size: Optional[int] = None, max_size: Optional[int] = None,
    offset: int = 0, album_scope: str = "", album_recursive: int = 0,
    dir_subtree: int = 0,
):
    conn = _conn()
    result = service.query_photos(conn, {
        "q": q, "album_id": album_id, "tag": tag, "root": root, "camera": camera,
        "format": format, "date_from": date_from, "date_to": date_to,
        "min_width": min_width, "ratio": ratio, "favorite": favorite,
        "min_stars": min_stars, "hue": hue, "collapse": collapse,
        "cursor": cursor, "limit": limit, "sort": sort, "dir": dir,
        "min_size": min_size, "max_size": max_size, "offset": offset,
        "album_scope": album_scope, "album_recursive": album_recursive,
        "dir_subtree": dir_subtree,
    })
    if result["items"]:
        _annotate_duplicates(conn, result["items"])
    return result


def _annotate_duplicates(conn, items: List[Dict]) -> None:
    """给每张图补上同像素数量，供网格显示 ×N 角标。"""
    ids = [p["id"] for p in items]
    if not ids:
        return
    marks = ",".join("?" * len(ids))
    prefix_sql = ""
    prefix_args: List[str] = []
    try:
        for root in service._disabled_roots(conn):
            prefix_sql += " AND i2.path NOT LIKE ? ESCAPE '\\'"
            prefix_args.append(service._like_prefix(root.rstrip("\\/") + os.sep))
        rows = conn.execute(
            f"""SELECT h.image_id,
                       (SELECT COUNT(*) FROM image_hash h2
                          JOIN image i2 ON i2.id = h2.image_id
                         WHERE h2.pixel_sha = h.pixel_sha{prefix_sql})
                FROM image_hash h WHERE h.image_id IN ({marks})""",
            prefix_args + list(ids),
        ).fetchall()
    except Exception:  # noqa: BLE001
        return
    counts = {int(r[0]): int(r[1]) for r in rows}
    for photo in items:
        count = counts.get(photo["id"], 0)
        photo["dup"] = count if count > 1 else 0


@router.get("/photos/{image_id}/similar")
def similar(image_id: int, threshold: int = 8, limit: int = 60):
    conn = _conn()
    row = conn.execute("SELECT phash FROM image_hash WHERE image_id = ?", (image_id,)).fetchone()
    if not row or row[0] is None:
        return {"items": [], "count": 0, "hint": "该图还没有 pHash，先到重复图页点「重新计算」"}
    return service.similar_photos(conn, int(row[0]), threshold, limit)


@router.post("/search/similar")
async def search_similar(file: UploadFile = File(...), threshold: int = 8, limit: int = 60):
    """上传一张图，在库里找相似。"""
    import tempfile

    from scripts.iib.gallery.formats import register_decoders

    register_decoders()
    suffix = os.path.splitext(file.filename or "")[1] or ".jpg"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    try:
        from scripts.iib.image_hash import hash_image

        _sha, _gray, phash = hash_image(tmp_path)
        if phash is None:
            raise ValueError("无法计算该图的指纹")
        result = service.similar_photos(_conn(), int(phash), threshold, limit)
        result["query_phash"] = phash
        return result
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"相似图失败: {exc}") from exc
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


@router.get("/photos/{image_id}/duplicates")
def photo_duplicates(image_id: int):
    """返回与该图完全相同的所有图片（用于“展开重复”）。"""
    conn = _conn()
    row = conn.execute("SELECT pixel_sha FROM image_hash WHERE image_id = ?", (image_id,)).fetchone()
    if not row or not row[0]:
        return {"items": _photos_by_id(conn, image_id), "count": 1}
    ids = [r[0] for r in conn.execute(
        "SELECT image_id FROM image_hash WHERE pixel_sha = ?", (row[0],)
    )]
    return {"items": _photos_by_ids(conn, ids), "count": len(ids)}


def _photos_by_id(conn, image_id: int) -> List[Dict]:
    rows = conn.execute(
        f"SELECT {service.PHOTO_FIELDS} {service.PHOTO_JOINS} WHERE i.id = ?", (image_id,)
    ).fetchall()
    return [service._row_to_photo(r) for r in rows]


def _photos_by_ids(conn, ids: List[int]) -> List[Dict]:
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    sql = f"SELECT {service.PHOTO_FIELDS} {service.PHOTO_JOINS} WHERE i.id IN ({marks})"
    args: List = list(ids)
    for root in service._disabled_roots(conn):
        sql += " AND i.path NOT LIKE ? ESCAPE '\\'"
        args.append(service._like_prefix(root.rstrip("\\/") + os.sep))
    rows = conn.execute(sql, args).fetchall()
    return [service._row_to_photo(r) for r in rows]


@router.get("/photos/{image_id}")
def get_photo(image_id: int):
    result = service.query_photos(_conn(), {"limit": 1, "cursor": ""})
    rows = _conn().execute(
        f"""SELECT {service.PHOTO_FIELDS} {service.PHOTO_JOINS} WHERE i.id = ?""", (image_id,)
    ).fetchall()
    if not rows:
        raise HTTPException(404, "image not found")
    photo = service._row_to_photo(rows[0])
    photo["albums"] = [dict(zip(("id", "name"), r)) for r in _conn().execute(
        """SELECT a.id, a.name FROM album a JOIN album_image ai ON ai.album_id = a.id
           WHERE ai.image_id = ?""", (image_id,))]
    photo["tags"] = [r[0] for r in _conn().execute(
        """SELECT t.name FROM tag t JOIN image_tag it ON it.tag_id = t.id WHERE it.image_id = ?""",
        (image_id,))]
    return photo


class RatingReq(BaseModel):
    ids: List[int]
    favorite: Optional[bool] = None
    stars: Optional[int] = None


@router.post("/photos/rating")
def set_rating(req: RatingReq):
    stars = None if req.stars is None else max(0, min(int(req.stars), 5))
    return service.set_rating(_conn(), req.ids, req.favorite, stars)


class RecycleReq(BaseModel):
    ids: List[int]


@router.post("/photos/recycle")
def recycle(req: RecycleReq):
    return store.recycle_images(_conn(), req.ids)


# ---------------------------------------------------------------- 时间线 / 搜索
@router.get("/timeline")
def get_timeline(bucket: str = "day", limit: int = 300, q: str = ""):
    return service.timeline(_conn(), {"bucket": bucket, "limit": limit, "q": q})


@router.get("/search")
def search(
    q: str = "", limit: int = 100, album_id: Optional[int] = None, tag: str = "",
    root: str = "", camera: str = "", format: str = "", date_from: str = "",
    date_to: str = "", min_width: Optional[int] = None, ratio: str = "",
    favorite: int = 0, min_stars: Optional[int] = None, hue: str = "",
    min_size: Optional[int] = None, max_size: Optional[int] = None,
):
    params = {
        "q": q, "limit": limit, "album_id": album_id, "tag": tag, "root": root,
        "camera": camera, "format": format, "date_from": date_from, "date_to": date_to,
        "min_width": min_width, "ratio": ratio, "favorite": favorite,
        "min_stars": min_stars, "hue": hue, "min_size": min_size, "max_size": max_size,
    }
    photos = service.query_photos(_conn(), params)
    albums = [a for a in service.list_albums(_conn())["items"]
              if q and q.lower() in a["name"].lower()]
    for album in albums:
        album["thumb"] = album.get("cover")
    return {"photos": photos, "albums": albums, "q": q}


# ---------------------------------------------------------------- 相册
@router.get("/albums")
def get_albums():
    return service.list_albums(_conn())


class AlbumReq(BaseModel):
    name: str
    parent_id: Optional[int] = None
    kind: str = "manual"
    rule: Optional[Dict] = None
    description: str = ""


@router.post("/albums")
def create_album(req: AlbumReq):
    try:
        return service.create_album(_conn(), req.name, req.parent_id, req.kind, req.rule, req.description)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class AlbumPatch(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    cover_image_id: Optional[int] = None
    parent_id: Optional[int] = None
    sort_order: Optional[int] = None
    rule: Optional[Dict] = None
    color: Optional[str] = None
    icon: Optional[str] = None


@router.patch("/albums/{album_id}")
def patch_album(album_id: int, req: AlbumPatch):
    fields = req.dict(exclude_none=True)
    if "rule" in fields:
        fields["rule_json"] = fields.pop("rule")
    try:
        service.update_album(_conn(), album_id, **fields)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@router.delete("/albums/{album_id}")
def remove_album(album_id: int):
    service.delete_album(_conn(), album_id)
    return {"ok": True}


@router.get("/albums/{album_id}/photos")
def album_photos(album_id: int, limit: int = 200, collapse: int = 1, order: str = "taken"):
    try:
        return service.album_photos(_conn(), album_id, {"limit": limit, "collapse": collapse, "order": order})
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


class AlbumOrder(BaseModel):
    ids: List[int]


@router.post("/albums/{album_id}/order")
def album_order(album_id: int, req: AlbumOrder):
    return service.reorder_album(_conn(), album_id, req.ids)


class AlbumMembers(BaseModel):
    ids: List[int]


@router.post("/albums/{album_id}/photos")
def add_members(album_id: int, req: AlbumMembers):
    try:
        return service.add_album_members(_conn(), album_id, req.ids)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class FolderAddReq(BaseModel):
    path: str
    recursive: bool = True


@router.post("/albums/{album_id}/add-folder")
def add_folder(album_id: int, req: FolderAddReq):
    """把整个文件夹（含子目录）加进相册。"""
    try:
        return service.add_folder_to_album(_conn(), album_id, req.path, req.recursive)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/albums/from-folder")
def album_from_folder(req: FolderAddReq, name: str = ""):
    """用某个文件夹新建相册，并把其中图片全部加进去。"""
    base = os.path.normpath(req.path)
    if not os.path.isdir(base):
        raise HTTPException(400, "目录不存在")
    album_name = (name or "").strip() or os.path.basename(base.rstrip("\\/")) or "新相册"
    try:
        album = service.create_album(_conn(), album_name)
        result = service.add_folder_to_album(_conn(), album["id"], base, req.recursive)
        return {
            "id": album["id"], "name": album_name, "path": base,
            "matched": result["matched"], "added": result["added"],
        }
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/albums/{album_id}/photos")
def remove_members(album_id: int, req: AlbumMembers):
    return service.remove_album_members(_conn(), album_id, req.ids)


# ---------------------------------------------------------------- 根目录
@router.get("/library/roots")
def get_roots():
    return {"items": store.list_roots(_conn())}


class RootReq(BaseModel):
    path: str
    name: str = ""
    color: str = ""
    kind: str = ""


@router.post("/library/roots")
def add_root(req: RootReq):
    try:
        return store.add_root(_conn(), req.path, req.name, req.color, req.kind)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class RootPatch(BaseModel):
    path: str
    name: Optional[str] = None
    color: Optional[str] = None
    kind: Optional[str] = None
    disabled: Optional[bool] = None


@router.patch("/library/roots")
def patch_root(req: RootPatch):
    fields = {}
    if req.name is not None:
        fields["alias"] = req.name
    if req.color is not None:
        fields["color"] = req.color
    if req.kind is not None:
        fields["kind"] = req.kind
    if req.disabled is not None:
        fields["disabled"] = req.disabled
    store.update_root(_conn(), req.path, **fields)
    return {"ok": True}


@router.delete("/library/roots")
def delete_root(path: str, purge: bool = True):
    store.remove_root(_conn(), path, purge)
    return {"ok": True}


@router.post("/library/roots/pick-folder")
def pick_folder():
    """弹系统文件夹选择框（在服务端桌面会话中）。"""
    import subprocess
    import sys

    code = (
        "import tkinter as tk\n"
        "from tkinter import filedialog\n"
        "r = tk.Tk()\n"
        "r.withdraw()\n"
        "r.attributes('-topmost', True)\n"
        "p = filedialog.askdirectory(title='选择图库根目录')\n"
        "print(p or '')\n"
        "r.destroy()\n"
    )
    try:
        out = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=600,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"无法打开文件夹选择器: {exc}") from exc
    path = (out.stdout or "").strip()
    if out.returncode != 0 and not path:
        raise HTTPException(500, (out.stderr or "文件夹选择器启动失败").strip()[:300])
    return {"path": path}


class ScanReq(BaseModel):
    root: Optional[str] = None


@router.post("/library/scan")
def scan_library(req: Optional[ScanReq] = None):
    """启动后台扫描（带进度）；给 root 时只扫该目录。"""
    from scripts.iib.gallery import scanner

    conn = _conn()
    roots = [r["path"] for r in store.list_roots(conn) if not r["disabled"]]
    if not roots:
        return {"started": False, "message": "没有启用的根目录"}
    if req and req.root:
        target = os.path.normpath(os.path.abspath(req.root))
        matched = next(
            (r for r in roots if os.path.normcase(r) == os.path.normcase(target)),
            None,
        )
        if not matched:
            raise HTTPException(400, "该目录不是已启用的根目录")
        roots = [matched]
    return scanner.start(roots)


@router.get("/library/db-path")
def get_db_path():
    path = DataBase.get_db_file_path()
    return {
        "path": path,
        "exists": os.path.exists(path),
        "size": os.path.getsize(path) if os.path.exists(path) else 0,
    }


class DbPathReq(BaseModel):
    path: str


@router.post("/library/db-path")
def set_db_path(req: DbPathReq):
    """复制当前库到新位置并写入 .env；重启后生效。"""
    import sqlite3 as _sqlite3

    from scripts.iib.tool import cwd

    target = (req.path or "").strip()
    if not target:
        raise HTTPException(400, "路径不能为空")
    if not target.lower().endswith(".db"):
        target = os.path.join(target, "iib.db")
    target = os.path.abspath(target)
    current = os.path.abspath(DataBase.get_db_file_path())
    if os.path.normcase(target) == os.path.normcase(current):
        return {"ok": True, "path": target, "restart_required": False}
    if os.path.exists(target):
        raise HTTPException(400, "目标位置已存在 iib.db，请选择空目录或先备份")

    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        src = _sqlite3.connect(current)
        dst = _sqlite3.connect(target)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"复制数据库失败: {exc}") from exc

    env_path = os.path.join(cwd, ".env")
    lines = []
    if os.path.exists(env_path):
        lines = Path(env_path).read_text(encoding="utf-8").splitlines()
    replaced = False
    for i, line in enumerate(lines):
        if line.strip().startswith("IIB_DB_PATH="):
            lines[i] = f"IIB_DB_PATH={target}"
            replaced = True
            break
    if not replaced:
        lines.append(f"IIB_DB_PATH={target}")
    Path(env_path).write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return {"ok": True, "path": target, "restart_required": True}


@router.get("/library/scan/status")
def scan_status():
    from scripts.iib.gallery import scanner

    return scanner.status()


@router.post("/library/scan/pause")
def scan_pause():
    from scripts.iib.gallery import scanner

    return scanner.pause()


@router.post("/library/scan/resume")
def scan_resume():
    from scripts.iib.gallery import scanner

    return scanner.resume()


@router.post("/library/scan/cancel")
def scan_cancel():
    from scripts.iib.gallery import scanner

    return scanner.cancel()


@router.get("/index/status")
def index_status():
    conn = _conn()
    return {
        "photos": conn.execute("SELECT COUNT(*) FROM image").fetchone()[0],
        "meta": meta_mod.meta_stats(conn),
        "fts": conn.execute("SELECT COUNT(*) FROM image_fts").fetchone()[0]
        if _has_fts(conn) else 0,
    }


def _has_fts(conn) -> bool:
    try:
        conn.execute("SELECT rowid FROM image_fts LIMIT 1").fetchall()
        return True
    except Exception:  # noqa: BLE001
        return False


@router.post("/index/sync-meta")
def sync_meta(limit: int = 2000, force: bool = False):
    return {"synced": meta_mod.sync_meta(_conn(), limit=limit, force=force)}


# ---------------------------------------------------------------- 定时扫描
_scheduler_state = {"last_run": None, "next_run": None, "runs": 0, "error": None}
_scan_lock = threading.Lock()
_scheduler_started = {"value": False}


def _scheduler_loop() -> None:
    import time as _time
    from datetime import datetime as _dt
    from datetime import timedelta as _td

    from scripts.iib.gallery import scanner

    while True:
        try:
            conn = DataBase.get_conn()
            settings = service.get_settings(conn)
            interval = service.parse_interval(settings.get("scanInterval"))
            _scheduler_state["next_run"] = (
                _dt.now() + _td(seconds=interval)
            ).isoformat(timespec="seconds")
            _time.sleep(interval)

            settings = service.get_settings(conn)
            if not settings.get("autoScan", True):
                continue
            roots = [r["path"] for r in store.list_roots(conn) if not r["disabled"]]
            if not roots:
                continue
            if scanner.status()["running"]:
                continue
            scanner.start(roots)
            _scheduler_state["last_run"] = _dt.now().isoformat(timespec="seconds")
            _scheduler_state["runs"] = int(_scheduler_state["runs"]) + 1
            _scheduler_state["error"] = None
        except Exception as exc:  # noqa: BLE001
            _scheduler_state["error"] = f"{type(exc).__name__}: {exc}"
            _time.sleep(30)


@router.get("/index/scheduler")
def scheduler_status():
    settings = service.get_settings(_conn())
    return {
        **_scheduler_state,
        "enabled": bool(settings.get("autoScan", True)),
        "interval": settings.get("scanInterval"),
        "interval_seconds": service.parse_interval(settings.get("scanInterval")),
    }


@router.get("/library/watch/status")
def watch_status():
    from scripts.iib.gallery import watcher

    settings = service.get_settings(_conn())
    return {**watcher.status(), "switch": bool(settings.get("watch"))}


@router.get("/library/changes")
def library_changes(since: int = 0):
    """前端轮询：返回自 since 之后是否有文件变化。"""
    from scripts.iib.gallery import watcher

    state = watcher.status()
    revision = int(state.get("revision") or 0)
    return {
        "revision": revision,
        "changed": revision > int(since or 0),
        "last_change": state.get("last_change"),
        "enabled": bool(state.get("enabled")),
    }


class RuleReq(BaseModel):
    rule: Dict


@router.post("/albums/rule/preview")
def rule_preview(req: RuleReq):
    conn = _conn()
    ids = service._smart_ids(conn, req.rule or {})
    photos = service._photos_by_ids(conn, ids)
    return {"count": len(ids), "samples": photos["items"][:6], "capped": len(ids) >= 500}


# ---------------------------------------------------------------- 重复图
@router.get("/duplicates")
def duplicates(limit: int = 100):
    conn = _conn()
    if not _table_exists(conn, "image_hash"):
        return {"groups": [], "hint": "尚未计算图片哈希"}
    rows = conn.execute(
        """SELECT pixel_sha, GROUP_CONCAT(image_id)
           FROM image_hash WHERE pixel_sha IS NOT NULL
           GROUP BY pixel_sha HAVING COUNT(*) > 1 LIMIT ?""",
        (limit,),
    ).fetchall()
    groups = []
    for sha, ids in rows:
        id_list = [int(x) for x in str(ids).split(",")]
        items = _photos_by_ids(conn, id_list)
        if len(items) < 2:
            continue
        groups.append({"hash": sha, "count": len(items), "size": sum(i["size"] or 0 for i in items),
                       "items": items})
    return {"groups": groups}


@router.get("/similar/groups")
def similar_groups(threshold: int = 8, min_size: int = 2, limit: int = 60):
    """把 pHash 相近的图连成组（连通分量），与像素重复分开。"""
    from scripts.iib.image_hash import components_from_edges

    conn = _conn()
    rows = conn.execute("SELECT image_id, phash FROM image_hash WHERE phash IS NOT NULL").fetchall()
    if not rows:
        return {"groups": [], "threshold": threshold, "hint": "还没有 pHash，先到重复图页点「重新计算」"}
    ids = [r[0] for r in rows]
    values = [int(r[1]) & ((1 << 64) - 1) for r in rows]
    edges, label = [], list(range(len(ids)))

    def find(x):
        while label[x] != x:
            label[x] = label[label[x]]
            x = label[x]
        return x

    for i in range(len(values)):
        for j in range(i + 1, len(values)):
            if bin(values[i] ^ values[j]).count("1") <= threshold:
                ri, rj = find(i), find(j)
                if ri != rj:
                    label[ri] = rj
    groups: Dict[int, List[int]] = {}
    for i in range(len(ids)):
        groups.setdefault(find(i), []).append(ids[i])

    result = []
    for members in groups.values():
        if len(members) < min_size:
            continue
        photos = _photos_by_ids(conn, members)
        result.append({
            "id": members[0], "count": len(photos),
            "size": sum(p["size"] or 0 for p in photos),
            "items": photos,
        })
        if len(result) >= limit:
            break
    result.sort(key=lambda g: g["count"], reverse=True)
    return {"groups": result, "threshold": threshold}


@router.post("/duplicates/compute")
def compute_hashes(limit: int = 200):
    conn = _conn()
    if not _table_exists(conn, "image_hash"):
        return {"computed": 0}
    from scripts.iib.gallery.formats import register_decoders

    register_decoders()
    try:
        from scripts.iib.image_hash import hash_image
    except Exception:  # noqa: BLE001
        hash_image = None

    rows = conn.execute(
        """SELECT i.id, i.path, i.size, i.date FROM image i
           LEFT JOIN image_hash h ON h.image_id = i.id
           WHERE h.image_id IS NULL OR h.phash IS NULL LIMIT ?""", (limit,)
    ).fetchall()
    done = 0
    for image_id, path, size, date in rows:
        if not os.path.exists(path):
            continue
        pixel_sha, gray, phash = None, None, None
        if hash_image is not None:
            try:
                pixel_sha, gray, phash = hash_image(path)
            except Exception:  # noqa: BLE001
                pixel_sha = None
        if not pixel_sha:
            digest = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            pixel_sha = digest.hexdigest()
        conn.execute(
            """INSERT OR REPLACE INTO image_hash
               (image_id, pixel_sha, phash, gray, version, size, date, status, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (image_id, pixel_sha, phash, gray, 1, size, date, "ok",
             __import__("datetime").datetime.now().isoformat(timespec="seconds")),
        )
        done += 1
    conn.commit()
    return {"computed": done}


def _table_exists(conn, name: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone())


# ---------------------------------------------------------------- 回收站
@router.get("/recycle")
def get_recycle():
    return store.list_recycle(_conn())


class IdsReq(BaseModel):
    ids: Optional[List[int]] = None


@router.post("/recycle/restore")
def restore(req: IdsReq):
    return store.restore_recycle(_conn(), req.ids)


@router.post("/recycle/purge")
def purge(req: IdsReq):
    return store.purge_recycle(_conn(), req.ids)


@router.post("/recycle/rebuild")
def rebuild():
    return {"added": store.rebuild_recycle(_conn())}


@router.get("/recycle/{entry_id}/thumb")
def recycle_thumb(entry_id: int, size: int = 128):
    row = _conn().execute(
        "SELECT recycle_path FROM recycle_entry WHERE id = ?", (entry_id,)
    ).fetchone()
    if not row or not os.path.exists(row[0]):
        raise HTTPException(404, "not found")
    try:
        thumb = _ensure_thumb(row[0], max(64, min(size, 512)))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(415, f"cannot decode: {exc}") from exc
    return FileResponse(thumb, media_type="image/webp")


# ---------------------------------------------------------------- 其它
@router.get("/tags")
def tags():
    return service.list_tags(_conn())


class TagPatch(BaseModel):
    new_name: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None


@router.patch("/tags/{name}")
def patch_tag(name: str, req: TagPatch):
    try:
        return service.rename_tag(_conn(), name, req.new_name or name, req.color, req.icon)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


class TagCreate(BaseModel):
    name: str
    color: Optional[str] = None
    icon: Optional[str] = None


@router.post("/tags")
def create_tag(req: TagCreate):
    """提前建标签：不挂图片，只进标签库。"""
    name = (req.name or "").strip()
    if not name:
        raise HTTPException(400, "标签名不能为空")
    conn = _conn()
    color = req.color or service._default_tag_color(name)
    icon = req.icon or service._TAG_ICONS.get(name)
    conn.execute(
        "INSERT OR IGNORE INTO tag(name, score, type, count, color, icon) VALUES (?,?,?,?,?,?)",
        (name, 0, "custom", 0, color, icon),
    )
    conn.commit()
    row = conn.execute(
        "SELECT name, IFNULL(color,''), IFNULL(icon,'') FROM tag WHERE name = ? AND type = 'custom'",
        (name,),
    ).fetchone()
    return {"name": row[0], "color": row[1], "icon": row[2]}


@router.delete("/tags/{name}")
def delete_tag(name: str, force: bool = False):
    """删除标签；默认拒绝仍在使用的标签，force=1 时连同图片关联一起删。"""
    conn = _conn()
    row = conn.execute("SELECT id FROM tag WHERE name = ?", (name,)).fetchone()
    if not row:
        raise HTTPException(404, "标签不存在")
    tag_id = row[0]
    used = conn.execute(
        "SELECT COUNT(*) FROM image_tag WHERE tag_id = ?", (tag_id,)
    ).fetchone()[0]
    if used and not force:
        raise HTTPException(400, f"还有 {used} 张图在用这个标签")
    if used:
        conn.execute("DELETE FROM image_tag WHERE tag_id = ?", (tag_id,))
    conn.execute("DELETE FROM tag WHERE id = ?", (tag_id,))
    conn.commit()
    return {"deleted": name, "removed_links": used}
    return {"deleted": name}


PRESET_TAGS = [
    "风景", "人物", "美食", "猫", "狗", "旅行", "截图", "表情包", "壁纸", "家人",
    "朋友", "工作", "夜景", "建筑", "天空", "花", "车", "文档", "收藏", "待整理",
]


class AutoTagReq(BaseModel):
    mode: str = "all"
    threshold: float = 0.245
    only_missing: bool = False


@router.post("/ai/autotag/run")
def autotag_run(req: AutoTagReq):
    from scripts.iib.gallery import autotag

    mode = req.mode if req.mode in ("rules", "visual", "all", "wd14") else "all"
    return autotag.start(mode, threshold=req.threshold, only_missing=req.only_missing)


@router.get("/ai/autotag/status")
def autotag_status():
    from scripts.iib.gallery import autotag

    return autotag.snapshot()


class Wd14PreviewReq(BaseModel):
    image_id: int
    threshold: float = 0.2
    limit: int = 30


class Wd14ApplyReq(BaseModel):
    image_id: int
    tags: List[str] = []


class Wd14BatchReq(BaseModel):
    ids: List[int] = []
    threshold: Optional[float] = None
    max_tags: Optional[int] = None


@router.post("/ai/wd14/preview")
def wd14_preview(req: Wd14PreviewReq):
    from scripts.iib.gallery import autotag

    try:
        return autotag.wd14_preview(_conn(), req.image_id, threshold=req.threshold, limit=req.limit)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/ai/wd14/apply")
def wd14_apply(req: Wd14ApplyReq):
    from scripts.iib.gallery import autotag

    return autotag.wd14_apply(_conn(), req.image_id, req.tags)


class Wd14BatchPreviewReq(BaseModel):
    ids: List[int] = []
    threshold: float = 0.25


class Wd14AssignItem(BaseModel):
    image_id: int
    tags: List[str] = []


class Wd14ApplyBatchReq(BaseModel):
    items: List[Wd14AssignItem] = []


@router.post("/ai/wd14/preview-batch")
def wd14_preview_batch(req: Wd14BatchPreviewReq):
    from scripts.iib.gallery import autotag

    return autotag.wd14_preview_batch(_conn(), req.ids, threshold=req.threshold)


@router.post("/ai/wd14/apply-batch")
def wd14_apply_batch(req: Wd14ApplyBatchReq):
    from scripts.iib.gallery import autotag

    return autotag.wd14_apply_batch(_conn(), [i.model_dump() for i in req.items])


@router.post("/ai/wd14/batch")
def wd14_batch(req: Wd14BatchReq):
    from scripts.iib.gallery import autotag, service

    conf = service.get_settings(_conn())
    threshold = req.threshold if req.threshold is not None else float(conf.get("wd14Threshold") or 0.45)
    max_tags = req.max_tags if req.max_tags is not None else int(conf.get("wd14MaxTags") or 8)
    return autotag.wd14_batch(_conn(), req.ids, threshold=threshold, max_tags=max_tags)


@router.post("/ai/autotag/clear")
def autotag_clear():
    from scripts.iib.gallery import autotag

    removed = autotag.clear_ai_tags(_conn())
    return {"removed_tags": removed}


@router.post("/tags/preset")
def preset_tags(payload: Dict = Body(default={})):
    """一键把常用标签加进标签库（已存在则跳过）。"""
    names = payload.get("names") or PRESET_TAGS
    conn = _conn()
    created = 0
    for name in names:
        clean = str(name).strip()
        cur = conn.execute(
            "INSERT OR IGNORE INTO tag(name, score, type, count, color, icon) VALUES (?,?,?,?,?,?)",
            (clean, 0, "custom", 0, service._default_tag_color(clean), service._TAG_ICONS.get(clean)),
        )
        created += cur.rowcount
    conn.commit()
    return {"created": created, "total": len(names)}


@router.get("/stats")
def stats():
    return service.stats(_conn())


@router.get("/settings")
def get_settings():
    return service.get_settings(_conn())


@router.patch("/settings")
def patch_settings(payload: Dict = Body(...)):
    data = service.save_settings(_conn(), payload)
    if payload.get("gps") is False:
        _conn().execute("UPDATE image_meta SET gps_lat = NULL, gps_lon = NULL")
        _conn().commit()
    return data


@router.post("/photos/move")
def move_photos(ids: List[int] = Body(...), dest: str = Body(...)):
    return store.move_files(_conn(), ids, dest)


class RenameReq(BaseModel):
    id: int
    name: str


@router.post("/photos/rename")
def rename_photo(req: RenameReq):
    try:
        return store.rename_file(_conn(), req.id, req.name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class BatchReq(BaseModel):
    ids: List[int]
    album_id: Optional[int] = None
    add_tags: Optional[List[str]] = None
    remove_tags: Optional[List[str]] = None
    favorite: Optional[bool] = None
    stars: Optional[int] = None


@router.post("/photos/batch")
def batch(req: BatchReq):
    stars = None if req.stars is None else max(0, min(int(req.stars), 5))
    return service.batch_update(
        _conn(), req.ids, album_id=req.album_id, add_tags=req.add_tags,
        remove_tags=req.remove_tags, favorite=req.favorite, stars=stars,
    )


# ---------------------------------------------------------------- 缓存 / 备份
@router.get("/cache")
def cache_info():
    return service.cache_info()


@router.post("/cache/clear")
def cache_clear():
    return service.clear_cache()


@router.get("/backups")
def backups():
    return service.list_backups()


@router.post("/backup")
def backup():
    return service.backup_now()


class RestoreReq(BaseModel):
    name: str


@router.post("/backup/restore")
def backup_restore(req: RestoreReq):
    """用备份覆盖当前库；先备份现有库，返回后需要重启服务。"""
    import shutil

    from scripts.iib.db.datamodel import DataBase

    db = DataBase.get_db_file_path()
    info = service.list_backups()
    target = os.path.join(info["dir"], os.path.basename(req.name))
    if not os.path.exists(target):
        raise HTTPException(404, "备份文件不存在")
    try:
        service.backup_now()
        shutil.copy2(target, db)
        for suffix in ("-wal", "-shm"):
            try:
                os.remove(db + suffix)
            except OSError:
                pass
    except OSError as exc:
        raise HTTPException(500, f"恢复失败: {exc}") from exc
    return {"ok": True, "restart_required": True, "db": db}


@router.post("/index/rebuild")
def index_rebuild():
    """重建索引：清空元数据后重新扫描全部启用的根目录。"""
    from scripts.iib.db.update_image_data import update_image_data

    conn = _conn()
    roots = [r["path"] for r in store.list_roots(conn) if not r["disabled"]]
    if not roots:
        return {"ok": False, "message": "没有启用的根目录"}
    conn.execute("DELETE FROM image_meta")
    try:
        conn.execute("DELETE FROM image_fts")
    except Exception:  # noqa: BLE001
        pass
    conn.commit()
    update_image_data(roots, is_rebuild=True)
    synced = meta_mod.sync_meta(_conn(), limit=100000, force=True)
    return {"ok": True, "roots": len(roots), "meta_synced": synced}


# ---------------------------------------------------------------- 访问令牌
@router.get("/tokens")
def tokens():
    return service.list_tokens(_conn())


class TokenReq(BaseModel):
    name: str = "设备"


@router.post("/tokens")
def create_token(req: TokenReq):
    return service.create_token(_conn(), req.name)


@router.delete("/tokens/{token_id}")
def revoke_token(token_id: int):
    return service.revoke_token(_conn(), token_id)


def mount(app, url_prefix: str = "/api/v1") -> None:
    """挂载 v1 路由、静态前端，并做一次 schema 迁移。"""
    try:
        conn = DataBase.get_conn()
        migrate(conn)
        service.init_excludes(conn)
    except Exception as exc:  # noqa: BLE001
        print(f"[gallery] migrate failed: {exc}")
    app.include_router(router, prefix=url_prefix)

    if not _scheduler_started["value"]:
        _scheduler_started["value"] = True
        threading.Thread(target=_scheduler_loop, name="gallery-scheduler", daemon=True).start()
        try:
            from scripts.iib.gallery import watcher

            watcher.start()
        except Exception as exc:  # noqa: BLE001
            print(f"[gallery] watcher start failed: {exc}")

    @app.middleware("http")
    async def gallery_token_guard(request: Request, call_next):
        """局域网访问需要令牌；本机（127.0.0.1）始终放行，避免把自己锁在门外。"""
        path = request.url.path
        if path.startswith(url_prefix):
            client = request.client.host if request.client else ""
            if client in ("127.0.0.1", "::1", "localhost"):
                return await call_next(request)
            try:
                settings = service.get_settings(DataBase.get_conn())
            except Exception:  # noqa: BLE001
                settings = {}
            if settings.get("remote") or settings.get("listen") == "0.0.0.0":
                token = request.headers.get("x-api-token") or ""
                auth = request.headers.get("authorization") or ""
                if auth.lower().startswith("bearer "):
                    token = auth[7:]
                if not service.verify_token(DataBase.get_conn(), token, request.client.host if request.client else ""):
                    return JSONResponse({"detail": "需要访问令牌"}, status_code=401)
        return await call_next(request)


