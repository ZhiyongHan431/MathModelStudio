"""WebSocket 实时任务事件流路由（支持历史回放与增量断线续传）。"""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.db import db
from app.event_bus import event_bus

router = APIRouter(tags=["ws"])


@router.websocket("/api/ws/tasks/{task_id}")
async def task_ws(websocket: WebSocket, task_id: str, after_id: int = 0) -> None:
    """推送指定任务的全部实时建模进度、代码输出与论文片段。"""
    task = await db.get_task(task_id)
    if not task:
        await websocket.close(code=4004, reason="Task not found")
        return

    await websocket.accept()
    try:
        async for event in event_bus.subscribe(
            task_id, replay=True, after_id=after_id
        ):
            await websocket.send_json(event.model_dump())
    except WebSocketDisconnect:
        return
    except Exception:
        return
