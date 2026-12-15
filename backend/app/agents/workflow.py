"""多阶段数学建模工作流引擎与任务生命周期管理器（支持取消与 HIL 人机确认）。"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.agents.openalex import search_openalex_papers
from app.agents.prompts import (
    CODER_SYSTEM,
    COORDINATOR_SYSTEM,
    EXECUTE_CODE_TOOL,
    MODELER_SYSTEM,
    SEARCH_PAPERS_TOOL,
    TEMPLATE_GUIDES,
    WRITER_SYSTEM_TEMPLATE,
)
from app.db import db
from app.event_bus import event_bus
from app.llm.client import LLMClient
from app.paper.compiler import (
    export_docx,
    export_latex,
    export_typst_and_pdf,
    verify_paper,
)
from app.sandbox.data_inspector import inspect_workspace_data
from app.sandbox.jupyter_executor import JupyterExecutor
from app.schemas import (
    AppApiSettings,
    HILDecisionRequest,
    TaskEvent,
    TaskStatus,
)


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """从 LLM 输出中稳健提取 JSON 对象（兼容含内部代码块的字符串与尾逗号）。"""
    candidates = [raw_text.strip()]
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw_text, flags=re.IGNORECASE)
    if fence_match:
        candidates.insert(0, fence_match.group(1).strip())

    for text in candidates:
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            candidate = re.sub(r",\s*([}\]])", r"\1", text[start : end + 1])
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    raise ValueError(f"无法从模型响应中解析有效 JSON：{raw_text[:300]}")


@dataclass
class ActiveTaskHandle:
    """运行中任务的控制句柄（取消信号 + HIL 暂停恢复信号）。"""

    asyncio_task: asyncio.Task[Any]
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    hil_event: asyncio.Event = field(default_factory=asyncio.Event)
    hil_decision: HILDecisionRequest | None = None


class TaskRunnerManager:
    """全局本地任务运行管理器。"""

    def __init__(self) -> None:
        self._handles: dict[str, ActiveTaskHandle] = {}

    def is_running(self, task_id: str) -> bool:
        handle = self._handles.get(task_id)
        return bool(handle and not handle.asyncio_task.done())

    def start_task(
        self,
        *,
        task_id: str,
        problem_text: str,
        work_dir: Path,
        template: str,
        language: str,
        output_format: str,
        enable_hil: bool,
        api_settings: AppApiSettings,
    ) -> None:
        cancel_event = asyncio.Event()
        hil_event = asyncio.Event()
        workflow = MathModelWorkflow(
            task_id=task_id,
            problem_text=problem_text,
            work_dir=work_dir,
            template=template,
            language=language,
            output_format=output_format,
            enable_hil=enable_hil,
            api_settings=api_settings,
            cancel_event=cancel_event,
            hil_event=hil_event,
            manager=self,
        )
        handle = ActiveTaskHandle(
            asyncio_task=None,  # type: ignore[arg-type]
            cancel_event=cancel_event,
            hil_event=hil_event,
        )
        handle.asyncio_task = asyncio.create_task(
            self._run_wrapper(task_id, workflow, handle)
        )
        self._handles[task_id] = handle

    async def _run_wrapper(
        self, task_id: str, workflow: Any, handle: ActiveTaskHandle
    ) -> None:
        try:
            await workflow.run()
        finally:
            # 按对象身份移除，防止覆盖刚启动的新修改句柄
            if self._handles.get(task_id) is handle:
                self._handles.pop(task_id, None)

    def start_revision(
        self,
        *,
        task_id: str,
        instruction: str,
        api_settings: AppApiSettings,
    ) -> None:
        """在已有任务初稿基础上启动一轮异步对话修改。"""
        from app.agents.reviser import RevisionWorkflow

        cancel_event = asyncio.Event()
        workflow = RevisionWorkflow(
            task_id=task_id,
            instruction=instruction,
            api_settings=api_settings,
            cancel_event=cancel_event,
        )
        handle = ActiveTaskHandle(
            asyncio_task=None,  # type: ignore[arg-type]
            cancel_event=cancel_event,
        )
        handle.asyncio_task = asyncio.create_task(
            self._run_wrapper(task_id, workflow, handle)
        )
        self._handles[task_id] = handle

    def cancel_task(self, task_id: str) -> bool:
        handle = self._handles.get(task_id)
        if not handle:
            return False
        handle.cancel_event.set()
        handle.hil_event.set()  # 若正阻塞在 HIL 确认节点，立即唤醒退出
        return True

    async def cancel_and_wait(self, task_id: str, timeout: float = 10.0) -> None:
        """取消运行中的任务并等待其优雅退出，避免删除目录或数据库时发生竞态。"""
        handle = self._handles.get(task_id)
        if not handle:
            return
        handle.cancel_event.set()
        handle.hil_event.set()
        try:
            await asyncio.wait_for(asyncio.shield(handle.asyncio_task), timeout=timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
            handle.asyncio_task.cancel()
            await asyncio.gather(handle.asyncio_task, return_exceptions=True)

    def submit_hil_decision(self, task_id: str, decision: HILDecisionRequest) -> bool:
        handle = self._handles.get(task_id)
        if not handle:
            return False
        handle.hil_decision = decision
        if decision.action == "cancel":
            handle.cancel_event.set()
        handle.hil_event.set()
        return True

    def get_hil_decision(self, task_id: str) -> HILDecisionRequest | None:
        handle = self._handles.get(task_id)
        return handle.hil_decision if handle else None

    async def shutdown_all(self) -> None:
        """应用退出时优雅取消所有后台任务。"""
        for handle in list(self._handles.values()):
            handle.cancel_event.set()
            handle.hil_event.set()
        if self._handles:
            await asyncio.gather(
                *(h.asyncio_task for h in self._handles.values()),
                return_exceptions=True,
            )


task_runner = TaskRunnerManager()


class MathModelWorkflow:
    """六阶段数学建模全自动工作流：解析 → 建模(支持HIL) → 编码绘图 → 写作 → 多格式编译 → 自动验收。"""

    def __init__(
        self,
        *,
        task_id: str,
        problem_text: str,
        work_dir: Path,
        template: str,
        language: str,
        output_format: str,
        enable_hil: bool,
        api_settings: AppApiSettings,
        cancel_event: asyncio.Event,
        hil_event: asyncio.Event,
        manager: TaskRunnerManager,
    ) -> None:
        self.task_id = task_id
        self.problem_text = problem_text
        self.work_dir = work_dir
        self.template = template
        self.language = language
        self.output_format = output_format
        self.enable_hil = enable_hil
        self.api_settings = api_settings
        self.cancel_event = cancel_event
        self.hil_event = hil_event
        self.manager = manager

    def _check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise asyncio.CancelledError("任务已被用户停止")

    async def _emit(
        self,
        event_type: str,
        *,
        agent: str = "system",
        stage: str = "",
        title: str = "",
        content: str = "",
        payload: dict[str, Any] | None = None,
    ) -> None:
        await event_bus.publish(
            TaskEvent(
                task_id=self.task_id,
                event_type=event_type,
                agent=agent,
                stage=stage,
                title=title,
                content=content,
                payload=payload or {},
            )
        )

    def _make_llm(self, role: str) -> LLMClient:
        cfg = self.api_settings.get_role_config(role)
        if not cfg.model.strip():
            raise ValueError(f"未配置 {role} 使用的模型名称，请先在设置中填写 API 配置。")
        if not cfg.api_key.strip() and not (
            "localhost" in cfg.base_url or "127.0.0.1" in cfg.base_url
        ):
            raise ValueError(f"未配置 {role} 的 API Key，请先在设置中填写。")
        return LLMClient(
            task_id=self.task_id,
            role=role,
            config=cfg,
            cancel_event=self.cancel_event,
        )

    async def run(self) -> None:
        executor: JupyterExecutor | None = None
        try:
            await db.update_task(self.task_id, status=TaskStatus.RUNNING, stage="parse")
            await self._emit(
                "stage",
                stage="parse",
                title="阶段 1/6：赛题解析与数据探查",
                content="正在自动分析上传的数据文件并拆解子问题...",
            )

            # 1. 数据探查 + 题意解析
            data_summary = await asyncio.to_thread(inspect_workspace_data, self.work_dir)
            await self._emit(
                "system",
                stage="parse",
                title="数据探查完成",
                content=data_summary[:1500],
                payload={"level": "info"},
            )
            self._check_cancelled()

            plan_json = await self._run_coordinator(data_summary)
            paper_title = str(plan_json.get("title") or "数学建模求解报告")
            await db.update_task(self.task_id, title=paper_title, plan_json=plan_json)
            await self._emit(
                "coordinator",
                agent="coordinator",
                stage="parse",
                title="题意拆解完成",
                content=f"已拟定题目《{paper_title}》，共识别 {len(plan_json.get('subproblems', []))} 个子问题。",
                payload={"plan": plan_json},
            )
            self._check_cancelled()

            # 2. 数学建模设计
            await db.update_task(self.task_id, stage="modeling")
            await self._emit(
                "stage",
                stage="modeling",
                title="阶段 2/6：数学建模方案设计",
                content="正在结合数据特征推导数学模型、假设与求解算法...",
            )
            modeling_json = await self._run_modeler(plan_json, data_summary)
            await db.update_task(self.task_id, modeling_json=modeling_json)
            await self._emit(
                "modeler",
                agent="modeler",
                stage="modeling",
                title="建模方案设计完成",
                content="已生成 EDA 方案、模型假设、符号表、各子问题数学模型与灵敏度分析计划。",
                payload={"modeling": modeling_json},
            )
            self._check_cancelled()

            # 可选 HIL 人机确认节点：允许用户确认或修改建模方案后再执行代码
            if self.enable_hil:
                modeling_json = await self._wait_for_hil_approval(modeling_json)
                await db.update_task(
                    self.task_id, status=TaskStatus.RUNNING, modeling_json=modeling_json
                )

            # 3. 本地 Jupyter 沙盒代码求解与科研绘图
            await db.update_task(self.task_id, stage="coding")
            await self._emit(
                "stage",
                stage="coding",
                title="阶段 3/6：代码求解与数据可视化",
                content="正在启动本地隔离 Jupyter 内核并逐问编写、调试和运行代码...",
            )
            executor = JupyterExecutor(
                work_dir=self.work_dir,
                timeout=120,
                cancel_event=self.cancel_event,
            )
            await executor.start()

            coder_results, all_figures = await self._run_coder_pipeline(
                executor=executor,
                plan_json=plan_json,
                modeling_json=modeling_json,
                data_summary=data_summary,
            )
            await executor.shutdown()
            executor = None

            # 保存结构化计算结果，供写作阶段严格引用
            (self.work_dir / "results.json").write_text(
                json.dumps(
                    {"subtasks": coder_results, "figures": all_figures},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            self._check_cancelled()

            # 4. 论文逐节撰写
            await db.update_task(self.task_id, stage="writing")
            await self._emit(
                "stage",
                stage="writing",
                title="阶段 4/6：论文撰写与图表整合",
                content="正在严格依据真实计算结果与生成图表撰写学术论文各章节...",
            )
            paper_md = await self._run_writer_pipeline(
                plan_json=plan_json,
                modeling_json=modeling_json,
                coder_results=coder_results,
                all_figures=all_figures,
            )
            (self.work_dir / "paper.md").write_text(paper_md, encoding="utf-8")
            await db.update_task(self.task_id, paper_markdown=paper_md)
            self._check_cancelled()

            # 5. 多格式排版导出（Markdown + Word + Typst PDF + LaTeX）
            await db.update_task(self.task_id, stage="compiling")
            await self._emit(
                "stage",
                stage="compiling",
                title="阶段 5/6：多格式排版编译",
                content="正在生成 Word (.docx)、Typst (.typ / .pdf) 与 LaTeX (.tex) 论文文件...",
            )
            docx_path = await asyncio.to_thread(
                export_docx, paper_md, self.work_dir, paper_title
            )
            typ_path, pdf_path, typ_msg = await asyncio.to_thread(
                export_typst_and_pdf,
                paper_md,
                self.work_dir,
                title=paper_title,
                language=self.language,
            )
            tex_path = await asyncio.to_thread(
                export_latex,
                paper_md,
                self.work_dir,
                title=paper_title,
                language=self.language,
            )
            await self._emit(
                "system",
                stage="compiling",
                title="多格式导出完成",
                content=f"已生成 {docx_path.name}、{typ_path.name}、{tex_path.name}。{typ_msg}",
                payload={
                    "level": "success" if pdf_path else "info",
                    "pdf_compiled": bool(pdf_path),
                },
            )

            # 6. 自动成稿验收
            await db.update_task(self.task_id, stage="verify")
            await self._emit(
                "stage",
                stage="verify",
                title="阶段 6/6：成稿质量自动验收",
                content="正在核验图片引用、占位符残留、字数与输出产物完整性...",
            )
            report = verify_paper(
                paper_md,
                self.work_dir,
                generated_figures=all_figures,
                pdf_compiled=bool(pdf_path),
            )
            (self.work_dir / "verify_report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            await db.update_task(
                self.task_id,
                status=TaskStatus.COMPLETED,
                stage="done",
                verify_report=report,
            )
            await self._emit(
                "verify",
                agent="verifier",
                stage="verify",
                title="验收完成" if report["passed"] else "验收发现待关注项",
                content=f"论文字数约 {report['word_count']} 字，插入图表 {report['referenced_figures']} 张，产出文件：{', '.join(report['artifacts'])}",
                payload={"report": report},
            )
            await self._emit(
                "done",
                stage="done",
                title="建模任务全部完成",
                content="所有代码、Notebook、高清图表与论文文件已保存到本地工作区，可随时预览或导出。",
                payload={"artifacts": report["artifacts"]},
            )

        except asyncio.CancelledError:
            await db.update_task(
                self.task_id,
                status=TaskStatus.CANCELLED,
                error_message="任务已被用户手动停止",
            )
            await self._emit(
                "cancelled",
                title="任务已停止",
                content="任务已安全中止，已生成的中间文件保留在本地工作区。",
                payload={"level": "warning"},
            )
        except Exception as exc:
            err_msg = str(exc)
            await db.update_task(
                self.task_id,
                status=TaskStatus.FAILED,
                error_message=err_msg,
            )
            await self._emit(
                "error",
                title="任务执行失败",
                content=err_msg,
                payload={"level": "error"},
            )
        finally:
            if executor is not None:
                await executor.shutdown()

    async def _run_coordinator(self, data_summary: str) -> dict[str, Any]:
        llm = self._make_llm("coordinator")
        messages = [
            {"role": "system", "content": COORDINATOR_SYSTEM},
            {
                "role": "user",
                "content": f"【赛题原文】\n{self.problem_text}\n\n【数据探查摘要】\n{data_summary}",
            },
        ]
        for _ in range(3):
            resp = await llm.chat(messages)
            try:
                parsed = extract_json_object(resp.content)
                if not parsed.get("subproblems"):
                    parsed["subproblems"] = [
                        {
                            "id": "q1",
                            "title": "核心问题求解",
                            "description": self.problem_text[:1000],
                        }
                    ]
                return parsed
            except ValueError as err:
                messages.append({"role": "assistant", "content": resp.content})
                messages.append(
                    {
                        "role": "user",
                        "content": f"你刚才的输出未能解析为合法 JSON（{err}）。请仅输出严格合法的 JSON 对象。",
                    }
                )
        raise ValueError("Coordinator 多次未能输出有效 JSON 规划。")

    async def _run_modeler(
        self, plan_json: dict[str, Any], data_summary: str
    ) -> dict[str, Any]:
        llm = self._make_llm("modeler")
        messages = [
            {"role": "system", "content": MODELER_SYSTEM},
            {
                "role": "user",
                "content": (
                    f"【结构化题目计划】\n{json.dumps(plan_json, ensure_ascii=False, indent=2)}\n\n"
                    f"【数据探查摘要】\n{data_summary}"
                ),
            },
        ]
        for _ in range(3):
            resp = await llm.chat(messages)
            try:
                return extract_json_object(resp.content)
            except ValueError as err:
                messages.append({"role": "assistant", "content": resp.content})
                messages.append(
                    {
                        "role": "user",
                        "content": f"JSON 解析失败（{err}），请重新输出严格合法的 JSON 对象。",
                    }
                )
        raise ValueError("Modeler 多次未能输出有效 JSON 建模方案。")

    async def _wait_for_hil_approval(
        self, modeling_json: dict[str, Any]
    ) -> dict[str, Any]:
        """人机协作确认节点：暂停等待用户在前端确认或编辑建模方案。"""
        self.hil_event.clear()
        await db.update_task(self.task_id, status=TaskStatus.WAITING_HIL)
        await self._emit(
            "hil_request",
            agent="modeler",
            stage="modeling",
            title="等待确认建模方案",
            content="已开启人机确认模式：请审阅或修改右侧建模方案，确认后将启动 Python 代码求解。",
            payload={"modeling": modeling_json},
        )
        await self.hil_event.wait()
        self._check_cancelled()

        decision = self.manager.get_hil_decision(self.task_id)
        if decision and decision.action == "edit" and decision.edited_modeling:
            await self._emit(
                "system",
                stage="modeling",
                title="已采纳你的修改方案",
                content=decision.feedback or "将按照更新后的建模方案继续执行代码求解。",
                payload={"level": "success"},
            )
            return decision.edited_modeling

        await self._emit(
            "system",
            stage="modeling",
            title="方案已确认",
            content="正在进入代码求解阶段...",
            payload={"level": "success"},
        )
        return modeling_json

    async def _run_coder_pipeline(
        self,
        *,
        executor: JupyterExecutor,
        plan_json: dict[str, Any],
        modeling_json: dict[str, Any],
        data_summary: str,
    ) -> tuple[dict[str, dict[str, Any]], list[str]]:
        llm = self._make_llm("coder")
        subproblems = plan_json.get("subproblems") or []
        sub_models = modeling_json.get("subproblem_models") or {}

        # 构建有序求解阶段列表：EDA -> 各子问题 -> 灵敏度分析
        subtasks: list[tuple[str, str, str]] = [
            (
                "eda",
                "数据预处理与探索性分析 (EDA)",
                f"请执行数据读取、缺失/异常值检查与探索性统计可视化。\n建模建议：{modeling_json.get('eda_plan', '')}",
            )
        ]
        for idx, sp in enumerate(subproblems, start=1):
            sid = sp.get("id") or f"q{idx}"
            stitle = sp.get("title") or f"问题 {idx}"
            m_info = sub_models.get(sid) or {}
            prompt = (
                f"子问题目标：{sp.get('description', '')}\n"
                f"推荐模型：{m_info.get('model_name', '')}\n"
                f"建模与算法步骤：{m_info.get('formulation', '')}\n"
                f"建议绘制图表：{m_info.get('expected_charts', [])}"
            )
            subtasks.append((sid, f"{stitle} ({sid})", prompt))

        if modeling_json.get("sensitivity_plan"):
            subtasks.append(
                (
                    "sensitivity",
                    "灵敏度分析与模型鲁棒性检验",
                    f"请基于前面已建立的模型变量开展参数扰动与灵敏度检验，并输出对比表格与灵敏度曲线图。\n方案：{modeling_json['sensitivity_plan']}",
                )
            )

        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": f"{CODER_SYSTEM}\n\n【当前工作区数据概览】\n{data_summary}",
            }
        ]

        results: dict[str, dict[str, Any]] = {}
        all_figures: list[str] = []

        for key, label, task_prompt in subtasks:
            self._check_cancelled()
            await self._emit(
                "system",
                agent="coder",
                stage="coding",
                title=f"开始求解：{label}",
                content=f"正在为 {label} 编写并运行 Python 代码...",
                payload={"level": "info", "subtask": key},
            )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"现在请完成阶段【{label}】的编程求解与绘图：\n{task_prompt}\n"
                        f"图表请保存到 `figures/{key}_*.png`。"
                    ),
                }
            )

            stage_figures: list[str] = []
            stage_outputs: list[str] = []
            retries = 0
            final_summary = ""

            for turn in range(self.api_settings.max_code_turns):
                self._check_cancelled()
                # 按 user 边界裁剪历史，避免截断工具调用对或让 Anthropic 收到非 user 起始消息
                if len(messages) > 22:
                    tail = messages[-18:]
                    first_user_idx = next(
                        (i for i, m in enumerate(tail) if m.get("role") == "user"), 0
                    )
                    messages = [messages[0]] + tail[first_user_idx:]

                resp = await llm.chat(messages, tools=[EXECUTE_CODE_TOOL])

                if resp.content and not resp.tool_calls:
                    final_summary = resp.content
                    messages.append({"role": "assistant", "content": resp.content})
                    break

                if not resp.tool_calls:
                    final_summary = resp.content or "已完成代码执行。"
                    break

                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": resp.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": tc.arguments,
                            },
                        }
                        for tc in resp.tool_calls
                    ],
                }
                messages.append(assistant_msg)

                for tc in resp.tool_calls:
                    self._check_cancelled()
                    try:
                        parsed_args = json.loads(tc.arguments or "{}")
                        args = (
                            parsed_args
                            if isinstance(parsed_args, dict)
                            else {"code": str(parsed_args), "title": label}
                        )
                    except json.JSONDecodeError:
                        args = {"code": tc.arguments or "", "title": label}
                    code = str(args.get("code") or "")
                    cell_title = str(args.get("title") or label)

                    await self._emit(
                        "code_cell",
                        agent="coder",
                        stage="coding",
                        title=cell_title,
                        content=code,
                        payload={"subtask": key, "turn": turn + 1},
                    )

                    exec_res = await executor.execute(code, title=cell_title)
                    stage_figures.extend(exec_res.created_files)
                    all_figures.extend(
                        f for f in exec_res.created_files if f not in all_figures
                    )
                    if exec_res.stdout.strip():
                        stage_outputs.append(exec_res.stdout.strip()[:2500])

                    await self._emit(
                        "code_result",
                        agent="coder",
                        stage="coding",
                        title=cell_title,
                        content=exec_res.stdout or exec_res.error or "执行完成",
                        payload={
                            "subtask": key,
                            "success": exec_res.success,
                            "stdout": exec_res.stdout[:4000],
                            "stderr": exec_res.stderr[:1500],
                            "error": exec_res.error[:2000],
                            "inline_images": exec_res.inline_images[:2],
                            "created_files": exec_res.created_files,
                        },
                    )

                    tool_reply = exec_res.to_llm_text()
                    if not exec_res.success:
                        retries += 1
                        if retries >= self.api_settings.max_code_retries:
                            tool_reply += "\n\n[提示] 连续报错已达重试上限，请采用更稳健的替代算法或简化实现完成当前阶段。"
                        else:
                            tool_reply += "\n\n[提示] 请仔细排查上述 Traceback 原因并修正代码后重新执行。"

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": tool_reply,
                        }
                    )

            results[key] = {
                "label": label,
                "summary": final_summary or "\n".join(stage_outputs[-2:]),
                "raw_outputs": "\n\n".join(stage_outputs[-3:])[:4000],
                "figures": list(dict.fromkeys(stage_figures)),
            }
            await self._emit(
                "agent_text",
                agent="coder",
                stage="coding",
                title=f"完成求解：{label}",
                content=results[key]["summary"][:1800],
                payload={"subtask": key, "figures": results[key]["figures"]},
            )

        return results, all_figures

    async def _run_writer_pipeline(
        self,
        *,
        plan_json: dict[str, Any],
        modeling_json: dict[str, Any],
        coder_results: dict[str, dict[str, Any]],
        all_figures: list[str],
    ) -> str:
        llm = self._make_llm("writer")
        guide = TEMPLATE_GUIDES.get(self.template, TEMPLATE_GUIDES["cumcm"])["style"]
        lang_label = "英文 (Academic English)" if self.language == "en" else "简体中文（学术论文体）"
        system_prompt = WRITER_SYSTEM_TEMPLATE.format(
            language_label=lang_label, template_guide=guide
        )
        tools = [SEARCH_PAPERS_TOOL] if self.api_settings.enable_openalex else None

        async def write_section(section_key: str, section_title: str, prompt: str) -> str:
            self._check_cancelled()
            msgs: list[dict[str, Any]] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ]
            resp = await llm.chat(msgs, tools=tools)
            # 若开启了 OpenAlex 文献检索且模型主动调用，执行一次检索后生成最终正文
            if resp.tool_calls and self.api_settings.enable_openalex:
                msgs.append(
                    {
                        "role": "assistant",
                        "content": resp.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.name, "arguments": tc.arguments},
                            }
                            for tc in resp.tool_calls
                        ],
                    }
                )
                for tc in resp.tool_calls:
                    try:
                        parsed_args = json.loads(tc.arguments or "{}")
                        args = (
                            parsed_args
                            if isinstance(parsed_args, dict)
                            else {"query": str(parsed_args)}
                        )
                    except json.JSONDecodeError:
                        args = {"query": tc.arguments or ""}
                    try:
                        lim = int(args.get("limit") or 3)
                    except (TypeError, ValueError):
                        lim = 3
                    bib = await search_openalex_papers(
                        str(args.get("query") or ""),
                        email=self.api_settings.openalex_email,
                        limit=lim,
                    )
                    msgs.append({"role": "tool", "tool_call_id": tc.id, "content": bib})
                resp = await llm.chat(msgs)

            text = resp.content.strip()
            await self._emit(
                "writer_section",
                agent="writer",
                stage="writing",
                title=section_title,
                content=text,
                payload={"section_key": section_key},
            )
            return text

        # 第一批并发：同时撰写各计算求解主体章节（大幅缩短论文生成耗时）
        body_coros = []
        for key, res in coder_results.items():
            figs_hint = (
                "\n".join(f"- `{f}`" for f in res["figures"])
                if res["figures"]
                else "（本节无新图表）"
            )
            if key == "eda":
                stage_design = modeling_json.get("eda_plan", "")
            elif key == "sensitivity":
                stage_design = modeling_json.get("sensitivity_plan", "")
            else:
                stage_design = modeling_json.get("subproblem_models", {}).get(key, "")
            body_coros.append(
                write_section(
                    key,
                    res["label"],
                    (
                        f"请撰写论文正文章节：**{res['label']}**（使用 `## ` 作为本节主标题）。\n\n"
                        f"【题目背景】\n{plan_json.get('background', '')}\n\n"
                        f"【建模设计】\n{json.dumps(stage_design, ensure_ascii=False)}\n\n"
                        f"【真实计算总结】\n{res['summary']}\n\n"
                        f"【真实程序输出日志】\n{res['raw_outputs']}\n\n"
                        f"【本节必须合理插入的真实图表路径】\n{figs_hint}\n"
                        "请给出完整的公式推导、求解流程、定量表格与图表分析。"
                    ),
                )
            )
        sections_body = list(await asyncio.gather(*body_coros))

        body_digest = "\n\n".join(s[:2200] for s in sections_body)
        title = str(plan_json.get("title") or "数学建模竞赛论文")

        # 第二批并发：基于真实正文结果同时撰写前导章节、模型评价与最终标题摘要
        front_matter, evaluation, abstract_sec = await asyncio.gather(
            write_section(
                "front_matter",
                "问题重述、模型假设与符号说明",
                (
                    "请撰写论文前导部分，包含以下三个二级标题（`## `）：\n"
                    "1. 问题重述与分析\n2. 模型假设\n3. 符号说明（使用标准 Markdown 三列对比表：符号 | 含义 | 单位）\n\n"
                    f"【题目信息】\n{json.dumps(plan_json, ensure_ascii=False, indent=2)}\n\n"
                    f"【假设与符号草案】\n{json.dumps({'assumptions': modeling_json.get('assumptions', []), 'symbols': modeling_json.get('symbols', [])}, ensure_ascii=False, indent=2)}"
                ),
            ),
            write_section(
                "evaluation",
                "模型评价、推广与参考文献",
                (
                    "请基于全篇建模与计算结果，撰写：\n"
                    "1. `## 模型评价与推广`（客观分析模型优点、局限性与改进/推广方向）\n"
                    "2. `## 参考文献`（仅列出标准经典教材或通过工具真实检索到的文献，不编造虚假论文）\n\n"
                    f"【正文结果摘要】\n{body_digest[:5000]}"
                ),
            ),
            write_section(
                "abstract",
                "标题与摘要",
                (
                    f"请为论文《{title}》撰写最终的标题（`# {title}`）、`## 摘要`（400~600字，按问题顺序概括方法与真实定量结果）和 **关键词**（3~5 个）。\n"
                    "只输出标题、摘要和关键词，不要重复正文。\n\n"
                    f"【各章节核心内容与数值结果】\n{body_digest[:6000]}"
                ),
            ),
        )

        # 拼装完整 Markdown 论文
        full_paper = "\n\n---\n\n".join(
            part for part in [abstract_sec, front_matter, *sections_body, evaluation] if part
        )
        return full_paper
