"""MathModel Studio 核心模块端到端自动化测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.agents.workflow import extract_json_object
from app.db import Database
from app.llm.client import sanitize_messages
from app.llm.providers import AnthropicAdapter, OpenAIResponsesAdapter
from app.paper.compiler import (
    export_docx,
    export_latex,
    export_typst_and_pdf,
    verify_paper,
)
from app.sandbox.data_inspector import inspect_workspace_data
from app.sandbox.jupyter_executor import JupyterExecutor
from app.schemas import TaskEvent, TaskStatus
from fastapi.testclient import TestClient


@pytest.mark.asyncio
async def test_sqlite_settings_and_tasks(tmp_path: Path) -> None:
    test_db = Database(tmp_path / "test.db")
    await test_db.init()

    # 默认配置 & 保存配置
    cfg = await test_db.get_settings()
    assert cfg.mode == "simple"
    cfg.default_model.api_key = "sk-test-local-key"
    cfg.default_model.model = "deepseek-chat"
    await test_db.save_settings(cfg)

    reloaded = await test_db.get_settings()
    assert reloaded.default_model.api_key == "sk-test-local-key"

    # 创建任务、记录事件、累加 Token 并删除
    task = await test_db.create_task(
        task_id="t001",
        title="测试建模任务",
        problem_text="求解最短路径问题",
        template="cumcm",
        language="zh",
        output_format="typst_pdf",
        enable_hil=False,
        work_dir=str(tmp_path / "ws"),
    )
    assert task.status == TaskStatus.PENDING

    ev = await test_db.append_event(
        TaskEvent(
            task_id="t001",
            event_type="stage",
            stage="parse",
            title="阶段 1",
            content="开始解析",
        )
    )
    assert ev.id is not None and ev.id > 0

    p_tok, c_tok = await test_db.add_token_usage("t001", 1200, 350)
    assert (p_tok, c_tok) == (1200, 350)

    events = await test_db.get_events("t001")
    assert len(events) == 1
    assert events[0].title == "阶段 1"

    assert await test_db.delete_task("t001") is True
    assert await test_db.get_task("t001") is None


def test_llm_adapter_conversions_and_json_parser() -> None:
    # Anthropic 工具转换必须正确保留 OpenAI function 格式工具
    tools = [
        {
            "type": "function",
            "function": {
                "name": "execute_code",
                "description": "Run Python",
                "parameters": {"type": "object", "properties": {"code": {"type": "string"}}},
            },
        }
    ]
    converted = AnthropicAdapter._convert_tools(tools)
    assert len(converted) == 1
    assert converted[0]["name"] == "execute_code"
    assert "input_schema" in converted[0]

    # 消息格式转换
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hello"},
        {
            "role": "assistant",
            "content": "running",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "execute_code", "arguments": '{"code":"print(1)"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "1"},
    ]
    sys_txt, anth_msgs = AnthropicAdapter._convert_messages(msgs)
    assert sys_txt == "sys"
    assert anth_msgs[-1]["role"] == "user"
    assert anth_msgs[-1]["content"][0]["type"] == "tool_result"

    instr, resp_items = OpenAIResponsesAdapter._convert_messages(msgs)
    assert instr == "sys"
    assert any(item.get("type") == "function_call_output" for item in resp_items)

    # 孤立 tool_call 修复
    broken = [
        {"role": "user", "content": "hi"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "orphan_1", "type": "function", "function": {"name": "x", "arguments": "{}"}}],
        },
        {"role": "user", "content": "next"},
    ]
    repaired = sanitize_messages(broken)
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "orphan_1" for m in repaired)

    # 容错 JSON 提取
    raw = '```json\n{"title": "测试", "subproblems": [{"id": "q1",}],}\n```'
    parsed = extract_json_object(raw)
    assert parsed["title"] == "测试"


def test_data_inspector_and_paper_exports(tmp_path: Path) -> None:
    # 准备测试 CSV 与假图表
    (tmp_path / "sample.csv").write_text("city,demand,cost\nA,10,5.5\nB,20,8.2\n", encoding="utf-8")
    summary = inspect_workspace_data(tmp_path)
    assert "sample.csv" in summary
    assert "2 行 × 3 列" in summary

    fig_dir = tmp_path / "figures"
    fig_dir.mkdir()
    # 生成一张合法的 1x1 PNG 测试图
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.figure(figsize=(3, 2))
    plt.plot([1, 2, 3], [2, 4, 6])
    plt.title("Demo")
    plt.savefig(fig_dir / "q1_demo.png")
    plt.close()

    md = (
        "# 城市配送优化模型研究\n\n"
        "## 摘要\n本文构建了优化模型，总成本下降 12.4%。\n\n"
        "## 问题一求解\n结果如下表：\n\n"
        "| 指标 | 数值 |\n|---|---|\n| 总成本 | 1024.5 |\n\n"
        "![优化收敛曲线](figures/q1_demo.png)\n"
    )
    docx_p = export_docx(md, tmp_path, "城市配送优化模型研究")
    typ_p, _pdf_p, _msg = export_typst_and_pdf(md, tmp_path, title="城市配送优化模型研究")
    tex_p = export_latex(md, tmp_path, title="城市配送优化模型研究")

    assert docx_p.exists() and docx_p.stat().st_size > 1000
    assert typ_p.exists()
    assert tex_p.exists()

    (tmp_path / "paper.md").write_text(md, encoding="utf-8")
    report = verify_paper(
        md,
        tmp_path,
        generated_figures=["figures/q1_demo.png"],
        pdf_compiled=False,
    )
    assert report["passed"] is True
    assert report["referenced_figures"] == 1
    assert "paper.docx" in report["artifacts"]


@pytest.mark.asyncio
async def test_jupyter_sandbox_execution_and_chart(tmp_path: Path) -> None:
    executor = JupyterExecutor(work_dir=tmp_path, timeout=45)
    await executor.start()
    try:
        res = await executor.execute(
            """
