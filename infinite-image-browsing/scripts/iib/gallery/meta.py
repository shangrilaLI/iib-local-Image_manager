"""照片元数据：EXIF / 尺寸 / 颜色指纹 / 拼音，并同步进 image_meta 与 image_fts。"""

from __future__ import annotations

import logging
import os
import time
from contextlib import closing
from datetime import datetime
from typing import Dict, Optional

from PIL import Image

logger = logging.getLogger(__name__)

from scripts.iib.gallery import formats
from scripts.iib.gallery.formats import ext_of, image_format_name, open_image, register_decoders

META_VERSION = 1

HUE_NAMES = ["红", "橙", "黄", "绿", "青", "蓝", "紫", "粉", "棕", "黑", "白", "灰"]

_TAG = {
    "make": 271, "model": 272, "datetime": 306, "orientation": 274,
}
_IFD = {
    "datetime_original": 36867, "datetime_digitized": 36868,
    "iso": 34855, "f_number": 33437, "exposure": 33434,
    "focal": 37386, "lens": 42036,
}


def _to_float(value) -> Optional[float]:
    try:
        if hasattr(value, "numerator"):
            return float(value)
        return float(value)
    except Exception:  # noqa: BLE001
        return None


def _parse_dt(text) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M"):
        try:
            return datetime.strptime(text.strip()[:19], fmt)
        except ValueError:
            continue
    return None


def _gps_to_deg(value, ref) -> Optional[float]:
    try:
        d, m, s = (float(x) for x in value)
        sign = -1 if str(ref).upper() in ("S", "W") else 1
        return sign * (d + m / 60.0 + s / 3600.0)
    except Exception:  # noqa: BLE001
        return None


