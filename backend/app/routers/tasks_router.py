"""任务管理路由：创建、历史查询、取消、人机确认（HIL）、删除与内置练习示例。"""

from __future__ import annotations

import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.agents.reviser import list_revision_snapshots, recompile_and_verify
from app.agents.workflow import task_runner
from app.config import get_workspaces_dir
from app.db import db
from app.event_bus import event_bus
from app.schemas import (
    HILDecisionRequest,
    RevisionRequest,
    TaskCreateResponse,
    TaskDetail,
    TaskEvent,
    TaskStatus,
    TaskSummary,
)

router = APIRouter(prefix="/api", tags=["tasks"])


BUILTIN_EXAMPLES: list[dict[str, Any]] = [
    {
        "id": "delivery_optimization",
        "title": "城市冷链生鲜配送路径优化与碳排放平衡（经典优化题）",
        "template": "cumcm",
        "language": "zh",
        "problem_text": (
            "某城市生鲜电商拥有 1 个中心冷链仓（坐标 (0, 0)）和 12 个社区前置点，已知各社区日均需求量"
            "（0.8~2.4 吨不等）与时间窗约束（早 6:00-10:00 送达）。现配有载重 5 吨的冷藏车若干辆，"
            "单车固定发车成本 300 元，每公里油耗与制冷综合成本 4.2 元，碳排放系数为 0.65 kg/km。\n\n"
            "请建立数学模型解决以下问题：\n"
            "问题 1：生成一组符合城市网格特征的 12 个社区坐标、需求量与时间窗仿真数据集，分析空间分布特征并可视化。\n"
            "问题 2：以总配送成本最低为目标，建立带容量与时间窗约束的车辆路径优化模型（CVRPTW），设计启发式求解算法并给出具体派车路线与总成本。\n"
            "问题 3：引入碳排放惩罚成本，构建“经济成本-碳排放”双目标优化模型，绘制 Pareto 前沿并开展不同载重上限与碳价下的灵敏度分析。"
        ),
    },
    {
        "id": "solar_forecast",
        "title": "光伏电站短期发电功率预测与储能调度策略（预测+优化综合题）",
        "template": "cumcm",
        "language": "zh",
        "problem_text": (
            "某 50MW 分布式光伏电站受太阳辐照度、温度、云量与风速影响，发电出力具有显著波动性。"
            "为平抑并网波动并提升峰谷套利收益，电站计划配置锂电池储能系统。\n\n"
            "请完成以下建模任务：\n"
            "问题 1：构建包含 30 天逐小时辐照度、气温、云量与光伏实际发电功率的仿真数据集，进行相关性分析与典型晴天/阴天出力曲线对比。\n"
            "问题 2：对比至少两种机器学习/时间序列模型（如随机森林/梯度提升与岭回归/ARIMA）的短期发电功率预测精度（RMSE、MAE、R²），分析特征重要性。\n"
            "问题 3：结合分时电价（峰 1.1 元/kWh、平 0.7 元/kWh、谷 0.35 元/kWh），建立储能充放电最优调度模型，评估不同储能容量配置下的投资回报与灵敏度。"
        ),
    },
    {
        "id": "mcm_urban_heat",
        "title": "Urban Green Infrastructure Planning for Heat Island Mitigation (MCM Style)",
        "template": "mcm",
        "language": "en",
        "problem_text": (
            "Rapid urbanization intensifies the Urban Heat Island (UHI) effect, increasing peak electricity demand and health risks. "
            "A metropolitan planning authority has a fixed annual budget of $12 million to deploy three interventions across 15 city districts: "
            "urban parks, cool roofs, and green corridors.\n\n"
            "Problem 1: Construct a synthetic multi-district dataset (surface temperature, population density, building coverage, existing green ratio) and visualize spatial disparities.\n"
            "Problem 2: Build a quantitative cooling-efficiency and equity evaluation model to score each district's intervention priority.\n"
            "Problem 3: Formulate a budget-constrained optimization model maximizing population-weighted temperature reduction and perform sensitivity analysis on budget and intervention effectiveness."
        ),
    },
]


def _make_task_id() -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{ts}_{uuid.uuid4().hex[:6]}"


@router.get("/examples")
async def list_examples() -> list[dict[str, Any]]:
    """返回内置数学建模示例题目（无需额外数据文件即可一键体验全流程）。"""
    return BUILTIN_EXAMPLES