import numpy as np
import matplotlib.pyplot as plt
x = np.linspace(0, 10, 50)
y = np.sin(x)
print("MAX_VAL:", round(float(y.max()), 4))
plt.figure(figsize=(4, 2.5))
plt.plot(x, y, color=PALETTE[0])
plt.title("Sine Test")
plt.savefig("figures/test_sine.png")
plt.close()
""",
            title="正弦函数验证",
        )
        assert res.success is True
        assert "MAX_VAL:" in res.stdout
        assert "figures/test_sine.png" in res.created_files
        assert (tmp_path / "figures" / "test_sine.png").exists()
        assert (tmp_path / "notebook.ipynb").exists()
    finally:
        await executor.shutdown()


def test_fastapi_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MATHMODEL_DATA_DIR", str(tmp_path))
    from app.main import app

    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_providers = client.get("/api/providers")
        assert r_providers.status_code == 200
        assert len(r_providers.json()) >= 10

        r_doc = client.get("/api/env-doctor")
        assert r_doc.status_code == 200
        assert len(r_doc.json()["items"]) >= 5

        r_examples = client.get("/api/examples")
        assert r_examples.status_code == 200
        assert len(r_examples.json()) >= 3


@pytest.mark.asyncio
async def test_revision_snapshot_and_revert(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MATHMODEL_DATA_DIR", str(tmp_path))
    from app.agents.reviser import list_revision_snapshots, save_revision_snapshot
    from app.db import db
    from app.main import app

    await db.init()
    ws = tmp_path / "workspaces" / "rev_test"
    ws.mkdir(parents=True, exist_ok=True)
    orig_md = "# 测试标题\n\n## 摘要\n这是原始初稿内容。\n"
    updated_md = "# 测试标题\n\n## 摘要\n这是经过对话修改后的精简摘要内容。\n"
    (ws / "paper.md").write_text(updated_md, encoding="utf-8")
    save_revision_snapshot(ws, orig_md)
    assert len(list_revision_snapshots(ws)) == 1

    await db.create_task(
        task_id="rev_test",
        title="测试标题",
        problem_text="测试题",
        template="cumcm",
        language="zh",
        output_format="typst_pdf",
        enable_hil=False,
        work_dir=str(ws),
    )
    await db.update_task("rev_test", status=TaskStatus.COMPLETED, stage="done", paper_markdown=updated_md)

    with TestClient(app) as client:
        detail = client.get("/api/tasks/rev_test").json()
        assert detail["revision_count"] == 1

        rev = client.post("/api/tasks/rev_test/revert")
        assert rev.status_code == 200
        data = rev.json()
        assert data["revision_count"] == 0
        assert "原始初稿内容" in data["paper_markdown"]
        assert (ws / "paper.docx").exists()
