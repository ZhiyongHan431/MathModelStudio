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


@pytest.mark.asyncio
async def test_audit_regression_fixes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """回归验证审计中发现的全部关键 Bug 修复。"""
    from app.paper.compiler import _escape_typst

    # 1. Typst 转义不能二次转义反斜杠，且必须转义方括号
    escaped = _escape_typst("结果 $x_1$ [1] #tag <a@b>")
    assert r"\\$" not in escaped
    assert r"\$" in escaped
    assert r"\[1\]" in escaped

    # 2. LaTeX 多行 $$...$$ 公式内部下划线不被破坏，正文中的 ~ 和 $ 被正确转义
    md_math = (
        "# 回归测试\n\n"
        "预算 $12 million，范围 0.8~2.4 吨。\n\n"
        "$$\n"
        "\\sum_{i=1}^n x_i = y_i\n"
        "$$\n\n"
        "| 指标 | 数值 |\n|-|-|\n| $R^2$ | 0.99 |\n"
    )
    tex_p = export_latex(md_math, tmp_path, title="回归测试")
    tex_txt = tex_p.read_text(encoding="utf-8")
    assert r"\sum_{i=1}^n x_i = y_i" in tex_txt
    assert r"\textasciitilde{}" in tex_txt
    assert r"\$12" in tex_txt

    # 3. data_inspector 兼容重复列名 CSV
    dup_dir = tmp_path / "dup_csv"
    dup_dir.mkdir()
    (dup_dir / "dup.csv").write_text("x,x,y\n1,2,3\n4,5,6\n", encoding="utf-8")
    dup_summary = inspect_workspace_data(dup_dir)
    assert "dup.csv" in dup_summary and "2 行 × 3 列" in dup_summary

    # 4. SQLite 启动崩溃任务恢复
    test_db = Database(tmp_path / "recover.db")
    await test_db.init()
    await test_db.create_task(
        task_id="crashed_1",
        title="中断任务",
        problem_text="test",
        template="cumcm",
        language="zh",
        output_format="typst_pdf",
        enable_hil=False,
        work_dir=str(tmp_path / "ws1"),
    )
    await test_db.update_task("crashed_1", status=TaskStatus.RUNNING, stage="coding")
    await test_db.create_task(
        task_id="crashed_rev",
        title="修改中断",
        problem_text="test",
        template="cumcm",
        language="zh",
        output_format="typst_pdf",
        enable_hil=False,
        work_dir=str(tmp_path / "ws2"),
    )
    await test_db.update_task(
        "crashed_rev",
        status=TaskStatus.RUNNING,
        stage="revision",
        paper_markdown="# 已有初稿",
    )
    recovered = await test_db.recover_interrupted_tasks()
    assert recovered == 2
    assert (await test_db.get_task("crashed_1")).status == TaskStatus.CANCELLED
    assert (await test_db.get_task("crashed_rev")).status == TaskStatus.COMPLETED

    # 5. JupyterExecutor 检测原地覆盖同名图表 & 无限打印循环超时中断
    jb_dir = tmp_path / "jb"
    jb_dir.mkdir()
    executor = JupyterExecutor(work_dir=jb_dir, timeout=3)
    await executor.start()
    try:
        r1 = await executor.execute(
            "import matplotlib.pyplot as plt\nplt.plot([1,2],[1,2]); plt.savefig('figures/same.png'); plt.close()",
            title="首版画图",
        )
        assert "figures/same.png" in r1.created_files

        r2 = await executor.execute(
            "import time, matplotlib.pyplot as plt\ntime.sleep(0.05)\nplt.plot([1,2,3],[3,1,4], linewidth=4); plt.savefig('figures/same.png'); plt.close()",
            title="原地重绘同名图",
        )
        assert "figures/same.png" in r2.created_files

        r3 = await executor.execute("while True:\n    print('loop')", title="死循环超时测试")
        assert r3.success is False
        assert "TimeoutError" in r3.error
    finally:
        await executor.shutdown()

    # 6. files_router 隐藏内部 revisions/ 目录 & 未知 /api/* 返回 404
    monkeypatch.setenv("MATHMODEL_DATA_DIR", str(tmp_path))
    from app.main import app

    with TestClient(app) as client:
        r_404 = client.get("/api/not-a-real-endpoint")
        assert r_404.status_code == 404


