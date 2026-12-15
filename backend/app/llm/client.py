"""高可靠 LLM 客户端封装：有限重试、异步取消、工具消息自修复与 Token 统计。"""

from __future__ import annotations

import asyncio
from typing import Any

from app.db import db
from app.event_bus import event_bus
from app.llm.providers import get_adapter
from app.llm.types import LLMResponse
from app.schemas import ModelRoleConfig, TaskEvent


def sanitize_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """修复对话历史中的孤立 tool_calls 或 tool 响应，避免 API 报 400。"""
    cleaned: list[dict[str, Any]] = []
    i = 0
    while i < len(messages):
        msg = messages[i]
        role = msg.get("role")
        if role == "assistant" and msg.get("tool_calls"):
            expected_ids = {tc.get("id") for tc in msg["tool_calls"] if tc.get("id")}
            j = i + 1
            found_ids: set[str] = set()
            tool_msgs: list[dict[str, Any]] = []
            while j < len(messages) and messages[j].get("role") == "tool":
                tid = messages[j].get("tool_call_id")
                if tid in expected_ids:
                    found_ids.add(tid)
                    tool_msgs.append(messages[j])
                j += 1
            cleaned.append(msg)
            cleaned.extend(tool_msgs)
            for missing_id in expected_ids - found_ids:
                cleaned.append(
                    {
                        "role": "tool",
                        "tool_call_id": missing_id,
                        "content": "[Execution interrupted]",
                    }
                )
            i = j
        elif role == "tool":
            i += 1
        else:
            cleaned.append(msg)
            i += 1
    return cleaned


class LLMClient:
    """面向单个 Agent 角色的异步 LLM 调用客户端。"""

    def __init__(
        self,
        *,
        task_id: str,
        role: str,
        config: ModelRoleConfig,
        cancel_event: asyncio.Event | None = None,
        max_retries: int = 3,
    ) -> None:
        self.task_id = task_id
        self.role = role
        self.config = config
        self.cancel_event = cancel_event
        self.max_retries = max_retries
        self.adapter = get_adapter(config.protocol)

    async def _sleep_or_cancel(self, seconds: float) -> None:
        if not self.cancel_event:
            await asyncio.sleep(seconds)
            return
        try:
            await asyncio.wait_for(self.cancel_event.wait(), timeout=seconds)
            raise asyncio.CancelledError("任务已被用户停止")
        except asyncio.TimeoutError:
            return

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> LLMResponse:
        """执行异步 LLM 调用，支持指数退避重试、可取消等待与 Token 统计。"""
        safe_messages = sanitize_messages(messages)
        last_error: Exception | None = None

        for attempt in range(self.max_retries):
            if self.cancel_event and self.cancel_event.is_set():
                raise asyncio.CancelledError("任务已被用户停止")

            coro = self.adapter.call(
                messages=safe_messages,
                model=self.config.model,
                api_key=self.config.api_key,
                base_url=self.config.base_url,
                tools=tools,
                max_tokens=max_tokens or self.config.max_tokens,
                temperature=self.config.temperature
                if temperature is None
                else temperature,
            )

            try:
                if self.cancel_event:
                    api_task = asyncio.create_task(coro)
                    cancel_task = asyncio.create_task(self.cancel_event.wait())
                    done, pending = await asyncio.wait(
                        {api_task, cancel_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for p in pending:
                        p.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    if cancel_task in done:
                        raise asyncio.CancelledError("任务已被用户停止")
                    response = api_task.result()
                else:
                    response = await coro

                if response.usage.total_tokens > 0:
                    total_p, total_c = await db.add_token_usage(
                        self.task_id,
                        response.usage.prompt_tokens,
                        response.usage.completion_tokens,
                    )
                    await event_bus.publish(
                        TaskEvent(
                            task_id=self.task_id,
                            event_type="token_usage",
                            agent=self.role,
                            payload={
                                "prompt_tokens": total_p,
                                "completion_tokens": total_c,
                                "delta_prompt": response.usage.prompt_tokens,
                                "delta_completion": response.usage.completion_tokens,
                            },
                        )
                    )
                return response

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = exc
                status_code = getattr(exc, "status_code", None)
                err_str = str(exc)
                if status_code in {400, 401, 403, 404, 422} or "invalid_api_key" in err_str.lower():
                    raise
                if attempt + 1 < self.max_retries:
                    wait_sec = 2 ** (attempt + 1)
                    await event_bus.publish(
                        TaskEvent(
                            task_id=self.task_id,
                            event_type="system",
                            agent=self.role,
                            title="模型调用重试",
                            content=f"{self.role} 调用失败（{err_str[:120]}），{wait_sec}s 后进行第 {attempt + 2} 次重试...",
                            payload={"level": "warning"},
                        )
                    )
                    await self._sleep_or_cancel(wait_sec)

        assert last_error is not None
        raise last_error
