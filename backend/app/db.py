"""SQLite 持久化存储层：保存配置、历史任务与实时事件日志（零 Redis 依赖）。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from app.config import get_db_path
from app.schemas import AppApiSettings, TaskDetail, TaskEvent, TaskStatus, TaskSummary


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """异步 SQLite 数据访问封装。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path

    @property
    def db_path(self) -> Path:
        return self._db_path or get_db_path()

    async def init(self) -> None:
        """初始化数据库表结构。"""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    problem_text TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'init',
                    template TEXT NOT NULL DEFAULT 'cumcm',
                    language TEXT NOT NULL DEFAULT 'zh',
                    output_format TEXT NOT NULL DEFAULT 'typst_pdf',
                    enable_hil INTEGER NOT NULL DEFAULT 0,
                    work_dir TEXT NOT NULL,
                    plan_json TEXT,
                    modeling_json TEXT,
                    verify_report_json TEXT,
                    paper_markdown TEXT NOT NULL DEFAULT '',
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
                )
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_task_id ON task_events(task_id, id);"
            )
            await conn.commit()

    # ---------- Settings ----------

    async def get_settings(self) -> AppApiSettings:
        """读取持久化 API 设置，首次运行返回默认值。"""
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute(
                "SELECT value_json FROM app_settings WHERE key = 'api_settings'"
            )
            row = await cursor.fetchone()
            if not row:
                return AppApiSettings()
            return AppApiSettings.model_validate_json(row[0])

    async def save_settings(self, settings: AppApiSettings) -> AppApiSettings:
        """保存 API 设置到本地 SQLite。"""
        now = _now_iso()
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                """
                INSERT INTO app_settings(key, value_json, updated_at)
                VALUES ('api_settings', ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (settings.model_dump_json(), now),
            )
            await conn.commit()
        return settings

    # ---------- Tasks ----------

    async def create_task(
        self,
        *,
        task_id: str,
        title: str,
        problem_text: str,
        template: str,
        language: str,
        output_format: str,
        enable_hil: bool,
        work_dir: str,
    ) -> TaskDetail:
        """创建一条新的建模任务记录。"""
        now = _now_iso()
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                """
                INSERT INTO tasks (
                    task_id, title, problem_text, status, stage,
                    template, language, output_format, enable_hil, work_dir,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    title,
                    problem_text,
                    TaskStatus.PENDING.value,
                    "init",
                    template,
                    language,
                    output_format,
                    1 if enable_hil else 0,
                    work_dir,
                    now,
                    now,
                ),
            )
            await conn.commit()
        detail = await self.get_task(task_id)
        assert detail is not None
        return detail

    async def update_task(
        self,
        task_id: str,
        *,
        title: str | None = None,
        status: TaskStatus | None = None,
        stage: str | None = None,
        plan_json: dict[str, Any] | None = None,
        modeling_json: dict[str, Any] | None = None,
        verify_report: dict[str, Any] | None = None,
        paper_markdown: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """按需更新任务字段。"""
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [_now_iso()]

        if title is not None:
            updates.append("title = ?")
            params.append(title)
        if status is not None:
            updates.append("status = ?")
            params.append(status.value)
        if stage is not None:
            updates.append("stage = ?")
            params.append(stage)
        if plan_json is not None:
            updates.append("plan_json = ?")
            params.append(json.dumps(plan_json, ensure_ascii=False))
        if modeling_json is not None:
            updates.append("modeling_json = ?")
            params.append(json.dumps(modeling_json, ensure_ascii=False))
        if verify_report is not None:
            updates.append("verify_report_json = ?")
            params.append(json.dumps(verify_report, ensure_ascii=False))
        if paper_markdown is not None:
            updates.append("paper_markdown = ?")
            params.append(paper_markdown)
        if error_message is not None:
            updates.append("error_message = ?")
            params.append(error_message)

        params.append(task_id)
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                f"UPDATE tasks SET {', '.join(updates)} WHERE task_id = ?",
                params,
            )
            await conn.commit()

    async def add_token_usage(
        self, task_id: str, prompt_tokens: int, completion_tokens: int
    ) -> tuple[int, int]:
        """累加任务的 Token 消耗（仅用于本地费用透明展示）。"""
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                """
                UPDATE tasks
                SET prompt_tokens = prompt_tokens + ?,
                    completion_tokens = completion_tokens + ?,
                    updated_at = ?
                WHERE task_id = ?
                """,
                (prompt_tokens, completion_tokens, _now_iso(), task_id),
            )
            await conn.commit()
            cursor = await conn.execute(
                "SELECT prompt_tokens, completion_tokens FROM tasks WHERE task_id = ?",
                (task_id,),
            )
            row = await cursor.fetchone()
            return (int(row[0]), int(row[1])) if row else (0, 0)

    async def list_tasks(self, limit: int = 50) -> list[TaskSummary]:
        """按创建时间倒序查询历史任务列表。"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                """
                SELECT task_id, title, status, stage, template, language,
                       output_format, prompt_tokens, completion_tokens,
                       created_at, updated_at, error_message
                FROM tasks
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = await cursor.fetchall()
            return [
                TaskSummary(
                    task_id=row["task_id"],
                    title=row["title"],
                    status=TaskStatus(row["status"]),
                    stage=row["stage"],
                    template=row["template"],
                    language=row["language"],
                    output_format=row["output_format"],
                    prompt_tokens=row["prompt_tokens"],
                    completion_tokens=row["completion_tokens"],
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    error_message=row["error_message"],
                )
                for row in rows
            ]

    async def get_task(self, task_id: str) -> TaskDetail | None:
        """获取单个任务的完整详情。"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
            )
            row = await cursor.fetchone()
            if not row:
                return None
            return TaskDetail(
                task_id=row["task_id"],
                title=row["title"],
                problem_text=row["problem_text"],
                status=TaskStatus(row["status"]),
                stage=row["stage"],
                template=row["template"],
                language=row["language"],
                output_format=row["output_format"],
                enable_hil=bool(row["enable_hil"]),
                work_dir=row["work_dir"],
                plan_json=json.loads(row["plan_json"]) if row["plan_json"] else None,
                modeling_json=json.loads(row["modeling_json"])
                if row["modeling_json"]
                else None,
                verify_report=json.loads(row["verify_report_json"])
                if row["verify_report_json"]
                else None,
                paper_markdown=row["paper_markdown"] or "",
                prompt_tokens=row["prompt_tokens"],
                completion_tokens=row["completion_tokens"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                error_message=row["error_message"],
            )

    async def delete_task(self, task_id: str) -> bool:
        """删除任务及其事件记录。"""
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("DELETE FROM task_events WHERE task_id = ?", (task_id,))
            cursor = await conn.execute(
                "DELETE FROM tasks WHERE task_id = ?", (task_id,)
            )
            await conn.commit()
            return cursor.rowcount > 0

    # ---------- Events ----------

    async def append_event(self, event: TaskEvent) -> TaskEvent:
        """持久化一条任务事件并返回填充了 id 与 created_at 的对象。"""
        created_at = event.created_at or _now_iso()
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute(
                """
                INSERT INTO task_events (
                    task_id, event_type, agent, stage, title, content, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.task_id,
                    event.event_type,
                    event.agent,
                    event.stage,
                    event.title,
                    event.content,
                    json.dumps(event.payload, ensure_ascii=False),
                    created_at,
                ),
            )
            await conn.commit()
            event_id = cursor.lastrowid
        return event.model_copy(update={"id": event_id, "created_at": created_at})

    async def get_events(self, task_id: str, after_id: int = 0) -> list[TaskEvent]:
        """获取任务的事件历史（支持增量拉取）。"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                """
                SELECT * FROM task_events
                WHERE task_id = ? AND id > ?
                ORDER BY id ASC
                """,
                (task_id, after_id),
            )
            rows = await cursor.fetchall()
            return [
                TaskEvent(
                    id=row["id"],
                    task_id=row["task_id"],
                    event_type=row["event_type"],
                    agent=row["agent"],
                    stage=row["stage"],
                    title=row["title"],
                    content=row["content"],
                    payload=json.loads(row["payload_json"]) if row["payload_json"] else {},
                    created_at=row["created_at"],
                )
                for row in rows
            ]


db = Database()
