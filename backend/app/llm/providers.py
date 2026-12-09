"""多协议原生 LLM 适配器（OpenAI Chat / OpenAI Responses / Anthropic Messages）。"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any

from anthropic import AsyncAnthropic
from openai import AsyncOpenAI

from app.llm.types import LLMResponse, TokenUsage, ToolCall
from app.schemas import ApiProtocol


class BaseProviderAdapter(ABC):
    """LLM 协议适配器基类。"""

    @abstractmethod
    async def call(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        api_key: str,
        base_url: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 8192,
        temperature: float = 0.2,
    ) -> LLMResponse:
        """发送对话请求并返回统一格式的 LLMResponse。"""


def _effective_api_key(api_key: str, base_url: str | None) -> str:
    """本地 Ollama / LM Studio 允许不填 Key，自动填充占位符。"""
    key = (api_key or "").strip()
    if key:
        return key
    if base_url and ("localhost" in base_url or "127.0.0.1" in base_url):
        return "local-no-key-needed"
    return ""


class OpenAIChatAdapter(BaseProviderAdapter):
    """标准 OpenAI Chat Completions 协议适配器（兼容绝大多数国产与开源 API）。"""

    async def call(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        api_key: str,
        base_url: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 8192,
        temperature: float = 0.2,
    ) -> LLMResponse:
        client = AsyncOpenAI(
            api_key=_effective_api_key(api_key, base_url),
            base_url=base_url.strip() if base_url and base_url.strip() else None,
            timeout=180.0,
        )
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        # 推理模型（如 o1/o3/deepseek-reasoner）部分不接受 temperature
        if not any(tag in model.lower() for tag in ("o1", "o3", "o4-mini", "reasoner")):
            kwargs["temperature"] = temperature
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        resp = await client.chat.completions.create(**kwargs)
        choice = resp.choices[0].message

        tool_calls: list[ToolCall] = []
        if choice.tool_calls:
            for tc in choice.tool_calls:
                tool_calls.append(
                    ToolCall(
                        id=tc.id,
                        name=tc.function.name,
                        arguments=tc.function.arguments or "{}",
                    )
                )

        reasoning = getattr(choice, "reasoning_content", None) or ""
        usage = TokenUsage(
            prompt_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(resp.usage, "completion_tokens", 0) or 0,
        )
        return LLMResponse(
            content=choice.content or "",
            reasoning_content=reasoning,
            tool_calls=tool_calls,
            usage=usage,
        )


class OpenAIResponsesAdapter(BaseProviderAdapter):
    """OpenAI Responses API 协议适配器。"""

    @staticmethod
    def _convert_messages(
        messages: list[dict[str, Any]],
    ) -> tuple[str | None, list[dict[str, Any]]]:
        instructions_parts: list[str] = []
        input_items: list[dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content") or ""
            if role == "system":
                instructions_parts.append(str(content))
            elif role == "tool":
                input_items.append(
                    {
                        "type": "function_call_output",
                        "call_id": msg.get("tool_call_id", ""),
                        "output": str(content),
                    }
                )
            elif role == "assistant" and msg.get("tool_calls"):
                if content:
                    input_items.append({"role": "assistant", "content": str(content)})
                for tc in msg["tool_calls"]:
                    fn = tc.get("function", {})
                    input_items.append(
                        {
                            "type": "function_call",
                            "call_id": tc.get("id", ""),
                            "name": fn.get("name", ""),
                            "arguments": fn.get("arguments", "{}"),
                        }
                    )
            else:
                input_items.append({"role": role, "content": str(content)})
        instructions = "\n\n".join(instructions_parts) if instructions_parts else None
        return instructions, input_items

    @staticmethod
    def _convert_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        if not tools:
            return []
        converted: list[dict[str, Any]] = []
        for t in tools:
            if t.get("type") == "function" and "function" in t:
                fn = t["function"]
                converted.append(
                    {
                        "type": "function",
                        "name": fn["name"],
                        "description": fn.get("description", ""),
                        "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                    }
                )
        return converted

    async def call(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        api_key: str,
        base_url: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 8192,
        temperature: float = 0.2,
    ) -> LLMResponse:
        client = AsyncOpenAI(
            api_key=_effective_api_key(api_key, base_url),
            base_url=base_url.strip() if base_url and base_url.strip() else None,
            timeout=180.0,
        )
        instructions, input_items = self._convert_messages(messages)
        kwargs: dict[str, Any] = {
            "model": model,
            "input": input_items,
            "max_output_tokens": max_tokens,
        }
        if instructions:
            kwargs["instructions"] = instructions
        converted_tools = self._convert_tools(tools)
        if converted_tools:
            kwargs["tools"] = converted_tools

        resp = await client.responses.create(**kwargs)

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for item in getattr(resp, "output", []) or []:
            item_type = getattr(item, "type", "")
            if item_type == "message":
                for block in getattr(item, "content", []) or []:
                    if getattr(block, "type", "") in ("output_text", "text"):
                        text_parts.append(getattr(block, "text", ""))
            elif item_type == "function_call":
                tool_calls.append(
                    ToolCall(
                        id=getattr(item, "call_id", "") or getattr(item, "id", ""),
                        name=getattr(item, "name", ""),
                        arguments=getattr(item, "arguments", "{}"),
                    )
                )

        usage_obj = getattr(resp, "usage", None)
        usage = TokenUsage(
            prompt_tokens=getattr(usage_obj, "input_tokens", 0) or 0,
            completion_tokens=getattr(usage_obj, "output_tokens", 0) or 0,
        )
        return LLMResponse(
            content="\n".join(text_parts).strip(),
            tool_calls=tool_calls,
            usage=usage,
        )


class AnthropicAdapter(BaseProviderAdapter):
    """Anthropic Messages 协议适配器（正确兼容 OpenAI/Anthropic 两种工具定义格式）。"""

    @staticmethod
    def _convert_messages(
        messages: list[dict[str, Any]],
    ) -> tuple[str | None, list[dict[str, Any]]]:
        system_parts: list[str] = []
        anthropic_msgs: list[dict[str, Any]] = []

        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content") or ""
            if role == "system":
                system_parts.append(str(content))
            elif role == "assistant":
                blocks: list[dict[str, Any]] = []
                if content:
                    blocks.append({"type": "text", "text": str(content)})
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    raw_args = fn.get("arguments", "{}")
                    try:
                        parsed_args = (
                            json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        )
                    except json.JSONDecodeError:
                        parsed_args = {}
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.get("id", ""),
                            "name": fn.get("name", ""),
                            "input": parsed_args if isinstance(parsed_args, dict) else {},
                        }
                    )
                if blocks:
                    anthropic_msgs.append({"role": "assistant", "content": blocks})
            elif role == "tool":
                tool_block = {
                    "type": "tool_result",
                    "tool_use_id": msg.get("tool_call_id", ""),
                    "content": str(content),
                }
                # 合并相邻的 tool_result 为同一条 user 消息，满足 Anthropic 严格交替约束
                if (
                    anthropic_msgs
                    and anthropic_msgs[-1]["role"] == "user"
                    and isinstance(anthropic_msgs[-1]["content"], list)
                ):
                    anthropic_msgs[-1]["content"].append(tool_block)
                else:
                    anthropic_msgs.append({"role": "user", "content": [tool_block]})
            else:
                text_block = {"type": "text", "text": str(content)}
                if (
                    anthropic_msgs
                    and anthropic_msgs[-1]["role"] == "user"
                    and isinstance(anthropic_msgs[-1]["content"], list)
                ):
                    anthropic_msgs[-1]["content"].append(text_block)
                else:
                    anthropic_msgs.append({"role": "user", "content": [text_block]})

        system_text = "\n\n".join(system_parts) if system_parts else None
        return system_text, anthropic_msgs

    @staticmethod
    def _convert_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        if not tools:
            return []
        converted: list[dict[str, Any]] = []
        for tool in tools:
            if tool.get("type") == "function" and "function" in tool:
                fn = tool["function"]
                converted.append(
                    {
                        "name": fn["name"],
                        "description": fn.get("description", ""),
                        "input_schema": fn.get(
                            "parameters", {"type": "object", "properties": {}}
                        ),
                    }
                )
            elif "name" in tool and "input_schema" in tool:
                converted.append(tool)
        return converted

    async def call(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        api_key: str,
        base_url: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 8192,
        temperature: float = 0.2,
    ) -> LLMResponse:
        clean_base = base_url.strip() if base_url and base_url.strip() else None
        # 允许用户填写带 /v1 的地址，Anthropic SDK 会自行拼接 /v1/messages
        if clean_base and clean_base.endswith("/v1"):
            clean_base = clean_base[:-3]

        client = AsyncAnthropic(
            api_key=_effective_api_key(api_key, base_url),
            base_url=clean_base,
            timeout=180.0,
        )
        system_text, anthropic_msgs = self._convert_messages(messages)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": anthropic_msgs,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if system_text:
            kwargs["system"] = system_text
        converted_tools = self._convert_tools(tools)
        if converted_tools:
            kwargs["tools"] = converted_tools

        resp = await client.messages.create(**kwargs)

        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_calls: list[ToolCall] = []

        for block in resp.content:
            btype = getattr(block, "type", "")
            if btype == "text":
                text_parts.append(getattr(block, "text", ""))
            elif btype == "thinking":
                reasoning_parts.append(getattr(block, "thinking", ""))
            elif btype == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=getattr(block, "id", ""),
                        name=getattr(block, "name", ""),
                        arguments=json.dumps(
                            getattr(block, "input", {}), ensure_ascii=False
                        ),
                    )
                )

        usage = TokenUsage(
            prompt_tokens=getattr(resp.usage, "input_tokens", 0) or 0,
            completion_tokens=getattr(resp.usage, "output_tokens", 0) or 0,
        )
        return LLMResponse(
            content="\n".join(text_parts).strip(),
            reasoning_content="\n".join(reasoning_parts).strip(),
            tool_calls=tool_calls,
            usage=usage,
        )


def get_adapter(protocol: ApiProtocol) -> BaseProviderAdapter:
    """根据协议类型获取对应适配器实例。"""
    if protocol == ApiProtocol.ANTHROPIC:
        return AnthropicAdapter()
    if protocol == ApiProtocol.OPENAI_RESPONSES:
        return OpenAIResponsesAdapter()
    return OpenAIChatAdapter()