@router.get("/tasks", response_model=list[TaskSummary])
async def list_tasks() -> list[TaskSummary]:
    """获取所有历史建模任务列表。"""
    return await db.list_tasks(limit=100)


@router.get("/tasks/{task_id}")
async def get_task_detail(task_id: str) -> dict[str, Any]:
    """获取单个任务详情及其全部历史事件流。"""
    detail: TaskDetail | None = await db.get_task(task_id)
    if not detail:
        raise HTTPException(status_code=404, detail="任务不存在")
    events: list[TaskEvent] = await db.get_events(task_id)
    rev_count = len(list_revision_snapshots(Path(detail.work_dir)))
    return {
        "task": detail.model_dump(),
        "events": [e.model_dump() for e in events],
        "is_running": task_runner.is_running(task_id),
        "revision_count": rev_count,
    }


@router.post("/tasks", response_model=TaskCreateResponse)
async def create_task(
    problem_text: str = Form(...),
    template: str = Form("cumcm"),
    language: str = Form("zh"),
    output_format: str = Form("typst_pdf"),
    enable_hil: bool = Form(False),
    files: list[UploadFile] | None = File(default=None),
) -> TaskCreateResponse:
    """创建并异步启动一个新的数学建模任务（直连用户配置的 API，无积分扣费）。"""
    text = problem_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先输入数学建模题目内容")

    api_settings = await db.get_settings()
    check_cfg = api_settings.get_role_config("coordinator")
    if not check_cfg.model.strip():
        raise HTTPException(
            status_code=400,
            detail="尚未配置大模型 API，请先点击左下角「API 设置」填写厂商接口与模型名。",
        )
    if not check_cfg.api_key.strip() and not (
        "localhost" in check_cfg.base_url or "127.0.0.1" in check_cfg.base_url
    ):
        raise HTTPException(
            status_code=400,
            detail="尚未填写 API Key，请先在「API 设置」中配置并测试连接。",
        )

    task_id = _make_task_id()
    work_dir = get_workspaces_dir() / task_id
    work_dir.mkdir(parents=True, exist_ok=True)

    # 保存用户上传的附件数据文件（过滤非法文件名并限制单文件 50MB）
    reserved_names = {"paper.md", "paper.docx", "paper.pdf", "paper.typ", "paper.tex", "notebook.ipynb", "results.json", "verify_report.json"}
    if files:
        for upload in files:
            if not upload.filename:
                continue
            safe_name = Path(upload.filename).name.strip()
            if not safe_name or safe_name in {".", ".."} or safe_name.startswith("."):
                continue
            if safe_name in reserved_names:
                safe_name = f"uploaded_{safe_name}"
            dest = work_dir / safe_name
            content = await upload.read()
            if len(content) > 50 * 1024 * 1024:
                raise HTTPException(
                    status_code=400, detail=f"文件 {safe_name} 超过 50MB 限制"
                )
            dest.write_bytes(content)

    # 截取首行作为初始标题（Coordinator 完成后会更新为正式论文标题）
    first_line = text.splitlines()[0].strip()
    initial_title = (first_line[:48] + "...") if len(first_line) > 48 else first_line

    await db.create_task(
        task_id=task_id,
        title=initial_title or "新建建模任务",
        problem_text=text,
        template=template,
        language=language,
        output_format=output_format,
        enable_hil=enable_hil,
        work_dir=str(work_dir),
    )

    task_runner.start_task(
        task_id=task_id,
        problem_text=text,
        work_dir=work_dir,
        template=template,
        language=language,
        output_format=output_format,
        enable_hil=enable_hil,
        api_settings=api_settings,
    )
    return TaskCreateResponse(task_id=task_id, status=TaskStatus.RUNNING)


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str) -> dict[str, Any]:
    """停止正在执行的任务；若任务已不在内存运行则自动修正残留状态。"""
    stopped = task_runner.cancel_task(task_id)
    if not stopped:
        task = await db.get_task(task_id)
        if task and task.status in (
            TaskStatus.RUNNING,
            TaskStatus.PENDING,
            TaskStatus.WAITING_HIL,
        ):
            recovered = (
                TaskStatus.COMPLETED
                if task.stage == "revision" and task.paper_markdown.strip()
                else TaskStatus.CANCELLED
            )
            await db.update_task(task_id, status=recovered, stage="done" if recovered == TaskStatus.COMPLETED else task.stage)
            return {"ok": True, "message": "已清理残留运行状态"}
        return {"ok": False, "message": "任务当前未在运行"}
    return {"ok": True, "message": "已发送停止指令"}


