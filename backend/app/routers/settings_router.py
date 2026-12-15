"""API 直连设置、大模型厂商预设、连通性测试与本地环境体检路由。"""

from __future__ import annotations

import importlib.metadata
import platform
import shutil
import sys
import time

from fastapi import APIRouter

from app.config import get_app_data_dir
from app.db import db
from app.llm.providers import get_adapter
from app.llm.types import PROVIDER_PRESETS
from app.schemas import (
    AppApiSettings,
    EnvDoctorResponse,
    EnvItemStatus,
    ProviderPreset,
    TestConnectionRequest,
    TestConnectionResponse,
)

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/health")
async def health() -> dict[str, str]:
    """后端健康检查接口（Electron 启动探针也会调用此接口）。"""
    return {"status": "ok", "service": "mathmodel-studio"}


@router.get("/providers", response_model=list[ProviderPreset])
async def list_provider_presets() -> list[ProviderPreset]:
    """获取内置大模型厂商快捷预设列表。"""
    return PROVIDER_PRESETS


@router.get("/settings", response_model=AppApiSettings)
async def get_settings() -> AppApiSettings:
    """获取保存在本地 SQLite 中的直连 API 配置。"""
    return await db.get_settings()


@router.put("/settings", response_model=AppApiSettings)
async def update_settings(payload: AppApiSettings) -> AppApiSettings:
    """保存直连 API 配置到本地 SQLite。"""
    return await db.save_settings(payload)


@router.post("/settings/test-connection", response_model=TestConnectionResponse)
async def test_connection(payload: TestConnectionRequest) -> TestConnectionResponse:
    """实际向目标大模型 API 发送最小探测请求，验证 Key / Base URL / 模型名是否可用。"""
    if not payload.model.strip():
        return TestConnectionResponse(ok=False, message="请填写模型名称（Model ID）")

    adapter = get_adapter(payload.protocol)
    started = time.perf_counter()
    try:
        resp = await adapter.call(
            messages=[{"role": "user", "content": "Reply with OK"}],
            model=payload.model.strip(),
            api_key=payload.api_key,
            base_url=payload.base_url,
            max_tokens=128,
            temperature=0.0,
        )
        latency = int((time.perf_counter() - started) * 1000)
        return TestConnectionResponse(
            ok=True,
            message=f"连接成功（延迟 {latency} ms）",
            latency_ms=latency,
            model_reply=(resp.content or "OK")[:60],
        )
    except Exception as exc:
        err = str(exc)
        if "401" in err or "Unauthorized" in err or "invalid_api_key" in err.lower():
            msg = "认证失败（401）：API Key 无效或已过期"
        elif "403" in err or "Forbidden" in err:
            msg = "访问被拒（403）：账号余额不足或无该模型权限"
        elif "404" in err or "Not Found" in err:
            msg = "未找到接口或模型（404）：请检查 Base URL 与模型 ID 是否正确"
        elif "429" in err or "rate limit" in err.lower():
            msg = "请求频率受限（429）：请稍后重试或检查厂商额度"
        elif "ConnectError" in err or "Connection refused" in err:
            msg = "无法连接服务器：请检查网络代理或本地服务（如 Ollama）是否已启动"
        else:
            msg = f"连接失败：{err[:160]}"
        return TestConnectionResponse(ok=False, message=msg)


@router.get("/env-doctor", response_model=EnvDoctorResponse)
async def env_doctor() -> EnvDoctorResponse:
    """检查本地 Python、科学计算库、Jupyter 与 Typst/LaTeX 排版工具就绪状态。"""
    items: list[EnvItemStatus] = []

    items.append(
        EnvItemStatus(
            name="Python 运行时",
            available=True,
            version=platform.python_version(),
            detail=sys.executable,
            required=True,
        )
    )

    for pkg, label, req in [
        ("ipykernel", "Jupyter 代码沙盒 (ipykernel)", True),
        ("numpy", "NumPy 数值计算", True),
        ("pandas", "Pandas 表格分析", True),
        ("scipy", "SciPy 优化与统计", True),
        ("scikit-learn", "Scikit-Learn 机器学习", True),
        ("matplotlib", "Matplotlib 科研绘图", True),
        ("python-docx", "Word (.docx) 论文导出", True),
    ]:
        try:
            ver = importlib.metadata.version(pkg)
            items.append(
                EnvItemStatus(name=label, available=True, version=ver, required=req)
            )
        except importlib.metadata.PackageNotFoundError:
            items.append(
                EnvItemStatus(
                    name=label,
                    available=False,
                    detail=f"未安装（运行 pip install {pkg} 即可补齐）",
                    required=req,
                )
            )

    typst_path = shutil.which("typst")
    items.append(
        EnvItemStatus(
            name="Typst PDF 排版编译器（推荐）",
            available=bool(typst_path),
            detail=typst_path
            or "可选：在 Mac 终端运行 `brew install typst` 后即可自动编译高质量 PDF",
            required=False,
        )
    )

    xelatex_path = shutil.which("xelatex")
    items.append(
        EnvItemStatus(
            name="XeLaTeX 编译器（可选）",
            available=bool(xelatex_path),
            detail=xelatex_path or "可选：如需本地编译 .tex 文件，可安装 MacTeX / BasicTeX",
            required=False,
        )
    )

    return EnvDoctorResponse(
        os_name=f"{platform.system()} {platform.release()} ({platform.machine()})",
        python_executable=sys.executable,
        data_dir=str(get_app_data_dir()),
        items=items,
    )
