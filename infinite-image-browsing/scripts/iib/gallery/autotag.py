"""自动打标签：M1 规则 + M2 CLIP 视觉标签。

- M1：读 image / image_meta（文件名、目录、EXIF、尺寸、格式、主色）产出规则标签
- M2：本地 CLIP（onnxruntime，模型放 models/clip-vit-base-patch32）零样本打标
- 标签统一 type='ai'；不覆盖手动标签；重复执行幂等
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from scripts.iib.db.datamodel import DataBase

MODEL_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "models",
    "clip-vit-base-patch32",
)

WD14_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "models",
    "wd14-moat",
)

AI_TYPE = "ai"
AI_COLOR = "#8a7cff"
STATE_LOCK = threading.Lock()
STATE: Dict[str, Any] = {
    "running": False,
    "phase": "idle",
    "mode": "",
    "total": 0,
    "processed": 0,
    "added": 0,
    "tagged": 0,
    "started": None,
    "finished": None,
    "error": "",
    "message": "",
}

# ---------------------------------------------------------------- 工具


def _conn():
    return DataBase.get_conn()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def set_state(**kw) -> None:
    with STATE_LOCK:
        STATE.update(kw)


def snapshot() -> Dict[str, Any]:
    with STATE_LOCK:
        data = dict(STATE)
    data["model_ready"] = os.path.exists(os.path.join(MODEL_DIR, "onnx", "vision_model_quantized.onnx"))
    data["wd14_ready"] = os.path.exists(os.path.join(WD14_DIR, "model.onnx"))
    return data


def _tag_id(conn, name: str) -> int:
    row = conn.execute("SELECT id FROM tag WHERE name = ?", (name,)).fetchone()
    if row:
        return int(row[0])
    from scripts.iib.gallery.service import _default_tag_color

    cur = conn.execute(
        "INSERT INTO tag(name, score, type, count, color, icon) VALUES (?,?,?,?,?,?)",
        (name, 0, AI_TYPE, 0, _default_tag_color(name), ""),
    )
    return int(cur.lastrowid)


def attach(conn, image_id: int, names: List[str]) -> int:
    """给图片挂 AI 标签，返回新增数量。"""
    if not names:
        return 0
    existing = {
        r[0]
        for r in conn.execute(
            "SELECT t.name FROM image_tag it JOIN tag t ON t.id = it.tag_id WHERE it.image_id = ?",
            (image_id,),
        )
    }
    added = 0
    for name in dict.fromkeys(n.strip() for n in names if n and n.strip()):
        if name in existing:
            continue
        tid = _tag_id(conn, name)
        cur = conn.execute(
            "INSERT OR IGNORE INTO image_tag(image_id, tag_id, created_at) VALUES (?,?,?)",
            (image_id, tid, _now()),
        )
        if cur.rowcount:
            added += 1
            existing.add(name)
    return added


def clear_ai_tags(conn) -> int:
    rows = conn.execute("SELECT id FROM tag WHERE type = ?", (AI_TYPE,)).fetchall()
    if not rows:
        return 0
    ids = [int(r[0]) for r in rows]
    marks = ",".join("?" * len(ids))
    conn.execute(f"DELETE FROM image_tag WHERE tag_id IN ({marks})", ids)
    conn.execute(f"DELETE FROM tag WHERE id IN ({marks})", ids)
    conn.commit()
    return len(ids)


# ---------------------------------------------------------------- M1 规则

KEYWORD_TAGS: List[Tuple[str, str]] = [
    (r"截图|截屏|screen\s*shot|screenshot|snipaste", "截图"),
    (r"壁纸|wallpaper", "壁纸"),
    (r"表情|meme|sticker", "表情包"),
    (r"文档|doc(ument)?|scan|扫描|发票|receipt", "文档"),
    (r"风景|landscape|scenery", "风景"),
    (r"动漫|anime|二次元|illustration", "二次元"),
    (r"猫|cat|neko", "猫"),
    (r"狗|dog|puppy", "狗"),
    (r"美食|food|meal|delicious", "美食"),
    (r"旅行|travel|trip", "旅行"),
    (r"夜景|night|nightscape", "夜景"),
    (r"人像|portrait|selfie", "人像"),
    (r"天空|sky|cloud", "天空"),
    (r"花|flower|blossom", "花"),
]

DIR_TAGS: List[Tuple[str, str]] = [
    ("screenshots", "截图"),
    ("壁纸", "壁纸"),
    ("表情包", "表情包"),
    ("手机", "手机拍摄"),
    ("相机", "相机拍摄"),
    ("二次元", "二次元"),
    ("旅行", "旅行"),
    ("截图", "截图"),
]

COLOR_NAMES = [
    (0, "红色"),
    (20, "橙色"),
    (45, "黄色"),
    (75, "绿色"),
    (160, "青色"),
    (190, "蓝色"),
    (255, "紫色"),
    (295, "粉色"),
    (330, "红色"),
]

_VIDEO_EXT = {".mp4", ".mov", ".webm", ".avi", ".mkv", ".m4v", ".wmv", ".flv"}
_IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif", ".avif", ".jxl", ".ico", ".dng", ".raw", ".cr2", ".nef", ".arw"}


def _color_name(palette: str) -> Optional[str]:
    if not palette:
        return None
    first = palette.split(",")[0].strip()
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", first)
    if not m:
        return None
    r = int(m.group(1)[0:2], 16)
    g = int(m.group(1)[2:4], 16)
    b = int(m.group(1)[4:6], 16)
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < 18:
        return "黑白灰" if mx < 110 else "浅色"
    if mx < 60:
        return "暗色"
    h = 0.0
    if mx == r:
        h = 60 * ((g - b) / (mx - mn))
    elif mx == g:
        h = 60 * (2 + (b - r) / (mx - mn))
    else:
        h = 60 * (4 + (r - g) / (mx - mn))
    h = h % 360
    for limit, name in COLOR_NAMES:
        if h < limit:
            return name
    return "红色"


def rule_tags(row) -> List[str]:
    (image_id, path, size, date, width, height, fmt, camera_make, has_exif, palette, duration) = row
    name = os.path.basename(path or "")
    lower_path = (path or "").lower()
    text = f"{name} {path}".lower()
    ext = os.path.splitext(name)[1].lower()
    tags: List[str] = []

    for pattern, tag in KEYWORD_TAGS:
        if re.search(pattern, text, re.IGNORECASE):
            tags.append(tag)
    for frag, tag in DIR_TAGS:
        if frag in lower_path and tag not in tags:
            tags.append(tag)

    if width and height:
        w, h = int(width), int(height)
        if w >= h * 1.08:
            tags.append("横图")
        elif h >= w * 1.08:
            tags.append("竖图")
        else:
            tags.append("方图")
        if max(w, h) >= 3840:
            tags.append("4K")
        elif max(w, h) >= 1920:
            tags.append("高清")

    if ext in _VIDEO_EXT:
        tags.append("视频")
        if duration and float(duration) <= 10:
            tags.append("短视频")
    elif ext in _IMG_EXT:
        if ext == ".gif":
            tags.append("动图")

    if camera_make:
        make = str(camera_make).lower()
        if any(k in make for k in ("apple", "xiaomi", "huawei", "honor", "oppo", "vivo", "samsung", "google")):
            tags.append("手机拍摄")
        else:
            tags.append("相机拍摄")
    elif has_exif == 0 and ext in (".png", ".jpg", ".jpeg") and re.search(r"截图|screenshot|screen", text):
        tags.append("截图")

    color = _color_name(palette or "")
    if color:
        tags.append(color)

    # 去重且限制数量，避免一张图挂十几个标签
    out: List[str] = []
    for t in tags:
        if t not in out:
            out.append(t)
    return out[:8]


# ---------------------------------------------------------------- M2 CLIP

LABELS: List[Tuple[str, str]] = [
    ("风景", "a landscape photo"),
    ("天空", "a photo of the sky with clouds"),
    ("海", "a photo of the sea"),
    ("沙滩", "a photo of a beach"),
    ("山", "a photo of a mountain"),
    ("森林", "a photo of a forest"),
    ("花", "a photo of flowers"),
    ("雪", "a photo of snow"),
    ("雨", "a photo of rain"),
    ("日落", "a photo of a sunset"),
    ("夜景", "a night photo of a city"),
    ("城市", "a photo of a city"),
    ("建筑", "a photo of a building"),
    ("室内", "a photo of an indoor room"),
    ("食物", "a photo of food"),
    ("咖啡", "a photo of coffee"),
    ("蛋糕", "a photo of a cake"),
    ("水果", "a photo of fruit"),
    ("猫", "a photo of a cat"),
    ("狗", "a photo of a dog"),
    ("鸟", "a photo of a bird"),
    ("动物", "a photo of an animal"),
    ("人物", "a photo of a person"),
    ("自拍", "a selfie of a person"),
    ("人群", "a photo of a crowd of people"),
    ("婴儿", "a photo of a baby"),
    ("婚礼", "a photo of a wedding"),
    ("车", "a photo of a car"),
    ("自行车", "a photo of a bicycle"),
    ("摩托车", "a photo of a motorcycle"),
    ("飞机", "a photo of an airplane"),
    ("船", "a photo of a boat"),
    ("火车", "a photo of a train"),
    ("动漫", "an anime illustration"),
    ("插画", "a digital illustration"),
    ("游戏画面", "a screenshot of a video game"),
    ("截图", "a screenshot of a computer screen"),
    ("网页", "a screenshot of a website"),
    ("文档", "a photo of a document"),
    ("表格", "a screenshot of a spreadsheet"),
    ("代码", "a screenshot of computer code"),
    ("聊天", "a screenshot of a chat conversation"),
    ("图表", "a screenshot of a chart or graph"),
    ("二维码", "a photo of a qr code"),
    ("地图", "a screenshot of a map"),
    ("电脑", "a photo of a computer"),
    ("手机", "a photo of a phone"),
    ("书", "a photo of a book"),
    ("玩具", "a photo of a toy"),
    ("衣服", "a photo of clothes"),
    ("鞋子", "a photo of shoes"),
    ("包", "a photo of a bag"),
    ("家具", "a photo of furniture"),
    ("运动", "a photo of a sport"),
    ("音乐", "a photo of a musical instrument"),
    ("珠宝", "a photo of jewelry"),
    ("烟花", "a photo of fireworks"),
    ("星空", "a photo of a starry sky"),
    ("月亮", "a photo of the moon"),
    ("灯", "a photo of lights"),
    ("文字", "a photo of text"),
]


class ClipTagger:
    def __init__(self, model_dir: str = MODEL_DIR):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.dir = model_dir
        self.tok = Tokenizer.from_file(os.path.join(model_dir, "tokenizer.json"))
        self.vis = ort.InferenceSession(
            os.path.join(model_dir, "onnx", "vision_model_quantized.onnx"),
            providers=["CPUExecutionProvider"],
        )
        self.txt = ort.InferenceSession(
            os.path.join(model_dir, "onnx", "text_model_quantized.onnx"),
            providers=["CPUExecutionProvider"],
        )
        self.mean = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
        self.std = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
        cache = os.path.join(model_dir, "text_embeddings.npz")
        if os.path.exists(cache):
            data = np.load(cache)
            self.labels = list(data["labels"])
            self.temb = data["vec"]
        else:
            self.labels = [name for name, _ in LABELS]
            self.temb = np.stack([self._text(vec) for _, vec in LABELS])
            np.savez(cache, labels=np.array(self.labels), vec=self.temb)

    def _text(self, text: str):
        ids = self.np.array([self.tok.encode(text).ids], dtype=self.np.int64)
        out = self.txt.run(None, {"input_ids": ids})[0][0]
        return out / (self.np.linalg.norm(out) + 1e-8)

    def _image(self, path: str):
        from PIL import Image

        img = Image.open(path).convert("RGB")
        w, h = img.size
        scale = 224 / max(1, min(w, h))
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.BICUBIC)
        w, h = img.size
        left, top = max(0, (w - 224) // 2), max(0, (h - 224) // 2)
        img = img.crop((left, top, left + 224, top + 224))
        arr = self.np.asarray(img, dtype=self.np.float32) / 255.0
        arr = (arr - self.mean) / self.std
        arr = arr.transpose(2, 0, 1)[None]
        out = self.vis.run(None, {"pixel_values": arr})[0][0]
        return out / (self.np.linalg.norm(out) + 1e-8)

    def tags(self, path: str, threshold: float = 0.245, max_tags: int = 2) -> List[str]:
        vec = self._image(path)
        sims = self.temb @ vec
        order = self.np.argsort(-sims)
        picked: List[str] = []
        for idx in order:
            score = float(sims[idx])
            if score < threshold:
                break
            name = self.labels[idx]
            if name not in picked:
                picked.append(name)
            if len(picked) >= max_tags:
                break
        return picked



# ---------------------------------------------------------------- WD14 反推

WD14_ZH = {
    "1girl": "单人", "1boy": "单人", "solo": "单人", "multiple girls": "多人", "multiple boys": "多人",
    "long hair": "长发", "short hair": "短发", "very long hair": "超长发", "twintails": "双马尾",
    "ponytail": "马尾", "blonde hair": "金发", "black hair": "黑发", "white hair": "白发",
    "silver hair": "银发", "blue hair": "蓝发", "pink hair": "粉发", "red hair": "红发",
    "brown hair": "棕发", "purple hair": "紫发", "green hair": "绿发", "grey hair": "灰发",
    "blue eyes": "蓝眼", "red eyes": "红眼", "green eyes": "绿眼", "yellow eyes": "黄眼",
    "purple eyes": "紫眼", "black eyes": "黑眼", "brown eyes": "棕眼", "pink eyes": "粉眼",
    "smile": "微笑", "open mouth": "张嘴", "closed mouth": "闭嘴", "blush": "脸红",
    "looking at viewer": "看向镜头", "looking away": "看向别处", "eyes closed": "闭眼",
    "dress": "连衣裙", "skirt": "裙子", "shirt": "衬衫", "school uniform": "校服",
    "serafuku": "水手服", "kimono": "和服", "swimsuit": "泳装", "bikini": "比基尼",
    "sitting": "坐姿", "standing": "站姿", "lying": "躺姿", "jumping": "跳跃",
    "outdoors": "户外", "indoors": "室内", "sky": "天空", "cloud": "云", "night": "夜晚",
    "sunset": "日落", "forest": "森林", "water": "水", "beach": "沙滩", "city": "城市",
    "building": "建筑", "flower": "花", "tree": "树", "grass": "草", "mountain": "山",
    "animal": "动物", "cat": "猫", "dog": "狗", "bird": "鸟",
    "weapon": "武器", "sword": "剑", "gun": "枪", "hat": "帽子", "glasses": "眼镜",
    "ribbon": "丝带", "bow": "蝴蝶结", "hair ornament": "发饰", "earrings": "耳环",
    "chibi": "Q版", "monochrome": "单色", "greyscale": "灰度", "sketch": "草图",
    "watercolor": "水彩", "traditional media": "传统媒介", "3d": "3D",
    "anime": "动漫", "manga": "漫画", "illustration": "插画", "wallpaper": "壁纸",
}


class Wd14Tagger:
    def __init__(self, model_dir: str = WD14_DIR):
        import numpy as np
        import onnxruntime as ort

        self.np = np
        self.model = os.path.join(model_dir, "model.onnx")
        self.csv = os.path.join(model_dir, "selected_tags.csv")
        if not (os.path.exists(self.model) and os.path.exists(self.csv)):
            raise FileNotFoundError("WD14 模型未下载")
        self.sess = ort.InferenceSession(self.model, providers=["CPUExecutionProvider"])
        self.input_name = self.sess.get_inputs()[0].name
        shape = self.sess.get_inputs()[0].shape
        self.size = int(shape[1]) if len(shape) == 4 and isinstance(shape[1], int) else 448
        import csv as _csv

        self.labels = []
        with open(self.csv, newline="", encoding="utf-8") as fh:
            for row in _csv.DictReader(fh):
                name = (row.get("name") or "").replace("_", " ")
                try:
                    cat = int(row.get("category") or 0)
                except ValueError:
                    cat = 0
                self.labels.append((name, cat, WD14_ZH.get(name, name)))

    def _prep(self, path: str):
        from PIL import Image

        img = Image.open(path).convert("RGB")
        w, h = img.size
        side = max(w, h)
        canvas = Image.new("RGB", (side, side), (255, 255, 255))
        canvas.paste(img, ((side - w) // 2, (side - h) // 2))
        canvas = canvas.resize((self.size, self.size), Image.BICUBIC)
        arr = self.np.asarray(canvas, dtype=self.np.float32)
        arr = arr[:, :, ::-1]  # RGB -> BGR，WD14 训练时用 BGR
        return arr[None]

    def predict(self, path: str, threshold: float = 0.45, max_tags: int = 20):
        probs = self.sess.run(None, {self.input_name: self._prep(path)})[0][0]
        order = self.np.argsort(-probs)
        picked = []
        for idx in order:
            score = float(probs[idx])
            if score < threshold:
                break
            name, cat, zh = self.labels[idx]
            if cat == 9:
                continue
            if any(x[0] == zh for x in picked):
                continue
            picked.append((zh, round(score, 3)))
            if len(picked) >= max_tags:
                break
        return picked

    def tags(self, path: str, threshold: float = 0.45, max_tags: int = 8):
        return [name for name, _ in self.predict(path, threshold=threshold, max_tags=max_tags)]


_WD14 = None

_CLIP: Optional[ClipTagger] = None
_CLIP_ERROR = ""


# ---------------------------------------------------------------- 任务


def _load_images(conn, only_missing: bool = False):
    sql = """
        SELECT i.id, i.path, i.size, i.date,
               m.width, m.height, m.format, m.camera_make, m.has_exif, m.palette, m.duration
        FROM image i LEFT JOIN image_meta m ON m.image_id = i.id
    """
    if only_missing:
        sql += " WHERE NOT EXISTS (SELECT 1 FROM image_tag it JOIN tag t ON t.id=it.tag_id WHERE it.image_id=i.id AND t.type='ai')"
    sql += " ORDER BY i.id"
    return conn.execute(sql).fetchall()


def _run(mode: str, threshold: float, only_missing: bool) -> None:
    global _CLIP, _CLIP_ERROR, _WD14
    conn = _conn()
    try:
        rows = _load_images(conn, only_missing)
        wd14_cfg = None
        if mode == "wd14":
            from scripts.iib.gallery.service import get_settings

            conf = get_settings(conn)
            raw = str(conf.get("wd14Paths") or "").strip()
            roots = [p.strip().lower() for p in raw.replace("，", ",").split(",") if p.strip()]
            if roots:
                rows = [r for r in rows if any(k in str(r[1] or "").lower() for k in roots)]
            wd14_cfg = (
                float(conf.get("wd14Threshold") or 0.45),
                int(conf.get("wd14MaxTags") or 8),
            )
        set_state(running=True, phase="scanning", mode=mode, total=len(rows), processed=0, added=0, tagged=0, started=_now(), finished=None, error="", message="")
        tagger = None
        if mode in ("visual", "all"):
            try:
                if _CLIP is None:
                    set_state(phase="loading-model", message="加载 CLIP 模型")
                    _CLIP = ClipTagger()
                tagger = _CLIP
            except Exception as exc:  # noqa: BLE001
                _CLIP_ERROR = str(exc)
                set_state(phase="error", running=False, error=f"模型不可用：{exc}", finished=_now())
                return

        if mode == "wd14":
            try:
                if _WD14 is None:
                    set_state(phase="loading-model", message="加载 WD14 模型")
                    _WD14 = Wd14Tagger()
                tagger = _WD14
            except Exception as exc:  # noqa: BLE001
                set_state(phase="error", running=False, error=f"WD14 不可用：{exc}", finished=_now())
                return

        set_state(phase="tagging", message="")
        processed = added = tagged = 0
        thumb_fail = 0
        for row in rows:
            image_id, path = int(row[0]), row[1]
            names: List[str] = []
            if mode in ("rules", "all"):
                try:
                    names.extend(rule_tags(row))
                except Exception:  # noqa: BLE001
                    pass
            if tagger is not None and path and os.path.exists(path):
                try:
                    from scripts.iib.gallery.api import _ensure_thumb

                    thumb = _ensure_thumb(path, 512)
                    if mode == "wd14" and wd14_cfg:
                        names.extend(tagger.tags(thumb or path, threshold=wd14_cfg[0], max_tags=wd14_cfg[1]))
                    else:
                        names.extend(tagger.tags(thumb or path, threshold=threshold))
                except Exception:  # noqa: BLE001
                    thumb_fail += 1
            try:
                n = attach(conn, image_id, names)
                if n:
                    added += n
                    tagged += 1
                if processed % 20 == 0:
                    conn.commit()
                    set_state(processed=processed, added=added, tagged=tagged)
            except Exception:  # noqa: BLE001
                pass
            processed += 1
        conn.commit()
        set_state(
            running=False,
            phase="done",
            processed=processed,
            added=added,
            tagged=tagged,
            finished=_now(),
            message=f"完成：{processed} 张，{tagged} 张新增标签，共 {added} 个" + (f"，{thumb_fail} 张缩略图失败" if thumb_fail else ""),
        )
    except Exception as exc:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        set_state(running=False, phase="error", error=str(exc), finished=_now())
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def start(mode: str = "all", threshold: float = 0.245, only_missing: bool = False) -> Dict[str, Any]:
    with STATE_LOCK:
        if STATE["running"]:
            return {"ok": False, "message": "已有任务在跑", **snapshot()}
        STATE.update(running=True, phase="queued", mode=mode, error="", message="")
    thread = threading.Thread(target=_run, args=(mode, threshold, only_missing), daemon=True, name="iib-autotag")
    thread.start()
    return {"ok": True, **snapshot()}


def _wd14_thumb(path: str) -> str:
    from scripts.iib.gallery.api import _ensure_thumb

    return _ensure_thumb(path, 512) or path


def wd14_preview(conn, image_id: int, threshold: float = 0.2, limit: int = 30) -> Dict[str, Any]:
    global _WD14
    row = conn.execute("SELECT path FROM image WHERE id = ?", (int(image_id),)).fetchone()
    if not row:
        raise ValueError("图片不存在")
    if _WD14 is None:
        _WD14 = Wd14Tagger()
    items = _WD14.predict(_wd14_thumb(row[0]), threshold=threshold, max_tags=limit)
    return {"items": [{"name": n, "score": s} for n, s in items]}


def wd14_apply(conn, image_id: int, tags: List[str]) -> Dict[str, Any]:
    added = attach(conn, int(image_id), tags)
    conn.commit()
    return {"added": added}


def wd14_batch(conn, ids: List[int], threshold: float = 0.45, max_tags: int = 8) -> Dict[str, Any]:
    from scripts.iib.gallery.service import existing_ids

    global _WD14
    if _WD14 is None:
        _WD14 = Wd14Tagger()
    total = added = tagged = 0
    for image_id in existing_ids(conn, ids):
        row = conn.execute("SELECT path FROM image WHERE id = ?", (int(image_id),)).fetchone()
        if not row or not row[0] or not os.path.exists(row[0]):
            continue
        total += 1
        try:
            names = _WD14.tags(_wd14_thumb(row[0]), threshold=threshold, max_tags=max_tags)
        except Exception:  # noqa: BLE001
            continue
        n = attach(conn, int(image_id), names)
        if n:
            added += n
            tagged += 1
    conn.commit()
    return {"images": total, "tagged": tagged, "added": added}


def wd14_preview_batch(conn, ids: List[int], threshold: float = 0.25, per_image_limit: int = 30) -> Dict[str, Any]:
    """对多张图跑 WD14，只返回至少 2 张共有的标签（便于批量确认）。"""
    global _WD14
    from scripts.iib.gallery.service import existing_ids

    if _WD14 is None:
        _WD14 = Wd14Tagger()
    valid = existing_ids(conn, ids)
    per_image: Dict[int, List[str]] = {}
    counts: Dict[str, int] = {}
    scores: Dict[str, float] = {}
    for image_id in valid:
        row = conn.execute("SELECT path FROM image WHERE id = ?", (int(image_id),)).fetchone()
        if not row or not row[0] or not os.path.exists(row[0]):
            continue
        try:
            preds = _WD14.predict(_wd14_thumb(row[0]), threshold=threshold, max_tags=per_image_limit)
        except Exception:  # noqa: BLE001
            continue
        names = [n for n, _ in preds]
        per_image[int(image_id)] = names
        for name, score in preds:
            counts[name] = counts.get(name, 0) + 1
            scores[name] = max(scores.get(name, 0.0), float(score))
    total = len(per_image)
    items = [
        {"name": name, "count": count, "score": round(scores.get(name, 0.0), 3)}
        for name, count in counts.items()
        if count >= 2
    ]
    items.sort(key=lambda x: (-x["count"], -x["score"]))
    return {"items": items, "per_image": per_image, "total": total}


def wd14_apply_batch(conn, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    added = tagged = 0
    for item in items or []:
        try:
            image_id = int(item.get("image_id"))
        except (TypeError, ValueError):
            continue
        tags = item.get("tags") or []
        if not tags:
            continue
        n = attach(conn, image_id, tags)
        if n:
            added += n
            tagged += 1
    conn.commit()
    return {"tagged": tagged, "added": added}
