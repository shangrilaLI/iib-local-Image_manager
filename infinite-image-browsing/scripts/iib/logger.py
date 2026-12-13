"""应用日志：优先写项目目录 log.log，失败则退回临时目录，绝不因日志文件阻断启动。"""

from pathlib import Path
import logging
import os
import sys
import tempfile

from scripts.iib.tool import is_dev, cwd

logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")


def _candidate_paths():
    env_path = os.environ.get("IIB_LOG_PATH")
    if env_path:
        yield Path(env_path)
    yield Path(cwd) / "log.log"
    yield Path(tempfile.gettempdir()) / "iib-gallery.log"


def _build_file_handler():
    for path in _candidate_paths():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(path, encoding="utf-8", errors="replace")
            handler.setLevel(logging.DEBUG)
            handler.setFormatter(formatter)
            return handler, path
        except OSError as exc:
            print(f"[iib] cannot open log file {path}: {exc}", file=sys.stderr)
    return None, None


_file_handler, log_path = _build_file_handler()
if _file_handler is not None:
    logger.addHandler(_file_handler)
else:
    print("[iib] file logging disabled, using console only", file=sys.stderr)

console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(formatter)
if is_dev or _file_handler is None:
    logger.addHandler(console_handler)
