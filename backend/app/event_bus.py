"""内存级异步事件总线（替代 Redis Pub/Sub），同时持久化写入 SQLite。"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncGenerator

from app.db import Database
from app.db import db as default_db
from app.schemas import TaskEvent


class EventBus:
    """按 task_id 管理 WebSocket/SSE 订阅者并广播持久化事件。"""

    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db
        self._subscribers: dict[str, set[asyncio.Queue[TaskEvent]]] = defaultdict(set)

    async def publish(self, event: TaskEvent) -> TaskEvent:
        """先写入 SQLite 确保持久化，再广播给所有活跃订阅者。"""
        saved = await self._db.append_event(event)
        queues = list(self._subscribers.get(event.task_id, set()))
        for queue in queues:
            try:
                queue.put_nowait(saved)
            except asyncio.QueueFull:
                # 队列满时丢弃最旧事件避免阻塞工作流
                try:
                    queue.get_nowait()
                    queue.put_nowait(saved)
                except asyncio.QueueEmpty:
                    pass
        return saved

    async def subscribe(
        self, task_id: str, replay: bool = True, after_id: int = 0
    ) -> AsyncGenerator[TaskEvent, None]:
        """订阅指定任务的事件流；可选先回放 SQLite 历史事件。"""
        queue: asyncio.Queue[TaskEvent] = asyncio.Queue(maxsize=500)
        self._subscribers[task_id].add(queue)
        last_sent_id = after_id
        try:
            if replay:
                history = await self._db.get_events(task_id, after_id=after_id)
                for ev in history:
                    if ev.id is not None:
                        last_sent_id = max(last_sent_id, ev.id)
                    yield ev

            while True:
                ev = await queue.get()
                if ev.id is not None and ev.id <= last_sent_id:
                    continue
                if ev.id is not None:
                    last_sent_id = ev.id
                yield ev
        finally:
            self._subscribers[task_id].discard(queue)
            if not self._subscribers[task_id]:
                self._subscribers.pop(task_id, None)


event_bus = EventBus()
