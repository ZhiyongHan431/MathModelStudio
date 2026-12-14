"""本地持久化 Jupyter Kernel 代码执行沙盒（原生适配 macOS/Linux 中文字体与高分科研绘图）。"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty
from typing import Any

import nbformat
from jupyter_client import KernelManager

ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".svg", ".pdf"}


@dataclass
class ExecutionResult:
    """单次代码执行的完整结果。"""

    code: str
    success: bool
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    inline_images: list[str] = field(default_factory=list)  # base64 PNG strings
    created_files: list[str] = field(default_factory=list)  # 新生成的图表相对路径

    def to_llm_text(self) -> str:
        """压缩为适合回传给 LLM 的文本输出，防止长日志撑爆上下文。"""
        parts: list[str] = []
        if self.stdout.strip():
            parts.append(f"[stdout]\n{self.stdout.strip()[:4000]}")
        if self.stderr.strip():
            parts.append(f"[stderr]\n{self.stderr.strip()[:1500]}")
        if self.error.strip():
            parts.append(f"[error]\n{self.error.strip()[:2000]}")
        if self.created_files:
            parts.append(f"[created_figures] {', '.join(self.created_files)}")
        if not parts:
            return "[执行成功，无文本输出]"
        return "\n\n".join(parts)


def _strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def _build_init_code(work_dir: Path, figures_dir: Path) -> str:
    """初始化 Jupyter 环境：切换工作目录、注册内置/系统中文字体并防止 seaborn/style 重置中文字体。"""
    work_str = repr(str(work_dir.resolve()))
    fig_str = repr(str(figures_dir.resolve()))
    fonts_dir = repr(str((Path(__file__).resolve().parents[1] / "fonts").resolve()))
    return f"""
import os, warnings
from pathlib import Path
warnings.filterwarnings("ignore")
os.chdir({work_str})
FIGURES_DIR = {fig_str}
os.makedirs(FIGURES_DIR, exist_ok=True)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

# 1. 注册项目内置兜底中文字体（跨 macOS / Linux / Docker 100% 不乱码）
_bundled_font_names = []
_fonts_dir = Path({fonts_dir})
if _fonts_dir.is_dir():
    for _fp in sorted(_fonts_dir.iterdir()):
        if _fp.suffix.lower() in (".ttf", ".otf", ".ttc"):
            try:
                font_manager.fontManager.addfont(str(_fp))
                _prop = font_manager.FontProperties(fname=str(_fp))
                _bundled_font_names.append(_prop.get_name())
            except Exception:
                pass

# 2. 按优先级构建完整中西文字体链（每个候选字体均同时包含 ASCII 数字/英文与完整中文字符）
_available_fonts = {{f.name for f in font_manager.fontManager.ttflist}}
_full_cjk_latin = [
    "PingFang SC", "Hiragino Sans GB", "Songti SC", "STHeiti", "Arial Unicode MS",
    "Noto Sans CJK SC", "WenQuanYi Micro Hei", "SimHei", "Microsoft YaHei",
    *_bundled_font_names,
    "AR PL SungtiL GB", "AR PL UMing CN", "AR PL KaitiM GB", "DejaVu Sans",
]
_CHOSEN_CJK_FONTS = list(dict.fromkeys(f for f in _full_cjk_latin if f in _available_fonts))
if not _CHOSEN_CJK_FONTS:
    _CHOSEN_CJK_FONTS = ["DejaVu Sans"]

def _apply_cjk_rcparams():
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = _CHOSEN_CJK_FONTS
    plt.rcParams["axes.unicode_minus"] = False

_apply_cjk_rcparams()
plt.rcParams["figure.dpi"] = 150
plt.rcParams["savefig.dpi"] = 300
plt.rcParams["savefig.bbox"] = "tight"
plt.rcParams["axes.spines.top"] = False
plt.rcParams["axes.spines.right"] = False
plt.rcParams["axes.grid"] = True
plt.rcParams["grid.alpha"] = 0.25

# 3. 拦截 plt.style.use 与 seaborn.set_theme/set_style，防止模型代码意外重置中文字体导致方块乱码
_orig_style_use = plt.style.use
def _safe_style_use(*args, **kwargs):
    res = _orig_style_use(*args, **kwargs)
    _apply_cjk_rcparams()
    return res
plt.style.use = _safe_style_use

try:
    import seaborn as _sns
    for _fn_name in ("set_theme", "set_style", "set"):
        if hasattr(_sns, _fn_name):
            _orig_fn = getattr(_sns, _fn_name)
            def _make_wrapper(orig):
                def _wrapped(*args, **kwargs):
                    res = orig(*args, **kwargs)
                    _apply_cjk_rcparams()
                    return res
                return _wrapped
            setattr(_sns, _fn_name, _make_wrapper(_orig_fn))
except Exception:
    pass