def _color_profile(img: Image.Image) -> tuple[Optional[int], str]:
    """返回 (主色系 0..11, 前三主色 hex)。用 numpy 向量化，避免逐像素 Python 循环。"""
    try:
        import numpy as np

        small = img.convert("RGB").resize((40, 40))
        arr = np.asarray(small, dtype=np.float32) / 255.0
    except Exception:  # noqa: BLE001
        return None, ""

    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    mx = arr.max(axis=2)
    mn = arr.min(axis=2)
    d = mx - mn
    v = mx
    s = np.where(mx <= 0, 0, d / np.maximum(mx, 1e-6))

    h = np.zeros_like(mx)
    safe = np.maximum(d, 1e-6)
    mask = d > 0
    is_r = (mx == r) & mask
    is_g = (mx == g) & mask & ~is_r
    is_b = (mx == b) & mask & ~is_r & ~is_g
    h[is_r] = ((g - b)[is_r] / safe[is_r]) % 6
    h[is_g] = (b - r)[is_g] / safe[is_g] + 2
    h[is_b] = (r - g)[is_b] / safe[is_b] + 4
    h *= 60

    buckets = np.full(mx.shape, 11, dtype=np.int32)  # 默认灰
    buckets[v < 0.12] = 9
    light = (s < 0.10) & (v >= 0.12)
    buckets[light & (v > 0.85)] = 10
    colored = (s >= 0.10) & (v >= 0.12)
    brown = colored & (h >= 15) & (h < 40) & (v < 0.55)
    buckets[brown] = 8
    buckets[colored & ~brown & ((h < 15) | (h >= 345))] = 0
    buckets[colored & ~brown & (h >= 15) & (h < 40)] = 1
    buckets[colored & (h >= 40) & (h < 70)] = 2
    buckets[colored & (h >= 70) & (h < 165)] = 3
    buckets[colored & (h >= 165) & (h < 195)] = 4
    buckets[colored & (h >= 195) & (h < 260)] = 5
    buckets[colored & (h >= 260) & (h < 290)] = 6
    buckets[colored & (h >= 290) & (h < 345)] = 7

    counts = np.bincount(buckets.ravel(), minlength=12)
    total = counts.sum() or 1
    if counts[:9].sum() >= total * 0.15:
        dominant = int(np.argmax(counts[:9]))
    else:
        dominant = int(np.argmax(counts))

    quant = (arr * 255 // 32 * 32).astype(np.int32)
    flat = quant.reshape(-1, 3)
    uniq, freq = np.unique(flat, axis=0, return_counts=True)
    top = uniq[np.argsort(-freq)[:3]]
    palette = ",".join("#%02x%02x%02x" % tuple(int(c) for c in color) for color in top)
    return dominant, palette


def pinyin_of(name: str) -> str:
    try:
        from pypinyin import lazy_pinyin

        full = "".join(lazy_pinyin(name))
        initials = "".join(p[0] for p in lazy_pinyin(name) if p)
        return f"{full} {initials}"
    except Exception:  # noqa: BLE001
        return ""


def extract(path: str, include_gps: bool = False) -> Dict:
    """解析单个文件的元数据。include_gps=False 时不读取 GPS（默认，保护隐私）。"""
    register_decoders()
    info: Dict = {
        "taken_at": None, "taken_ts": None, "width": None, "height": None,
        "orientation": 1, "format": None, "camera_make": None, "camera_model": None,
        "lens": None, "iso": None, "f_number": None, "exposure_time": None,
        "focal_length": None, "gps_lat": None, "gps_lon": None, "has_exif": 0,
        "hue_bucket": None, "palette": "",
    }
    try:
        with open_image(path) as img:
            img.load()
            info["width"], info["height"] = img.size
            info["format"] = image_format_name(path, img)
            info["hue_bucket"], info["palette"] = _color_profile(img)
            info["orientation"] = 1
            exif = img.getexif()
            if exif:
                info["has_exif"] = 1
                info["camera_make"] = exif.get(_TAG["make"]) or None
                info["camera_model"] = exif.get(_TAG["model"]) or None
                info["orientation"] = int(exif.get(_TAG["orientation"], 1) or 1)
                ifd = exif.get_ifd(0x8769) or {}
                info["iso"] = ifd.get(_IFD["iso"])
                info["f_number"] = _to_float(ifd.get(_IFD["f_number"]))
                info["exposure_time"] = _to_float(ifd.get(_IFD["exposure"]))
                info["focal_length"] = _to_float(ifd.get(_IFD["focal"]))
                info["lens"] = ifd.get(_IFD["lens"]) or None
                gps = exif.get_ifd(0x8825) or {}
                if gps and include_gps:
                    info["gps_lat"] = _gps_to_deg(gps.get(2), gps.get(1))
                    info["gps_lon"] = _gps_to_deg(gps.get(4), gps.get(3))
                dt = None
                for key in (_IFD["datetime_original"], _IFD["datetime_digitized"]):
                    dt = _parse_dt(ifd.get(key)) or _parse_dt(exif.get(key))
                    if dt:
                        break
                if dt is None:
                    dt = _parse_dt(exif.get(_TAG["datetime"]))
                if dt:
                    info["taken_at"] = dt.isoformat(timespec="seconds")
                    info["taken_ts"] = int(dt.timestamp())
    except Exception:  # noqa: BLE001
        pass

    if info["taken_ts"] is None:
        try:
            ts = os.path.getmtime(path)
            info["taken_ts"] = int(ts)
            info["taken_at"] = datetime.fromtimestamp(ts).isoformat(timespec="seconds")
        except (OSError, OverflowError, ValueError):
            pass
    info["format"] = info["format"] or ext_of(path).lstrip(".").upper()
    return info


def _upsert_fts(conn, image_id: int, path: str) -> None:
    name = os.path.basename(path)
    try:
        conn.execute("DELETE FROM image_fts WHERE rowid = ?", (image_id,))
        conn.execute(
            "INSERT INTO image_fts(rowid, name, path, pinyin) VALUES (?, ?, ?, ?)",
            (image_id, name, path, pinyin_of(name)),
        )
    except Exception:  # noqa: BLE001
        pass


def sync_meta(conn, limit: Optional[int] = None, force: bool = False, roots=None) -> int:
    """为缺少元数据（或文件已变）的图片补全 image_meta 与 FTS。

    roots 给定时只处理这些目录下的图片（扫描新目录时不要全库重扫）。
    """
    sql = """
        SELECT i.id, i.path, i.date
        FROM image i
        LEFT JOIN image_meta m ON m.image_id = i.id
        WHERE (
            m.image_id IS NULL
            OR m.meta_version < ?
            OR (? = 1)
            OR IFNULL(m.src_date, '') <> IFNULL(i.date, '')
        )
    """
    params = [META_VERSION, 1 if force else 0]
    roots = [os.path.normpath(r).rstrip("\\/") for r in (roots or []) if r]
    if roots:
        sql += " AND (" + " OR ".join("i.path LIKE ?" for _ in roots) + ")"
        params.extend(os.path.normpath(r) + os.sep + "%" for r in roots)
    sql += " ORDER BY i.id"
    if limit:
        sql += " LIMIT ?"
        params.append(int(limit))
    rows = conn.execute(sql, params).fetchall()
    include_gps = False
    try:
        from scripts.iib.gallery.service import get_settings

        include_gps = bool(get_settings(conn).get("gps"))
    except Exception:  # noqa: BLE001
        include_gps = False

    done = 0
    for image_id, path, date in rows:
        if not os.path.exists(path):
            continue
        try:
            edited = conn.execute(
                "SELECT IFNULL(exif_edited, 0) FROM image WHERE id = ?", (image_id,)
            ).fetchone()
        except Exception:  # noqa: BLE001
            edited = None
        if edited and int(edited[0] or 0) == 1:
            # 用户在界面里手工改过 EXIF，扫描不覆盖
            continue
        try:
            if formats.is_video(path):
                info = formats.video_meta(path)
            else:
                info = extract(path, include_gps=include_gps)
            conn.execute(
                """INSERT INTO image_meta(
                       image_id, src_date, taken_at, taken_ts, width, height, orientation, format,
                       camera_make, camera_model, lens, iso, f_number, exposure_time, focal_length,
                       gps_lat, gps_lon, has_exif, hue_bucket, palette, meta_version, duration)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(image_id) DO UPDATE SET
                       src_date=excluded.src_date, taken_at=excluded.taken_at, taken_ts=excluded.taken_ts,
                       width=excluded.width, height=excluded.height, orientation=excluded.orientation,
                       format=excluded.format, camera_make=excluded.camera_make,
                       camera_model=excluded.camera_model, lens=excluded.lens, iso=excluded.iso,
                       f_number=excluded.f_number, exposure_time=excluded.exposure_time,
                       focal_length=excluded.focal_length, gps_lat=excluded.gps_lat,
                       gps_lon=excluded.gps_lon, has_exif=excluded.has_exif,
                       hue_bucket=excluded.hue_bucket, palette=excluded.palette,
                       meta_version=excluded.meta_version, duration=excluded.duration""",
                (
                    image_id, date, info["taken_at"], info["taken_ts"], info["width"], info["height"],
                    info["orientation"], info["format"], info["camera_make"], info["camera_model"],
                    info["lens"], info["iso"], info["f_number"], info["exposure_time"],
                    info["focal_length"], info["gps_lat"], info["gps_lon"], info["has_exif"],
                    info["hue_bucket"], info["palette"], META_VERSION, info.get("duration"),
                ),
            )
            _upsert_fts(conn, image_id, path)
            done += 1
        except Exception:  # noqa: BLE001
            logger.warning("sync_meta skip %s", path, exc_info=True)
            continue
        if done % 20 == 0:
            conn.commit()
    conn.commit()
    return done


def meta_stats(conn) -> Dict:
    total = conn.execute("SELECT COUNT(*) FROM image").fetchone()[0]
    done = conn.execute("SELECT COUNT(*) FROM image_meta").fetchone()[0]
    return {"total": total, "with_meta": done, "missing": max(0, total - done)}


