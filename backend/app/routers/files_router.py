"""工作区文件浏览、安全预览/下载、ZIP 异步打包与系统 Finder 打开路由。"""

from __future__ import annotations

import asyncio
import io
import platform
import subprocess
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse

from app.db import db

router = APIRouter(prefix="/api", tags=["files"])

IGNORED_DIRS = {"revisions", "__pycache__", ".ipynb_checkpoints", ".git"}


async def _get_task_work_dir(task_id: str) -> Path:
    task = await db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    work_dir = Path(task.work_dir).resolve()
    if not work_dir.exists():
        raise HTTPException(status_code=404, detail="工作区目录不存在")
    return work_dir


def _is_visible_workspace_file(work_dir: Path, path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    rel_parts = path.relative_to(work_dir).parts
    if any(part in IGNORED_DIRS or part.startswith(".") for part in rel_parts):
        return False
    return True


def _resolve_safe_file(work_dir: Path, rel_path: str) -> Path:
    target = (work_dir / rel_path).resolve()
    try:
        target.relative_to(work_dir)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="非法文件路径") from exc
    if not target.exists() or not target.is_file() or target.is_symlink():
        raise HTTPException(status_code=404, detail="文件不存在")
    return target


@router.get("/tasks/{task_id}/files")
async def list_task_files(task_id: str) -> dict[str, Any]:
    """列出任务工作区中的所有可见产物文件（过滤内部快照与缓存目录）。"""
    work_dir = await _get_task_work_dir(task_id)
    items: list[dict[str, Any]] = []
    for path in sorted(work_dir.rglob("*")):
        if not _is_visible_workspace_file(work_dir, path):
            continue
        rel = path.relative_to(work_dir).as_posix()
        encoded_rel = urllib.parse.quote(rel, safe="/")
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
                "url": f"/api/tasks/{task_id}/files/raw/{encoded_rel}",
            }
        )
    return {"work_dir": str(work_dir), "files": items}


@router.get("/tasks/{task_id}/files/raw/{file_path:path}")
async def serve_task_file(
    task_id: str,
    file_path: str,
    download: bool = Query(default=False),
) -> FileResponse:
    """读取或下载工作区内的单个文件（默认 inline 便于图片/PDF 预览，download=1 时强制下载）。"""
    work_dir = await _get_task_work_dir(task_id)
    target = _resolve_safe_file(work_dir, file_path)
    return FileResponse(
        path=target,
        filename=target.name,
        content_disposition_type="attachment" if download else "inline",
    )


def _build_zip_bytes(work_dir: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(work_dir.rglob("*")):
            if _is_visible_workspace_file(work_dir, path):
                zf.write(path, arcname=path.relative_to(work_dir).as_posix())
    return buf.getvalue()


@router.get("/tasks/{task_id}/files/download-zip")
async def download_task_zip(task_id: str) -> StreamingResponse:
    """在后台线程打包工作区可见产物为 ZIP 流（自动跳过符号链接与内部快照）。"""
    work_dir = await _get_task_work_dir(task_id)
    zip_bytes = await asyncio.to_thread(_build_zip_bytes, work_dir)
    return StreamingResponse(
        io.BytesIO(zip_bytes),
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
