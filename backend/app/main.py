"""FastAPI 主入口：初始化 SQLite、注册所有 API/WS 路由并在生产/桌面模式下托管前端静态页。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agents.workflow import task_runner
from app.config import get_frontend_dist_dir
from app.db import db
from app.routers import files_router, settings_router, tasks_router, ws_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await db.init()
    try:
        yield
    finally:
        await task_runner.shutdown_all()


app = FastAPI(
    title="MathModel Studio API",
    version="0.1.0",
    description="本地优先的数学建模多 Agent 软件后端（无积分、直连大模型 API、零 Redis）",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(settings_router.router)
app.include_router(tasks_router.router)
app.include_router(files_router.router)
app.include_router(ws_router.router)

# 如果存在已构建的前端 dist 目录，直接由 FastAPI 托管（方便打包或单端口访问）
_frontend_dist = get_frontend_dist_dir()
if _frontend_dist is not None:
    assets_dir = _frontend_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        candidate = (_frontend_dist / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and _frontend_dist in candidate.parents
        ):
            return FileResponse(candidate)
        return FileResponse(_frontend_dist / "index.html")
