"""应用路径与运行配置模块。

支持在 macOS / Windows 桌面端（默认 Documents/MathModelStudio）和本地开发目录无缝切换。
"""

from __future__ import annotations

import os
import platform
from pathlib import Path


def get_app_data_dir() -> Path:
    """获取持久化数据目录（存放 SQLite 数据库与各任务工作区）。"""
    env_dir = os.environ.get("MATHMODEL_DATA_DIR")
    if env_dir:
        path = Path(env_dir).expanduser().resolve()
    elif os.environ.get("MATHMODEL_DESKTOP") == "1" and platform.system() in ("Darwin", "Windows"):
        path = Path.home() / "Documents" / "MathModelStudio"
    else:
        path = Path(__file__).resolve().parents[2] / "data"

    path.mkdir(parents=True, exist_ok=True)
    return path


def get_workspaces_dir() -> Path:
    """获取任务工作区根目录。"""
    path = get_app_data_dir() / "workspaces"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db_path() -> Path:
    """获取 SQLite 数据库文件路径。"""
    return get_app_data_dir() / "mathmodel_studio.db"


def get_frontend_dist_dir() -> Path | None:
    """定位已构建的前端静态资源目录（用于生产/桌面端直接托管）。"""
    env_dist = os.environ.get("MATHMODEL_FRONTEND_DIST")
    if env_dist:
        candidate = Path(env_dist).expanduser().resolve()
        if candidate.is_dir():
            return candidate

    candidate = (Path(__file__).resolve().parents[2] / "frontend" / "dist").resolve()
    if candidate.is_dir():
        return candidate
    return None
