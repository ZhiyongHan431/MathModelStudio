"""初稿完成后多轮对话修改引擎：支持局部精修论文、补跑 Python 代码/重绘图表、自动重导出与版本回退。"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from app.db import db
from app.event_bus import event_bus
from app.llm.client import LLMClient
from app.paper.compiler import (
    export_docx,
    export_latex,
    export_typst_and_pdf,
    verify_paper,
)
from app.sandbox.jupyter_executor import JupyterExecutor
from app.schemas import AppApiSettings, TaskEvent, TaskStatus

SNAPSHOT_RE = re.compile(r"^paper_v(\d+)\.md$")

REVISION_SYSTEM = """你是 MathModel Studio 的论文审稿与精修专家（Revision Agent）。
用户已经获得一份完整的数学建模初稿，现在希望通过多轮对话持续改进论文、补充模型实验或重绘图表。

你拥有 3 个工具：
1. `execute_code(code, title)`：仅当用户要求补充计算、增加对比模型、修改数据实验或重新绘制/美化图表时调用。会在当前任务的原工作目录中运行 Python（原有数据文件与 `figures/` 目录均可直接访问），生成的图表请保存到 `figures/` 并 `plt.close()`。
2. `replace_paper_text(old_text, new_text, summary)`：**优先使用**！用于精准替换当前论文 `paper.md` 中的某一段落、公式、表格或章节（`old_text` 必须与论文原文完全一致且唯一匹配）。适合改摘要、增补段落、插入新图/新表、修正公式等绝大多数修改，速度极快。
3. `overwrite_full_paper(markdown, summary)`：仅当用户要求全篇重构、整篇翻译（如中文转英文）或大面积改写时使用。

