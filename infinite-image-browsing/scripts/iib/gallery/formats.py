"""格式支持：扩展名白名单、解码器注册、RAW 内嵌预览。

上游 IIB 只认 8 种扩展名（tool.py:321 与 vue/src/util/file.ts:49），
这里统一扩展为图片格式全集，并提供 ``open_image`` 统一入口。
"""

from __future__ import annotations

import io
import os
from datetime import datetime
from typing import Dict

from PIL import Image

# ---- 扩展名白名单（前后端共用同一份语义）----
IMAGE_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".bmp", ".webp",
    ".avif", ".heic", ".heif", ".tif", ".tiff", ".ico", ".jxl",
}

RAW_EXTS = {
    ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".raf", ".srw", ".pef",
}

ALL_IMAGE_EXTS = IMAGE_EXTS | RAW_EXTS

VIDEO_EXTS = {
    ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".flv", ".3gp", ".mpg", ".mpeg", ".ts",
}
ALL_MEDIA_EXTS = ALL_IMAGE_EXTS | VIDEO_EXTS


def is_video(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in VIDEO_EXTS


def video_meta(path: str) -> Dict:
    """读取视频的基本信息（时长/尺寸/格式），失败时返回最小结构。"""
    info = {
        "taken_at": None, "taken_ts": None, "width": None, "height": None,
        "orientation": 1, "format": os.path.splitext(path)[1].lstrip(".").upper(),
        "camera_make": None, "camera_model": None, "lens": None, "iso": None,
        "f_number": None, "exposure_time": None, "focal_length": None,
        "gps_lat": None, "gps_lon": None, "has_exif": 0, "hue_bucket": None,
        "palette": "", "duration": None,
    }
    try:
        ts = os.path.getmtime(path)
        stamp = safe_time_str(ts)
        if stamp:
            info["taken_at"] = stamp
            info["taken_ts"] = int(ts)
    except OSError:
        pass
    try:
        import av

        with av.open(path) as container:
            if container.duration:
                info["duration"] = round(container.duration / 1_000_000, 2)
            stream = container.streams.video[0] if container.streams.video else None
            if stream is not None:
                info["width"] = stream.codec_context.width
                info["height"] = stream.codec_context.height
    except Exception:  # noqa: BLE001
        pass
    return info


def video_frame(path: str, size: int = 256):
    """取一帧作为缩略图（PIL Image）。"""
    import av

    with av.open(path) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        for frame in container.decode(stream):
            return frame.to_image()
    raise ValueError("无法解码视频帧")

_decoders_ready = False


def register_decoders() -> None:
    global _decoders_ready
    if _decoders_ready:
        return
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:  # noqa: BLE001
        pass
    try:
        import pillow_jxl  # noqa: F401  导入即注册
    except Exception:  # noqa: BLE001
        pass
    _decoders_ready = True


def safe_time_str(ts, default: str = "") -> str:
    """把 mtime 转成本地时间字符串；异常时间戳（1601/超大值等）不抛错。"""
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return default


def ext_of(path: str) -> str:
    return os.path.splitext(path)[1].lower()


def is_image_path(path: str) -> bool:
    return ext_of(path) in ALL_IMAGE_EXTS


def open_image(path: str) -> Image.Image:
    """打开任意受支持格式；RAW 读内嵌预览图。"""
    register_decoders()
    ext = ext_of(path)
    if ext in RAW_EXTS:
        import rawpy

        with rawpy.imread(path) as raw:
            try:
                thumb = raw.extract_thumb()
                if thumb.format == rawpy.ThumbFormat.JPEG:
                    return Image.open(io.BytesIO(thumb.data))
                return Image.fromarray(thumb.data)
            except Exception:  # noqa: BLE001
                return Image.fromarray(raw.postprocess(use_camera_wb=True, half_size=True))
    return Image.open(path)


def image_format_name(path: str, img: Image.Image | None = None) -> str:
    ext = ext_of(path)
    if ext in RAW_EXTS:
        return "RAW"
    if ext in (".heic", ".heif"):
        return "HEIC"
    if img is not None and img.format:
        return img.format.upper()
    return ext.lstrip(".").upper()


