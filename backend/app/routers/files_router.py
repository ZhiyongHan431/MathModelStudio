"""工作区文件浏览、单文件访问、ZIP 一键打包下载与系统 Finder 打开路由。"""

from __future__ import annotations

import io
import platform
import subprocess
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from app.db import db

router = APIRouter(prefix="/api", tags=["files"])


async def _get_task_work_dir(task_id: str) -> Path:
    task = await db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    work_dir = Path(task.work_dir).resolve()
    if not work_dir.exists():
        raise HTTPException(status_code=404, detail="工作区目录不存在")
    return work_dir


def _resolve_safe_file(work_dir: Path, rel_path: str) -> Path:
    target = (work_dir / rel_path).resolve()
    if work_dir != target and work_dir not in target.parents:
        raise HTTPException(status_code=403, detail="非法文件路径")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return target


@router.get("/tasks/{task_id}/files")
async def list_task_files(task_id: str) -> dict[str, Any]:
    """列出任务工作区中的所有文件（包含 figures/ 子目录图表）。"""
    work_dir = await _get_task_work_dir(task_id)
    items: list[dict[str, Any]] = []
    for path in sorted(work_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(work_dir).as_posix()
        ext = path.suffix.lower()
        if ext in {".png", ".jpg", ".jpeg", ".svg"}:
            category = "figure"
        elif ext in {".md", ".docx", ".pdf", ".typ", ".tex"}:
            category = "paper"
        elif ext in {".ipynb", ".py"}:
            category = "code"
        else:
            category = "data"
        items.append(
            {
                "name": path.name,
                "path": rel,
                "size": path.stat().st_size,
                "category": category,
                "url": f"/api/tasks/{task_id}/files/raw/{rel}",
            }
        )
    return {"work_dir": str(work_dir), "files": items}


@router.get("/tasks/{task_id}/files/raw/{file_path:path}")
async def serve_task_file(task_id: str, file_path: str) -> FileResponse:
    """读取或下载工作区内的单个文件（用于图片内嵌、PDF 预览与下载）。"""
    work_dir = await _get_task_work_dir(task_id)
    target = _resolve_safe_file(work_dir, file_path)
    return FileResponse(path=target, filename=target.name)


@router.get("/tasks/{task_id}/files/download-zip")
async def download_task_zip(task_id: str) -> StreamingResponse:
    """将整个任务工作区一键打包为 ZIP 流下载。"""
    work_dir = await _get_task_work_dir(task_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(work_dir.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=path.relative_to(work_dir).as_posix())
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="mathmodel_{task_id}.zip"'
        },
    )


@router.post("/tasks/{task_id}/files/open-folder")
async def open_task_folder(task_id: str) -> dict[str, Any]:
    """在本地文件管理器（macOS Finder / Linux / Windows）中直接打开任务产物目录。"""
    work_dir = await _get_task_work_dir(task_id)
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.Popen(["open", str(work_dir)])
        elif system == "Windows":
            subprocess.Popen(["explorer", str(work_dir)])
        else:
            subprocess.Popen(["xdg-open", str(work_dir)])
        return {"ok": True, "path": str(work_dir)}
    except Exception as exc:
        return {"ok": False, "path": str(work_dir), "message": str(exc)}