@router.post("/tasks/{task_id}/hil")
async def submit_hil(task_id: str, decision: HILDecisionRequest) -> dict[str, Any]:
    """提交人机确认节点的决策（确认继续 / 修改建模方案后继续 / 取消）。"""
    task = await db.get_task(task_id)
    if not task or task.status != TaskStatus.WAITING_HIL:
        raise HTTPException(status_code=400, detail="当前任务未处于等待确认状态")
    ok = task_runner.submit_hil_decision(task_id, decision)
    if not ok:
        raise HTTPException(status_code=400, detail="当前任务未处于等待确认状态")
    return {"ok": True, "action": decision.action}


@router.post("/tasks/{task_id}/revise")
async def revise_task(task_id: str, payload: RevisionRequest) -> dict[str, Any]:
    """在初稿基础上发起一轮自然语言对话修改（支持改文与重跑代码/图表）。"""
    task = await db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task_runner.is_running(task_id):
        raise HTTPException(status_code=409, detail="当前任务正在执行或修改中，请稍候")

    work_dir = Path(task.work_dir)
    if not task.paper_markdown.strip() and not (work_dir / "paper.md").exists():
        raise HTTPException(status_code=400, detail="该任务尚未生成论文初稿，暂无法修改")

    api_settings = await db.get_settings()
    cfg = api_settings.get_role_config("writer")
    if not cfg.model.strip():
        raise HTTPException(status_code=400, detail="尚未配置大模型，请先在「API 设置」中配置")
    if not cfg.api_key.strip() and not (
        "localhost" in cfg.base_url or "127.0.0.1" in cfg.base_url
    ):
        raise HTTPException(status_code=400, detail="尚未填写 API Key，请先在「API 设置」中配置")

    task_runner.start_revision(
        task_id=task_id,
        instruction=payload.instruction,
        api_settings=api_settings,
    )
    return {"ok": True, "task_id": task_id, "status": TaskStatus.RUNNING.value}


@router.post("/tasks/{task_id}/revert")
async def revert_task_revision(task_id: str) -> dict[str, Any]:
    """撤回最近一次对话修改，恢复到上一版论文快照并自动重导出 Word/PDF/LaTeX。"""
    task = await db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task_runner.is_running(task_id):
        raise HTTPException(status_code=409, detail="请先等待或停止当前修改任务")

    work_dir = Path(task.work_dir).resolve()
    snapshots = list_revision_snapshots(work_dir)
    if not snapshots:
        raise HTTPException(status_code=400, detail="暂无可撤回的历史版本")

    latest_snap = snapshots[-1]
    prev_md = latest_snap.read_text(encoding="utf-8")
    latest_snap.unlink(missing_ok=True)
    remaining = len(snapshots) - 1

    report, export_msg, synced_title = await recompile_and_verify(
        task_id=task_id,
        work_dir=work_dir,
        paper_md=prev_md,
        title=task.title,
        language=task.language,
    )
    await event_bus.publish(
        TaskEvent(
            task_id=task_id,
            event_type="paper_updated",
            agent="reviser",
            stage="done",
            title="已撤回至上一版本",
            content=f"已恢复上一版论文内容。{export_msg}",
            payload={
                "title": synced_title,
                "paper_markdown": prev_md,
                "report": report,
                "revision_count": remaining,
            },
        )
    )
    return {
        "ok": True,
        "title": synced_title,
        "paper_markdown": prev_md,
        "verify_report": report,
        "revision_count": remaining,
    }


@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str) -> dict[str, Any]:
    """等待取消完成后再删除任务记录与本地工作区，防止并发写竞态。"""
    task = await db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    await task_runner.cancel_and_wait(task_id, timeout=8.0)
    work_dir = Path(task.work_dir)
    if work_dir.exists() and work_dir.is_dir():
        shutil.rmtree(work_dir, ignore_errors=True)
    await db.delete_task(task_id)
    return {"ok": True}
