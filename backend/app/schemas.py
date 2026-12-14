"""Pydantic 数据模型定义：配置、任务、事件流与人机确认。"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ApiProtocol(str, Enum):
    """支持的 LLM API 协议类型。"""

    OPENAI_CHAT = "openai-chat"
    OPENAI_RESPONSES = "openai-responses"
    ANTHROPIC = "anthropic"


class CompetitionTemplate(str, Enum):
    """论文竞赛模板类型。"""

    CUMCM = "cumcm"       # 全国大学生数学建模竞赛（国赛）
    MCM = "mcm"           # 美国大学生数学建模竞赛（MCM/ICM）
    HUASHUBEI = "huashubei"  # 华数杯
    GENERAL = "general"   # 通用学术建模论文


class OutputFormat(str, Enum):
    """目标输出格式。"""

    TYPST_PDF = "typst_pdf"
    MARKDOWN_DOCX = "markdown_docx"
    LATEX = "latex"


class TaskStatus(str, Enum):
    """任务运行状态。"""

    PENDING = "pending"
    RUNNING = "running"
    WAITING_HIL = "waiting_hil"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ModelRoleConfig(BaseModel):
    """单个模型/角色的直连 API 配置。"""

    provider_id: str = "deepseek"
    protocol: ApiProtocol = ApiProtocol.OPENAI_CHAT
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    max_tokens: int = 8192
    context_window: int = 128000
    temperature: float = 0.2


class AppApiSettings(BaseModel):
    """全局直连 API 设置（无积分、支持极简单 Key 与分角色多模型）。"""

    mode: str = Field(default="simple", description="'simple' 统一模型 | 'advanced' 分角色模型")
    default_model: ModelRoleConfig = Field(default_factory=ModelRoleConfig)
    coordinator: ModelRoleConfig = Field(default_factory=ModelRoleConfig)
    modeler: ModelRoleConfig = Field(default_factory=ModelRoleConfig)
    coder: ModelRoleConfig = Field(default_factory=ModelRoleConfig)
    writer: ModelRoleConfig = Field(default_factory=ModelRoleConfig)
    # 可选扩展工具（默认关闭/非必填，不阻塞主流程）
    enable_openalex: bool = False
    openalex_email: str = ""
    max_code_retries: int = 5
    max_code_turns: int = 20

    def get_role_config(self, role: str) -> ModelRoleConfig:
        """根据模式返回指定角色实际使用的模型配置。"""
        if self.mode == "simple":
            return self.default_model
        mapping = {
            "coordinator": self.coordinator,
            "modeler": self.modeler,
            "coder": self.coder,
            "writer": self.writer,
        }
        cfg = mapping.get(role, self.default_model)
        # 若高级模式下某角色未填写 Key/模型，自动回退到 default_model
        if not cfg.model.strip():
            return self.default_model
        return cfg


class ProviderPreset(BaseModel):
    """内置大模型厂商快捷预设。"""

    id: str
    name: str
    protocol: ApiProtocol
    base_url: str
    default_model: str
    suggested_models: list[str]
    requires_api_key: bool = True
    doc_url: str = ""
    note: str = ""


class TestConnectionRequest(BaseModel):
    """测试单组 API 配置连通性的请求体。"""

    protocol: ApiProtocol = ApiProtocol.OPENAI_CHAT
    base_url: str
    api_key: str = ""
    model: str


class TestConnectionResponse(BaseModel):
    """测试连接响应。"""

    ok: bool
    message: str
    latency_ms: int | None = None
    model_reply: str | None = None


class TaskCreateResponse(BaseModel):
    """创建任务返回结果。"""

    task_id: str
    status: TaskStatus


class TaskSummary(BaseModel):
    """历史任务列表摘要。"""

    task_id: str
    title: str
    status: TaskStatus
    stage: str
    template: str
    language: str
    output_format: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    created_at: str
    updated_at: str
    error_message: str | None = None


class TaskDetail(TaskSummary):
    """任务详情（含题目原文与结构化阶段产物）。"""

    problem_text: str
    work_dir: str
    enable_hil: bool = False
    plan_json: dict[str, Any] | None = None
    modeling_json: dict[str, Any] | None = None
    verify_report: dict[str, Any] | None = None
    paper_markdown: str = ""


class TaskEvent(BaseModel):
    """实时推送并持久化的任务事件。"""

    id: int | None = None
    task_id: str
    event_type: str  # system | stage | agent_text | coordinator | modeler | code_cell | code_result | writer_section | hil_request | verify | token_usage | done | error
    agent: str = "system"
    stage: str = ""
    title: str = ""
    content: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""


class HILDecisionRequest(BaseModel):
    """人机确认节点的用户决策。"""

    action: str = Field(description="'approve' 继续执行 | 'edit' 修改方案后继续 | 'cancel' 停止任务")
    edited_modeling: dict[str, Any] | None = None
    feedback: str = ""


class RevisionRequest(BaseModel):
    """初稿完成后的对话修改请求。"""

    instruction: str = Field(..., min_length=1, description="用户提出的自然语言修改意见")


class EnvItemStatus(BaseModel):
    """单项运行环境检查结果。"""

    name: str
    available: bool
    version: str = ""
    detail: str = ""
    required: bool = True


class EnvDoctorResponse(BaseModel):
    """本地环境体检报告。"""

    os_name: str
    python_executable: str
    data_dir: str
    items: list[EnvItemStatus]
