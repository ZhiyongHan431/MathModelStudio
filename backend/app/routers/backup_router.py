"""历史会话与工作区一键整包备份导出 / 无损合并导入路由。"""

from __future__ import annotations

import asyncio
import io
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.agents.workflow import task_runner
from app.config import get_app_data_dir, get_db_path, get_workspaces_dir
from app.db import db

router = APIRouter(prefix="/api/backup", tags=["backup"])

IGNORED_DIRS = {"__pycache__", ".ipynb_checkpoints", ".git"}


def _create_backup_zip_bytes(db_path: Path, workspaces_dir: Path) -> bytes:
    """使用 SQLite 在线备份 API 生成事务一致的数据库快照，并与全部工作区一起打包为 ZIP。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        snap_db = Path(tmpdir) / "mathmodel_studio.db"
        if db_path.exists():
            src = sqlite3.connect(str(db_path))
            dst = sqlite3.connect(str(snap_db))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            if snap_db.exists():
                zf.write(snap_db, arcname="mathmodel_studio.db")
            if workspaces_dir.is_dir():
                for path in sorted(workspaces_dir.rglob("*")):
                    if not path.is_file() or path.is_symlink():
                        continue
                    rel_parts = path.relative_to(workspaces_dir).parts
                    if any(p in IGNORED_DIRS or p.startswith(".") for p in rel_parts):
                        continue
                    arc = Path("workspaces") / path.relative_to(workspaces_dir)
                    zf.write(path, arcname=arc.as_posix())
        return buf.getvalue()


def _merge_backup_zip_sync(
    zip_bytes: bytes,
    target_db_path: Path,
    target_workspaces_dir: Path,
    restore_settings: bool,
) -> dict[str, Any]:
    """安全解压并无损合并备份包中的历史任务、事件流、工作区文件与可选 API 设置。"""
    imported_tasks = 0
    skipped_tasks = 0
    restored_settings = False

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir).resolve()
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    # 防 ZipSlip 路径穿越与符号链接
                    dest = (tmp_root / info.filename).resolve()
                    try:
                        dest.relative_to(tmp_root)
                    except ValueError:
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(zf.read(info))
        except zipfile.BadZipFile as exc:
            raise ValueError("上传的文件不是有效的 ZIP 备份包") from exc

        src_db_path = tmp_root / "mathmodel_studio.db"
        if not src_db_path.is_file():
            raise ValueError("备份包中缺少 mathmodel_studio.db，请确认这是由 MathModel Studio 导出的备份文件")

        src_ws_root = tmp_root / "workspaces"
        target_workspaces_dir.mkdir(parents=True, exist_ok=True)

        src_conn = sqlite3.connect(str(src_db_path))
        src_conn.row_factory = sqlite3.Row
        dst_conn = sqlite3.connect(str(target_db_path), timeout=30.0)
        dst_conn.row_factory = sqlite3.Row
        try:
            dst_conn.execute("PRAGMA busy_timeout = 30000;")
            dst_conn.execute("PRAGMA foreign_keys = ON;")

            # 1. 合并任务与事件（保留当前已有任务，仅导入当前不存在的历史任务）
            existing_ids = {
                row["task_id"]
                for row in dst_conn.execute("SELECT task_id FROM tasks").fetchall()
            }
            src_tasks = src_conn.execute("SELECT * FROM tasks").fetchall()
            for t in src_tasks:
                tid = t["task_id"]
                if tid in existing_ids:
                    skipped_tasks += 1
                    continue

                new_work_dir = str((target_workspaces_dir / tid).resolve())
                # 复制对应工作区目录
                src_task_ws = src_ws_root / tid
                dst_task_ws = target_workspaces_dir / tid
                if src_task_ws.is_dir():
                    if dst_task_ws.exists():
                        shutil.rmtree(dst_task_ws, ignore_errors=True)
                    shutil.copytree(src_task_ws, dst_task_ws, symlinks=False)
                else:
                    dst_task_ws.mkdir(parents=True, exist_ok=True)

                dst_conn.execute(
                    """
                    INSERT INTO tasks (
                        task_id, title, problem_text, status, stage,
                        template, language, output_format, enable_hil, work_dir,
                        plan_json, modeling_json, verify_report_json, paper_markdown,
                        prompt_tokens, completion_tokens, error_message, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        t["title"],
                        t["problem_text"],
                        t["status"],
                        t["stage"],
                        t["template"],
                        t["language"],
                        t["output_format"],
                        t["enable_hil"],
                        new_work_dir,
                        t["plan_json"],
                        t["modeling_json"],
                        t["verify_report_json"],
                        t["paper_markdown"],
                        t["prompt_tokens"],
                        t["completion_tokens"],
                        t["error_message"],
                        t["created_at"],
                        t["updated_at"],
                    ),
                )

                src_events = src_conn.execute(
                    "SELECT * FROM task_events WHERE task_id = ? ORDER BY id ASC",
                    (tid,),
                ).fetchall()
                for ev in src_events:
                    dst_conn.execute(
                        """
                        INSERT INTO task_events (
                            task_id, event_type, agent, stage, title, content, payload_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tid,
                            ev["event_type"],
                            ev["agent"],
                            ev["stage"],
                            ev["title"],
                            ev["content"],
                            ev["payload_json"],
                            ev["created_at"],
                        ),
                    )
                imported_tasks += 1

            # 2. 可选恢复 API 配置（若勾选恢复，或当前尚未配置过）
            src_setting = src_conn.execute(
                "SELECT value_json, updated_at FROM app_settings WHERE key = 'api_settings'"
            ).fetchone()
            dst_setting = dst_conn.execute(
                "SELECT value_json FROM app_settings WHERE key = 'api_settings'"
            ).fetchone()
            if src_setting and (restore_settings or not dst_setting):
                dst_conn.execute(
                    """
                    INSERT INTO app_settings(key, value_json, updated_at)
                    VALUES ('api_settings', ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (src_setting["value_json"], src_setting["updated_at"]),
                )
                restored_settings = True

            dst_conn.commit()
        finally:
            src_conn.close()
            dst_conn.close()

    return {
        "imported_tasks": imported_tasks,
        "skipped_tasks": skipped_tasks,
        "restored_settings": restored_settings,
    }


@router.get("/info")
async def backup_info() -> dict[str, Any]:
    """返回当前历史数据保存目录与任务统计信息。"""
    tasks = await db.list_tasks(limit=1000)
    data_dir = get_app_data_dir()
    return {
        "data_dir": str(data_dir),
        "db_path": str(get_db_path()),
        "workspaces_dir": str(get_workspaces_dir()),
        "task_count": len(tasks),
    }


@router.get("/export")
async def export_backup() -> StreamingResponse:
    """将全部历史会话数据库与工作区论文/图表打包为单个 ZIP 下载。"""
    zip_bytes = await asyncio.to_thread(
        _create_backup_zip_bytes, get_db_path(), get_workspaces_dir()
    )
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(
        io.BytesIO(zip_bytes),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="MathModelStudio_backup_{ts}.zip"'
        },
    )


@router.post("/import")
async def import_backup(
    file: UploadFile = File(...),
    restore_settings: bool = False,
) -> dict[str, Any]:
    """无损合并导入历史备份 ZIP（自动修正路径并保留现有任务）。"""
    if task_runner._handles:
        raise HTTPException(
            status_code=409, detail="当前有任务正在运行，请先等待完成或停止后再导入备份"
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="上传的备份文件为空")
    if len(content) > 500 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="备份包超过 500MB 限制")

    try:
        result = await asyncio.to_thread(
            _merge_backup_zip_sync,
            content,
            get_db_path(),
            get_workspaces_dir(),
            restore_settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await db.recover_interrupted_tasks()
    await db.reconcile_workspace_paths(get_workspaces_dir())
    return {"ok": True, **result}