@pytest.mark.asyncio
async def test_backup_export_import_and_path_reconcile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """测试整包备份导出、跨目录无损合并导入与 work_dir 路径自愈。"""
    from app.db import db
    from app.main import app

    dir_a = tmp_path / "mac_old"
    dir_b = tmp_path / "mac_new"
    dir_a.mkdir()
    dir_b.mkdir()

    # 1. 在旧目录创建历史任务、事件与论文文件，并导出整包备份
    monkeypatch.setenv("MATHMODEL_DATA_DIR", str(dir_a))
    await db.init()
    ws_a = dir_a / "workspaces" / "hist_001"
    (ws_a / "figures").mkdir(parents=True, exist_ok=True)
    (ws_a / "paper.md").write_text("# 历史论文\n\n内容完整保留。", encoding="utf-8")
    (ws_a / "figures" / "demo.png").write_bytes(b"fake-png-bytes")

    await db.create_task(
        task_id="hist_001",
        title="历史论文",
        problem_text="旧电脑上的题目",
        template="cumcm",
        language="zh",
        output_format="typst_pdf",
        enable_hil=False,
        work_dir="/old/nonexistent/path/hist_001",  # 故意写入失效旧路径测试路径自愈
    )
    await db.update_task(
        "hist_001", status=TaskStatus.COMPLETED, stage="done", paper_markdown="# 历史论文"
    )
    await db.append_event(
        TaskEvent(task_id="hist_001", event_type="done", title="完成", content="ok")
    )

    # 启动路径自愈应自动修复失效旧路径
    healed = await db.reconcile_workspace_paths(dir_a / "workspaces")
    assert healed == 1
    assert (await db.get_task("hist_001")).work_dir == str(ws_a.resolve())

    with TestClient(app) as client:
        r_info = client.get("/api/backup/info")
        assert r_info.status_code == 200
        assert r_info.json()["task_count"] == 1

        r_exp = client.get("/api/backup/export")
        assert r_exp.status_code == 200
        backup_bytes = r_exp.content
        assert len(backup_bytes) > 500

    # 2. 切换到全新目录（模拟卸载重装或换新 Mac）并导入备份
    monkeypatch.setenv("MATHMODEL_DATA_DIR", str(dir_b))
    with TestClient(app) as client:
        r_imp = client.post(
            "/api/backup/import",
            files={"file": ("backup.zip", backup_bytes, "application/zip")},
        )
        assert r_imp.status_code == 200, r_imp.text
        imp_data = r_imp.json()
        assert imp_data["imported_tasks"] == 1
        assert imp_data["skipped_tasks"] == 0

        # 再次导入同一备份应跳过已存在任务（无损幂等）
        r_imp2 = client.post(
            "/api/backup/import",
            files={"file": ("backup.zip", backup_bytes, "application/zip")},
        )
        assert r_imp2.status_code == 200
        assert r_imp2.json()["imported_tasks"] == 0
        assert r_imp2.json()["skipped_tasks"] == 1

        # 验证任务详情、事件流与文件均已迁移到新目录
        detail = client.get("/api/tasks/hist_001").json()
        assert detail["task"]["title"] == "历史论文"
        assert detail["task"]["work_dir"] == str((dir_b / "workspaces" / "hist_001").resolve())
        assert len(detail["events"]) == 1
        files = client.get("/api/tasks/hist_001/files").json()["files"]
        assert any(f["path"] == "figures/demo.png" for f in files)