严格准则：
- 严禁编造任何未由 Python 真实算出的数值；如需新增实验指标，务必先调用 `execute_code` 算出来再写入论文。
- 严禁引用不存在的图片路径；新生成或重绘的图表请严格使用 `execute_code` 返回的 `created_figures` 路径。
- 如果用户只是提问或讨论修改建议（并未要求直接改稿），可直接回复解答而不调用编辑工具。
- 每次完成修改后，用简洁清晰的中文总结：改了哪些章节、新增/更新了哪些图表或数值，方便用户审阅或继续提下一条意见。"""


REVISION_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "execute_code",
            "description": "在当前任务的工作区运行 Python 代码，用于补充模型实验、验证数值或重新绘制/美化图表（图表请保存到 figures/ 目录）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "要执行的完整 Python 代码。"},
                    "title": {"type": "string", "description": "本次代码单元的简短说明。"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "replace_paper_text",
            "description": "精准替换论文 paper.md 中的指定原文片段。old_text 必须与当前 paper.md 中的连续文本完全匹配且唯一。",
            "parameters": {
                "type": "object",
                "properties": {
                    "old_text": {
                        "type": "string",
                        "description": "需要被替换的当前论文原文片段（包含足够上下文确保唯一匹配）。",
                    },
                    "new_text": {
                        "type": "string",
                        "description": "替换后的新 Markdown 内容。",
                    },
                    "summary": {
                        "type": "string",
                        "description": "本次局部修改的一句话说明。",
                    },
                },
                "required": ["old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "overwrite_full_paper",
            "description": "用新的完整 Markdown 内容替换整篇 paper.md（仅在整篇翻译或全篇重构时使用）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "markdown": {"type": "string", "description": "完整的论文 Markdown 正文。"},
                    "summary": {"type": "string", "description": "本次整篇重写的一句话说明。"},
                },
                "required": ["markdown"],
            },
        },
    },
]


def extract_paper_title(markdown_text: str, fallback: str) -> str:
    """从 Markdown 正文首行一级标题提取论文标题，确保修改标题后 PDF/LaTeX 同步更新。"""
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            candidate = stripped[2:].strip()
            if candidate:
                return candidate
    return fallback


def _list_workspace_figures(work_dir: Path) -> list[str]:
    found: list[str] = []
    for root in (work_dir / "figures", work_dir):
        if not root.is_dir():
            continue
        for p in sorted(root.iterdir()):
            if (
                p.is_file()
                and not p.is_symlink()
                and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".svg"}
            ):
                rel = p.relative_to(work_dir).as_posix()
                if rel not in found:
                    found.append(rel)
    return sorted(found)


def _snapshot_num(path: Path) -> int:
    m = SNAPSHOT_RE.match(path.name)
    return int(m.group(1)) if m else 0


def list_revision_snapshots(work_dir: Path) -> list[Path]:
    """按数值顺序返回历史快照列表（避免 paper_v1000 排在 paper_v999 前面）。"""
    rev_dir = work_dir / "revisions"
    if not rev_dir.is_dir():
        return []
    snaps = [p for p in rev_dir.iterdir() if p.is_file() and SNAPSHOT_RE.match(p.name)]
    return sorted(snaps, key=_snapshot_num)


def save_revision_snapshot(work_dir: Path, current_markdown: str) -> Path:
    """保存历史快照到 revisions/paper_vN.md，按最大编号递增防止冲突。"""
    rev_dir = work_dir / "revisions"
    rev_dir.mkdir(parents=True, exist_ok=True)
    existing = list_revision_snapshots(work_dir)
    next_idx = (_snapshot_num(existing[-1]) + 1) if existing else 1
    snap_path = rev_dir / f"paper_v{next_idx:03d}.md"
    snap_path.write_text(current_markdown, encoding="utf-8")
    return snap_path


async def recompile_and_verify(
    *,
    task_id: str,
    work_dir: Path,
    paper_md: str,
    title: str,
    language: str,
) -> tuple[dict[str, Any], str, str]:
    """重新导出 paper.md / .docx / .typ / .pdf / .tex 并同步标题与验收报告。"""
    synced_title = extract_paper_title(paper_md, title)
    (work_dir / "paper.md").write_text(paper_md, encoding="utf-8")
    docx_p = await asyncio.to_thread(export_docx, paper_md, work_dir, synced_title)
    typ_p, pdf_p, typ_msg = await asyncio.to_thread(
        export_typst_and_pdf,
        paper_md,
        work_dir,
        title=synced_title,
        language=language,
    )
    tex_p = await asyncio.to_thread(
        export_latex,
        paper_md,
        work_dir,
        title=synced_title,
        language=language,
    )

    figures = _list_workspace_figures(work_dir)
    report = verify_paper(
        paper_md,
        work_dir,
        generated_figures=figures,
        pdf_compiled=bool(pdf_p),
    )
    (work_dir / "verify_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    await db.update_task(
        task_id,
        title=synced_title,
        paper_markdown=paper_md,
        verify_report=report,
    )
    export_summary = f"已同步更新 {docx_p.name}、{typ_p.name}、{tex_p.name}。{typ_msg}"
    return report, export_summary, synced_title


class RevisionWorkflow:
    """基于已有论文初稿与工作区的多轮对话精修工作流。"""

    def __init__(
        self,
        *,
        task_id: str,
        instruction: str,
        api_settings: AppApiSettings,
        cancel_event: asyncio.Event,
    ) -> None:
        self.task_id = task_id
        self.instruction = instruction.strip()
        self.api_settings = api_settings
        self.cancel_event = cancel_event

    def _check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise asyncio.CancelledError("修改已取消")

    async def _emit(
        self,
        event_type: str,
        *,
        agent: str = "reviser",
        stage: str = "revision",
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

    async def run(self) -> None:
        task = await db.get_task(self.task_id)
        if not task:
            raise ValueError("任务不存在")

        work_dir = Path(task.work_dir).resolve()
        paper_path = work_dir / "paper.md"
        original_paper = (
            paper_path.read_text(encoding="utf-8")
            if paper_path.exists()
            else (task.paper_markdown or "")
        ).replace("\r\n", "\n")
        if not original_paper.strip():
            raise ValueError("当前任务尚未生成论文初稿，无法进行对话修改。")

        current_paper = original_paper
        executor: JupyterExecutor | None = None
        text_modified = False
        figures_modified = False
        change_summaries: list[str] = []

        try:
            await db.update_task(
                self.task_id,
                status=TaskStatus.RUNNING,
                stage="revision",
                error_message="",
            )
            await self._emit(
                "user_revision",
                agent="user",
                stage="revision",
                title="你的修改意见",
                content=self.instruction,
            )

            cfg = self.api_settings.get_role_config("writer")
            if not cfg.model.strip():
                raise ValueError("未配置大模型名称，请先在左下角「API 设置」中配置。")
            if not cfg.api_key.strip() and not (
                "localhost" in cfg.base_url or "127.0.0.1" in cfg.base_url
            ):
                raise ValueError("未填写 API Key，请先在左下角「API 设置」中配置。")

            llm = LLMClient(
                task_id=self.task_id,
                role="reviser",
                config=cfg,
                cancel_event=self.cancel_event,
            )

            figures = _list_workspace_figures(work_dir)
            data_files = sorted(
                p.name
                for p in work_dir.iterdir()
                if p.is_file()
                and p.suffix.lower() in {".csv", ".xlsx", ".xls", ".txt", ".json"}
                and p.name not in {"results.json", "verify_report.json"}
            )
            results_digest = ""
            res_file = work_dir / "results.json"
            if res_file.is_file():
                try:
                    results_digest = res_file.read_text(encoding="utf-8")[:3500]
                except Exception:
                    results_digest = ""

            context_block = (
                f"【论文标题】{task.title}\n"
                f"【原始题目】\n{task.problem_text[:2000]}\n\n"
                f"【工作区数据文件】{', '.join(data_files) if data_files else '无'}\n"
                f"【当前已有图表】{', '.join(figures) if figures else '无'}\n"
                + (f"\n【原计算结果摘要 results.json】\n{results_digest}\n" if results_digest else "")
                + f"\n【当前完整论文 paper.md】\n```markdown\n{current_paper}\n```"
            )

            messages: list[dict[str, Any]] = [
                {"role": "system", "content": REVISION_SYSTEM},
                {"role": "user", "content": context_block},
                {
                    "role": "assistant",
                    "content": "我已完整阅读当前论文初稿和工作区资源。请告诉我需要修改或补充的内容。",
                },
            ]

            past_events = await db.get_events(self.task_id)
            history_turns = [
                e
                for e in past_events
                if e.event_type in ("user_revision", "revision_reply")
            ]
            if history_turns and history_turns[-1].event_type == "user_revision":
                history_turns = history_turns[:-1]
            # 仅从 user_revision 开始切片，保持严格的 user/assistant 交替（兼容 Anthropic）
            recent_hist = history_turns[-8:]
            while recent_hist and recent_hist[0].event_type != "user_revision":
                recent_hist.pop(0)
            for h in recent_hist:
                role = "user" if h.event_type == "user_revision" else "assistant"
                messages.append({"role": role, "content": h.content[:2000]})

            messages.append({"role": "user", "content": self.instruction})

            final_reply = ""
            max_turns = 10
            for turn in range(max_turns):
                self._check_cancelled()
                resp = await llm.chat(messages, tools=REVISION_TOOLS)

                if not resp.tool_calls:
                    final_reply = resp.content.strip() or "已完成修改。"
                    break

                messages.append(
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
                    self._check_cancelled()
                    try:
                        parsed_args = json.loads(tc.arguments or "{}")
                        args = parsed_args if isinstance(parsed_args, dict) else {}
                    except json.JSONDecodeError:
                        args = {}

                    if tc.name == "execute_code":
                        code = str(args.get("code") or "")
                        cell_title = str(args.get("title") or f"对话修改代码 #{turn + 1}")
                        if executor is None:
                            await self._emit(
                                "system",
                                title="启动代码沙盒",
                                content="检测到需要补跑代码/重绘图表，正在启动本地 Jupyter 内核...",
                                payload={"level": "info"},
                            )
                            executor = JupyterExecutor(
                                work_dir=work_dir,
                                timeout=120,
                                cancel_event=self.cancel_event,
                            )
                            await executor.start()

                        await self._emit(
                            "code_cell",
                            agent="reviser",
                            title=cell_title,
                            content=code,
                            payload={"subtask": "revision", "turn": turn + 1, "tool_call_id": tc.id},
                        )
                        exec_res = await executor.execute(code, title=cell_title)
                        await self._emit(
                            "code_result",
                            agent="reviser",
                            title=cell_title,
                            content=exec_res.stdout or exec_res.error or "执行完成",
                            payload={
                                "subtask": "revision",
                                "tool_call_id": tc.id,
                                "success": exec_res.success,
                                "stdout": exec_res.stdout[:4000],
                                "stderr": exec_res.stderr[:1500],
                                "error": exec_res.error[:2000],
                                "inline_images": exec_res.inline_images[:2],
                                "created_files": exec_res.created_files,
                            },
                        )
                        if exec_res.created_files:
                            figures_modified = True
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": exec_res.to_llm_text(),
                            }
                        )

                    elif tc.name == "replace_paper_text":
                        old_text = str(args.get("old_text") or "").replace("\r\n", "\n")
                        new_text = str(args.get("new_text") or "").replace("\r\n", "\n")
                        summary = str(args.get("summary") or "局部修改论文内容")
                        match_count = current_paper.count(old_text) if old_text else 0
                        if match_count == 0:
                            tool_out = (
                                "[替换失败] old_text 在当前 paper.md 中未找到完全匹配。"
                                "请核对原文的标点、空格与换行后重试，或改用 overwrite_full_paper。"
                            )
                        elif match_count > 1:
                            tool_out = (
                                f"[替换失败] old_text 在当前 paper.md 中出现了 {match_count} 次，不唯一。"
                                "请多包含前后一两句上下文后重试。"
                            )
                        else:
                            current_paper = current_paper.replace(old_text, new_text, 1)
                            text_modified = True
                            change_summaries.append(summary)
                            tool_out = f"[替换成功] 已应用修改：{summary}（当前总字数约 {len(current_paper)} 字符）"
                        messages.append(
                            {"role": "tool", "tool_call_id": tc.id, "content": tool_out}
                        )

                    elif tc.name == "overwrite_full_paper":
                        new_md = str(args.get("markdown") or "").replace("\r\n", "\n").strip()
                        summary = str(args.get("summary") or "重写整篇论文")
                        if len(new_md) < 100:
                            tool_out = "[拒绝覆盖] 新论文内容过短，请提供完整正文。"
                        else:
                            current_paper = new_md
                            text_modified = True
                            change_summaries.append(summary)
                            tool_out = f"[覆盖成功] 已更新整篇论文：{summary}（当前总字数约 {len(current_paper)} 字符）"
                        messages.append(
                            {"role": "tool", "tool_call_id": tc.id, "content": tool_out}
                        )
                    else:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": f"[未知工具: {tc.name}]",
                            }
                        )

            if executor is not None:
                await executor.shutdown()
                executor = None

            # 仅在修改真正落盘前才保存快照，避免报错/取消产生空快照
            if text_modified and current_paper != original_paper:
                save_revision_snapshot(work_dir, original_paper)

            revision_count = len(list_revision_snapshots(work_dir))
            any_modified = text_modified or figures_modified

            if any_modified:
                report, export_msg, synced_title = await recompile_and_verify(
                    task_id=self.task_id,
                    work_dir=work_dir,
                    paper_md=current_paper,
                    title=task.title,
                    language=task.language,
                )
                await self._emit(
                    "paper_updated",
                    agent="reviser",
                    title="论文已更新并重新导出",
                    content=export_msg,
                    payload={
                        "title": synced_title,
                        "paper_markdown": current_paper,
                        "report": report,
                        "revision_count": revision_count,
                        "changes": change_summaries,
                    },
                )

            await db.update_task(
                self.task_id,
                status=TaskStatus.COMPLETED,
                stage="done",
            )
            await self._emit(
                "revision_reply",
                agent="reviser",
                stage="done",
                title="修改完成" if any_modified else "回复说明",
                content=final_reply
                or (
                    "已完成以下修改：" + "；".join(change_summaries)
                    if change_summaries
                    else "已处理你的反馈。"
                ),
                payload={
                    "paper_modified": any_modified,
                    "revision_count": revision_count,
                },
            )
            await self._emit(
                "done",
                stage="done",
                title="本轮修改已完成",
                content="你可以继续在下方输入下一条修改意见，或直接下载最新版论文。",
                payload={"revision_count": revision_count},
            )

        except asyncio.CancelledError:
            await db.update_task(self.task_id, status=TaskStatus.COMPLETED, stage="done")
            await self._emit(
                "cancelled",
                stage="done",
                title="已停止本轮修改",
                content="已中止当前修改操作，论文保持上一可用状态。",
                payload={"level": "warning"},
            )
        except Exception as exc:
            await db.update_task(
                self.task_id,
                status=TaskStatus.COMPLETED,
                stage="done",
            )
            await self._emit(
                "error",
                stage="done",
                title="本轮修改出错",
                content=str(exc),
                payload={"level": "error"},
            )
        finally:
            if executor is not None:
                await executor.shutdown()