PALETTE = ["#2563EB", "#DC2626", "#059669", "#D97706", "#7C3AED", "#0891B2", "#475569"]
"""


class JupyterExecutor:
    """管理单个任务生命周期的本地 Jupyter 内核，自动保存 notebook.ipynb。"""

    def __init__(self, work_dir: Path, timeout: int = 120) -> None:
        self.work_dir = work_dir.resolve()
        self.figures_dir = self.work_dir / "figures"
        self.figures_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self._km: KernelManager | None = None
        self._kc: Any = None
        self._known_images: set[str] = set()
        self._notebook_path = self.work_dir / "notebook.ipynb"
        if self._notebook_path.exists():
            try:
                self._nb = nbformat.read(str(self._notebook_path), as_version=4)
                self._cell_count = sum(
                    1 for c in self._nb.cells if c.get("cell_type") == "code"
                )
            except Exception:
                self._nb = nbformat.v4.new_notebook()
                self._cell_count = 0
        else:
            self._nb = nbformat.v4.new_notebook()
            self._cell_count = 0

    def _snapshot_images(self) -> set[str]:
        found: set[str] = set()
        for root in (self.work_dir, self.figures_dir):
            if not root.exists():
                continue
            for p in root.iterdir():
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                    found.add(str(p.relative_to(self.work_dir)))
        return found

    async def start(self) -> None:
        """在后台线程中启动独立 Python Jupyter 内核并完成绘图初始化。"""
        await asyncio.to_thread(self._start_sync)

    def _start_sync(self) -> None:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        # 确保使用当前后端同一 Python 解释器启动内核，兼容 macOS 虚拟环境
        self._km = KernelManager(
            kernel_cmd=[
                sys.executable,
                "-m",
                "ipykernel_launcher",
                "-f",
                "{connection_file}",
            ]
        )
        self._km.start_kernel(env=env, cwd=str(self.work_dir))
        self._kc = self._km.client()
        self._kc.start_channels()
        self._kc.wait_for_ready(timeout=30)

        self._known_images = self._snapshot_images()
        self._execute_sync(_build_init_code(self.work_dir, self.figures_dir), record=False)

    async def execute(self, code: str, title: str = "") -> ExecutionResult:
        """异步执行一段 Python 代码（在线程池中轮询内核消息，不阻塞 FastAPI 事件循环）。"""
        return await asyncio.to_thread(self._execute_sync, code, True, title)

    def _execute_sync(
        self, code: str, record: bool = True, title: str = ""
    ) -> ExecutionResult:
        assert self._kc is not None, "JupyterExecutor 未启动"
        msg_id = self._kc.execute(code)
        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []
        error_text = ""
        inline_images: list[str] = []
        nb_outputs: list[Any] = []

        elapsed = 0.0
        poll_interval = 0.2
        while elapsed < self.timeout:
            try:
                msg = self._kc.get_iopub_msg(timeout=poll_interval)
            except Empty:
                elapsed += poll_interval
                continue

            if msg.get("parent_header", {}).get("msg_id") != msg_id:
                continue

            msg_type = msg.get("msg_type", "")
            content = msg.get("content", {})

            if msg_type == "status" and content.get("execution_state") == "idle":
                break
            elif msg_type == "stream":
                text = _strip_ansi(content.get("text", ""))
                if content.get("name") == "stderr":
                    stderr_chunks.append(text)
                else:
                    stdout_chunks.append(text)
                nb_outputs.append(
                    nbformat.v4.new_output("stream", name=content.get("name", "stdout"), text=text)
                )
            elif msg_type in ("display_data", "execute_result"):
                data = content.get("data", {})
                if "image/png" in data:
                    inline_images.append(data["image/png"])
                if "text/plain" in data and msg_type == "execute_result":
                    stdout_chunks.append(_strip_ansi(str(data["text/plain"])) + "\n")
                nb_outputs.append(
                    nbformat.v4.new_output(
                        msg_type,
                        data=data,
                        metadata=content.get("metadata", {}),
                        execution_count=self._cell_count + 1
                        if msg_type == "execute_result"
                        else None,
                    )
                )
            elif msg_type == "error":
                tb = "\n".join(content.get("traceback", []))
                error_text = _strip_ansi(tb) or f"{content.get('ename')}: {content.get('evalue')}"
                nb_outputs.append(
                    nbformat.v4.new_output(
                        "error",
                        ename=content.get("ename", "Error"),
                        evalue=content.get("evalue", ""),
                        traceback=content.get("traceback", []),
                    )
                )
        else:
            # 超时则中断内核执行
            if self._km:
                self._km.interrupt_kernel()
            error_text = f"TimeoutError: 代码执行超过 {self.timeout} 秒已被中断。"

        current_images = self._snapshot_images()
        created_files = sorted(current_images - self._known_images)
        self._known_images = current_images

        if record:
            self._cell_count += 1
            if title:
                self._nb.cells.append(nbformat.v4.new_markdown_cell(f"### {title}"))
            cell = nbformat.v4.new_code_cell(
                source=code,
                execution_count=self._cell_count,
                outputs=nb_outputs,
            )
            self._nb.cells.append(cell)
            nbformat.write(self._nb, str(self._notebook_path))

        return ExecutionResult(
            code=code,
            success=not bool(error_text),
            stdout="".join(stdout_chunks),
            stderr="".join(stderr_chunks),
            error=error_text,
            inline_images=inline_images,
            created_files=created_files,
        )

    async def shutdown(self) -> None:
        """安全关闭 Jupyter 内核进程，防止僵尸进程残留。"""
        await asyncio.to_thread(self._shutdown_sync)

    def _shutdown_sync(self) -> None:
        try:
            if self._kc is not None:
                self._kc.stop_channels()
        except Exception:
            pass
        try:
            if self._km is not None:
                self._km.shutdown_kernel(now=True)
        except Exception:
            pass
        self._kc = None
        self._km = None
