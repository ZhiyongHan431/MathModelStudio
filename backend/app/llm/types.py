"""LLM 统一响应结构与内置大模型厂商快捷预设。"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas import ApiProtocol, ProviderPreset


@dataclass
class ToolCall:
    """统一的工具调用结构。"""

    id: str
    name: str
    arguments: str  # JSON 字符串


@dataclass
class TokenUsage:
    """单次 LLM 调用的 Token 统计。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class LLMResponse:
    """跨厂商统一的 LLM 返回结果。"""

    content: str = ""
    reasoning_content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)


PROVIDER_PRESETS: list[ProviderPreset] = [
    ProviderPreset(
        id="deepseek",
        name="DeepSeek",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://api.deepseek.com/v1",
        default_model="deepseek-chat",
        suggested_models=["deepseek-chat", "deepseek-reasoner"],
        doc_url="https://platform.deepseek.com/",
        note="性价比极高，deepseek-chat 适合编码/写作，deepseek-reasoner 适合建模推导",
    ),
    ProviderPreset(
        id="openai",
        name="OpenAI",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o",
        suggested_models=["gpt-4o", "gpt-4.1", "o3-mini", "gpt-4o-mini"],
        doc_url="https://platform.openai.com/",
        note="官方 OpenAI 接口（也支持切换到 openai-responses 协议）",
    ),
    ProviderPreset(
        id="anthropic",
        name="Anthropic Claude",
        protocol=ApiProtocol.ANTHROPIC,
        base_url="https://api.anthropic.com",
        default_model="claude-sonnet-4-20250514",
        suggested_models=[
            "claude-sonnet-4-20250514",
            "claude-3-7-sonnet-20250219",
            "claude-3-5-haiku-20241022",
        ],
        doc_url="https://console.anthropic.com/",
        note="代码能力与长文写作极强，使用原生 Anthropic Messages 协议",
    ),
    ProviderPreset(
        id="dashscope",
        name="阿里百炼 (通义千问 Qwen)",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        default_model="deepseek-v4-pro",
        suggested_models=[
            "deepseek-v4-pro",
            "deepseek-v4.1-flash",
            "qwen-plus",
            "qwen-max",
            "qwen-coder-plus",
        ],
        doc_url="https://bailian.console.aliyun.com/",
        note="国内直连稳定，中文数学建模论文表达流畅",
    ),
    ProviderPreset(
        id="zhipu",
        name="智谱 AI (GLM)",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://open.bigmodel.cn/api/paas/v4",
        default_model="glm-4-plus",
        suggested_models=["glm-4-plus", "glm-4-air", "glm-z1-plus"],
        doc_url="https://open.bigmodel.cn/",
        note="国内直连，OpenAI 兼容接口",
    ),
    ProviderPreset(
        id="moonshot",
        name="Moonshot (Kimi)",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://api.moonshot.cn/v1",
        default_model="kimi-k2-0711-preview",
        suggested_models=["kimi-k2-0711-preview", "moonshot-v1-128k"],
        doc_url="https://platform.moonshot.cn/",
        note="超长上下文支持，适合长篇论文与多数据表建模",
    ),
    ProviderPreset(
        id="siliconflow",
        name="硅基流动 (SiliconFlow)",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://api.siliconflow.cn/v1",
        default_model="deepseek-ai/DeepSeek-V3",
        suggested_models=[
            "deepseek-ai/DeepSeek-V3",
            "deepseek-ai/DeepSeek-R1",
            "Qwen/Qwen2.5-72B-Instruct",
        ],
        doc_url="https://cloud.siliconflow.cn/",
        note="国内聚合开源大模型高速推理",
    ),
    ProviderPreset(
        id="gemini",
        name="Google Gemini (OpenAI 兼容)",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        default_model="gemini-2.5-pro",
        suggested_models=["gemini-2.5-pro", "gemini-2.5-flash"],
        doc_url="https://aistudio.google.com/",
        note="通过 Google 官方 OpenAI 兼容端点直连",
    ),
    ProviderPreset(
        id="openrouter",
        name="OpenRouter",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="https://openrouter.ai/api/v1",
        default_model="anthropic/claude-sonnet-4",
        suggested_models=[
            "anthropic/claude-sonnet-4",
            "openai/gpt-4o",
            "google/gemini-2.5-pro",
            "deepseek/deepseek-chat",
        ],
        doc_url="https://openrouter.ai/",
        note="一个 Key 切换全球主流闭源/开源模型",
    ),
    ProviderPreset(
        id="ollama",
        name="本地 Ollama（免费离线）",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="http://localhost:11434/v1",
        default_model="qwen2.5:14b",
        suggested_models=["qwen2.5:14b", "qwen2.5-coder:14b", "deepseek-r1:14b"],
        requires_api_key=False,
        doc_url="https://ollama.com/",
        note="Mac Apple Silicon 本地运行开源模型，无需 API Key",
    ),
    ProviderPreset(
        id="custom",
        name="自定义 OpenAI / Anthropic 兼容接口",
        protocol=ApiProtocol.OPENAI_CHAT,
        base_url="",
        default_model="",
        suggested_models=[],
        note="支持任意自建中转站、vLLM、LM Studio 或兼容 API",
    ),
]
