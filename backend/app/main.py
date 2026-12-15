"""FastAPI 主入口：初始化 SQLite、崩溃任务恢复、安全 CORS 限制与前端静态托管。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agents.workflow import task_runner
from app.config import get_frontend_dist_dir, get_workspaces_dir
from app.db import db
from app.routers import backup_router, files_router, settings_router, tasks_router, ws_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await db.init()
    await db.recover_interrupted_tasks()
    await db.reconcile_workspace_paths(get_workspaces_dir())
    try:
        yield
    finally:
        await task_runner.shutdown_all()


app = FastAPI(
    title="MathModel Studio API",
    version="0.3.0",
    description="本地优先的数学建模多 Agent 软件后端（无积分、直连大模型 API、零 Redis）",
    lifespan=lifespan,
)

# 仅允许本机前端访问，防止外部网页跨域读取本地 API 配置或触发代码执行
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(settings_router.router)
app.include_router(tasks_router.router)
app.include_router(files_router.router)
app.include_router(backup_router.router)
app.include_router(ws_router.router)

_frontend_dist = get_frontend_dist_dir()
if _frontend_dist is not None:
    assets_dir = _frontend_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        candidate = (_frontend_dist / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and _frontend_dist in candidate.parents
        ):
            return FileResponse(candidate)
        return FileResponse(_frontend_dist / "index.html")
